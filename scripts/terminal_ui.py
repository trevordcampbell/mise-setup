"""Compact terminal presentation. Imported only for an interactive command."""
from collections import Counter
import os
from pathlib import Path
import re
import shlex
import sys
import threading
import time
from urllib.parse import quote, urlsplit

from rich.console import Console, Group
from rich.live import Live
from rich.style import Style
from rich.table import Table
from rich.text import Text
from rich.theme import Theme

if __package__:
    from . import host_cleanup, report_history as history, reporting
    from .report_formatting import changed_rows, label, plain, plural
else:
    import host_cleanup, report_history as history, reporting
    from report_formatting import changed_rows, label, plain, plural

REPO = 'https://github.com/trevordcampbell/mise-setup'
DARK = dict(ok='#78e7c5', info='#88caff', warn='#f4c27a', bad='#ff8b9d', hint='#c2a3ff',
            quiet='#aab5cd', rail='#56627b', ink='#10131c')
LIGHT = dict(ok='#006649', info='#1554a5', warn='#935401', bad='#b9243d', hint='#6e41b9',
             quiet='#435372', rail='#778298', ink='#fafbff')
ANSI = dict(ok='green', info='cyan', warn='yellow', bad='red', hint='magenta',
            quiet='default', rail='dim', ink='default')


def palette():
    mode = os.environ.get('MAINTENANCE_THEME', 'auto')
    if mode == 'auto':
        bg = os.environ.get('COLORFGBG', '').split(';')[-1]
        mode = 'light' if bg in ('7', '15') else 'dark' if bg in ('0', '8') else 'ansi'
    return {'light': LIGHT, 'dark': DARK}.get(mode, ANSI)


def theme():
    colors = palette()
    styles = dict(colors)
    for name, color in colors.items():
        styles['bold ' + name] = 'bold ' + color
    for name in ('ok', 'info', 'bad', 'warn', 'hint'):
        styles[name + '.tag'] = Style(color=colors[name], bold=True, reverse=True)
    return Theme(styles)


def terminal(stream=None):
    return Console(file=stream or sys.stdout, theme=theme(), markup=False,
                   highlight=False, emoji=False, soft_wrap=False)


def line(*parts):
    result = Text()
    for part in parts:
        if isinstance(part, tuple):
            result.append(str(part[0]), style=part[1])
        else:
            result.append(part)
    return result


def link(text, url, tone='info'):
    safe = plain(text)
    try:
        parsed = urlsplit(url)
        if (parsed.scheme == 'https' and parsed.hostname and not parsed.username
                and url == plain(url) and ' ' not in url):
            return linked(safe, url, tone)
    except (TypeError, ValueError):
        pass
    return Text(safe, tone)


def linked(text, url, tone):
    item = Text(text, tone)
    item.stylize(Style(link=url, underline=True))
    return item


def heading(title, tone, context='', tail=''):
    grid = Table.grid(expand=True, padding=(0, 1))
    grid.add_column(ratio=1)
    grid.add_column(no_wrap=True, justify='right')
    grid.add_row(line((' ' + plain(title) + ' ', tone + '.tag'),
                      ('  ' + plain(context) if context else '', 'quiet')), Text(plain(tail), 'bold'))
    return grid


def row(symbol, content, tone='quiet'):
    grid = Table.grid(padding=(0, 1), expand=True)
    grid.add_column(width=2, justify='right')
    grid.add_column(ratio=1)
    grid.add_row(Text(symbol, 'bold ' + tone), content if isinstance(content, Text) else Text(plain(content)))
    return grid


def action(command):
    return row('›', Text(command, 'info'), 'info')


def seconds(value):
    return f'{value:.1f}s' if value < 60 else f'{int(value//60)}m {int(value%60):02d}s'


def target(old, new, tone):
    # Highlight the first changed version component and everything after it.
    common = old[:next((i for i, (a, b) in enumerate(zip(old, new)) if a != b), min(len(old), len(new)))]
    cut = max(common.rfind(c) for c in '. -(') + 1
    if not cut or cut >= len(new):
        return Text(new, 'bold ' + tone)
    return line((new[:cut], tone), (new[cut:], tone + '.tag'))


