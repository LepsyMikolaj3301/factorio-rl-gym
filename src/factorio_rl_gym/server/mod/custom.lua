-- Runs the Lua that users pass through Python, and keeps it from outliving an episode.
--
-- Python sends the source with every use, so code can never be confused with other code of the
-- same name. Compiled code is kept until the next reset.

local arena = require("arena")

local custom = {}

-- Why the game cannot go on until the next reset, or nil.
custom.failure = nil

-- Every way to write a character outside ASCII in UTF-8.
local utf8_characters = {
  "^[\194-\223].$",
  "^\224[\160-\191].$",
  "^[\225-\236\238\239]..$",
  "^\237[\128-\159].$",
  "^\240[\144-\191]..$",
  "^[\241-\243]...$",
  "^\244[\128-\143]..$",
}

-- Replaces bytes that are not UTF-8 with "?". They would end the connection for good.
local function to_utf8(text)
  return (text:gsub("[\128-\255][\128-\191]*", function(character)
    for _, pattern in ipairs(utf8_characters) do
      if character:find(pattern) then
        return character
      end
    end
    return "?"
  end))
end

-- For xpcall. Lua can raise any value, but only text is sure to reach Python.
function custom.traceback(message)
  return to_utf8(debug.traceback(tostring(message), 2))
end

-- The globals of all user code. Assignments stay in this table, away from the mod's own globals.
local environment
local loaded = {}
local handlers = {}

function custom.reset()
  for event in pairs(handlers) do
    script.on_event(event, nil)
  end
  handlers = {}
  loaded = {}
  custom.failure = nil
  environment = setmetatable({
    arena = arena,
    storage = {}, -- hides the mod's own
    rcon = setmetatable({}, {
      __index = function()
        error("return values instead of using rcon, which carries the answer to Python", 2)
      end,
    }),
    script = setmetatable({}, {
      __index = function()
        error("use arena.on and arena.every, which end with the episode, instead of script", 2)
      end,
    }),
  }, { __index = _G })
end

custom.reset()
custom.failure = "call reset first"

-- Compiles and runs `source`. `name` appears in its error messages.
function custom.run(name, source)
  local chunk, message = load(source, "=" .. name, "t", environment)
  if not chunk then
    error(message, 0)
  end
  return chunk()
end

-- The function that `source` returns.
function custom.handler(name, source)
  local key = name .. "\n" .. source
  if not loaded[key] then
    local handler = custom.run(name, source)
    if type(handler) ~= "function" then
      error(name .. ' must be "return function(arena, ...) ... end"', 0)
    end
    loaded[key] = handler
  end
  return loaded[key]
end

-- Returns `value` if it survives the way to Python. Otherwise Factorio would drop Lua objects
-- silently, NaN would break the JSON, and binary text the connection.
function custom.checked(name, value)
  local kind = type(value)
  if kind == "table" then
    for key, item in pairs(value) do
      if type(key) ~= "string" and type(key) ~= "number" then
        error(name .. " returned a table with a " .. type(key) .. " as key", 0)
      end
      custom.checked(name, key)
      custom.checked(name, item)
    end
  elseif kind == "number" then
    if value ~= value or value == math.huge or value == -math.huge then
      error(name .. " returned a number that is not finite", 0)
    end
  elseif kind == "string" then
    if to_utf8(value) ~= value then
      error(name .. " returned text that is not UTF-8; pack it with helpers.encode_string", 0)
    end
  elseif kind ~= "nil" and kind ~= "boolean" then
    error(name .. " returned a " .. kind .. ", which Python cannot receive", 0)
  end
  return value
end

-- Calls `handler(event)` on every game event of a kind from `defines.events`, until the next reset.
function arena.on(event, handler)
  if not event or type(handler) ~= "function" then
    error("arena.on needs one of defines.events and a function", 2)
  end
  if not handlers[event] then
    local list = {}
    script.on_event(event, function(data)
      for _, handle in ipairs(list) do
        -- An error that leaves an event handler would shut down the server.
        local ok, message = xpcall(handle, custom.traceback, data)
        if not ok then
          custom.failure = custom.failure or message
          game.ticks_to_run = 0
        end
      end
      if not game.tick_paused then -- a handler changed it, which also drops the rest of the step
        game.tick_paused = true
        game.ticks_to_run = custom.failure and 0 or math.max(0, storage.ready_at - game.tick)
      end
    end)
    handlers[event] = list
  end
  table.insert(handlers[event], handler)
end

-- Calls `handler(event)` once in every `ticks` ticks after the reset, in the last of them.
function arena.every(ticks, handler)
  if type(ticks) ~= "number" or ticks < 1 or ticks % 1 ~= 0 or type(handler) ~= "function" then
    error("arena.every needs a whole number of ticks, at least 1, and a function", 2)
  end
  arena.on(defines.events.on_tick, function(event)
    if (arena.tick() + 1) % ticks == 0 then
      handler(event)
    end
  end)
end

return custom
