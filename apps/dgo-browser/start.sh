#!/bin/sh
# start.sh — the app's two folders are the DGO's own (data/dgo-browser/…), and on a new DGO docker makes them root's:
# they are handed to the browser's user once, and then root is left for good, with every capability.
for d in /profile /data; do [ "$(stat -c %u "$d")" = 1000 ] || chown -R 1000:1000 "$d"; done
exec setpriv --reuid 1000 --regid 1000 --clear-groups --bounding-set=-all --no-new-privs node server.mjs
