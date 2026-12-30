"""Terminal, status, and dependency reports. No installers or update decisions."""
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import sys
import textwrap
import threading
import time
from typing import NamedTuple

if __package__:
    from . import app_versions, audit_reviews, dependency_audit, host_cleanup, terminal_runtime
    from .maintenance_support import NATIVE_AVAILABILITY_NOTE, replacement_app, retry_notice
    from .report_formatting import changed_rows, failure_detail, format_change, label, outcome, plain, plural
else:
    import app_versions, audit_reviews, dependency_audit, host_cleanup, terminal_runtime
    from maintenance_support import NATIVE_AVAILABILITY_NOTE, replacement_app, retry_notice
    from report_formatting import changed_rows, failure_detail, format_change, label, outcome, plain, plural


class Console:
    def __init__(self, *, verbose=False, json_output=False, state_dir=None, scheduled=False):
        self.verbose, self.json_output = verbose, json_output
        self.stdout, self.stderr = sys.stdout, sys.stderr
        self.terminal = self.stdout.isatty() and os.environ.get('TERM') != 'dumb'
        self.color = self.terminal and 'NO_COLOR' not in os.environ
        self._stop = threading.Event()
        self._thread = None
        self._width = 0
        self.completed_steps = 0
        self.detail = ''
        self.state_dir = state_dir
        self.ui = self.display = self.activity = None
        self.operation = None
        if not (scheduled or verbose or json_output) and terminal_runtime.interactive(self.stdout):
            self.ui = terminal_runtime.load()
            if self.ui:
                self.display = self.ui.terminal(self.stdout)
            else:
                print('Using plain output · terminal UI unavailable · run mise run setup:terminal', file=self.stderr)

    def render(self, view, *args):
        if not self.ui:
            return False
        try:
            getattr(self.ui, view)(self.display, *args)
            return True
        except Exception as exc:
            print('Using plain output · ' + plain(exc), file=self.stderr)
            return False

    def paint(self, text, code):
        return f'\033[{code}m{text}\033[0m' if self.color else text

    def say(self, text='', force=False):
        if force or not self.json_output:
            print(text, file=self.stdout, flush=True)

    @property
    def columns(self):
        return max(12, min(100, shutil.get_terminal_size((88, 24)).columns - 1))

    def line(self, text, *, indent=0, color=None):
        wrapped = textwrap.fill(plain(text), width=self.columns, initial_indent=' ' * indent,
                                subsequent_indent=' ' * indent, break_on_hyphens=False)
        self.say(self.paint(wrapped, color) if color else wrapped)

    def starting(self, name, check_only):
        self.detail = ''
        if self.ui:
            if self.activity is None:
                title = self.operation or ('Checking' if check_only else 'Updating')
                self.activity = self.ui.Activity(self.display, title, lambda: self.detail)
            self.activity.begin(label(name), name)
            return
        self.stop_progress()
        if self.json_output:
            return
        if self.verbose:
            self.say(f'Checking {label(name)}…')
        elif self.terminal:
            self._stop.clear()
            start = time.monotonic()
            def animate():
                frames = '⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏'
                index = 0
                while not self._stop.is_set():
                    detail = f' · {self.detail}' if self.detail else ''
                    text = f'{frames[index % len(frames)]} Step {self.completed_steps + 1} · {label(name)}{detail}  {time.monotonic() - start:.0f}s'
                    columns = shutil.get_terminal_size((80, 24)).columns
                    text = text[:max(1, columns - 1)]
                    self.stdout.write('\r\033[2K' + text)
                    self.stdout.flush()
                    self._width = len(text)
                    index += 1
                    self._stop.wait(0.08)
            self._thread = threading.Thread(target=animate, daemon=True)
            self._thread.start()

    def stop_progress(self):
        if self.activity:
            self.activity.close()
        self.activity = None
        self._stop.set()
        if self._thread:
            self._thread.join()
            self._thread = None
        if self._width:
            self.stdout.write('\r\033[2K')
            self.stdout.flush()
            self._width = 0

    def finished(self, name, result):
        if self.activity:
            self.activity.end(label(name), result)
            return
        self.stop_progress()
        self.completed_steps += 1
        if self.verbose:
            symbol, detail, color = outcome(result)
            elapsed = f"  {result['elapsed_seconds']:.1f}s" if 'elapsed_seconds' in result else ''
            self.say(f'{self.paint(symbol, color)} {label(name)}: {detail}{elapsed}')

    def summary(self, report, *, show_steps=False):
        self.stop_progress()
        if self.json_output:
            print(json.dumps(report, indent=2), file=self.stdout, flush=True)
            return
        if report['state'] == 'not-run-yet':
            self.say('No maintenance run has been recorded yet.')
            return
        if report['state'] == 'already-running':
            self.say('Another maintenance run is active; skipped.')
            return
        if report['state'] == 'skipped-busy':
            self.say(f"Scheduled maintenance skipped after waiting {report['waited_seconds']:.0f}s for another run to finish.")
            return
        rows = collect(report, self.verbose)
        if self.render('summary', report, rows, self.state_dir, show_steps):
            return
        if show_steps:
            stamp = report.get('started_at')
            self.say('Last run: ' + (datetime.fromisoformat(stamp).astimezone().strftime('%Y-%m-%d %H:%M %Z') if stamp else 'unknown'))
            if self.verbose:
                for name, result in report.get('results', {}).items():
                    self.finished(name, result)
        results = report.get('results', {})
        failures, waiting, limits, notes, available = rows
        security = []
        preview = report.get('check_only', False)
        audit = results.get('audit', {})
        for finding in audit.get('vulnerabilities', []):
            fixes = ', '.join(finding.get('fixed', []))
            advice = f'Fix listed in {fixes}. Check for an eligible update.' if fixes else 'No fixed version listed. Maintenance will recheck.'
            severity = f" · {finding['severity']}" if finding.get('severity') else ''
            description = finding['summary'].replace('`', '').rstrip('.')
            tool = 'Cargo crate' if finding.get('version_scheme') == 'crate' else label(finding['tool'])
            security.append((f"{tool} {finding['version']}  ·  {finding['id']}{severity}",
                             f"{description}. {advice}"))
        unchecked = ', '.join(label(item['tool']) for item in audit.get('unchecked', [])
                              if not (item['tool'] == 'rust' and audit.get('rust_checks')))
        if unchecked:
            limits.append(f'No advisory source for {unchecked}.')
        dependencies = results.get('dependency-audit', {})
        owners = dependencies.get('owners', {}).values()
        affected = [owner for owner in owners if owner.get('findings')]
        coverage = dependency_coverage(owners)
        elapsed = report.get('elapsed_seconds')
        if elapsed is None and report.get('finished_at') and report.get('started_at'):
            elapsed = (datetime.fromisoformat(report['finished_at']) - datetime.fromisoformat(report['started_at'])).total_seconds()
        changes = report.get('changes', [])
        drift = results.get('bootstrap-drift', {})
        cache = results.get('cache', {})
        title = {'fast':'Fast tool update', 'security':'Security scan'}.get(report.get('origin'),
                    'Update preview' if preview else 'Maintenance')
        if report['state'] == 'interrupted':
            title, color = title + ' interrupted', '31'
        elif failures or report['state'] == 'failed':
            title, color = title + ' finished with errors', '31'
        elif security or affected or limits or coverage or waiting or drift.get('differences'):
            title, color = title + ' complete', '36'
        else:
            title, color = title + ' complete', '32'
        self.say(self.paint(title, '1;' + color) + (f'  {elapsed:.1f}s' if elapsed is not None else ''))
        blocked = sum(row['state'] == 'blocked' for row in results.values())
        counts = [plural(len(results) - len(failures) - blocked, 'step') + ' completed', plural(len(failures), 'error')]
        if blocked:
            counts.append(f'{blocked} skipped')
        if audit.get('state') in ('clear', 'advisories'):
            prefix = 'active ' if audit.get('inactive_vulnerabilities') else ''
            counts.append(plural(len(security), prefix + 'advisory', prefix + 'advisories'))
        elif report.get('origin') == 'fast':
            counts.append('tools only · audits and apps skipped')
        elif report.get('origin') == 'targeted':
            counts.append(('early · ' if report.get('early') else '') + ', '.join(report['targets']))
        elif not audit and report.get('schema_version', 0) >= 4:
            counts.append('audit did not run')
        if audit.get('inactive_vulnerabilities'):
            counts.append(plural(len(audit['inactive_vulnerabilities']), 'inactive match', 'inactive matches'))
        if 'match_count' in dependencies:
            counts.append(plural(dependencies['match_count'], 'dependency match', 'dependency matches'))
        self.say(' · '.join(counts))
        setup = results.get('setup', {})
        revision = (results.get('shell-repositories', {}).get('after') or {}).get('~/.config/mise', {})
        if setup.get('mode') and revision.get('value'):
            summary = 'unchanged setup reused' if setup['mode'] == 'reused' else 'full setup check'
            self.line(f"Bootstrap {revision['value'][:10]} · {summary}", color='2')
        if report.get('schema_version', 0) < 2:
            self.say('This older report did not record installed changes.')
        elif preview:
            self.say('Preview only. No updates applied.')
        elif report.get('origin') == 'security' and not report.get('apply'):
            self.say('Scan only. No updates applied.')
        elif not changes and not cache.get('files') and 'cleanup' not in results:
            incomplete = failures or report.get('inventory_errors_before') or report.get('inventory_errors_after') or any(
                r.get('observation_errors') for r in results.values())
            self.say('No changes verified.' if incomplete else 'No changes this run.')
        self.section('Failed', failures, '31')
        if drift.get('detail'):
            self.line('Configuration  ' + drift['detail'], color='33' if drift.get('differences') else '2')
        if cache.get('detail') and (cache.get('files') or self.verbose):
            self.line('Mise cache  ' + cache['detail'], color='2' if preview else '32')
        if report.get('temporary_installer_bytes'):
            self.line('Temporary installer cache cleared · ' + host_cleanup.human(report['temporary_installer_bytes']))
        if results.get('cleanup', {}).get('detail'):
            self.line(results['cleanup']['detail'])
        self.section('Security advisories', security, '33')
        retained = audit.get('inactive_vulnerabilities', [])
        if retained:
            rows = []
            for item in retained:
                owner = ('Rust ' + item['rust_toolchain'] + ' · ') if item.get('rust_toolchain') else ''
                rows.append(f"{owner}{label(item['tool'])} {item['version']} · {item['id']} · {item['summary']}")
            rows.append('Review project pins before changing retained versions. No automatic change.')
            self.section('Inactive versions · review only', rows, '33')
        if affected:
            overview = f"Advisories matched packages in {plural(len(affected), 'tool')}."
            review = (review_overview(dependencies) if 'review_counts' in dependencies else [overview]) + dependency_trend(report)
            if not preview:
                review.append('Review by tool: mise run maintenance:dependencies')
            self.section('Dependency advisories', review, '33')
        self.section('Waiting', waiting, '33')
        self.section('Available to update', available, '1')
        if preview and results.get('mise', {}).get('plans'):
            self.say('  Mise updates automatically. To update now, run mise run maintenance:update.')
        heading = 'Observed during preview' if preview else 'Changed this run'
        self.section(heading + (' (partial results)' if failures else ''), changed_rows(changes), '32')
        self.section('Changed before this run', changed_rows(report.get('since_previous_run', [])), '1')
        self.section('Check coverage', limits, '33')
        self.section('Dependency audit coverage', [f"{reason}: {', '.join(names)}." for reason, names in coverage.items()], '33')
        self.section('Other notes', notes, '2')
        if failures or self.verbose:
            self.say(self.paint(f"Log  {report.get('log', str(Path.home() / 'Library/Logs/mise-maintenance.log'))}", '2'))

    def section(self, heading, rows, color):
        if not rows:
            return
        self.say()
        self.say(self.paint(heading, color))
        width = max(20, min(96, shutil.get_terminal_size((88, 24)).columns - 1))
        for row in dict.fromkeys(rows):
            if isinstance(row, tuple):
                title, detail = row
                self.say(textwrap.fill(plain(title), width=width, initial_indent='  ', subsequent_indent='    '))
                indent = '    '
            else:
                detail, indent = row, '  '
            self.say(textwrap.fill(plain(detail), width=width, initial_indent=indent,
                                   subsequent_indent='    ', break_on_hyphens=False))


