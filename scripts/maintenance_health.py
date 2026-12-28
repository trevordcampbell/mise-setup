"""Read CI results for the host setup, separately from local installation health."""
from datetime import datetime, timezone
import re

if __package__:
    from .github_public import github_json
else:
    from github_public import github_json

ROOT = 'https://api.github.com/repos/trevordcampbell/mise-setup/'
PROBES = ('Published setup check', 'Upstream shell check')
JOB = re.compile(r'verify \((ubuntu-latest|macos-26), ([\d.]+)\) / (portable|reused|full) / ([a-f0-9]{40})')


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
    for job in jobs:
        match = JOB.fullmatch(job['name'])
        if not match:
            continue
        os_name, python, mode, sha = match.groups()
        report.update(target=sha, mode=mode)
        state = job.get('conclusion') or job['status']
        stamp = job.get('started_at') or run['run_started_at']
        end = datetime.fromisoformat(job['completed_at']) if job.get('completed_at') else now
        item = dict(platform=os_name, python=python, state=state, seconds=age(end, stamp))
        if os_name.startswith('macos'):
            if state in ('queued', 'waiting', 'pending', 'requested'):
                item.update(state='waiting for runner', seconds=age(now, job.get('created_at') or stamp))
            if state == 'cancelled' and not job.get('runner_name') and not job.get('steps'):
                notes = fetch(f"check-runs/{job['id']}/annotations")
                if any('not acquired by Runner of type hosted' in n['message'] for n in notes):
                    item['state'] = 'runner unavailable'
                    report['capacity_failure'] = True
            if state == 'success':
                steps = {step['name'] for step in job['steps'] if step['conclusion'] == 'success'}
                if {'Verify the macOS restore plan and current runtime bundles',
                    'Verify the full terminal doctor with pinned plugins'} <= steps:
                    report['restore_at'] = job['completed_at']
        report['jobs'].append(item)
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
    if report['status'] != 'success' or not items:
        items.append('workflow ' + report['status'].replace('_', ' '))
    return ' · '.join(items)


def verification(release, fetch=lookup, now=None):
    now = now or datetime.now(timezone.utc)
    rows = fetch('workflows/verify.yml/runs?branch=main&per_page=40')['workflow_runs']
    runs = [r for r in rows if r['event'] in ('push', 'workflow_dispatch', 'schedule')]
    probes = [r for r in runs if r['event'] == 'schedule' or r['display_title'].startswith(PROBES)]
    current = next((r for r in runs if r not in probes and r['head_sha'] == release['main']), None)
    if current is None:
        return dict(state='warning', detail='Waiting for verification data for main ' + release['main'][:10])

    def details(run):
        jobs = fetch(f"runs/{run['id']}/jobs?filter=latest&per_page=100")['jobs']
        return summarize(run, jobs, now, fetch)

    active = details(current)
    lines = [f"Main {release['main'][:10]} · {describe(active)}"]
    pending = active['status'] != 'success'
    outcome = 'healthy'
    if pending and active['status'] in ('failure', 'cancelled', 'timed_out', 'action_required'):
        outcome = 'warning'
    elif pending:
        lines.append('Waiting for verification before publication')
    if active.get('capacity_failure') and active['attempt'] < 3:
        lines.append('Capacity retry eligible')
    probe = details(probes[0]) if probes else None
    if probe and probe['status'] != 'success':
        lines.append('Published setup check · ' + describe(probe))
        if probe['status'] in ('failure', 'cancelled', 'timed_out'):
            outcome = 'warning'
    history = [active] + ([probe] if probe else [])
    good = [r for r in history if r.get('restore_at') and r['status'] == 'success']
    if not good:
        earlier = [r for r in runs if r['conclusion'] == 'success' and r != current and r not in probes[:1]]
        for row in sorted(earlier, key=lambda r: r not in probes)[:4]:
            prior = details(row)
            if prior.get('restore_at'):
                good.append(prior)
                break
    last = max(good, key=lambda r: r['restore_at'], default=None)
    if last:
        elapsed = age(now, last['restore_at'])
        lines.append(f"Last full restore · {last['target'][:10]} · {duration(elapsed)} ago")
        if elapsed > 48*3600:
            outcome = 'warning'
            lines.append('Full restore overdue')
    else:
        lines.append('No recent successful full restore confirmed')
        outcome = 'warning'
    return dict(state=outcome, detail=lines[0], lines=lines, current=active, latest_probe=probe,
                last_full_restore=last)
