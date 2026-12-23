"""Validate restore prerequisites without reading or changing a host setup."""
from pathlib import Path
import tomllib

root = Path(__file__).resolve().parents[1]
config = tomllib.loads((root / 'config.toml').read_text())
# Every tracked shell link must resolve within this repository on a new Mac.
for name, entry in config['dotfiles'].items():
    prefix = '~/.config/mise/'
    source = entry['source']
    if source.startswith(prefix):
        path = root / source.removeprefix(prefix)
        assert path.is_file(), f'Missing bootstrap source for {name}: {path}'
        assert path.resolve().is_relative_to(root), f'Source escapes checkout: {name}'
assert '--scheduled' in config['bootstrap']['macos']['launchd']['agents']['mise-maintenance']['args']
assert 'macos-app:marktext' not in config['bootstrap']['packages'], 'MarkText must use the release resolver'
assert config['vars']['marktext_artifact'] == 'MarkText.app'
hooks = config['bootstrap']['hooks']
assert '--marktext' in hooks['final'], 'Fresh restore must resolve MarkText'
assert config['vars']['pymol_native'] and '--pymol' in hooks['final'], 'Fresh restore must resolve native PyMOL'
assert 'shell:completions' in hooks['final']
assert 'shell:doctor' in config['tasks']
assert (root / 'dotfiles/paths.zsh').is_file()
assert (root / 'scripts/shell_doctor.py').is_file()
assert 'github:credentials' in hooks['post-tools']
assert 'fonts:sync' in hooks['pre-dotfiles']
assert 'install' in hooks['pre-packages'], 'Tools must precede fresh-machine font hooks'
print('Bootstrap sources, scheduled origin, and fresh MarkText resolver verified.')
