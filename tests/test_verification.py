"""Verification policy uses the complete repository delta and trusted GitHub data."""
from datetime import datetime, timezone
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import verification as policy


class TestRepo(unittest.TestCase):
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


class ScopeTests(TestRepo):
    def test_local_worktree(self):
        repo=Path.cwd()
        self.assertEqual(policy.local_plan(repo)[0],'quick')
        (repo/'README.md').write_text('unstaged')
        self.assertEqual(policy.local_plan(repo)[0],'portable')
        (repo/'config.toml').write_text('untracked')
        self.assertIn('config.toml',policy.local_plan(repo)[1])
        self.git('add','config.toml')
        self.assertEqual(policy.local_plan(repo)[0],'full')
        (repo/'config.toml').unlink()
        self.assertEqual(policy.local_plan(repo)[0],'full')
        self.git('update-ref','-d','refs/remotes/origin/verified')
        self.assertEqual(policy.local_plan(repo)[0],'full')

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


class FollowupTests(TestRepo):
    def setUp(self):
        super().setUp()
        self.commit('config.toml', 'new host')
        self.source = self.git('rev-parse', 'HEAD')
        self.commit('README.md', 'followup')
        self.run_info = dict(id=23, event='push', head_branch='main', status='completed', conclusion='success',
                             head_sha=self.source, head_repository=dict(full_name='owner/repo'),
                             path='.github/workflows/verify.yml')
        self.job = dict(run_id=23, name='verify (macos-26, 3.15) / full / '+self.source,
                        labels=['macos-26'], head_sha=self.source, status='completed', conclusion='success',
                        completed_at=datetime.now(timezone.utc).isoformat(),
                        steps=[dict(name=name, conclusion='success') for name in policy.MAC_STEPS])
        self.runs = [dict(self.run_info, id=24, conclusion=None), self.run_info]
        self.data = dict(total_count=1, jobs=[self.job])

    def selection(self, event='push'):
        def fetch(path):
            if 'workflows/verify.yml/' in path:
                return dict(workflow_runs=self.runs)
            self.assertIn('/runs/23/jobs?', path)
            return self.data
        with patch.object(policy,'api',side_effect=fetch):
            return policy.choose(event, 'owner', 'owner/repo', {}, self.git('rev-parse','HEAD'), push_id=24)

    def test_portable_followup(self):
        self.assertEqual(self.selection()[0], 'followup')
        self.assertNotIn(policy.MAC, policy.matrix('followup')['include'])
        self.assertEqual(self.selection('pull_request')[0], 'full')
        self.commit('scripts/reporting.py','more')
        self.assertEqual(self.selection()[0], 'followup')
        self.commit('config.toml','different host')
        self.assertEqual(self.selection()[0], 'full')

    def test_invalid_mac_source(self):
        for info, change in [
                (self.job, dict(steps=self.job['steps'][:1])), (self.job,dict(head_sha='a'*40)),
                (self.job, dict(labels=['ubuntu-latest'])), (self.job, dict(run_id=99)),
                (self.job, dict(completed_at='2000-01-01T00:00:00Z')),
                (self.job, dict(conclusion='failure')), (self.job,dict(name='fake')),
                (self.run_info,dict(conclusion='failure')), (self.run_info,dict(event='pull_request')),
                (self.run_info,dict(head_repository=dict(full_name='fork/repo'))),
                (self.run_info,dict(path='other')), (self.run_info,dict(head_branch='other')),
                (self.data,dict(total_count=2)), (self.data, dict(jobs=[self.job]*2,total_count=2))]:
            with self.subTest(change=change), patch.dict(info,change):
                self.assertEqual(self.selection()[0], 'full')
        self.git('update-ref','refs/remotes/origin/verified',self.source)
        self.assertEqual(self.selection()[0], 'portable')


class ParallelTests(unittest.TestCase):
    def test_waits_for_all_checks_and_propagates_failure(self):
        from threading import Barrier
        from scripts.verify_setup import together
        started = Barrier(3,timeout=5)
        done = []
        def check(name):
            started.wait()
            done.append(name)
            if name != 'unit':
                raise ValueError(name + ' failed')
        with self.assertRaisesRegex(RuntimeError, 'restore failed\nshell failed'):
            together(check, [('unit',),('restore',),('shell',)])
        self.assertEqual(sorted(done),['restore','shell','unit'])
