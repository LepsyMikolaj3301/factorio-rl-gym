"""Tests of the agent's body in the world, against a real server."""

import pytest

from factorio_rl_gym.game import (
    Action,
    CopySettings,
    Craft,
    Direction,
    Drive,
    EnterVehicle,
    Equip,
    Game,
    GameError,
    Insert,
    LeaveVehicle,
    Mine,
    Place,
    PlaceTile,
    Remove,
    RemoveTile,
    ResourcePatch,
    Scene,
    SetRecipe,
    Shoot,
    Take,
    View,
    Walk,
)

pytestmark = pytest.mark.live

SIZE = 24
CHEST = "wooden-chest"


@pytest.fixture
def game(live_server):
    game = Game(live_server.connect())
    yield game
    game.close()


def start(game, at=(5, 5), resources=(), lua=None, view=None, **inventory):
    items = {name.replace("_", "-"): count for name, count in inventory.items()}
    scene = Scene(SIZE, resources=resources, inventory=items, lua=lua, character=at)
    return game.reset(scene, view)


def do(game, action, ticks=0):
    state, rejected = game.step(action, ticks)
    assert rejected is None
    return state


def assert_rejected(game, action, reason):
    before, _ = game.step(None, 0)
    assert game.step(action, 0) == (before, reason)


def position(state):
    return state.character.x, state.character.y


def enemy(x, y, name="small-worm-turret"):
    """Lua that creates an enemy which only stands there."""
    return f"""
      local enemy = arena.surface().create_entity({{
        name = "{name}", position = {{ {x}, {y} }}, force = "enemy",
      }})
      enemy.active = false
    """


def enemy_health(game):
    """Health of all enemies by column."""
    return game.run_lua("""
      local health = {}
      for _, e in pairs(arena.surface().find_entities_filtered({ force = "enemy" })) do
        health[tostring(math.floor(e.position.x))] = e.health
      end
      return health
    """)


# The body, its reach and its death


def test_a_body_is_not_an_entity_and_shows_on_the_map(game):
    state = start(game, at=(3, 4), view=View(map=["character"]), coal=5)
    assert (position(state), state.character.health) == ((3.5, 4.5), 250)
    assert (state.entities, state.inventory, state.map[4, 3]) == ([], {"coal": 5}, 1)
    assert game.step(Remove(3, 4), 0)[1] == "nothing there"


def test_a_character_carries_as_much_as_in_the_game(game):
    start(game, coal=80 * 50)
    with pytest.raises(GameError, match="starting inventory does not fit"):
        start(game, coal=80 * 50 + 1)


def test_a_character_must_start_inside(game):
    with pytest.raises(GameError, match="outside the arena"):
        start(game, at=(SIZE, 0))


def test_reach(game):
    chest = Place(CHEST, 15, 5)
    start(game, at=(5, 5), resources=[ResourcePatch("iron-ore", 7, 5, 2, 1)], wooden_chest=2)
    do(game, chest)
    do(game, Place(CHEST, 5, 12))
    assert_rejected(game, Place(CHEST, 16, 5), "too far away")
    do(game, Mine(7, 5))
    assert_rejected(game, Mine(8, 5), "too far away")
    do(game, Walk(Direction.WEST), 10)
    for action in [Take(15, 5), Remove(15, 5), CopySettings(5, 12, 15, 5)]:
        assert_rejected(game, action, "too far away")


def test_the_nearest_tile_of_an_entity_must_be_in_reach(game):
    start(game, at=(20, 12), oil_refinery=2, boiler=1, coal=5, car=1)
    do(game, Place("oil-refinery", 6, 10))  # covers columns 6 to 10
    do(game, SetRecipe(6, 10, "basic-oil-processing"))
    assert_rejected(game, PlaceTile("landfill", 10, 12), "not in inventory")
    assert_rejected(game, PlaceTile("landfill", 9, 12), "too far away")
    assert_rejected(game, Place("oil-refinery", 5, 16), "too far away")
    # Turned, a boiler is two tiles wide and three high.
    assert_rejected(game, Place("boiler", 8, 11, Direction.EAST), "too far away")
    do(game, Remove(6, 10))
    do(game, Place("boiler", 9, 11, Direction.EAST))
    do(game, Insert("coal", 5, 9, 11))
    do(game, Place("car", 16, 12))
    do(game, EnterVehicle(16, 12))  # only its second column is near enough


