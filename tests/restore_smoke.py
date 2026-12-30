"""Exercise the bootstrap plan and current interpreter bundles on a disposable Mac home."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib


def run(args, env, *, check=True):
    proc = subprocess.run(args, cwd=env['HOME'], env=env, text=True, capture_output=True, timeout=240)
    if check and proc.returncode:
        raise RuntimeError(f'{args[0]} failed ({proc.returncode}): {proc.stdout}\n{proc.stderr}')
    return proc


def smoke(mise):
    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix='mise-restore-') as temp:
        root = Path(temp).resolve()
        home = root / 'home'
        cfg = home / '.config/mise'
        shutil.copytree(repo, cfg, ignore=shutil.ignore_patterns('.git', '__pycache__', '.venv'))
        binary = home / '.local/bin/mise'
        binary.parent.mkdir(parents=True)
        binary.symlink_to(mise)
        env = {'HOME': str(home), 'PATH': f'{binary.parent}:/usr/bin:/bin:/usr/sbin:/sbin',
               'TMPDIR': str(root), 'MISE_TRUSTED_CONFIG_PATHS': str(cfg),
               'MISE_SELF_UPDATE_AUTO': 'false', 'MISE_TOOL_UPDATE_GLOBAL_AUTO': 'false'}
        api = {'GITHUB_TOKEN': os.environ['GITHUB_TOKEN']} if os.environ.get('GITHUB_TOKEN') else {}
        # The manifest manages its own origin. Model the checkout created by --adopt.
        run(['git', '-C', cfg, 'init', '-q', '-b', 'verified'], env)
        run(['git', '-C', cfg, 'remote', 'add', 'origin', 'https://github.com/trevordcampbell/mise-setup.git'], env)
        run(['git', '-C', cfg, 'add', '.'], env)
        run(['git', '-C', cfg, '-c', 'user.name=Restore test', '-c', 'user.email=test@localhost',
             'commit', '-qm', 'Disposable restore fixture'], env)
        plan = run([mise, 'bootstrap', '--dry-run', '--yes'], dict(env, **api))
        plan_text = plan.stdout + plan.stderr
        for expected in ('mise-maintenance', 'shell:completions', 'fonts:sync', '--backplane', 'setup:terminal'):
            if expected not in plan_text:
                raise RuntimeError(f'{expected} missing from the restore plan:\n{plan_text}')
        if (home / '.zshrc').exists() or (home / 'Library/LaunchAgents/dev.mise.mise-maintenance.plist').exists():
            raise RuntimeError('The bootstrap preview applied resources')
        print('Fresh-home bootstrap plan verified.', flush=True)
        version = run([mise, '--version'], env).stdout.split()[0].split('-')[0]
        if tuple(map(int, version.split('.'))) >= (2026, 12, 16):
            local = cfg / 'config.local.toml'
            local.write_text('[bootstrap.packages]\n"brew-cask:spotify" = { skip = true }\n')
            try:
                status = run([mise, 'bootstrap', 'packages', 'status', '--json'], env, check=False)
                if status.returncode not in (0, 1):
                    raise RuntimeError(status.stderr)
                packages = {row['package'] for row in json.loads(status.stdout)['brew-cask']['packages']}
                if 'spotify' in packages or 'zoom' not in packages:
                    raise RuntimeError('Local package exclusion did not match expected effective packages')
                print('Machine-local package exclusion verified.', flush=True)
            finally:
                local.unlink()
            # Exercise on_change on a private file only. No host settings.
            sample, events = root / 'marker', root / 'changes'
            try:
                for value in ('one', 'one', 'two'):
                    local.write_text(f'[bootstrap.files."{sample}"]\ncontent = "{value}"\n'
                                     f'on_change = \'echo changed >> "{events}"\'\n')
                    run([mise, 'bootstrap', 'files', 'apply', '-y'], env)
                if events.read_text().splitlines() != ['changed', 'changed']:
                    raise RuntimeError('on_change should run only for created or changed files')
                print('Temporary on_change hook ran twice across three applies.', flush=True)
            finally:
                local.unlink(missing_ok=True)
        # Exercise deferred glob discovery, including the maintenance-only phase.
        sample_home = root / 'ordering'
        sample_cfg = sample_home / '.config/mise'
        sample_cfg.mkdir(parents=True)
        sample_env = dict(env, HOME=str(sample_home), MISE_TRUSTED_CONFIG_PATHS=str(sample_cfg))
        (sample_cfg / 'config.toml').write_text(
            '[dotfiles]\n"~/fonts/*.ttf" = {source = "~/staged/*.ttf", mode = "copy", requires_tools = true}\n'
            '[bootstrap.hooks]\npost-tools = \'mkdir -p "$HOME/staged" && echo first > "$HOME/staged/x.ttf"\'\n')
        run([mise, 'bootstrap', '-y'], sample_env)
        assert (sample_home / 'fonts/x.ttf').read_text().strip() == 'first'
        (sample_home / 'staged/y.ttf').write_text('second')
        run([mise, 'bootstrap', '--only', 'dotfiles', '--skip-dirty', '-y'], sample_env)
        assert (sample_home / 'fonts/y.ttf').read_text() == 'second'
        print('Post-tools and maintenance font ordering verified.', flush=True)
        # Exercise the exact global runtime requests without installing desktop
        # packages, agents, or the remaining tools in this disposable home.
        manifest = tomllib.loads((cfg / 'config.toml').read_text())
        requests = manifest['tools']
        assert requests['node'] == requests['python'] == 'latest'
        assert manifest['bootstrap']['macos']['command_line_tools']
        run([mise, 'bootstrap', 'macos', 'command-line-tools', 'apply', '--dry-run'], env)
        runtime_env = dict(env, **api)
        run([mise, 'install', 'node@latest', 'python@latest', '-y'], runtime_env)
        def versions():
            out = {}
            for name in ('python', 'node'):
                binary = Path(run([mise, 'which', name], runtime_env).stdout.strip())
                prefix = Path(run([mise, 'where', name], runtime_env).stdout.strip()).resolve()
                assert binary.resolve().is_relative_to(home / '.local/share/mise/installs')
                assert binary.resolve().is_relative_to(prefix)
                out[name] = run([binary, '--version'], env).stdout.strip()
                if name == 'python':
                    out['pip'] = run([binary, '-I', '-m', 'pip', '--version'], env).stdout.split()[1]
                else:
                    npm = prefix/'lib/node_modules/npm/bin/npm-cli.js'
                    out['npm'] = run([binary, npm, '--version'], env).stdout.strip()
            if not all(out.values()):
                raise RuntimeError('An installed runtime or bundled manager returned no version')
            return out
        first = versions()
        run([mise, 'install', 'node@latest', 'python@latest', '-y'], runtime_env)
        if versions() != first:
            raise RuntimeError('Repeated install changed the selected runtime or bundled manager')
        print('Current bundles and repeat install verified.', first, flush=True)
        run([mise, 'install', 'uv@latest', '-y'], runtime_env)
        # This fixture intentionally installs only Node, Python and uv.
        terminal_env = dict(runtime_env, MISE_EXEC_AUTO_INSTALL='false', MISE_AUTO_INSTALL='false')
        run([mise, 'run', '--skip-tools', 'setup:terminal'], terminal_env)
        run([mise, 'run', '--skip-tools', 'setup:terminal'], dict(terminal_env, UV_OFFLINE='1'))
        assert not (home / '.cargo/bin/rustup').exists()
        python = run([mise, 'which', 'python'], runtime_env).stdout.strip()
        # Exercise repair on a damaged disposable install. Never edit a wheel
        # cache hardlink or the real user's UI. A preview must leave it missing.
        run(['git', '-C', cfg, 'update-ref', 'refs/remotes/origin/verified', 'HEAD'], env)
        repair = """
import sys
from pathlib import Path
root = Path.home()/'.config/mise'
sys.path.insert(0,str(root/'scripts'))
import terminal_runtime as runtime
assert runtime.status()['state'] == 'healthy'
missing = runtime.SITE/'rich/live.py'
assert missing.resolve().is_relative_to(Path.home().resolve())
missing.unlink()
assert runtime.maintain(True,root)['state'] == 'warning' and not missing.exists()
assert runtime.maintain(False,root)['repaired'] and missing.is_file()
assert runtime.status()['state'] == 'healthy'
"""
        run([mise, 'exec', '--', python, '-B', '-c', repair], terminal_env)
        run([python, cfg / 'tests/ui_smoke.py'], env)
        print('Private terminal environment, Compact and inspector verified.', flush=True)


if __name__ == '__main__':
    smoke(Path(sys.argv[1] if len(sys.argv) > 1 else shutil.which('mise')).resolve())
