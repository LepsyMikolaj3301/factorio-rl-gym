-- Connect or disconnect a wire between the entities at (x, y) and (to_x, to_y).
local ids = defines.wire_connector_id

-- Entities with two sides are wired from the output of the first to the input of the second.
local connectors = {
  copper = { from = { ids.power_switch_right_copper, ids.pole_copper }, to = ids.pole_copper },
  red = { from = { ids.combinator_output_red, ids.circuit_red }, to = ids.circuit_red },
  green = { from = { ids.combinator_output_green, ids.circuit_green }, to = ids.circuit_green },
}

return function(arena, action)
  local wire = connectors[action.wire] or error("unknown wire: " .. action.wire)
  local first = arena.entity_at(action.x, action.y)
  local second = arena.entity_at(action.to_x, action.to_y)
  if not first or not second then
    return "nothing there"
  end
  local from = first.get_wire_connector(wire.from[1], true)
    or first.get_wire_connector(wire.from[2], true)
  local to = second.get_wire_connector(wire.to, true)
  if not from or not to or first == second then
    return "cannot be wired"
  end
  if not action.connected then
    return not from.disconnect_from(to) and "not connected" or nil
  end
  if from.is_connected_to(to) then
    return "already connected"
  end
  return not from.connect_to(to) and "out of reach" or nil
end
