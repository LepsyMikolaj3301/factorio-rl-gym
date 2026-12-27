"""Tests of the built-in actions that change what already stands, against a real server."""

import pytest

from factorio_rl_gym.game import (
    Game,
    GameError,
    Insert,
    Place,
    Remove,
    Scene,
    Take,
)

pytestmark = pytest.mark.live

POLE = "small-electric-pole"
BELT = "transport-belt"
CHEST = "wooden-chest"
ASSEMBLER = "assembling-machine-1"


@pytest.fixture
def game(live_server):
    game = Game(live_server.connect())
    yield game
    game.close()


def start(game, *actions, resources=(), lua=None, **inventory):
    """Reset to a world in which ``actions`` have succeeded."""
    items = {name.replace("_", "-"): count for name, count in inventory.items()}
    for action in actions:
        if isinstance(action, Place):
            items[action.name] = items.get(action.name, 0) + 1
    game.reset(Scene(24, resources=resources, inventory=items, lua=lua))
    for action in actions:
        do(game, action)


def do(game, action, ticks=0):
    state, rejected = game.step(action, ticks)
    assert rejected is None
    return state


def assert_rejected(game, action, reason):
    before, _ = game.step(None, 0)
    assert game.step(action, 0) == (before, reason)


def test_a_damaged_building_stays_damaged(game):
    start(game, Place("stone-furnace", 0, 0))
    game.run_lua("arena.entity_at(0, 0).health = 50")
    do(game, Remove(0, 0))
    do(game, Place("stone-furnace", 0, 0))
    assert game.run_lua("return arena.entity_at(0, 0).health") == 50


def test_take_chosen_items(game):
    start(
        game,
        Place("stone-furnace", 0, 0),
        Insert("coal", 10, 0, 0),
        Place(CHEST, 5, 0),
        Insert("coal", 10, 5, 0),
        Insert("wood", 10, 5, 0),
        Place(BELT, 10, 0),
        coal=20,
        wood=10,
    )
    assert_rejected(game, Take(0, 0), "nothing to take")
    assert do(game, Take(0, 0, "coal", 4)).inventory == {"coal": 4}
    assert do(game, Take(5, 0, "wood")).inventory == {"coal": 4, "wood": 10}
    assert do(game, Take(5, 0, count=1)).inventory == {"coal": 5, "wood": 10}
    assert_rejected(game, Take(5, 0, "wood"), "nothing to take")
    game.run_lua("""
      for line = 1, 2 do
        arena.entity_at(10, 0).get_transport_line(line).insert_at(0.2, { name = "stone" })
        arena.entity_at(10, 0).get_transport_line(line).insert_at(0.7, { name = "stone" })
      end
    """)
    assert do(game, Take(10, 0, "stone", 3)).inventory["stone"] == 3
    assert do(game, Take(10, 0)).inventory["stone"] == 4
    with pytest.raises(GameError, match="unknown item: no-such"):
        game.step(Take(0, 0, "no-such"), 0)


def test_insert_chooses_the_right_slots(game):
    machines = [
        (Place("assembling-machine-2", 0, 0), "speed-module"),
        (Place("lab", 5, 0), "automation-science-pack"),
        (Place("gun-turret", 10, 0), "firearm-magazine"),
        (Place("boiler", 15, 0), "coal"),
    ]
    start(game, *[place for place, _ in machines], **{item: 5 for _, item in machines})
    for place, item in machines:
        do(game, Insert(item, 2, place.x, place.y))
    slots = "return { arena.entity_at(0, 0).get_module_inventory().get_item_count() }"
    assert game.run_lua(slots) == [2]


def test_placing_tells_other_code(game):
    start(
        game,
        rail=1,
        wooden_chest=1,
        lua="""return function(arena)
          built = {}
          arena.on(defines.events.script_raised_built, function(event)
            table.insert(built, event.entity.name)
          end)
        end""",
    )
    assert_rejected(game, Place("straight-rail", 11, 11), "not aligned")
    do(game, Place(CHEST, 0, 0))
    assert game.run_lua("return built") == [CHEST]
