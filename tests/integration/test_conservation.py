"""Random play neither creates nor loses items. Agents would find and exploit it."""

from dataclasses import replace

import numpy as np
import pytest

from factorio_rl_gym.game import (
    Action,
    CopySettings,
    Craft,
    Direction,
    Equip,
    Game,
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
    State,
    Take,
    View,
)

pytestmark = pytest.mark.live

SIZE = 12
BUILDINGS = {
    "assembling-machine-2": 2,
    "assembling-machine-3": 1,
    "electric-furnace": 1,
    "steel-furnace": 1,
    "steel-chest": 1,
    "transport-belt": 6,
    "fast-transport-belt": 3,
    "underground-belt": 2,
    "splitter": 1,
    "inserter": 2,
    "fast-inserter": 1,
    "medium-electric-pole": 2,
    "gun-turret": 1,
    "small-lamp": 1,
    "iron-chest": 1,
    "storage-tank": 1,
    "pipe": 1,
}
TILES = {"stone-path": "stone-brick", "concrete": "concrete", "landfill": "landfill"}
ITEMS = {"iron-plate": 300, "speed-module": 3, "iron-ore": 20, "repair-pack": 2}
RECIPES = ["iron-gear-wheel", "firearm-magazine", "iron-chest", None, "plastic-bar", "iron-plate"]

# Used magazines and a damaged chest must not become new.
PREPARE = """
return function(arena)
  local surface, inventory = arena.surface(), arena.inventory()
  inventory.insert({ name = "firearm-magazine", count = 9, ammo = 3 })
  inventory.insert({ name = "iron-chest", count = 2, health = 0.5 })
  for name, position in pairs({
    substation = { 1, 1 }, ["electric-energy-interface"] = { 1, 3 },
  }) do
    local entity = surface.create_entity({
      name = name, position = position, force = arena.force(),
    })
    entity.minable_flag = false
  end
  local water = {}
  for x = 7, 9 do
    water[#water + 1] = { name = "water", position = { x, 0 } }
  end
  surface.set_tiles(water)
  surface.create_entity({ name = "tree-01", position = { 10.5, 10.5 } })
end
"""

# Everything is counted in the items it can be turned back into, so crafting changes nothing.
TOTALS = """
return function(arena)
  local surface, total = arena.surface(), {}
  local plates = {
    ["iron-ore"] = 1, ["steel-plate"] = 5,
    ["iron-gear-wheel"] = 2, ["firearm-magazine"] = 4, ["iron-chest"] = 8,
  }
  local function count(name, amount)
    if plates[name] then
      name, amount = "iron-plate", amount * plates[name]
    end
    total[name] = (total[name] or 0) + amount
  end
  local function add(stack)
    if stack.valid_for_read then
      local left = 1
      if stack.type == "ammo" then
        left = stack.ammo / stack.prototype.magazine_size
      elseif stack.type == "repair-tool" then
        left = stack.durability / stack.prototype.get_durability()
      end
      count(stack.name, stack.count - 1 + left)
    end
  end
  local function add_inventory(inventory)
    for slot = 1, #inventory do
      add(inventory[slot])
    end
  end

  local character = arena.character()
  if character then
    for _, entry in pairs(character.crafting_queue or {}) do
      for _, ingredient in pairs(prototypes.recipe[entry.recipe].ingredients) do
        count(ingredient.name, ingredient.amount * entry.count)
      end
    end
  else
    add_inventory(arena.inventory())
  end
  for _, entity in pairs(surface.find_entities_filtered({ force = { "player", "neutral" } })) do
    if entity.type == "item-entity" then
      add(entity.stack)
    elseif entity.type == "resource" then
      count(entity.name, entity.amount)
    elseif entity.type == "tree" then
      count("wood", 4)
    elseif entity.type ~= "corpse" and entity ~= character then -- a tree leaves a stump
      count(entity.name, 1)
    end
    for index = 1, entity.get_max_inventory_index() do
      add_inventory(entity.get_inventory(index) or {})
    end
    if entity.type == "inserter" then
      add(entity.held_stack)
    end
    if entity.prototype.belt_speed then
      for line = 1, entity.get_max_transport_line_index() do
        for _, item in pairs(entity.get_transport_line(line).get_detailed_contents()) do
          add(item.stack)
        end
      end
    end
    if entity.type == "assembling-machine" or entity.type == "furnace" then
      local recipe = entity.crafting_progress > 0 and entity.get_recipe()
      for _, ingredient in pairs(recipe and recipe.ingredients or {}) do
        count(ingredient.name, ingredient.amount)
      end
    end
  end
  local paving = { ["stone-path"] = "stone-brick", concrete = "concrete", landfill = "landfill" }
  for _, tile in pairs(surface.find_tiles_filtered({
    name = { "stone-path", "concrete", "landfill" },
  })) do
    count(paving[tile.name], 1)
    if tile.hidden_tile == "landfill" then
      count("landfill", 1)
    end
  end
  total.fluid = 0
  for _, entity in pairs(surface.find_entities_filtered({ name = { "storage-tank", "pipe" } })) do
    for _, amount in pairs(entity.get_fluid_contents()) do
      total.fluid = total.fluid + amount
    end
  end
  return total
end
"""

