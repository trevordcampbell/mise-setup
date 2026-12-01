#!/bin/sh
# Mise invokes this as the user, after downloading and verifying Zoom's pkg.
set -eu
idle() {
    # Include meetings hosted from another copy or another logged-in account.
    for pattern in '^/(.*/)?zoom\.us\.app/Contents/' '^(.*/)?(zoom\.us|CptHost)([[:space:]]|$)'; do
        if /usr/bin/pgrep -f "$pattern" >/dev/null; then
            echo "Zoom is open. Installation deferred." >&2
            return 75
        else
            rc=$?
            [ "$rc" -eq 1 ] || return "$rc"
        fi
    done
}
idle
if [ "$#" -eq 1 ] && [ "$1" = --check-idle ]; then exit 0; fi
[ "$#" -eq 5 ] && [ "$1" = installer ] && [ "$2" = -pkg ] && [ "$4" = -target ] && [ "$5" = / ] || exit 64
case "$3" in /*/zoomusInstallerFull.pkg) ;; *) exit 64 ;; esac
if [ "${MISE_ZOOM_INTERACTIVE:-0}" = 1 ]; then
    /usr/bin/sudo -v
else
    /usr/bin/sudo -n -v
fi
idle
exec /usr/bin/sudo -n /usr/sbin/installer -pkg "$3" -target /
