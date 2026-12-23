# Shared by login shells and interactive terminals started directly by an editor.
typeset -U path fpath
path=("$HOME/.local/bin" /opt/homebrew/bin /opt/homebrew/sbin /usr/local/bin $path)
fpath=("${XDG_DATA_HOME:-$HOME/.local/share}/zsh/site-functions" /opt/homebrew/share/zsh/site-functions $fpath)
export MANPATH="/opt/homebrew/share/man:${MANPATH:-}"
export INFOPATH="/opt/homebrew/share/info:${INFOPATH:-}"

# OrbStack supplies Docker, kubectl and orb completions.
if [[ -r "$HOME/.orbstack/shell/init.zsh" ]]; then
  source "$HOME/.orbstack/shell/init.zsh"
fi
