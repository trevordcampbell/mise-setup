# A bare non-login Bash may not inherit the Mise native package prefix.
if [[ $- == *i* ]]; then
  if ! command -v fzf >/dev/null && [[ -x /opt/homebrew/bin/fzf ]]; then
    export PATH="/opt/homebrew/bin:$PATH"
  fi
  if command -v fzf >/dev/null; then
    eval "$(fzf --bash)"
  fi
fi
