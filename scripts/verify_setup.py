"""Check a trusted bootstrap working tree without applying it to the host."""
import argparse
from datetime import datetime, timezone
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

if __package__:
    from .verification import local_plan
    from . import terminal_runtime, cli_output
else:
    from verification import local_plan
    import terminal_runtime, cli_output


def together(check, groups):
    """Wait for every independent check, including when a sibling fails."""
    with ThreadPoolExecutor(max_workers=len(groups)) as pool:
        results = [pool.submit(check, *group) for group in groups]
        failures = [str(result.exception()) for result in results if result.exception()]
    if failures:
        raise RuntimeError('\n'.join(failures))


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


def verify(repo, full=None, plan_only=False):
    ui = terminal_runtime.load() if terminal_runtime.interactive(sys.stdout) and not plan_only else None
    display = ui.terminal() if ui else None
    started = time.monotonic()
    report = dict(origin='verify', started_at=datetime.now(timezone.utc).isoformat(),
                  state='failed', results={}, errors=[], mode='Local')
    progress = ui.Activity(display, 'Verifying') if ui else None
    try:
        _verify(repo, full, plan_only, report, progress)
        report['state'] = 'success'
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        report['error'] = str(error)
        raise
    finally:
        if progress:
            progress.close()
        if not plan_only and report['results']:
            report.update(elapsed_seconds=round(time.monotonic()-started,3),
                          finished_at=datetime.now(timezone.utc).isoformat())
            if display:
                display.print(ui.Group(*ui.verify_lines(report, display.width)))
            # Keep the inspector useful after the disposable test home has gone.
            state = Path.home() / '.local/state/mise/maintenance'
            try:
                state.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(mode='w', dir=state, delete=False) as out:
                    json.dump(report, out)
                os.replace(out.name, state / 'last-verify.json')
            except OSError as error:
                print(f'Could not save local timings · {error}', file=sys.stderr)


def _verify(repo, full, plan_only, report, progress):
    if not (repo / 'scripts/check-config.py').is_file() or not (repo / '.github/workflows/verify.yml').is_file():
        raise ValueError('Expected the root of a trusted mise-setup checkout')
    mode, reason = local_plan(repo)
    if full is None:
        full = mode == 'full'
    report['mode'] = 'Full' if full else 'Quick'
    if not progress:
        print(f'Checking {repo}', flush=True)
    if not plan_only and len(reason) > 145:
        reason = reason[:118] + '… (use --plan for all paths)'
    report['reason'] = reason
    if not progress:
        print(f'{"Full" if full else "Quick"} local check · {reason}', flush=True)
    if plan_only:
        return
    tools = {name: shutil.which(name) for name in ('mise', 'arbitre', 'git', 'node', 'zsh', 'bash')}
    missing = [name for name, path in tools.items() if not path]
    if missing:
        raise ValueError('Missing verification tools · ' + ', '.join(missing))
    if full and sys.platform != 'darwin':
        raise ValueError('Full restore verification requires macOS')
    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix='mise-verify-') as tmp:
        root = Path(tmp).resolve()
        home, work = root / 'home', root / 'source'
        home.mkdir()
        snapshot(repo, work)
        env = dict(HOME=str(home), PATH=os.environ['PATH'], TMPDIR=str(root), NO_COLOR='1',
                   GIT_TERMINAL_PROMPT='0', PYTHONDONTWRITEBYTECODE='1',
                   MISE_SELF_UPDATE_AUTO='false', MISE_TOOL_UPDATE_GLOBAL_AUTO='false')

        mutex = threading.Lock()

        def check(title, *commands, extra=None):
            begin = time.monotonic()
            if progress:
                with mutex:
                    progress.begin(title)
            row = dict(state='success')
            try:
                for cmd in commands:
                    result = subprocess.run(cmd, env=dict(env, **(extra or {})), cwd=work, timeout=600,
                                            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                    if result.returncode:
                        with mutex:
                            if progress:
                                progress.close()
                            print(result.stdout, file=sys.stderr)
                        raise RuntimeError(f'{title} failed (exit {result.returncode})')
                    tests = re.search(r'Ran (\d+) tests? in ', result.stdout)
                    if tests:
                        row['tests'] = int(tests[1])
                        skipped = re.search(r'skipped=(\d+)', result.stdout)
                        if skipped:
                            row['skipped'] = int(skipped[1])
                            row['tests'] -= row['skipped']
            except Exception as exc:
                row.update(state='failed', error=str(exc))
                raise
            finally:
                row['elapsed_seconds'] = round(time.monotonic()-begin, 3)
                with mutex:
                    report['results'][title] = row
                    if row['state'] == 'failed':
                        report['errors'].append(title)
                    if progress:
                        progress.end(title, row)
                    elif row['state'] == 'success':
                        print(f"✓ {title} · {row['elapsed_seconds']:.1f}s", flush=True)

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
        groups = [('Unit and integration tests', [sys.executable, '-m', 'unittest', 'discover', '-s', 'tests'],
                   [sys.executable, '-m', 'compileall', '-q', 'scripts', 'tests'])]
        if full:
            # Each smoke test creates a separate disposable home. The restore
            # snapshot excludes the bytecode generated by the unit checks.
            groups.extend([('Fresh Mac restore and runtime bundles', [sys.executable, 'tests/restore_smoke.py', tools['mise']]),
                           ('Pinned shell plugins and login', ['bash', 'tests/shell_smoke.sh'])])
        together(check, groups)
    if not progress:
        print(f'Local verification passed in {time.monotonic()-start:.1f}s', flush=True)


if __name__ == '__main__':
    cli_output.install()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, default=Path(__file__).resolve().parents[1])
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument('--full', dest='full', action='store_true')
    flags.add_argument('--quick', dest='full', action='store_false')
    parser.set_defaults(full=None)
    parser.add_argument('--plan', action='store_true')
    args = parser.parse_args()
    try:
        verify(args.repo.resolve(), args.full, args.plan)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