def test_custom_actions_can_check_the_reach(game):
    class Look(Action):
        lua = "return function(arena) return tostring(arena.in_reach(20, 5)) end"

    start(game)
    assert game.step(Look(), 0)[1] == "false"
    game.reset(Scene(SIZE))
    assert game.step(Look(), 0)[1] == "true"


def test_the_body_blocks_buildings_but_not_belts(game):
    start(game, wooden_chest=1, transport_belt=1, fast_transport_belt=1, landfill=1)
    assert_rejected(game, Place(CHEST, 5, 5), "blocked")
    do(game, Place("transport-belt", 5, 5))
    # Uses a temporary character, and must not count what the agent carries as part of the belt.
    game.run_lua('while arena.inventory().insert("coal") > 0 do end')
    game.run_lua('arena.inventory().remove({ name = "coal", count = 50 })')
    state = do(game, Place("fast-transport-belt", 5, 5, replace=True))
    assert [entity.name for entity in state.entities] == ["fast-transport-belt"]
    assert state.inventory["transport-belt"] == 1
    assert state.character is not None


def test_landfill_stays_under_the_feet(game):
    water = """return function(arena)
      arena.surface().set_tiles({ { name = "water", position = { 6, 5 } } })
    end"""
    start(game, lua=water, landfill=1)
    do(game, PlaceTile("landfill", 6, 5))
    do(game, Walk(Direction.EAST), 7)
    assert_rejected(game, RemoveTile(6, 5), "blocked")
    do(game, Walk(Direction.EAST), 7)
    do(game, RemoveTile(6, 5))


def test_death_ends_the_episode_and_leaves_a_corpse(game):
    start(game, iron_plate=100, wooden_chest=1)
    do(game, Craft("iron-gear-wheel", 50))
    game.run_lua(
        "arena.surface().create_entity({"
        "name = 'behemoth-biter', position = { 9, 9 }, force = 'enemy' })"
    )
    state, _ = game.step(None, 600)
    assert (state.character, state.inventory, state.entities) == (None, {}, [])

    class Custom(Action):
        lua = "return function() end"

    for action in [Place(CHEST, 5, 5), Walk(Direction.EAST), Custom()]:
        assert_rejected(game, action, "dead")
    corpse = game.run_lua("""
      local corpse = arena.surface().find_entities_filtered({ type = "character-corpse" })[1]
      local inventory = corpse.get_inventory(defines.inventory.character_corpse)
      return {
        inventory.get_item_count("wooden-chest"),
        inventory.get_item_count("iron-plate") + 2 * inventory.get_item_count("iron-gear-wheel"),
      }
    """)
    assert corpse == [1, 100]  # also what was being made
    assert start(game).character.health == 250


@pytest.mark.parametrize("vehicle", [False, True])
def test_a_reset_leaves_nothing_of_the_body(game, vehicle):
    start(game, car=1, iron_plate=100)
    do(game, Craft("iron-gear-wheel", 50))
    if vehicle:
        do(game, Place("car", 7, 5))
        do(game, EnterVehicle(7, 5))
    else:
        game.run_lua("arena.character().die()")
    assert game.reset(Scene(SIZE)).character is None
    state, _ = game.step(None, 60)
    assert (state.inventory, state.entities) == ({}, [])
    assert game.run_lua("return #arena.surface().find_entities()") == 0


def test_without_a_body_its_actions_raise(game):
    game.reset(Scene(SIZE))
    with pytest.raises(GameError, match="Walk needs a scene with a character"):
        game.step(Walk(Direction.EAST), 0)


def test_only_rails_can_be_placed_diagonally(game):
    items = {"transport-belt": 1, "fast-transport-belt": 1, "rail": 2, CHEST: 1}
    game.reset(Scene(SIZE, inventory=items))
    assert_rejected(
        game, Place("fast-transport-belt", 5, 5, Direction.NORTHEAST), "cannot face there"
    )
    do(game, Place("transport-belt", 5, 5))
    upgrade = Place("fast-transport-belt", 5, 5, Direction.NORTHEAST, replace=True)
    assert_rejected(game, upgrade, "cannot face there")
    do(game, Place(CHEST, 8, 8, Direction.NORTHEAST))  # has no direction
    state = do(game, Place("straight-rail", 13, 13, Direction.SOUTHWEST))
    assert [e.direction for e in state.entities if e.name == "straight-rail"] == [2]


# Walking


