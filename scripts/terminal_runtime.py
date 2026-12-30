"""Private, locked terminal dependencies. No installer runs while reading reports."""
import base64
import csv
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import tomllib
from email.parser import BytesHeaderParser

PROJECT = Path(__file__).resolve().parent / 'ui'
ENVIRONMENT = Path.home().resolve() / '.local/share/mise-maintenance/terminal'
SITE = ENVIRONMENT / 'lib' / f'python{sys.version_info.major}.{sys.version_info.minor}' / 'site-packages'


def normalize(name):
    return re.sub(r'[-_.]+', '-', name).lower()


def locked():
    records = tomllib.loads((PROJECT / 'uv.lock').read_text())['package']
    pins = {}
    for row in records:
        if row['source'] == {'virtual': '.'}:
            continue
        name = normalize(row['name'])
        if name in pins or 'registry' not in row['source'] or not row.get('version'):
            raise ValueError('Ambiguous terminal lockfile')
        pins[name] = row['version']
    if not {'rich','textual'} <= pins.keys():
        raise ValueError('Terminal lockfile is incomplete')
    return pins


def installed(verify_files=False):
    """Read only the private site, without importing code from it."""
    packages = {}
    if SITE.resolve() != SITE:
        raise ValueError('Unexpected private terminal path')
    for folder in SITE.glob('*.dist-info'):
        data = BytesHeaderParser().parsebytes((folder / 'METADATA').read_bytes())
        name = normalize(data['Name'] or '')
        if not name or not data['Version'] or name in packages:
            raise ValueError('Invalid private distribution metadata')
        packages[name] = data['Version']
        if verify_files:
            with (folder / 'RECORD').open(newline='') as listing:
                for rel, digest, _ in csv.reader(listing):
                    if not rel.endswith('.py') or not digest.startswith('sha256='):
                        continue
                    path = SITE / rel
                    if not path.resolve().is_relative_to(SITE):
                        raise ValueError(f'Unexpected path for {name}')
                    value = base64.urlsafe_b64encode(hashlib.sha256(path.read_bytes()).digest())
                    if value.decode().rstrip('=') != digest[7:]:
                        raise ValueError(f'Damaged file in {name}')
    return packages


def status():
    try:
        expected, actual = locked(), installed(verify_files=True)
        drift = sorted(k for k in expected.keys() | actual.keys() if expected.get(k) != actual.get(k))
        if not drift:
            return dict(state='healthy', detail=f'{len(expected)} terminal dependencies match uv.lock',
                        packages=actual)
        reason = 'Missing or changed packages · ' + ', '.join(drift)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, csv.Error) as error:
        reason = str(error)
    return dict(state='warning', detail=f'{reason} · run mise run setup:terminal')


def maintain(preview, root):
    result = status()
    if result['state'] == 'healthy':
        return result
    if preview:
        return dict(result, notes=[result['detail']])
    # Automatic repairs only use an unchanged, verified project and lockfile.
    def git(*args):
        return subprocess.check_output(['git','-C',root,*args], text=True, timeout=15).strip()
    if (PROJECT.resolve() != root/'scripts/ui' or git('branch','--show-current') != 'verified'
            or git('rev-parse','HEAD') != git('rev-parse','origin/verified')
            or git('status','--porcelain','--','scripts/ui','scripts/terminal_runtime.py')):
        raise RuntimeError('Cannot repair from an unverified terminal project. Run mise run maintenance:health.')
    sync(force=True)
    verified = status()
    if verified['state'] != 'healthy':
        raise RuntimeError(verified['detail'])
    return dict(verified, state='success', repaired=True)


def sync(force=False):
    # Keep the updater itself on Mise's current interpreter, even after a Python upgrade.
    env = {k: v for k, v in os.environ.items() if (not k.startswith('UV_') or k == 'UV_OFFLINE') and k != 'VIRTUAL_ENV'}
    env['UV_PROJECT_ENVIRONMENT'] = str(ENVIRONMENT)
    if ENVIRONMENT.resolve() != ENVIRONMENT or SITE.resolve() != SITE:
        raise ValueError('Unexpected private terminal path')
    subprocess.run(['uv', 'sync', '--locked', '--no-build', '--no-python-downloads',
                    *(['--reinstall'] if force or status()['state'] != 'healthy' else []),
                    '--no-install-project', '--python', sys.executable, '--quiet'],
                   cwd=PROJECT, env=env, timeout=90, check=True)
    subprocess.run([sys.executable, '-I', '-B', '-c',
                    'import sys; sys.path.insert(0, sys.argv[1]); import rich.live, textual.app; '
                    'assert all(m.__file__.startswith(sys.argv[1]+"/") for m in (rich, textual))',
                    str(SITE)], check=True, timeout=20)


def interactive(stream):
    return (stream.isatty() and os.environ.get('TERM') != 'dumb'
            and 'NO_COLOR' not in os.environ and not os.environ.get('CI'))


def load():
    """Prefer the locked UI on the host. A missing renderer never blocks an update."""
    if status()['state'] != 'healthy':
        return None
    if SITE.is_dir() and str(SITE) not in sys.path:
        sys.path.insert(0, str(SITE))
    try:
        if __package__:
            from . import terminal_ui
        else:
            import terminal_ui
        return terminal_ui
    except (ImportError, OSError, RuntimeError, AttributeError, SyntaxError):
        return None


if __name__ == '__main__':
    try:
        sync()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f'Optional terminal UI unavailable ({error}). Run mise run setup:terminal to retry.', file=sys.stderr)
        sys.exit(1)
