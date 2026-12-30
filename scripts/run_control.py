"""A single maintenance pass owns its lock, including across a checkout change."""
from datetime import datetime, timedelta, timezone
import json
import os
import re
import subprocess
import sys
import tempfile

RESTART = '_MISE_MAINTENANCE_RESUME'


def revision(root):
    def git(*args):
        return subprocess.check_output(['git', '-C', root, *args], text=True, timeout=15).strip()
    head = git('rev-parse', 'HEAD')
    if not re.fullmatch('[0-9a-f]{40}', head):
        raise RuntimeError('Unknown setup revision')
    return head


def restart(root, lock, report, started, target):
    """Use an anonymous file for the pre-update observations. No state file to replay."""
    def git(*args):
        return subprocess.check_output(['git','-C',root,*args], text=True, timeout=15).strip()
    if (git('branch','--show-current') != 'verified' or git('status','--porcelain')
            or git('rev-parse','origin/verified') != target or revision(root) != target):
        raise RuntimeError('Checkout changed without a clean verified fast-forward. Run maintenance:health.')
    git('merge-base','--is-ancestor',report['setup_revision'],target)
    report['restarted_from'] = report['setup_revision']
    report['setup_revision'] = target
    with tempfile.TemporaryFile(mode='w+b') as pending:
        pending.write(json.dumps(dict(report=report,started=started)).encode())
        pending.seek(0)
        descriptors = (lock.fileno(), pending.fileno())
        env = dict(os.environ)
        env[RESTART] = ','.join(map(str, descriptors))
        sys.stdout.flush()
        sys.stderr.flush()
        try:
            for fd in descriptors:
                os.set_inheritable(fd, True)
            os.execve(sys.executable, [sys.executable, '-B', str(root/'scripts/maintenance.py'),
                                       *sys.argv[1:]], env)
        finally:
            for fd in descriptors:
                os.set_inheritable(fd, False)


def resume(lock_path, root):
    value = os.environ.pop(RESTART, None)
    if value is None:
        return None
    lock_fd, pending_fd = map(int, value.split(','))
    if min(lock_fd, pending_fd) < 3 or not os.path.samestat(os.fstat(lock_fd), lock_path.stat()):
        raise RuntimeError('Invalid maintenance lock on restart')
    os.set_inheritable(lock_fd, False)
    with os.fdopen(pending_fd, 'rb') as pending:
        data = json.load(pending)
    report = data['report']
    if (set(report['results']) != {'shell-repositories'} or not report.get('restarted_from')
            or revision(root) != report['setup_revision']):
        raise RuntimeError('Setup revision changed again during restart')
    return os.fdopen(lock_fd, 'a'), report, data['started']


def reusable(previous, scheduled, now, *, max_seconds=300):
    """Only duplicate load triggers may reuse a completed pass. Never skip a daily sweep."""
    if not previous or not scheduled or previous.get('origin') not in ('manual', 'scheduled'):
        return False
    if (scheduled.get('state') != 'success' or previous.get('state') != 'success'
            or previous.get('errors') or previous.get('inventory_errors_after')
            or not previous.get('inventory_after') or previous.get('check_only')):
        return False
    last = datetime.fromisoformat(scheduled['finished_at'])
    finished = datetime.fromisoformat(previous['finished_at'])
    local = now.astimezone()
    due = local.replace(hour=3, minute=0, second=0, microsecond=0)
    if local < due:
        due -= timedelta(days=1)
    if not due <= last <= finished <= now or (now-finished).total_seconds() > max_seconds:
        return False
    rows = previous['results']
    if not {'mise','tools','shell-repositories','setup','terminal','audit','dependency-audit',
            'shell-doctor','variable-fonts','brew'} <= rows.keys() or not {'cache','cleanup'} & rows.keys():
        return False
    for key, item in rows.items():
        if (item.get('observation_errors') or item.get('plan_issues') or item.get('plan_unverified')
                or any('eligible' in note or 'minimum_release_age' in note for note in item.get('notes', []))):
            return False
        if item.get('state') == 'deferred-running-app':
            if item.get('app_status', {}).get('state') != 'deferred':
                return False
        elif (item.get('state') not in ('success','updated','current','newer','advisories','clear','limited','healthy')
              or item.get('plans') or item.get('app_status', {}).get('state', 'current') != 'current'):
            return False
    return True


def duplicate(state, previous, inventory, signature, running, eligible, revision_id, *, now=None):
    """Any failed, stale or inconclusive probe means the scheduled run proceeds."""
    def saved(name):
        path = state / ('last-' + name + '.json')
        return json.loads(path.read_bytes()) if path.exists() else {}
    try:
        now = now or datetime.now(timezone.utc)
        scheduled = saved('scheduled')
        if not reusable(previous, scheduled, now):
            return False
        if not revision_id or previous.get('setup_revision') != revision_id:
            return False
        if saved('scheduled-skip').get('finished_at','') > scheduled['finished_at']:
            return False
        for name in ('fast','security','targeted','check'):
            if saved(name).get('finished_at','') > previous['finished_at']:
                return False
        cleanup = state / 'last-cleanup.json'
        if not cleanup.exists() or now.timestamp()-cleanup.stat().st_mtime >= 7*86400:
            return False
        rows = previous['results']
        if any(not running(key) for key, row in rows.items() if row['state']=='deferred-running-app'):
            return False
        expected = rows['setup'].get('signature')
        if not expected or signature(rows['shell-repositories']['after']) != expected:
            return False
        values, errors = inventory()
        return not errors and values == previous['inventory_after'] and not eligible()
    except (KeyError, IndexError, TypeError, AttributeError, ValueError, RuntimeError, OSError, subprocess.SubprocessError):
        return False
