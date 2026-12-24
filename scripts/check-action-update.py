"""Accept only a green Dependabot PR consisting entirely of upstream action pin bumps."""
import base64
import json
import os
from pathlib import Path
import re
import subprocess

PIN = re.compile(r'( +- uses: ([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)@)([a-f0-9]{40}) # v(\d+\.\d+\.\d+)')
WORKFLOW = re.compile(r'\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml')


def api(path):
    return json.loads(subprocess.check_output(['gh', 'api', path], timeout=30))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def version(text):
    return tuple(map(int, text.split('.')))


def check_pins(old, new, releases):
    # Split on a literal newline so whitespace and line endings must also match.
    before, after = old.split('\n'), new.split('\n')
    require(len(before) == len(after) and old != new, 'Expected only line replacements')
    for left, right in zip(before, after):
        if left == right:
            continue
        a, b = PIN.fullmatch(left), PIN.fullmatch(right)
        require(a and b and a[1] == b[1], 'Only existing pinned actions may change')
        require(version(b[4]) > version(a[4]) and a[3] != b[3], 'Expected a newer release')
        name = b[2]
        if name not in releases:
            release = api(f'repos/{name}/releases/latest')
            require(not release['draft'] and not release['prerelease'], 'Expected a stable release')
            require(release['tag_name'] == 'v' + b[4], 'Expected the current stable tag')
            commit = api(f'repos/{name}/commits/v{b[4]}')['sha']
            releases[name] = (b[4], commit)
        require(releases[name] == (b[4], b[3]), 'Pin differs from the upstream release')


def tree(repo, sha):
    result = api(f'repos/{repo}/git/trees/{sha}?recursive=1')
    require(not result['truncated'], 'Incomplete tree')
    return {row['path']: (row['mode'], row['sha']) for row in result['tree'] if row['type'] != 'tree'}


def validate(run, repo, main):
    require(run['event'] == 'pull_request' and run['conclusion'] == 'success'
            and run['path'] == '.github/workflows/verify.yml'
            and run['head_repository']['full_name'] == repo
            and run['actor']['login'] == 'dependabot[bot]', 'Unverified source')
    require(len(run['pull_requests']) == 1, 'Expected one associated pull request')
    tested = run['pull_requests'][0]
    number = int(tested['number'])
    head = run['head_sha']
    require(re.fullmatch('[0-9a-f]{40}', head) and tested['head']['sha'] == head
            and tested['base']['sha'] == main, 'The tested revisions are stale')
    pr = api(f'repos/{repo}/pulls/{number}')
    require(pr['state'] == 'open' and not pr['draft'] and pr['user']['login'] == 'dependabot[bot]'
            and pr['base']['repo']['full_name'] == pr['head']['repo']['full_name'] == repo
            and pr['base']['ref'] == 'main' and pr['base']['sha'] == main
            and pr['head']['ref'].startswith('dependabot/github_actions/')
            and pr['head']['sha'] == head, 'Pull request changed or is ineligible')
    old, new = tree(repo, main), tree(repo, head)
    require(old.keys() == new.keys(), 'Files added or removed')
    releases = {}
    for path, (mode, sha) in new.items():
        if old[path] == (mode, sha):
            continue
        require(WORKFLOW.fullmatch(path) and mode == old[path][0] == '100644', 'Unexpected file change')
        blob = api(f'repos/{repo}/git/blobs/{sha}')
        require(blob['encoding'] == 'base64' and blob['size'] < 1024 * 1024, 'Unexpected file format')
        check_pins(Path(path).read_bytes().decode(), base64.b64decode(blob['content']).decode(), releases)
    require(releases, 'No action updates found')
    return number, head


if __name__ == '__main__':
    run = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())['workflow_run']
    number, head = validate(run, os.environ['GITHUB_REPOSITORY'], os.environ['GITHUB_SHA'])
    with open(os.environ['GITHUB_OUTPUT'], 'a') as out:
        out.write(f'number={number}\nhead={head}\n')
