-- Turn the entity at (x, y) to face `direction`.
return function(arena, action)
  local entity = arena.entity_at(action.x, action.y)
  if not entity then
    return "nothing there"
  end
  -- Splitters and underground belts only turn around. Trying would already move their items.
  if
    entity.prototype.belt_speed
    and entity.type ~= "transport-belt"
    and (action.direction - entity.direction) % 8 ~= 0
  then
    return "cannot face there"
  end
  -- Turning step by step, as players do, also switches both ends of an underground belt. An
  -- entity that cannot face `direction` ends up as it was.
  local start = entity.direction
  while entity.direction ~= action.direction do
    if not entity.rotate() or entity.direction == start then
      return "cannot face there"
    end
  end
end
