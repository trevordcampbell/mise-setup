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


def git(*args):
    return subprocess.check_output(['git', *args], timeout=30).decode()


def changes(base, target):
    require(re.fullmatch(SHA, base) and re.fullmatch(SHA, target), 'Missing comparison boundary')
    git('merge-base', '--is-ancestor', base, target)
    raw = git('diff', '--raw', '-z', '--no-renames', '--no-abbrev', '--no-ext-diff',
              '--ignore-submodules=none', base, target, '--')
    rows = raw.split('\0')
    require(rows.pop() == '' and rows and len(rows) % 2 == 0, 'Empty or incomplete diff')
    result = []
    for meta, path in zip(rows[::2], rows[1::2]):
        before, after, _, _, status = meta.split()
        require((before, after, status) in ((':100644', '100644', 'M'), (':000000', '100644', 'A')),
                'Change type requires macOS')
        result.append(path)
    return result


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
    require(match and job['conclusion'] == 'success' and str(job['run_id']) == run_id
            and any(s['name'] == 'Verify the macOS restore plan and current runtime bundles'
                    and s['conclusion'] == 'success' for s in job['steps'])
            and any(s['name'] == 'Verify the full terminal doctor with pinned plugins'
                    and s['conclusion'] == 'success' for s in job['steps']), 'Missing successful Mac verification')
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


def choose(event, actor, repo, inputs, target):
    if event == 'schedule' or inputs.get('published') or inputs.get('upstream'):
        return 'full', 'Scheduled or explicitly requested full verification'
    if event not in ('pull_request', 'push', 'workflow_dispatch') or actor == BOT:
        return 'full', 'Full verification required for this event'
    try:
        base = git('rev-parse', '--verify', 'refs/remotes/origin/verified').strip()
        paths = changes(base, target)
        if event == 'workflow_dispatch':
            if actor != MERGER:
                return 'full', 'Manual full verification'
            require_bot_evidence(repo, inputs['source_run'], inputs['source_pr'], base, target, paths,
                                 datetime.now(timezone.utc))
            return 'reused', 'Mac passed on the identical Dependabot merge tree'
        if paths and set(paths) <= PORTABLE:
            return 'portable', 'Only explicitly portable files differ from verified'
        return 'full', 'Host-sensitive or unclassified changes'
    except (LookupError, OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
        return 'full', 'Incomplete or stale verification evidence'


def matrix(mode):
    return dict(include=LINUX if mode in ('portable', 'reused') else [*LINUX, MAC])


if __name__ == '__main__':
    target = git('rev-parse', 'HEAD').strip()
    require(re.fullmatch(SHA, target), 'Missing checked out revision')
    mode, reason = choose(os.environ['GITHUB_EVENT_NAME'], os.environ['GITHUB_ACTOR'],
                          os.environ['GITHUB_REPOSITORY'], json.loads(os.environ.get('INPUTS') or '{}') or {}, target)
    print(mode, target, reason)
    with open(os.environ['GITHUB_OUTPUT'], 'a') as out:
        print(f'mode={mode}\ntarget={target}\nmatrix={json.dumps(matrix(mode))}', file=out)
    with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as out:
        print(f'**{mode.title()} verification** for `{target[:10]}` · {reason}', file=out)
