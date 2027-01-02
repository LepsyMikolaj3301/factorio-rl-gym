#!/bin/sh
# Runs inside the container. /rl-gym is this directory and /rl-gym-mods, if it exists, is the
# user's folder of mods. Both are mounted read-only.
# With the argument "owned", the server ends as soon as its standard input does.
set -eu
factorio="/opt/factorio/bin/x64/factorio --config /rl-gym/config.ini"
work=/tmp/rl-gym
owned=${1:-}
[ "$owned" = owned ] || exec 2>&1 # `docker logs` keeps the two apart, and Python reads only stdout
rm -rf "$work/mods" # left over if the container was restarted
mkdir -p "$work/mods"
cp /rl-gym/mod-list.json "$work/mods/"
cp -r /rl-gym/mod "$work/mods/factorio-rl-gym"
if [ -d /rl-gym-mods ]; then
  # Factorio skips mods and info.json files it cannot read, and links that lead outside the mount.
  bad=$(find -L /rl-gym-mods -maxdepth 2 \( ! -readable -o -type l \))
  [ -z "$bad" ] || { echo "cannot read $bad" >&2; exit 1; }
  find /rl-gym-mods -mindepth 1 -maxdepth 1 ! -name mod-list.json -exec ln -s -t "$work/mods" {} +
  # Factorio enables mods that are not listed. For listed ones the user's list wins over ours,
  # except that it cannot switch off our own mod.
  if [ -e /rl-gym-mods/mod-list.json ]; then
    jq -s '{mods: [INDEX(.[].mods[], {name: "factorio-rl-gym", enabled: true}; .name)[]]}' \
      /rl-gym/mod-list.json /rl-gym-mods/mod-list.json >"$work/mods/mod-list.json"
  fi
fi
set -- $factorio --mod-directory "$work/mods" --start-server-load-scenario base/freeplay \
  --map-gen-seed 0 \
  --server-settings /rl-gym/server-settings.json \
  --rcon-bind 0.0.0.0:27015 --rcon-password "$RCON_PASSWORD"
[ "$owned" = owned ] || exec "$@"

echo started # the container has its name and port; all other output goes to stderr
exec 3<&0 # sh gives background jobs an empty standard input, so keep the real one
"$@" </dev/null 3<&- >&2 &
game=$!
{ cat <&3 >/dev/null; kill -9 "$game"; } &
wait "$game"
