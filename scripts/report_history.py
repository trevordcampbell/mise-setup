"""Read bounded local snapshots. Never run checks or modify an assessment here."""
from collections import Counter
from datetime import datetime
import json
import statistics

SOURCES = {'update': 'run', 'preview': 'check', 'security': 'security', 'fast': 'fast', 'targeted': 'targeted',
           'verify': 'verify', 'health': 'health'}


def read(path):
    try:
        data = json.loads(path.read_text())
        if isinstance(data, dict) and data.get('state') and isinstance(data.get('results', {}), dict):
            return data
    except (OSError, ValueError):
        pass
    return None


def paths(state):
    return sorted((state / 'history').glob('*.json'), reverse=True)[:60]


def select(state, source='latest', number=None):
    if number:
        files = paths(state)
        return read(files[number-1]) if 0 < number <= len(files) else None
    choices = SOURCES.values() if source == 'latest' else [SOURCES[source]]
    candidates = [read(state / f'last-{key}.json') for key in choices]
    return max(filter(None, candidates), key=lambda r: r.get('finished_at', ''), default=None)


def earlier(state, run):
    origin = run.get('origin')
    if not state or not run.get('started_at') or origin not in ('manual', 'scheduled', 'preview'):
        return
    for path in paths(state):
        if not path.name.endswith('-' + origin + '.json'):
            continue
        previous = read(path)
        if (previous and previous.get('state') == 'success'
                and previous.get('started_at', '') < run['started_at']):
            yield previous


def samples(state, run):
    # Only compare the same work, excluding failures and other invocation modes.
    times = []
    for old in earlier(state, run):
        if old['results'].keys() == run['results'].keys() and old.get('elapsed_seconds') is not None:
            times.append(old['elapsed_seconds'])
            if len(times) == 9:
                break
    return times[::-1]


def slowest(run):
    # Audits run concurrently. The stage's elapsed_seconds only measures the join.
    return sorted(((name, row.get('scan_seconds', row.get('elapsed_seconds', 0)))
                   for name, row in run.get('results', {}).items()), key=lambda pair: -pair[1])


def spark(values):
    top = max(values, default=0) or 1
    return ''.join('▁▂▃▄▅▆▇█'[max(0, min(7, round(7*n/top)))] for n in values)


def trend(state, run):
    values = samples(state, run)
    if not values or run.get('elapsed_seconds') is None:
        return None
    return values, statistics.median(values)


def stamp(run):
    try:
        return datetime.fromisoformat(run.get('started_at') or run['finished_at']).astimezone().strftime('%b %d %H:%M')
    except (TypeError, KeyError, ValueError):
        return 'Undated'


def dependency_delta(old, current):
    """A change in coverage is distinct from new matches in a comparable scan."""
    def inventory(run):
        scan = run.get('results', {}).get('dependency-audit', {})
        if scan.get('state') not in ('advisories', 'clear', 'limited') or 'owners' not in scan:
            return None
        result = {}
        for owner in scan['owners'].values():
            tool = owner['tool']
            if tool in result:
                return None
            scope = (owner.get('coverage'), owner.get('coverage_note'), owner.get('evidence'))
            matches = Counter((f.get('ecosystem'), f['package'], f.get('version'), f['id'])
                              for f in owner.get('findings', []))
            result[tool] = scope, matches
        return result
    before, after = inventory(old), inventory(current)
    if before is None or after is None:
        return None
    changes = []
    for tool in sorted(before.keys() | after.keys()):
        if tool not in before:
            changes.append((tool, 'new inventory', after[tool][1].total()))
        elif tool not in after:
            changes.append((tool, 'no longer inventoried', before[tool][1].total()))
        elif before[tool][0] != after[tool][0]:
            changes.append((tool, 'coverage changed', after[tool][1].total()))
        else:
            added = (after[tool][1] - before[tool][1]).total()
            gone = (before[tool][1] - after[tool][1]).total()
            if added:
                changes.append((tool, 'new', added))
            if gone:
                changes.append((tool, 'no longer reported', gone))
    return changes
