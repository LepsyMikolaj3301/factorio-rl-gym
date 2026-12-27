"""Tests of the Lua mod against a real server."""

import pytest

from factorio_rl_gym.game import (
    Direction,
    Game,
    GameError,
    Insert,
    Place,
    Remove,
    ResourcePatch,
    Scene,
    Take,
)

pytestmark = pytest.mark.live

DRILL = "burner-mining-drill"
FURNACE = "stone-furnace"
SCENE = Scene(
    size=16,
    resources=[ResourcePatch("iron-ore", 2, 2, 6, 6)],
    inventory={DRILL: 2, FURNACE: 1, "transport-belt": 2, "wooden-chest": 1, "coal": 50},
)
SMELTER = [
    Place(DRILL, 3, 3, Direction.SOUTH),
    Place(FURNACE, 3, 5),
    Insert("coal", 5, 3, 3),
    Insert("coal", 5, 3, 5),
]


@pytest.fixture
def game(live_server):
    game = Game(live_server.connect())
    game.reset(SCENE)
    yield game
    game.close()


def test_reset_restores_the_scene(game):
    for action in SMELTER:
        game.step(action, 60)
    state = game.reset(SCENE)
    assert (state.tick, state.entities, state.produced) == (0, [], {})
    assert state.inventory == SCENE.inventory


@pytest.mark.parametrize("ticks", [0, 1, 7, 600])
def test_steps_run_exact_ticks(game, ticks):
    assert game.step(None, ticks)[0].tick == ticks
    assert game.step(None, ticks)[0].tick == 2 * ticks


def test_time_stands_still_between_steps(game, live_server):
    other = Game(live_server.connect())
    for _ in range(20):
        assert other.step(None, 0)[0].tick == 0
    other.close()


def test_smelter_produces_plates(game):
    for action in SMELTER:
        assert game.step(action, 0)[1] is None
    state, _ = game.step(None, 1200)
    assert state.produced["iron-plate"] > 0
    drill, furnace = sorted(state.entities, key=lambda entity: entity.name)
    assert (drill.name, drill.x, drill.y, drill.width, drill.height) == (DRILL, 3, 3, 2, 2)
    assert (drill.direction, drill.status) == (Direction.SOUTH, "working")
    assert drill.fuel["coal"] > 0
    plates = furnace.items["iron-plate"]
    state, rejected = game.step(Take(4, 6), 0)
    assert rejected is None
    assert state.inventory["iron-plate"] == plates


def test_same_actions_give_the_same_result(game):
    def play():
        game.reset(SCENE)
        return [game.step(action, 97)[0] for action in [*SMELTER, *[None] * 20]]

    assert play() == play()


def test_placing_uses_items_and_removing_returns_them(game):
    state, _ = game.step(Place(FURNACE, 10, 10), 0)
    assert FURNACE not in state.inventory
    game.step(Insert("coal", 5, 10, 10), 0)
    state, rejected = game.step(Remove(11, 11), 0)
    assert rejected is None
    assert state.inventory == SCENE.inventory
    assert state.entities == []


def test_belts_carry_what_a_drill_mines(game):
    game.step(Place(DRILL, 3, 3, Direction.SOUTH), 0)
    game.step(Insert("coal", 5, 3, 3), 0)
    for x in (3, 4):
        assert game.step(Place("transport-belt", x, 5, Direction.EAST), 0)[1] is None
    state, _ = game.step(None, 1200)
    belts = [entity for entity in state.entities if entity.name == "transport-belt"]
    assert sum(belt.items.get("iron-ore", 0) for belt in belts) > 0


@pytest.mark.parametrize(
    ("action", "reason"),
    [
        (Place("boiler", 0, 0), "not in inventory"),
        (Place(FURNACE, 15, 0), "outside the arena"),
        (Place(FURNACE, -1, 0), "outside the arena"),
        (Place(DRILL, 12, 12), "blocked"),
        (Remove(0, 0), "nothing there"),
        (Insert("coal", 1, 0, 0), "nothing there"),
        (Take(0, 0), "nothing there"),
    ],
)
def test_impossible_actions_are_rejected_without_side_effects(game, action, reason):
    state, rejected = game.step(action, 0)
    assert rejected == reason
    assert state.inventory == SCENE.inventory
    assert state.entities == []


def test_rejections_that_need_an_entity(game):
    game.step(Place(FURNACE, 3, 3), 0)
    assert game.step(Place(DRILL, 4, 4), 0)[1] == "blocked"
    assert game.step(Insert(DRILL, 1, 3, 3), 0)[1] == "not accepted"
    assert game.step(Insert("iron-ore", 1, 3, 3), 0)[1] == "not in inventory"
    assert game.step(Take(3, 3), 0)[1] == "nothing to take"


def test_entities_the_game_would_move_are_rejected(game):
    game.reset(Scene(size=16, inventory={"rail": 2}))
    state, rejected = game.step(Place("straight-rail", 11, 11), 0)
    assert (rejected, state.entities, state.inventory) == ("not aligned", [], {"rail": 2})
    assert game.step(Place("straight-rail", 12, 12), 0)[1] is None


def test_everything_is_unlocked_without_research_bonuses(game, live_server):
    connection = live_server.connect()
    connection.send_command("/sc rcon.print(1)")
    force = "game.forces.player"
    query = f"{force}.mining_drill_productivity_bonus, {force}.recipes['rocket-silo'].enabled"
    assert connection.send_command(f"/sc rcon.print(serpent.line{{{query}}})") == "{0, true}"
    connection.close()


def test_take_from_a_chest(game):
    game.step(Place("wooden-chest", 0, 0), 0)
    game.step(Insert("coal", 50, 0, 0), 0)
    state, rejected = game.step(Take(0, 0), 0)
    assert rejected is None
    assert state.inventory["coal"] == 50


def test_arena_size_can_change(game):
    game.reset(Scene(size=1000, inventory={FURNACE: 1}))
    assert game.step(Place(FURNACE, 998, 998), 0)[1] is None
    game.reset(Scene(size=8, inventory={FURNACE: 1}))
    assert game.step(Place(FURNACE, 7, 7), 0)[1] == "outside the arena"


def test_mistakes_in_requests_raise(game):
    with pytest.raises(GameError, match="unknown entity"):
        game.step(Place("no-such-thing", 0, 0), 0)
    with pytest.raises(GameError, match="no-such-item"):
        game.reset(Scene(size=8, inventory={"no-such-item": 1}))


def test_reset_recovers_from_an_interrupted_step(game, live_server):
    game._call("step", action=None, ticks=1_000_000)
    other = Game(live_server.connect())
    assert other.reset(SCENE).tick == 0
    assert other.step(None, 10)[0].tick == 10
    other.close()
