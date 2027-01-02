-- Set the preferred sides of the splitter at (x, y), and the item that goes to the output side.
return function(arena, action)
  local entity = arena.entity_at(action.x, action.y)
  if not entity then
    return "nothing there"
  end
  if action.filter and not prototypes.item[action.filter] then
    error("unknown item: " .. action.filter)
  end
  if entity.type ~= "splitter" then
    return "not a splitter"
  end
  if action.filter and action.output == "none" then
    return "a filter needs an output side"
  end
  entity.splitter_input_priority = action.input
  entity.splitter_output_priority = action.output
  entity.splitter_filter = action.filter
end