def release_urls(run):
    """Link only to release pages or commits, never to an installer download."""
    urls = {}
    for change in [*run.get('changes', []), *run.get('planned_changes', []), *run.get('since_previous_run', [])]:
        name, after = change['name'], change.get('after') or ''
        result = run.get('results', {}).get(change.get('stage'), {})
        source = result.get('vendor_check', {}).get('release', {}).get('source') or ''
        release = re.match(r'https://github.com/([\w.-]+/[\w.-]+)/releases/(?:download/([^/]+)/|latest/)', source)
        if release:
            tag = 'tag/' + quote(release[2], safe='') if release[2] else 'latest'
            urls[name] = 'https://github.com/' + release[1] + '/releases/' + tag
        elif name == 'Mise' and re.fullmatch(r'[\d.]+', after):
            urls[name] = 'https://github.com/jdx/mise/releases/tag/v' + after
        elif name in ('Mise setup', '.oh-my-zsh') and re.fullmatch('[0-9a-f]{7,40}', after):
            project = REPO if name == 'Mise setup' else 'https://github.com/ohmyzsh/ohmyzsh'
            urls['Oh My Zsh' if name == '.oh-my-zsh' else name] = project + '/commit/' + after
    return urls


def changes(lines, tone='ok', detailed=False, urls=None):
    items = list(dict.fromkeys(plain(s) for s in lines))
    if not items:
        return Group()
    class Changes:
        def __rich_console__(self, console, options):
            narrow = options.max_width < 56
            grid = Table.grid(padding=(0, 1))
            for _ in range(3):
                grid.add_column()
            for i, value in enumerate(items):
                name, sep, rest = value.partition(': ')
                old, arrow, new = rest.partition(' → ')
                branch = ('└─' if i == len(items)-1 else '├─', 'rail')
                title = line(branch, ' ', link(name, urls[name], 'bold') if urls and name in urls else (name if sep else value, 'bold'))
                if not arrow:
                    if grid.row_count:
                        yield grid
                        grid = Table.grid(padding=(0, 1))
                    yield line(title, ('  ' + rest if sep else '', tone))
                    continue
                if not detailed:
                    builds = [re.search(r'(?:\(build |nightly\.\d+\.)(\d+)\)?$', v) for v in (old, new)]
                    if all(builds) and builds[0][1] != builds[1][1]:
                        old, new = ('build ' + b[1] for b in builds)
                arrow_target = line(('→ ', 'quiet'), target(old, new, tone))
                if narrow or len(name + old + new) + 11 > options.max_width:
                    if grid.row_count:
                        yield grid
                        grid = Table.grid(padding=(0, 1))
                    yield title
                    yield line(('   ' + old + ' ', 'quiet'), arrow_target)
                else:
                    grid.add_row(title, Text(old, 'quiet'), arrow_target)
            if grid.row_count:
                yield grid
    return Changes()


def notice(text, tone='warn'):
    return row('!' if tone != 'quiet' else '·', plain(text), tone)


