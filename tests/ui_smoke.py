"""Exercise real locked libraries in the disposable restore home."""
import asyncio
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import terminal_runtime, reporting

ui = terminal_runtime.load()
assert ui is not None
from scripts.inspector import Inspector
from textual.widgets import Static


async def smoke():
    saved = dict(state='success', schema_version=5, results={}, origin='preview', check_only=True,
                 started_at='2026-12-01T14:00:00+00:00', elapsed_seconds=12.8, changes=[],
                 planned_changes=[dict(name='Example', before='1.2.3', after='1.2.4', kind='version')])
    stream = io.StringIO()
    display = ui.terminal(stream)
    display.width = 40
    ui.summary(display, saved, reporting.collect(saved), Path.home(), False)
    assert 'Example' in stream.getvalue() and '1.2.4' in stream.getvalue(), stream.getvalue()
    inspector = Inspector(saved, Path.home())
    async with inspector.run_test(size=(68, 24)) as pilot:
        await pilot.press('right')
        assert inspector.section == 1
        await pilot.press('3')
        assert inspector.section == 2
        await pilot.resize_terminal(32, 16)
        await pilot.press('left', '1')
        assert inspector.section == 0
        assert inspector.query_one('#content', Static).size.width <= 32
        await pilot.press('escape')


if __name__ == '__main__':
    from test_terminal import CompactTests
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(CompactTests)
    checked = unittest.TextTestRunner().run(suite)
    assert checked.wasSuccessful() and not checked.skipped
    asyncio.run(smoke())
