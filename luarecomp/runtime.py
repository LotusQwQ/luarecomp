# -*- coding: utf-8 -*-
"""Real Lua VMs (through lupa) for every supported version: compile, load-check, run."""
import importlib
from importlib.resources import files
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from . import puc
from .errors import RecompError
from .profile import standard

VM_MODULES = {"5.1": "lua51", "5.2": "lua52", "5.3": "lua53", "5.4": "lua54",
            "luajit2.0": "luajit20", "luajit2.1": "luajit21"}
_cache = {}


class CompileError(RecompError):
    pass


def runtime(lua):
    """A fresh lupa LuaRuntime for `lua` (bytes in, bytes out)."""
    name = VM_MODULES.get(lua)
    if name is None:
        raise RecompError("no runtime for %r" % lua)
    try:
        mod = importlib.import_module("lupa." + name)
    except (ImportError, OSError) as exc:
        raise RecompError("lupa.%s is not available (%s). Install lupa >= 2.0: pip install lupa; "
                          "LuaJIT runtimes are not built for every platform." % (name, exc))
    return mod.LuaRuntime(encoding=None)


def _fn(lua, key, code):
    k = (lua, key)
    if k not in _cache:
        _cache[k] = runtime(lua).eval(code)
    return _cache[k]


def _loader(lua):
    # 5.1 / LuaJIT: loadstring(s, name); 5.2+: load(s, name, mode)
    return "loadstring(s, name)" if lua in ("5.1", "luajit2.0", "luajit2.1") else "load(s, name, mode)"


def _s(v):
    return v.decode("utf-8", "replace") if isinstance(v, bytes) else v


def compile_std(src, lua="5.3", chunkname=b"=?", strip=False):
    """Lua source -> standard bytecode of `lua`, produced by that VM's own compiler."""
    if isinstance(src, str):
        src = src.encode("utf-8")
    if isinstance(chunkname, str):
        chunkname = chunkname.encode("utf-8")
    code = ("function(s, name, strip) local mode = 't'; local f, e = %s; "
            "if not f then return nil, e end; return string.dump(f, strip), nil end" % _loader(lua))
    out, err = _fn(lua, "compile", code.encode())(src, chunkname, strip)
    if out is None:
        raise CompileError("Lua %s compile error: %s" % (lua, _s(err)))
    if strip and lua in ("5.1", "5.2"):
        prof = standard(lua)
        chunk = puc.parse(out, prof)
        puc.strip_debug(chunk)
        return puc.dump(chunk, prof)
    return out


def _worker(lua_exe, script, inputs, lua=None):
    # Run the explicitly requested compiler or trusted comparison in a private
    # directory. Source, binary chunks and chunk names never enter command text.
    if lua_exe is not None:
        cmd = [str(Path(lua_exe).resolve()), "worker.lua"]
    else:
        code = ("from lupa.%s import LuaRuntime; "
                "LuaRuntime(encoding=None).execute(open('worker.lua', 'rb').read())" % VM_MODULES[lua])
        cmd = [sys.executable, "-B", "-c", code]
    env = {k: v for k, v in os.environ.items() if not k.startswith("LUA_INIT")}
    try:
        with tempfile.TemporaryDirectory(prefix="luarecomp-") as folder:
            root = Path(folder)
            (root / "worker.lua").write_bytes(script)
            for name, data in inputs.items():
                (root / name).write_bytes(data.encode() if isinstance(data, str) else data)
            proc = subprocess.run(cmd, cwd=root, env=env, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=30)
            if proc.returncode:
                raise CompileError("Lua process exited %d: %s" % (proc.returncode, _s(proc.stderr).strip()))
            return (root / "result").read_bytes()
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CompileError("could not run Lua: %s" % exc) from exc


_DUMP = b"""
local function read(name)
  local f = assert(io.open(name, "rb"))
  local data = f:read("*a")
  f:close()
  return data
end
local src, name = read("source"), read("name")
assert(src:byte(1) ~= 27, "expected Lua source, not bytecode")
local fn = assert((loadstring or load)(src, name, "t"))
local bytes = string.dump(fn, read("strip") == "1")
local out = assert(io.open("result", "wb"))
assert(out:write(bytes))
assert(out:close())
"""


def external_dump(src, chunkname, strip, lua_exe):
    """Compile without calling the source chunk. The executable is never read from a profile."""
    return _worker(lua_exe, _DUMP, {"source": src, "name": chunkname, "strip": b"1" if strip else b"0"})


def compare(source, data, lua, lua_exe=None):
    """Run trusted input only, in a child process so a bad VM cannot terminate the CLI."""
    script = files("luarecomp").joinpath("compare.lua").read_bytes()
    result = _worker(lua_exe, script, {"source": source, "candidate": data}, lua)
    return _s(result)


def load_check(std_bytes, lua="5.3"):
    """Load standard bytecode in the real VM without running it -> (ok, error message)."""
    code = ("function(s) local name, mode = 'chk', 'b'; local f, e = %s; return f ~= nil, e end"
            % _loader(lua))
    ok, err = _fn(lua, "load", code.encode())(std_bytes)
    return bool(ok), _s(err)


def run(std_bytes, lua="5.3", env_setup=None):
    """Load and run standard bytecode; returns the list of results (lupa values).

    `env_setup` is Lua source of a function(env) that may fill the environment table
    before the chunk runs (globals of the host VM stay visible through __index)."""
    rt = runtime(lua)
    setenv = ("setfenv(f, env)" if lua in ("5.1", "luajit2.0", "luajit2.1") else "")
    loader = ("loadstring(s, 'run')" if setenv else "load(s, 'run', 'b', env)")
    code = ("function(s, setup) local env = setmetatable({}, {__index = _G}); "
            "if setup then setup(env) end; local f, e = %s; if not f then error(e, 0) end; %s; "
            "local function pack(...) return {n = select('#', ...), ...} end; return pack(f()) end"
            % (loader, setenv))
    setup = rt.eval(env_setup) if env_setup else None
    t = rt.eval(code.encode())(std_bytes, setup)
    return [t[i] for i in range(1, t[b"n"] + 1)]
