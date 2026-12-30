"""Read-only Textual view of one local report at a time."""
from rich.console import Group
from rich.text import Text
from textual.app import App, ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Static, Button, Input, DataTable

if __package__:
    from . import terminal_ui as ui, report_history as history, reporting, managed_inventory
    from .report_formatting import label, outcome, plain
else:
    import terminal_ui as ui, report_history as history, reporting, managed_inventory
    from report_formatting import label, outcome, plain


class Inventory(App):
    """Search one immutable snapshot. Selecting a row never performs an update."""
    CSS = """
    Screen { background: $surface; height: 24; }
    #title, #details { height: auto; padding: 0 1; }
    Input { height: 3; margin: 0; }
    DataTable { height: 1fr; margin: 0 1; }
    """
    BINDINGS = [('escape', 'quit', 'Close'), ('ctrl+f', 'search', 'Filter')]

    def __init__(self, items, words, errors):
        super().__init__()
        self.items, self.words, self.errors = items, words, errors
        self.matches = []
        self.console.push_theme(ui.theme())
        if ui.palette() == ui.LIGHT:
            self.theme = 'textual-light'

    def compose(self) -> ComposeResult:
        yield Static(id='title', markup=False)
        yield Input(placeholder='Search apps, tools, versions or projects…')
        yield DataTable(cursor_type='row', zebra_stripes=True)
        yield Static(id='details', markup=False)

    def on_mount(self):
        table = self.query_one(DataTable)
        table.add_columns('Name', 'Installed / status', 'Group', 'Update name')
        self.query_one(Input).value = ' '.join(self.words)
        self.populate()
        self.action_search()

    def action_search(self):
        self.query_one(Input).focus()

    def on_input_submitted(self):
        self.query_one(DataTable).focus()

    def on_input_changed(self):
        self.populate()

    def populate(self):
        table = self.query_one(DataTable)
        query = self.query_one(Input).value.strip()
        self.matches = managed_inventory.select(self.items, [query] if query else [], full=True)
        table.clear()
        for item in self.matches:
            state = item.get('app_status', {}).get('state', '')
            value = Text(plain(item['value']))
            if state and state != 'current':
                tone = 'bad' if state == 'repair-required' else 'info' if state == 'update-available' else 'warn'
                value.append('  ' + state.replace('-', ' '), tone)
            table.add_row(Text(plain(item['name'])), value, Text(plain(item['group'])),
                          Text(plain(item.get('slug', '—'))))
        table.move_cursor(row=0, column=0)
        hint = f'{len(self.matches)} of {len(self.items)}   ·   Enter browse   Ctrl+F filter   Esc close'
        if self.errors:
            hint += f'   ·   {len(self.errors)} incomplete'
        self.query_one('#title').update(ui.heading('This Mac', 'warn' if self.errors else 'info', hint))
        self.details()

    def on_data_table_row_highlighted(self):
        self.details()

    def details(self):
        index = self.query_one(DataTable).cursor_row
        view = self.query_one('#details')
        if index >= len(self.matches):
            view.update('No matches. Try another name or version.')
            return
        item = self.matches[index]
        detail = managed_inventory.detail(item, verbose=True)
        action = 'mise run maintenance:check ' + item['slug'] if item.get('slug') else ''
        view.update(ui.line((plain(item['name']), 'bold'), '  ', (detail, 'quiet'),
                            ('\n' + action if action else '', 'info')))


