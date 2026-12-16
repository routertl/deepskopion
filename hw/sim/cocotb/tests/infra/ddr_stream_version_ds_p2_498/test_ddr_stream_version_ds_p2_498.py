# rr unknown-llm (AI-generated)
# SPDX-FileCopyrightText: 2026 Daniel J. Mazure
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""DS-P2.498: DDR_STREAM_VERSION (0x0178) reads the rr_ddr_stream version the image was built with.

deepskopion_core is elaborated once per DDR backend (tb_ddr_stream_version_ds_p2_498, G_DDR_BACKEND generic) and the
register is read through the core's own AXI-lite port, so the whole path is real: rr_ddr_stream version_o, the core's
telemetryIn slot, the generated regbank and its read mux.

  * positive control, every backend: CONTRACT_ABI_VER (0x0028) reads 0x00020000, so the read path works and a 0 below
    is not a dead bus;
  * "axi" (Zynq/DE25 body) and "fic" (PolarFire body): 0x0178 reads C_DDR_STREAM_VERSION as declared by the vendored
    libs/routertl/rr_ddr_stream/rtl/ddr_stream_pkg.vhd ({MAJOR, MINOR, PATCH, 0}, parsed when the test runs, so a
    re-pin moves the expectation with the package; tools/tests/test_ddr_stream_version_ds_p2_498.py binds that package
    to ip.lock and to the register's declared expected value);
  * "none" (no DDR body, testbench-only): 0x0178 reads 0.

Mutants: leaving version_o unassociated in either body (the main before DS-P2.498) reads 0 or 'U' and turns that
backend red; driving the "none" arm from anything but zero turns "none" red.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge


def _find_root(start: Path) -> Path:
    for p in [start, *start.parents]:
        if (p / "project.yml").exists() and (p / "hw" / "rtl").is_dir():
            return p
    raise RuntimeError("deepskopion root (project.yml + hw/rtl) not found")


DEEPSKOPION_ROOT = _find_root(Path(__file__).resolve())

DDR_STREAM_VERSION = 0x0178
CONTRACT_ABI_VER = 0x0028
CONTRACT_ABI_VER_VALUE = 0x0002_0000
BACKENDS = ("axi", "fic", "none")


def vendored_ddr_stream_version(root: Path = DEEPSKOPION_ROOT) -> int:
    """C_DDR_STREAM_VERSION of the vendored rr_ddr_stream, from its package's three constants."""
    text = (root / "libs" / "routertl" / "rr_ddr_stream" / "rtl" / "ddr_stream_pkg.vhd").read_text()
    parts = []
    for field in ("MAJOR", "MINOR", "PATCH"):
        m = re.search(rf"constant\s+C_DDR_STREAM_VER_{field}\s*:\s*natural\s*:=\s*(\d+)\s*;", text)
        assert m, f"C_DDR_STREAM_VER_{field} not found in the vendored ddr_stream_pkg.vhd"
        parts.append(int(m.group(1)))
    major, minor, patch = parts
    return (major << 24) | (minor << 16) | (patch << 8)


async def axil_read(dut, addr: int) -> int:
    dut.S_AXIL_ARADDR.value = addr
    dut.S_AXIL_ARVALID.value = 1
    dut.S_AXIL_RREADY.value = 1
    for _ in range(200):
        await RisingEdge(dut.CLK_SYS)
        if int(dut.S_AXIL_ARREADY.value):
            dut.S_AXIL_ARVALID.value = 0
            break
    else:
        raise AssertionError(f"read of {addr:#06x} was never accepted")
    for _ in range(200):
        if int(dut.S_AXIL_RVALID.value):
            break
        await RisingEdge(dut.CLK_SYS)
    assert int(dut.S_AXIL_RVALID.value), f"no read data for {addr:#06x}"
    assert dut.S_AXIL_RDATA.value.is_resolvable, f"read of {addr:#06x} returned {dut.S_AXIL_RDATA.value} (X/U bits)"
    v = int(dut.S_AXIL_RDATA.value)
    await RisingEdge(dut.CLK_SYS)
    return v


@cocotb.test()
async def test_ddr_stream_version_reads_the_built_version(dut):
    backend = os.environ["DS_P2498_BACKEND"]
    assert backend in BACKENDS, f"unknown backend {backend!r}"
    cocotb.start_soon(Clock(dut.CLK_SYS, 10, units="ns").start())
    cocotb.start_soon(Clock(dut.CLK_DDR, 7, units="ns").start())
    dut.S_AXIL_ARADDR.value = 0
    dut.S_AXIL_ARVALID.value = 0
    dut.S_AXIL_RREADY.value = 0
    dut.RST_SYS.value = 1
    dut.RST_DDR.value = 1
    await ClockCycles(dut.CLK_SYS, 10)
    dut.RST_SYS.value = 0
    dut.RST_DDR.value = 0
    await ClockCycles(dut.CLK_SYS, 20)

    abi = await axil_read(dut, CONTRACT_ABI_VER)
    assert abi == CONTRACT_ABI_VER_VALUE, (
        f"positive control ({backend}): CONTRACT_ABI_VER reads {abi:#010x}, expected {CONTRACT_ABI_VER_VALUE:#010x}")

    expected = 0 if backend == "none" else vendored_ddr_stream_version()
    got = await axil_read(dut, DDR_STREAM_VERSION)
    assert got == expected, (
        f"DDR_STREAM_VERSION ({backend}) reads {got:#010x}, expected {expected:#010x}")


def main() -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "commit_addr_crossing"))
    import routertl_core as _rrc

    sys.path.insert(0, str(Path(_rrc.__file__).resolve().parents[1] / "sim" / "cocotb"))
    from engine.simulation import run_simulation
    from test_commit_addr_crossing import _seed_regbank_rom_symlinks, get_commit_addr_crossing_sources

    root = DEEPSKOPION_ROOT
    _seed_regbank_rom_symlinks(root)
    libs = get_commit_addr_crossing_sources(root)
    here = Path(__file__).resolve().parent
    old_tb = str(root / "hw" / "sim" / "cocotb" / "tests" / "infra" / "commit_addr_crossing" / "tb_commit_addr_crossing.vhd")
    libs["tich"] = [str(here / "tb_ddr_stream_version_ds_p2_498.vhd") if p == old_tb else p for p in libs["tich"]]
    assert str(here / "tb_ddr_stream_version_ds_p2_498.vhd") in libs["tich"], "testbench not substituted"
    for backend in BACKENDS:
        run_simulation(
            top_level="tb_ddr_stream_version_ds_p2_498",
            module="test_ddr_stream_version_ds_p2_498",
            top_level_lang="vhdl",
            generics={"G_DDR_BACKEND": backend},
            extra_env={"DS_P2498_BACKEND": backend},
            waves=False,
            verbose=False,
            work_lib="tich",
            custom_libraries=libs,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
