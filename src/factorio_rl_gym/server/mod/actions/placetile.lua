-- Cover the tile (x, y) with a tile from the inventory, such as landfill or concrete.
local items = require("items")

-- Whether the item may be used on `tile`: landfill only on water, concrete only on land.
local function allowed(rule, tile)
  for layer in pairs(rule.condition.layers) do
    if tile.collides_with(layer) ~= rule.invert then
      return false
    end
  end
  for _, prototype in pairs(rule.tile_condition) do
    if prototype.name == tile.name then
      return true
    end
  end
  return #rule.tile_condition == 0
end

return function(arena, action)
  local new = prototypes.tile[action.name] or error("unknown tile: " .. action.name)
  local item = (new.items_to_place_this or {})[1]
    or error("tile cannot be placed: " .. action.name)
  if arena.inventory().get_item_count(item.name) < item.count then
    return "not in inventory"
  end
  if not arena.contains(action.x, action.y, 1, 1) then
    return "outside the arena"
  end
  local tile = arena.surface().get_tile(action.x, action.y)
  local old = tile.prototype
  if old.name == new.name then
    return "already there"
  end
  if not allowed(prototypes.item[item.name].place_as_tile_result, tile) then
    return "blocked"
  end
  -- Concrete covers landfill, but takes the place of other paving.
  local returned = {}
  if old.mineable_properties.minable and old.is_foundation == new.is_foundation then
    returned = items.products(old)
  end
  if not items.fit(returned) then
    return "inventory full"
  end
  if not items.set_tile(tile, new.name) then
    return "blocked"
  end
  arena.inventory().remove({ name = item.name, count = item.count })
  items.give(returned)
end
