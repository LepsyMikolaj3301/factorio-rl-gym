"""Tests of the Lua that users pass through Python, against a real server."""

import time
from dataclasses import dataclass
from typing import Any

import gymnasium
import numpy as np
import pytest

from factorio_rl_gym import Task, start_envs
from factorio_rl_gym.game import Action, Game, GameError, Scene, View

pytestmark = pytest.mark.live


@pytest.fixture
def game(live_server):
    game = Game(live_server.connect())
    game.reset(Scene(size=8))
    yield game
    game.close()


def make_action(name: str, lua: str) -> Action:
    return type(name, (Action,), {"lua": lua})()


@dataclass(frozen=True)
class Build(Action):
    """Its fields have the names the request itself uses."""

    name: str
    type: str
    fields: list[int]
    lua = """
    return function(arena, action)
      if not arena.contains(action.fields[1], action.fields[2], 1, 1) then
        return "outside"
      end
      built = (built or 0) + 1
      arena.surface().create_entity({
        name = action.name,
        type = action.type,
        position = { action.fields[1] + 0.5, action.fields[2] + 0.5 },
        force = arena.force(),
      })
    end
    """


def test_a_custom_action_gets_its_fields_and_can_reject(game):
    state, rejected = game.step(Build("stone-wall", "wall", [3, 4]), 0)
    assert rejected is None
    assert [(wall.name, wall.x, wall.y) for wall in state.entities] == [("stone-wall", 3, 4)]
    assert game.step(Build("stone-wall", "wall", [8, 0]), 0)[1] == "outside"


def test_classes_with_the_same_name_run_their_own_code(game):
    for reason in ("first", "edited", "first"):
        action = make_action("Place", f"return function() return '{reason}' end")
        assert game.step(action, 0)[1] == reason


def test_scene_and_view_share_globals_that_end_with_the_episode(game):
    scene = Scene(
        8, lua="return function(_, args) n = (n or args.n[1]) + 1 end", lua_args={"n": [4]}
    )
    view = View(
        lua="return function(arena) return { n = n, tick = arena.tick(), built = built } end"
    )
    for _ in range(2):
        assert game.reset(scene, view).custom == {"n": 5, "tick": 0}
        state, _ = game.step(Build("stone-wall", "wall", [0, 0]), 7)
        assert state.custom == {"n": 5, "tick": 7, "built": 1}
    assert game.reset(Scene(8)).custom is None


def test_handlers_run_at_the_same_ticks_in_every_episode_and_end_with_it(game):
    scene = Scene(
        8,
        lua="""return function(arena)
          calls, deaths = {}, 0
          arena.every(5, function() table.insert(calls, arena.tick()) end)
          arena.every(7, function() table.insert(calls, -arena.tick()) end)
          arena.on(defines.events.on_entity_died, function() deaths = deaths + 1 end)
        end""",
    )
    view = View(lua="return function() return { calls, deaths } end")
    for ticks in (11, 14):  # the second episode starts at a tick that is no multiple of 5
        game.reset(scene, view)
        assert game.step(None, ticks)[0].custom == [[4, -6, 9] + [-13] * (ticks == 14), 0]
    game.step(Build("stone-wall", "wall", [0, 0]), 0)
    kill = make_action("Kill", "return function(arena) arena.entity_at(0, 0).die() end")
    assert game.step(kill, 0)[0].custom[1] == 1

    game.reset(Scene(8), view)
    assert game.step(None, 20)[0].custom == {}


def test_reset_undoes_what_custom_lua_changed(game):
    world = """
      local surface, enemy = arena.surface(), game.forces.enemy
      return {
        surface.count_tiles_filtered({ name = "water" }),
        #surface.find_entities(),
        enemy.get_evolution_factor(surface),
        enemy.get_ammo_damage_modifier("melee"),
        enemy.get_kill_count_statistics(surface).get_input_count("stone-wall"),
        arena.force().get_item_production_statistics(surface).get_input_count("coal"),
        surface.get_tile(-40, 3).name,
        storage.mine or 0,
      }
    """
    clean = [0, 0, 0, 0, 0, 0, "lab-dark-2", 0]
    assert game.run_lua(world) == clean
    game.run_lua("""
      local surface, enemy = arena.surface(), game.forces.enemy
      surface.set_tiles({
        { name = "water", position = { 1, 1 } }, { name = "landfill", position = { -40, 3 } },
      })
      surface.create_entity({ name = "biter-spawner", position = { 30, 30 }, force = "enemy" })
      surface.spill_item_stack({ position = { 5, 5 }, stack = { name = "coal", count = 1 } })
      enemy.set_evolution_factor(0.5, surface)
      enemy.set_ammo_damage_modifier("melee", 2)
      enemy.get_kill_count_statistics(surface).on_flow("stone-wall", 3)
      arena.force().get_item_production_statistics(surface).on_flow("coal", 4)
      storage.mine = 1
    """)
    assert game.run_lua(world) == [1, 2, 0.5, 2, 3, 4, "landfill", 1]
    game.reset(Scene(size=8))
    assert game.run_lua(world) == clean


