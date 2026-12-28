#!/bin/bash
# Run the full terminal doctor with real plugins in a disposable home.
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
mise=$(command -v mise)
python=$(command -v python3)
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
export HOME="$scratch/home"
unset XDG_CONFIG_HOME XDG_DATA_HOME XDG_CACHE_HOME XDG_STATE_HOME MISE_DATA_DIR MISE_CONFIG_DIR MISE_GLOBAL_CONFIG_FILE MISE_CACHE_DIR MISE_STATE_DIR
mkdir -p "$HOME/.local/bin" "$HOME/.config/mise"
cd "$HOME"
ln -s "$mise" .local/bin/mise
for name in .zprofile .zshrc .p10k.zsh .bashrc; do
  ln -s "$repo/dotfiles/$name" "$name"
done

case "${1:-}" in
  --upstream) upstream=true ;;
  '') upstream=false ;;
  *) echo 'Expected --upstream or no flag' >&2; exit 2 ;;
esac
checkout() {
  local ref="$3"
  if "$upstream"; then ref=refs/heads/master; fi
  git init -q "$1"
  git -C "$1" fetch -q --depth=1 "https://github.com/$2.git" "$ref"
  git -C "$1" checkout -q --detach FETCH_HEAD
  git -C "$1" rev-parse HEAD
}
checkout .oh-my-zsh ohmyzsh/ohmyzsh aa66aabd6b64e90c66d9e177bcd0d8e01c0201a5
checkout .oh-my-zsh/custom/themes/powerlevel10k romkatv/powerlevel10k 00919c410b0b831044202028b0d77caa1a3a2f5a
checkout .oh-my-zsh/custom/plugins/zsh-autosuggestions zsh-users/zsh-autosuggestions 85919cd1ffa7d2d5412f6d3fe437ebdbeeec4fc5
checkout .oh-my-zsh/custom/plugins/zsh-syntax-highlighting zsh-users/zsh-syntax-highlighting 018091c7374aaa1ff5dd352e9c180fbe3dcdab28

# Keep CI independent of the Mac casks and the full desktop manifest.
printf '%s\n' '[tools]' 'python = "3.13"' 'node = "22"' 'fzf = "0.76.0"' 'eza = "0.23.5"' 'worktrunk = "0.85.1"' > .config/mise/config.toml
env -i HOME="$HOME" PATH="/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin" \
  GITHUB_TOKEN="${GITHUB_TOKEN:-}" "$mise" install -y
for tool in fzf eza; do
  ln -s "$(env -i HOME="$HOME" PATH=/usr/bin:/bin "$mise" which "$tool")" ".local/bin/$tool"
done
dir=.local/share/zsh/site-functions
mkdir -p "$dir"
"$mise" completion zsh > "$dir/_mise"
# Minimal completion registrations stand in for apps absent from the runner.
for tool in codex docker orb eza; do
  printf '#compdef %s\n' "$tool" > "$dir/_$tool"
done
"$python" "$repo/scripts/shell_doctor.py"

# Verify that wt changes the parent shell's directory, including paths with spaces.
git init -q -b main project
git -C project -c user.name=Test -c user.email=test@localhost commit -qm initial --allow-empty
git -C project worktree add -qb feature "../linked checkout"
"$python" - "$repo/scripts" <<'PY'
from pathlib import Path
import sys
sys.path.insert(0, sys.argv[1])
from shell_doctor import READY, terminal

terminal(Path.home(), '-lic', r"""
cd "$HOME/project" || exit 1
wt switch feature >/dev/null 2>&1 && [[ . -ef "$HOME/linked checkout" ]] || exit 1
wt switch main >/dev/null 2>&1 && [[ . -ef "$HOME/project" ]] || exit 1
""" + READY)
print('Worktrunk switched to the linked checkout and back.')
PY
