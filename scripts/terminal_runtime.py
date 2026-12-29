"""Private, locked terminal dependencies. No installer runs while reading reports."""
import os
from pathlib import Path
import subprocess
import sys

PROJECT = Path(__file__).resolve().parent / 'ui'
ENVIRONMENT = Path.home() / '.local/share/mise-maintenance/terminal'
SITE = ENVIRONMENT / 'lib' / f'python{sys.version_info.major}.{sys.version_info.minor}' / 'site-packages'


def sync():
    # Keep the updater itself on Mise's current interpreter, even after a Python upgrade.
    env = {k: v for k, v in os.environ.items() if (not k.startswith('UV_') or k == 'UV_OFFLINE') and k != 'VIRTUAL_ENV'}
    env['UV_PROJECT_ENVIRONMENT'] = str(ENVIRONMENT)
    subprocess.run(['uv', 'sync', '--locked', '--no-build', '--no-python-downloads',
                    '--no-install-project', '--python', sys.executable, '--quiet'],
                   cwd=PROJECT, env=env, timeout=90, check=True)
    subprocess.run([sys.executable, '-I', '-B', '-c',
                    'import sys; sys.path.insert(0, sys.argv[1]); import rich.live, textual.app',
                    str(SITE)], check=True, timeout=20)


def interactive(stream):
    return (stream.isatty() and os.environ.get('TERM') != 'dumb'
            and 'NO_COLOR' not in os.environ and not os.environ.get('CI'))


def load():
    """Prefer the locked UI on the host. A missing renderer never blocks an update."""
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
    except (OSError, subprocess.SubprocessError) as error:
        print(f'Optional terminal UI unavailable ({error}). Run mise run setup:terminal to retry.', file=sys.stderr)
        sys.exit(1)
