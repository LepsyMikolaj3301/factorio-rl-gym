-- Choose what the assembling machine at (x, y) makes. Without `recipe`, nothing.
local items = require("items")

return function(arena, action)
  local entity = arena.entity_at(action.x, action.y)
  if not entity then
    return "nothing there"
  end
  local name = action.recipe
  local recipe = name and (arena.force().recipes[name] or error("unknown recipe: " .. name))
  local prototype = entity.prototype
  if entity.type ~= "assembling-machine" or prototype.fixed_recipe then
    return "has no choice of recipe"
  end
  if
    recipe
    and not (
      recipe.enabled
      and prototype.crafting_categories[recipe.category]
      and #recipe.ingredients <= prototype.ingredient_count
    )
  then
    return "recipe not available"
  end
  local current = entity.get_recipe()
  if name == (current and current.name) then
    return
  end
  if not items.fit(items.of(entity)) then
    return "inventory full"
  end
  items.clear_recipe(entity)
  items.give(entity.set_recipe(name))
end
