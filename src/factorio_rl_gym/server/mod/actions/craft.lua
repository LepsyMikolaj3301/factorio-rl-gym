-- Start to make a recipe by hand `count` times, after what is already being made.
return function(arena, action)
  local character = arena.character()
  local recipe = arena.force().recipes[action.recipe] or error("unknown recipe: " .. action.recipe)
  if not recipe.enabled or not character.prototype.crafting_categories[recipe.category] then
    return "cannot be made by hand"
  end
  if action.count < 1 or character.get_craftable_count(recipe) < action.count then
    return "not in inventory"
  end
  character.begin_crafting({ recipe = recipe, count = action.count, silent = true })
end