# Fills a tank and a pipe that it reaches when it turns. Leaves no empty slot in the inventory.
FILL = """
arena.entity_at(3, 8).insert_fluid({ name = "water", amount = 1000 })
arena.entity_at(6, 8).insert_fluid({ name = "crude-oil", amount = 50 })
local inventory = arena.inventory()
inventory.sort_and_merge()
if arena.character() then
  inventory.insert({ name = "wood", count = 100 * inventory.count_empty_stacks() })
else
  inventory.resize(#inventory - inventory.count_empty_stacks())
end
"""

SCENE = Scene(
    SIZE,
    resources=[ResourcePatch("iron-ore", 0, 10, 3, 2, amount=20)],
    inventory=BUILDINGS | ITEMS | dict.fromkeys(TILES.values(), 3),
    lua=PREPARE,
)


START = [
    Place("assembling-machine-2", 3, 2),
    SetRecipe(3, 2, "firearm-magazine"),
    Insert("iron-plate", 20, 3, 2),
    Place("steel-chest", 7, 3),
    Place("iron-chest", 9, 3),
    Place("iron-chest", 9, 5),
    Place("storage-tank", 3, 8),
    Place("pipe", 6, 8),
    Place("inserter", 6, 3, Direction.EAST),
    Insert("iron-plate", 60, 7, 3),
    Place("splitter", 4, 6),
    Place("gun-turret", 7, 6),
    Insert("firearm-magazine", 9, 7, 6),
    Place("medium-electric-pole", 6, 6),
]


# With a body, these too. Items that vehicles burn and guns shoot are gone, as in the game.
EQUIPMENT = {
    "submachine-gun": 1,
    "shotgun": 1,
    "shotgun-shell": 3,
    "modular-armor": 1,
    "light-armor": 1,
}


