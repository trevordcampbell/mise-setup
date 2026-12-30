"""Join live inventory with ownership metadata without changing either one."""
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import re
import subprocess
import tomllib

if __package__:
    from . import host_cleanup, managed
    from .report_formatting import plain
    from .version_comparison import compare_numeric_versions
else:
    import host_cleanup, managed
    from report_formatting import plain
    from version_comparison import compare_numeric_versions


def receipt(prefix, key, installed):
    token = key.split(':', 1)[1].rsplit('/', 1)[-1]
    paths = list((prefix / 'Caskroom' / token).glob('*/.mise-cask.toml'))
    if len(paths) != 1:
        return dict(status='multiple' if paths else 'missing')
    try:
        raw = tomllib.loads(paths[0].read_text()).get('version')
        if not isinstance(raw, str) or not raw:
            return dict(status='unknown')
        value = raw.split(',')[0]
        if token == 'github':
            value = re.sub(r'-[0-9a-f]{7,40}$', '', value)
        live = installed.partition(' (build ')[0]
        if token == 'opera' and ' (build ' in installed:
            live = installed.partition(' (build ')[2].rstrip(')')
        if value == live:
            status = 'match'
        else:
            try:
                diff = compare_numeric_versions(live, value)
                status = 'app ahead' if diff > 0 else 'receipt ahead' if diff < 0 else 'match'
            except ValueError:
                status = 'different'
        return dict(version=raw, display=value, status=status)
    except (OSError, ValueError):
        return dict(status='unreadable')


def project_references(home):
    """Show proven toolchain declarations. Cleanup separately scans broader roots conservatively."""
    sources = {}
    for folder in ('code', 'Developer', 'Projects', 'src'):
        root = home / folder
        if root.resolve() != root:
            continue
        for path in root.glob('*/rust-toolchain*'):
            if path.name not in ('rust-toolchain', 'rust-toolchain.toml') or path.resolve() != path:
                continue
            if not path.is_file() or path.stat().st_size > 65536:
                continue
            text = path.read_text().strip()
            try:
                version = tomllib.loads(text)['toolchain']['channel'] if text.startswith(('[', '#')) else text
            except (ValueError, TypeError, KeyError):
                continue
            if isinstance(version, str):
                sources.setdefault(version, set()).add(str(path.parent.relative_to(home)))
    return sources


def retained(home, state, env, config, versions, *, refresh=False):
    inactive = [(key, record) for key, rows in versions.items() for record in rows
                if record.get('installed') and not record.get('active')]
    if not inactive:
        return []
    queue = state.parent / 'tool-purgatory.json'
    pending = {}
    if queue.is_file():
        entries = json.loads(queue.read_text()).get('entries', {})
        pending = {r['install_path']: r['remove_after'] for r in entries.values()}
    sources, policy, dirs, sizes = {}, {}, {}, {}
    if any(key == 'rust' for key, _ in inactive):
        root = Path(env.get('RUSTUP_HOME') or home / '.rustup') / 'toolchains'
        dirs = {d.name: d for d in root.glob('*') if d.is_dir() and not d.is_symlink()}
        sources = project_references(home)
        saved = state / 'last-cleanup.json'
        if saved.is_file() and not refresh:
            last = json.loads(saved.read_text())
            sizes = {k:v for k,v in last.get('rust', {}).items()
                     if k in dirs and dirs[k].stat().st_mtime <= saved.stat().st_mtime}
            policy = {k:'Last cleanup · ' + v for k,v in last.get('rust_policy', {}).items() if k in sizes}
        if refresh:
            extra = config.get('vars', {}).get('rust_project_roots', '').split(':')
            policy = host_cleanup.rust_plan(home, state, env, dict(rust=dirs), extra)
    rows = []
    for key, record in inactive:
        version = record['version']
        path = Path(record['install_path'])
        projects = []
        reason = 'Installed outside the active selection'
        cached = None
        if key == 'rust':
            name = version + '-aarch64-apple-darwin'
            path = dirs.get(name)
            reason = policy.get(name, 'Rustup managed')
            projects = sorted(sources.get(version, set()) | sources.get(version.rsplit('.', 1)[0], set()))
            if projects:
                reason = 'Project pin'
            cached = sizes.get(name)
        elif str(path) in pending:
            when = datetime.fromtimestamp(pending[str(path)]).astimezone()
            reason = f'Queued after {when:%b %d %H:%M %Z} when idle'
        size = cached
        if size is None and path and path.is_dir() and not path.is_symlink() and path.resolve().is_relative_to(home):
            size = host_cleanup.size(path)
        rows.append(dict(group='Retained', name=managed.label(key), value=version, key=key,
                         reason=reason, projects=projects, bytes=size, cached_size=cached is not None))
    return rows


