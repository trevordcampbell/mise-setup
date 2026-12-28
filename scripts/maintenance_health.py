"""Report verification, runner waits and publication independently of host health."""
from datetime import datetime, timezone
import re

if __package__:
    from .github_public import github_json
    from .verification import mac_success
else:
    from github_public import github_json
    from verification import mac_success

ROOT = 'https://api.github.com/repos/trevordcampbell/mise-setup/'
JOB = re.compile(r'verify \((ubuntu-latest|macos-26), ([\d.]+)\) / (portable|reused|followup|full) / ([a-f0-9]{40})(?:#(\d+))?')
FAILED = {'failure', 'cancelled', 'timed_out', 'action_required', 'startup_failure', 'stale', 'skipped'}


def age(now, stamp):
    return max(0, int((now - datetime.fromisoformat(stamp)).total_seconds()))


def duration(seconds):
    if seconds < 60:
        return f'{seconds}s'
    if seconds < 3600:
        return f'{seconds//60}m {seconds%60:02d}s'
    return f'{seconds//3600}h {seconds%3600//60:02d}m'


def lookup(path):
    return github_json(ROOT + (path if path.startswith('check-runs/') else 'actions/' + path), timeout=6)


def summarize(run, jobs, now, fetch):
    status = run.get('conclusion') or run['status']
    report = dict(run_id=run['id'], attempt=run['run_attempt'], status=status, url=run['html_url'],
                  target=run['head_sha'], mode='pending', jobs=[])
    # Partial reruns repeat already successful siblings with a new attempt
    # number and creation timestamp. Count the original execution only once.
    latest, seen = {}, set()
    waits = runtime = attempts = 0
    for job in sorted(jobs, key=lambda j: j.get('run_attempt', 1)):
        match = JOB.fullmatch(job['name'])
        if not match:
            continue
        os_name, python, mode, sha, source = match.groups()
        report.update(target=sha, mode=mode)
        if source:
            report['source_run'] = int(source)
        state = job.get('conclusion') or job['status']
        stamp = job.get('started_at') or job.get('created_at') or run['run_started_at']
        end = datetime.fromisoformat(job['completed_at']) if job.get('completed_at') else now
        item = dict(platform=os_name, python=python, state=state, seconds=age(end, stamp))
        latest[os_name, python] = item, job
        if not os_name.startswith('macos'):
            continue
        key = (stamp, job.get('completed_at'), state)
        if key in seen:
            continue
        seen.add(key)
        attempts += 1
        created = job.get('created_at') or stamp
        # GitHub can supply started_at at creation even when no runner took the job.
        pending = state in ('queued', 'waiting', 'pending', 'requested')
        unassigned = state == 'cancelled' and not job.get('runner_name') and not job.get('steps')
        if pending or unassigned:
            item.update(seconds=age(end, created))
            waits += item['seconds']
            if pending:
                item['state'] = 'waiting for runner'
        else:
            waits += age(datetime.fromisoformat(stamp), created)
            runtime += item['seconds']
    for item, job in latest.values():
        report['jobs'].append(item)
        if not item['platform'].startswith('macos'):
            continue
        if item['state'] == 'cancelled' and not job.get('runner_name') and not job.get('steps'):
            notes = fetch(f"check-runs/{job['id']}/annotations")
            if any('not acquired by Runner of type hosted' in n['message'] for n in notes):
                item['state'] = 'runner unavailable'
                report['capacity_failure'] = True
        if item['state'] == 'success' and mac_success(job):
            report['restore_at'] = job['completed_at']
    if attempts:
        report.update(mac_wait_seconds=waits, mac_run_seconds=runtime, mac_retries=attempts-1)
    return report


def describe(report):
    items = []
    for job in sorted(report['jobs'], key=lambda j: (j['platform'],j['python']), reverse=True):
        name = 'Linux ' + job['python'] if job['platform'].startswith('ubuntu') else 'macOS'
        state = 'passed' if job['state'] == 'success' else job['state'].replace('_', ' ')
        items.append(f"{name} {state} {duration(job['seconds'])}")
    if report['mode'] == 'portable':
        items.append('macOS not required')
    elif report['mode'] == 'reused':
        items.append('macOS passed on identical PR tree')
    elif report['mode'] == 'followup':
        items.append(f"macOS passed in run {report.get('source_run', 'unknown')} · portable changes since")
    if report['status'] != 'success' or not items:
        items.append('workflow ' + report['status'].replace('_', ' '))
    return ' · '.join(items)


