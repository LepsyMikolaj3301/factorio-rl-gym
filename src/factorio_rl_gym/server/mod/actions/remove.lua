-- Pick up the entity at (x, y) and everything inside it.
local items = require("items")

return function(arena, action)
  local entity = arena.entity_at(action.x, action.y)
  if not entity then
    return "nothing there"
  end
  if not entity.minable then
    return "not removable"
  end
  -- Without enough room, the game would take a part and could drop the rest.
  if not items.fit(items.of(entity)) then
    return "inventory full"
  end
  entity.mine({ inventory = arena.inventory(), force = false })
end
