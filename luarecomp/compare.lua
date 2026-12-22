-- Opt-in trusted probes only. The separate environments are not a security sandbox.
local function read(name)
  local f = assert(io.open(name, "rb"))
  local data = f:read("*a")
  f:close()
  return data
end

local function pack(...)
  return {n = select("#", ...), ...}
end

local function run(data, mode, label)
  local env = setmetatable({}, {__index = _G})
  env._G = env
  local fn, err
  if _VERSION == "Lua 5.1" then
    fn, err = loadstring(data, label)
    if fn then setfenv(fn, env) end
  else
    fn, err = load(data, label, mode, env)
  end
  assert(fn, err)
  local values = pack(fn())
  if env._G == env then env._G = nil end
  return values, env
end

local function kind(v)
  return math.type and math.type(v) or type(v)
end

local function explain(v)
  if type(v) == "string" then return string.format("%q", v:sub(1, 100)) end
  return tostring(v)
end

local function compare(a, b, path, left, right)
  if kind(a) ~= kind(b) then
    error(path .. ": expected " .. kind(a) .. ", got " .. kind(b), 0)
  end
  if type(a) ~= "table" then
    local t = type(a)
    if t ~= "boolean" and t ~= "string" and t ~= "nil" and t ~= "number" then
      error(path .. ": cannot compare " .. t, 0)
    end
    if a ~= b then
      error(path .. ": expected " .. explain(a) .. ", got " .. explain(b), 0)
    end
    return
  end
  if left[a] or right[b] then
    if not rawequal(left[a], b) or not rawequal(right[b], a) then
      error(path .. ": table references differ", 0)
    end
    return
  end
  left[a], right[b] = b, a
  for key, value in next, a do
    local t = type(key)
    if t ~= "number" and t ~= "string" and t ~= "boolean" then
      error(path .. ": unsupported " .. t .. " key", 0)
    end
    compare(value, rawget(b, key), path .. "[" .. explain(key) .. "]", left, right)
  end
  for key in next, b do
    if rawget(a, key) == nil then
      error(path .. ": unexpected key " .. explain(key), 0)
    end
  end
end

local function check()
  local src = read("source")
  assert(src:byte(1) ~= 27, "expected reference source, not bytecode")
  local expected, before = run(src, "t", "=reference")
  local actual, after = run(read("candidate"), "b", "=candidate")
  local left, right = {}, {}
  compare(expected, actual, "return", left, right)
  compare(before, after, "globals", left, right)
end

local ok, err = pcall(check)
local out = assert(io.open("result", "wb"))
if not ok then assert(out:write("comparison failed: ", tostring(err))) end
assert(out:close())
