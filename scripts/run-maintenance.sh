#!/bin/sh
# Forward flags parsed by Mise across the nested mise exec boundary.
set -eu
if [ "${1:-}" = --names ]; then
    # Completion must not start maintenance or install anything.
    exec "$HOME/.local/share/mise/installs/python/latest/bin/python" -EsB "$HOME/.config/mise/scripts/managed.py"
fi
if [ "${usage_verbose:-false}" = true ]; then set -- "$@" --verbose; fi
if [ "${usage_json:-false}" = true ]; then set -- "$@" --json; fi
if [ -n "${usage_source+x}" ]; then set -- "$@" "--source=$usage_source"; fi
if [ -n "${usage_run+x}" ]; then set -- "$@" "--run=$usage_run"; fi
if [ -n "${usage_tool+x}" ]; then set -- "$@" "--tool=$usage_tool"; fi
if [ -n "${usage_limit+x}" ]; then set -- "$@" "--limit=$usage_limit"; fi
if [ -n "${usage_review+x}" ]; then set -- "$@" "--review=$usage_review"; fi
if [ -n "${usage_assessment+x}" ]; then set -- "$@" "--assessment=$usage_assessment"; fi
if [ -n "${usage_reason+x}" ]; then set -- "$@" "--reason=$usage_reason"; fi
if [ "${usage_apply:-false}" = true ]; then set -- "$@" --apply; fi
if [ "${usage_fast:-false}" = true ]; then set -- "$@" --fast; fi
if [ "${usage_all:-false}" = true ]; then set -- "$@" --all; fi
if [ "${usage_interactive:-false}" = true ]; then set -- "$@" --interactive; fi
if [ "${usage_early:-false}" = true ]; then set -- "$@" --early; fi
# Usage exports a shell-quoted vector. Decode once with shlex, never eval.
if [ -n "${usage_targets:-}" ]; then set -- "$@" "--targets=$usage_targets"; fi
case "${1:-}" in
  --list|--check|--status|--inspect|--health|--history|--dependencies|--storage)
    export MISE_AUTO_INSTALL=0 ;;
  --security|--cleanup)
    if [ "${usage_apply:-false}" != true ]; then export MISE_AUTO_INSTALL=0; fi ;;
esac
exec "$HOME/.local/bin/mise" -C "$HOME" exec -- python "$HOME/.config/mise/scripts/maintenance.py" "$@"
