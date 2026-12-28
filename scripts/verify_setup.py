"""Check a trusted bootstrap working tree without applying it to the host."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time


def snapshot(repo, output):
    # Include unstaged edits and new tests, exclude gitignored machine settings.
    paths = subprocess.check_output(['git', '-C', repo, 'ls-files', '-z', '--cached', '--others',
                                     '--exclude-standard', '--', '.github', 'dotfiles', 'scripts', 'tests',
                                     'config.toml', 'config.shellgen.toml', 'README.md'], timeout=20)
    for raw in paths.split(b'\0'):
        if not raw:
            continue
        name = Path(os.fsdecode(raw))
        source = repo / name
        if source.is_symlink() or not source.resolve().is_relative_to(repo):
            raise ValueError(f'Unexpected verification source {name}')
        if source.is_file():
            (output / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, output / name)


def verify(repo, full):
    if not (repo / 'scripts/check-config.py').is_file() or not (repo / '.github/workflows/verify.yml').is_file():
        raise ValueError('Expected the root of a trusted mise-setup checkout')
    tools = {name: shutil.which(name) for name in ('mise', 'arbitre', 'git', 'node', 'zsh', 'bash')}
    missing = [name for name, path in tools.items() if not path]
    if missing:
        raise ValueError('Missing verification tools · ' + ', '.join(missing))
    if full and sys.platform != 'darwin':
        raise ValueError('Full restore verification requires macOS')
    print(f'Checking {repo}', flush=True)
    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix='mise-verify-') as tmp:
        root = Path(tmp).resolve()
        home, work = root / 'home', root / 'source'
        home.mkdir()
        snapshot(repo, work)
        env = dict(HOME=str(home), PATH=os.environ['PATH'], TMPDIR=str(root), NO_COLOR='1',
                   GIT_TERMINAL_PROMPT='0', PYTHONDONTWRITEBYTECODE='1',
                   MISE_SELF_UPDATE_AUTO='false', MISE_TOOL_UPDATE_GLOBAL_AUTO='false')

        def check(title, *commands, extra=None):
            begin = time.monotonic()
            for cmd in commands:
                result = subprocess.run(cmd, env=dict(env, **(extra or {})), cwd=work, timeout=600,
                                        text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                if result.returncode:
                    print(result.stdout, file=sys.stderr)
                    raise RuntimeError(f'{title} failed (exit {result.returncode})')
            print(f'✓ {title} · {time.monotonic()-begin:.1f}s', flush=True)

        subprocess.run(['git', 'init', '-q', '-b', 'main'], env=env, cwd=work, check=True, timeout=20)
        check('Arbitre', [tools['arbitre'], '--profile', 'correctness', '--shellcheck', '', '--no-color'])
        check('Shell syntax', *[['zsh', '-n', 'dotfiles/' + name] for name in
                               ('.zshrc', '.zprofile', '.p10k.zsh', 'paths.zsh')],
              *[['bash', '-n', file] for file in ['dotfiles/.bashrc', 'tests/shell_smoke.sh']],
              *[['sh', '-n', path] for path in sorted((work / 'scripts').glob('*.sh'))])
        check('Configuration and task graph', [sys.executable, 'scripts/check-config.py'],
              [tools['mise'], 'tasks', 'validate', '--errors-only'],
              extra=dict(MISE_GLOBAL_CONFIG_FILE=str(work/'config.toml'), MISE_CONFIG_DIR=str(root/'config'),
                         MISE_SYSTEM_CONFIG_FILE=str(root/'absent.toml'), MISE_TRUSTED_CONFIG_PATHS=str(work)))
        check('Unit and integration tests', [sys.executable, '-m', 'unittest', 'discover', '-s', 'tests'],
              [sys.executable, '-m', 'compileall', '-q', 'scripts', 'tests'])
        if full:
            check('Fresh Mac restore and runtime bundles', [sys.executable, 'tests/restore_smoke.py', tools['mise']])
            check('Pinned shell plugins and login', ['bash', 'tests/shell_smoke.sh'])
    print(f'Local verification passed in {time.monotonic()-start:.1f}s', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--full', action='store_true')
    args = parser.parse_args()
    try:
        verify(args.repo.resolve(), args.full)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
