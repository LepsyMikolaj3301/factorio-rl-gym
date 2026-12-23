-- Place an entity from the inventory with its top-left tile at (x, y).
return function(arena, action)
  local prototype = prototypes.entity[action.name] or error("unknown entity: " .. action.name)
  local item = (prototype.items_to_place_this or {})[1]
    or error("entity cannot be placed: " .. action.name)
  local width, height = prototype.tile_width, prototype.tile_height
  if action.direction % 8 == 4 then
    width, height = height, width
  end

  if arena.inventory().get_item_count(item.name) < item.count then
    return "not in inventory"
  end
  if not arena.contains(action.x, action.y, width, height) then
    return "outside the arena"
  end
  local entity = {
    name = action.name,
    position = { action.x + width / 2, action.y + height / 2 },
    direction = action.direction,
    force = arena.force(),
    build_check_type = defines.build_check_type.manual,
  }
  if not arena.surface().can_place_entity(entity) then
    return "blocked"
  end
  local created = arena.surface().create_entity(entity)
  if not created then
    return "blocked"
  end
  -- The game moves some entities, such as rails, onto a coarser grid.
  if created.position.x ~= entity.position[1] or created.position.y ~= entity.position[2] then
    created.destroy()
    return "not aligned"
  end
  arena.inventory().remove({ name = item.name, count = item.count })
end
