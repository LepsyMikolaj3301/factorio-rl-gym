-- Let inserters fill only the first `slots` slots of the chest at (x, y). Without `slots`, all.
return function(arena, action)
  local entity = arena.entity_at(action.x, action.y)
  if not entity then
    return "nothing there"
  end
  local inventory = entity.get_output_inventory()
  if not inventory or not inventory.supports_bar() then
    return "has no slot limit"
  end
  inventory.set_bar(action.slots and math.max(0, math.min(action.slots, #inventory)) + 1)
end