class Rows(NamedTuple):
    failures: list
    waiting: list
    limits: list
    notes: list
    available: list


def collect(report, verbose=False):
    """Use identical ownership, deferral and verification rules in every view."""
    results = report.get('results', {})
    failures, waiting, limits, notes, available = [], [], [], [], []
    replaced_apps = []
    plans = report.get('planned_changes', [])
    for name, result in results.items():
        title, state = label(name), result['state']
        vendor = result.get('vendor_check', {})
        stage_plans = [p for p in plans if p.get('stage') == name] or result.get('plans', [])
        messages = [msg.strip() for msg in result.get('notes', [])]
        receipt = result.get('receipt', {})
        app = result.get('app_status', {})
        if verbose and receipt:
            notes.append(f"{title} · receipt {receipt.get('version', receipt['status'])} · {receipt['status']}")
            if app:
                notes.append(f"{title} · {app_versions.detail(app)}")
        if state not in ('failed', 'interrupted'):
            if app.get('state') in ('repair-required', 'review'):
                limits.append(f"{title} · {app['detail']}")
            elif app.get('state') == 'unverified' and vendor.get('state') not in ('unverified', None):
                limits.append(f"{title} · {app['detail']}")
            elif not app and receipt.get('status') in ('unreadable','multiple','missing','receipt ahead','different'):
                limits.append(f"{title} · check receipt · {receipt['status']}")
        # Older reports counted a running self-updater as a confirmed deferral.
        self_updating = state == 'self-updating' or (state in ('checked', 'deferred-running-app') and not stage_plans
                        and not vendor and 'installed app is running and updates itself' in messages)
        if state in ('failed', 'interrupted'):
            failures.append(f"{title}: {failure_detail(result)}")
        elif state == 'blocked':
            waiting.append(f"{title} — {result['detail']}")
        elif self_updating:
            if vendor.get('state') == 'update-available':
                waiting.append(f"{title}: {vendor['available']} available via the built-in updater.")
            elif verbose:
                notes.append(f'{title} uses its own updater while open.')
        elif state == 'deferred-running-app' or result.get('running') and stage_plans:
            target = ', '.join(format_change(p, planned=True) for p in stage_plans) or title
            waiting.append(f'{target} — close the app before the next run.')
        elif state == 'deferred-authorization':
            target = ', '.join(format_change(p, planned=True) for p in stage_plans) or title
            waiting.append(f'{target} — run mise run maintenance:zoom in Terminal to authorize.')
        else:
            available.extend(format_change(p, planned=True) for p in stage_plans)
        ambiguous = 'installed app is current, newer, or incomparable' in messages and not stage_plans and not vendor
        if ambiguous or state == 'availability-unknown' or result.get('plan_unverified') or vendor.get('state') == 'unverified':
            reason = vendor.get('error') or 'Mise could not confirm whether an update is available.'
            limits.append(f'{title}: {reason}')
        if result.get('observation_errors'):
            limits.append(f"{title}: change verification incomplete ({', '.join(result['observation_errors'])}).")
        limits.extend(result.get('plan_issues', []))
        for note in messages:
            if note in ('installed app is running and updates itself', 'installed app is current, newer, or incomparable',
                        NATIVE_AVAILABILITY_NOTE) or (
                        note.startswith('Official vendor check unavailable:') and vendor.get('error')):
                continue
            if not verbose and replacement_app(note):
                replaced_apps.append(title)
                continue
            if not verbose and result.get('native_upgrade') and retry_notice(note):
                continue
            hold = re.fullmatch(r'newer (.+?) release (\S+) \(released .+?, eligible (.+?)\) ignored by minimum_release_age .*', note)
            if hold:
                waiting.append(f'{label(hold[1])} {hold[2]} becomes eligible {hold[3]}.')
            else:
                notes.append(f'{title}: {note}')
    available.extend(format_change(p, planned=True) for p in plans if p.get('stage') not in results)
    if report.get('inventory_errors_before') or report.get('inventory_errors_after'):
        for stage in sorted(set(report.get('inventory_errors_before', {})) | set(report.get('inventory_errors_after', {}))):
            if not results.get(stage, {}).get('observation_errors'):
                limits.append(f'{label(stage)}: incomplete inventory for comparisons between runs.')

    if replaced_apps:
        apps = list(dict.fromkeys(replaced_apps))
        names = ' and '.join(filter(None, [', '.join(apps[:-1]), apps[-1]]))
        notes.append(f"macOS may ask you to grant permissions again for {names}.")
    return Rows(failures, waiting, limits, notes, available)


