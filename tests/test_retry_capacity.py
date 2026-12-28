import unittest
from scripts.retry_capacity import candidate, NO_RUNNER


class Retry(unittest.TestCase):
    def setUp(self):
        self.repo = 'owner/repo'
        self.run_info = dict(head_branch='main', head_repository=dict(full_name=self.repo),
                             path='.github/workflows/verify.yml', conclusion='failure', status='completed',
                             run_attempt=1, event='workflow_dispatch', id=55, head_sha='head')
        self.job = dict(name='verify (macos-26, 3.15)', runner_name='', steps=[], run_attempt=1,
                        conclusion='cancelled', id=77, head_sha='head')
        self.jobs = [self.job, dict(conclusion='success'), dict(conclusion='skipped')]
        self.notes = [dict(message=NO_RUNNER)]
        self.tip = 'head'

    def fetch(self, path):
        if '/annotations' in path:
            return self.notes
        if '/jobs?' in path:
            return dict(jobs=self.jobs, total_count=len(self.jobs))
        if '/git/ref/' in path:
            return dict(object=dict(sha=self.tip))
        return self.run_info

    def test_retry_only_unassigned(self):
        self.assertEqual(candidate(self.run_info, self.repo, self.fetch), 77)
        for item in [dict(steps=[1]), dict(runner_name='runner'), dict(conclusion='failure'),
                     dict(name='Linux'), dict(run_attempt=2), dict(head_sha='old')]:
            self.jobs[0] = dict(self.job, **item)
            self.assertIsNone(candidate(self.run_info, self.repo, self.fetch))
        self.jobs[0] = self.job
        self.jobs.append(dict(conclusion='failure'))
        self.assertIsNone(candidate(self.run_info, self.repo, self.fetch))

    def test_bounded_and_current(self):
        for item in [dict(run_attempt=3), dict(conclusion='cancelled'), dict(head_branch='other'),
                     dict(path='other'), dict(head_repository=dict(full_name='fork'))]:
            self.assertIsNone(candidate(dict(self.run_info, **item), self.repo, self.fetch))
        self.tip = 'new'
        self.assertIsNone(candidate(self.run_info, self.repo, self.fetch))
        self.tip = 'head'
        self.notes.clear()
        self.assertIsNone(candidate(self.run_info, self.repo, self.fetch))
