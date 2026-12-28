"""Exercise the real CLI, including interpreter shutdown, with disconnected readers."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / 'scripts/maintenance.py'


class CliPipeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.report = self.home / '.local/state/mise/maintenance/last-run.json'
        self.report.parent.mkdir(parents=True)

    def invoke(self, *args, closed=None):
        streams = dict(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if closed:
            # No race with a fast writer or a large OS pipe buffer.
            reader, writer = os.pipe()
            os.close(reader)
            streams[closed] = writer
        try:
            return subprocess.run([sys.executable, CLI, *args], cwd=self.home, timeout=20,
                                  env=dict(os.environ, HOME=str(self.home)), **streams)
        finally:
            if closed:
                os.close(writer)

    def test_short_status_flush_without_reader(self):
        result = self.invoke('--status', closed='stdout')
        self.assertEqual((result.returncode, result.stderr), (0, b''))

    def test_large_json_write_and_normal_capture(self):
        data = dict(state='success', results={}, payload='x' * 200_000)
        self.report.write_text(json.dumps(data))
        result = self.invoke('--status', '--json', closed='stdout')
        self.assertEqual((result.returncode, result.stderr), (0, b''))
        complete = self.invoke('--status', '--json')
        self.assertEqual((complete.returncode, complete.stderr), (0, b''))
        self.assertEqual(json.loads(complete.stdout), data)

    def test_closed_reader_preserves_failed_scan_exit(self):
        data = dict(state='failed', origin='manual', finished_at='2026-12-28T00:00:00+00:00',
                    results={'dependency-audit': dict(state='failed', error='unavailable')})
        self.report.write_text(json.dumps(data))
        result = self.invoke('--dependencies', '--json', closed='stdout')
        self.assertEqual((result.returncode, result.stderr), (1, b''))

    def test_closed_diagnostics_preserve_usage_error(self):
        result = self.invoke('--apply', closed='stderr')
        self.assertEqual((result.returncode, result.stdout), (2, b''))
        normal = self.invoke('--apply')
        self.assertEqual(normal.returncode, 2)
        self.assertIn(b'--apply is only valid', normal.stderr)
