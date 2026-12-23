"""Read global bootstrap state and summarize Mise's native cache housekeeping."""
from datetime import datetime
import json
from pathlib import Path
import re
import subprocess


def _native(mise, home, env, *args, allowed=(0,)):
    result = subprocess.run([str(mise), '-C', str(home), *args], cwd=home,
                            env=dict(env, NO_COLOR='1'), stdin=subprocess.DEVNULL,
                            text=True, capture_output=True, timeout=90)
    if result.returncode not in allowed:
        raise RuntimeError(f"mise {' '.join(args[:2])} exited {result.returncode}. "
                           "Run the command directly for details.")
    return result


def bootstrap(mise, home, env):
    # Status covers resources missing from plan, including file edits and LaunchAgents.
    status = _native(mise, home, env, 'bootstrap', 'status', '--json', '--missing', allowed=(0, 1))
    plan = _native(mise, home, env, 'bootstrap', 'plan', '--unprivileged', '--json',
                   '--detailed-exitcode', allowed=(0, 1, 2))
    return summarize_bootstrap(json.loads(status.stdout), json.loads(plan.stdout),
                               status.returncode, plan.returncode, home)


def summarize_bootstrap(status, plan, status_code, plan_code, home):
    if not status.get('dotfiles') or not status.get('tools') or not plan.get('summary'):
        raise RuntimeError('Incomplete Mise bootstrap report')
    differences = {}
    counts = {}
    def add(name, state):
        name = name.replace(str(home), '~')
        for folder, editor in [('Cursor', 'Grok Build'), ('Code', 'VS Code')]:
            if name == f'~/Library/Application Support/{folder}/User/settings.json':
                name = f'{editor} devcontainer repository'
        differences.setdefault(name, state)

    def rows(group, items, key, expected, prefix=''):
        counts[group] = counts.get(group, 0) + len(items)
        for item in items:
            state = item.get('state', 'unknown')
            if state not in expected:
                add(prefix + item[key], state)

    for manager, group in status.get('packages', {}).items():
        rows('packages', group['packages'], 'package', {'installed', 'absent'}, manager + ':')
    rows('repos', status.get('repos', []), 'path', {'current'})
    rows('tools', status['tools'], 'tool', {'installed'})
    rows('dotfiles', status['dotfiles']['files'], 'target', {'applied', 'tracked', 'absent'})
    rows('edits', status['dotfiles'].get('edits', []), 'path', {'applied'})
    rows('agents', status.get('launchd', {}).get('agents', []), 'name', {'loaded'})
    for resource in plan['resources']:
        # Hooks run on every apply, even on a fully converged machine.
        if resource['action'] not in ('noop', 'run'):
            add(resource['id']['name'], resource['action'])
    summary = plan['summary']
    if plan_code == 1 and not summary.get('unknown'):
        raise RuntimeError('Mise could not complete the bootstrap plan')
    if (status_code or plan_code or any(summary.get(k) for k in ('unknown', 'create', 'update', 'remove'))) and not differences:
        add('Other resource', 'check mise bootstrap status --missing')
    last = status.get('last_applied') or {}
    stamp = last.get('applied_at')
    detail = (' · '.join(f'{name} ({reason})' for name, reason in differences.items())
              if differences else 'No configuration drift')
    if stamp:
        when = datetime.fromisoformat(stamp).astimezone().strftime('%Y-%m-%d %H:%M %Z')
        scope = ', '.join(last.get('only') or []) or 'bootstrap'
        detail += f' · Last apply {when} ({scope})'
    return {'state': 'warning' if differences else 'healthy', 'detail': detail,
            'differences': differences, 'counts': counts, 'plan': summary,
            'last_applied': {k: last[k] for k in ('applied_at', 'only', 'mise_version') if k in last}}


def installer_inventory(directory):
    """Group completed downloads. Never use a guessed version or parsed path for deletion."""
    records = {}
    for path in directory.iterdir() if directory.is_dir() else ():
        match = re.fullmatch(r'(.+?)-([v0-9][^-]*(?:-.*?)?)-[0-9a-f]{12}-.+', path.name)
        if not match or path.name.endswith(('.lock', '.part', '.partial')) or path.is_symlink():
            continue
        try:
            if path.is_file():
                records[path] = (match[1], path.stat().st_mtime_ns)
        except FileNotFoundError:
            pass
    return records


def cache(mise, home, env, preview):
    root = Path(_native(mise, home, env, 'cache', 'path').stdout.strip())
    if not root.is_absolute():
        raise RuntimeError('Mise returned an invalid cache location')
    directory = root / 'system-brew/casks'
    records = installer_inventory(directory)
    flags = ['--dry-run'] if preview else []
    # Let Mise enforce its configured age and handle locks. Never unlink paths from output.
    result = _native(mise, home, env, 'cache', 'prune', *flags)
    output = result.stdout + '\n' + result.stderr
    match = re.search(r'cache pruned ([0-9]+) files?, ([0-9.]+ [A-Za-z]+)', output)
    if not match:
        raise RuntimeError('Mise did not report a cache cleanup total')
    count, size = int(match[1]), match[2]
    selected = {line.replace('~/', str(home) + '/', 1)
                for line in re.findall(r'(?m)^.*?\bpruning (.+)$', output)}
    newest = {}
    for app, timestamp in records.values():
        newest[app] = max(timestamp, newest.get(app, timestamp))
    installers = {'older': 0, 'latest_cached': 0}
    for path, (app, timestamp) in records.items():
        eligible = any(str(p) in selected for p in (path, directory, directory.parent))
        counted = eligible if preview else not path.exists()
        if counted:
            installers['older' if timestamp < newest[app] else 'latest_cached'] += 1
    detail = ('Eligible' if preview else 'Removed') + f' · {size} in {count} cached files'
    if any(installers.values()):
        detail += f" · Installers by download date — {installers['older']} older, {installers['latest_cached']} most recent"
    return {'state': 'checked' if preview else 'success', 'detail': detail,
            'files': count, 'size': size, 'installers': installers, 'dry_run': preview}
