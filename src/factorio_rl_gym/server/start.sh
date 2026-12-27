#!/bin/sh
# Runs inside the container. /rl-gym is this directory, mounted read-only.
set -eu
factorio="/opt/factorio/bin/x64/factorio --config /rl-gym/config.ini"
work=/tmp/rl-gym
mkdir -p "$work/mods"
cp /rl-gym/mod-list.json "$work/mods/"
cp -r /rl-gym/mod "$work/mods/factorio-rl-gym"
exec $factorio --mod-directory "$work/mods" --start-server-load-scenario base/freeplay \
  --map-gen-settings /rl-gym/map-gen-settings.json --map-gen-seed 0 \
  --server-settings /rl-gym/server-settings.json \
  --rcon-bind 0.0.0.0:27015 --rcon-password "$RCON_PASSWORD"
