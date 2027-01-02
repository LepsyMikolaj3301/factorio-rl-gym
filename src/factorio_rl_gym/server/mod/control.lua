-- One console command, `/rl-gym <json>`, called over RCON. Every call returns JSON.
--
-- The game stays paused between steps. `step` applies an action and lets the game run for an
-- exact number of ticks; `observe` returns the state once those ticks are done.

local arena = require("arena")
local body = require("body")
local custom = require("custom")
local render = require("render")

-- Each file in actions/ handles one built-in action. A handler gets (arena, action) and returns
-- nothing on success, or a message explaining why the game does not allow the action.
local actions = {
  copysettings = require("actions.copysettings"),
  insert = require("actions.insert"),
  limitslots = require("actions.limitslots"),
  mine = require("actions.mine"),
  place = require("actions.place"),
  placetile = require("actions.placetile"),
  remove = require("actions.remove"),
  removetile = require("actions.removetile"),
  repair = require("actions.repair"),
  rotate = require("actions.rotate"),
  setfilters = require("actions.setfilters"),
  setrecipe = require("actions.setrecipe"),
  setsplitter = require("actions.setsplitter"),
  setwire = require("actions.setwire"),
  take = require("actions.take"),
}

-- The same for actions that the agent does with its body, so the scene needs a character. What they
-- start, such as walking, ends with the step.
local body_actions = {
  craft = require("actions.craft"),
  drive = require("actions.drive"),
  entervehicle = require("actions.entervehicle"),
  equip = require("actions.equip"),
  leavevehicle = require("actions.leavevehicle"),
  shoot = require("actions.shoot"),
  walk = require("actions.walk"),
}

-- The server loop keeps spinning at game.speed even while paused. Slowing it down between steps
-- leaves the CPU to other servers, at the cost of a slightly later reaction to the next command.
local RUNNING_SPEED = 1000
local IDLE_SPEED = 60

local operations = {}

local function build(scene, view)
  arena.check_view(view)
  arena.reset(scene)
  storage.view = view
  storage.ready_at = game.tick
  if scene.lua then
    custom.handler("Scene.lua", scene.lua)(arena, scene.lua_args)
  end
end

function operations.reset(request)
  custom.reset()
  local ok, message = xpcall(build, custom.traceback, request.scene, request.view)
  if not ok then
    custom.failure = message
  end
  game.ticks_to_run = 0 -- a client may have disconnected in the middle of a step
  game.speed = IDLE_SPEED
  return { error = custom.failure }
end

-- Whether the character reaches what a built-in action is about.
local function reaches(character, name, fields)
  local x, y = fields.x, fields.y
  if name == "mine" then
    return arena.in_reach(x, y, character.resource_reach_distance)
  elseif name == "placetile" or name == "removetile" then
    return arena.in_reach(x, y)
  elseif name == "place" then
    local prototype = prototypes.entity[fields.name] or error("unknown entity: " .. fields.name)
    return arena.in_reach(x, y, nil, arena.size_of(prototype, fields.direction))
  end
  -- Any tile of an entity will do, so the nearest one counts.
  local function reaches_entity(tile_x, tile_y)
    local entity = arena.entity_at(tile_x, tile_y)
    if not entity then
      return arena.in_reach(tile_x, tile_y)
    end
    local left, top, width, height = arena.tiles(entity)
    return arena.in_reach(left, top, nil, width, height)
  end
  return reaches_entity(x, y) and (not fields.to_x or reaches_entity(fields.to_x, fields.to_y))
end

-- Applies an action and returns why it was rejected, or nil.
local function act(action)
  local character = arena.character()
  if storage.character and not character then
    return "dead"
  end
  local fields, handler = action.fields, nil
  if action.lua then
    handler = custom.handler(action.name .. ".lua", action.lua)
  elseif body_actions[action.name:lower()] then
    handler = character and body_actions[action.name:lower()]
      or error(action.name .. " needs a scene with a character", 0)
  else
    handler = actions[action.name:lower()] or error("unknown action: " .. action.name)
    if character and not reaches(character, action.name:lower(), fields) then
      return "too far away"
    end
  end
  return handler(arena, fields)
end

function operations.step(request)
  if custom.failure then
    return { error = custom.failure }
  end
  body.stop()
  local action = request.action
  local rejected
  if action then
    local name = action.name .. ".lua"
    rejected = custom.checked(name, act(action))
    if rejected ~= nil and type(rejected) ~= "string" then
      error(name .. " must return nothing, or a string if the action is rejected", 0)
    end
    if custom.failure then -- in a handler of an event that the action caused
      return { error = custom.failure }
    end
  end
  storage.ready_at = game.tick + request.ticks
  if request.ticks > 0 then
    game.speed = RUNNING_SPEED
    game.ticks_to_run = request.ticks
  end
  return { rejected = rejected }
end

function operations.observe()
  if custom.failure then
    game.speed = IDLE_SPEED
    return { error = custom.failure }
  end
  if game.tick < storage.ready_at then
    return { pending = true }
  end
  game.speed = IDLE_SPEED
  local state = arena.state()
  if storage.view.lua then
    state.custom = custom.checked("View.lua", custom.handler("View.lua", storage.view.lua)(arena))
  end
  return { state = state }
end

function operations.run_lua(request)
  return { result = custom.checked("run_lua", custom.run("run_lua", request.lua)) }
end

function operations.render()
  if not storage.size then
    error("call reset first", 0)
  end
  return render(arena)
end

commands.add_command("rl-gym", "Used by the factorio-rl-gym Python package.", function(event)
  if event.player_index then
    return
  end
  local ok, result = xpcall(function()
    local request = helpers.json_to_table(event.parameter or "") or error("invalid JSON")
    local operation = operations[request.operation]
      or error("unknown operation: " .. tostring(request.operation))
    return helpers.table_to_json(operation(request))
  end, custom.traceback)
  game.tick_paused = true -- custom Lua may have changed it
  rcon.print(ok and result or helpers.table_to_json({ error = result }))
end)
