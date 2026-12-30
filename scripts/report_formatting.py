"""Format labels, step results and version changes for the terminal."""
import re


def label(name):
    labels = {
        'terminal': 'Terminal interface',
        'package-previews': 'Package cleanup preview', 'cleanup': 'Weekly cleanup',
        'mise': 'Mise', 'tools': 'Global tools', 'rustup': 'Rustup',
        'shell-repositories': 'Configuration and shell repositories',
        'shell-doctor': 'Shell startup', 'bootstrap-drift': 'Configuration', 'cache': 'Mise cache',
        'shell-completions': 'Shell completions', 'variable-fonts': 'Variable fonts and dotfiles',
        'marktext': 'MarkText', 'pymol': 'PyMOL', 'backplane': 'Backplane', 'brew': 'Native packages', 'setup': 'Declared setup',
        'visual-studio-code': 'Visual Studio Code', 'google-chrome': 'Google Chrome',
        'github': 'GitHub Desktop', 'iterm2': 'iTerm2', '7zip': '7-Zip', 'orbstack': 'OrbStack',
        'chatgpt': 'ChatGPT', 'codexbar': 'CodexBar', 'daisydisk': 'DaisyDisk',
        'devutils': 'DevUtils', 'macs-fan-control': 'Macs Fan Control',
        'font-poppins': 'Poppins fonts', 'node': 'Node.js', 'python': 'Python',
        'gh': 'GitHub CLI', 'cargo:zpl_toolchain_cli': 'ZPL toolchain',
        'brew-cask:claude': 'Claude Desktop', 'claude': 'Claude Code', 'audit': 'Security audit', 'dependency-audit': 'Tool dependencies', 'osv-scanner': 'OSV-Scanner',
        'brew-cask:antigravity': 'Antigravity Desktop', 'agy': 'Antigravity CLI',
        'brew-cask:grok-build-app': 'Grok Build',
        'brew-cask:t3-code@nightly': 'T3 Code Nightly',
        'github:skw398/scap': 'Scap', 'uv': 'uv', 'pnpm': 'pnpm',
    }
    short = name.split('/')[-1] if name.startswith('brew-cask:') and '/' in name else name.removeprefix('brew-cask:').removeprefix('brew:')
    return labels.get(name) or labels.get(short, short.replace('-', ' ').title())


def format_change(change, *, planned=False):
    name, kind = change['name'], change['kind']
    if kind == 'repair':
        return f'{name}: restored from uv.lock'
    if kind == 'launcher':
        return f'{name}: restored launcher'
    if name == '.oh-my-zsh':
        name = 'Oh My Zsh'
    old, new = change.get('before'), change.get('after')
    if kind == 'availability' and planned:
        return f'{name}: update available for {old}'
    if kind in ('font', 'content') and planned:
        return f'{name}: update available'
    if kind in ('font', 'content'):
        return f'{name}: {"removed" if new is None else "installed" if old is None else "content updated"}'
    if kind == 'revision':
        old, new = old[:8] if old else None, new[:8] if new else None
    def short(value):
        if value is None:
            return value
        return re.sub(r'\(build ([0-9a-f]{12,})\)', lambda m: '(build ' + (m[1][:8] if not m[1].isdigit() else m[1]) + ')', value)
    old, new = short(old), short(new)
    if old is None:
        return f'{name}: not installed → {new}' if planned else f'{name}: installed {new}'
    if new is None:
        return f'{name}: removed {old}'
    return f'{name}: {old} → {new}'


def failure_detail(result):
    message = result.get('error', 'Failed')
    # Older saved reports contain the full curl argv, including the temporary path.
    if message.startswith("Command '['/usr/bin/curl', "):
        timeout = re.search(r"timed out after ([0-9.]+) seconds$", message)
        if timeout:
            return f'Download timed out after {timeout[1]}s. Retry maintenance.'
    return message


def outcome(result):
    state = result['state']
    if state in ('failed', 'interrupted'):
        return '✗', failure_detail(result), '31'
    if state == 'blocked':
        return '↷', result['detail'], '33'
    if state == 'warning':
        return '!', result['detail'], '33'
    if state in ('healthy', 'success', 'checked') and result.get('detail'):
        return '✓', result['detail'], '32'
    if 'match_count' in result:
        return '·', plural(result['match_count'], 'dependency match', 'dependency matches'), '33' if result['match_count'] else '32'
    if state in ('clear', 'advisories'):
        count = len(result['vulnerabilities'])
        retained = len(result.get('inactive_vulnerabilities', []))
        if retained:
            active = plural(count, 'active advisory', 'active advisories')
            return '!', active + ' · ' + plural(retained, 'inactive match', 'inactive matches'), '33'
        return ('!', plural(count, 'advisory', 'advisories'), '33') if count else ('✓', 'No known advisories for checked tools', '32')
    if state == 'self-updating':
        return '·', 'Uses its own updater while open', '2'
    if state == 'deferred-running-app':
        return '↷', 'Deferred — app is running', '33'
    if state == 'deferred-authorization':
        return '↷', 'Administrator approval needed', '33'
    if result.get('changes'):
        return '✓', '; '.join(format_change(c) for c in result['changes']), '32'
    if result.get('plans'):
        return '↑', '; '.join(format_change(c, planned=True) for c in result['plans']), '33'
    if state == 'availability-unknown':
        return '!', 'Update availability unverified', '33'
    if result.get('plan_issues'):
        return '!', 'Update preview incomplete', '33'
    if result.get('observation_errors'):
        return '!', 'Completed; change verification unavailable', '33'
    if state == 'updated':
        return '✓', 'Mise reported a native upgrade', '32'
    if state == 'update-available':
        return '↑', f"Update available: {result.get('installed', '?')} → {result.get('available', '?')}", '33'
    vendor = result.get('vendor_check', {})
    if vendor.get('state') in ('current', 'newer'):
        channel = vendor.get('release', {}).get('channel', 'stable')
        status = 'Current' if vendor['state'] == 'current' else f'Newer than {channel}'
        return '✓', f"{status} ({vendor['installed']})", '32'
    return '✓', 'Unchanged' if result.get('before') is not None else 'Check completed', '32'


def plural(count, singular, multiple=None):
    return f'{count} {singular if count == 1 else multiple or singular + "s"}'


def changed_rows(changes):
    rows, families = [], {}
    for change in changes:
        if change['kind'] != 'font':
            rows.append(format_change(change))
            continue
        family = next((name for prefix, name in [('Poppins', 'Poppins'), ('OpenSans', 'Open Sans'),
                      ('Rubik', 'Rubik'), ('SpaceGrotesk', 'Space Grotesk')] if change['name'].startswith(prefix)), change['name'])
        families.setdefault(family, []).append(change.get('action', 'updated'))
    for name, actions in families.items():
        verb = actions[0] if len(set(actions)) == 1 else 'changed'
        rows.append(f"{name}: {plural(len(actions), 'font file')} {verb}")
    return rows


def plain(text):
    # Prevent terminal controls in upstream diagnostics from affecting the layout.
    text = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', str(text))
    return ' '.join(''.join(c if c.isprintable() else ' ' for c in text).split())