def test_walking_has_the_speed_of_the_game_and_ends_with_the_step(game):
    start(game)
    assert position(do(game, Walk(Direction.EAST), 60)) == pytest.approx(
        (5.5 + 60 * 0.15, 5.5), abs=0.1
    )
    before = position(game.step(None, 0)[0])
    assert position(game.step(None, 60)[0]) == before
    x, y = position(do(game, Walk(Direction.SOUTHWEST), 60))
    assert (x < before[0] - 5, y > before[1] + 5) == (True, True)


def test_buildings_stop_a_walk(game):
    start(game, stone_wall=5)
    for y in range(3, 8):
        do(game, Place("stone-wall", 8, y))
    x, y = position(do(game, Walk(Direction.EAST), 120))
    assert (x, y) == (pytest.approx(8, abs=0.1), 5.5)


@pytest.mark.parametrize("ticks", [1, 300])
def test_the_edge_stops_a_walk(game, ticks):
    corners = {
        Direction.NORTHWEST: (0.5, 0.5),
        Direction.NORTHEAST: (SIZE - 0.5, 0.5),
        Direction.SOUTHEAST: (SIZE - 0.5, SIZE - 0.5),
        Direction.SOUTHWEST: (0.5, SIZE - 0.5),
    }
    for direction, corner in corners.items():
        start(game, at=(int(corner[0]), int(corner[1])) if ticks == 1 else (12, 12))
        assert position(do(game, Walk(direction), ticks)) == corner


# Crafting


def test_crafting_takes_time_and_makes_the_parts(game):
    start(game, iron_plate=2, copper_plate=3)
    state = do(game, Craft("electronic-circuit", 2))
    assert state.inventory == {}
    assert state.character.crafting == {"copper-cable": 3, "electronic-circuit": 2}
    # 3 x 0.5 s for the cables and 2 x 0.5 s for the circuits
    assert "electronic-circuit" not in game.step(None, 110)[0].inventory
    state = do(game, Walk(Direction.EAST), 60)
    assert (state.inventory, state.character.crafting) == ({"electronic-circuit": 2}, {})


def test_impossible_crafts_are_rejected(game):
    start(game, iron_plate=5, iron_ore=5)
    assert_rejected(game, Craft("iron-gear-wheel", 3), "not in inventory")
    assert_rejected(game, Craft("iron-gear-wheel", 0), "not in inventory")
    assert_rejected(game, Craft("iron-plate"), "cannot be made by hand")
    with pytest.raises(GameError, match="unknown recipe"):
        game.step(Craft("no-such-recipe"), 0)


# Combat


def test_equipping_moves_items_between_the_inventory_and_the_body(game):
    start(
        game,
        submachine_gun=1,
        shotgun=1,
        firearm_magazine=150,
        shotgun_shell=5,
        modular_armor=1,
        light_armor=1,
        coal=1,
    )
    assert_rejected(game, Equip("firearm-magazine"), "no gun")
    assert_rejected(game, Equip("coal"), "cannot be equipped")
    assert_rejected(game, Equip("pistol"), "not in inventory")
    do(game, Equip("submachine-gun"))
    assert_rejected(game, Equip("shotgun-shell"), "does not fit the gun")
    state = do(game, Equip("firearm-magazine", 7))
    assert state.character.equipment == {"submachine-gun": 1, "firearm-magazine": 7}
    assert do(game, Equip("firearm-magazine")).inventory["firearm-magazine"] == 50
    state = do(game, Equip("shotgun"))
    assert state.character.equipment == {"shotgun": 1}
    assert state.inventory["firearm-magazine"] == 150
    assert do(game, Equip("modular-armor")).character.equipment["modular-armor"] == 1
    # This armour adds ten slots. Without it, what is in them would fall to the ground.
    game.run_lua('while arena.inventory().insert("coal") > 0 do end')
    game.run_lua('arena.inventory().remove({ name = "coal", count = 5 * 50 })')
    for action in [Equip("light-armor"), Equip("modular-armor", 0)]:
        assert_rejected(game, action, "inventory full")


def test_what_equipping_replaces_must_fit_in_the_inventory(game):
    start(game, submachine_gun=1, shotgun=2, firearm_magazine=5)
    do(game, Equip("submachine-gun"))
    do(game, Equip("firearm-magazine"))
    game.run_lua('while arena.inventory().insert("coal") > 0 do end')
    assert_rejected(game, Equip("shotgun"), "inventory full")


