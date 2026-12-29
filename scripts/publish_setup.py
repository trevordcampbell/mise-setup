"""Publish committed main changes and optionally follow the exact verified release."""
import argparse
import fcntl
import os
from pathlib import Path
import re
import subprocess
import sys
import time

if __package__:
    from .verify_setup import verify
    from . import terminal_runtime
else:
    from verify_setup import verify
    import terminal_runtime

REPO = 'trevordcampbell/mise-setup'
ORIGINS = {f'https://github.com/{REPO}', f'https://github.com/{REPO}.git',
           f'git@github.com:{REPO}.git'}
LIVE = Path.home() / '.config/mise'
STATE = Path.home() / '.local/state/mise/maintenance'


def git(repo, *args):
    return subprocess.check_output(['git', '-C', repo, *args], text=True, timeout=90,
                                   stdin=subprocess.DEVNULL).strip()


def check_checkout(repo, branch):
    if (Path(git(repo, 'rev-parse', '--show-toplevel')).resolve() != repo.resolve()
            or git(repo, 'remote', 'get-url', '--all', 'origin') not in ORIGINS
            or git(repo, 'remote', 'get-url', '--push', '--all', 'origin') not in ORIGINS):
        raise ValueError('Expected the root of a mise-setup clone with the GitHub origin')
    if git(repo, 'branch', '--show-current') != branch or git(repo, 'status', '--porcelain'):
        raise ValueError(f'Expected a clean {branch} checkout. Resolve local changes first.')
    return git(repo, 'rev-parse', 'HEAD')


def submit(repo):
    if repo.resolve() == LIVE.resolve():
        raise ValueError('Publish from a separate development checkout on main')
    target = check_checkout(repo, 'main')
    git(repo, 'fetch', '--no-tags', 'origin', 'refs/heads/main:refs/remotes/origin/main',
        'refs/heads/verified:refs/remotes/origin/verified')
    upstream = git(repo, 'rev-parse', 'origin/main')
    if target == upstream:
        print('Already pushed · following existing verification')
        return target
    git(repo, 'merge-base', '--is-ancestor', upstream, target)
    verify(repo)
    if check_checkout(repo, 'main') != target:
        raise ValueError('Checkout changed during verification. Review and retry.')
    git(repo, 'push', 'origin', f'{target}:refs/heads/main')
    return target


def published(live, target):
    tag = 'refs/tags/verified-' + target
    refs = {ref: sha for sha, ref in (row.split() for row in git(
        live, 'ls-remote', '--refs', 'origin', 'refs/heads/main', 'refs/heads/verified', tag).splitlines())}
    if refs.get('refs/heads/main') != target:
        raise ValueError('Superseded or missing main. No sync.')
    return refs.get('refs/heads/verified') == refs.get(tag) == target


def sync_once(live, state, target):
    """Only adopt a clean, published checkout. Leave app installs to normal maintenance."""
    if not re.fullmatch('[0-9a-f]{40}', target):
        raise ValueError('Expected a full commit ID')
    check_checkout(live, 'verified')
    if not published(live, target):
        return False
    with (state / 'update.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        tag = 'refs/tags/verified-' + target
        git(live, 'fetch', '--no-tags', 'origin', 'refs/heads/main:refs/remotes/origin/main',
            'refs/heads/verified:refs/remotes/origin/verified', f'{tag}:{tag}')
        if any(git(live, 'rev-parse', ref) != target for ref in ('origin/main', 'origin/verified', tag)):
            raise ValueError('Release changed during fetch. No sync.')
        current = check_checkout(live, 'verified')
        git(live, 'merge-base', '--is-ancestor', current, target)
        git(live, 'merge', '--ff-only', target)
        if check_checkout(live, 'verified') != target:
            raise RuntimeError('Cannot confirm installed revision')
        return True


def follow(target):
    # Bounded across capacity retries. Never hold the maintenance lock while waiting.
    deadline = time.monotonic() + 75 * 60
    print('Waiting for verified and release tag ·', target)
    while time.monotonic() < deadline:
        try:
            if sync_once(LIVE, STATE, target):
                print('Synced verified configuration ·', target)
                return
        except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as error:
            print('Git operation failed, retrying ·', error)
        time.sleep(45)
    raise RuntimeError('Timed out waiting for release. Check mise run maintenance:health.')


def start_sync(target):
    STATE.mkdir(parents=True, exist_ok=True)
    log = STATE / ('sync-' + target + '.log')
    with log.open('a') as stream:
        subprocess.Popen([sys.executable, '-u', str(Path(__file__).resolve()), '--follow', target],
                         cwd=Path.home(), start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=stream, stderr=subprocess.STDOUT,
                         env=dict(HOME=str(Path.home()), PATH=os.environ['PATH'], GIT_TERMINAL_PROMPT='0',
                                  GH_PROMPT_DISABLED='1'))
    print('Background checkout sync ·', log)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path)
    parser.add_argument('--sync', action='store_true')
    parser.add_argument('--follow', help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        if args.follow:
            follow(args.follow)
        else:
            if not args.repo:
                parser.error('Provide a trusted checkout with --repo')
            sha = submit(args.repo.resolve())
            url = f'https://github.com/{REPO}/commit/{sha}/checks'
            ui = terminal_runtime.load() if terminal_runtime.interactive(sys.stdout) else None
            if ui:
                ui.terminal().print(ui.row('↗', ui.link('GitHub verification · ' + sha[:10], url)))
            else:
                print(f'GitHub verification · {url}')
            if args.sync:
                start_sync(sha)
            print('Check progress with mise run maintenance:health')
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
