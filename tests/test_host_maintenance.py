"""Exercise maintenance safeguards without touching the host's apps or Rustup."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import json
import os
import tempfile
import threading
import unittest

from scripts import host_cleanup as cleanup, inventory_cache, maintenance as m, maintenance_support as support


class HostMaintenanceTests(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        self.home = Path(fixture.name).resolve()

    def test_scoped_desktop_downloads_disappear_on_failure(self):
        args = ['mise', 'bootstrap', 'packages', 'upgrade', 'brew-cask:sample']
        self.assertTrue(support.install_command(args))
        self.assertFalse(support.install_command(args + ['--dry-run']))
        self.assertFalse(support.install_command(['mise', 'upgrade', '--global']))
        env = {'HOME': str(self.home)}
        with self.assertRaises(RuntimeError), support.desktop_cache() as scope:
            self.assertIsNone(scope['root'])
            first = support.app_env(env)
            self.assertEqual(first, support.app_env(env))
            self.assertEqual(first['MISE_DOWNLOAD_CACHE'], 'false')
            folder = Path(first['MISE_CACHE_DIR'])
            (folder / 'test.dmg').write_bytes(b'download')
            raise RuntimeError('failed installation')
        self.assertFalse(folder.exists())
        self.assertEqual(support.app_env(env), env)
        self.assertNotIn('MISE_CACHE_DIR', env)

    def test_vendor_prefetch_is_concurrent_and_skips_mounts(self):
        gate = threading.Barrier(2, timeout=5)

        def fetch(name):
            gate.wait()
            return name

        keys = ['a', 'b', 'brew-cask:spotify', 'brew-cask:zoom', 'brew-cask:orbstack']
        with support.metadata(keys, keys, fetch) as pending:
            self.assertEqual([future.result()[0] for future in pending.values()], ['a', 'b'])

    def test_only_effective_declared_packages_are_handled(self):
        names = ['brew-cask:a', 'brew-cask:tap/vendor/b', 'brew-cask:c', 'brew-cask:d']
        config = dict(
            vars=dict(host_maintenance=True), bootstrap=dict(packages=dict.fromkeys(names, 'latest'))
        )
        rows = [
            {'package': 'a', 'state':'installed'},
            {'package': 'b', 'state':'missing'},
            {'package': 'c', 'desired_state': 'absent', 'state':'absent'},
            {'package': 'other', 'state':'installed'},
        ]
        local = self.home/'.config/mise/config.local.toml'
        local.parent.mkdir(parents=True)
        local.write_text('[bootstrap.packages]\n"brew-cask:d" = { skip = true }\n')
        status = json.dumps({'brew-cask': {'packages': rows}})
        with patch.object(
            support.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout=status)
        ):
            actual = support.live_packages('mise', self.home, {}, config)
        self.assertEqual(list(actual), names[:2])

    def test_only_generated_app_declarations_are_ignored_in_package_previews(self):
        config = self.home / 'pymol/config.toml'
        config.parent.mkdir()
        config.write_text('[bootstrap.packages."macos-app:pymol"]\nversion="1"\n')
        self.assertEqual(cleanup.preview_env(self.home, {})['MISE_IGNORED_CONFIG_PATHS'], str(config))
        config.write_text('[tools]\nrust="1.100"')
        with self.assertRaises(ValueError):
            cleanup.preview_env(self.home, {})

    def test_open_replaced_and_hard_linked_archives_survive(self):
        selected = {}
        paths = [self.home / name for name in ('open', 'replaced', 'shared', 'eligible')]
        for file in paths:
            file.write_bytes(b'installer')
            stat = file.stat()
            selected[file] = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)
        paths[1].write_bytes(b'new installer')
        os.link(paths[2], self.home / 'link')
        result = SimpleNamespace(stdout='n' + str(paths[0]) + '\n', returncode=0, stderr='')
        with patch.object(cleanup.subprocess, 'run', return_value=result):
            self.assertEqual(cleanup.remove_archives(selected), 9)
        self.assertEqual([p.exists() for p in paths], [True, True, True, False])

    def test_rust_policy_retains_project_versions_and_nonstandard_targets(self):
        target = 'aarch64-apple-darwin'
        versions = ['1.100.0', '1.99.0', '1.98.0', '1.97.0', '1.96.0']
        names = [v + '-' + target for v in versions]
        cargo = self.home / '.cargo/bin'
        cargo.mkdir(parents=True)
        (cargo / 'rustup').touch()
        project = self.home / 'code/project'
        project.mkdir(parents=True)
        (project / 'rust-toolchain.toml').write_text('[toolchain]\nchannel="1.98.0"')
        folder = self.home / '.local/share/mise/installs/rust'
        folder.mkdir(parents=True)
        for name, version in zip(names, versions):
            (self.home / '.rustup/toolchains' / name).mkdir(parents=True)
            (folder / version).symlink_to(cargo)

        def query(args, *a):
            if args[1] in ('show', 'default'):
                return names[0]
            if args[1] == 'component':
                components = ['rustc', 'cargo', 'rust-std', 'clippy', 'rustfmt', 'rust-docs']
                if args[-1] == names[3]:
                    components.append('wasm')
                return '\n'.join(c + '-' + target for c in components)
            return ''

        with (
            patch.object(cleanup, 'run', side_effect=query),
            patch.object(cleanup.time, 'time', return_value=10**10),
        ):
            result = cleanup.rust_plan(self.home, self.home / 'state', {}, dict(rust=names))
            self.assertEqual(
                list(result.values()),
                [
                    'active or default',
                    'recent rollback',
                    'project pin or override',
                    'custom components or targets',
                    'eligible',
                ],
            )
            with patch.object(cleanup, 'project_pins', side_effect=PermissionError):
                self.assertNotIn(
                    'eligible',
                    cleanup.rust_plan(self.home, self.home / 'state', {}, dict(rust=names)).values(),
                )

    def test_evidence_is_invalidated_and_corruption_heals(self):
        cache, root, scanner = [self.home / name for name in ('cache', 'tool', 'scanner')]
        root.mkdir()
        scanner.write_text('1')
        binary = root / 'program'
        binary.write_bytes(b'1')

        def stage(root, dest, cargo):
            item = dest / 'recovered-0.cdx.json'
            item.write_bytes(binary.read_bytes())
            return {item: ('binary paths (partial)', 'program')}, []

        def scan():
            dest = Path(tempfile.mkdtemp(dir=self.home))
            sources, errors, reused = inventory_cache.cached_stage(
                cache, root, dest, None, scanner, __file__, stage
            )
            self.assertEqual(errors, [])
            self.assertEqual(next(iter(sources)).read_bytes(), binary.read_bytes())
            return reused

        self.assertFalse(scan())
        self.assertTrue(scan())
        next(cache.glob('*.json')).write_text('{}')
        self.assertFalse(scan())
        self.assertTrue(scan())
        scanner.write_text('2.0')
        self.assertFalse(scan())
        binary.write_bytes(b'3.0')
        self.assertFalse(scan())

    def test_failed_collection_is_never_cached(self):
        stage = Mock(return_value=({}, ['unavailable']))
        for _ in range(2):
            self.assertFalse(
                inventory_cache.cached_stage(
                    self.home / 'cache', self.home, self.home, None, __file__, __file__, stage
                )[2]
            )
        self.assertEqual(stage.call_count, 2)

    def test_completions_recover_from_edits(self):
        exe = self.home / 'mise'
        exe.touch()
        directory = self.home / '.local/share/zsh/site-functions'
        directory.mkdir(parents=True)

        def generate():
            for name in ('_codex', '_mise'):
                (directory / name).write_text('ok')

        refresh = Mock(side_effect=generate)

        def execute():
            support.completions(exe, self.home, self.home, {}, refresh, m.atomic_write)

        with patch.object(support.subprocess, 'check_output', return_value=str(exe)):
            execute()
            execute()
            refresh.assert_called_once()
            (directory / '_codex').write_text('modified')
            execute()
            self.assertEqual(refresh.call_count, 2)

    def test_focused_reports_do_not_change_full_run(self):
        saved = self.home / 'last-run.json'
        saved.write_text('{}')
        for fast, apply in [(True, False), (False, False), (False, True)]:
            command = Mock(return_value=None)
            args = SimpleNamespace(fast=fast, security=not fast, apply=apply)
            with (
                patch.object(m, 'STATE', self.home),
                patch.object(m, 'snapshot', return_value={}),
                patch.object(m, 'refresh_completions', return_value={'state': 'current'}),
                patch.object(m, 'audit_tools', return_value={'state': 'clear'}) as audit,
                patch.object(
                    m.dependency_audit, 'scan', return_value={'state': 'clear', 'owners': {}}
                ) as scan,
            ):
                self.assertEqual(m.focused_run(args, Mock(), command, Mock()), 0)
                self.assertEqual(audit.called, not fast)
                self.assertEqual(scan.called, not fast)
                self.assertEqual(saved.read_text(), '{}')
                if apply:
                    self.assertEqual(
                        command.call_args.args[0][1:], ['upgrade', '--global', '--vulnerable', '-y']
                    )
                elif not fast:
                    command.assert_not_called()
                self.assertTrue((self.home / ('last-fast.json' if fast else 'last-security.json')).exists())

    def test_success_exit_with_a_failed_row_blocks_all_cleanup(self):
        config = dict(vars=dict(host_maintenance=True), bootstrap=dict(packages={
            'brew-cask:tap/vendor/codexbar': 'latest', 'brew-cask:good': 'latest', 'brew:lib': 'latest'}))
        response = {'brew-cask': {'packages': [
            dict(package='codexbar',state='error',reason='rate limited'),
            dict(package='good',state='installed')]},
            'brew': {'packages': [dict(package='lib',state='installed')]}}
        proc = SimpleNamespace(returncode=0,stdout=json.dumps(response))
        with patch.object(support.subprocess,'run',return_value=proc), \
                patch.object(cleanup,'run',return_value=str(self.home/'Library/Caches/mise')) as invoked, \
                patch.object(cleanup,'remove_archives') as remove:
            with self.assertRaisesRegex(support.IncompleteInventory, 'codexbar.*rate limited') as raised:
                cleanup.cleanup('mise',self.home,self.home,{},config,True)
            self.assertEqual(raised.exception.confirmed,{'brew-cask:good':'latest'})
            remove.assert_not_called()
            invoked.assert_called_once()
            response['brew-cask']['packages'].pop(0)
            proc.stdout = json.dumps(response)
            with self.assertRaisesRegex(support.IncompleteInventory, 'no status'):
                support.live_packages('mise',self.home,{},config)

    def test_duplicate_status_withdraws_a_previously_confirmed_package(self):
        config = dict(vars=dict(host_maintenance=True), bootstrap=dict(packages={
            'brew-cask:tap/vendor/app': 'latest'}))
        response = {'brew-cask': {'packages': [
            dict(package='app', state='installed'),
            dict(package='tap/vendor/app', state='error')]}}
        proc = SimpleNamespace(returncode=0, stdout=json.dumps(response))
        with patch.object(support.subprocess, 'run', return_value=proc):
            with self.assertRaisesRegex(support.IncompleteInventory, 'duplicate status') as raised:
                support.live_packages('mise', self.home, {}, config)
        self.assertEqual(raised.exception.confirmed, {})

    def test_disabled_package_excluded_from_snapshot(self):
        override = self.home/'.config/mise/config.local.toml'
        override.parent.mkdir(parents=True)
        override.write_text('[bootstrap.packages]\n"brew-cask:music" = { skip = true }\n')
        manifest = dict(vars=dict(host_maintenance=True), bootstrap=dict(packages={
            'brew-cask:music':'latest','brew:git':'latest'}))
        filtered = support.selected_manifest(self.home,manifest)
        self.assertEqual(list(filtered['bootstrap']['packages']),['brew:git'])
        self.assertEqual(len(manifest['bootstrap']['packages']),2)

    def test_audits_overlap_and_keep_log_output_separate(self):
        import io
        barrier = threading.Barrier(2,timeout=4)
        output = io.StringIO()
        def audit(log,console):
            barrier.wait()
            log.write('version check\n')
            return {'state':'clear'}
        def scan(mise,home,env,log,**kwargs):
            barrier.wait()
            log.write('dependency scan\n')
            return {'state':'clear','owners':{}}
        stages = {}
        def stage(name, action):
            stages[name] = action()
        with patch.object(m,'audit_tools',side_effect=audit), patch.object(m.dependency_audit,'scan',side_effect=scan):
            m.run_audits(stage,output,Mock())
        self.assertEqual(output.getvalue(), 'version check\ndependency scan\n')
        self.assertEqual(list(stages),['audit','dependency-audit'])

    def test_health_distinguishes_latest_scan_from_scheduler(self):
        def report(origin,day,count,state='clear'):
            return dict(finished_at=f'2026-12-{day}T00:00:00+00:00', origin=origin,results={
                'audit': {'state':state,'vulnerabilities':[]},
                'dependency-audit':{'state':state,'match_count':count}})
        with patch.object(m,'STATE',self.home), patch.object(m,'health',side_effect=lambda:dict(state='healthy',checks={})):
            console=Mock(json_output=True)
            (self.home/'last-run.json').write_text(json.dumps(report('scheduled',11,90)))
            (self.home/'last-check.json').write_text(json.dumps(report('preview',12,89)))
            (self.home/'last-security.json').write_text(json.dumps(report('security',13,87)))
            self.assertEqual(m.show_health(console),0)
            newest=json.loads(console.say.call_args.args[0])
            self.assertEqual(newest['latest_security_assessment']['origin'],'security')
            self.assertEqual(newest['latest_dependency_audit']['match_count'],87)
            (self.home/'last-check.json').write_text(json.dumps(report('preview',14,0,'failed')))
            self.assertEqual(m.show_health(console),1)
            failed=json.loads(console.say.call_args.args[0])
            self.assertEqual(failed['latest_dependency_audit']['match_count'],87)
            self.assertIn('security-scan',failed['checks'])

    def test_credential_helper_only_uses_gh_for_github_and_handles_first_boot(self):
        import subprocess
        helper = Path(__file__).resolve().parents[1]/'scripts/mise-github-credential.sh'
        def invoke(host):
            return subprocess.check_output(['sh',str(helper)],env={
                'HOME':str(self.home),'PATH':'/bin:/usr/bin','MISE_CREDENTIAL_HOST':host},text=True)
        self.assertEqual(invoke('github.com'),'')
        cli=self.home/'.local/share/mise/installs/gh/latest/gh_fixture_macOS_arm64/bin/gh'
        cli.parent.mkdir(parents=True)
        cli.write_text('#!/bin/sh\ntest "$GH_PROMPT_DISABLED" = 1 && echo "$@"\n')
        cli.chmod(0o700)
        self.assertEqual(invoke('other.invalid'),'')
        self.assertEqual(invoke('github.com').strip(),'auth token --hostname github.com')

    def test_fast_mode_stops_if_mise_update_fails(self):
        command=Mock(side_effect=RuntimeError('updater unavailable'))
        args=SimpleNamespace(fast=True,security=False,apply=False)
        with patch.object(m,'STATE',self.home),patch.object(m,'snapshot',return_value={}):
            self.assertEqual(m.focused_run(args,Mock(),command,Mock()),1)
        command.assert_called_once()
        self.assertEqual(json.loads((self.home/'last-fast.json').read_text())['results']['tools']['state'],'blocked')
