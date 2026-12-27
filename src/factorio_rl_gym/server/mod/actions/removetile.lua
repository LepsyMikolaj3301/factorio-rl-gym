-- Pick up the paving or landfill at the tile (x, y), which uncovers what was below it.
local items = require("items")

return function(arena, action)
  if not arena.contains(action.x, action.y, 1, 1) then
    return "outside the arena"
  end
  local tile = arena.surface().get_tile(action.x, action.y)
  if not tile.prototype.mineable_properties.minable or not tile.hidden_tile then
    return "nothing there"
  end
  local products = items.products(tile.prototype)
  if not items.fit(products) then
    return "inventory full"
  end
  if not items.set_tile(tile, tile.hidden_tile) then
    return "blocked"
  end
  items.give(products)
end
