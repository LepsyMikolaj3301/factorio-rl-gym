-- Move up to `count` items from the inventory into the entity at (x, y).
local items = require("items")

return function(arena, action)
  local entity = arena.entity_at(action.x, action.y)
  if not entity then
    return "nothing there"
  end
  local inventory = arena.inventory()
  if action.count < 1 or inventory.get_item_count(action.item) == 0 then
    return "not in inventory"
  end
  local left = action.count
  while left > 0 do
    local stack = inventory.find_item_stack(action.item)
    local moved = stack and items.move(stack, left, entity) or 0
    if moved == 0 then
      break
    end
    left = left - moved
  end
  if left == action.count then
    return "not accepted"
  end
end