def test_partly_used_ammunition_is_neither_refilled_nor_lost(game):
    start(game, submachine_gun=1, iron_plate=40, wooden_chest=1, iron_chest=1)
    do(game, Place(CHEST, 6, 5))  # next to the body
    game.run_lua("""
      arena.inventory().insert({ name = "firearm-magazine", count = 150, ammo = 3 })
      arena.entity_at(6, 5).insert({ name = "firearm-magazine", count = 120, ammo = 4 })
    """)
    rounds = """
      local total = 0
      local function add(inventory)
        for slot = 1, #inventory do
          local stack = inventory[slot]
          if stack.valid_for_read and stack.type == "ammo" then
            total = total + (stack.count - 1) * 10 + stack.ammo
          end
        end
      end
      add(arena.inventory())
      add(arena.character().get_inventory(defines.inventory.character_ammo))
      local chest = arena.entity_at(6, 5)
      if chest then
        add(chest.get_output_inventory())
      end
      return total
    """
    assert game.run_lua(rounds) == 1493 + 1194
    for action in [
        Equip("submachine-gun"),
        Equip("firearm-magazine", 7),
        Equip("firearm-magazine"),
        Place("iron-chest", 6, 5, replace=True),
        Equip("firearm-magazine", 30),
        Equip("firearm-magazine", 0),
        Equip("firearm-magazine"),
        Remove(6, 5),
        Equip("submachine-gun", 0),
    ]:
        do(game, action)
        assert game.run_lua(rounds) == 1493 + 1194, action
    do(game, Equip("submachine-gun"))
    do(game, Equip("firearm-magazine", 5))
    do(game, Craft("firearm-magazine", 10), 700)  # the game adds these to the partly used ones
    assert game.run_lua(rounds) == 1493 + 1194 + 100


def test_crafted_ammunition_can_be_taken_off_for_a_turret(game):
    start(game, submachine_gun=2, iron_plate=100, copper_plate=50, gun_turret=1)
    do(game, Equip("submachine-gun"))
    # The game puts these into the slots of the body.
    do(game, Craft("submachine-gun"), 1200)
    state = do(game, Craft("firearm-magazine", 3), 200)
    assert state.character.equipment == {"submachine-gun": 2, "firearm-magazine": 3}
    state = do(game, Equip("firearm-magazine", 0))
    assert state.inventory["firearm-magazine"] == 3
    do(game, Place("gun-turret", 7, 5))
    do(game, Insert("firearm-magazine", 3, 7, 5))
    state = do(game, Equip("submachine-gun", 0))
    assert (state.inventory["submachine-gun"], state.character.equipment) == (3, {})
    assert_rejected(game, Equip("submachine-gun", 0), "not equipped")


def test_shooting_uses_ammunition_and_hits_the_enemy_nearest_to_the_target(game):
    start(game, submachine_gun=1, firearm_magazine=1)
    game.run_lua(enemy(12, 5) + "\n" + enemy(5, 12).replace("local ", ""))
    assert_rejected(game, Shoot(12, 5), "no ammunition")
    do(game, Equip("submachine-gun"))
    do(game, Equip("firearm-magazine"))
    do(game, Shoot(12, 5), 20)
    health = enemy_health(game)
    assert (health["12"] < 200, health["5"]) == (True, 200)
    game.step(None, 60)
    assert enemy_health(game)["12"] == pytest.approx(health["12"], abs=1)  # it heals slowly
    state = do(game, Shoot(5, 12), 120)
    assert enemy_health(game)["5"] < 200
    assert state.character.equipment == {"submachine-gun": 1}  # ten rounds are gone


def test_shooting_has_a_range(game):
    start(game, at=(1, 1), submachine_gun=1, firearm_magazine=1)
    do(game, Equip("submachine-gun"))
    do(game, Equip("firearm-magazine"))
    game.run_lua(enemy(22, 22))
    state = do(game, Shoot(22, 22), 60)
    assert enemy_health(game) == {"22": 200}
    assert state.character.equipment["firearm-magazine"] == 1


# Driving


def test_driving(game):
    start(game, at=(5, 12), car=1, coal=5)
    do(game, Place("car", 7, 12))
    do(game, Insert("coal", 5, 7, 12))
    assert_rejected(game, Drive("accelerating"), "not in a vehicle")
    assert_rejected(game, LeaveVehicle(), "not in a vehicle")
    assert do(game, EnterVehicle(7, 12)).character.vehicle == "car"
    assert_rejected(game, EnterVehicle(7, 12), "in a vehicle")
    assert_rejected(game, Walk(Direction.EAST), "in a vehicle")
    assert_rejected(game, Remove(8, 13), "not removable")
    before = position(game.step(None, 0)[0])
    north = position(do(game, Drive("accelerating"), 40))
    assert (north[0], north[1] < before[1] - 3) == (before[0], True)
    turned = position(do(game, Drive("accelerating", "right"), 20))
    assert turned[0] > north[0]