def random_action(rng: np.random.Generator, state: State) -> Action:
    def pick(options):
        options = list(options)
        return options[rng.integers(len(options))]

    def at(kind=""):
        """Mostly the tile of an entity whose name contains `kind`, or any tile."""
        found = [entity for entity in state.entities if kind in entity.name]
        if found and rng.random() < 0.8:
            entity = pick(found)
            return entity.x, entity.y
        x, y = rng.integers(-1, SIZE + 1, 2)
        return int(x), int(y)

    def anywhere():
        return (int(value) for value in rng.integers(-1, SIZE + 1, 2))

    direction = pick([Direction.NORTH, Direction.EAST, Direction.SOUTH, Direction.WEST])
    replace = pick([True, False])
    carried = pick(state.inventory)
    inside = pick([item for entity in state.entities for item in entity.items] or [carried])
    count = int(rng.integers(1, 40))
    side = pick(["left", "none", "right"])
    actions = [
        lambda: Place(pick(BUILDINGS), *anywhere(), direction, type=pick(["output", None])),
        lambda: Place(pick(BUILDINGS), *at(), direction, replace=True),
        lambda: Place(pick(["transport-belt", "splitter"]), *at("belt"), direction, replace),
        lambda: Place(f"assembling-machine-{pick([2, 3])}", *at("assembling"), replace=replace),
        lambda: Remove(*at()),
        lambda: Insert(carried, count, *at()),
        lambda: Insert("iron-plate", count, *at("chest")),
        lambda: Insert("firearm-magazine", count, *at("turret")),
        lambda: Insert(pick(["iron-plate", "speed-module"]), count, *at("assembling")),
        lambda: Take(*at()),
        lambda: Take(*at(), inside, count),
        lambda: Take(*at("chest"), count=count),
        lambda: Rotate(*at(), direction),
        lambda: Repair(*at("chest")),
        lambda: SetRecipe(*at("assembling"), pick(RECIPES)),
        lambda: SetFilters(*at("inserter"), [carried] * int(rng.integers(8)), replace),
        lambda: SetSplitter(*at("splitter"), side, side, pick([None, carried])),
        lambda: LimitSlots(*at("chest"), pick([None, 0, 3, 100])),
        lambda: CopySettings(*at("assembling"), *at("assembling")),
        lambda: SetWire(*at("pole"), *at(), pick(["copper", "red", "green"]), replace),
        lambda: Mine(*pick([(0, 10), (2, 11), (10, 10), (5, 11)]), count),
        lambda: PlaceTile(pick(TILES), pick(range(7, 11)), pick([0, 1])),
        lambda: RemoveTile(pick(range(7, 11)), pick([0, 1])),
    ]
    if state.character and rng.random() < 0.3:
        actions = [
            lambda: Craft(
                pick(["iron-gear-wheel", "firearm-magazine", "iron-chest"]), pick([1, 9])
            ),
            lambda: Equip(pick([*EQUIPMENT, "firearm-magazine"]), pick([None, 2, 0])),
        ]
    return pick(actions)()


def play(game: Game, scene: Scene, seed: int, steps: int) -> set[str]:
    """Return the names of the actions that succeeded at least once."""
    rng = np.random.default_rng(seed)
    game.reset(scene, View(lua=TOTALS))
    for action in START:
        assert game.step(action, 0)[1] is None, action
    game.run_lua(FILL)
    state, _ = game.step(None, 0)
    packs = state.custom.pop("repair-pack")
    fluid = state.custom.pop("fluid")
    totals = state.custom
    succeeded = set()
    for _ in range(steps):
        action = random_action(rng, state)
        after, rejected = game.step(action, 0)
        packs_after = after.custom.pop("repair-pack", 0)
        fluid_after = after.custom.pop("fluid")
        assert after.custom == pytest.approx(totals), (seed, action, rejected)
        if rejected:
            assert (after.inventory, after.entities) == (state.inventory, state.entities), action
            assert fluid_after == pytest.approx(fluid), action
        else:
            succeeded.add(type(action).__name__)
        if rejected or not isinstance(action, Repair):
            assert packs_after == pytest.approx(packs), action
        packs = packs_after
        state, _ = game.step(None, 7)
        state.custom.pop("repair-pack", 0)
        fluid = state.custom.pop("fluid")
        assert state.custom == pytest.approx(totals), (seed, action, "while the game ran")
    return succeeded


BODY_ACTIONS = {"Craft", "Drive", "EnterVehicle", "Equip", "LeaveVehicle", "Shoot", "Walk"}


def test_random_play_conserves_items(live_server):
    game = Game(live_server.connect())
    succeeded = play(game, SCENE, seed=2, steps=300)
    built_in = {cls.__name__ for cls in Action.__subclasses__() if cls.lua is None}
    assert succeeded == built_in - BODY_ACTIONS
    game.close()


def test_random_play_with_a_body_conserves_items(live_server):
    game = Game(live_server.connect())
    scene = replace(SCENE, character=(2, 9), inventory={**SCENE.inventory, **EQUIPMENT})
    succeeded = play(game, scene, seed=2, steps=300)
    assert {"Craft", "Equip", "Insert", "Take", "Remove", "Place", "Mine"} <= succeeded
    game.close()