@pytest.mark.parametrize(
    ("lua", "message"),
    [
        ("return function()\n  local = 1 end", r"Bad\.lua:2: .*near '='"),
        ("return function()\n\n  missing.x = 1 end", r"Bad\.lua:3: .*'missing'"),
        ("return 1", r"Bad\.lua must be"),
        ("return function() return true end", r"Bad\.lua must return nothing, or a string"),
        ("return function() error({ print }) end", "table"),
        ("return function() script.on_event(1, nil) end", r"Bad\.lua:1: use arena\.on"),
        (
            "return function(arena) arena.on(defines.events.on_typo, print) end",
            r"Bad\.lua:1: arena\.on needs",
        ),
        ("return function(arena) arena.every(9, typo) end", r"Bad\.lua:1: arena\.every needs"),
        ("return function(arena) arena.every(7.5, print) end", r"Bad\.lua:1: arena\.every needs"),
        ("return function(arena) arena.every(typo, print) end", r"Bad\.lua:1: arena\.every needs"),
        ("return function() rcon.print('debug') end", r"Bad\.lua:1: return values instead"),
    ],
)
def test_errors_in_an_action_raise_and_leave_the_game_usable(game, lua, message):
    with pytest.raises(GameError, match=message):
        game.step(make_action("Bad", lua), 1)
    assert game.step(None, 1)[0].tick == 1


def test_errors_in_a_scene_or_view_raise_until_the_next_reset(game):
    broken = "return function()\n  missing.x = 1 end"
    with pytest.raises(GameError, match=r"Scene\.lua:2: .*'missing'"):
        game.reset(Scene(8, lua=broken))
    with pytest.raises(GameError, match=r"Scene\.lua:2"):
        game.step(None, 1)
    with pytest.raises(GameError, match=r"View\.lua:2: .*'missing'"):
        game.reset(Scene(8), View(lua=broken))
    assert game.reset(Scene(8)).tick == 0


def test_custom_lua_cannot_keep_the_game_running(game):
    unpause = "game.tick_paused = false"
    action = make_action("Unpause", f"return function() {unpause} end")
    view = View(lua=f"return function() {unpause} end")
    handler = f"return function(arena) arena.every(3, function() {unpause} end) end"
    game.reset(Scene(8, lua=handler), view)
    game.run_lua(unpause)
    for tick in (5, 10):
        time.sleep(0.1)
        assert game.step(action, 5)[0].tick == tick


@pytest.mark.parametrize("ticks", [0, 100])
def test_an_error_in_a_handler_is_raised_by_its_step(game, ticks):
    lua = """return function(arena)
      local function fail() missing.x = 1 end
      arena.every(5, fail)
      arena.on(defines.events.script_raised_built, fail)
    end"""
    raise_event = """return function(arena)
      arena.surface().create_entity({
        name = "stone-wall", position = { 0, 0 }, force = "player", raise_built = true,
      })
    end"""
    game.reset(Scene(8, lua=lua))
    action = None if ticks else make_action("Raise", raise_event)
    for _ in range(2):
        with pytest.raises(GameError, match=r"Scene\.lua:2: .*'missing'"):
            game.step(action, ticks)
    game.reset(Scene(8))
    assert game.step(None, 10)[0].tick == 10


def test_an_action_whose_event_fails_runs_no_ticks(game):
    lua = """return function(arena)
      arena.on(defines.events.on_entity_died, function() missing.x = 1 end)
    end"""
    game.reset(Scene(8, lua=lua))
    game.step(Build("stone-wall", "wall", [0, 0]), 0)
    kill = make_action("Kill", "return function(arena) arena.entity_at(0, 0).die() end")
    with pytest.raises(GameError, match="'missing'"):
        game.step(kill, 100)
    assert game.run_lua("return arena.tick()") == 0


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("{ a = { print } }", "a function"),
        ("{ arena.surface() }", "a userdata"),
        ("0 / 0", "not finite"),
        ("1 / 0", "not finite"),
        ("{ [true] = 1 }", "boolean as key"),
        ("'\\255'", "not UTF-8"),
        ("'\\195\\184\\184'", "not UTF-8"),
    ],
)
def test_values_python_cannot_receive_raise(game, value, message):
    with pytest.raises(GameError, match=rf"View\.lua returned .*{message}"):
        game.reset(Scene(8), View(lua=f"return function(arena) return {value} end"))
    assert game.run_lua("return { 1, 'Jørgnsen €😀', { b = 0.5 } }") == [
        1,
        "Jørgnsen €😀",
        {"b": 0.5},
    ]


def test_error_text_that_is_not_utf8_keeps_the_connection(game):
    with pytest.raises(GameError, match=r"za późno: \?"):
        game.run_lua("error('za późno: \\255\\254')")
    assert game.reset(Scene(8)).tick == 0


def test_a_scene_cannot_leave_the_game_running(game):
    game.reset(Scene(8, lua="return function() game.tick_paused = false end"))
    paused, tick = game.run_lua("return { game.tick_paused, game.tick }")
    time.sleep(0.2)
    assert (paused, game.run_lua("return game.tick")) == (True, tick)


class BuildWalls(Task[Any, Any]):
    action_space = gymnasium.spaces.Discrete(8)
    observation_space = gymnasium.spaces.Box(0, np.inf, (2,))
    view = View(lua="return function() return { start, built or 0 } end")

    def scene(self, rng):
        start = int(rng.integers(1000))
        return Scene(
            8, lua="return function(_, args) start = args.start end", lua_args={"start": start}
        )

    def decode(self, choice):
        return Build("stone-wall", "wall", [choice, 0])

    def observe(self, state):
        return np.array(state.custom, np.float32)

    def reward(self, before, after, rejected):
        return after.custom[1] - before.custom[1]


def test_custom_lua_works_in_worker_processes():
    envs = start_envs(BuildWalls, num_envs=2, ticks_per_step=1)
    first, _ = envs.reset(seed=3)
    observations, rewards, *_ = envs.step(np.array([1, 2]))
    assert rewards.tolist() == [1, 1]
    assert observations[:, 1].tolist() == [1, 1]
    assert observations[:, 0].tolist() == first[:, 0].tolist()
    assert first[0, 0] != first[1, 0]
    assert envs.reset(seed=3)[0].tolist() == first.tolist()
    envs.close()
