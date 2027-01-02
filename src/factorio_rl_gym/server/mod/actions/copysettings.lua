-- Copy recipe, filters, slot limit and other settings from (x, y) to (to_x, to_y).
local items = require("items")

-- What the game can copy from an assembling machine besides another one.
local from_machine = { inserter = true, ["logistic-container"] = true }

return function(arena, action)
  local source = arena.entity_at(action.x, action.y)
  local target = arena.entity_at(action.to_x, action.to_y)
  if not source or not target then
    return "nothing there"
  end
  local machine = source.type == "assembling-machine"
  if source.type ~= target.type and not (machine and from_machine[target.type]) then
    return "not compatible"
  end
  if machine and target.type == source.type then
    local old, new = target.get_recipe(), source.get_recipe()
    if new and not target.prototype.crafting_categories[new.category] then
      return "not compatible"
    end
    if (old and old.name) ~= (new and new.name) then
      if not items.fit(items.of(target)) then
        return "inventory full"
      end
      items.clear_recipe(target)
    end
  end
  items.give(target.copy_settings(source))
end
