-- Shoot during this step at the enemy in range that is nearest to (x, y), also from a vehicle.
return function(arena, action)
  local character = arena.character()
  local vehicle = character.vehicle
  local ammo = vehicle and vehicle.get_inventory(defines.inventory.car_ammo)
    or character.get_inventory(defines.inventory.character_ammo)
  for index = 1, #ammo do
    if ammo[index].valid_for_read then
      (vehicle or character).selected_gun_index = index
      character.shooting_state = {
        state = defines.shooting.shooting_enemies,
        position = { action.x, action.y },
      }
      return
    end
  end
  return "no ammunition"
end