def audit_lines(run, previous=None, *, detailed=False):
    if run.get('origin') == 'targeted':
        return
    results = run.get('results', {})
    audit = results.get('audit', {})
    deps = results.get('dependency-audit', {})
    if run.get('origin') == 'fast':
        yield notice('Tools only · apps and audits skipped', 'quiet')
        return
    if audit.get('state') not in ('clear', 'advisories'):
        yield notice('Tool audit incomplete' if audit else 'Tool audit did not run')
    findings = audit.get('vulnerabilities', [])
    prior = (previous or {}).get('results', {}).get('audit', {})
    known = {(f['tool'], f['id'], f['version']) for f in prior.get('vulnerabilities', [])}
    for tool, count in Counter(f['tool'] for f in findings).items():
        subset = [f for f in findings if f['tool'] == tool]
        fixes = any(f.get('fixed') for f in subset)
        title = f'{count} {label(tool)} ' + ('advisory' if count == 1 else 'advisories')
        yield row('!', line((title, 'warn'), (' · fix listed' if fixes else ' · no fix listed', 'quiet')), 'warn')
        for f in subset:
            new = prior.get('state') in ('clear', 'advisories') and (tool, f['id'], f['version']) not in known
            serious = str(f.get('severity', '')).lower() in ('high', 'critical') or reporting.advisory_score(f) >= 7
            if detailed or new or serious or f.get('fixed') or not prior:
                yield row('↳', line(('New · ' if new else '', 'hint'), advisory(f), '  ', plain(f['summary'])))
                if f.get('fixed'):
                    yield row('', 'Listed fixes · ' + ', '.join(f['fixed']) + ' · check eligibility with mise run maintenance:check')
    retained = audit.get('inactive_vulnerabilities', [])
    if retained:
        yield notice(plural(len(retained), 'inactive match', 'inactive matches') + ' · review retained versions')
        for f in retained:
            yield row('↳', line(label(f['tool']), ' ', plain(f['version']), '  ', advisory(f)))
    unchecked = [label(f['tool']) for f in audit.get('unchecked', []) if f['tool'] != 'rust' or not audit.get('rust_checks')]
    if unchecked:
        yield notice('No advisory source for ' + ', '.join(unchecked))
    if deps.get('state') not in ('advisories', 'clear', 'limited'):
        yield notice('Dependency scan incomplete' if deps else 'Dependency scan did not run')
        return
    owners = deps.get('owners', {}).values()
    coverage = reporting.dependency_coverage(owners)
    limited = bool(coverage or deps.get('state') == 'limited')
    delta = history.dependency_delta(previous or {}, run)
    count = deps.get('match_count', 0)
    comparison = ''
    if delta == []:
        comparison = ' · unchanged'
    elif delta is None and run.get('dependency_match_changes') is not None:
        d = run['dependency_match_changes']
        comparison = f" · +{d['added']} / −{d['no_longer_reported']}" if any(d.values()) else ' · unchanged'
    yield row('◐' if limited else '·', line((plural(count, 'dependency match', 'dependency matches') + comparison, 'quiet'),
              (' · partial coverage' if limited else '', 'warn')), 'warn' if limited else 'quiet')
    for name, reason, number in delta or ():
        yield row('↳', line((label(name), 'hint'), ' · ', reason, ' · ', plural(number, 'match', 'matches')))
    if deps.get('review_error'):
        yield notice(deps['review_error'])
    for owner in owners:
        hits = owner.get('findings', [])
        if any(f.get('owner_fix') == 'verified' for f in hits):
            yield notice('Verified update for ' + label(owner['tool']) + ' · mise run maintenance:update')
        elif hits and owner.get('update', {}).get('state') == 'eligible':
            yield notice(label(owner['tool']) + ' · update eligible, resolution unconfirmed')
        relevant = [f for f in hits if f.get('review', {}).get('assessment') == 'relevant']
        if relevant:
            yield notice(f"{label(owner['tool'])} · {len(relevant)} relevant to this Mac")
            yield action('mise run maintenance:dependencies --tool ' + shlex.quote(plain(owner['tool'])))
    if detailed:
        counts = deps.get('review_counts', {})
        if counts:
            yield row('', ' · '.join(f'{n} {key}' for key, n in counts.items()))
        for reason, tools in coverage.items():
            yield row('◐', reason + ' · ' + ', '.join(tools), 'warn')
        for owner in owners:
            if owner.get('findings'):
                yield Text('  ' + label(owner['tool']) + ' ' + plain(owner['version']), 'bold')
            for f in owner.get('findings', []):
                yield row('·', line(plain(f['package']), ' ', plain(f.get('version', '')), '  ', advisory(f),
                                    ('  ' + plain(f.get('review', {}).get('assessment', '')), 'quiet')))
                yield row('', f.get('summary', ''))
                if f.get('fixed_versions'):
                    yield row('', 'Listed fixes · ' + ', '.join(f['fixed_versions']))
                if owner.get('update'):
                    yield row('', reporting.owner_fix_text(owner, f))