@pytest.mark.parametrize("vehicle", ["car", "tank"])
def test_the_edge_stops_a_vehicle_and_the_driver_gets_out_inside(game, vehicle):
    start(game, at=(3, 9), coal=5, **{vehicle: 1})
    do(game, Place(vehicle, 0, 9))
    do(game, Insert("coal", 5, 0, 9))
    do(game, EnterVehicle(0, 9))
    state = do(game, Drive("accelerating"), 300)
    assert state.character.y == {"car": 1, "tank": 1.5}[vehicle]
    state = do(game, LeaveVehicle())
    x, y = position(state)
    assert state.character.vehicle is None
    assert (0.5 <= x < SIZE, 0.5 <= y < SIZE) == (True, True)
    assert position(do(game, Walk(Direction.SOUTHEAST), 30)) > (x + 1, y + 1)  # not stuck


def test_vehicles_end_their_drive(game):
    start(game, at=(5, 20), car=1, coal=5)
    do(game, Place("car", 7, 20))
    do(game, Insert("coal", 5, 7, 20))
    do(game, EnterVehicle(7, 20))
    speed = "return arena.character().vehicle.speed"
    do(game, Drive("accelerating"), 30)
    fast = game.run_lua(speed)
    rolling = position(game.step(None, 10)[0])
    assert 0 < game.run_lua(speed) < fast  # the pedal is up, but the car rolls on
    do(game, LeaveVehicle())
    [car] = game.step(None, 60)[0].entities
    assert (car.x, car.y) == (rolling[0] - 1, round(rolling[1] - 1))


def test_the_edge_takes_the_speed_of_a_car(game):
    start(game, at=(5, 5), car=1, coal=5)
    do(game, Place("car", 7, 5))
    do(game, Insert("coal", 5, 7, 5))
    do(game, EnterVehicle(7, 5))
    do(game, Drive("accelerating"), 300)
    assert do(game, Drive("reversing"), 20).character.y > 2


def test_the_edge_stops_other_vehicles_without_ending_the_server(game):
    start(game, at=(5, 5))
    game.run_lua("""
      local spidertron = arena.surface().create_entity({
        name = "spidertron", position = { 10, 10 }, force = arena.force(),
      })
      spidertron.set_driver(arena.character())
      spidertron.autopilot_destination = { 60, 10 }
    """)
    state, _ = game.step(None, 600)
    assert SIZE - 3 < state.character.x < SIZE
    assert do(game, LeaveVehicle()).character.vehicle is None


def test_vehicles_that_cannot_be_entered(game):
    start(game, car=1, wooden_chest=1)
    do(game, Place("car", 10, 5))
    do(game, Place(CHEST, 7, 5))
    assert_rejected(game, EnterVehicle(10, 5), "too far away")
    assert_rejected(game, EnterVehicle(7, 5), "no vehicle there")


def test_a_tank_shoots_with_the_gun_that_is_loaded(game):
    start(game, tank=1, firearm_magazine=10)
    do(game, Place("tank", 7, 5))
    do(game, EnterVehicle(7, 5))
    game.run_lua(enemy(16, 6))
    assert_rejected(game, Shoot(16, 6), "no ammunition")
    do(game, Insert("firearm-magazine", 10, 7, 5))
    do(game, Shoot(16, 6), 60)
    assert enemy_health(game).get("16", 0) < 200


# Everything together


def test_same_actions_give_the_same_result(game):
    actions = [
        Craft("iron-gear-wheel", 4),
        Walk(Direction.SOUTHEAST),
        Place("car", 9, 9),
        Insert("coal", 5, 9, 9),
        Walk(Direction.SOUTH),
        EnterVehicle(9, 9),
        *[Drive("accelerating", "left")] * 4,
        LeaveVehicle(),
        *[Walk(Direction.WEST)] * 3,
    ]

    def play():
        start(game, iron_plate=20, car=1, coal=5)
        return [game.step(action, 23) for action in actions]

    first = play()
    assert [rejected for _, rejected in first] == [None] * len(actions)
    start(game, at=(20, 20), coal=7)
    do(game, Walk(Direction.NORTH), 100)
    assert play() == first