def dependency_coverage(owners):
    reasons = {'No identifiable dependency inventory': 'No inventory',
               'Linked outside the Mise install store': 'Outside the Mise install folder'}
    groups = {}
    for owner in owners:
        note = owner.get('coverage_note')
        reason = reasons.get(note, note)
        if not reason and owner.get('coverage') == 'partial':
            reason = 'Partial inventory'
        if reason:
            groups.setdefault(reason, []).append(label(owner['tool']))
    return groups


def compare_dependency_matches(previous, current):
    def snapshot(run):
        audit = run.get('results', {}).get('dependency-audit', {})
        if audit.get('state') not in ('clear', 'limited', 'advisories'):
            return None
        scope, matches = [], set()
        for owner in audit.get('owners', {}).values():
            scope.append((owner['tool'], owner['coverage'], owner.get('coverage_note'), tuple(owner['evidence'])))
            for f in owner['findings']:
                matches.add((owner['tool'], f['ecosystem'], f['package'], f['version'], f['id']))
        # With multiple active versions the match count includes each installation.
        if len({s[0] for s in scope}) != len(scope):
            return None
        return sorted(scope), matches
    old, new = snapshot(previous), snapshot(current)
    if old is None or new is None or old[0] != new[0]:
        return None
    added = new[1] - old[1]
    for owner in current['results']['dependency-audit']['owners'].values():
        for f in owner['findings']:
            if 'review_token' in f:
                f['new_since_previous'] = (owner['tool'], f['ecosystem'], f['package'], f['version'], f['id']) in added
    return {'added': len(added), 'no_longer_reported': len(old[1] - new[1])}


