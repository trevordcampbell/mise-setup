"""Validate restore prerequisites without reading or changing a host setup."""
import json
from pathlib import Path
import tomllib
from verification import LINUX

root = Path(__file__).resolve().parents[1]
config = tomllib.loads((root / 'config.toml').read_text())
assert config['settings']['task']['run_auto_install'] is False
minimum = config['min_version']
assert minimum and LINUX[0]['mise'] == minimum, 'Minimum Mise release differs from the CI matrix'
assert f'Use Mise {minimum} or later.' in (root/'README.md').read_text(), 'Document the supported Mise minimum'
# Every tracked shell link must resolve within this repository on a new Mac.
for name, entry in config['dotfiles'].items():
    prefix = '~/.config/mise/'
    source = entry['source']
    if source.startswith(prefix):
        path = root / source.removeprefix(prefix)
        assert path.is_file(), f'Missing bootstrap source for {name}: {path}'
        assert path.resolve().is_relative_to(root), f'Source escapes checkout: {name}'
# Only the public repo URL belongs in the shared editor fragment.
editors = {key: item for key, item in config['dotfiles'].items() if item.get('merge')}
assert set(editors) == {f'~/Library/Application Support/{name}/User/settings.json/devcontainers'
                        for name in ('Code', 'Cursor')}
assert all(item['format'] == 'jsonc' and item['source'] == '~/.config/mise/dotfiles/devcontainers.json'
           for item in editors.values())
assert json.loads((root / 'dotfiles/devcontainers.json').read_text()) == {
    'dotfiles.repository': 'https://github.com/trevordcampbell/dotfiles-devcontainer'}
assert config['settings']['tool_update']['self_update_first']
assert config['settings']['download_cache_max_size'] == '512MiB'
assert config['settings']['minimum_release_age'] == '24h'
assert config['vars']['host_maintenance']
assert config['settings']['prune']['exclude'] == ['rust']
assert config['bootstrap']['macos']['command_line_tools']
assert config['bootstrap']['repos']['~/.config/mise']['ref'] == 'verified'
assert config['settings']['github']['oauth_export_env'] == ''
assert (root/'scripts/mise-github-credential.sh').is_file()
assert config['tools']['node'] == config['tools']['python'] == 'latest'
assert 'sbom' in config['tasks']['maintenance:sbom']['run']
for mode in ('security', 'storage', 'cleanup'):
    assert '--' + mode in config['tasks']['maintenance:' + mode]['run']
assert '--fast' in config['tasks']['maintenance:update']['usage']
for helper in ('maintenance_support', 'inventory_cache', 'host_cleanup'):
    assert (root / 'scripts' / (helper + '.py')).is_file()
assert config['settings']['cache_prune_age'] == '14d'
assert '--scheduled' in config['bootstrap']['macos']['launchd']['agents']['mise-maintenance']['args']
assert 'macos-app:marktext' not in config['bootstrap']['packages'], 'MarkText must use the release resolver'
assert config['vars']['marktext_artifact'] == 'MarkText.app'
hooks = config['bootstrap']['hooks']
assert '--marktext' in hooks['final'], 'Fresh restore must resolve MarkText'
assert config['vars']['pymol_native'] and '--pymol' in hooks['final'], 'Fresh restore must resolve native PyMOL'
assert config['vars']['backplane_native'] and '--backplane' in hooks['final']
assert 'node' in config['tools'] and (root / 'scripts/backplane_release.py').is_file()
assert 'shell:completions' in hooks['final']
assert 'shell:doctor' in config['tasks']
assert (root / 'dotfiles/paths.zsh').is_file()
assert (root / 'scripts/shell_doctor.py').is_file()
assert 'github:credentials' in hooks['post-tools']
assert 'fonts:sync' in hooks['post-tools']
assert 'setup:terminal' in hooks['post-tools']
assert '--inspect' in config['tasks']['maintenance:inspect']['run']
assert 'terminal_runtime.py' in config['tasks']['setup:terminal']['run']
assert {'rich', 'textual'} <= {pkg['name'] for pkg in tomllib.loads((root / 'scripts/ui/uv.lock').read_text())['package']}
assert config['dotfiles']['~/Library/Fonts/*.ttf']['requires_tools']
assert config['bootstrap']['services']['mise-tool-update']['requires_tools']
assert config['tools']['arbitre'] == 'latest'
assert config['tools']['worktrunk'] == 'latest'
assert '--plan' in config['tasks']['setup:verify']['usage']
assert '--sync' in config['tasks']['setup:publish']['usage']
assert (root / 'scripts/publish_setup.py').is_file()
assert 'experimental' not in config['settings']
assert tomllib.loads((root / 'config.shellgen.toml').read_text())['completions']['codex']['shells'] == ['zsh']
assert 'install' in hooks['pre-packages'], 'Tools must precede fresh-machine font hooks'
print('Bootstrap sources, scheduled origin, and fresh MarkText resolver verified.')
