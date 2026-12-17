# luarecomp

[简体中文](README.zh-CN.md) · [Profile examples](profiles/) · [Design notes (中文)](docs/DESIGN.md) · [MIT](LICENSE)

Convert Lua bytecode between a **custom binary layout** and the **standard dump for the same VM**. Check a whole build for incompatible chunks and see where each one failed: parsing, a byte-for-byte round trip, static instruction checks, or loading in a real Lua VM.

Supports PUC Lua 5.1, 5.2, 5.3, 5.4 and LuaJIT 2.0, 2.1. Compilation and loading use [lupa](https://github.com/scoder/lupa). Each layout is a JSON profile. This is not a source decompiler or a translator between VM versions.

## Try a round trip

Use Python 3.10+ in a virtual environment. From a fresh clone:

```sh
git clone https://github.com/LotusQwQ/luarecomp.git
cd luarecomp
python -m pip install .
python -c "from pathlib import Path; Path('demo.lua').write_text('return 6 * 7')"
luarecomp compile demo.lua -p example_custom -o demo.bytes
luarecomp check -p example_custom demo.bytes
luarecomp to-std demo.bytes -p example_custom -o demo.luac
luarecomp check -p lua53 demo.luac
```

Both checks should end with `1/1 OK`. The [fictional profile](profiles/example_custom.json) changes the signature, constant tags and opcode numbering. Try `luarecomp check -p lua53 demo.bytes` to see how the wrong profile fails at the signature, before the VM sees the chunk.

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

Keep the VM and compiler settings paired. `inspect` can suggest a draft from samples, but a header match does not establish which instruction mapping is correct. See the [profile reference (中文)](README.zh-CN.md#profile-参考) for field order, encodings and layouts.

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

`verify` is static. `check` also attempts a real load, without calling the chunk. A successful check cannot distinguish every semantically different instruction with identical operands. Confirm behavior on your target with known inputs and outputs.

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

Use only code and assets you own or have permission to modify. Treat bytecode and profile plugins as executable inputs. Do not load or run untrusted chunks. This project does not unpack or decrypt containers, bypass signing or access controls, or support cheating. See the [full usage policy](README.zh-CN.md#使用边界与免责声明).

For [bug reports](https://github.com/LotusQwQ/luarecomp/issues), include the command, VM and lupa versions, first failing stage and a small synthetic reproduction. Do not upload proprietary scripts, keys or private profiles.