def dependency_trend(saved):
    changes = saved.get('dependency_match_changes')
    if changes is None:
        return []
    added, gone = changes['added'], changes['no_longer_reported']
    if added or gone:
        return [f'Since the previous update: {added} newly reported · {gone} no longer reported.']
    return ['Same matches as the previous update.']


def advisory_score(finding):
    try:
        value = float(finding.get('severity'))
    except (ValueError, TypeError):
        return -1
    return value if 0 <= value <= 10 else -1


def severity_display(score):
    if score < 0:
        return 'Unscored', '2'
    for minimum, name, color in ((9, 'Critical', '1;31'), (7, 'High', '1;33'), (4, 'Medium', '36'),
                                 (0.1, 'Low', '0'), (0, 'None', '0')):
        if score >= minimum:
            return f'{name} {score:.1f}', color


def affected_tools(owners):
    rows = []
    for owner in owners:
        findings = owner['findings']
        if findings:
            rows.append((owner, max(map(advisory_score, findings)), len(findings),
                         sum(bool(f.get('fixed_versions')) for f in findings)))
    return sorted(rows, key=lambda row: (-row[1], -row[2], label(row[0]['tool']), row[0]['version']))


def component_routes(finding):
    # Older saved reports retain the same evidence paths even without the components field.
    return {tuple(src['components']) if 'components' in src else
            dependency_audit.shipping_components(src, finding['package']) for src in finding['sources']}