def advisory(finding):
    ident = plain(finding['id'])
    url = finding.get('url') or 'https://osv.dev/vulnerability/' + quote(ident, safe='')
    text = link(ident, url)
    if finding.get('severity'):
        text.append(' · ' + plain(finding['severity']), 'warn')
    return text


def compact(run, rows, previous=None, *, saved=False, detailed=False, audit=True):
    results = run.get('results', {})
    preview = run.get('check_only')
    changed = changed_rows(run.get('changes', []))
    before = changed_rows(run.get('since_previous_run', []))
    urls = release_urls(run)
    cache = results.get('cache', {})
    drift = results.get('bootstrap-drift', {})
    failed = rows.failures or run.get('errors') or run['state'] in ('interrupted', 'failed')
    skipped = any(r['state'] == 'blocked' for r in results.values())
    context = [plural(len(results), 'step')]
    if run.get('targets'):
        context = [('early · ' if run.get('early') else '') + ', '.join(run['targets'])]
    if saved:
        context.insert(0, history.stamp(run))
    if preview:
        context.append('preview only')
    if cache.get('files') and cache.get('size'):
        context.append(cache['size'] + (' eligible' if preview else ' freed'))
    tone = 'ok'
    if failed:
        title, tone = ('× Interrupted' if run['state'] == 'interrupted' else '× ' + plural(len(rows.failures) or len(run.get('errors', [])) or 1, 'error')), 'bad'
    elif run.get('origin') == 'security':
        title, tone = '✓ Security scan', 'info'
    elif preview or (rows.available and not changed):
        title = f'↑ {len(rows.available)} available' if rows.available else '✓ Preview complete'
        tone = 'info'
    elif changed:
        title = '✓ ' + plural(len(changed), 'change')
    elif rows.limits or rows.waiting or skipped or drift.get('differences'):
        title, tone = '↷ Review needed', 'warn'
    elif cache.get('files') or 'cleanup' in results:
        title = '✓ Cleanup complete'
    elif run.get('schema_version', 0) < 2:
        title = 'Older report'
    else:
        title = '✓ No changes'
        context.append('0 errors')
    yield heading(title, tone, ' · '.join(context), seconds(run.get('elapsed_seconds', 0)))
    for error in rows.failures:
        yield row('×', error, 'bad')
    if failed:
        if not rows.failures:
            yield notice('Incomplete results · ' + ', '.join(run.get('errors', [])), 'bad')
        if 'shell-doctor' in run.get('errors', []):
            yield action('mise run shell:doctor')
        elif run.get('targets'):
            yield action('mise run maintenance:inspect --source targeted')
        elif preview:
            yield action('mise run maintenance:check')
        elif run.get('origin') == 'security':
            yield action('mise run maintenance:security')
        else:
            yield action('mise run maintenance:status --verbose')
        path = Path.home() / 'Library/Logs/mise-maintenance.log'
        yield row('↳', linked('~/Library/Logs/mise-maintenance.log', path.as_uri(), 'quiet'))
    if changed:
        if failed or preview:
            yield Text('Observed during preview' if preview else 'Partial changes', 'bold')
        yield changes(changed, detailed=detailed, urls=urls)
    if rows.available:
        if changed or failed:
            yield Text('Available', 'bold')
        yield changes(rows.available, 'info', detailed, urls)
        command = 'mise run maintenance:update'
        if run.get('targets'):
            command += (' --early ' if run.get('early') else ' ') + shlex.join(run['targets'])
        yield action(command)
    for message in dict.fromkeys(rows.waiting):
        yield row('↷', message, 'warn')
    planned_repos = {p.get('id') for p in run.get('planned_changes', [])
                     if p.get('stage') == 'shell-repositories' and p.get('kind') == 'revision'}
    if drift.get('differences') and not (isinstance(drift['differences'], dict) and
            all(path in planned_repos and status == 'differs' for path, status in drift['differences'].items())):
        yield notice(drift['detail'])
        yield action('mise run setup:sync')
    for message in dict.fromkeys(rows.limits):
        yield notice(message)
    if before:
        if detailed or len(before) <= 2:
            yield Text('Changed before this run', 'quiet')
            yield changes(before, 'hint', detailed)
        else:
            names = ', '.join(plain(s.partition(': ')[0]) for s in before)
            yield row('↳', line(('Before this run · ', 'quiet'), names))
    if results.get('cleanup', {}).get('detail'):
        yield row('✓', results['cleanup']['detail'], 'ok')
    if run.get('temporary_installer_bytes'):
        yield row('·', 'Temporary installers cleared · ' + host_cleanup.human(run['temporary_installer_bytes']))
    if audit:
        yield from audit_lines(run, previous)
    for note in dict.fromkeys(rows.notes):
        yield notice(note, 'quiet')


