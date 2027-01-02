-- Take items out of the entity at (x, y). Without `item`, only from its output, such as the plates
-- in a furnace, the contents of a chest or what lies on a belt.
local items = require("items")

return function(arena, action)
  local entity = arena.entity_at(action.x, action.y)
  if not entity then
    return "nothing there"
  end
  if action.item and not prototypes.item[action.item] then
    error("unknown item: " .. action.item)
  end
  local inventory = arena.inventory()
  local left = action.count or math.huge
  local found, taken = false, false
  local function take(stack)
    if left < 1 or not stack.valid_for_read or action.item and stack.name ~= action.item then
      return
    end
    found = true
    -- What leaves a belt cannot go back.
    if inventory.can_insert(stack) then
      local moved = items.move(stack, math.min(left, stack.count), inventory)
      left = left - moved
      taken = taken or moved > 0
    end
  end

  if entity.prototype.belt_speed then
    for line = 1, entity.get_max_transport_line_index() do
      local contents = entity.get_transport_line(line).get_detailed_contents()
      for index = #contents, 1, -1 do -- taking an item moves up those behind it
        take(contents[index].stack)
      end
    end
  end
  local output = entity.get_output_inventory()
  for index = 1, entity.get_max_inventory_index() do
    local source = entity.get_inventory(index)
    if source and (action.item or output and source == output) then
      for slot = 1, #source do
        take(source[slot])
      end
    end
  end
  if not taken then
    return found and "inventory full" or "nothing to take"
  end
end