def build(home, state, prefix, env, manifest, observations, versions, errors, *, refresh=False):
    items = []
    targets = managed.catalog(manifest)
    direct = {t.key for t in targets}
    groups = {}
    for key, row in observations.items():
        groups.setdefault(row['stage'], {})[key.split('/', 1)[1]] = row
    for t in targets:
        if t.group == 'Tools':
            rows = [groups.get('tools', {}).get(t.key)]
        elif t.group == 'Native':
            rows = [groups.get('brew', {}).get(t.key)]
        else:
            rows = list(groups.get(t.key, {}).values())
        valid = [r for r in rows if r and r.get('value')]
        row = dict(key=t.key, name=t.name, group=t.group, slug=t.slug, aliases=list(t.aliases))
        if not valid or len(valid) != len(rows):
            errors.setdefault(t.key, 'Missing or unreadable installation')
        if t.group == 'Fonts':
            row['value'] = f'{len(valid)} files'
        else:
            row['value'] = ', '.join(r['value'] for r in valid) or 'unverified'
        if t.group == 'Apps' and t.key.startswith('brew-cask:'):
            row['receipt'] = receipt(prefix, t.key, row['value'])
        items.append(row)
    for key, r in groups.get('tools', {}).items():
        if key not in direct:
            items.append(dict(group='Tools', key=key, name=r['name'], value=r['value'] or 'missing'))
    for key, r in groups.get('brew', {}).items():
        if key not in direct:
            items.append(dict(group='Linked packages', key=key, name=r['name'], value=r['value']))
    families = Counter(r['name'].split('[')[0].removesuffix('-Italic')
                       for r in groups.get('variable-fonts', {}).values() if r.get('value'))
    for family, count in families.items():
        name = re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', family)
        items.append(dict(group='Fonts', key='variable-fonts', name=name,
                          value=f"{count} variable file{'s' if count != 1 else ''}"))
    for key, r in observations.items():
        stage = r['stage']
        if r['kind'] in ('font', 'content'):
            name = r['name']
            group = 'Font files' if r['kind'] == 'font' else 'Shell'
            value = 'installed' if r['value'] else 'missing'
            if not r['value']:
                errors.setdefault(name, 'Missing file')
            items.append(dict(group=group, key=stage, name=name, value=value))
        if stage == 'shell-repositories':
            items.append(dict(group='Repositories', key=key.split('/', 1)[1], name=r['name'],
                              value=r['value'][:10] + (' · local edits' if r.get('dirty') else '')))
    for path, rule in manifest.get('dotfiles', {}).items():
        items.append(dict(group='Dotfile rules', key=path, name=path,
                          value='merge' if rule.get('merge') else rule.get('mode', 'default')))
    boot = manifest.get('bootstrap', {})
    for name in [*boot.get('services', {}), *boot.get('macos', {}).get('launchd', {}).get('agents', {})]:
        items.append(dict(group='Automation', key=name, name=name, value='configured'))
    try:
        items.extend(retained(home, state, env, manifest, versions, refresh=refresh))
    except (ValueError, RuntimeError, KeyError, OSError, subprocess.SubprocessError) as exc:
        errors['retention'] = str(exc)
    return sorted(items, key=lambda row: row['name'].casefold())


GROUPS = ['Apps', 'Tools', 'Native', 'Managers', 'Fonts', 'Retained', 'Linked packages',
          'Repositories', 'Shell', 'Automation', 'Dotfile rules', 'Font files']


def select(items, words, full=False):
    if not words:
        return [r for r in items if full or r['group'] in GROUPS[:6]]
    def matches(row):
        values = [row['key'], row['name'], row['slug'] if 'slug' in row else '',
                  row['value'], row['group'], *row.get('aliases', []), *row.get('projects', [])]
        return any(managed.normalized(term) in managed.normalized(v) for term in words for v in values)
    return [r for r in items if matches(r)]


def detail(row, verbose=False):
    parts = []
    if row.get('reason'):
        parts.append(row['reason'])
        if row.get('projects'):
            projects = [Path(p).name for p in row['projects']]
            parts.append(', '.join(projects) if verbose or len(projects) == 1 else f'{projects[0]} +{len(projects)-1}')
        if row.get('bytes') is not None:
            parts.append(('≈' if row.get('cached_size') else '') + host_cleanup.human(row['bytes']))
    if row.get('receipt'):
        rec = row['receipt']
        if verbose or rec['status'] != 'match':
            parts.append('receipt ' + (rec.get('version' if verbose else 'display', '') + ' · ' if rec.get('display') else '') + rec['status'])
    if verbose and row['key'] != row.get('slug', row['name']):
        parts.append(row['key'])
    return plain(' · '.join(parts))


def show(console, items, words, full, errors):
    selected = select(items, words, full or console.json_output)
    counts = dict(Counter(row['group'] for row in items))
    if console.json_output:
        console.say(json.dumps(dict(items=selected, counts=counts, errors=errors), indent=2), force=True)
    elif not console.render('inventory', selected, counts, errors, bool(words)):
        for group in GROUPS:
            rows = [r for r in selected if r['group'] == group]
            if rows:
                console.say(f'{group} · {len(rows)}')
                for row in rows:
                    fields = [row['name'], row['value'], row.get('slug'), detail(row, console.verbose)]
                    console.say('  ' + '  ·  '.join(plain(v) for v in fields if v))
        if not selected:
            console.say('No matching items.')
        for key, problem in errors.items():
            console.line(f'! {key} · {problem}')
    return int(bool(errors))
