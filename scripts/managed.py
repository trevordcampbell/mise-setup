"""One set of names for list, completion, previews and scoped upgrades."""
from dataclasses import dataclass
from difflib import get_close_matches
from pathlib import Path
import re
import tomllib

if __package__:
    from . import maintenance_support
    from .report_formatting import label
else:
    import maintenance_support
    from report_formatting import label


@dataclass(frozen=True)
class Target:
    key: str
    group: str
    slug: str
    aliases: tuple = ()

    @property
    def name(self):
        return self.key[5:] if self.key.startswith('brew:') else label(self.key)

    def names(self):
        return {self.slug, self.name, self.key, *self.aliases}


# The CLI owns the unqualified name when both forms are installed.
FRIENDLY = {
    'brew-cask:grok-build-app': ('grok-build', 'grok', 'grok-build-app'),
    'brew-cask:t3-code@nightly': ('t3-code-nightly', 't3', 't3-code', 't3-code@nightly'),
    'brew-cask:claude': ('claude-desktop', 'claude-app'),
    'brew-cask:antigravity': ('antigravity-desktop', 'antigravity-app'),
    'brew-cask:visual-studio-code': ('visual-studio-code', 'vscode', 'code'),
    'brew-cask:github': ('github-desktop', 'github'),
    'brew-cask:google-chrome': ('google-chrome', 'chrome'),
    'cargo:zpl_toolchain_cli': ('zpl', 'zpl-toolchain-cli'),
    'github:skw398/scap': ('scap',),
    'agy': ('agy', 'antigravity-cli'),
    'claude': ('claude', 'claude-cli', 'claude-code'),
}


def catalog(manifest):
    targets = []

    def add(key, group):
        token = key.split(':', 1)[-1].rsplit('/', 1)[-1]
        slug, *aliases = FRIENDLY.get(key, (token,))
        targets.append(Target(key, group, slug, tuple(aliases)))

    add('mise', 'Managers')
    if 'rust' in manifest.get('tools', {}):
        add('rustup', 'Managers')
    for key in manifest.get('tools', {}):
        add(key, 'Tools')
    for key in manifest.get('bootstrap', {}).get('packages', {}):
        if key.startswith('brew-cask:'):
            add(key, 'Fonts' if key.startswith('brew-cask:font-') else 'Apps')
        elif key.startswith('brew:'):
            add(key, 'Native')
    for key, flag in [('marktext', 'marktext_artifact'), ('pymol', 'pymol_native'), ('backplane', 'backplane_native')]:
        if manifest.get('vars', {}).get(flag):
            add(key, 'Apps')
    return targets


def normalized(word):
    return re.sub(r'[\s_.-]+', '-', word.strip().casefold())


def resolve(targets, words):
    result = []
    for word in words:
        query = normalized(word)
        if not query or query.startswith('-') or not re.fullmatch(r'[a-z0-9:/@+-]+', query):
            raise ValueError('Expected a managed name. Try mise run maintenance:list')
        matches = [t for t in targets if query in {normalized(v) for v in t.names()}]
        if not matches and len(query) >= 2:
            matches = [t for t in targets if any(normalized(v).startswith(query) for v in t.names())]
        if len(matches) > 1:
            raise ValueError(f'Ambiguous name {query}. Choose ' + ', '.join(sorted(t.slug for t in matches)))
        if not matches:
            close = get_close_matches(query, [t.slug for t in targets], n=3)
            suggestion = 'Try ' + ', '.join(close) if close else 'Try mise run maintenance:list'
            raise ValueError(f'Unknown target {query}. {suggestion}')
        if matches[0] not in result:
            result.append(matches[0])
    return result


if __name__ == '__main__':
    home = Path.home()
    config = tomllib.loads((home / '.config/mise/config.toml').read_text())
    choices = catalog(maintenance_support.selected_manifest(home, config))
    for name in sorted({v for t in choices for v in (t.slug, *t.aliases)}):
        print(name)