def dependency_tool_label(owner, *, with_version=False):
    routes = {route for f in owner['findings'] for route in (component_routes(f) or {()})}
    name = label(owner['tool'])
    if with_version:
        name += ' ' + owner['version']
    if len(routes) == 1:
        return ' → '.join((name, *next(iter(routes))))
    return name


def dependency_table(console, rows):
    names = [plain(dependency_tool_label(owner)) for owner, *_ in rows]
    name_width = max(len('Dependency source'), *map(len, names))
    version_width = max(len('Tool version'), *(len(plain(row[0]['version'])) for row in rows))
    score_width = max(len('Top score'), *(len(severity_display(score)[0]) for _, score, _, _ in rows))
    header = f"  {'Dependency source':<{name_width}}  {'Tool version':<{version_width}}  {'Top score':<{score_width}}  {'Matches':>7}  {'With a fix':>10}"
    wide = len(header) <= console.columns
    if wide:
        console.say(console.paint(header, '1'))
    for name, (owner, score, count, fixes) in zip(names, rows):
        version = plain(owner['version'])
        severity, color = severity_display(score)
        if wide:
            colored = console.paint(severity.ljust(score_width), color)
            console.say(f'  {name:<{name_width}}  {version:<{version_width}}  {colored}  {count:>7}  {fixes:>10}')
        else:
            console.line(f'{dependency_tool_label(owner, with_version=True)} · {severity}', indent=2, color='1')
            console.line(f"{plural(count, 'match', 'matches')} · {fixes} with fixes", indent=4)


