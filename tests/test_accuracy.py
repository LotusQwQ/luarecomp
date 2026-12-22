"""Regression cases for target arithmetic, debug stripping and opt-in execution."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from util import R, RT, VERSIONS
from luarecomp import diagnose
from test_cli import call, write

NUM32 = {"lua": "5.3", "sizes": [["int", 4], ["size_t", 8], ["instruction", 4],
                                ["integer", 4], ["number", 4]]}
DAMAGE = b"return math.floor(100 * (1 - 0.8))"
LUA32 = os.environ.get("LUARECOMP_TEST_LUA32")


class CompileAccuracy(unittest.TestCase):
    def test_no_silent_narrowing(self):
        for widths in ({"number": 4}, {"integer": 4}, {"integer": 4, "number": 4}):
            with self.subTest(widths=widths), self.assertRaisesRegex(RT.CompileError, "--lua"):
                R.compile(DAMAGE, R.Profile({"lua": "5.3", "sizes": widths}))
        with tempfile.TemporaryDirectory() as d:
            source = write(d, "input.lua", DAMAGE)
            profile = write(d, "num.json", NUM32)
            dest = write(d, "result.bin", b"previous")
            rc, _, err = call("compile", source, "-p", profile, "-o", dest)
            self.assertEqual(rc, 2)
            self.assertIn("--lua", err)
            self.assertEqual(Path(dest).read_bytes(), b"previous")

    def test_numeric_conversion_warns_without_changing_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            profile = write(d, "num.json", NUM32)
            original = write(d, "original.bin", RT.compile_std(b"return 42", "5.3"))
            converted = os.path.join(d, "converted.bin")
            restored = os.path.join(d, "restored.bin")
            for cmd, src, dest in [("from-std", original, converted), ("to-std", converted, restored)]:
                rc, _, err = call(cmd, src, "-p", profile, "-o", dest)
                self.assertEqual(rc, 0, err)
                self.assertIn("numeric types differ", err)
            self.assertEqual(Path(restored).read_bytes(), Path(original).read_bytes())

    def test_wrong_compiler_width_rejected(self):
        host = RT.compile_std(DAMAGE, "5.3")
        with patch.object(RT, "external_dump", return_value=host):
            with self.assertRaisesRegex(RT.CompileError, "mismatch"):
                R.compile(DAMAGE, R.Profile(NUM32), lua_exe="lua")

    def test_target_dump_uses_its_own_header_before_conversion(self):
        # Stock Lua 5.3.6, LUA_32BITS, luac -s for DAMAGE. The float just below
        # 20 is lost if the source is first compiled by the default double VM.
        native = bytes.fromhex(
            "1b4c7561530019930d0a1a0a0408040404785600000040b94301000000000000000000000102"
            "060000000600400007404000418000002500000126000000260080000300000004056d617468"
            "0406666c6f6f7203ffff9f4101000000010000000000000000000000000000000000")
        p = R.Profile(dict(NUM32, signature="54455354"))
        with patch.object(RT, "external_dump", return_value=native):
            data = R.compile(DAMAGE, p, strip=True, lua_exe="lua")
        self.assertEqual(data, b"TEST" + native[4:])
        self.assertEqual(RT.run(R.to_std(data, p), "5.3"), [19])
        self.assertEqual(diagnose.check(data, p, compare_src=DAMAGE).stage, "compare")

    @unittest.skipUnless(LUA32, "set LUARECOMP_TEST_LUA32 to a Lua 5.3 LUA_32BITS interpreter")
    def test_target_constant_folding(self):
        p = R.Profile(dict(NUM32, signature="54455354", opcodes={"type": "affine", "add": 11}))
        for src in (DAMAGE, b"return (0.7 - 0.6) >= 0.1", b"return (16777216.0+1.0)-16777216.0"):
            with self.subTest(src=src):
                data = R.compile(src, p, b"@real.lua", lua_exe=LUA32)
                self.assertEqual(R.parse(data, p).root["source"], b"@real.lua")
                result = diagnose.check(data, p, compare_src=src, lua_exe=LUA32)
                self.assertTrue(result.ok, result.lines)
                rounded = R.from_std(RT.compile_std(src, "5.3"), p)
                self.assertEqual(diagnose.check(rounded, p, compare_src=src, lua_exe=LUA32).stage, "compare")

    def test_strip_preserves_closures_without_debug_metadata(self):
        src = b"local hidden=9; local function add(x) return hidden+x end; return add(4)"
        for v in ("5.1", "5.2"):
            if v not in VERSIONS:
                continue
            with self.subTest(vm=v):
                p = R.Profile({"lua": v, "opcodes": {"type": "affine", "add": 11}})
                stripped = R.compile(src, p, b"@private.lua", strip=True)
                self.assertNotIn(b"private.lua", stripped)
                self.assertNotIn(b"hidden", stripped)
                for _, fn in R.parse(stripped, p).walk():
                    self.assertIsNone(fn["source"])
                    self.assertEqual((fn["lines"], fn["locvars"], fn["upnames"]), ([], [], []))
                self.assertEqual(RT.run(R.to_std(stripped, p), v), [13])
                self.assertIn(b"hidden", R.compile(src, p, b"@private.lua"))


class Behavior(unittest.TestCase):
    def test_same_shape_swaps(self):
        for v in VERSIONS:
            st = R.standard(v)
            jit = v.startswith("luajit")
            suffix = "VV" if jit else ""
            probes = [
                (b"local x,y=100,30; return x-y", [("ADD"+suffix, "SUB"+suffix)]),
                (b"local x,y=12,3; return x*y", [("MUL"+suffix, "DIV"+suffix)]),
                (b"local x,y=7,7; return x<y", [("ISLT", "ISLE"), ("ISGE", "ISGT")] if jit else [("LT", "LE")]),
            ]
            for src, swaps in probes:
                with self.subTest(vm=v, src=src):
                    perm = list(range(st.isa.num))
                    for a, b in swaps:
                        i, j = st.isa.index[a], st.isa.index[b]
                        perm[i], perm[j] = perm[j], perm[i]
                    wrong = R.Profile({"lua": v, "opcodes": {"type": "table", "map": perm}})
                    data = R.compile(src, st, strip=True)
                    self.assertTrue(diagnose.check(data, wrong).ok)
                    self.assertTrue(diagnose.check(data, st, compare_src=src).ok)
                    r = diagnose.check(data, wrong, compare_src=src)
                    self.assertFalse(r.ok)
                    self.assertEqual(r.stage, "compare", r.lines)

    def test_nested_returns_globals_and_arity(self):
        st = R.standard("5.3")
        source = b"state={hp=9}; return {items={[2]='x'}},nil"
        data = R.compile(source, st)
        self.assertTrue(diagnose.check(data, st, compare_src=source).ok)
        for src, path in [(source.replace(b"9", b"7"), "state"),
                          (source.replace(b"'x'", b"'y'"), "items"),
                          (source.replace(b"[2]", b"['2']"), "items"),
                          (source[:-4], "return")]:
            with self.subTest(src=src):
                r = diagnose.check(data, st, compare_src=src)
                self.assertEqual(r.stage, "compare")
                self.assertIn(path, "\n".join(r.lines))

    def test_execution_only_when_explicit(self):
        p = R.standard("5.3")
        data = R.compile(b"error('candidate failed')", p)
        with patch.object(RT, "compare", side_effect=AssertionError("unexpected execution")):
            self.assertTrue(diagnose.check(data, p).ok)
            self.assertEqual(diagnose.check(data[:-1], p, compare_src=b"").stage, "parse")
        r = diagnose.check(data, p, compare_src=b"")
        self.assertEqual(r.stage, "compare")
        self.assertIn("candidate failed", "\n".join(r.lines))

    def test_compare_preserves_table_aliases_and_rejects_opaque_values(self):
        p = R.standard("5.3")
        src = b"local t={}; t.self=t; return t,t"
        data = R.compile(src, p)
        self.assertTrue(diagnose.check(data, p, compare_src=src).ok)
        other = b"local a,b={},{}; a.self=a; b.self=b; return a,b"
        self.assertEqual(diagnose.check(data, p, compare_src=other).stage, "compare")
        opaque = b"return function() end"
        self.assertEqual(diagnose.check(R.compile(opaque, p), p, compare_src=opaque).stage, "compare")

    def test_cli_compare(self):
        with tempfile.TemporaryDirectory() as d:
            src = write(d, "known.lua", "return {hp=70}")
            data = write(d, "a.bin", R.compile(b"return {hp=130}", R.standard("5.3")))
            args = ["check", "-p", "lua53", "--json", data]
            self.assertEqual(json.loads(call(*args)[1])[0]["comparison"], "not_run")
            rc, report, _ = call(*args, "--compare-run", src)
            self.assertEqual(rc, 1)
            result = json.loads(report)[0]
            self.assertEqual(result["stage"], "compare")
            self.assertIn("hp", "\n".join(result["details"]))
            self.assertEqual(call(*args, data, "--compare-run", src)[0], 2)
