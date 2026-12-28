"""Choose required verification from the entire unpublished change, before allocating a Mac."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import subprocess

if __package__:
    from .check_action_update import api, check_pins, require, WORKFLOW
else:
    from check_action_update import api, check_pins, require, WORKFLOW

# Additions require a reviewed policy change. Unknown paths, modes and deletes need a Mac.
PORTABLE = frozenset({
    'README.md', 'scripts/cli_output.py', 'scripts/report_formatting.py',
    'scripts/reporting.py', 'scripts/version_comparison.py',
    'tests/test_cli_pipes.py', 'tests/test_reporting.py', 'tests/test_version_comparison.py',
})
SHA = r'[0-9a-f]{40}'
LINUX = [dict(os='ubuntu-latest', python='3.11', mise='2026.12.20'),
         dict(os='ubuntu-latest', python='3.15', mise='')]
MAC = dict(os='macos-26', python='3.15', mise='')
BOT = 'dependabot[bot]'
MERGER = 'github-actions[bot]'
MAC_STEPS = {'Verify the macOS restore plan and current runtime bundles',
             'Verify the full terminal doctor with pinned plugins'}
EVIDENCE_ERRORS = (LookupError, OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError)


def git(*args, cwd=None):
    return subprocess.check_output(['git', *args], cwd=cwd, timeout=30, stderr=subprocess.PIPE).decode()


def raw_changes(*revisions, cwd=None):
    raw = git('diff', '--raw', '-z', '--no-renames', '--no-abbrev', '--no-ext-diff',
              '--ignore-submodules=none', *revisions, '--', cwd=cwd)
    rows = raw.split('\0')
    require(rows.pop() == '' and len(rows) % 2 == 0, 'Incomplete diff')
    for meta, path in zip(rows[::2], rows[1::2]):
        before, after, _, _, status = meta.split()
        regular = (before, after, status) in ((':100644', '100644', 'M'), (':000000', '100644', 'A'))
        yield path, regular


def changes(base, target):
    require(re.fullmatch(SHA, base) and re.fullmatch(SHA, target), 'Missing comparison boundary')
    git('merge-base', '--is-ancestor', base, target)
    result = []
    for path, regular in raw_changes(base, target):
        require(regular, f'Change type requires macOS for {path!r}')
        result.append(path)
    require(result, 'Empty diff')
    return result


def local_plan(repo):
    """Include uncommitted input, even changes hidden by an opposite staged edit."""
    try:
        base = git('rev-parse', '--verify', 'refs/remotes/origin/verified', cwd=repo).strip()
        git('merge-base', '--is-ancestor', base, 'HEAD', cwd=repo)
        rows = list(raw_changes(base, cwd=repo)) + list(raw_changes('--cached', base, cwd=repo))
        for path in git('ls-files', '-z', '--others', '--exclude-standard', cwd=repo).split('\0'):
            if path:
                file = repo / path
                rows.append((path, file.is_file() and not file.is_symlink() and not file.stat().st_mode & 0o111))
        host = sorted({path for path, regular in rows if not regular or path not in PORTABLE})
        if host:
            return 'full', 'Mac required since ' + base[:10] + ' · ' + ', '.join(map(repr, host))
        if rows:
            return 'portable', 'Only portable changes since ' + base[:10]
        if git('rev-parse', 'HEAD', cwd=repo).strip() == base:
            return 'quick', 'No changes from origin/verified ' + base[:10]
        return 'full', 'Unpublished commits with an empty diff'
    except EVIDENCE_ERRORS:
        return 'full', 'Cannot establish a safe comparison with origin/verified'


def mac_success(job):
    return job['conclusion'] == 'success' and MAC_STEPS <= {
        s['name'] for s in job['steps'] if s['conclusion'] == 'success'}


def previous_mac(repo, base, target, now, current_id):
    """A newer push may have superseded publication during a long hosted Mac wait."""
    prefix = f'repos/{repo}/actions'
    runs = api(f'{prefix}/workflows/verify.yml/runs?branch=main&event=push&per_page=20')['workflow_runs']
    # Never reach past a failed or still running verification. Pending pushes
    # displaced by a newer push never contributed verification evidence.
    previous = next((r for r in runs if r['id'] < current_id and r['conclusion'] != 'cancelled'), None)
    if not previous or previous['head_sha'] == base:
        return None
    source, rid = previous['head_sha'], previous['id']
    require(type(rid) is int and rid > 0 and previous['path'] == '.github/workflows/verify.yml'
            and previous['event'] == 'push' and previous['head_branch'] == 'main'
            and previous['head_repository']['full_name'] == repo
            and previous['status'] == 'completed' and previous['conclusion'] == 'success'
            and re.fullmatch(SHA, source) and source != target, 'Invalid earlier push')
    git('merge-base', '--is-ancestor', base, source)
    require(set(changes(source, target)) <= PORTABLE, 'Changed Mac inputs')
    data = api(f'{prefix}/runs/{rid}/jobs?filter=latest&per_page=100')
    require(len(data['jobs']) == data['total_count'], 'Incomplete push evidence')
    mac = [j for j in data['jobs'] if j['name'].startswith('verify (macos-')]
    require(len(mac) == 1, 'Missing unique Mac job')
    job = mac[0]
    require(job['name'] == f'verify (macos-26, 3.15) / full / {source}'
            and job['labels'] == ['macos-26'] and job['head_sha'] == source and job['run_id'] == rid
            and job['status'] == 'completed' and mac_success(job)
            and timedelta() <= now - datetime.fromisoformat(job['completed_at']) <= timedelta(hours=6),
            'Incomplete or expired Mac evidence')
    return rid


def require_bot_evidence(repo, run_id, number, base, target, paths, now):
    """Revalidate a recent bot squash. Never consume artifacts or execute code from the PR."""
    require(re.fullmatch('[1-9][0-9]*', run_id) and re.fullmatch('[1-9][0-9]*', number), 'Invalid reference')
    require(paths and all(WORKFLOW.fullmatch(path) for path in paths), 'Expected workflow pins only')
    require(git('show', '-s', '--format=%P', target).strip() == base, 'Expected one commit on verified')
    prefix = f'repos/{repo}'
    run = api(f'{prefix}/actions/runs/{run_id}')
    pr = api(f'{prefix}/pulls/{number}')
    require(run['path'] == '.github/workflows/verify.yml' and run['event'] == 'pull_request'
            and run['status'] == 'completed' and run['conclusion'] == 'success'
            and run['actor']['login'] == BOT and run['head_repository']['full_name'] == repo
            and run['head_branch'].startswith('dependabot/github_actions/'), 'Invalid verification source')
    require(pr['merged'] and pr['merge_commit_sha'] == target and pr['merged_by']['login'] == MERGER
            and pr['user']['login'] == BOT and pr['base']['ref'] == 'main' and pr['base']['sha'] == base
            and pr['base']['repo']['full_name'] == pr['head']['repo']['full_name'] == repo
            and pr['head']['sha'] == run['head_sha'] and pr['head']['ref'] == run['head_branch'],
            'Bot merge does not match the tested PR')
    data = api(f'{prefix}/actions/runs/{run_id}/jobs?filter=latest&per_page=100')
    require(data['total_count'] == len(data['jobs']), 'Incomplete job evidence')
    matches = [j for j in data['jobs'] if j['name'].startswith('verify (macos-')]
    require(len(matches) == 1, 'Expected one Mac job')
    job = matches[0]
    match = re.fullmatch(r'verify \(macos-26, 3\.15\) / full / (' + SHA + ')', job['name'])
    require(match and str(job['run_id']) == run_id and mac_success(job), 'Missing successful Mac verification')
    completed = datetime.fromisoformat(job['completed_at'])
    require(timedelta() <= now - completed <= timedelta(hours=6)
            and completed <= datetime.fromisoformat(pr['merged_at']), 'Expired verification')
    # Checkout tested the synthetic PR merge, which differs from the final squash commit.
    tested = api(f'{prefix}/git/commits/{match[1]}')
    require([p['sha'] for p in tested['parents']] == [base, run['head_sha']]
            and tested['tree']['sha'] == git('rev-parse', target + '^{tree}').strip(),
            'Tested merge differs from the published tree')
    releases = {}
    for path in paths:
        check_pins(git('show', f'{base}:{path}'), git('show', f'{target}:{path}'), releases)
    require(releases, 'No eligible pins')


def choose(event, actor, repo, inputs, target, *, push_id=None):
    if event == 'schedule' or inputs.get('published') or inputs.get('upstream'):
        return 'full', 'Scheduled or explicitly requested full verification', None
    if event not in ('pull_request', 'push', 'workflow_dispatch') or actor == BOT:
        return 'full', 'Full verification required for this event', None
    try:
        base = git('rev-parse', '--verify', 'refs/remotes/origin/verified').strip()
        paths = changes(base, target)
        if event == 'workflow_dispatch':
            if actor != MERGER:
                return 'full', 'Manual full verification', None
            require_bot_evidence(repo, inputs['source_run'], inputs['source_pr'], base, target, paths,
                                 datetime.now(timezone.utc))
            return 'reused', 'Mac passed on the identical Dependabot merge tree', None
        if paths and set(paths) <= PORTABLE:
            return 'portable', 'Only explicitly portable files differ from verified', None
        if event == 'push' and push_id:
            rid = previous_mac(repo, base, target, datetime.now(timezone.utc), push_id)
            if rid:
                return 'followup', f'Only portable changes since successful Mac run {rid}', rid
        return 'full', 'Host-sensitive or unclassified changes', None
    except EVIDENCE_ERRORS:
        return 'full', 'Incomplete or stale verification evidence', None


def matrix(mode):
    return dict(include=LINUX if mode in ('portable', 'reused', 'followup') else [*LINUX, MAC])


if __name__ == '__main__':
    target = git('rev-parse', 'HEAD').strip()
    require(re.fullmatch(SHA, target), 'Missing checked out revision')
    mode, reason, source = choose(os.environ['GITHUB_EVENT_NAME'], os.environ['GITHUB_ACTOR'],
                          os.environ['GITHUB_REPOSITORY'], json.loads(os.environ.get('INPUTS') or '{}') or {}, target,
                          push_id=int(os.environ['GITHUB_RUN_ID']) if os.environ['GITHUB_REF'] == 'refs/heads/main' else None)
    evidence = f'#{source}' if source else ''
    print(mode, target, reason)
    with open(os.environ['GITHUB_OUTPUT'], 'a') as out:
        print(f'evidence={evidence}', file=out)
        print(f'mode={mode}\ntarget={target}\nmatrix={json.dumps(matrix(mode))}', file=out)
    with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as out:
        print(f'**{mode.title()} verification** for `{target[:10]}` · {reason}', file=out)