def summary(console, run, rows, state, saved):
    previous = next(history.earlier(state, run), None)
    console.print(Group(*compact(run, rows, previous, saved=saved)))


def meter(name, value, top, width, tone='info'):
    name = {'Package cleanup preview':'Cleanup preview', 'Variable fonts and dotfiles':'Fonts & dotfiles',
            'Configuration and shell repositories':'Shell repos', 'Declared setup':'Bootstrap',
            'Fresh Mac Restore And Runtime Bundles':'Mac restore',
            'Unit And Integration Tests':'Tests', 'Pinned Shell Plugins And Login':'Zsh login'}.get(name,name)
    if len(name) > 17:
        name = name[:16] + '…'
    cells = max(4, min(32, width-30))
    n = min(cells, max(1, round(cells * value / top))) if top and value else 0
    return line((plain(name)[:17].ljust(18), 'default'), ('█'*n, tone),
                ('░'*(cells-n), 'rail'), (seconds(value).rjust(9), 'quiet'))


def timings(run, state, width):
    trend = history.trend(state, run)
    if trend:
        past, median = trend
        total = run['elapsed_seconds']
        yield line((history.spark(past+[total]), 'hint'), f'  {seconds(total)} this run · {seconds(median)} median')
        yield Text(f'Prior {len(past)} successful {run["origin"]} runs with the same steps', 'quiet')
    stages = history.slowest(run)
    if stages:
        yield Text('Longest steps', 'bold')
        for i, (name, elapsed) in enumerate(stages[:6]):
            yield meter(label(name), elapsed, stages[0][1], width, 'hint' if i == 0 else 'info')
        yield Text('Concurrent times overlap.', 'quiet')


def recent(console, reports, state):
    out = [heading('Run history', 'info', 'newest first', str(len(reports)))]
    for i, run in enumerate(reports, 1):
        failed = run['state'] != 'success'
        deps = run.get('results', {}).get('dependency-audit', {})
        audit = run.get('results', {}).get('audit', {})
        info = [plural(len(run.get('changes', [])), 'change')]
        if run.get('planned_changes'):
            info.append(f"{len(run['planned_changes'])} planned")
        if run.get('since_previous_run'):
            info.append(f"{len(run['since_previous_run'])} before")
        if failed:
            info.append(plain(run['state']))
        if deps.get('state') not in ('advisories', 'limited', 'clear') or audit.get('state') not in ('advisories','clear'):
            info.append('scan incomplete')
        else:
            info.append(f"{len(audit.get('vulnerabilities', []))} direct · {deps.get('match_count', 0)} indirect")
        out.append(line((f'{i:2} ', 'quiet'), ('× ' if failed else '✓ ', 'bad' if failed else 'ok'),
                        history.stamp(run), ('  ' + plain(run.get('origin', '')).ljust(9), 'quiet'),
                        (seconds(run.get('elapsed_seconds', 0)).rjust(7)+'  ', 'info'), ' · '.join(info)))
    out.extend(timings(reports[0], state, console.width))
    out.append(action('mise run maintenance:inspect --run 1'))
    console.print(Group(*out))


