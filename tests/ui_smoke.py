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
from scripts.inspector import Inspector, Inventory
from textual.widgets import Static, Input, DataTable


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
    items = [dict(group='Apps', name='Grok Build', key='brew-cask:grok-build-app', slug='grok-build', value='3.0',
                  receipt=dict(status='app ahead', display='2.9', version='2.9'),
                  app_status=dict(state='deferred', detail='Deferred while open · 3.1',
                                  ownership=dict(state='verified'), cask=dict(display='3.0'),
                                  vendor=dict(state='update-available', available='3.1'))),
             dict(group='Tools', name='Rust', key='rust', slug='rust', value='1.100')]
    ui.inventory(display, items, {'Apps':1,'Tools':1}, {}, False)
    assert 'Grok Build' in stream.getvalue() and 'Deferred' in stream.getvalue()
    assert 'receipt' not in stream.getvalue()
    browser = Inventory(items, [], {})
    async with browser.run_test(size=(78, 24)) as pilot:
        await pilot.press('g','r','o','k')
        assert browser.query_one(DataTable).row_count == 1
        await pilot.press('enter')
        assert browser.query_one(DataTable).has_focus
        details = str(browser.query_one('#details', Static).content)
        assert all(part in details for part in ('receipt 2.9', 'cask 3.0', 'vendor 3.1', 'ownership verified')), details
        await pilot.press('ctrl+f')
        assert browser.query_one(Input).has_focus
        browser.query_one(Input).value = 'deferred'
        await pilot.pause()
        assert browser.query_one(DataTable).row_count == 1
        browser.query_one(Input).value = 'no-match'
        await pilot.pause()
        assert browser.query_one(DataTable).row_count == 0
        await pilot.resize_terminal(36, 18)
        await pilot.press('escape')


if __name__ == '__main__':
    from test_terminal import CompactTests
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(CompactTests)
    checked = unittest.TextTestRunner().run(suite)
    assert checked.wasSuccessful() and not checked.skipped
    asyncio.run(smoke())
