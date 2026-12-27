#!/bin/sh
# Runs inside the container. /rl-gym is this directory, mounted read-only.
# With the argument "owned", the server ends as soon as its standard input does.
set -eu
factorio="/opt/factorio/bin/x64/factorio --config /rl-gym/config.ini"
work=/tmp/rl-gym
mkdir -p "$work/mods"
cp /rl-gym/mod-list.json "$work/mods/"
cp -r /rl-gym/mod "$work/mods/factorio-rl-gym"
owned=${1:-}
set -- $factorio --mod-directory "$work/mods" --start-server-load-scenario base/freeplay \
  --map-gen-settings /rl-gym/map-gen-settings.json --map-gen-seed 0 \
  --server-settings /rl-gym/server-settings.json \
  --rcon-bind 0.0.0.0:27015 --rcon-password "$RCON_PASSWORD"
[ "$owned" = owned ] || exec "$@"

echo started # the container has its name and port; all other output goes to stderr
exec 3<&0 # sh gives background jobs an empty standard input, so keep the real one
"$@" </dev/null 3<&- >&2 &
game=$!
{ cat <&3 >/dev/null; kill -9 "$game"; } &
wait "$game"
