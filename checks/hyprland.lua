-- Load generated Lua with fake dispatchers. Never start a compositor or run a command.
local bindings = {}
local function bind(chord, action, options)
  local keys = {}
  for part in chord:upper():gmatch("[^%s+]+") do table.insert(keys, part) end
  table.sort(keys)
  local key = table.concat(keys, "+")
  local prior = bindings[key]
  -- Alt+Tab deliberately cycles focus and then brings the window to the front.
  if prior then
    assert(key == "ALT+TAB" and prior.action == "cycle_next" and action == "alter_zorder",
           "Duplicate shortcut: " .. chord)
  end
  bindings[key] = { action = action, options = options or {} }
end

local function command(line)
  local executable = assert(line:match("^%S+"))
  print(executable)
  -- kitty -e tmux and bash -c rofi-launcher require a second executable.
  local name = executable:match("[^/]+$")
  if name == "kitty" then print(assert(line:match(" %-e (%S+)"))) end
  if name == "bash" then print(assert(line:match(" %-c (%S+)"))) end
  return line
end

local function ignore() end
local function dispatchers(actions)
  return setmetatable(actions or {}, {
    __index = function(_, name) return function() return name end end
  })
end
local hl = {
  bind = bind, exec_cmd = command, monitor = ignore, on = ignore, env = ignore,
  config = ignore, window_rule = ignore, animation = ignore, curve = ignore,
  dsp = dispatchers({ exec_cmd = command, window = dispatchers(), workspace = dispatchers() }),
}
assert(loadfile(arg[1], "t", { hl = hl, math = math }))()

assert(bindings.XF86AUDIORAISEVOLUME.options.repeating)
assert(bindings.XF86AUDIOLOWERVOLUME.options.repeating)
assert(not bindings.XF86AUDIOMUTE.options.repeating)
assert(bindings["F5+SUPER"].action == bindings.XF86MONBRIGHTNESSDOWN.action)
assert(bindings["F6+SUPER"].action == bindings.XF86MONBRIGHTNESSUP.action)
bindings["F5+SUPER"].action()
bindings["F6+SUPER"].action()
