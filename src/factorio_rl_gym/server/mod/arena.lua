-- The square play area: tiles (0, 0) to (size - 1, size - 1) of a separate, empty surface.
-- Entities are addressed by their top-left tile, or any tile they cover.

local arena = {}

local SURFACE = "rl-gym"

local status_names = {}
for name, value in pairs(defines.entity_status) do
  status_names[value] = name
end

local function create_surface()
  local surface = game.create_surface(SURFACE, {
    -- Without a size of its own, the surface is limited to the tiny map the server starts with.
    width = 2000000,
    height = 2000000,
    default_enable_all_autoplace_controls = false,
    autoplace_settings = {
      entity = { treat_missing_as_default = false },
      decorative = { treat_missing_as_default = false },
    },
  })
  surface.generate_with_lab_tiles = true
  surface.always_day = true
  return surface
end

function arena.surface()
  return game.surfaces[SURFACE]
end

function arena.force()
  return game.forces.player
end

-- What the agent carries.
function arena.inventory()
  return storage.inventory
end

function arena.reset(scene)
  local surface = arena.surface() or create_surface()
  local size = scene.size
  surface.request_to_generate_chunks({ size / 2, size / 2 }, math.ceil(size / 64) + 1)
  surface.force_generate_chunk_requests()

  for _, entity in pairs(surface.find_entities()) do
    entity.destroy()
  end
  surface.clear_pollution()
  for _, patch in pairs(scene.resources) do
    for x = patch.x, patch.x + patch.width - 1 do
      for y = patch.y, patch.y + patch.height - 1 do
        surface.create_entity({
          name = patch.name,
          position = { x + 0.5, y + 0.5 },
          amount = patch.amount,
        })
      end
    end
  end

  local force = arena.force()
  force.reset()
  -- Unlocks everything without the productivity and speed bonuses that research would add.
  force.enable_all_recipes()
  force.get_item_production_statistics(surface).clear()

  if storage.inventory then
    storage.inventory.destroy()
  end
  storage.inventory = game.create_inventory(200)
  for name, count in pairs(scene.inventory) do
    local inserted = storage.inventory.insert({ name = name, count = count })
    if inserted < count then
      error("starting inventory does not fit: " .. name)
    end
  end

  storage.size = size
  storage.started_at = game.tick
end

function arena.contains(left, top, width, height)
  return left >= 0 and top >= 0 and left + width <= storage.size and top + height <= storage.size
end

-- The agent's entity covering a tile, or nil.
function arena.entity_at(x, y)
  return arena.surface().find_entities_filtered({
    area = { { x + 0.25, y + 0.25 }, { x + 0.75, y + 0.75 } },
    force = arena.force(),
    limit = 1,
  })[1]
end

local function add_contents(total, contents)
  for _, stack in pairs(contents) do
    total[stack.name] = (total[stack.name] or 0) + stack.count
  end
end

local function describe(entity)
  local fuel, items = {}, {}
  local fuel_inventory = entity.get_fuel_inventory()
  for index = 1, entity.get_max_inventory_index() do
    local inventory = entity.get_inventory(index)
    if inventory then
      local is_fuel = fuel_inventory and inventory == fuel_inventory
      add_contents(is_fuel and fuel or items, inventory.get_contents())
    end
  end
  if entity.prototype.belt_speed then
    for line = 1, entity.get_max_transport_line_index() do
      add_contents(items, entity.get_transport_line(line).get_contents())
    end
  end
  return {
    name = entity.name,
    x = math.floor(entity.position.x - entity.tile_width / 2 + 0.5),
    y = math.floor(entity.position.y - entity.tile_height / 2 + 0.5),
    width = entity.tile_width,
    height = entity.tile_height,
    direction = entity.direction,
    status = status_names[entity.status],
    fuel = fuel,
    items = items,
  }
end

function arena.state()
  local surface = arena.surface()
  local entities = {}
  for _, entity in pairs(surface.find_entities_filtered({ force = arena.force() })) do
    entities[#entities + 1] = describe(entity)
  end
  local inventory = {}
  add_contents(inventory, storage.inventory.get_contents())
  return {
    tick = game.tick - storage.started_at,
    inventory = inventory,
    entities = entities,
    produced = arena.force().get_item_production_statistics(surface).input_counts,
  }
end

return arena
