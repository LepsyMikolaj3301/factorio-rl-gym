-- Get into the car or tank at (x, y).
return function(arena, action)
  local character = arena.character()
  if character.vehicle then
    return "in a vehicle"
  end
  if not arena.in_reach(action.x, action.y, character.prototype.enter_vehicle_distance) then
    return "too far away"
  end
  local vehicle = arena.entity_at(action.x, action.y)
  if not vehicle or vehicle.type ~= "car" then
    return "no vehicle there"
  end
  vehicle.set_driver(character)
end
