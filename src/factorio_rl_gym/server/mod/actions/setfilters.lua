-- Set which items the inserter at (x, y) moves, or with `blacklist` does not move.
return function(arena, action)
  local entity = arena.entity_at(action.x, action.y)
  if not entity then
    return "nothing there"
  end
  for _, item in pairs(action.items) do
    if not prototypes.item[item] then
      error("unknown item: " .. item)
    end
  end
  if entity.type ~= "inserter" or entity.filter_slot_count == 0 then
    return "has no filters"
  end
  if #action.items > entity.filter_slot_count then
    return "too many filters"
  end
  for index = 1, entity.filter_slot_count do
    entity.set_filter(index, action.items[index])
  end
  entity.use_filters = #action.items > 0
  entity.inserter_filter_mode = action.blacklist and "blacklist" or "whitelist"
end
