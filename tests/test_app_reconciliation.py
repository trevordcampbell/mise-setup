"""Use disposable apps, receipts and symlinks, never the real Caskroom."""
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import plistlib
import tempfile
import unittest
from unittest.mock import patch

from scripts import (app_ownership as ownership, app_versions as versions, maintenance as m,
                     managed_inventory as inventory, reporting, terminal_runtime)


KEY = 'brew-cask:grok-build-app'
STAMP = datetime.now(timezone.utc).isoformat()


class Ownership(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.prefix = self.home / 'prefix'
        self.apps = self.home / 'Applications'
        self.app = self.apps / 'Grok Build.app'
        self.info = self.app / 'Contents/Info.plist'
        self.program = self.app / 'Contents/Resources/app/bin/grok-build'
        self.program.parent.mkdir(parents=True)
        self.info.write_bytes(plistlib.dumps(dict(CFBundleIdentifier=ownership.APPS[KEY][1],
                                                 CFBundleShortVersionString='3.36.19')))
        self.program.write_bytes(b'fixture')
        self.program.chmod(0o755)
        self.bin = self.prefix / 'bin/grok-build'
        self.bin.parent.mkdir(parents=True)
        self.root = self.prefix / 'Caskroom/grok-build-app/3.34.7'
        self.inner = self.root / 'bin/grok-build'
        self.inner.parent.mkdir(parents=True)
        self.inner.symlink_to(self.program)
        self.receipt = self.root / '.mise-cask.toml'
        self.digest = hashlib.sha256(os.fsencode(self.inner)).hexdigest()
        self.original = f'''schema_version = 3
version = "3.34.7"
auto_updates = true
apps = ["{self.app}"]
metadata_only_apps = ["{self.app}"]
binaries = ["{self.bin}"]
[[targets]]
path = "{self.bin}"
[targets.fingerprint]
kind = "symlink"
digest = "{self.digest}"
'''
        self.receipt.write_text(self.original)
        self.native = dict(state='missing', desired_state='present', package='grok-build-app')

    def check(self, repair=False):
        return ownership.check(self.prefix, self.apps, KEY, native=self.native, repair=repair)

    def test_missing_launcher_repairs_only_on_apply_and_preserves_receipt(self):
        self.assertEqual(self.check()['state'], 'repair-required')
        self.assertFalse(self.bin.exists())
        self.assertEqual(self.check(True)['repaired'], ['grok-build'])
        self.assertEqual(self.bin.readlink(), self.inner)
        self.assertTrue(self.bin.samefile(self.program))
        self.assertNotIn('repaired', self.check(True))
        self.assertEqual(self.original, self.receipt.read_text())
        self.assertEqual(ownership.health(self.prefix, self.apps, [KEY])['state'], 'healthy')

    def test_foreign_occupied_redirected_or_stale_links_are_never_replaced(self):
        self.native['managed_by'] = 'homebrew'
        self.assertEqual(self.check(True)['state'], 'repair-required')
        self.assertFalse(self.bin.exists())
        self.native.pop('managed_by')
        self.bin.write_text('my file')
        self.assertEqual(self.check(True)['state'], 'repair-required')
        self.assertEqual(self.bin.read_text(), 'my file')
        self.bin.unlink()
        self.bin.symlink_to(self.home / 'missing')
        self.assertEqual(self.check(True)['state'], 'repair-required')
        self.assertEqual(self.bin.readlink(), self.home / 'missing')
        self.bin.unlink()
        self.inner.unlink()
        self.inner.symlink_to('/bin/sh')
        self.assertEqual(self.check(True)['state'], 'repair-required')
        self.assertFalse(os.path.lexists(self.bin))

    def test_ambiguous_modified_or_malformed_receipts_fail_closed(self):
        for broken in ('invalid', self.original.replace(self.digest,'0'*64),
                       self.original.replace('3.34.7','3.37.0'), self.original.replace('Grok Build','New App')):
            self.receipt.write_text(broken)
            self.assertEqual(self.check(True)['state'], 'repair-required')
            self.assertFalse(os.path.lexists(self.bin))
        self.receipt.write_text(self.original)
        other = self.root.parent / '3.32.0/.mise-cask.toml'
        other.parent.mkdir()
        other.write_text(self.original)
        self.assertEqual(self.check(True)['state'], 'repair-required')
        self.assertFalse(os.path.lexists(self.bin))

    def test_conflicting_bundle_or_missing_executable_blocks_repairs(self):
        self.program.chmod(0o644)
        self.assertEqual(self.check(True)['state'], 'repair-required')
        self.program.chmod(0o755)
        self.info.write_bytes(plistlib.dumps(dict(CFBundleIdentifier='wrong')))
        self.assertEqual(self.check(True)['state'], 'repair-required')
        self.assertFalse(os.path.lexists(self.bin))

    def test_link_creation_race_does_not_overwrite_existing_path(self):
        link = os.symlink
        def race(*args, **kwargs):
            self.bin.write_text('someone else')
            link(*args, **kwargs)
        with patch.object(os, 'symlink', side_effect=race):
            self.assertEqual(self.check(True)['state'], 'repair-required')
        self.assertEqual(self.bin.read_text(), 'someone else')

    def test_only_clean_opted_in_first_adoption_keeps_the_native_path(self):
        self.receipt.unlink()
        with patch.multiple(m, PREFIX=self.prefix, APPLICATIONS=self.apps):
            def prepare(adopt):
                return m.prepare_app(KEY, self.native, {}, True, dict(adopt=adopt))['state']
            self.assertEqual(prepare(True), 'repair-required')
            self.root.parent.rename(self.home / 'backup')
            self.assertEqual(prepare(False), 'repair-required')
            self.assertEqual(prepare(True), 'adoptable')
            self.info.write_bytes(plistlib.dumps(dict(CFBundleIdentifier='wrong')))
            with self.assertRaisesRegex(ValueError, 'identifier'):
                prepare(True)

    def test_undetermined_or_unwanted_native_state_blocks_launcher_changes(self):
        for state, desired in [('missing','absent'), ('version-mismatch','present'), ('error','present')]:
            self.native.update(state=state, desired_state=desired, managed_by='mise')
            self.assertEqual(self.check(True)['state'], 'repair-required')
            self.assertFalse(os.path.lexists(self.bin))

    def test_real_dispatch_and_native_status_in_disposable_prefix(self):
        state = self.home / 'state'
        cfg = self.home / 'config.toml'
        cfg.write_text('[vars]\nhost_maintenance=true\n[bootstrap.packages]\n"brew-cask:grok-build-app"="latest"')
        native = dict(**{'brew-cask':{'packages':[self.native]}})
        response = type('Status', (), dict(returncode=0, stdout=json.dumps(native)))
        after = dict(state='current', vendor_check=dict(state='current', installed='3.36.19',available='3.36.19'))
        with patch.multiple(m, HOME=self.home, CONFIG=cfg, PREFIX=self.prefix, APPLICATIONS=self.apps,
                            STATE=state, LOG=self.home/'log'), patch.object(m.subprocess,'run',return_value=response), \
                patch.object(m,'cask_update',return_value=after) as updater, \
                patch.object(versions,'catalogue',return_value={KEY:dict(version='3.36.19',checked_at=STAMP)}):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(m.main(['--check','--targets=grok','--json']),1)
            updater.assert_not_called()
            self.assertFalse(self.bin.exists())
            with redirect_stdout(io.StringIO()) as result:
                self.assertEqual(m.main(['--targets=grok','--json']),0)
            data = json.loads(result.getvalue())
            self.assertEqual(data['changes'][0]['kind'],'launcher')
            self.assertEqual(data['results'][KEY]['app_status']['state'],'current')
            self.assertEqual(self.receipt.read_text(),self.original)
            self.assertTrue(self.bin.samefile(self.program))


class Reconciliation(unittest.TestCase):
    def run_check(self, *, receipt='app ahead', vendor='current', cask='3.36.19', deferred=False,
                  installed='3.36.19', self_updating=True, checked=STAMP):
        result = dict(state='deferred-running-app' if deferred else vendor,
                      vendor_check=dict(state=vendor, checked_at=checked,
                                        available='3.37.7' if vendor=='update-available' else '3.36.19'),
                      after={'app':dict(value='3.36.19')})
        return versions.reconcile(KEY, installed, dict(status=receipt),
                                  dict(state='verified', self_updating=self_updating),
                                  dict(version=cask,checked_at=STAMP), result, STAMP)

    def test_healthy_drift_deferred_and_exceptional_states(self):
        self.assertEqual(self.run_check()['state'],'current')
        self.assertEqual(self.run_check(cask='3.35.0')['state'],'current')
        self.assertEqual(self.run_check(cask='3.37.7')['state'],'review')
        self.assertEqual(self.run_check(vendor='update-available')['state'],'update-available')
        self.assertEqual(self.run_check(vendor='update-available',deferred=True)['state'],'deferred')
        self.assertEqual(self.run_check(receipt='receipt ahead')['state'],'review')
        self.assertEqual(self.run_check(receipt='unknown')['state'],'repair-required')
        self.assertEqual(self.run_check(self_updating=False)['state'],'review')
        self.assertEqual(self.run_check(cask=None)['state'],'unverified')
        self.assertEqual(self.run_check(installed='3.37.1')['state'],'unverified')
        stale = (datetime.now(timezone.utc) - timedelta(days=4)).isoformat()
        self.assertEqual(self.run_check(checked=stale)['state'],'unverified')

    def test_no_old_success_when_newer_failed_check_exists(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp)
            start = datetime.now(timezone.utc) - timedelta(hours=1)
            for name, ts, status in [('run',start.isoformat(),'current'),('targeted',STAMP,'failed')]:
                (state/f'last-{name}.json').write_text(json.dumps(dict(finished_at=ts,results={KEY:dict(state=status)})))
            self.assertEqual(versions.saved_results(state)[KEY][1]['state'],'failed')

    def test_vendor_observation_must_describe_the_last_installed_release(self):
        self.assertTrue(versions.same_release('opera', '142.0 (build 142.0.1.2)', '142.0.1.2'))
        self.assertTrue(versions.same_release('iterm2', '3.7', '3.7 (build 3.7)'))
        self.assertTrue(versions.same_release('slack', '4.5 (build 42)', '4.5'))
        self.assertFalse(versions.same_release('chatgpt', '4.5 (build 42)', '4.5 (build 40)'))
        row = versions.reconcile(KEY, '3.37.7', dict(status='match'), dict(state='verified'),
                                 dict(version='3.37.7'), dict(state='current',
                                 vendor_check=dict(state='current',installed='3.36.19'),
                                 after={'app':dict(value='3.37.7')}), STAMP)
        self.assertEqual(row['state'], 'unverified')

    def test_version_formats(self):
        self.assertEqual(versions.compare('opera','142.0 (build 142.0.3.4)','142.0.3.4')['status'],'match')
        self.assertEqual(versions.compare('orbstack','2.3.2 (build 30)','2.3.2,31')['status'],'receipt ahead')
        self.assertEqual(versions.compare('github','5.0.1','5.0.1-deadbeef')['status'],'match')
        self.assertEqual(versions.compare('t3-code@nightly','0.1.19-nightly.20261229.6992',
                                        '0.1.19-nightly.20261230.7005')['status'],'receipt ahead')
        self.assertEqual(versions.compare('claude','unknown','3.4.5')['status'],'different')

    def test_cached_index_matches_source_and_architecture(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            folder = home/'Library/Caches/mise/system-brew/api'
            folder.mkdir(parents=True)
            data = json.dumps(dict(token='grok-build-app', tap='homebrew/cask', version='3.0.1',
                                   variations={'arm64_sonoma':dict(version='3.0.2')}))
            source = folder/'cask.json'
            source.write_text('['+data+']')
            index = dict(version=1, source_size=len(data)+2, source_mtime_ns=source.stat().st_mtime_ns,
                         casks={'grok-build-app':[1,len(data)]})
            (folder/'cask.index.json').write_text(json.dumps(index))
            with patch.object(versions.platform,'mac_ver',return_value=('14.6',None,None)), \
                    patch.object(versions.platform,'machine',return_value='arm64'):
                self.assertEqual(versions.catalogue(home)[KEY]['version'],'3.0.2')
                source.write_text('[]')
                self.assertEqual(versions.catalogue(home),{})

    def test_expected_drift_stays_in_details(self):
        item = dict(name='Grok Build',group='Apps',value='3.36.19',key=KEY,slug='grok-build',
                    receipt=dict(status='app ahead', display='3.34.7',version='3.34.7'),
                    app_status=self.run_check())
        result = dict(state='current',receipt=item['receipt'],app_status=item['app_status'])
        report = dict(results={KEY:result}, targets=['grok-build'])
        self.assertEqual(inventory.detail(item),'')
        self.assertIn('receipt 3.34.7',inventory.detail(item,True))
        self.assertFalse(reporting.collect(report).notes)
        self.assertTrue(reporting.collect(report,True).notes)
        ui = terminal_runtime.load()
        if ui:
            out = io.StringIO()
            ui.inventory(ui.terminal(out),[item],{'Apps':1},{},True)
            self.assertNotIn('◇',out.getvalue())
            self.assertNotIn('receipt',out.getvalue())
        item['app_status'] = self.run_check(receipt='receipt ahead')
        self.assertIn('Receipt newer', inventory.detail(item))
