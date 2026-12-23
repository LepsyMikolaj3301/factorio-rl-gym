-- Take everything from the output of the entity at (x, y), for example a furnace or a chest.
return function(arena, action)
  local entity = arena.entity_at(action.x, action.y)
  if not entity then
    return "nothing there"
  end
  local output = entity.get_output_inventory()
  if not output or output.is_empty() then
    return "nothing to take"
  end
  for index = 1, #output do
    local stack = output[index]
    if stack.valid_for_read then
      local taken = arena.inventory().insert(stack)
      if taken == 0 then
        return "inventory full"
      end
      stack.count = stack.count - taken
    end
  end
end
