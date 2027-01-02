-- Moves items between the agent's inventory and the world without creating or losing any.
--
-- Damage and the wear of partly used items (magazines, repair packs, science packs) move along.

local arena = require("arena")

local items = {}

-- The property that counts down while the item is used, and its value for a new item.
local function wear(stack)
  if stack.type == "ammo" then
    return "ammo", stack.prototype.magazine_size
  elseif stack.type == "tool" or stack.type == "repair-tool" then
    return "durability", stack.prototype.get_durability(stack.quality)
  end
end

local function each_stack(entity, visit)
  for index = 1, entity.get_max_inventory_index() do
    local inventory = entity.get_inventory(index)
    for slot = 1, inventory and #inventory or 0 do
      if inventory[slot].valid_for_read then
        visit(inventory[slot])
      end
    end
  end
end

-- How much use is left in all items of this name, counted in rounds or durability.
local function remaining_use(stack, property, full)
  return (stack.count - 1) * full + stack[property]
end

-- Moves up to `limit` items of `stack` into `target`, an entity or an inventory, and returns how
-- many fit. Partly used items go first.
function items.move(stack, limit, target)
  local scratch = game.create_inventory(1)
  local moving = scratch[1]
  moving.transfer_stack(stack, math.min(limit, stack.count))
  local count = moving.count
  local property, full = wear(moving)
  if property then
    -- Merging can turn two partly used items into one, or a full slot into a new one, so the number
    -- that `insert` returns is not reliable.
    local function total()
      local sum = 0
      local function add(other)
        if other.name == moving.name and other.quality.name == moving.quality.name then
          sum = sum + remaining_use(other, property, full)
        end
      end
      if target.object_name == "LuaEntity" then
        each_stack(target, add)
      else
        for slot = 1, #target do
          if target[slot].valid_for_read then
            add(target[slot])
          end
        end
      end
      return sum
    end
    local before = total()
    target.insert(moving)
    local left = remaining_use(moving, property, full) - (total() - before)
    moving.count = math.ceil(left / full)
    if left > 0 then
      moving[property] = left - (moving.count - 1) * full
    end
  else
    moving.count = count - target.insert(moving)
  end
  if moving.valid_for_read then
    count = count - moving.count
    stack.transfer_stack(moving)
  end
  scratch.destroy()
  return count
end

-- Moves everything in `source`, an inventory, to the agent. Check `fits` first.
function items.collect(source)
  for slot = 1, #source do
    if source[slot].valid_for_read then
      items.move(source[slot], source[slot].count, arena.inventory())
    end
  end
end

-- Gives the agent what the game returned, a list of item counts.
function items.give(list)
  for _, item in pairs(list) do
    arena.inventory().insert(item)
  end
end

-- Clears the recipe and gives the agent the ingredients and products. If the game emptied the
-- machine, partly used magazines would become full.
function items.clear_recipe(entity)
  items.collect(entity.get_inventory(defines.inventory.crafter_input))
  items.collect(entity.get_inventory(defines.inventory.crafter_output))
  items.give(entity.set_recipe(nil))
end

-- Changes one tile and returns whether that worked; something on the tile can prevent it.
function items.set_tile(tile, name)
  local surface, position = tile.surface, tile.position
  local tiles = { { name = name, position = position } }
  surface.set_tiles(tiles, false, "abort_on_collision", true, true)
  return surface.get_tile(position).name == name
end

-- The most items that mining `prototype`, of an entity or a tile, can give.
function items.products(prototype)
  local list = {}
  for _, product in pairs(prototype.mineable_properties.products or {}) do
    if product.type == "item" then
      list[#list + 1] = { name = product.name, count = product.amount or product.amount_max }
    end
  end
  return list
end

-- All items that come out of `entity` when it is removed, itself included.
function items.of(entity)
  local list = items.products(entity.prototype)
  for _, item in pairs(list) do
    item.health = entity.get_health_ratio() -- damaged items need a slot of their own
  end
  local function add(stack)
    list[#list + 1] = {
      name = stack.name,
      count = stack.count,
      quality = stack.quality.name,
      health = stack.health,
    }
  end
  each_stack(entity, add)
  if entity.type == "inserter" and entity.held_stack.valid_for_read then
    add(entity.held_stack)
  end
  if entity.prototype.belt_speed then
    for line = 1, entity.get_max_transport_line_index() do
      for _, item in pairs(entity.get_transport_line(line).get_detailed_contents()) do
        add(item.stack)
      end
    end
  end
  -- Stopping a machine gives back what it is working on.
  if entity.prototype.crafting_categories and entity.crafting_progress > 0 then
    for _, ingredient in pairs(entity.get_recipe().ingredients) do
      if ingredient.type == "item" then
        list[#list + 1] = { name = ingredient.name, count = ingredient.amount }
      end
    end
  end
  return list
end

-- Whether the agent has room for all items in `list`.
function items.fit(list)
  local inventory = arena.inventory()
  local slots = 0
  for _, item in pairs(list) do
    slots = slots + math.ceil(item.count / prototypes.item[item.name].stack_size)
  end
  if slots <= inventory.count_empty_stacks() then
    return true
  end
  local trial = game.create_inventory(#inventory)
  for slot = 1, #inventory do
    trial[slot].set_stack(inventory[slot])
  end
  local fit = true
  for _, item in pairs(list) do
    fit = fit and trial.insert(item) == item.count
  end
  trial.destroy()
  return fit
end

return items
