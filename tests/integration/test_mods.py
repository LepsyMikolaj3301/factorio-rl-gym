"""Servers load a user's folder of Factorio mods. The mods here are written by the tests."""

import json
import re
import shutil
from pathlib import Path
from typing import Any

import gymnasium
import numpy as np
import pytest

from factorio_rl_gym import Task, start_envs
from factorio_rl_gym.game import Game, Insert, Place, Scene, View
from factorio_rl_gym.servers import (
    ServerError,
    _docker,
    _wait_until_ready,
    start_owned_servers,
    start_servers,
    stop_owned_servers,
    stop_servers,
)

pytestmark = pytest.mark.live

BOX = """
if mods["space-age"] then error("Space Age is on") end
if settings.startup["with-box"].value then
  local box = table.deepcopy(data.raw.container["wooden-chest"])
  local item = table.deepcopy(data.raw.item["wooden-chest"])
  box.name, item.name, item.place_result = "test-box", "test-box", "test-box"
  data:extend({ box, item })
end
"""
BOX_SETTING = """data:extend({{
  type = "bool-setting", name = "with-box", setting_type = "startup", default_value = false
}})"""
#: What Factorio 2.0.73 writes for this setting, but with the value true.
SETTINGS_FILE = (
    b"\x02\x00\x00\x00\x49\x00\x01\x00\x00\x05\x00\x03\x00\x00\x00"
    b"\x00\x07startup\x05\x00\x01\x00\x00\x00"
    b"\x00\x08with-box\x05\x00\x01\x00\x00\x00\x00\x05value\x01\x00\x01"
    b"\x00\x0eruntime-global\x05\x00\x00\x00\x00\x00"
    b"\x00\x10runtime-per-user\x05\x00\x00\x00\x00\x00"
)
GEM = """
local gem = table.deepcopy(data.raw.item["coal"])
gem.name = "test-gem"
data:extend({ gem })
"""


def write_mod(folder, name, **files):
    mod = folder / name
    mod.mkdir(parents=True)
    info = {"name": name, "version": "1.0.0", "title": name, "author": "test"}
    (mod / "info.json").write_text(json.dumps({**info, "factorio_version": "2.0"}))
    for file, lua in files.items():
        (mod / f"{file}.lua").write_text(lua)
    return mod


class FillBox(Task[Any, Any]):
    """Put an item of one mod into a box of another."""

    view = View(map=["test-box"])
    observation_space = gymnasium.spaces.Box(0, 1, (2,), np.int64)
    action_space = gymnasium.spaces.Discrete(2)

    def scene(self, rng):
        return Scene(size=4, inventory={"test-box": 1, "test-gem": 1})

    def observe(self, state):
        gems = sum(entity.items.get("test-gem", 0) for entity in state.entities)
        return np.array([state.map[2, 1], gems])

    def decode(self, choice):
        return [Place("test-box", 1, 2), Insert("test-gem", 1, 1, 2)][choice]

    def reward(self, before, after, rejected):
        return 0.0


def test_the_readme_example_plays_with_a_folder_of_mods(tmp_path, monkeypatch):
    folder = tmp_path / "my mods, v1:2"
    counter = "script.on_event(defines.events.on_tick, function() storage.ticks = game.tick end)"
    write_mod(folder, "box", settings=BOX_SETTING, data=BOX, control=counter)
    (folder / "mod-settings.dat").write_bytes(SETTINGS_FILE)
    write_mod(folder, "gem", data=GEM)
    shutil.make_archive(str(folder / "gem_1.0.0"), "zip", folder, "gem")
    shutil.rmtree(folder / "gem")
    write_mod(folder, "switched-off", data="error('this mod is disabled')")
    disabled = [
        {"name": name, "enabled": False}
        for name in ("switched-off", "factorio-rl-gym")  # the second is ours and stays on
    ]
    (folder / "mod-list.json").write_text(json.dumps({"mods": disabled}))

    monkeypatch.chdir(tmp_path)
    Path("my-mods").symlink_to(folder)
    readme = (Path(__file__).parents[2] / "README.md").read_text()
    [example] = re.findall(r"```python\n(envs = start_envs\(.*?mods=.*?)```", readme, re.S)
    namespace: dict[str, Any] = {"start_envs": start_envs, "MyTask": FillBox}
    exec(example, namespace)
    envs = namespace["envs"]
    envs.reset()
    for choice, seen, tick in [(0, [1, 0], 60), (1, [1, 1], 120)]:
        observations, *_, infos = envs.step([choice] * 4)
        assert observations.tolist() == [seen] * 4
        assert infos["tick"].tolist() == [tick] * 4
    envs.close()


def test_a_server_with_mods_can_be_restarted(tmp_path):
    write_mod(tmp_path / "mods", "gem", data=GEM)
    servers = start_servers(1, first_port=27901, mods=tmp_path / "mods")
    try:
        _docker("restart", servers[0].name)
        _wait_until_ready(servers, timeout=60)
    finally:
        stop_servers(servers)


def test_a_mod_is_told_what_the_agent_places(tmp_path):
    fill = """script.on_event(defines.events.script_raised_built, function(event)
      event.entity.insert({ name = "coal", count = 1 })
    end)"""
    write_mod(tmp_path / "mods", "filler", control=fill)
    servers = start_owned_servers(1, mods=tmp_path / "mods")
    game = Game(servers[0].connect())
    game.reset(Scene(size=4, inventory={"wooden-chest": 1}))
    state, _ = game.step(Place("wooden-chest", 1, 1), 0)
    assert state.entities[0].items == {"coal": 1}
    game.close()
    stop_owned_servers(servers)


@pytest.mark.parametrize(
    ("info", "message"),
    [
        ({}, r"exited:\n.*__broken__/control.lua:1: my mistake"),
        ({"dependencies": ["not-there"]}, "Missing required dependency not-there"),
        ({"factorio_version": "1.1"}, "Incompatible Factorio version"),
    ],
    ids=["script", "dependency", "version"],
)
def test_a_broken_mod_shows_its_error(tmp_path, info, message):
    mod = write_mod(tmp_path / "mods", "broken", control="error('my mistake')")
    written = json.loads((mod / "info.json").read_text())
    (mod / "info.json").write_text(json.dumps({**written, **info}))
    with pytest.raises(ServerError, match=message):
        start_owned_servers(1, mods=tmp_path / "mods")


def link_outside(mod):
    mod.rename(mod.parents[1] / "elsewhere")
    mod.symlink_to(mod.parents[1] / "elsewhere")


@pytest.mark.parametrize(
    "hide",
    [link_outside, lambda mod: mod.chmod(0o700), lambda mod: (mod / "info.json").chmod(0o600)],
    ids=["link", "folder", "info.json"],
)
def test_mods_the_server_cannot_read_are_an_error(tmp_path, hide):
    hide(write_mod(tmp_path / "mods", "hidden"))
    started = []
    try:
        with pytest.raises(ServerError, match="/rl-gym-mods/hidden"):
            started = start_servers(1, first_port=27901, mods=tmp_path / "mods")
    finally:
        stop_servers(started)
