"""Local installation checks and a self-contained bytecode example."""
from importlib import metadata, resources
import platform
import sys

from . import __version__, core, diagnose, runtime
from .errors import RecompError
from .profile import Profile

_SOURCE = b"local base, bonus = 35, 7; return base + bonus"


def _probe(lua):
    vm = runtime.runtime(lua)
    version = vm.eval(b"jit.version" if lua.startswith("luajit") else b"_VERSION")
    data = runtime.compile_std(_SOURCE, lua, b"=doctor")
    ok, err = runtime.load_check(data, lua)
    if not ok:
        raise RecompError("cannot load compiler output: %s" % err)
    if runtime.run(data, lua) != [42]:
        raise RecompError("unexpected result for 35 + 7")
    info = {"version": version.decode(), "ok": True}
    if lua == "luajit2.1":
        info["bitop"] = vm.eval(b"loadstring('local a,b=...; return a & b') ~= nil")
    return info


def doctor(require_all=False):
    try:
        lupa = metadata.version("lupa")
    except metadata.PackageNotFoundError:
        lupa = None

    engines = {}
    for lua in runtime.VM_MODULES:
        try:
            engines[lua] = _probe(lua)
        except (RecompError, ImportError, OSError, RuntimeError) as exc:
            engines[lua] = {"ok": False, "error": str(exc)}

    problems = []
    for name in (*runtime.VM_MODULES.values(), "example_custom", "example_deep"):
        try:
            Profile.load(name, builtin_only=True)
        except (RecompError, OSError) as exc:
            problems.append("%s: %s" % (name, exc))
    if not resources.files("luarecomp").joinpath("compare.lua").is_file():
        problems.append("missing compare.lua")
    required = engines if require_all else ("5.3",)
    ok = lupa is not None and not problems and all(engines[v]["ok"] for v in required)
    arch = platform.machine() or ("64-bit" if sys.maxsize > 2**32 else "32-bit")
    return {"ok": ok, "luarecomp": __version__, "python": platform.python_version(),
            "executable": sys.executable, "platform": platform.system() + " " + arch,
            "lupa": lupa, "engines": engines, "package_errors": problems}


def demo():
    """Never use a profile or script from the caller's working directory."""
    prof = Profile.load("example_custom", builtin_only=True)
    custom = core.compile(_SOURCE, prof, b"=demo")
    report = diagnose.check(custom, prof, compare_src=_SOURCE)
    if not report.ok:
        raise RecompError("demo failed at %s: %s" % (report.stage, "; ".join(report.lines)))
    std = core.to_std(custom, prof)
    if core.from_std(std, prof) != custom:
        raise RecompError("demo failed: the rebuilt custom bytecode differs")
    result = runtime.run(std, prof.lua)
    if result != [42]:
        raise RecompError("demo failed: expected 42, got %r" % result)
    return {"ok": True, "source": _SOURCE.decode(), "profile": prof.name, "lua": prof.lua,
            "custom_bytes": len(custom), "standard_bytes": len(std), "byte_exact": True,
            "comparison": report.data["comparison"], "result": result[0]}
