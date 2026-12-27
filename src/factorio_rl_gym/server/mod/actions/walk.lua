-- Walk in `direction` during this step.
return function(arena, action)
  local character = arena.character()
  if character.vehicle then
    return "in a vehicle"
  end
  character.walking_state = { walking = true, direction = action.direction }
end
