-- Pick up the entity at (x, y) and everything inside it.
return function(arena, action)
  local entity = arena.entity_at(action.x, action.y)
  if not entity then
    return "nothing there"
  end
  if not entity.mine({ inventory = arena.inventory(), force = false }) then
    return "inventory full"
  end
end
