-- Turn the entity at (x, y) to face `direction`.
return function(arena, action)
  local entity = arena.entity_at(action.x, action.y)
  if not entity then
    return "nothing there"
  end
  local turn = (action.direction - entity.direction) % 16
  if turn == 0 then
    return
  end
  -- Turn at once or not at all: every direction on the way could mix the fluids of other pipes and
  -- move items on belts. So these limits of the game have to be known in advance.
  local reverses = entity.prototype.belt_speed and entity.type ~= "transport-belt"
  local half_turns = reverses or entity.tile_width ~= entity.tile_height
  local two_directions = entity.type == "storage-tank" or entity.type == "gate"
  if turn % 4 ~= 0 or half_turns and turn ~= 8 or two_directions and action.direction >= 8 then
    return "cannot face there"
  end
  if reverses then
    entity.rotate() -- also switches the other end of an underground belt
  else
    entity.direction = action.direction
  end
  -- The game ignores directions that an entity does not have.
  if entity.direction ~= action.direction then
    return "cannot face there"
  end
end
