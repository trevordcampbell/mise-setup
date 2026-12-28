"""Verification policy uses the complete repository delta and trusted GitHub data."""
from datetime import datetime, timezone
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import verification as policy


class ScopeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(temp.name)
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.name', 'Test')
        self.git('config', 'user.email', 'test@localhost')
        self.commit('README.md', 'before')
        self.git('update-ref', 'refs/remotes/origin/verified', 'HEAD')

    def git(self, *args):
        return subprocess.check_output(['git', *args], text=True).strip()

    def commit(self, file, text):
        path = Path(file)
        path.parent.mkdir(exist_ok=True)
        path.write_text(text)
        self.git('add', '--all')
        self.git('commit', '-qm', 'change')

    def mode(self, event='push', actor='owner', inputs=None):
        return policy.choose(event, actor, 'owner/repo', inputs or {}, self.git('rev-parse', 'HEAD'))[0]

    def test_full_unpublished_delta_including_earlier_host_change(self):
        self.assertEqual(self.mode(), 'full')
        self.commit('scripts/cli_output.py', 'portable')
        self.assertEqual(self.mode(), 'portable')
        self.assertEqual(self.mode('pull_request'), 'portable')
        self.commit('config.toml', 'host')
        self.commit('README.md', 'docs')
        self.assertEqual(self.mode(), 'full')
        self.git('update-ref', 'refs/remotes/origin/verified', 'HEAD~1')
        self.assertEqual(self.mode(), 'portable')

    def test_unknown_removed_and_mode_changes_need_mac(self):
        self.commit('other.py', 'unknown')
        self.assertEqual(self.mode(), 'full')
        Path('other.py').unlink()
        self.commit('README.md', 'new')
        self.assertEqual(self.mode(), 'portable')
        Path('README.md').unlink()
        Path('README.md').symlink_to('other')
        self.git('add', '--all')
        self.git('commit', '-qm', 'symlink')
        self.assertEqual(self.mode(), 'full')
        Path('README.md').unlink()
        self.commit('tests/test_reporting.py', 'new')
        self.assertEqual(self.mode(), 'full')

    def test_forced_full_and_missing_comparison(self):
        self.commit('README.md', 'new')
        for event in ['schedule', 'workflow_dispatch', 'unexpected']:
            self.assertEqual(self.mode(event), 'full')
        self.assertEqual(self.mode('pull_request', policy.BOT), 'full')
        self.assertEqual(self.mode('workflow_dispatch', policy.MERGER, {'published': True}), 'full')
        with patch.object(policy, 'git', side_effect=OSError):
            self.assertEqual(self.mode(), 'full')
        for name in ('portable', 'full', 'reused', 'unknown'):
            jobs = policy.matrix(name)['include']
            self.assertEqual({j['python'] for j in jobs if j['os'].startswith('ubuntu')}, {'3.11', '3.15'})
            self.assertEqual(policy.MAC in jobs, name not in ('portable', 'reused'))


class ReuseTests(unittest.TestCase):
    repo = 'owner/repo'
    base, head, merged, tested, tree = [c*40 for c in 'abcde']
    path = '.github/workflows/verify.yml'

    def setUp(self):
        prefix = 'repos/' + self.repo
        self.now = datetime.now(timezone.utc)
        stamp = self.now.isoformat()
        location = dict(full_name=self.repo)
        branch = 'dependabot/github_actions/group'
        run = self.run_info = dict(head_sha=self.head, event='pull_request', status='completed',
            actor=dict(login=policy.BOT), head_branch=branch, head_repository=location,
            conclusion='success', path=self.path)
        pr = self.pr = dict(head=dict(sha=self.head, ref=branch, repo=location),
            base=dict(sha=self.base, ref='main', repo=location), merged=True, merge_commit_sha=self.merged,
            merged_by=dict(login=policy.MERGER), merged_at=stamp, user=dict(login=policy.BOT))
        steps = [dict(name=name, conclusion='success') for name in (
            'Verify the macOS restore plan and current runtime bundles',
            'Verify the full terminal doctor with pinned plugins')]
        job = self.job = dict(name=f'verify (macos-26, 3.15) / full / {self.tested}', run_id=21,
                              steps=steps, conclusion='success', completed_at=stamp)
        self.commit = dict(parents=[dict(sha=self.base), dict(sha=self.head)], tree=dict(sha=self.tree))
        self.data = {f'{prefix}/actions/runs/21':run, f'{prefix}/pulls/17':pr,
                     f'{prefix}/actions/runs/21/jobs?filter=latest&per_page=100':dict(total_count=1, jobs=[job]),
                     f'{prefix}/git/commits/{self.tested}':self.commit}
        self.inputs = dict(source_run='21', source_pr='17')

    def mode(self, actor=policy.MERGER):
        def git(*args):
            if args[0] == 'rev-parse':
                return self.tree if args[1].endswith('^{tree}') else self.base
            if '-s' in args:
                return self.base
            old = args[1].startswith(self.base + ':')
            pin = '1'*40 if old else '2'*40
            return f'  - uses: actions/checkout@{pin} # v{1 if old else 2}.0.0\n'
        upstream = {'repos/actions/checkout/releases/latest':dict(tag_name='v2.0.0',draft=False,prerelease=False),
                    'repos/actions/checkout/commits/v2.0.0':dict(sha='2'*40)}
        with patch.object(policy,'git',side_effect=git), patch.object(policy,'changes',return_value=[self.path]), \
                patch.object(policy,'api',side_effect=self.data.__getitem__), \
                patch('scripts.check_action_update.api',side_effect=upstream.__getitem__):
            return policy.choose('workflow_dispatch',actor,self.repo,self.inputs,self.merged)[0]

    def test_identical_recent_bot_tree(self):
        self.assertEqual(self.mode(), 'reused')
        self.assertEqual(self.mode('owner'), 'full')

    def test_uncertainty_forces_full(self):
        for source, difference in [
                (self.job, dict(conclusion='failure')), (self.job, dict(steps=[])),
                (self.job, dict(completed_at='2000-01-01T00:00:00+00:00')),
                (self.commit, dict(tree=dict(sha='f'*40))), (self.commit, dict(parents=[])),
                (self.pr, dict(merged_by=dict(login='other'))), (self.pr, dict(merge_commit_sha=self.head)),
                (self.run_info, dict(conclusion='cancelled')), (self.run_info, dict(path='other')),
                (self.inputs, dict(source_run='22')), (self.inputs, dict(source_pr='unknown'))]:
            with self.subTest(change=difference), patch.dict(source,difference):
                self.assertEqual(self.mode(), 'full')
