-- Put on a gun, ammunition or armour from the inventory. What it replaces goes to the inventory.
local items = require("items")

local slots = {
  gun = defines.inventory.character_guns,
  ammo = defines.inventory.character_ammo,
  armor = defines.inventory.character_armor,
}

return function(arena, action)
  local character, inventory = arena.character(), arena.inventory()
  local stack = inventory.find_item_stack(action.item)
  if not stack or action.count and action.count < 1 then
    return "not in inventory"
  end
  local kind = stack.type
  if not slots[kind] then
    return "cannot be equipped"
  end
  local gun = character.get_inventory(slots.gun)[1]
  -- There are three slots for guns, each with one for its ammunition. Only the first is used.
  local ammo = character.get_inventory(slots.ammo)[1]
  local slot = character.get_inventory(slots[kind])[1]
  if kind == "ammo" and not gun.valid_for_read then
    return "no gun"
  elseif kind == "ammo" and not slot.can_set_stack({ name = action.item }) then
    return "does not fit the gun"
  end

  local replaced = { slot, kind == "gun" and ammo or nil }
  local list = {}
  for _, old in pairs(replaced) do
    if old.valid_for_read then
      list[#list + 1] = { name = old.name, count = old.count }
      -- Some armour adds slots to the inventory. What is in them would fall to the ground.
      local bonus = kind == "armor" and old.prototype.get_inventory_size_bonus() or 0
      if bonus > 0 and inventory.count_empty_stacks() <= bonus then
        return "inventory full"
      end
    end
  end
  if not items.fit(list) then
    return "inventory full"
  end
  for index = #replaced, 1, -1 do -- a gun cannot be changed while it is loaded
    if replaced[index].valid_for_read then
      items.move(replaced[index], replaced[index].count, arena.inventory())
    end
  end

  local left = kind == "ammo" and (action.count or math.huge) or 1
  while left > 0 do
    stack = arena.inventory().find_item_stack(action.item)
    local room = prototypes.item[action.item].stack_size - (slot.valid_for_read and slot.count or 0)
    if not stack or room == 0 then
      break
    end
    local count = math.min(left, room, stack.count)
    slot.transfer_stack(stack, count)
    left = left - count
  end
end