def reopened_reviews(owners):
    groups = {}
    for owner in owners:
        for finding in owner['findings']:
            review = finding.get('review', {})
            if review.get('assessment') == 'changed':
                prior = review.get('previous', {}).get('tool_version')
                groups.setdefault((label(owner['tool']), owner['version'], prior), []).append(finding)
    rows = []
    for (name, version, prior), findings in sorted(groups.items(), key=lambda item: (-len(item[1]), str(item[0]))):
        versions = f'{prior} → {version}' if prior and prior != version else version
        detail = [f'Reopened · {name} {versions}', plural(len(findings), 'match', 'matches') + ' to recheck']
        package_fields = {'dependency_version', 'advisory', 'sources'}
        comparable = [f['review']['changed_inputs'] for f in findings if 'changed_inputs' in f['review']
                      and not package_fields.intersection(f['review']['uncompared_inputs'])]
        same = sum(not package_fields.intersection(fields) for fields in comparable)
        if same:
            detail.append(f'{same} with unchanged package version, advisory and sources')
        for field in ('dependency_version', 'advisory', 'sources', 'coverage', 'platform', 'build'):
            if field == 'build' and prior != version:
                continue
            n = sum(field in f['review'].get('changed_inputs', []) for f in findings)
            if n:
                detail.append(f"{audit_reviews.EVIDENCE_LABELS[field]} changed for {n}")
        if len(comparable) < len(findings):
            detail.append('previous evidence unavailable for ' + str(len(findings) - len(comparable)))
        if len(findings) == 1:
            detail.append(findings[0]['package'])
        rows.append(' · '.join(detail))
    return rows


def review_overview(report):
    counts = report['review_counts']
    owners = report['owners'].values()
    lines = []
    if report.get('review_error'):
        lines.append('Local review history: ' + report['review_error'])
    verified = [f"{label(o['tool'])} {o['update']['version']}" for o in owners
                if any(f.get('owner_fix') == 'verified' for f in o['findings'])]
    if verified:
        lines.append('Verified update available: ' + ', '.join(verified) + '. Run mise run maintenance:update.')
    def priority(f):
        assessment = f['review']['assessment']
        return 'new' if assessment == 'unreviewed' and f.get('new_since_previous') else assessment

    lines.extend(reopened_reviews(owners))
    for status, heading in [('new', 'New since the previous update'),
                            ('unreviewed', 'Awaiting review'), ('relevant', 'Relevant to this Mac')]:
        groups = []
        for owner in owners:
            findings = [f for f in owner['findings'] if priority(f) == status]
            if findings:
                names = sorted({f['package'].split('/')[-1] for f in findings})
                if status == 'relevant' or len(findings) <= 3:
                    detail = ', '.join(names)
                else:
                    detail = f'{len(findings)} matches'
                groups.append((len(findings), label(owner['tool']), detail))
        if not groups:
            continue
        groups.sort(key=lambda row: (-row[0], row[1]))
        total = sum(count for count, _, _ in groups)
        lines.append(f"{heading} ({total}): " + ' · '.join(f'{name} ({detail})' for _, name, detail in groups) + '.')
    other = [(counts.get(k, 0), wording) for k, wording in
             [('unconfirmed', 'unconfirmed'), ('outside', 'outside scope'), ('notice', 'maintenance notices')]]
    if any(c for c, _ in other):
        lines.append('Previously reviewed: ' + ' · '.join(f'{c} {word}' for c, word in other if c) + '.')
    eligible = [o for o in owners if o.get('update', {}).get('state') == 'eligible' and o['findings']]
    for o in eligible:
        findings = o['findings']
        still = sum(f.get('owner_fix') == 'still-matches' for f in findings)
        unknown = sum('owner_fix' not in f for f in findings)
        states = [f'{n} {name}' for n, name in ((still, 'still match'), (unknown, 'unverified')) if n]
        if states:
            lines.append(f"{label(o['tool'])} {o['update']['version']} is eligible: " + ', '.join(states) + '.')
    if any(o.get('update', {}).get('state') == 'unknown' for o in owners):
        lines.append('Mise could not confirm update eligibility for some tools.')
    elif not eligible and any(o.get('update', {}).get('state') == 'current' for o in owners):
        lines.append('No eligible owning-tool update is available for these matches.')
    return lines


