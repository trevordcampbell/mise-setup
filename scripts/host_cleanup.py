"""Conservative storage policy. Native package and general tool pruning are advisory."""

import json
import os
from pathlib import Path
import re
import subprocess
import time
import tomllib

if __package__:
    from . import machine_checks, maintenance_support
else:
    import machine_checks, maintenance_support


def human(value):
    unit = 'B'
    for unit in ('B', 'KiB', 'MiB', 'GiB', 'TiB'):
        if abs(value) < 1024 or unit == 'TiB':
            break
        value /= 1024
    return f'{value:.2f} {unit}'


def size(path):
    if not path.exists():
        return 0
    return int(subprocess.check_output(['/usr/bin/du', '-sk', path], text=True, timeout=45).split()[0]) * 1024


def available(home):
    data = os.statvfs(home)
    return data.f_bavail * data.f_frsize


def run(args, home, env, timeout=90):
    result = subprocess.run(
        args,
        cwd=home,
        env=dict(env, NO_COLOR='1'),
        text=True,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=timeout,
    )
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout or 'Command failed').strip()[:450])
    return result.stdout


def preview_env(state, env):
    # A generated global config becomes untrusted outside its own resolver.
    # Only these exact, standalone macos-app declarations are irrelevant to brew.
    ignored = []
    for name in ('marktext', 'pymol'):
        path = state / name / 'config.toml'
        if not os.path.lexists(path):
            continue
        if path.resolve() != path or not path.is_file():
            raise ValueError(f'Unexpected generated config location for {name}')
        obj = tomllib.loads(path.read_text())
        if (
            list(obj) != ['bootstrap']
            or list(obj['bootstrap']) != ['packages']
            or list(obj['bootstrap']['packages']) != ['macos-app:' + name]
        ):
            raise ValueError(f'Review unexpected declarations in generated {name} config')
        ignored.append(str(path))
    return dict(env, MISE_IGNORED_CONFIG_PATHS=os.pathsep.join(ignored))


def health_preview(mise, home, state, env, manifest):
    packages = maintenance_support.live_packages(mise, home, env, manifest)
    result = package_check(mise, home, state, env)
    result['detail'] = f'{len(packages)} packages checked · ' + result['detail']
    return result


def package_check(mise, home, state, env):
    scoped = preview_env(state, env)
    candidates = {}
    for manager in ('brew', 'brew-cask'):
        text = run([mise, 'bootstrap', 'packages', 'prune', '--manager', manager, '--dry-run'], home, scoped)
        candidates[manager] = [
            line.removeprefix('remove ') for line in text.splitlines() if line.startswith('remove ')
        ]
    count = sum(map(len, candidates.values()))
    return dict(
        state='healthy', candidates=candidates, detail=f'Package previews OK · {count} for review only'
    )


def storage(home, cache, env):
    rust = Path(env.get('RUSTUP_HOME') or home / '.rustup') / 'toolchains'
    casks = cache / 'system-brew/casks'
    return dict(
        cache=str(cache),
        free_bytes=available(home),
        cache_bytes=size(cache),
        installers=len(machine_checks.installer_inventory(casks)),
        installer_bytes=size(casks),
        shared_bytes=size(cache / 'downloads-cas'),
        rust={d.name: size(d) for d in sorted(rust.glob('*')) if d.is_dir() and not d.is_symlink()},
    )


def project_pins(home, state, extra):
    # Read only host version declarations. Never enter the OrbStack mounts.
    files = set()
    for link in (state.parent / 'tracked-configs').glob('*'):
        if link.is_symlink() and link.is_file():
            target = link.resolve()
            if (
                target.is_relative_to(home)
                and not target.is_relative_to(home / 'OrbStack')
                and (
                    target.suffix in {'.toml', '.lock'} or target.name in {'.tool-versions', '.rust-version'}
                )
            ):
                files.add(target)
    roots = {
        home / 'code',
        home / 'Developer',
        home / 'Projects',
        home / 'Documents',
        home / 'Desktop',
        home / 'src',
    }
    roots.update(Path(str(p).replace('~/', str(home) + '/', 1)) for p in extra if p)
    names = {
        'rust-toolchain',
        'rust-toolchain.toml',
        '.tool-versions',
        '.rust-version',
        'mise.toml',
        '.mise.toml',
        'mise.lock',
    }
    for name in names:
        if (home / name).is_file():
            files.add(home / name)

    def fail(exc):
        raise exc

    for root in roots:
        if not root.exists():
            if str(root) in extra or str(root).replace(str(home), '~', 1) in extra:
                raise ValueError('Configured project root unavailable')
            continue
        if (
            not root.is_dir()
            or root.resolve() != root
            or not root.is_relative_to(home)
            or root.is_relative_to(home / 'OrbStack')
        ):
            raise ValueError('Cannot safely inspect project root')
        for path, dirs, entries in os.walk(root, followlinks=False, onerror=fail):
            dirs[:] = [
                d
                for d in dirs
                if d
                not in {
                    '.git',
                    'node_modules',
                    'target',
                    '.venv',
                    '.cache',
                    'vendor',
                    'OrbStack',
                    '__pycache__',
                }
            ]
            for f in entries:
                if (
                    f in names
                    or re.fullmatch(r'\.?mise\..+\.toml', f)
                    or (f == 'config.toml' and Path(path).name in ('mise', '.mise'))
                ):
                    files.add(Path(path) / f)
    pinned = set()
    for path in files:
        if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(home):
            raise ValueError('Cannot inspect version declaration')
        if path.stat().st_size > 8 << 20:
            raise ValueError('Large host configuration needs review')
        text = path.read_text(errors='replace')
        if 'rust' in text.lower() or 'rust' in path.name:
            pinned.update(re.findall(r'(?<![.\d])1\.\d+(?:\.\d+)?(?![.\d])', text))
    return pinned


