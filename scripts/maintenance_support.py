"""Small scoped helpers shared by the manual and scheduled host tasks."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, ExitStack
from contextvars import ContextVar
from pathlib import Path
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
import tomllib

_ARCHIVES = ContextVar('desktop_cache', default=None)


@contextmanager
def desktop_cache():
    # Only create scratch space on the first real installer invocation.
    with ExitStack() as stack:
        scope = {'stack': stack, 'root': None}
        token = _ARCHIVES.set(scope)
        try:
            yield scope
        finally:
            _ARCHIVES.reset(token)


def app_env(env):
    scope = _ARCHIVES.get()
    if scope is None:
        return env
    if scope['root'] is None:
        scope['root'] = Path(
            scope['stack'].enter_context(tempfile.TemporaryDirectory(prefix='mise-desktop-'))
        ).resolve()
    return dict(env, MISE_DOWNLOAD_CACHE='false', MISE_CACHE_DIR=str(scope['root']))


def install_command(args):
    return (
        'packages' in args
        and '--dry-run' not in args
        and any(str(value).startswith(('brew-cask:', 'macos-app:')) for value in args)
    )


def live_packages(mise, home, env, manifest):
    """Use the effective bootstrap declarations, including higher-precedence skips."""
    packages = manifest.get('bootstrap', {}).get('packages', {})
    if not manifest.get('vars', {}).get('host_maintenance'):
        return packages
    result = subprocess.run(
        [mise, '-C', home, 'bootstrap', 'packages', 'status', '--json'],
        cwd=home,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        stdin=subprocess.DEVNULL,
    )
    if result.returncode not in (0, 1):
        raise RuntimeError('Cannot read effective Mise package declarations')
    data = json.loads(result.stdout)
    local = home / '.config/mise/config.local.toml'
    overrides = tomllib.loads(local.read_text()).get('bootstrap', {}).get('packages', {}) if local.exists() else {}
    skipped = {k for k, v in overrides.items() if isinstance(v, dict) and v.get('skip') is True}
    if not isinstance(data, dict):
        raise RuntimeError('Invalid package inventory')
    seen, wanted, issues = set(), set(), []
    for manager, group in data.items():
        if not isinstance(group, dict) or not isinstance(group.get('packages'), list):
            raise RuntimeError(f'Invalid inventory for {manager}')
        for row in group['packages']:
            name = row['package']
            key = manager + ':' + name
            # Newer Mise may normalize a qualified tap name to the cask token.
            aliases = [k for k in packages if k.startswith(manager + ':') and k.rsplit(':', 1)[1].split('/')[-1] == name]
            if key not in packages and len(aliases) == 1:
                key = aliases[0]
            if key in seen:
                wanted.discard(key)
                issues.append(f'{key} (duplicate status)')
                continue
            seen.add(key)
            state = row.get('state')
            desired = row.get('desired_state', 'present')
            if state not in ('installed', 'missing', 'outdated', 'absent', 'version-mismatch') or desired not in ('present','absent'):
                reason = ' '.join(str(row.get('reason') or state or 'missing status').split())[:160]
                issues.append(f'{key} ({reason})')
                continue
            if desired == 'present' and key in packages and key not in skipped:
                wanted.add(key)
    issues.extend(f'{k} (no status)' for k in sorted(set(packages) - skipped - seen))
    verified = {k: v for k, v in packages.items() if k in wanted}
    if issues:
        # Only individually addressed, independently confirmed casks may proceed.
        # Never call a manager-wide apply or any cleanup with an incomplete set.
        raise IncompleteInventory(issues, {k:v for k,v in verified.items() if k.startswith('brew-cask:')})
    return verified


class IncompleteInventory(RuntimeError):
    def __init__(self, issues, confirmed):
        self.confirmed = confirmed
        super().__init__('Incomplete package inventory: ' + ', '.join(issues))


def selected_manifest(home, manifest):
    """Exclude local skip overrides from snapshots as well as apply and cleanup."""
    local = home / '.config/mise/config.local.toml'
    if not local.is_file() or not manifest.get('vars', {}).get('host_maintenance'):
        return manifest
    overrides = tomllib.loads(local.read_text()).get('bootstrap', {})
    boot = dict(manifest['bootstrap'])
    for name in ('packages', 'repos'):
        excluded = {k for k,v in overrides.get(name, {}).items() if isinstance(v, dict) and v.get('skip') is True}
        boot[name] = {k:v for k,v in boot.get(name, {}).items() if k not in excluded}
    return dict(manifest, bootstrap=boot)


@contextmanager
def metadata(packages, vendors, resolve):
    # Fetch metadata only. Spotify may mount a DMG, and Zoom and OrbStack use
    # specialized runtime checks. Leave all three in the serial installer path.
    def lookup(key):
        return resolve(key), time.monotonic()

    with ThreadPoolExecutor(max_workers=5, thread_name_prefix='release') as pool:
        futures = {
            key: pool.submit(lookup, key)
            for key in packages
            if key in vendors and key not in ('brew-cask:spotify', 'brew-cask:zoom', 'brew-cask:orbstack')
        }
        try:
            yield futures
        finally:
            for future in futures.values():
                future.cancel()


def completions(mise, home, state, env, command, write):
    """Invalidate on tool replacement, source edits, missing or altered output."""
    codex = Path(
        subprocess.check_output(
            [mise, '-C', home, 'which', 'codex'], cwd=home, env=env, text=True, timeout=20
        ).strip()
    )
    folder = Path(env.get('XDG_DATA_HOME') or home / '.local/share') / 'zsh/site-functions'
    stamp = state / 'completion-inputs.json'

    def fingerprint():
        def identity(p):
            st = p.stat()
            return [str(p.resolve()), st.st_ino, st.st_size, st.st_mtime_ns]

        def digest(p):
            return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None

        return {
            'mise': identity(mise),
            'codex': identity(codex),
            'recipe': digest(home / '.config/mise/config.toml'),
            'shellgen': digest(home / '.config/mise/config.shellgen.toml'),
            'outputs': [digest(folder / name) for name in ('_mise', '_codex')],
        }

    before = fingerprint()
    if all(before['outputs']) and stamp.is_file() and stamp.read_text() == json.dumps(before):
        return dict(state='current', detail='Completions unchanged')
    command()
    after = fingerprint()
    if not all(after['outputs']):
        raise RuntimeError('Missing completion output after refresh')
    write(stamp, json.dumps(after))
    return dict(state='success', detail='Refreshed shell completions')


NATIVE_AVAILABILITY_NOTE = 'Native check could not prove an eligible update; see the detailed log.'


def replacement_app(note):
    match = re.match(r'brew-cask: replacing (/.+?\.app) — macOS may revoke Privacy & Security permissions for this app\b', note)
    return match[1] if match else None


def retry_notice(note):
    return re.fullmatch(r'HTTP GET https://\S+ attempt \d+ failed after \S+ \(transient\): .+; retrying in \S+', note)
