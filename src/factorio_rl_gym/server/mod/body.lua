-- The character that is the agent's body in the world, if the scene has one. Once it has died,
-- `storage.character` stays, but is no longer valid.

local body = {}

-- The play area has no walls. This runs in every tick, only while there is a character.
local function keep_inside()
  if not storage.character.valid then
    return
  end
  local moving = storage.character.vehicle or storage.character
  local position, size = moving.position, storage.size
  local x_margin, y_margin = moving.tile_width / 2, moving.tile_height / 2
  local x = math.max(x_margin, math.min(size - x_margin, position.x))
  local y = math.max(y_margin, math.min(size - y_margin, position.y))
  if x ~= position.x or y ~= position.y then
    moving.teleport({ x, y })
    if moving ~= storage.character then
      moving.speed = 0
    end
  end
end

-- Removes the old character and creates one on the tile `at`, or none.
function body.reset(surface, force, at)
  if storage.character and storage.character.valid then
    storage.character.destroy() -- searching the surface does not find it inside a vehicle
  end
  storage.character = at
    and surface.create_entity({
      name = "character",
      position = { at[1] + 0.5, at[2] + 0.5 },
      force = force,
    })
  script.on_nth_tick(1, at and keep_inside or nil)
end

-- Ends what the last action started: these states would last until they are changed.
function body.stop()
  local character = storage.character
  if not character or not character.valid then
    return
  end
  character.walking_state = { walking = false, direction = character.walking_state.direction }
  character.shooting_state = { state = defines.shooting.not_shooting, position = { 0, 0 } }
  if character.vehicle then
    character.riding_state = {
      acceleration = defines.riding.acceleration.nothing,
      direction = defines.riding.direction.straight,
    }
  end
end

function body.describe()
  local character = storage.character
  if not character or not character.valid then
    return nil
  end
  keep_inside() -- the last tick may have moved it out
  local position = (character.vehicle or character).position -- the driver's follows a tick later
  local equipment, crafting = {}, {}
  for _, slots in pairs({ "character_guns", "character_ammo", "character_armor" }) do
    for _, stack in pairs(character.get_inventory(defines.inventory[slots]).get_contents()) do
      equipment[stack.name] = (equipment[stack.name] or 0) + stack.count
    end
  end
  for _, entry in pairs(character.crafting_queue or {}) do
    crafting[entry.recipe] = (crafting[entry.recipe] or 0) + entry.count
  end
  return {
    x = position.x,
    y = position.y,
    health = character.health,
    equipment = equipment,
    crafting = crafting,
    vehicle = character.vehicle and character.vehicle.name,
  }
end

return body
