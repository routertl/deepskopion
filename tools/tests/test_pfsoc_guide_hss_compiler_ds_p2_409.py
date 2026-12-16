# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""Each RISC-V compiler option the PolarFire guide names is one the installed RouteRTL accepts for this project
(DS-P2.409).

The Hart Software Services (HSS) build needs a bare-metal RISC-V compiler with a C library (newlib). The guide's
step 5 names two ways to give it one: an xPack riscv-none-elf-gcc on PATH, and any other newlib toolchain through
`hss_cross_compile:` in the linux block of targets/pfsoc_datalogger.yml. RouteRTL's own words for its remedy differ
between its refusals, and for this project it does not pick up a vendor tool tree (the project ships a toolchain
stager), so the guide is checked against what the installed RouteRTL's resolver accepts, never against its wording.
The resolver is imported from the installed RouteRTL and run on this repository, with fake compilers: one that has
a C library (it preprocesses the HSS headers) and one that has none (it fails on assert.h, as Ubuntu's
gcc-riscv64-unknown-elf does). A compiler without a C library must be refused in the same slot, so a resolver that
accepts anything cannot pass.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GUIDE = ROOT / "docs" / "getting_started" / "polarfire_soc_discovery.md"

WITH_LIBC = "#!/bin/sh\nwhile read -r _; do :; done\nexit 0\n"
WITHOUT_LIBC = '#!/bin/sh\necho "<stdin>:1:10: fatal error: assert.h: No such file or directory" >&2\nexit 1\n'


def _block() -> str:
    return re.findall(r"```bash\n(.*?)```", GUIDE.read_text(encoding="utf-8"), re.S)[0]


def _step5() -> str:
    """The guide's step 5 comment and command, up to the next numbered step."""
    block = _block()
    assert "# 5. " in block, "the guide has no step 5 (the HSS compiler step)"
    start = block.index("# 5. ")
    return block[start:block.index("\n# 6", start)]


def _xpack_prefix() -> str:
    """The PATH option's compiler prefix, as the guide spells the xPack compiler."""
    m = re.search(r"the xPack (\S+)gcc, with its bin directory on PATH", _step5())
    assert m, "step 5 does not name the xPack compiler on PATH"
    return m.group(1)


def _setting_prefix() -> str:
    """The prefix file name of the guide's `hss_cross_compile:` example."""
    m = re.search(r"hss_cross_compile: /path/to/toolchain/bin/(\S+)", _step5())
    assert m, "step 5 does not show the hss_cross_compile setting"
    return m.group(1)


def _compiler(directory: Path, name: str, script: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(script, encoding="utf-8")
    path.chmod(0o755)
    return path


def _select(monkeypatch, path_dirs: list[Path], extra_cfg: dict | None = None):
    """The installed RouteRTL's HSS compiler choice for this repository, with PATH set to *path_dirs* only."""
    from sdk.cli.commands.linux_steps import _pfsoc

    monkeypatch.setenv("PATH", ":".join(str(d) for d in path_dirs))
    # rr also chooses from its own install root (~/.routertl/toolchains, where `rr linux tools install` fetches the
    # pinned xPack) and from vendor trees found through HOME: an empty HOME keeps the choice to PATH and the setting.
    home = path_dirs[0].parent / "home"
    home.mkdir(exist_ok=True)
    monkeypatch.setenv("HOME", str(home))
    cfg = dict(_pfsoc._proj_linux_cfg(ROOT))
    cfg.pop("hss_cross_compile", None)
    cfg.update(extra_cfg or {})
    return _pfsoc._select_hss_compiler(ROOT, cfg)


def test_step_5_comes_before_the_hss_build_and_names_both_options():
    block = _block()
    assert "# 5. " in block, "the guide has no step 5 (the HSS compiler step)"
    assert block.index("# 5. ") < block.index("rr linux build")
    step = _step5()
    assert "targets/pfsoc_datalogger.yml" in step
    assert "the Vitis tree is not picked up" in step
    assert "\nrr linux doctor" in step
    assert "also needs the MSS component that step 3 (or `rr project create`) generates with Libero" in step
    assert "| RISC-V compiler (step 5) |" in GUIDE.read_text(encoding="utf-8")


def test_the_xpack_compiler_on_path_is_accepted_with_no_setting(monkeypatch, tmp_path):
    prefix = _xpack_prefix()
    good = _compiler(tmp_path / "xpack" / "bin", f"{prefix}gcc", WITH_LIBC)
    chosen_prefix, chosen = _select(monkeypatch, [good.parent])
    assert Path(chosen) == good
    assert chosen_prefix.endswith(prefix)


def test_the_xpack_compiler_is_chosen_over_one_without_a_c_library(monkeypatch, tmp_path):
    """Step 6 installs Ubuntu's compiler, which has no C library; the xPack one must still be the one used."""
    ubuntu = _compiler(tmp_path / "ubuntu" / "bin", f"{_setting_prefix()}gcc", WITHOUT_LIBC)
    good = _compiler(tmp_path / "xpack" / "bin", f"{_xpack_prefix()}gcc", WITH_LIBC)
    _, chosen = _select(monkeypatch, [ubuntu.parent, good.parent])
    assert Path(chosen) == good


def test_a_compiler_on_path_without_a_c_library_is_refused(monkeypatch, tmp_path):
    bad = _compiler(tmp_path / "xpack" / "bin", f"{_xpack_prefix()}gcc", WITHOUT_LIBC)
    with pytest.raises(RuntimeError):
        _select(monkeypatch, [bad.parent])


def test_a_newlib_toolchain_named_by_the_setting_is_accepted(monkeypatch, tmp_path):
    prefix = _setting_prefix()
    good = _compiler(tmp_path / "vendor" / "bin", f"{prefix}gcc", WITH_LIBC)
    empty = tmp_path / "empty"
    empty.mkdir()
    chosen_prefix, chosen = _select(monkeypatch, [empty], {"hss_cross_compile": str(good.parent / prefix)})
    assert Path(chosen) == good
    assert chosen_prefix == str(good.parent / prefix)


def test_the_setting_naming_a_compiler_without_a_c_library_is_refused(monkeypatch, tmp_path):
    prefix = _setting_prefix()
    bad = _compiler(tmp_path / "vendor" / "bin", f"{prefix}gcc", WITHOUT_LIBC)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(RuntimeError):
        _select(monkeypatch, [empty], {"hss_cross_compile": str(bad.parent / prefix)})
