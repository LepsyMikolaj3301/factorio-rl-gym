-- Stop the vehicle and get out next to it.
return function(arena)
  local character = arena.character()
  local vehicle = character.vehicle
  if not vehicle then
    return "not in a vehicle"
  end
  if vehicle.type == "car" then -- not all vehicles have a speed that can be set
    vehicle.speed = 0 -- it could roll out of the arena
  end
  vehicle.set_driver(nil)
  local x, y, size = character.position.x, character.position.y, storage.size
  if x < 0.5 or y < 0.5 or x > size - 0.5 or y > size - 0.5 then
    -- The game put the character outside the arena.
    x, y = vehicle.position.x, vehicle.position.y
    local position = character.surface.find_non_colliding_position_in_box("character", {
      { math.max(0.5, x - 4), math.max(0.5, y - 4) },
      { math.min(size - 0.5, x + 4), math.min(size - 0.5, y + 4) },
    }, 0.5)
    character.teleport(position or { x, y })
  end
end
