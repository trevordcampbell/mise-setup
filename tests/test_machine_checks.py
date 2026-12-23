"""Native bootstrap drift and cache previews, without touching a real setup."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import machine_checks as checks


class BootstrapTests(unittest.TestCase):
    def setUp(self):
        self.status = {
            'tools': [{'tool': 'python', 'state': 'installed'}],
            'packages': {'brew': {'packages': [{'package': 'git', 'state': 'installed'}]}},
            'repos': [{'path': '/test/.config/mise', 'state': 'current'}],
            'launchd': {'agents': [{'name': 'maintenance', 'state': 'loaded'}]},
            'dotfiles': {'files': [{'target': '~/.zshrc', 'state': 'applied'}],
                         'edits': [{'path': '~/Library/Application Support/Code/User/settings.json',
                                    'state': 'applied'}]},
            'last_applied': {'only': ['dotfiles'], 'applied_at': '2026-12-23T05:21:44Z', 'user': 'unused'}
        }
        self.plan = {'summary': {'run': 1}, 'resources': [{'action': 'run', 'id': {'name': 'pre-packages'}}]}

    def result(self, status=0, plan=0):
        return checks.summarize_bootstrap(self.status, self.plan, status, plan, Path('/test'))

    def test_hooks_are_not_drift_or_a_full_apply(self):
        result = self.result()
        self.assertEqual(result['state'], 'healthy')
        self.assertIn('(dotfiles)', result['detail'])
        self.assertNotIn('user', result['last_applied'])
        self.assertEqual(result['counts']['edits'], 1)

    def test_partial_plan_does_not_hide_status_or_duplicate_repo(self):
        self.status['dotfiles']['edits'][0]['state'] = 'differs'
        self.status['dotfiles']['files'][0]['state'] = 'missing'
        self.status['launchd']['agents'][0]['state'] = 'not-loaded'
        self.status['repos'][0]['state'] = 'dirty'
        self.status['tools'][0]['state'] = 'missing'
        self.status['packages']['brew']['packages'][0]['state'] = 'missing'
        self.plan['resources'].append({'action': 'unknown', 'id': {'name': '/test/.config/mise'}})
        self.plan['summary']['unknown'] = 1
        result = self.result(1, 1)
        self.assertEqual(result['state'], 'warning')
        self.assertEqual(result['differences'], {
            'VS Code devcontainer repository': 'differs', '~/.zshrc': 'missing',
            'maintenance': 'not-loaded', '~/.config/mise': 'dirty',
            'python': 'missing', 'brew:git': 'missing'})

    def test_unhandled_or_failed_native_checks_never_pass(self):
        self.assertEqual(self.result(1)['state'], 'warning')
        with self.assertRaises(RuntimeError):
            self.result(0, 1)
        with self.assertRaises(RuntimeError):
            checks.summarize_bootstrap({}, {}, 0, 0, Path('/test'))


class CacheTests(unittest.TestCase):
    def test_preview_classifies_installer_age_without_deleting(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            folder = root / 'system-brew/casks'
            folder.mkdir(parents=True)
            files = [folder / f'test-app-{version}-abcdef123456-setup.zip' for version in (1, 2)]
            for ts, path in enumerate(files, 1):
                path.touch()
                os.utime(path, (ts, ts))
            Path(str(files[0]) + '.lock').touch()
            preview = '\n'.join([f'mise pruning {p}' for p in files] + ['mise cache pruned 2 files, 3 MiB'])
            with patch.object(checks, '_native', side_effect=[
                subprocess.CompletedProcess([], 0, str(root), ''),
                subprocess.CompletedProcess([], 0, '', preview)
            ]) as run:
                result = checks.cache('mise', root, {}, True)
            self.assertEqual(run.call_args.args[-1], '--dry-run')
            self.assertEqual(result['installers'], {'older': 1, 'latest_cached': 1})
            self.assertTrue(all(p.exists() for p in files))
            self.assertIn('Eligible', result['detail'])


@unittest.skipUnless(shutil.which('mise') and sys.platform == 'darwin', 'Mac with Mise required')
class NativeTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.home = Path(t.name).resolve()
        self.root = self.home / '.config/mise'
        self.root.mkdir(parents=True)
        self.mise = shutil.which('mise')
        self.env = dict(HOME=str(self.home), PATH=os.defpath, MISE_CACHE_DIR=str(self.home / 'cache'),
                        MISE_TRUSTED_CONFIG_PATHS=str(self.root))
        # Reuse exactly the managed fragment entries without the desktop install hooks.
        source = (ROOT / 'config.toml').read_text()
        cfg = tomllib.loads(source)
        age = cfg['settings']['cache_prune_age']
        self.assertEqual(age, '14d')
        self.entries = [line for line in source.splitlines() if line.startswith('"~/Library/Application Support/')]
        (self.root / 'config.toml').write_text(f'[settings]\ncache_prune_age = "{age}"\n[dotfiles]\n'
                                               + '\n'.join(self.entries) + '\n')
        (self.root / 'dotfiles').mkdir()
        shutil.copy(ROOT / 'dotfiles/devcontainers.json', self.root / 'dotfiles')

    def test_merge_preserves_comments_and_creates_missing_profile(self):
        folder = self.home / 'Library/Application Support'
        code = folder / 'Code/User/settings.json'
        grok = folder / 'Cursor/User/settings.json'
        code.parent.mkdir(parents=True)
        code.write_text('{\n  // Preserve my layout\n  "editor.fontSize": 14,\n  "dotfiles.repository": "old",\n}\n')
        def apply():
            subprocess.run([self.mise, 'dotfiles', 'apply', '-y'], env=self.env, cwd=self.home,
                           check=True, capture_output=True, timeout=30)
        apply()
        repo = 'https://github.com/trevordcampbell/dotfiles-devcontainer'
        self.assertEqual(json.loads(grok.read_text()), {'dotfiles.repository': repo})
        self.assertIn('// Preserve my layout', code.read_text())
        self.assertIn('"editor.fontSize": 14,', code.read_text())
        self.assertIn(repo, code.read_text())
        before = code.read_bytes(), grok.read_bytes()
        apply()
        self.assertEqual(before, (code.read_bytes(), grok.read_bytes()))

    def test_native_prune_only_removes_expired_fixture(self):
        root = self.home / 'cache'
        folder = root / 'system-brew/casks'
        folder.mkdir(parents=True)
        old, new = [folder / f'demo-{v}-abcdef123456-test.dmg' for v in (1, 2)]
        for path, days in [(old, 15), (new, 13)]:
            path.write_bytes(b'test')
            stamp = time.time() - days * 86400
            os.utime(path, (stamp, stamp))
        def run(preview):
            return checks.cache(self.mise, self.home, self.env, preview)
        self.assertEqual(Path(checks._native(self.mise, self.home, self.env, 'cache', 'path').stdout.strip()), root)
        self.assertEqual(run(True)['installers']['older'], 1)
        self.assertTrue(old.exists())
        self.assertEqual(run(False)['installers']['older'], 1)
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())
        self.assertEqual(run(True)['installers']['older'], 0)