def owner_fix_text(owner, finding):
    update = owner.get('update', {})
    state = update.get('state')
    if state == 'locked':
        return 'Update the terminal lockfile in the bootstrap repo, verify it and run maintenance:update.'
    if state == 'current':
        return 'Waiting for an eligible release of ' + label(owner['tool']) + '.'
    if state != 'eligible':
        return 'Owning-tool update eligibility unverified.'
    candidate = f"{label(owner['tool'])} {update['version']}"
    if finding.get('owner_fix') == 'verified':
        return f"Verified fix in {candidate} (ships {', '.join(finding['replacement_versions'])}). Run mise run maintenance:update."
    if finding.get('owner_fix') == 'still-matches':
        return f'{candidate} is eligible and still matches this advisory.'
    return f'{candidate} is eligible. A fix in that release is unverified.'


def dependency_detail(console, owner):
    findings = owner['findings']
    console.say()
    console.line(f"{label(owner['tool'])} {owner['version']}", color='1')
    if not owner['package_count']:
        console.line(owner.get('coverage_note') or 'No package versions identified.')
        return
    info = f"{plural(owner['package_count'], 'package version')} checked"
    if owner['coverage'] == 'partial':
        info += ' · partial inventory'
    console.line(info + ' · ' + plural(len(findings), 'advisory match', 'advisory matches'))
    for f in sorted(findings, key=lambda f: (-advisory_score(f), f['package'], f['version'], f['id'])):
        severity, _ = severity_display(advisory_score(f))
        console.say()
        routes = component_routes(f)
        package = f"{f['package']} {f['version']}"
        if len(routes) == 1 and () not in routes:
            package = ' → '.join((label(owner['tool']), *next(iter(routes)), package))
        console.line(f"{package}  ·  {severity}", indent=2, color='1')
        if len(routes) > 1:
            for route in sorted(routes):
                console.line(' → '.join((label(owner['tool']), *route, f['package'])), indent=4)
        if f.get('summary'):
            console.line(f['summary'].replace('`', ''), indent=4)
        fixes = ', '.join(f.get('fixed_versions', []))
        if 'line_fixes' in f:
            line = ', '.join(f['line_fixes'])
            fix = ('Dependency fix on this release line: ' + line if line else
                   'No fix verified on this dependency release line' if fixes else 'No dependency fix listed')
        else:
            fix = f'Fix listed: {fixes} (release line unverified)' if fixes else 'No dependency fix listed'
        console.line(f"{f['id']}  ·  {fix}", indent=4)
        if 'review' in f:
            review = f['review']
            assessment = review['assessment']
            title = audit_reviews.ASSESSMENTS.get(assessment, 'Reopened' if assessment == 'changed' else 'Awaiting review')
            console.line(title + (' · ' + review['reason'] if review.get('reason') else ''), indent=4)
            if assessment == 'changed' and 'previous' in review:
                prior = review['previous']
                console.line(f"Prior assessment · {audit_reviews.ASSESSMENTS[prior['assessment']]} · {prior['reason']}", indent=4)
                reasons = []
                for field in review.get('changed_inputs', []):
                    if field == 'tool_version':
                        reasons.append(f"tool {prior['tool_version']} → {owner['version']}")
                    elif field == 'dependency_version':
                        reasons.append(f"dependency {prior['dependency_version']} → {f['version']}")
                    else:
                        reasons.append(audit_reviews.EVIDENCE_LABELS[field])
                console.line('Changed · ' + ', '.join(reasons) if reasons else 'Exact reason unavailable from the saved evidence.', indent=4)
            console.line(owner_fix_text(owner, f), indent=4)
            if console.verbose:
                console.line('Review ID: ' + f['review_token'][:16], indent=4)
        if console.verbose:
            for src in f.get('sources', []):
                console.line(f"{src['kind']} · {src['path']}", indent=4, color='2')
            console.line(f.get('url', ''), indent=4)
        elif {s['kind'] for s in f.get('sources', [])} == {'published lockfile'}:
            console.line('Evidence from the lockfile only', indent=4, color='2')
