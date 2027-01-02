-- Mine ore, a tree or a rock at (x, y) by hand up to `count` times, or pick up an item there.
local items = require("items")

return function(arena, action)
  if arena.entity_at(action.x, action.y) then
    return "blocked"
  end
  local entity
  for _, found in
    pairs(arena.surface().find_entities_filtered({
      area = { { action.x + 0.01, action.y + 0.01 }, { action.x + 0.99, action.y + 0.99 } },
      type = { "resource", "tree", "simple-entity", "item-entity" },
    }))
  do
    -- Ore is below everything else.
    if found.minable and (not entity or entity.type == "resource") then
      entity = found
    end
  end
  if not entity or not arena.contains(action.x, action.y, 1, 1) then
    return "nothing there"
  end
  if action.count < 1 then
    return "nothing to mine"
  end
  local products = items.products(entity.prototype)
  if entity.type == "item-entity" then
    products = { { name = entity.stack.name, count = entity.stack.count } }
  elseif entity.prototype.mineable_properties.required_fluid or #products == 0 then
    return "cannot be mined by hand"
  end
  for mined = 1, action.count do
    if not items.fit(products) then
      return mined == 1 and "inventory full" or nil
    end
    entity.mine({ inventory = arena.inventory() })
    if not entity.valid then
      return
    end
  end
end
