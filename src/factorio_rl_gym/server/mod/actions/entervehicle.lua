-- Get into the car or tank at (x, y).
return function(arena, action)
  local character = arena.character()
  if character.vehicle then
    return "in a vehicle"
  end
  local vehicle = arena.entity_at(action.x, action.y)
  if not vehicle or vehicle.type ~= "car" then
    return "no vehicle there"
  end
  local left, top, width, height = arena.tiles(vehicle)
  local distance = character.prototype.enter_vehicle_distance
  if not arena.in_reach(left, top, distance, width, height) then
    return "too far away"
  end
  vehicle.set_driver(character)
end
