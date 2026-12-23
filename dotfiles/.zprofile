# Make the shims available to non-interactive login shells too.
source "${${(%):-%x}:A:h}/paths.zsh"
eval "$("$HOME/.local/bin/mise" activate zsh --shims)"
