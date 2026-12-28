# Keep startup quiet and leave instant-prompt diagnostics enabled.
if [[ -r "${XDG_CACHE_HOME:-$HOME/.cache}/p10k-instant-prompt-${(%):-%n}.zsh" ]]; then
  source "${XDG_CACHE_HOME:-$HOME/.cache}/p10k-instant-prompt-${(%):-%n}.zsh"
fi
[[ -o login ]] || source "${${(%):-%x}:A:h}/paths.zsh"

export ZSH="$HOME/.oh-my-zsh"
ZSH_THEME=powerlevel10k/powerlevel10k
plugins=(marktext)
if (( $+commands[fzf] )); then
  plugins+=(zsh-interactive-cd)
fi
plugins+=(zsh-autosuggestions zsh-syntax-highlighting)
zstyle ':omz:update' mode disabled  # Mise maintenance owns the checkouts.
source "$ZSH/oh-my-zsh.sh"
[[ ! -r ~/.p10k.zsh ]] || source ~/.p10k.zsh

# fzf wraps zsh-interactive-cd's Tab widget.
if (( $+commands[fzf] )); then
  source <(fzf --zsh)
fi
eval "$("$HOME/.local/bin/mise" activate zsh)"

# Worktrunk needs the parent shell to change directories. Load after compinit and Mise.
if [[ $commands[wt] == "${MISE_DATA_DIR:-$HOME/.local/share/mise}"/installs/worktrunk/* ]]; then
  eval "$(command wt config shell init zsh)"
fi

# Keep the same shortcuts with either eza or the system ls.
if (( $+commands[eza] )); then
  alias ls='eza --icons=auto --classify=auto --group-directories-first --time-style=long-iso --group --git'
  alias l='ls --git-ignore'
  alias ll='ls --header --long'
  alias lt='ls --tree'
else
  alias l='ls'
  alias ll='ls -lh'
  alias lt='ls -R'
fi
alias la='ls -a'
alias lla='ll -a'
alias lta='lt -a'

alias dotfiles='git -C "$HOME/.config/mise"'
[[ ! -r "$HOME/.config/zsh/local.zsh" ]] || source "$HOME/.config/zsh/local.zsh"