def health_lines(report, *, detailed=False):
    checks = report['checks']
    release = checks.get('bootstrap-release', {})
    ci = checks.get('bootstrap-ci', {})
    healthy = report['state'] == 'healthy'
    yield heading('✓ Automation healthy' if healthy else '! Needs attention', 'ok' if healthy else 'warn',
                  'scheduled ' + checks.get('scheduled-freshness', {}).get('detail', 'unknown'),
                  release.get('installed', '')[:8])
    for name, result in checks.items():
        if name == 'bootstrap-ci' and result.get('lines'):
            continue
        ok = result['state'] == 'healthy'
        if detailed or not ok or result.get('pending_update') or name in ('bootstrap-release', 'package-previews', 'app-ownership'):
            yield row('✓' if ok else '!', label(name) + ' · ' + result['detail'], 'ok' if ok else 'warn')
    if ci.get('lines'):
        current = ci['current']
        yield row('↗', line(link('GitHub', current['url']), '  ', plain(ci['lines'][0])), 'info')
        if current.get('source_run'):
            yield row('↳', link('Reused Mac verification', REPO + '/actions/runs/' + str(current['source_run'])))
        for text in ci['lines'][1:]:
            yield row('↳', text, 'quiet' if ci['state'] == 'healthy' else 'warn')
    last = report.get('latest_security_assessment')
    if last:
        yield row('·', 'Last complete scan · ' + history.stamp(last) + ' · ' + str(last.get('origin', '')))
        audit = last['audit']
        yield notice(plural(len(audit.get('vulnerabilities', [])), 'advisory', 'advisories') + ' · ' +
                     plural(last.get('dependency_matches') or 0, 'dependency match', 'dependency matches'),
                     'warn' if audit.get('vulnerabilities') or last.get('dependency_matches') else 'quiet')
        if audit.get('inactive_vulnerabilities'):
            yield notice('Matches in retained versions · mise run maintenance:security')
        if last.get('dependency_matches'):
            yield action('mise run maintenance:dependencies')
    if release.get('verified') and release.get('installed') != release['verified']:
        yield action('mise run setup:sync')


def health(console, report):
    console.print(Group(*health_lines(report)))


def dependencies(console, report, selected):
    owners = [selected] if selected else list(report.get('owners', {}).values())
    matched = [o for o in owners if o.get('findings')]
    n = sum(len(o['findings']) for o in matched)
    console.print(heading('Dependency audit', 'info', plural(n, 'match', 'matches'), history.stamp(
        dict(finished_at=report.get('checked_at')))))
    if selected:
        console.print(line((label(selected['tool']), 'bold'), ' ', plain(selected['version']),
                           (' · ' + plain(selected.get('coverage', '')), 'quiet')))
        for f in selected.get('findings', []):
            console.print(row('·', line(plain(f['package']), ' ', plain(f['version']), '  ', advisory(f))))
            console.print(row('', f.get('summary', '')))
            if f.get('fixed_versions'):
                console.print(row('', 'Listed fixes · ' + ', '.join(f['fixed_versions'])))
            if selected.get('update'):
                console.print(row('↳', reporting.owner_fix_text(selected, f)))
            review = f.get('review', {})
            if review:
                console.print(row('', 'Review · ' + review['assessment'] + ' ' + review.get('reason', '')))
        if n:
            console.print(row('↳', 'Use --verbose for evidence and review IDs.'))
    else:
        if report.get('review_error'):
            console.print(notice(report['review_error']))
        for owner, score, count, fixed in reporting.affected_tools(owners):
            name = label(owner['tool'])
            console.print(row('·', line((name, 'bold'), ('  ' + plain(owner['version']), 'quiet'),
                '  ' + plural(count, 'match', 'matches') + f' · {fixed} with listed fixes',
                (f' · peak {score:g}' if score >= 0 else '', 'warn'))))
            if any(f.get('owner_fix') == 'verified' for f in owner['findings']):
                console.print(notice('Verified tool update available · mise run maintenance:update'))
        if report.get('review_counts'):
            console.print(row('·', ' · '.join(f'{n} {name}' for name, n in report['review_counts'].items())))
        if matched:
            console.print(action('mise run maintenance:dependencies --tool ' + shlex.quote(plain(matched[0]['tool']))))
    for reason, names in reporting.dependency_coverage(owners).items():
        console.print(notice(reason + ' · ' + ', '.join(names)))


