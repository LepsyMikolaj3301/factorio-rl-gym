-- Repair the entity at (x, y) as far as the repair packs in the inventory last.
return function(arena, action)
  local entity = arena.entity_at(action.x, action.y)
  if not entity then
    return "nothing there"
  end
  if not entity.health or entity.health >= entity.max_health then
    return "not damaged"
  end
  local pack = arena.inventory().find_item_stack("repair-pack")
  if not pack then
    return "not in inventory"
  end
  -- Health restored per unit of durability, the same as when a robot repairs.
  local rate = pack.prototype.speed * entity.prototype.repair_speed_modifier
  while pack and entity.health < entity.max_health do
    local used = math.min(pack.durability, math.ceil((entity.max_health - entity.health) / rate))
    entity.health = entity.health + used * rate
    pack.drain_durability(used)
    pack = arena.inventory().find_item_stack("repair-pack")
  end
end