def rust_plan(home, state, env, report, extra=()):
    rustup = home / '.cargo/bin/rustup'
    if not report['rust'] or not rustup.is_file():
        return {}
    if any(
        Path(env.get(k) or home / d) != home / d
        for k, d in (('RUSTUP_HOME', '.rustup'), ('CARGO_HOME', '.cargo'))
    ):
        return {name: 'custom Rust home' for name in report['rust']}

    def query(*args):
        return run([rustup, *args], home, env).strip()

    active = {query('default').split()[0], query('show', 'active-toolchain').split()[0]}
    overrides = query('override', 'list')
    try:
        pins = project_pins(home, state, extra)
    except (OSError, ValueError):
        return {name: 'project scan incomplete · retained' for name in report['rust']}
    processes = run(['/bin/ps', '-ax', '-o', 'comm='], home, env).splitlines()
    busy = any(
        Path(p.strip()).name in {'rustup', 'cargo', 'rustc', 'rust-analyzer', 'rustdoc', 'clippy-driver'}
        for p in processes
    )
    result = {}
    target = 'aarch64-apple-darwin'
    expected = {c + '-' + target for c in ('rustc', 'cargo', 'rust-std', 'clippy', 'rustfmt', 'rust-docs')}
    versions = sorted(
        [n for n in report['rust'] if re.fullmatch(r'1\.\d+\.\d+-' + target, n)],
        key=lambda s: tuple(map(int, s.split('-')[0].split('.'))),
        reverse=True,
    )
    for name in report['rust']:
        version = name.split('-')[0]
        link = home / '.local/share/mise/installs/rust' / version
        toolchain = home / '.rustup/toolchains' / name
        if name in active or version == env.get('RUSTUP_TOOLCHAIN') or name == env.get('RUSTUP_TOOLCHAIN'):
            why = 'active or default'
        elif name not in versions or not link.is_symlink() or link.resolve() != home / '.cargo/bin':
            why = 'unmanaged or non-release'
        elif version in pins or version.rsplit('.', 1)[0] in pins or version in overrides:
            why = 'project pin or override'
        elif name in versions[:2]:
            why = 'recent rollback'
        elif busy:
            why = 'Rust process active'
        elif time.time() - max(toolchain.stat().st_mtime, link.lstat().st_mtime) < 7 * 86400:
            why = 'seven-day grace'
        elif set(query('component', 'list', '--installed', '--toolchain', name).splitlines()) != expected:
            why = 'custom components or targets'
        else:
            why = 'eligible'
        result[name] = why
    return result


def archives(cache, packages):
    # Use declared tokens and receipts. No wildcards, staging files, symlinks or links elsewhere.
    directory = cache / 'system-brew/casks'
    if directory.resolve() != directory:
        raise RuntimeError('Unexpected cask cache path')
    tokens = {k.split('/')[-1].removeprefix('brew-cask:') for k in packages if k.startswith('brew-cask:')}
    known = {
        t
        for t in tokens
        if re.fullmatch('[A-Za-z0-9@+._-]+', t)
        and any((Path('/opt/homebrew/Caskroom') / t).glob('*/.mise-cask.toml'))
    }
    for path, (token, _) in machine_checks.installer_inventory(directory).items():
        s = path.lstat()
        if token in known and s.st_nlink == 1 and s.st_size > 100000 and time.time() - s.st_mtime > 3600:
            yield path, (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns)


def remove_archives(selected):
    if not selected:
        return 0
    # Skip open archives, including other processes' downloads. Unknown state fails closed.
    result = subprocess.run(
        ['/usr/sbin/lsof', '-nP', '-Fn', '--', *selected], text=True, capture_output=True, timeout=30
    )
    if result.returncode not in (0, 1) or result.stderr.strip():
        raise RuntimeError('Cannot confirm installer usage. Retry cleanup later.')
    used = {Path(x[1:]) for x in result.stdout.splitlines() if x.startswith('n')}
    total = 0
    for path, fingerprint in selected.items():
        if path in used or not path.exists() or path.is_symlink():
            continue
        s = path.lstat()
        if (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns) == fingerprint and s.st_nlink == 1:
            path.unlink()
            total += s.st_size
    return total


