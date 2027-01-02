"""Tests of the built-in actions that change what already stands, against a real server."""

import pytest

from factorio_rl_gym.game import (
    CopySettings,
    Direction,
    Game,
    GameError,
    Insert,
    LimitSlots,
    Mine,
    Place,
    PlaceTile,
    Remove,
    RemoveTile,
    Repair,
    ResourcePatch,
    Rotate,
    Scene,
    SetFilters,
    SetRecipe,
    SetSplitter,
    SetWire,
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


def fill_inventory(game):
    """Leave no empty slot."""
    game.run_lua("""
        local inventory = arena.inventory()
        inventory.sort_and_merge()
        inventory.resize(#inventory - inventory.count_empty_stacks())
    """)


def test_actions_on_an_empty_tile_are_rejected(game):
    start(game)
    for action in [
        Rotate(0, 0, Direction.EAST),
        Repair(0, 0),
        SetRecipe(0, 0, None),
        SetFilters(0, 0),
        SetSplitter(0, 0),
        LimitSlots(0, 0),
        CopySettings(0, 0, 1, 1),
        SetWire(0, 0, 1, 1),
        Mine(0, 0),
        RemoveTile(0, 0),
    ]:
        assert_rejected(game, action, "nothing there")


def test_rotate(game):
    start(
        game,
        Place("burner-inserter", 0, 0),
        Place("splitter", 5, 0),
        Place(CHEST, 9, 0),
        Place("underground-belt", 0, 5, Direction.EAST),
        Place("underground-belt", 3, 5, Direction.EAST, type="output"),
    )
    for action in [Rotate(0, 0, Direction.WEST), Rotate(5, 0, Direction.SOUTH)]:
        entity = next(e for e in do(game, action).entities if (e.x, e.y) == (action.x, action.y))
        assert entity.direction == action.direction
    assert_rejected(game, Rotate(5, 0, Direction.EAST), "cannot face there")
    assert_rejected(game, Rotate(9, 0, Direction.EAST), "cannot face there")

    ends = (
        "local r = {} for x = 0, 3, 3 do r[#r + 1] = arena.entity_at(x, 5).belt_to_ground_type end"
    )
    assert game.run_lua(f"{ends} return r") == ["input", "output"]
    do(game, Rotate(0, 5, Direction.WEST))
    assert game.run_lua(f"{ends} return r") == ["output", "input"]


def test_turning_never_reaches_the_pipes_on_the_way(game):
    start(
        game,
        Place("storage-tank", 0, 0),
        Place("pipe", 3, 0),
        Place("chemical-plant", 8, 0),
        SetRecipe(8, 0, "sulfuric-acid"),
        Place("pipe", 11, 0),
    )
    game.run_lua("""
      for i, x in pairs({ 0, 3, 8, 11 }) do
        local fluid = i % 2 == 1 and "water" or "crude-oil"
        arena.entity_at(x, 0).insert_fluid({ name = fluid, amount = 50 })
      end
    """)
    fluids = """
      local r = {}
      for i, x in pairs({ 0, 3, 8, 11 }) do
        r[i] = arena.entity_at(x, 0).get_fluid_contents()
      end
      return r
    """
    before = game.run_lua(fluids)
    assert before == [{"water": 50}, {"crude-oil": 50}] * 2
    assert_rejected(game, Rotate(0, 0, Direction.SOUTH), "cannot face there")
    assert_rejected(game, Rotate(0, 0, Direction.WEST), "cannot face there")
    do(game, Rotate(8, 0, Direction.SOUTH))
    assert game.run_lua(fluids) == before


def test_repair_uses_as_much_of_the_packs_as_a_robot_would(game):
    start(game, Place(ASSEMBLER, 0, 0), Place("stone-wall", 5, 0), repair_pack=1)
    assert_rejected(game, Repair(0, 0), "not damaged")
    status = """
      local pack = arena.inventory().find_item_stack("repair-pack")
      local machine, wall = arena.entity_at(0, 0), arena.entity_at(5, 0)
      return { machine.health, wall.health, pack and pack.durability }
    """
    game.run_lua("arena.entity_at(0, 0).health = 130 arena.entity_at(5, 0).health = 192")
    do(game, Repair(0, 0))  # 2 health for each of the pack's 300 units, 4 for walls
    assert game.run_lua(status) == [300, 192, 215]
    do(game, Repair(5, 0))
    assert game.run_lua(status) == [300, 350, 175]
    game.run_lua("""
      arena.inventory().find_item_stack("repair-pack").durability = 50
      arena.entity_at(0, 0).health = 100
    """)
    state = do(game, Repair(0, 0))
    assert (game.run_lua(status), state.inventory) == ([200, 350], {})
    assert_rejected(game, Repair(0, 0), "not in inventory")


def test_a_damaged_building_stays_damaged(game):
    start(game, Place("stone-furnace", 0, 0))
    game.run_lua("arena.entity_at(0, 0).health = 50")
    do(game, Remove(0, 0))
    do(game, Place("stone-furnace", 0, 0))
    assert game.run_lua("return arena.entity_at(0, 0).health") == 50


def test_a_new_recipe_returns_the_items_of_the_old_one(game):
    start(
        game,
        Place(ASSEMBLER, 0, 0),
        Place("electric-energy-interface", 4, 0),
        Place(POLE, 3, 0),
        SetRecipe(0, 0, "iron-gear-wheel"),
        Insert("iron-plate", 9, 0, 0),
        iron_plate=9,
    )
    state = do(game, None, ticks=90)  # one gear is done, the next in progress
    assert next(e for e in state.entities if e.name == ASSEMBLER).items == {
        "iron-plate": 5,
        "iron-gear-wheel": 1,
    }
    assert do(game, SetRecipe(0, 0, "iron-gear-wheel")).inventory == {}
    state = do(game, SetRecipe(0, 0, "iron-chest"))
    assert state.inventory == {"iron-plate": 7, "iron-gear-wheel": 1}
    do(game, Insert("iron-plate", 7, 0, 0))
    assert do(game, SetRecipe(0, 0, None)).inventory == state.inventory


def test_changing_recipes_does_not_refill_magazines(game):
    start(
        game,
        Place(ASSEMBLER, 0, 0),
        SetRecipe(0, 0, "piercing-rounds-magazine"),
        lua="""return function(arena)
          arena.inventory().insert({ name = "firearm-magazine", count = 5, ammo = 3 })
        end""",
    )
    ammo = """
      local stack = arena.inventory().find_item_stack("firearm-magazine")
      return { stack.count, stack.ammo }
    """
    assert do(game, Insert("firearm-magazine", 5, 0, 0)).inventory == {}
    do(game, SetRecipe(0, 0, None))
    assert game.run_lua(ammo) == [5, 3]


def test_moving_a_part_of_used_magazines_keeps_the_rounds(game):
    start(
        game,
        Place("gun-turret", 0, 0),
        lua="""return function(arena)
          arena.inventory().insert({ name = "firearm-magazine", count = 5, ammo = 4 })
        end""",
    )
    rounds = """
      local function rounds(inventory)
        local stack = inventory.find_item_stack("firearm-magazine")
        return (stack.count - 1) * 10 + stack.ammo
      end
      return { rounds(arena.entity_at(0, 0).get_inventory(1)), rounds(arena.inventory()) }
    """
    game.run_lua("""
      arena.entity_at(0, 0).insert({ name = "firearm-magazine", count = 98, ammo = 7 })
    """)
    assert game.run_lua(rounds) == [977, 44]
    do(game, Insert("firearm-magazine", 5, 0, 0))
    assert game.run_lua(rounds) == [1000, 21]

    game.run_lua("""
      arena.entity_at(0, 0).get_inventory(1)[1].set_stack({ name = "firearm-magazine", count = 63 })
      arena.inventory().resize(1)
      arena.inventory()[1].set_stack({ name = "firearm-magazine", count = 56, ammo = 3 })
    """)
    do(game, Take(0, 0, "firearm-magazine"))
    assert sum(game.run_lua(rounds)) == 630 + 553


def test_recipes_that_are_not_available(game):
    start(
        game,
        Place(ASSEMBLER, 0, 0),
        Place(CHEST, 5, 0),
        Place("rocket-silo", 0, 5),
        lua='return function(arena) arena.force().recipes["pipe"].enabled = false end',
    )
    for recipe in ["pipe", "iron-plate", "electric-engine-unit"]:  # locked, smelted, needs fluid
        assert_rejected(game, SetRecipe(0, 0, recipe), "recipe not available")
    for x, y in [(5, 0), (0, 5)]:
        assert_rejected(game, SetRecipe(x, y, "iron-chest"), "has no choice of recipe")
    with pytest.raises(GameError, match="unknown recipe: no-such"):
        game.step(SetRecipe(0, 0, "no-such"), 0)


def test_wires(game):
    start(
        game,
        Place(POLE, 0, 0),
        Place(POLE, 5, 0),
        Place(POLE, 20, 0),
        Place(CHEST, 5, 3),
        Place("stone-wall", 3, 3),
    )
    poles = 0, 0, 5, 0  # poles in reach of each other connect when they are placed
    assert_rejected(game, SetWire(*poles), "already connected")
    do(game, SetWire(*poles, connected=False))
    assert_rejected(game, SetWire(*poles, connected=False), "not connected")
    assert game.run_lua("return arena.entity_at(0, 0).electric_network_id") != game.run_lua(
        "return arena.entity_at(5, 0).electric_network_id"
    )
    do(game, SetWire(*poles))
    for wire in ["red", "green"]:
        do(game, SetWire(0, 0, 5, 3, wire))
        do(game, SetWire(0, 0, 5, 3, wire, connected=False))
    assert_rejected(game, SetWire(0, 0, 20, 0), "out of reach")
    for action in [SetWire(0, 0, 5, 3), SetWire(0, 0, 3, 3, "red"), SetWire(0, 0, 0, 0)]:
        assert_rejected(game, action, "cannot be wired")
    with pytest.raises(GameError, match="unknown wire: blue"):
        game.step(SetWire(*poles, "blue"), 0)  # ty: ignore[invalid-argument-type]


def test_wires_go_from_output_to_input(game):
    start(
        game,
        Place(POLE, 0, 0),
        Place("power-switch", 2, 0),
        Place(POLE, 5, 0),
        Place("arithmetic-combinator", 2, 3),
        Place("decider-combinator", 4, 3),
    )
    do(game, SetWire(0, 0, 2, 0))
    do(game, SetWire(2, 0, 5, 0))
    do(game, SetWire(2, 3, 4, 3, "red"))
    connected = """
      local ids = defines.wire_connector_id
      local function wired(x, y, from, to_x, to_y, to)
        return arena.entity_at(x, y).get_wire_connector(ids[from], true).is_connected_to(
          arena.entity_at(to_x, to_y).get_wire_connector(ids[to], true))
      end
      return {
        wired(0, 0, "pole_copper", 2, 0, "power_switch_left_copper"),
        wired(2, 0, "power_switch_right_copper", 5, 0, "pole_copper"),
        wired(2, 3, "combinator_output_red", 4, 3, "combinator_input_red"),
      }
    """
    assert game.run_lua(connected) == [True, True, True]


def test_filters_decide_what_an_inserter_moves(game):
    start(
        game,
        Place(CHEST, 0, 0),
        Place("burner-inserter", 1, 0, Direction.WEST),
        Place(CHEST, 2, 0),
        Insert("coal", 5, 0, 0),
        Insert("wood", 5, 0, 0),
        Insert("coal", 5, 1, 0),
        coal=10,
        wood=5,
    )

    def moved():
        state = do(game, None, ticks=600)
        return next(e for e in state.entities if e.x == 2).items

    do(game, SetFilters(1, 0, ["wood"]))
    assert moved() == {"wood": 5}
    do(game, SetFilters(1, 0, ["coal"], blacklist=True))
    assert moved() == {"wood": 5}
    do(game, SetFilters(1, 0))
    assert moved() == {"wood": 5, "coal": 5}
    assert_rejected(game, SetFilters(1, 0, ["coal"] * 6), "too many filters")
    assert_rejected(game, SetFilters(0, 0, ["coal"]), "has no filters")
    with pytest.raises(GameError, match="unknown item: no-such"):
        game.step(SetFilters(1, 0, ["no-such"]), 0)


def test_a_splitter_sorts(game):
    belts = [Place(BELT, x, y) for x in (0, 1) for y in (0, 1, 3)]
    start(game, *belts, Place("splitter", 0, 2), Place(CHEST, 5, 0), coal=4, wood=4)
    assert_rejected(game, SetSplitter(0, 2, filter="coal"), "a filter needs an output side")
    assert_rejected(game, SetSplitter(5, 0), "not a splitter")
    do(game, SetSplitter(0, 2, input="right", output="left", filter="coal"))
    assert game.run_lua("return arena.entity_at(0, 2).splitter_input_priority") == "right"
    game.run_lua("""
      for x = 0, 1 do
        for line = 1, 2 do
          local belt = arena.entity_at(x, 3).get_transport_line(line)
          belt.insert_at(0.2, { name = "coal" })
          belt.insert_at(0.7, { name = "wood" })
        end
      end
    """)
    state = do(game, None, ticks=300)
    items = {x: {} for x in (0, 1)}
    for belt in state.entities:
        if belt.name == BELT:
            items[belt.x] |= belt.items
    assert [set(items[0]), set(items[1])] == [{"coal"}, {"wood"}]


def test_limited_slots(game):
    start(game, Place(CHEST, 0, 0), Place(POLE, 5, 0), coal=1000)
    for slots, inserted in [(-1, 0), (0, 0), (2, 100), (None, 800), (100, 800)]:
        do(game, LimitSlots(0, 0, slots))
        state, _ = game.step(Insert("coal", 1000, 0, 0), 0)
        assert state.inventory["coal"] == 1000 - inserted
    assert_rejected(game, LimitSlots(5, 0, 1), "has no slot limit")


def test_copy_settings(game):
    start(
        game,
        Place(ASSEMBLER, 0, 0),
        Place(ASSEMBLER, 5, 0),
        Place(CHEST, 10, 0),
        Place("iron-chest", 12, 0),
        Place("chemical-plant", 15, 0),
        SetRecipe(0, 0, "iron-gear-wheel"),
        SetRecipe(5, 0, "iron-chest"),
        SetRecipe(15, 0, "sulfur"),
        Insert("iron-plate", 10, 5, 0),
        LimitSlots(10, 0, 3),
        iron_plate=10,
    )
    assert do(game, CopySettings(0, 0, 5, 0)).inventory == {"iron-plate": 10}
    assert game.run_lua("return arena.entity_at(5, 0).get_recipe().name") == "iron-gear-wheel"
    do(game, CopySettings(10, 0, 12, 0))
    assert game.run_lua("return arena.entity_at(12, 0).get_inventory(1).get_bar()") == 4
    assert_rejected(game, CopySettings(10, 0, 0, 0), "not compatible")
    assert_rejected(game, CopySettings(15, 0, 0, 0), "not compatible")
    assert game.run_lua("return arena.entity_at(0, 0).get_recipe().name") == "iron-gear-wheel"


def test_mining_by_hand(game):
    start(
        game,
        Place(CHEST, 3, 0),
        resources=[
            ResourcePatch("iron-ore", -1, 0, 5, 1, amount=5),
            ResourcePatch("uranium-ore", 0, 5, 1, 1),
        ],
        lua="""return function(arena)
          local surface = arena.surface()
          surface.create_entity({ name = "tree-01", position = { 1.5, 0.5 } })
          surface.create_entity({ name = "big-rock", position = { 10, 10 } })
          surface.create_entity({
            name = "item-on-ground", position = { 5.5, 5.5 }, stack = { name = "coal", count = 7 },
          })
        end""",
    )
    assert do(game, Mine(0, 0, 3)).inventory == {"iron-ore": 3}
    assert do(game, Mine(0, 0, 100)).inventory == {"iron-ore": 5}
    assert do(game, Mine(1, 0)).inventory == {"iron-ore": 5, "wood": 4}  # the tree on the ore
    assert do(game, Mine(1, 0)).inventory == {"iron-ore": 6, "wood": 4}
    assert do(game, Mine(5, 5)).inventory["coal"] == 7
    assert do(game, Mine(10, 10)).inventory["stone"] == 20
    assert_rejected(game, Mine(10, 10), "nothing there")
    assert_rejected(game, Mine(2, 0, 0), "nothing to mine")
    assert_rejected(game, Mine(-1, 0), "nothing there")
    assert_rejected(game, Mine(3, 0), "blocked")
    assert_rejected(game, Mine(0, 5), "cannot be mined by hand")


def test_tiles(game):
    start(
        game,
        Place(CHEST, 5, 5),
        stone_brick=1,
        concrete=1,
        landfill=1,
        lua="""return function(arena)
          arena.surface().set_tiles({ { name = "water", position = { 0, 0 } } })
        end""",
    )

    def tile():
        return game.run_lua("return arena.surface().get_tile(0, 0).name")

    assert_rejected(game, PlaceTile("concrete", 0, 0), "blocked")
    assert_rejected(game, PlaceTile("landfill", 5, 5), "blocked")
    assert_rejected(game, PlaceTile("concrete", 24, 0), "outside the arena")
    assert_rejected(game, PlaceTile("refined-concrete", 0, 0), "not in inventory")
    assert do(game, PlaceTile("landfill", 0, 0)).inventory == {"stone-brick": 1, "concrete": 1}
    do(game, PlaceTile("stone-path", 0, 0))
    assert_rejected(game, RemoveTile(24, 0), "outside the arena")
    assert do(game, PlaceTile("concrete", 0, 0)).inventory == {"stone-brick": 1}
    do(game, PlaceTile("stone-path", 5, 5))  # below a building
    game.run_lua("arena.inventory().insert({ name = 'concrete' })")
    assert_rejected(game, PlaceTile("concrete", 0, 0), "already there")
    assert do(game, RemoveTile(0, 0)).inventory == {"concrete": 2}
    assert tile() == "landfill"
    assert do(game, RemoveTile(0, 0)).inventory == {"concrete": 2, "landfill": 1}
    assert tile() == "water"
    for name, message in [("no-such", "unknown tile"), ("water", "cannot be placed")]:
        with pytest.raises(GameError, match=message):
            game.step(PlaceTile(name, 0, 0), 0)


def test_landfill_below_a_building_stays(game):
    start(
        game,
        PlaceTile("landfill", 0, 0),
        Place(CHEST, 0, 0),
        landfill=1,
        lua="""return function(arena)
          arena.surface().set_tiles({ { name = "water", position = { 0, 0 } } })
        end""",
    )
    assert_rejected(game, RemoveTile(0, 0), "blocked")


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


def test_replace(game):
    start(
        game,
        Place(BELT, 0, 0, Direction.EAST),
        Place("inserter", 5, 0),
        SetFilters(5, 0, ["coal"]),
        Place("steel-chest", 10, 0),
        Insert("coal", 1000, 10, 0),
        fast_transport_belt=2,
        fast_inserter=1,
        wooden_chest=2,
        coal=1000,
    )
    fast = "fast-transport-belt"
    assert_rejected(game, Place(fast, 0, 0, Direction.EAST), "blocked")
    state = do(game, Place(fast, 0, 0, Direction.EAST, replace=True))
    assert (state.inventory[BELT], state.inventory[fast]) == (1, 1)
    assert_rejected(game, Place(fast, 0, 0, Direction.EAST, replace=True), "blocked")
    assert_rejected(game, Place(CHEST, 0, 0, replace=True), "blocked")
    do(game, Place(CHEST, 0, 1, replace=True))  # nothing to replace

    do(game, Place("fast-inserter", 5, 0, replace=True))
    assert game.run_lua("return arena.entity_at(5, 0).get_filter(1).name") == "coal"

    state = do(game, Place(CHEST, 10, 0, replace=True))
    assert next(e for e in state.entities if e.x == 10).items == {"coal": 800}
    assert (state.inventory["coal"], state.inventory["steel-chest"]) == (200, 1)
    assert (
        game.run_lua("return arena.surface().count_entities_filtered({ type = 'character' })") == 0
    )


def test_replacing_a_chest_returns_weapons_and_armor(game):
    start(game, Place("steel-chest", 0, 0), wooden_chest=1)
    game.run_lua("""
      local chest = arena.entity_at(0, 0)
      chest.insert({ name = "wood", count = 1600 }) -- fills the new chest
      for _, name in pairs({ "pistol", "light-armor", "firearm-magazine" }) do
        chest.insert({ name = name })
      end
    """)
    assert do(game, Place(CHEST, 0, 0, replace=True)).inventory == {
        "steel-chest": 1,
        "pistol": 1,
        "light-armor": 1,
        "firearm-magazine": 1,
    }


def test_entities_that_are_locked_or_outside_are_left_alone(game):
    start(
        game,
        Place(CHEST, 0, 0),
        lua="""return function(arena)
          arena.surface().create_entity({
            name = "wooden-chest", position = { -0.5, 0.5 }, force = arena.force(),
          })
        end""",
    )
    game.run_lua("arena.entity_at(0, 0).minable_flag = false")
    assert_rejected(game, Remove(0, 0), "not removable")
    assert_rejected(game, Remove(-1, 0), "nothing there")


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


def test_a_full_inventory_changes_nothing(game):
    start(
        game,
        Place(ASSEMBLER, 0, 0),
        SetRecipe(0, 0, "iron-gear-wheel"),
        Insert("iron-plate", 10, 0, 0),
        Place(CHEST, 5, 0),
        Insert("wood", 200, 5, 0),
        PlaceTile("stone-path", 9, 0),
        Place(BELT, 15, 0),
        Place("inserter", 17, 0),
        Place("inserter", 19, 0),
        transport_belt=1,
        inserter=1,
        fast_inserter=2,
        resources=[ResourcePatch("iron-ore", 12, 0, 1, 1)],
        iron_plate=10,
        wood=200,
        stone_brick=1,
        iron_chest=2,
        concrete=2,
    )
    game.run_lua("arena.inventory().insert({ name = 'coal', count = 49 })")
    # Of each of these, there is room for the building but not for what is special about it.
    game.run_lua("""
      arena.entity_at(15, 0).get_transport_line(1).insert_at(0.5, { name = "stone" })
      arena.entity_at(17, 0).held_stack.set_stack({ name = "stone" })
      arena.entity_at(19, 0).health = 50
    """)
    fill_inventory(game)
    for action in [
        Remove(15, 0),
        Remove(17, 0),
        Remove(19, 0),
        Place("fast-inserter", 19, 0, replace=True),
        Remove(5, 0),
        Take(5, 0),
        SetRecipe(0, 0, None),
        Place("iron-chest", 5, 0, replace=True),
        Mine(12, 0),
        RemoveTile(9, 0),
        PlaceTile("concrete", 9, 0),
    ]:
        assert_rejected(game, action, "inventory full")
    # One more piece of coal fits, but not two.
    game.run_lua("arena.entity_at(5, 0).insert({ name = 'coal', count = 2 })")
    assert do(game, Take(5, 0)).inventory["coal"] == 50
