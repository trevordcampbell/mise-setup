#!/bin/sh
# Invoked only after verification in a clean, trusted checkout. Never force-push.
set -eu
tested=${1:?Expected the verified commit SHA}
test "$(git rev-parse HEAD)" = "$tested" || { echo "Unexpected checkout" >&2; exit 1; }
test -z "$(git status --porcelain)" || { echo "Checkout has local changes" >&2; exit 1; }
main=$(git ls-remote --exit-code origin refs/heads/main)
test "${main%%[[:space:]]*}" = "$tested" || { echo "Superseded by a newer main revision" >&2; exit 1; }
# A stale or divergent push cannot move either reference.
git push --atomic origin "$tested:refs/heads/verified" "$tested:refs/tags/verified-$tested"