class Inspector(App):
    """Reuses the CLI's structured reports. No installer or network calls."""

    CSS = """
    Screen { background: $surface; height: 24; }
    #caption { height: auto; padding: 0 1; }
    #tabs { height: 1; margin: 1 0; }
    #tabs Button { height: 1; min-width: 5; width: auto; border: none; padding: 0 1; background: $surface; }
    #tabs Button.selected { background: $accent; color: $text; text-style: bold; }
    #scroll { height: 1fr; padding: 0 1; scrollbar-size-vertical: 1; }
    #content { height: auto; }
    #keys { height: auto; color: $text-muted; padding: 0 1; }
    """
    BINDINGS = [('escape,q', 'quit', 'Close'), ('left', 'move(-1)', 'Previous section'),
                ('right', 'move(1)', 'Next section'), ('1', 'tab(0)', 'Result'),
                ('2', 'tab(1)', 'Audit'), ('3', 'tab(2)', 'Timing'), ('4', 'tab(3)', 'Steps'),
                ('p', 'report(1)', 'Older'), ('n', 'report(-1)', 'Newer')]

    def __init__(self, report, state, number=None):
        super().__init__()
        self.run_data = report
        self.state_dir = state
        self.files = history.paths(state)
        self.position = number
        self.section = 0
        self.previous = next(history.earlier(state, report), None)
        self.console.push_theme(ui.theme())
        if ui.palette() == ui.LIGHT:
            self.theme = 'textual-light'

    def compose(self) -> ComposeResult:
        yield Static(id='caption', markup=False)
        with Horizontal(id='tabs'):
            for i, title in enumerate(('Result', 'Audit', 'Time', 'Steps')):
                yield Button(f'{i+1} {title}', id=f'item{i}')
        with VerticalScroll(id='scroll'):
            yield Static(id='content', markup=False)
        yield Static('← → sections  ↑ ↓ scroll  p/n older/newer  esc back', id='keys', markup=False)

    def on_mount(self):
        self.refresh_report()

    def on_resize(self):
        if self.is_mounted and self.query('#content'):
            self.refresh_report()

    def on_button_pressed(self, event):
        self.action_tab(int(event.button.id[-1]))

    def action_move(self, direction):
        self.action_tab((self.section + direction) % 4)

    def action_tab(self, index):
        self.section = index
        self.refresh_report()

    def action_report(self, direction):
        n = self.position
        if n is None:
            # A focused scan or a verification may be newer than the entire history.
            when = self.run_data.get('started_at') or self.run_data.get('finished_at', '')
            n = 0
            for path in self.files:
                candidate = history.read(path)
                if candidate and candidate.get('started_at', '') < when:
                    break
                n += 1
            if direction < 0:
                n += 1
        n += direction
        while 1 <= n <= len(self.files):
            report = history.read(self.files[n-1])
            if report:
                self.position, self.run_data = n, report
                self.previous = next(history.earlier(self.state_dir, report), None)
                self.refresh_report()
                return
            n += direction
        self.notify('No further saved runs', timeout=1)

    def refresh_report(self):
        data = self.run_data
        caption = f"{history.stamp(data)} · {plain(data.get('origin', 'maintenance'))} · {plain(data['state'])}"
        self.query_one('#caption', Static).update(caption)
        for i, button in enumerate(self.query('#tabs')):
            button.set_class(i == self.section, 'selected')
            if self.size.width < 39:
                button.label = str(i+1)
            else:
                button.label = ('1 Result','2 Audit','3 Time','4 Steps')[i]
        self.query_one('#content', Static).update(Group(*self.body()))
        self.query_one('#scroll', VerticalScroll).scroll_home(animate=False)
        self.query_one('#scroll').focus()

    def body(self):
        run = self.run_data
        width = max(20, self.size.width - 4)
        origin = run.get('origin')
        if self.section == 0:
            if origin == 'health':
                yield from ui.health_lines(run, detailed=True)
            elif origin == 'verify':
                yield from ui.verify_lines(run, width)
            else:
                yield from ui.compact(run, reporting.collect(run), self.previous, detailed=True)
        elif self.section == 1:
            if origin == 'verify' or origin == 'fast':
                yield Text('This run did not include a security scan.')
            elif origin == 'health':
                yield Text('Health summarizes the last complete scan. Select the original run for details.')
                yield from ui.health_lines(run)
            else:
                yield from ui.audit_lines(run, self.previous, detailed=True)
        elif self.section == 2:
            if origin == 'health':
                for message in run['checks'].get('bootstrap-ci', {}).get('lines', []) or ['No workflow timings available']:
                    yield Text(plain(message))
            else:
                yield from ui.timings(run, self.state_dir, width)
        else:
            for name, result in run.get('checks', run.get('results', {})).items():
                mark, text, _ = outcome(result)
                title = name if origin == 'verify' else label(name)
                stamp = ui.seconds(result['elapsed_seconds']) if 'elapsed_seconds' in result else ''
                yield ui.row(mark, ui.line((plain(title), 'bold'), ('  '+stamp, 'quiet'),
                             '  ', plain(text)), 'bad' if mark == '✗' else 'quiet')
