"""Host rollout checks. Never edit the user's repository or select a Rust toolchain."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import tempfile
import tomllib
import unittest
from unittest.mock import Mock, patch

from scripts import maintenance as m


class RolloutTests(unittest.TestCase):
    def test_only_successful_recent_matching_reconciliations_can_be_reused(self):
        apply = Mock()
        with patch.object(m, 'setup_signature', return_value='A') as signature:
            first = m.reconcile_setup(None, {}, False, apply)
            saved = dict(state='success', results=dict(setup=first))
            repeat = m.reconcile_setup(saved, {}, False, apply)
            self.assertEqual(repeat['mode'], 'reused')
            self.assertEqual(repeat['reconciled_at'], first['reconciled_at'])
            apply.assert_called_once()
            self.assertEqual(m.reconcile_setup(saved, {}, True, apply)['mode'], 'full')
            self.assertEqual(m.reconcile_setup(dict(saved, state='failed'), {}, False, apply)['mode'], 'full')
            signature.return_value = 'B'
            self.assertEqual(m.reconcile_setup(saved, {}, False, apply)['mode'], 'full')
            signature.return_value = 'A'
            first['reconciled_at'] = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
            self.assertEqual(m.reconcile_setup(saved, {}, False, apply)['mode'], 'full')
            signature.side_effect = OSError('unavailable')
            self.assertIsNone(m.reconcile_setup(saved, {}, True, apply)['signature'])

    def test_retained_findings_never_select_active_upgrades(self):
        rows = [dict(tool='rust', version=v) for v in ['1.99.0', '1.101.0']]
        versions = [dict(row, active=i == 1, installed=True) for i, row in enumerate(rows)]
        audit = dict(unchecked=rows.copy(), vulnerabilities=[])
        def component(name, retained=None):
            return dict(version=retained or '1.101.0', commit='a'*40)
        def repository(repo, evidence, findings, fetch):
            fetch(repo)
            if repo == 'rust' and evidence['version'] == '1.99.0':
                findings.append(dict(tool=repo, version=evidence['version'], id='example'))
        with patch.object(m, 'read_command', return_value=json.dumps(dict(rust=versions))), \
                patch.object(m, 'rust_component', side_effect=component), \
                patch.object(m, 'cargo_crate_version', return_value='0.100.0'), \
                patch.object(m, 'json_url', return_value=[]) as fetch, \
                patch.object(m, 'rust_repository_audit', side_effect=repository):
            m.audit_installed(audit)
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(audit['unchecked'], [])
        self.assertEqual(audit['vulnerabilities'], [])
        self.assertEqual(audit['inactive_vulnerabilities'][0]['rust_toolchain'], '1.99.0')
        self.assertEqual(audit['rust_checks']['rust']['version'], '1.101.0')

    def test_retained_lookup_never_installs(self):
        with patch.object(m, 'read_command', side_effect=RuntimeError('missing')) as read:
            with self.assertRaises(RuntimeError):
                m.rust_component('rustc', '1.99.0')
            self.assertEqual(read.call_args.args[0][1:], ['which', '--toolchain', '1.99.0', 'rustc'])
            with self.assertRaises(ValueError):
                m.rust_component('cargo', '--install')
            read.assert_called_once()

    def test_cargo_metadata_reuse_is_commit_specific(self):
        item = dict(state='checked', commit='a'*40, crate_version='0.98.1')
        last = dict(results=dict(audit=dict(inactive_rust_checks={'1.97.0': dict(cargo=item)})))
        with patch.object(m, 'load_report', return_value=last), patch.object(m, 'urlopen', side_effect=OSError) as fetch:
            self.assertEqual(m.cargo_crate_version('a'*40), '0.98.1')
            fetch.assert_not_called()
            with self.assertRaises(OSError):
                m.cargo_crate_version('b'*40)

    def test_promotion_and_adoption_are_distinct(self):
        with patch.object(m, 'read_command', side_effect=['a', '', 'a refs/heads/verified\nb refs/heads/main']):
            self.assertEqual(m.verified_release()['state'], 'healthy')
        with patch.object(m, 'read_command', side_effect=['a', '', 'b refs/heads/verified\nb refs/heads/main']):
            self.assertIn('setup:sync', m.verified_release()['detail'])

    def test_helper_configuration_is_idempotent(self):
        task = tomllib.loads((Path(__file__).resolve().parents[1] / 'config.toml').read_text())['tasks']['github:credentials']
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            repo = home / '.config/mise'
            repo.mkdir(parents=True)
            env = dict(HOME=temp, PATH=os.environ['PATH'], GIT_CONFIG_NOSYSTEM='1')
            subprocess.run(['git', 'init', '-q'], env=env, cwd=repo, check=True)
            files = [home / '.gitconfig', repo / '.git/config']
            def apply():
                subprocess.run(['sh', '-ec', task['run']], check=True, env=env, cwd=home)
                return [p.stat().st_mtime_ns for p in files]
            self.assertEqual(apply(), apply())
            self.assertEqual(files[0].read_text().count('gh auth git-credential'), 1)
