-- One console command, `/rl-gym <json>`, called over RCON. Every call returns JSON.
--
-- The game stays paused between steps. `step` applies an action and lets the game run for an
-- exact number of ticks; `observe` returns the state once those ticks are done.

local arena = require("arena")
local render = require("render")

-- Each file in actions/ handles one action type. A handler gets (arena, action) and returns
-- nothing on success, or a message explaining why the game does not allow the action.
local actions = {
  insert = require("actions.insert"),
  place = require("actions.place"),
  remove = require("actions.remove"),
  take = require("actions.take"),
}

-- The server loop keeps spinning at game.speed even while paused. Slowing it down between steps
-- leaves the CPU to other servers, at the cost of a slightly later reaction to the next command.
local RUNNING_SPEED = 1000
local IDLE_SPEED = 60

local operations = {}

function operations.reset(request)
  arena.check_view(request.view)
  arena.reset(request.scene)
  storage.view = request.view
  storage.ready_at = game.tick
  game.ticks_to_run = 0 -- a client may have disconnected in the middle of a step
  game.tick_paused = true
  game.speed = IDLE_SPEED
  return {}
end

function operations.step(request)
  local action = request.action
  local rejected
  if action then
    local handler = actions[action.type] or error("unknown action type: " .. tostring(action.type))
    rejected = handler(arena, action)
  end
  storage.ready_at = game.tick + request.ticks
  if request.ticks > 0 then
    game.speed = RUNNING_SPEED
    game.ticks_to_run = request.ticks
  end
  return { rejected = rejected }
end

function operations.observe()
  if game.tick < storage.ready_at then
    return { pending = true }
  end
  game.speed = IDLE_SPEED
  return { state = arena.state() }
end

function operations.render()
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
    return operation(request)
  end, debug.traceback)
  rcon.print(helpers.table_to_json(ok and result or { error = result }))
end)