def cleanup(mise, home, state, env, config, apply=False):
    root = Path(run([mise, 'cache', 'path'], home, env).strip())
    if root != home / 'Library/Caches/mise' or root.resolve() != root:
        raise ValueError('Automatic cleanup requires the standard Mac cache location')
    packages = maintenance_support.live_packages(mise, home, env, config)
    report = storage(home, root, env)
    report['packages'] = package_check(mise, home, state, env)['candidates']
    report['tools'] = {
        k: [x['version'] for x in rows]
        for k, rows in json.loads(run([mise, 'ls', '--prunable', '--json'], home, env)).items()
    }
    extra = config['vars'].get('rust_project_roots', '').split(os.pathsep)
    report['rust_policy'] = rust_plan(home, state, env, report, extra)
    selected = dict(archives(root, packages))
    report['archives'] = {x.name: info[2] for x, info in selected.items()}
    report['dry_run'] = not apply
    report['missing_configs'] = sum(
        p.is_symlink() and not p.exists() for p in (state.parent / 'tracked-configs').glob('*')
    )
    report['before'] = available(home)
    # Mise normally enforces its limit when a new download is stored. If
    # grandfathered blobs exceed our limit, age only the shared CAS via Mise.
    if report['shared_bytes'] > 512 * 1024**2:
        command = [mise, 'cache', 'prune', 'downloads-cas', *([] if apply else ['--dry-run'])]
        result = subprocess.run(
            command,
            cwd=home,
            env=dict(env, MISE_CACHE_PRUNE_AGE='1h', NO_COLOR='1'),
            capture_output=True,
            text=True,
            check=True,
            timeout=90,
        )
        lines = (result.stdout + '\n' + result.stderr).strip().splitlines()
        report['shared_prune'] = lines[-1] if lines else 'No changes'
    report['prune'] = machine_checks.cache(mise, home, env, not apply)
    run([mise, 'prune', '--configs', *([] if apply else ['--dry-run'])], home, env)
    if apply:
        report['removed_archive_bytes'] = remove_archives(selected)
        report['removed_rust'] = []
        for name, why in report['rust_policy'].items():
            if why != 'eligible':
                continue
            if rust_plan(home, state, env, report, extra).get(name) != 'eligible':
                continue
            version = name.split('-')[0]
            run([mise, 'uninstall', 'rust@' + version], home, env, timeout=180)
            if (home / '.rustup/toolchains' / name).exists():
                raise RuntimeError(f'Rustup still has {version}. Review it before retrying.')
            report['removed_rust'].append(name)
        report['remaining_cache_bytes'] = size(root)
        report['cache_delta'] = report['cache_bytes'] - report['remaining_cache_bytes']
        report['after'] = available(home)
        report['delta'] = report['after'] - report['before']
    return report


def describe(report):
    print('Storage on this Mac' if report.get('dry_run', True) else 'Storage before cleanup')
    print(f'  App installers  {human(report["installer_bytes"])} · {report["installers"]} files')
    print(f'  Shared downloads  {human(report["shared_bytes"])}')
    print(
        f'  Remaining cache  {human(report["cache_bytes"] - report["installer_bytes"] - report["shared_bytes"])}'
    )
    for name, used in report['rust'].items():
        print(f'  Rust {name.split("-")[0]}  {human(used)}  {report.get("rust_policy", {}).get(name, "")}')
    if 'archives' not in report:
        return
    describe_cleanup(report)


def describe_cleanup(report):
    print('\n' + ('Preview · no changes' if report['dry_run'] else 'Cleanup results'))
    print(f'  {len(report["archives"])} eligible installers · {human(sum(report["archives"].values()))}')
    print(f'  {report["missing_configs"]} missing configuration links before cleanup')
    print('  Native cache · ' + report['prune']['detail'])
    if report.get('shared_prune'):
        print('  Shared downloads · ' + report['shared_prune'])
    apps = [n for group in report['packages'].values() for n in group]
    if apps:
        print('  Review only · ' + ', '.join(apps))
    if report['tools']:
        print('  Left to Mise’s normal version policy · ' + ', '.join(report['tools']))
    if not report['dry_run']:
        print(f'  Installer files removed · {human(report["removed_archive_bytes"])}')
        for name in report['removed_rust']:
            print(f'  Removed Rust {name.split("-")[0]}')
        print('  Cache space reclaimed · ' + human(report['cache_delta']))
        print('  Change in available disk space · ' + human(report['delta']))
