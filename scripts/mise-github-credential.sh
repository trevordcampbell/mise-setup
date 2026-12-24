#!/bin/sh
# Called privately by Mise. No shell exports, file writes or interactive prompts.
set -eu
[ "${MISE_CREDENTIAL_HOST:-}" = github.com ] || exit 0
# Avoid recursive calls through a Mise shim, and never select a project-local gh.
base="$HOME/.local/share/mise/installs/gh/latest"
for cli in "$base"/bin/gh "$base"/gh_*_macOS_arm64/bin/gh; do
    [ -x "$cli" ] || continue
    GH_PROMPT_DISABLED=1 "$cli" auth token --hostname github.com 2>/dev/null || :
    exit 0
done
# Before gh is installed or authenticated, public requests work anonymously.
exit 0
