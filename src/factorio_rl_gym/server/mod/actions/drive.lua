-- Accelerate, brake or reverse, and steer, during this step. Afterwards the vehicle rolls on.
return function(arena, action)
  local character = arena.character()
  if not character.vehicle then
    return "not in a vehicle"
  end
  character.riding_state = {
    acceleration = defines.riding.acceleration[action.pedal]
      or error("unknown pedal: " .. action.pedal),
    direction = defines.riding.direction[action.steer] or error("unknown side: " .. action.steer),
  }
end
