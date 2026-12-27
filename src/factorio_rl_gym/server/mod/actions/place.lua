-- Place an entity from the inventory with its top-left tile at (x, y).
local items = require("items")

-- All items that could come out of what covers a rectangle of tiles.
local function contents(arena, x, y, width, height)
  local list = {}
  local area = { { x + 0.1, y + 0.1 }, { x + width - 0.1, y + height - 0.1 } }
  for _, entity in pairs(arena.entities(area)) do
    for _, item in pairs(items.of(entity)) do
      list[#list + 1] = item
    end
  end
  return list
end

return function(arena, action)
  local prototype = prototypes.entity[action.name] or error("unknown entity: " .. action.name)
  local item = (prototype.items_to_place_this or {})[1]
    or error("entity cannot be placed: " .. action.name)
  local width, height = arena.size_of(prototype, action.direction)

  local surface, inventory = arena.surface(), arena.inventory()
  if inventory.get_item_count(item.name) < item.count then
    return "not in inventory"
  end
  if not arena.contains(action.x, action.y, width, height) then
    return "outside the arena"
  end
  -- The game would turn it to a direction that it can face. Only some rail entities have diagonals.
  if
    action.direction % 4 ~= 0
    and prototype.supports_direction
    and not prototype.has_flag("building-direction-8-way")
    and not prototype.has_flag("building-direction-16-way")
  then
    return "cannot face there"
  end
  local entity = {
    name = action.name,
    position = { action.x + width / 2, action.y + height / 2 },
    direction = action.direction,
    force = arena.force(),
    build_check_type = defines.build_check_type.manual,
    type = action.type,
    item = inventory.find_item_stack(item.name), -- a damaged item makes a damaged entity
  }
  local character
  if action.replace and surface.can_fast_replace(entity) then
    if not items.fit(contents(arena, action.x, action.y, width, height)) then
      return "inventory full"
    end
    -- The game gives the old entity, and what does not fit into the new one, to a character.
    character = surface.create_entity({
      name = "character",
      position = { -5, -5 },
      force = arena.force(),
    })
    character.character_inventory_slots_bonus = 200
    entity.fast_replace = true
    entity.character = character
  elseif not surface.can_place_entity(entity) then
    return "blocked"
  end
  local created = surface.create_entity(entity)
  -- The game moves some entities, such as rails, onto a coarser grid.
  local aligned = created
    and created.position.x == entity.position[1]
    and created.position.y == entity.position[2]
  if aligned then
    inventory.remove({ name = item.name, count = item.count })
  elseif created then
    created.destroy()
  end
  if character then
    -- Weapons, ammunition and armor go to slots of their own.
    for index = 1, character.get_max_inventory_index() do
      items.collect(character.get_inventory(index) or {})
    end
    character.destroy()
  end
  if not aligned then
    return created and "not aligned" or "blocked"
  end
  script.raise_script_built({ entity = created })
end
