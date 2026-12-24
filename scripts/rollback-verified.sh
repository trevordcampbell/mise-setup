#!/bin/sh
# Prepare a new candidate with a previously tested tree. Never modify the live checkout.
set -eu
target=${1:?Expected a verified commit SHA}
case "$target" in *[!0-9a-f]*|'') exit 2 ;; esac
test "${#target}" = 40
test "$(git branch --show-current)" = main
test -z "$(git status --porcelain)"
tag="refs/tags/verified-$target"
git fetch --no-tags origin "$tag:$tag"
test "$(git rev-parse --verify "$tag^{commit}")" = "$target"
git merge-base --is-ancestor "$target" HEAD
prepare_rollback() {
    git restore --source="$target" --staged --worktree -- .
    test "$(git write-tree)" = "$(git rev-parse "$target^{tree}")"
    git commit -m "Restore verified bootstrap tree $target"
    echo "Candidate prepared locally. Review it and push main for verification."
}
prepare_rollback
