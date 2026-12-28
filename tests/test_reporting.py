"""The accelerated reporting path keeps active and retained findings distinct."""
import unittest

from scripts import report_formatting as display
from scripts import reporting


class FormattingTests(unittest.TestCase):
    def test_inactive_only_is_visible_in_verbose_output(self):
        row = dict(state='advisories', vulnerabilities=[], inactive_vulnerabilities=[{}])
        symbol, text, color = display.outcome(row)
        self.assertEqual((symbol, color), ('!', '33'))
        self.assertIn('1 inactive match', text)
        self.assertNotIn('No known advisories', text)

    def test_active_and_retained_counts_are_separate(self):
        row = dict(state='advisories', vulnerabilities=[{}], inactive_vulnerabilities=[{}, {}])
        self.assertEqual(display.outcome(row)[1], '1 active advisory · 2 inactive matches')
        self.assertEqual(display.outcome(dict(state='clear', vulnerabilities=[]))[0], '✓')

    def test_active_only_reports_keep_their_original_label(self):
        self.assertEqual(display.outcome(dict(state='advisories', vulnerabilities=[{}]))[1], '1 advisory')
        self.assertEqual(display.outcome(dict(state='advisories', match_count=1))[1], '1 dependency match')

    def test_summary_uses_singular(self):
        import io
        from contextlib import redirect_stdout
        row = dict(state='advisories', vulnerabilities=[],
                   inactive_vulnerabilities=[dict(tool='rust', version='1.99.0', id='example', summary='Example')])
        report = dict(schema_version=5, state='success', results=dict(audit=row), changes=[], errors=[])
        output = io.StringIO()
        with redirect_stdout(output):
            reporting.Console().summary(report)
        self.assertIn('1 inactive match', output.getvalue())
        self.assertNotIn('1 inactive matches', output.getvalue())
