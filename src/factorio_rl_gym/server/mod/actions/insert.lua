-- Move up to `count` items from the inventory into the entity at (x, y).
return function(arena, action)
  local entity = arena.entity_at(action.x, action.y)
  if not entity then
    return "nothing there"
  end
  local count = math.min(action.count, arena.inventory().get_item_count(action.item))
  if count < 1 then
    return "not in inventory"
  end
  local inserted = entity.insert({ name = action.item, count = count })
  if inserted == 0 then
    return "not accepted"
  end
  arena.inventory().remove({ name = action.item, count = inserted })
end
