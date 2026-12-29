"""Regression checks for machine-readable, plain, compact and interactive reports."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import maintenance, report_history as h, reporting, terminal_runtime


class FakeTerminal(io.StringIO):
    def isatty(self):
        return True


def sample(stamp='2026-12-28T13:00:00Z'):
    return dict(state='success', schema_version=5, origin='preview', started_at=stamp, finished_at=stamp,
                check_only=True, elapsed_seconds=12, changes=[], errors=[], results={
                    'audit': dict(state='clear', vulnerabilities=[]),
                    'dependency-audit': dict(state='clear', match_count=0, owners={})})


class HistoryTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name)
        (self.path / 'history').mkdir()

    def test_scope_and_added_matches_are_distinct(self):
        old, new = sample(), sample()
        item = dict(package='a', version='1', id='A')
        owner = dict(tool='example', coverage='partial', findings=[item])
        new['results']['dependency-audit']['owners'] = {'example@1':owner}
        self.assertEqual(h.dependency_delta(old,new), [('example','new inventory',1)])
        old['results']['dependency-audit']['owners'] = {'example@0':dict(owner, findings=[])}
        self.assertEqual(h.dependency_delta(old,new), [('example','new',1)])
        owner['coverage'] = 'full'
        self.assertEqual(h.dependency_delta(old,new), [('example','coverage changed',1)])
        owner['coverage'] = 'partial'
        new['results']['dependency-audit']['state'] = 'interrupted'
        self.assertIsNone(h.dependency_delta(old,new))

    def test_baseline_excludes_own_future_and_different_suites(self):
        for i in range(1,7):
            run = sample(f'2026-12-28T0{i}:00:00Z')
            run['elapsed_seconds'] = i
            if i==1:
                run['state'] = 'failed'
            if i==2:
                run['results']['other'] = {}
            (self.path / 'history' / f'{i}-preview.json').write_text(json.dumps(run))
        self.assertEqual(h.trend(self.path, h.select(self.path,number=2)), ([3,4],3.5))
        self.assertIsNone(h.select(self.path,number=7))
        self.assertIsNone(h.select(self.path,source='update'))

    def test_parallel_time_includes_the_background_scan(self):
        run = sample()
        run['results']['audit'].update(scan_seconds=8, elapsed_seconds=.02)
        self.assertEqual(h.slowest(run)[0], ('audit',8))

    def test_inspection_only_reads_existing_files(self):
        run = sample()
        (self.path/'last-check.json').write_text(json.dumps(run))
        (self.path/'last-verify.json').write_text('broken')
        output = io.StringIO()
        with patch.object(maintenance, 'STATE',self.path), redirect_stdout(output), \
                patch.object(maintenance,'atomic_write',side_effect=AssertionError):
            self.assertEqual(maintenance.main(['--inspect','--source=latest','--json']),0)
        self.assertEqual(json.loads(output.getvalue()),run)
        self.assertEqual(len(list(self.path.iterdir())),3)

    def test_plain_and_machine_modes_never_import_ui(self):
        with patch.object(terminal_runtime,'load',side_effect=AssertionError), patch.dict(os.environ,{'TERM':'xterm'}):
            with redirect_stdout(FakeTerminal()):
                for kw in [dict(verbose=True),dict(json_output=True),dict(scheduled=True)]:
                    self.assertIsNone(reporting.Console(**kw).ui)
                with patch.dict(os.environ,{'NO_COLOR':'1'}):
                    self.assertIsNone(reporting.Console().ui)
            with redirect_stdout(io.StringIO()):
                self.assertIsNone(reporting.Console().ui)

    def test_unavailable_renderer_keeps_diagnostics(self):
        output=FakeTerminal()
        with patch.object(terminal_runtime,'load',return_value=None), redirect_stdout(output):
            reporting.Console().summary(dict(sample(),state='failed',results={'tools':dict(state='failed',error='offline')}))
        self.assertIn('offline',output.getvalue())


@unittest.skipUnless(terminal_runtime.load(), 'Private UI exercised by the Mac restore smoke test')
class CompactTests(unittest.TestCase):
    def setUp(self):
        self.ui=terminal_runtime.load()
        self.output=io.StringIO()
        self.console=self.ui.terminal(self.output)
        self.console.width=42

    def test_partial_and_blocked_results_stay_visible(self):
        run=sample()
        run['results']['tools']=dict(state='failed',error='Update failed')
        run['results']['brew-cask:zoom']=dict(state='deferred-authorization')
        run['results']['brew']=dict(state='checked',plan_unverified=True)
        self.ui.summary(self.console,run,reporting.collect(run),None,False)
        text=' '.join(self.output.getvalue().split())
        for phrase in ['Update failed','maintenance:zoom','could not confirm','maintenance:check']:
            self.assertIn(phrase,text)

    def test_literal_text_and_version_changes(self):
        run=sample()
        run['planned_changes']=[dict(kind='version',name='[red]Tool',before='1.2.3',after='1.2.4')]
        self.ui.summary(self.console,run,reporting.collect(run),None,False)
        text=self.output.getvalue()
        self.assertIn('[red]Tool',text)
        self.assertIn('1.2.4',text)
        self.assertNotIn('No changes',text)
        self.assertNotIn(chr(27),text)
        self.assertFalse(self.ui.link('x','file:///tmp/other').spans)

    def test_compact_retains_advisory_action_and_gaps(self):
        run=sample()
        run['results']['audit']=dict(state='advisories',vulnerabilities=[
            dict(tool='example', version='1',id='EXAMPLE-1',summary='Test',fixed=['2'])])
        run['results']['dependency-audit']['state']='limited'
        self.ui.summary(self.console,run,reporting.collect(run),None,False)
        text=' '.join(self.output.getvalue().split())
        for phrase in ['Listed fixes','EXAMPLE-1','partial coverage']:
            self.assertIn(phrase,text)

    def test_parallel_progress_does_not_duplicate_workers(self):
        activity=self.ui.Activity(self.console,'Checking')
        try:
            activity.begin('Audit','audit')
            activity.begin('Tests','tools')
            activity.begin('Audit','audit')
            activity.end('Audit',dict(state='success'))
            self.assertEqual(list(activity.current),['Tests'])
        finally:
            activity.close()
        self.assertIsNone(activity.live)
