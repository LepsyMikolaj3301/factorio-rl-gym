-- Put on a gun, ammunition or armour from the inventory. What it replaces goes to the inventory.
-- With a `count` of 0, only take the item off.
local items = require("items")

local slots = {
  gun = defines.inventory.character_guns,
  ammo = defines.inventory.character_ammo,
  armor = defines.inventory.character_armor,
}

return function(arena, action)
  local character, inventory = arena.character(), arena.inventory()
  local item = prototypes.item[action.item] or error("unknown item: " .. action.item)
  local kind, count = item.type, action.count or math.huge
  local take_off = count == 0
  if count < 0 or not take_off and inventory.get_item_count(action.item) == 0 then
    return "not in inventory"
  end
  if not slots[kind] then
    return "cannot be equipped"
  end
  local worn = character.get_inventory(slots[kind])
  -- There are three slots for guns, each with one for its ammunition. This uses only the first, but
  -- the game puts what the character crafts into all of them.
  local guns = character.get_inventory(slots.gun)
  local ammo = character.get_inventory(slots.ammo)
  local slot = worn[1]
  if not take_off and kind == "ammo" then
    if not guns[1].valid_for_read then
      return "no gun"
    elseif not slot.can_set_stack({ name = action.item }) then
      return "does not fit the gun"
    end
  end

  local removed, list = {}, {}
  local function remove(stack)
    if stack.valid_for_read then
      removed[#removed + 1] = stack
      list[#list + 1] = { name = stack.name, count = stack.count }
    end
  end
  for index = 1, take_off and #worn or 1 do
    local stack = worn[index]
    if not take_off or stack.valid_for_read and stack.name == action.item then
      if kind == "gun" then -- first, because a gun cannot be changed while it is loaded
        remove(ammo[index])
      end
      remove(stack)
    end
  end
  if take_off and #removed == 0 then
    return "not equipped"
  end
  -- Some armour adds slots to the inventory. What is in them would fall to the ground.
  local bonus = kind == "armor" and slot.valid_for_read and slot.prototype.get_inventory_size_bonus()
  if bonus and bonus > 0 and inventory.count_empty_stacks() <= bonus or not items.fit(list) then
    return "inventory full"
  end
  for _, stack in ipairs(removed) do
    items.move(stack, stack.count, arena.inventory())
  end

  local left = kind == "ammo" and count or math.min(count, 1)
  while left > 0 do
    local stack = arena.inventory().find_item_stack(action.item)
    local room = item.stack_size - (slot.valid_for_read and slot.count or 0)
    if not stack or room == 0 then
      break
    end
    local moved = math.min(left, room, stack.count)
    slot.transfer_stack(stack, moved)
    left = left - moved
  end
end
