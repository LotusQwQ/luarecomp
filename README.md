# luarecomp

[简体中文](https://github.com/LotusQwQ/luarecomp/blob/main/README.zh-CN.md) · [Profile examples](https://github.com/LotusQwQ/luarecomp/tree/main/profiles) · [Design notes (中文)](https://github.com/LotusQwQ/luarecomp/blob/main/docs/DESIGN.md) · [No-Cheats License](https://github.com/LotusQwQ/luarecomp/blob/main/LICENSE)

Compile Lua source for a custom bytecode layout, convert it back to a standard dump for the same VM, and check an entire build for incompatible chunks. The CLI and Python API support **Lua 5.1–5.4 and LuaJIT 2.0/2.1**. A JSON profile describes each layout.

## Install and try it

Use Python 3.10+ in a virtual environment:

```sh
python -m pip install luarecomp
luarecomp doctor
luarecomp demo
```

The installer includes eight profiles and pulls in [lupa](https://github.com/scoder/lupa) for the Lua runtimes. The demo needs no external Lua installation, input files or network access. It compiles `35 + 7` using the example layout, converts it to standard Lua 5.3, rebuilds the original bytes and checks that both programs return **42**.

- **CLI only:** `pipx install luarecomp` keeps dependencies isolated.
- **Command not found?** Run `python -m luarecomp doctor` and `python -m luarecomp demo` with the same Python used for installation.
- **Missing VM?** `doctor` tests each runtime by compiling, loading and running code. It requires Lua 5.3 for the demo; some lupa builds omit LuaJIT. Use `doctor --require-all --json` in CI to require all six.
- **From a checkout:** run `python -m pip install .` in the repository root.

## Try a round trip with files

In a scratch directory:

```sh
python -c "from pathlib import Path; Path('demo.lua').write_text('return 6 * 7')"
luarecomp compile demo.lua -p example_custom -o demo.bytes
luarecomp check -p example_custom demo.bytes
luarecomp to-std demo.bytes -p example_custom -o demo.luac
luarecomp check -p lua53 demo.luac
```

Both checks should end with `1/1 OK`. The [fictional profile](https://github.com/LotusQwQ/luarecomp/blob/main/profiles/example_custom.json) changes the signature, constant tags and opcode numbering. Try `luarecomp check -p lua53 demo.bytes` to see how the wrong profile fails at the signature, before the VM sees the chunk.

To write the custom format again:

```sh
luarecomp from-std demo.luac -p example_custom -o rebuilt.bytes
python -c "from pathlib import Path; assert Path('demo.bytes').read_bytes() == Path('rebuilt.bytes').read_bytes()"
```

## Choose a profile

Use `lua51`, `lua52`, `lua53`, `lua54`, `luajit20`, `luajit21`, or a path to a JSON file. The two example profiles are synthetic. A minimal profile for a Lua 5.3 build that only changes its signature looks like this:

```json
{
  "name": "demo53",
  "lua": "5.3",
  "signature": "44454d4f"
}
```

Keep the VM and compiler settings paired. `inspect` can suggest a draft from samples, but a header match does not establish which instruction mapping is correct. See the [profile reference (中文)](https://github.com/LotusQwQ/luarecomp/blob/main/README.zh-CN.md#profile-参考) for field order, encodings and layouts.

### Match the target's arithmetic

For PUC Lua with nonstandard numeric types (e.g. Lua 5.3 built with `LUA_32BITS`), pass the path to a trusted, matching **Lua interpreter**, not `luac`. Use a stock dump layout in that interpreter; the profile describes the output format. Folding constants in double precision before rounding to a float can change a result or branch. A missing or incompatible compiler fails before writing the output.

```sh
luarecomp compile prices.lua -p target.json --lua /path/to/lua -o prices.bytes
luarecomp check -p target.json prices.bytes --compare-run prices.lua --lua /path/to/lua
```

`--lua` is also available for source inputs to `build-table`, `inject` and `match-ops`. In Python pass `lua_exe=...` to `compile` or `diagnose.check`. Format conversion alone cannot change compiler decisions or emulate target arithmetic. `--strip` discards source names, line tables and local/upvalue names, including on Lua 5.1 and 5.2.

## Check a release directory

```sh
luarecomp check -p example_custom --json -q "dist/*.bytes"
```

The command writes a JSON array to stdout. Exit code `0` means every file passed, `1` means at least one check failed, and `2` means a command or input error. The last case can produce text on stderr instead of JSON. Use the same command in a build job or a local coding assistant. Start with the first failing stage:

| Stage | What to check next |
| --- | --- |
| `parse` | Compare the reported field and byte offset with the target compiler's format. |
| `round-trip` | The file parsed but did not serialize identically. Look for an unrepresented field or encoding. |
| `verify` | Check instruction operands, registers and constants. Some VMs accept invalid instructions at load time. |
| `load` | Compare the local lupa build with the target VM, including LuaJIT flags and revision. |
| `compare` | Check the returned values, global writes, interpreter and any runtime error. |

`verify` is static. Default `check` also loads but never calls the chunk. Instructions such as ADD and SUB can pass the same structural checks.

For **trusted inputs only**, `check --compare-run original.lua` (Python: `diagnose.check(data, profile, compare_src=source)`) runs the reference and one converted chunk with no arguments. It compares return count, scalar types, nested raw table contents and direct global writes in separate environments. Use deterministic probes returning data, not functions. This is a child process, **not a sandbox**. It does not check host I/O, metatable behavior or unexercised paths. The JSON field `comparison` is `not_run`, `matched` or `failed`.

### LuaJIT 2.1 bit operators

A dump with the `BITOP` flag (`0x10`) needs [LuaJIT 2.1.1784535649 or newer](https://luajit.org/extensions.html) to load. You can inspect, statically verify and round-trip it with luarecomp even if the LuaJIT in your lupa wheel is older. In that case, `check` correctly reports a load failure. Do not strip the flag. Check your local revision with:

```sh
python -c "from lupa.luajit21 import LuaRuntime; print(LuaRuntime().eval('jit.version'))"
```

On Windows x64 with Python 3.13, the same test chunk failed to load with lupa 2.8 (LuaJIT 2.1.1774896198) and passed with lupa 2.9 (2.1.1795877850). Check the actual bundled revision on your platform.

For a profile specifying the exact dump `flags` with BITOP set, opcode maps use the new 104-entry table. Existing profiles without explicit flags retain the legacy 97-entry mapping size. Group samples by flags before mapping analysis.

## Python API

```python
import luarecomp as lua
from luarecomp import diagnose

profile = lua.Profile.load("example_custom")
custom = lua.compile(b"return 6 * 7", profile)
report = diagnose.check(custom, profile).as_dict()
if not report["ok"]:
    raise ValueError(report["details"])
standard = lua.to_std(custom, profile)
assert lua.from_std(standard, profile) == custom
```

## Testing and scope

Run `python -m unittest discover -s tests` from the repository. The suite uses synthetic formats and compiler output. Set `LUARECOMP_REQUIRE_ALL=1` to require all six VMs and `LUARECOMP_SLOW=1` for the large-function corpus. Some lupa wheels omit LuaJIT.

This is not a source decompiler or a translator between VM versions. Use only code and assets you own or have permission to modify. Treat bytecode and profile plugins as executable inputs. Do not load or run untrusted chunks. This project does not unpack or decrypt containers, bypass signing or access controls, or support cheating. See the [project support policy](https://github.com/LotusQwQ/luarecomp/blob/main/README.zh-CN.md#使用边界与免责声明).

For [bug reports](https://github.com/LotusQwQ/luarecomp/issues), include the command, the relevant VM and lupa versions from `doctor`, first failing stage and a small synthetic reproduction. Do not upload proprietary scripts, keys or private profiles.

## License

The [luarecomp No-Cheats License 1.0](https://github.com/LotusQwQ/luarecomp/blob/main/LICENSE) is a source-available license based on MIT. You may use, copy, modify, merge, publish, distribute, sublicense and sell the software, including for commercial purposes. Keep the copyright and full permission notice, including the restriction below, in all copies or substantial portions of the software.

The only added restriction is that you may not use luarecomp, in whole or in part, modified or not, to create or distribute game cheats. This also prohibits distributing cheats made with luarecomp or containing its code, whether for free or for payment.

A cheat is code designed to give a player an unfair advantage in violation of the game developer's or operator's rules. Activities expressly authorized by the developer or operator are exempt.

The license bundled with each release applies to that release. [v2.1.0](https://github.com/LotusQwQ/luarecomp/blob/v2.1.0/LICENSE) and earlier MIT releases remain under MIT.
