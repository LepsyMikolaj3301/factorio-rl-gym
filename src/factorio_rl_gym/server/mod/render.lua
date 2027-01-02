-- What a picture of the arena shows, for people. Only reads the game.

-- The game gives these types the same map colour, so they would look alike.
local TYPE_COLORS = {
  ["container"] = { 140, 90, 45 },
  ["electric-pole"] = { 240, 240, 240 },
  ["furnace"] = { 240, 125, 30 },
  ["inserter"] = { 70, 200, 90 },
  ["item-entity"] = { 255, 150, 190 },
  ["lab"] = { 170, 90, 200 },
  ["logistic-container"] = { 140, 90, 45 },
  ["mining-drill"] = { 0, 165, 170 },
}

-- What destroyed buildings leave behind.
local REMAINS = { ["corpse"] = true, ["rail-remnants"] = true }

-- The floor of an arena. Its own colours are too dark to see coal on it.
local FLOOR = { "lab-dark-1", "lab-dark-2" }
local FLOOR_COLOR = { 205, 200, 185 }

local function rgb(color)
  return { color.r, color.g, color.b }
end

local function entity_color(entity, force)
  local prototype = entity.prototype
  if force.is_enemy(entity.force) then
    return rgb(prototype.enemy_map_color)
  end
  return TYPE_COLORS[entity.type] or rgb(prototype.friendly_map_color)
end

-- The direction in which an entity moves or puts things, or -1.
local function facing(entity)
  if not entity.supports_direction then
    return -1
  end
  -- The direction of an inserter is the side it takes from.
  return entity.type == "inserter" and (entity.direction + 8) % 16 or entity.direction
end

-- `tiles` has one byte per tile, row by row: the floor, another tile or ore, as an index into
-- `colors` that starts at 0. `entities` has {color, left, top, width, height, facing} for
-- everything else.
return function(arena)
  local surface, force, size = arena.surface(), arena.force(), storage.size
  local area = { { 0, 0 }, { size, size } }
  local colors, indices = { FLOOR_COLOR }, {}
  local function index_of(key, color)
    if not indices[key] then
      indices[key] = #colors
      colors[#colors + 1] = color
    end
    return indices[key]
  end

  local tiles = {}
  for index = 1, size * size do
    tiles[index] = "\0"
  end
  local function paint(position, color)
    tiles[math.floor(position.y) * size + math.floor(position.x) + 1] = string.char(color)
  end
  for _, tile in pairs(surface.find_tiles_filtered({ area = area, name = FLOOR, invert = true })) do
    paint(tile.position, index_of("tile " .. tile.name, rgb(tile.prototype.map_color)))
  end

  local entities = {}
  for _, entity in pairs(surface.find_entities_filtered({ area = area })) do
    local position, width, height = entity.position, entity.tile_width, entity.tile_height
    -- Effects such as explosions have no size and no number, robots only have no size.
    if not REMAINS[entity.type] and (width > 0 or entity.unit_number) then
      local key = entity.name .. " " .. entity.force.name
      local color = indices[key] or index_of(key, entity_color(entity, force))
      width, height = math.max(1, width), math.max(1, height)
      local left = math.floor(position.x - width / 2 + 0.5)
      local top = math.floor(position.y - height / 2 + 0.5)
      if entity.type == "resource" then -- part of the ground, so that buildings cover it
        for x = math.max(0, left), math.min(size, left + width) - 1 do
          for y = math.max(0, top), math.min(size, top + height) - 1 do
            paint({ x = x, y = y }, color)
          end
        end
      else
        entities[#entities + 1] = { color, left, top, width, height, facing(entity) }
      end
    end
  end
  return {
    colors = colors,
    tiles = helpers.encode_string(table.concat(tiles)),
    entities = entities,
  }
end