def timing(report):
    retries = report['mac_retries']
    return (f"Mac totals · {duration(report['mac_wait_seconds'])} queued · "
            f"{duration(report['mac_run_seconds'])} execution · {retries} "
            + ('retry' if retries == 1 else 'retries'))


def verification(release, fetch=lookup, now=None):
    now = now or datetime.now(timezone.utc)
    rows = fetch('workflows/verify.yml/runs?branch=main&per_page=100')['workflow_runs']
    runs = [r for r in rows if r['event'] in ('push', 'workflow_dispatch', 'schedule')]
    published = [r for r in runs if r['event'] == 'schedule' or r['display_title'].startswith('Published setup check')]
    upstream = [r for r in runs if r['display_title'].startswith('Upstream shell check')]
    pushes = [r for r in runs if r not in published and r not in upstream]
    current = next((r for r in pushes if r['head_sha'] == release['main']), None)
    if current is None:
        return dict(state='warning', detail='Waiting for verification data for main ' + release['main'][:10])

    reports = {}
    def details(run):
        if run['id'] not in reports:
            data = fetch(f"runs/{run['id']}/jobs?filter=all&per_page=100")
            if data.get('total_count', len(data['jobs'])) != len(data['jobs']):
                raise ValueError('Incomplete GitHub job history')
            reports[run['id']] = summarize(run, data['jobs'], now, fetch)
        return reports[run['id']]

    active = details(current)
    lines = [f"Main {release['main'][:10]} · {describe(active)}"]
    outcome = 'warning' if active['status'] in FAILED else 'healthy'
    if 'mac_retries' in active:
        lines.append(timing(active))
    if active.get('capacity_failure') and active['attempt'] < 3:
        lines.append('Capacity retry eligible')
    if active['status'] == 'success' and (active['mode'] == 'pending' or
            (active['mode'] == 'full' and not active.get('restore_at'))):
        lines.append('Verification evidence incomplete')
        outcome = 'warning'
    publication = 'pending'
    if release.get('verified') == release['main']:
        publication = 'installed' if release.get('installed') == release['verified'] else 'published'
    elif active['status'] in FAILED:
        publication = 'blocked'
    elif active['status'] == 'success' and release.get('verified'):
        publication = 'unconfirmed'
        outcome = 'warning'
    lines.append('Publication · ' + dict(installed='verified and installed', published='verified, awaiting local sync',
        pending='waiting for verification', blocked='blocked', unconfirmed='verified branch still behind main')[publication])
    if active['mode'] == 'pending' and active['status'] not in FAILED:
        earlier = next((r for r in pushes if r != current and r['status'] != 'completed'), None)
        if earlier:
            prior = details(earlier)
            lines.append(f"Earlier run {prior['target'][:10]} · {describe(prior)}")
            if 'mac_retries' in prior:
                lines.append(timing(prior))

    probe = details(published[0]) if published else None
    extra = details(upstream[0]) if upstream else None
    for title, report in [('Published setup check', probe), ('Upstream shell check', extra)]:
        if report and report['status'] != 'success':
            lines.append(title + ' · ' + describe(report))
            if report['status'] in FAILED:
                outcome = 'warning'
    # Compare real Mac completion times, independent of Linux-only pushes and
    # upstream-only probes. Stop once older runs cannot improve the answer.
    last = None
    for row in sorted(runs, key=lambda r: r.get('updated_at', ''), reverse=True):
        if row['conclusion'] != 'success' or row in upstream:
            continue
        if last and row.get('updated_at') and row['updated_at'] <= last['restore_at']:
            break
        prior = details(row)
        if prior.get('restore_at') and (not last or prior['restore_at'] > last['restore_at']):
            last = prior
    if last:
        elapsed = age(now, last['restore_at'])
        lines.append(f"Last Mac restore test · {last['target'][:10]} · {duration(elapsed)} ago")
        if last != active and 'mac_retries' in last:
            lines.append(timing(last))
        if elapsed > 48*3600:
            outcome = 'warning'
            lines.append('Mac restore test overdue')
    else:
        lines.append('No recent successful Mac restore test confirmed')
        outcome = 'warning'
    return dict(state=outcome, detail=lines[0], lines=lines, publication=publication, current=active,
                latest_probe=probe, latest_upstream=extra, last_full_restore=last)
