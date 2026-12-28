"""Select a single unstarted macOS job for retry using trusted Actions metadata."""
import json
import os
from pathlib import Path
import subprocess
from urllib.parse import quote

NO_RUNNER = 'The job was not acquired by Runner of type hosted even after multiple attempts'


def candidate(run, repo, fetch):
    branch = run['head_branch']
    if (run['head_repository']['full_name'] != repo or run['path'] != '.github/workflows/verify.yml'
            or run['conclusion'] != 'failure' or run['status'] != 'completed'
            or run['run_attempt'] not in (1, 2)):
        return
    if run['event'] == 'pull_request':
        if not branch.startswith('dependabot/github_actions/') or run['actor']['login'] != 'dependabot[bot]':
            return
    elif branch != 'main' or run['event'] not in ('push', 'schedule', 'workflow_dispatch'):
        return
    prefix = f"repos/{repo}/actions/runs/{run['id']}"
    # Include successful siblings from previous attempts on a partial rerun.
    jobs = fetch(prefix + '/jobs?filter=latest&per_page=100')
    if jobs['total_count'] != len(jobs['jobs']):
        return
    failed = [j for j in jobs['jobs'] if j['conclusion'] not in ('success', 'skipped')]
    if len(failed) != 1:
        return
    job = failed[0]
    if (job['conclusion'] != 'cancelled' or not job['name'].startswith('verify (macos-')
            or job['runner_name'] or job['steps'] or job['run_attempt'] != run['run_attempt']
            or job['head_sha'] != run['head_sha'] or type(job['id']) is not int):
        return
    notes = fetch(f"repos/{repo}/check-runs/{job['id']}/annotations")
    if not any(n['message'].strip() == NO_RUNNER for n in notes):
        return
    latest = fetch(prefix)
    if latest['run_attempt'] != run['run_attempt'] or latest['status'] != 'completed':
        return
    ref = fetch(f"repos/{repo}/git/ref/heads/{quote(branch, safe='/')}")
    if ref['object']['sha'] == run['head_sha']:
        return job['id']


def github(path):
    return json.loads(subprocess.check_output(['gh', 'api', path], timeout=30))


if __name__ == '__main__':
    event = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())
    job = candidate(event['workflow_run'], os.environ['GITHUB_REPOSITORY'], github)
    if job:
        with open(os.environ['GITHUB_OUTPUT'], 'a') as out:
            print(f'job={job}', file=out)
    else:
        print('No eligible runner capacity failure.')
