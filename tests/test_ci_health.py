from datetime import datetime, timezone
import unittest

from scripts import maintenance_health as health


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)
        self.target = 'a'*40
        self.started = '2026-12-28T11:57:00Z'
        self.done = '2026-12-28T11:58:02Z'
        self.current = dict(id=1, head_sha=self.target, event='push', display_title='Verify bootstrap',
                            conclusion='success', status='completed', run_attempt=1, html_url='url',
                            run_started_at=self.started)
        self.probe = dict(self.current, event='schedule', id=2, display_title='Published setup check')
        self.mac = dict(name='verify (macos-26, 3.15) / full / '+self.target, id=42,
                        started_at=self.started, completed_at=self.done, conclusion='success',
                        steps=[dict(name='Verify the macOS restore plan and current runtime bundles', conclusion='success'),
                               dict(name='Verify the full terminal doctor with pinned plugins', conclusion='success')])
        self.jobs = [dict(self.mac,name=f'verify (ubuntu-latest, {v}) / portable / '+self.target)
                     for v in ('3.11','3.15')]

    def fetch(self, path):
        if path.startswith('workflows/'):
            return dict(workflow_runs=[self.current,self.probe])
        if path.startswith('check-runs/'):
            return [dict(message='The job was not acquired by Runner of type hosted even after multiple attempts')]
        return dict(jobs=self.jobs if path.startswith('runs/1/') else [self.mac])

    def result(self):
        return health.verification(dict(main=self.target), self.fetch, self.now)

    def test_portable_and_previous_restore(self):
        info = self.result()
        self.assertEqual(info['state'],'healthy')
        self.assertIn('macOS not required',info['detail'])
        self.assertIn('Linux 3.15 passed 1m 02s',info['detail'])
        self.assertEqual(info['last_full_restore']['run_id'],2)
        self.probe.update(conclusion='failure')
        self.assertEqual(self.result()['state'],'warning')

    def test_pending_or_failed_mac(self):
        job = dict(self.mac, status='queued', conclusion=None, completed_at=None,steps=[])
        self.current.update(status='in_progress',conclusion=None)
        self.jobs[:]=[job]
        self.assertIn('waiting for runner 3m 00s',self.result()['detail'])
        job.update(conclusion='cancelled')
        self.current.update(status='completed',conclusion='failure')
        self.assertIn('runner unavailable',self.result()['detail'])
        job.update(conclusion='failure')
        info = self.result()
        self.assertEqual(info['state'],'warning')
        self.assertIn('macOS failure',info['detail'])
        self.assertFalse(info['current'].get('capacity_failure'))

    def test_attempt_wait_and_runtime(self):
        first = dict(self.mac, run_attempt=1, created_at='2026-12-28T11:35:00Z',
                     started_at='2026-12-28T11:35:00Z', completed_at='2026-12-28T11:50:02Z',
                     conclusion='cancelled', runner_name='', steps=[])
        last = dict(self.mac, created_at='2026-12-28T11:51:00Z', run_attempt=2)
        self.jobs += [last,first]
        self.current.update(run_attempt=2)
        info = health.verification(dict(main=self.target, verified=self.target,installed=self.target),
                                   self.fetch, self.now)
        self.assertEqual(info['publication'],'installed')
        self.assertEqual(info['current']['mac_wait_seconds'],1262)
        self.assertEqual(info['current']['mac_run_seconds'],62)
        self.assertEqual(info['current']['mac_retries'],1)
        self.assertIn('21m 02s queued',info['lines'][1])

    def test_burst_and_separate_upstream_probe(self):
        self.probe.update(event='workflow_dispatch',display_title='Upstream shell check',conclusion='failure')
        prior = [dict(self.current, id=i) for i in range(3,12)]
        def fetch(path):
            if path.startswith('workflows/'):
                return dict(workflow_runs=[self.current,self.probe,*prior])
            if path.startswith('runs/11/'):
                return dict(jobs=[self.mac])
            return dict(jobs=self.jobs)
        result = health.verification(dict(main=self.target),fetch,self.now)
        self.assertEqual(result['last_full_restore']['run_id'],11)
        self.assertIsNone(result['latest_probe'])
        self.assertEqual(result['latest_upstream']['run_id'],2)
        self.assertEqual(result['state'],'warning')

    def test_followup_and_incomplete_evidence(self):
        self.jobs[0]['name']=self.jobs[0]['name'].replace('portable','followup')+'#42'
        self.jobs[1]['name']=self.jobs[1]['name'].replace('portable','followup')+'#42'
        self.assertEqual(self.result()['current']['source_run'],42)
        self.assertIn('run 42',self.result()['detail'])
        self.jobs[:]=[dict(self.mac,steps=[])]
        self.assertEqual(self.result()['state'],'warning')
