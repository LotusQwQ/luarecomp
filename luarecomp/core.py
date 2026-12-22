# -*- coding: utf-8 -*-
"""Format-independent entry points: parse / dump / convert / compile."""
import sys

from . import luajit, puc, runtime
from .errors import FormatError
from .profile import DEFAULT_SIZES, Profile, standard


def _codec(prof):
    return luajit if prof.family == "luajit" else puc


def parse(data, prof, trace=False):
    """bytes -> Chunk (instructions and constant tags in standard form)."""
    try:
        return _codec(prof).parse(data, prof, trace)
    except FormatError as exc:
        if exc.data is None:
            exc.data = data           # lets callers print a hex dump around the offset
        raise


def dump(chunk, prof, trace=False):
    """Chunk -> bytes in the profile's format."""
    return _codec(prof).dump(chunk, prof, trace)


def convert(data, src, dst):
    """Re-encode bytes from profile `src` to profile `dst` (same VM)."""
    return dump(parse(data, src), dst)


def to_std(data, prof):
    return convert(data, prof, standard(prof.lua))


def from_std(data, prof):
    return convert(data, standard(prof.lua), prof)


def compile(src, prof, chunkname=b"=?", strip=False, *, lua_exe=None):
    """Lua source -> bytecode, using a matching interpreter for nonstandard numbers."""
    return dump(compile_chunk(src, prof, chunkname, strip, lua_exe=lua_exe), prof)


def native_compile(src, target, chunkname, strip, lua_exe):
    """Return the compiled chunk and its interpreter's stock dump layout."""
    if target.family == "luajit":
        raise runtime.CompileError("--lua requires a stock PUC Lua interpreter, not LuaJIT")
    data = runtime.external_dump(src, chunkname, strip, lua_exe)
    # A stock compiler's pointer width can differ from the destination;
    # the numeric widths used during constant folding must match exactly.
    sizes = dict(DEFAULT_SIZES[target.lua])
    if "size_t" in sizes:
        offset = 13 if target.lua == "5.3" else 8
        if len(data) > offset and data[offset] in (4, 8):
            sizes["size_t"] = data[offset]
    for key in ("integer", "number"):
        if key in sizes:
            sizes[key] = target.sizes[key]
    native = Profile({"lua": target.lua, "sizes": sizes, "endian": sys.byteorder,
                      "integral": target.integral})
    try:
        chunk = parse(data, native)
    except FormatError as exc:
        raise runtime.CompileError("--lua compiler mismatch: expected stock Lua %s with the target "
                                   "numeric types: %s" % (target.lua, exc)) from exc
    if strip and target.lua in ("5.1", "5.2"):
        puc.strip_debug(chunk)
    return chunk, native


def compile_chunk(src, lua="5.3", chunkname=b"=?", strip=False, *, lua_exe=None):
    """Compile for a VM name or a target profile, retaining standard instructions."""
    target = lua if isinstance(lua, Profile) else standard(lua)
    if lua_exe is not None:
        chunk, _ = native_compile(src, target, chunkname, strip, lua_exe)
        return chunk
    if target.needs_target_lua:
        raise runtime.CompileError("nonstandard numeric types: pass --lua PATH (Python: lua_exe=...) "
                                   "to compile with a matching Lua %s interpreter; converting constants "
                                   "after compilation can change results" % target.lua)
    return parse(runtime.compile_std(src, target.lua, chunkname, strip), standard(target.lua))


def load_check(data, prof):
    """Convert to standard bytecode and load it in the real VM -> (ok, error)."""
    return runtime.load_check(to_std(data, prof), prof.lua)


__all__ = ["Profile", "standard", "parse", "dump", "convert", "to_std", "from_std", "compile",
           "compile_chunk", "load_check"]
