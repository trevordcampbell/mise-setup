"""Target isolation, receipt semantics and generated-config tracking."""
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from unittest.mock import patch

from scripts import maintenance as m, managed, managed_inventory as inv, maintenance_support as support

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = tomllib.loads((ROOT / 'config.toml').read_text())


class Names(unittest.TestCase):
    def test_every_display_name_and_id_round_trips(self):
        targets = managed.catalog(MANIFEST)
        for target in targets:
            for value in target.names():
                self.assertEqual(managed.resolve(targets, [value]), [target], value)
        resolved = managed.resolve(targets, ['Grok', 'grok-build', 'Grok Build', 'claude', 'Claude Desktop',
                                             'T3', 'agy', 'codexb', 'gh', 'github'])
        self.assertEqual([t.key for t in resolved], ['brew-cask:grok-build-app', 'claude', 'brew-cask:claude',
            'brew-cask:t3-code@nightly', 'agy', 'brew-cask:steipete/tap/codexbar', 'gh','brew-cask:github'])
        for bad in ('', 'a', 'cl', 'antigravity', 'no-such-app', '--global', 'agy@latest', ' $(false)'):
            with self.assertRaises(ValueError, msg=bad):
                managed.resolve(targets, ['agy', bad])

    def test_local_skip_cannot_be_selected(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            local = home / '.config/mise/config.local.toml'
            local.parent.mkdir(parents=True)
            local.write_text('[bootstrap.packages]\n"brew-cask:grok-build-app" = {skip = true}\n')
            targets = managed.catalog(support.selected_manifest(home, MANIFEST))
            with self.assertRaises(ValueError):
                managed.resolve(targets, ['grok'])


class Tracking(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name).resolve()
        self.state = self.home / '.local/state/mise/maintenance'
        self.path = self.state / 'marktext/config.toml'
        self.path.parent.mkdir(parents=True)
        self.path.write_text('[bootstrap.packages."macos-app:marktext"]\nversion="1.0.0"\n'
                             'artifact="MarkText.app"\nadopt=true\nos="macos/arm64"\n'
                             'sha256="' + 'a'*64 + '"\nurl="https://example.invalid/asset.dmg"\n')

    def test_no_trust_or_execution_for_modified_manifest(self):
        original = self.path.read_text()
        for payload in ['[tools]\nnode="latest"\n', '[hooks]\nenter="false"\n',
                        '[env]\nA="value"\n', 'other="value"\n']:
            self.path.write_text(original + payload)
            with patch.object(subprocess, 'check_output') as cmd, self.assertRaises(ValueError):
                support.track_app('mise', self.home, self.state, 'marktext')
            cmd.assert_not_called()

    @unittest.skipUnless(shutil.which('mise'), 'Mise required')
    def test_real_tracking_and_repair_after_cache_loss(self):
        original = self.path.read_bytes()
        exe = shutil.which('mise')
        for _ in range(2):
            support.track_app(exe, self.home, self.state, 'marktext')
            links = [p for p in (self.state.parent / 'tracked-configs').iterdir()
                     if p.is_symlink() and p.resolve() == self.path]
            self.assertEqual(len(links), 1)
            cache = self.state.parent / 'tracked-needs' / links[0].name
            self.assertEqual(json.loads(cache.read_text())['needs'], [])
            self.assertEqual(original, self.path.read_bytes())
            self.assertFalse((self.home / '.local/share/mise/installs').exists())
            with patch.object(subprocess, 'check_output') as cmd:
                support.track_app(exe, self.home, self.state, 'marktext')
                cmd.assert_not_called()
            cache.unlink()


class Scoped(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.state = self.home / '.local/state/mise/maintenance'
        self.state.mkdir(parents=True)
        self.baseline = self.state / 'last-run.json'
        self.baseline.write_text('{"state":"success","results":{}}')
        p = patch.multiple(m, STATE=self.state, HOME=self.home, CONFIG=ROOT / 'config.toml', LOG=self.home / 'log')
        p.start()
        self.addCleanup(p.stop)
        self.commands = []

    def run_task(self, *args, available=None):
        def record(argv, log, **opts):
            self.commands.append((argv, opts.get('env', {})))
            if 'outdated' in argv:
                log.write('{"agy":{"current":"1.0","latest":"1.1"}}\n')
        out = io.StringIO()
        values = {'agy':m.entity('Antigravity CLI','1.0'), 'python':m.entity('Python','3.14')}
        with redirect_stdout(out), redirect_stderr(io.StringIO()), patch.object(m,'run',side_effect=record), \
             patch.object(m,'snapshot',return_value=values), patch.object(m,'inventory',side_effect=AssertionError), \
             patch.object(support,'live_packages',return_value=available or {}):
            rc = m.main(['--json', *args])
        self.assertEqual(self.baseline.read_text(), '{"state":"success","results":{}}')
        self.assertFalse((self.state / 'last-check.json').exists())
        return rc, json.loads(out.getvalue())

    def test_invalid_requests_are_atomic(self):
        for args in (['--early'], ['--targets=agy cl'], ['--targets=agy unknownname'], ['--targets=--all']):
            rc, result = self.run_task(*args)
            self.assertNotEqual(rc, 0)
            self.assertIn('error',result)
        rc, report = self.run_task('--targets=agy grok')
        self.assertEqual(rc, 1)
        self.assertEqual(report['errors'], ['package-previews'])
        self.assertFalse(self.commands)

    def test_one_shot_and_report_isolation(self):
        rc, report = self.run_task('--targets=agy agy', '--early')
        self.assertEqual(rc, 0)
        self.assertEqual(report['targets'], ['agy'])
        self.assertEqual(list(report['results']['tools']['after']), ['agy'])
        self.assertEqual(len(self.commands), 1)
        self.assertEqual(self.commands.pop()[0][1:], ['upgrade','--global','--minimum-release-age','0s','agy','-y'])
        self.assertEqual(json.loads((self.state / 'last-targeted.json').read_text()), report)
        rc, report = self.run_task('--targets=agy')
        self.assertEqual(self.commands.pop()[0][1:], ['upgrade','--global','agy','-y'])
        self.assertNotIn('MISE_MINIMUM_RELEASE_AGE', m.ENV)

    def test_mixed_preview_scoped_native_and_early(self):
        rc, report = self.run_task('--check', '--early', '--targets=agy fzf', available={'brew:fzf': 'latest'})
        self.assertEqual(rc, 0)
        self.assertEqual(report['planned_changes'][0]['after'], '1.1')
        self.assertEqual(set(report['results']), {'tools','brew'})
        self.assertEqual(len(self.commands), 4)
        for argv, env in self.commands:
            self.assertEqual(env['MISE_MINIMUM_RELEASE_AGE'], '0s')
            if 'outdated' not in argv:
                self.assertIn('--dry-run', argv)
            if 'bootstrap' in argv:
                self.assertIn('brew:fzf',argv)
                self.assertNotIn('--manager',argv)

    def test_running_cask_uses_guarded_path(self):
        key = 'brew-cask:grok-build-app'
        with patch.object(m, 'cask_update', return_value={'state':'deferred-running-app'}) as update:
            rc, report = self.run_task('--early', '--targets=grok', available={key:{}})
        self.assertEqual(rc, 0)
        self.assertEqual(update.call_args.args[:2], (key,False))
        self.assertEqual(report['results'][key]['state'],'deferred-running-app')
        self.assertFalse(self.commands)

    def test_running_preview_explains_the_wait(self):
        from scripts import reporting
        key = 'brew-cask:grok-build-app'
        outcome = dict(state='update-available', vendor_check={'state':'update-available'},
                       plans=[dict(name='Grok Build', kind='version', before='1', after='2')])
        with patch.object(m, 'cask_update', return_value=outcome), patch.object(m, 'is_running', return_value=True):
            rc, result = self.run_task('--check', '--targets=grok', available={key:{}})
        self.assertEqual(rc, 0)
        self.assertIn('close the app', reporting.collect(result).waiting[0])
        self.assertFalse(reporting.collect(result).available)

    def test_failed_self_update_blocks_requested_tool_upgrades(self):
        with patch.object(m, 'run', side_effect=RuntimeError('install failed')) as cmd, redirect_stdout(io.StringIO()) as output:
            rc = m.main(['--json', '--targets=mise agy'])
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(output.getvalue())['results']['tools']['state'], 'blocked')
        self.assertEqual(cmd.call_count, 1)

    def test_early_backplane_still_excludes_prereleases(self):
        now = datetime.now(timezone.utc)
        releases = [dict(tag_name='v1.0.0', prerelease=False, draft=False, published_at=now.isoformat()),
                    dict(tag_name='v1.0.1', prerelease=True, draft=False, published_at=now.isoformat())]
        with patch.object(m.backplane_release,'github_json',return_value=releases):
            with self.assertRaises(ValueError):
                m.backplane_release.stable(now)
            self.assertEqual(m.backplane_release.stable(now, early=True), '1.0.0')


class Inventory(unittest.TestCase):
    def test_read_only_receipts(self):
        with tempfile.TemporaryDirectory() as d:
            prefix = Path(d)
            p = prefix / 'Caskroom/grok-build-app/1/.mise-cask.toml'
            p.parent.mkdir(parents=True)
            p.write_text('version="3.34.7,hash"\n')
            for live, state in [('3.36.19','app ahead'),('3.30.0','receipt ahead'),
                                ('3.34.7 (build 6)','match'),('3.4-beta','different')]:
                self.assertEqual(inv.receipt(prefix, 'brew-cask:grok-build-app', live)['status'], state)
            self.assertEqual(p.read_text(), 'version="3.34.7,hash"\n')

    def test_project_references_and_queued_versions(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d).resolve()
            state = home / '.local/state/mise/maintenance'
            state.mkdir(parents=True)
            project = home / 'code/sample'
            project.mkdir(parents=True)
            (project / 'rust-toolchain.toml').write_text('[toolchain]\nchannel="1.99.0"\n')
            (state.parent / 'tool-purgatory.json').write_text(json.dumps(
                {'entries':{'k':{'install_path':'/unused/path', 'remove_after':1800000000}}}))
            versions = {'rust':[dict(installed=True,active=False,install_path='/none',version='1.99.0')],
                        'agy':[dict(installed=True,active=False,install_path='/unused/path',version='1')]}
            rows = inv.retained(home, state, {}, MANIFEST, versions)
            self.assertEqual(inv.select(rows, ['sample'])[0]['projects'], ['code/sample'])
            self.assertIn('when idle', inv.detail(rows[1]))
            self.assertNotIn('None', inv.detail(rows[1]))
