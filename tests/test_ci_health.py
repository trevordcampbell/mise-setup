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