def inventory(console, items, counts, errors, filtered):
    if __package__:
        from . import managed_inventory as data
    else:
        import managed_inventory as data
    wide = console.width >= 74
    summary = ' · '.join(f"{counts.get(group, 0)} {group.lower()}" for group in ('Apps', 'Tools', 'Native'))
    console.print(heading('This Mac', 'info', summary, f'{len(items)} shown' if filtered else ''))
    if not items:
        console.print(notice('No matches. Try a shorter name or a category such as apps.', 'quiet'))
    signals = {'deferred': ('↷', 'warn'), 'update-available': ('↑', 'info'),
               'repair-required': ('!', 'bad'), 'review': ('!', 'warn'),
               'authorization': ('↷', 'warn'), 'unverified': ('?', 'quiet')}
    for group in data.GROUPS:
        records = [r for r in items if r['group'] == group]
        if not records:
            continue
        tone = 'hint' if group in ('Apps', 'Managers') else 'info' if group == 'Tools' else 'quiet'
        section = Table.grid(expand=True, padding=(0, 1))
        section.add_column(ratio=1)
        section.add_column()
        has_targets = any(r.get('slug') for r in records)
        section.add_row(line((group, 'bold ' + tone), ('  ' + str(len(records)), 'quiet')),
                        Text('Update name' if has_targets else '', 'quiet'))
        console.print()
        console.print(section)
        grid = Table.grid(expand=True, padding=(0, 1))
        if wide:
            grid.add_column(width=22)
        grid.add_column(ratio=1)
        if has_targets:
            grid.add_column(width=19 if wide else min(17, console.width // 3), justify='right')
        for r in records:
            status = r.get('app_status', {})
            symbol, shade = signals.get(status.get('state'), (' ', 'quiet'))
            name = line((symbol + ' ', shade), (plain(r['name']), 'bold'))
            version = line((plain(r['value']), 'warn' if r['value'] in ('missing','unverified') else 'ok'))
            if status.get('detail') and status['state'] != 'repair-required':
                version.append('  ' + plain(status['detail']), shade)
            if r.get('reason'):
                version.append('  ' + data.detail(r), 'quiet')
            cells = [name, version] if wide else [line(name, '  ', version)]
            if has_targets:
                cells.append(Text(plain(r.get('slug', '')), 'info'))
            grid.add_row(*cells)
        console.print(grid)
    for key, problem in errors.items():
        console.print(notice(f'{key} · {problem}', 'bad'))
    if items:
        console.print()
        console.print(line(('Search  ', 'quiet'), ('mise run maintenance:list --interactive', 'info')))
        choices = [r['slug'] for r in items if r.get('slug')]
        if choices:
            example = choices[0] if filtered else 'grok-build' if 'grok-build' in choices else choices[0]
            console.print(line(('Preview ', 'quiet'), ('mise run maintenance:check ' + example, 'info')))


def storage(console, report):
    size = host_cleanup.human
    desc = [('App installers', report['installer_bytes']), ('Shared downloads', report['shared_bytes']),
            ('Other cache', report['cache_bytes'] - report['installer_bytes'] - report['shared_bytes'])]
    console.print(heading('Storage' if report.get('dry_run', True) else 'Before cleanup',
                          'info', 'Mise cache', size(report['cache_bytes'])))
    for name, value in desc:
        console.print(line((name.ljust(18), 'bold'), size(value)))
    for name, value in report['rust'].items():
        console.print(row('·', 'Rust ' + name.split('-')[0] + ' · ' + size(value) + ' ' + report.get('rust_policy', {}).get(name, '')))
    if 'archives' in report:
        host_cleanup.describe_cleanup(report)


class Activity:
    """One transient display for active work. Never capture subprocess output or input."""
    def __init__(self, console, title, detail=lambda: ''):
        self.console, self.title, self.detail = console, title, detail
        self.lock = threading.Lock()
        self.started = time.monotonic()
        self.current = {}
        self.done = 0
        self.highlights = []
        self.phase = None
        self.total = None
        self.motion = os.environ.get('MAINTENANCE_MOTION') != 'off'
        self.live = None

    def begin(self, name, key=None):
        with self.lock:
            self.current.setdefault(name, time.monotonic())
            if key and self.title in ('Updating', 'Checking'):
                self.phase = max(self.phase or 0, phase(key))
        if self.live is None:
            self.live = Live(console=self.console, get_renderable=self.frame, transient=True,
                             refresh_per_second=7 if self.motion else 1, redirect_stderr=False,
                             redirect_stdout=False)
            self.live.start(refresh=True)

    def end(self, name, result):
        with self.lock:
            self.current.pop(name, None)
            self.done += 1
            if result.get('state') in ('failed', 'interrupted', 'deferred-running-app', 'deferred-authorization'):
                self.highlights.append(('!' if result['state'].startswith('deferred') else '×', name))
            elif result.get('changes') or result.get('plans'):
                self.highlights.append(('↑' if result.get('plans') else '✓', name))

    def frame(self):
        clock = time.monotonic()
        with self.lock:
            current, highlights, done = list(self.current.items()), self.highlights[-2:], self.done
            stage, total = self.phase, self.total
        spin = '⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏'[int(clock*7) % 10] if self.motion else '›'
        count = f'{done}/{total} steps' if total and done <= total else f'{done} done'
        parts = [heading(spin + ' ' + self.title, 'info', count, seconds(clock-self.started))]
        if stage is not None:
            phases = Text()
            for i, text in enumerate(('Setup','Tools','Apps','Finish')):
                phases.append(('· ' if i != stage else '› ')+text+'  ',
                              'bold info' if i==stage else 'quiet')
            parts.append(phases)
        if total and done<=total and self.console.width >= 40:
            cells = min(45, self.console.width - 4)
            n = int(cells * done / total)
            parts.append(line(('━'*n,'info'),('━'*(cells-n),'rail')))
        for name, stamp in current:
            parts.append(row('›', line((plain(name), 'bold'), ('  '+seconds(clock-stamp), 'quiet')), 'info'))
        if self.detail():
            parts.append(row('↳', self.detail()))
        for mark, name in highlights:
            parts.append(row(mark, name, {'!':'warn','×':'bad','✓':'ok','↑':'info'}[mark]))
        return Group(*parts)

    def close(self):
        if self.live:
            self.live.stop()
            self.live = None


def phase(key):
    if key in ('shell-repositories', 'mise', 'setup'):
        return 0
    if key in ('bootstrap-drift', 'package-previews','cleanup','cache','shell-doctor'):
        return 3
    return 2 if key.startswith('brew') else 1


def verify_lines(run, width):
    failed = run['state'] != 'success'
    yield heading('× Verification failed' if failed else '✓ Verified', 'bad' if failed else 'ok',
                  run.get('mode', 'Local') + ' · local only', seconds(run['elapsed_seconds']))
    for title, result in run.get('results', {}).items():
        if result['state'] == 'failed':
            yield row('×', title+' · '+result['error'], 'bad')
        elif result.get('tests'):
            skipped = f" · {result['skipped']} skipped" if result.get('skipped') else ''
            yield row('✓', f"{result['tests']} tests passed" + skipped, 'ok')
    timed = history.slowest(run)
    for title, elapsed in timed[:3]:
        name = {'Fresh Mac restore and runtime bundles':'Mac restore', 'Unit and integration tests':'Tests',
                'Pinned shell plugins and login':'Zsh login'}.get(title, title)
        yield meter(name, elapsed, timed[0][1], width, 'hint' if timed[0][0] == title else 'info')
    if len(timed)>3:
        yield row('↳', 'Concurrent checks overlap · mise run maintenance:inspect --source verify')
