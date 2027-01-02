-- The square play area: tiles (0, 0) to (size - 1, size - 1) of a separate, empty surface.
-- Entities are addressed by their top-left tile, or any tile they cover.

local body = require("body")

local arena = {}

local SURFACE = "rl-gym"

local status_names = {}
for name, value in pairs(defines.entity_status) do
  status_names[value] = name
end

local function create_surface()
  local surface = game.create_surface(SURFACE, {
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

-- Game ticks since the reset.
function arena.tick()
  return game.tick - storage.started_at
end

-- The agent's body, or nil if the scene has none or it has died.
function arena.character()
  local character = storage.character
  return character and character.valid and character or nil
end

-- What the agent carries. Once its body has died, this is an inventory without slots.
function arena.inventory()
  local character = arena.character()
  return character and character.get_main_inventory() or storage.inventory
end

-- Whether the agent's body is at most `distance`, by default its reach, from the middle of a tile,
-- or of the nearest one in a rectangle of tiles. Without a body the agent reaches everything.
function arena.in_reach(x, y, distance, width, height)
  local character = arena.character()
  if not character then
    return true
  end
  local body_x, body_y = character.position.x - 0.5, character.position.y - 0.5
  local dx = math.max(x, math.min(x + (width or 1) - 1, body_x)) - body_x
  local dy = math.max(y, math.min(y + (height or 1) - 1, body_y)) - body_y
  return dx * dx + dy * dy <= (distance or character.reach_distance) ^ 2
end

-- Brings back the checkerboard of lab tiles wherever something else, such as water, was laid.
local function restore_tiles(surface)
  local tiles = {}
  local filter = { name = { "lab-dark-1", "lab-dark-2" }, invert = true }
  for _, tile in pairs(surface.find_tiles_filtered(filter)) do
    local x, y = tile.position.x, tile.position.y
    tiles[#tiles + 1] = { name = "lab-dark-" .. (x + y) % 2 + 1, position = { x, y } }
  end
  if #tiles > 0 then
    surface.set_tiles(tiles, false)
  end
end

function arena.reset(scene)
  local surface = arena.surface() or create_surface()
  local size = scene.size
  surface.request_to_generate_chunks({ size / 2, size / 2 }, math.ceil(size / 64) + 1)
  surface.force_generate_chunk_requests()

  for _, entity in pairs(surface.find_entities()) do
    entity.destroy()
  end
  restore_tiles(surface)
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

  for _, force in pairs(game.forces) do
    force.reset() -- also clears the statistics
    force.reset_evolution()
  end
  -- Unlocks everything without the productivity and speed bonuses that research would add.
  arena.force().enable_all_recipes()

  storage.size = size
  local at = scene.character
  if at and not arena.contains(at[1], at[2], 1, 1) then
    error("the character is outside the arena")
  end
  body.reset(surface, arena.force(), at)
  if at then
    arena.on(defines.events.on_tick, body.keep_inside)
  end
  if storage.inventory then
    storage.inventory.destroy()
  end
  storage.inventory = game.create_inventory(at and 0 or 200)
  for name, count in pairs(scene.inventory) do
    local inserted = arena.inventory().insert({ name = name, count = count })
    if inserted < count then
      error("starting inventory does not fit: " .. name)
    end
  end

  storage.started_at = game.tick
end

function arena.contains(left, top, width, height)
  return left >= 0 and top >= 0 and left + width <= storage.size and top + height <= storage.size
end

-- The agent's entities in `area`, by default everywhere, without its body.
function arena.entities(area)
  local found = arena.surface().find_entities_filtered({ area = area, force = arena.force() })
  for index = 1, storage.character and #found or 0 do
    if found[index] == storage.character then
      table.remove(found, index)
      break
    end
  end
  return found
end

-- The tiles an entity covers: left, top, width and height.
function arena.tiles(entity)
  local width, height = entity.tile_width, entity.tile_height
  local left = math.floor(entity.position.x - width / 2 + 0.5)
  return left, math.floor(entity.position.y - height / 2 + 0.5), width, height
end

-- The width and height of an entity that would be placed facing `direction`.
function arena.size_of(prototype, direction)
  if direction % 8 == 4 then
    return prototype.tile_height, prototype.tile_width
  end
  return prototype.tile_width, prototype.tile_height
end

-- The agent's entity covering a tile of the play area, or nil.
function arena.entity_at(x, y)
  if not arena.contains(x, y, 1, 1) then
    return nil
  end
  return arena.entities({ { x + 0.25, y + 0.25 }, { x + 0.75, y + 0.75 } })[1]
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
  local x, y, width, height = arena.tiles(entity)
  return {
    name = entity.name,
    x = x,
    y = y,
    width = width,
    height = height,
    direction = entity.direction,
    status = status_names[entity.status],
    fuel = fuel,
    items = items,
  }
end

local function entities()
  local described = {}
  for _, entity in pairs(arena.entities()) do
    described[#described + 1] = describe(entity)
  end
  return described
end

function arena.check_view(view)
  for _, name in pairs(view.map) do
    if not (prototypes.entity[name] or prototypes.tile[name]) then
      error("unknown entity or tile: " .. name)
    end
  end
end

-- One byte per tile, row by row: the position in `names` of what covers the tile, 0 for nothing.
-- Later names overwrite earlier ones.
local function map(names)
  local surface, size = arena.surface(), storage.size
  local area = { { 0, 0 }, { size, size } }
  local cells = {}
  for index = 1, size * size do
    cells[index] = "\0"
  end
  for value, name in ipairs(names) do
    local char = string.char(value)
    local function paint(x, y)
      if x >= 0 and y >= 0 and x < size and y < size then
        cells[y * size + x + 1] = char
      end
    end
    if prototypes.tile[name] then
      for _, tile in pairs(surface.find_tiles_filtered({ area = area, name = name })) do
        paint(tile.position.x, tile.position.y)
      end
    else
      for _, entity in pairs(surface.find_entities_filtered({ area = area, name = name })) do
        local position = entity.position
        -- Robots and fire have no size.
        local width, height = math.max(1, entity.tile_width), math.max(1, entity.tile_height)
        local left = math.floor(position.x - width / 2 + 0.5)
        local top = math.floor(position.y - height / 2 + 0.5)
        for y = top, top + height - 1 do
          for x = left, left + width - 1 do
            paint(x, y)
          end
        end
      end
    end
  end
  return helpers.encode_string(table.concat(cells))
end

function arena.state()
  local view = storage.view
  local inventory = {}
  add_contents(inventory, arena.inventory().get_contents())
  return {
    tick = arena.tick(),
    inventory = inventory,
    character = body.describe(),
    entities = view.entities and entities() or nil,
    map = #view.map > 0 and map(view.map) or nil,
    produced = arena.force().get_item_production_statistics(arena.surface()).input_counts,
  }
end

return arena
