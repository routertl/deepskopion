# rr unknown-llm (AI-generated)
# SPDX-FileCopyrightText: 2026 Daniel J. Mazure
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""DS-P2.498: the rr_ddr_stream version the image is built with reaches a readable register.

Before DS-P2.498 both DDR bodies in deepskopion_core (i_ddr_burst, rr.ddr_stream_axi; i_ddr_burst_fic,
rr.ddr_stream_fic) left version_o unassociated, so no image could report which rr_ddr_stream it carried. These checks
pin the wiring and bind three declarations of the version to one another:

  * the vendored package constant (libs/routertl/rr_ddr_stream/rtl/ddr_stream_pkg.vhd),
  * the version ip.lock resolved for routertl/rr_ddr_stream,
  * the expected value DDR_STREAM_VERSION declares in project_regbank.yml and runtimes/de25_regbank_map.yml (the
    value a board run checks the read-back against).

The read-back itself is simulated in hw/sim/cocotb/tests/infra/ddr_stream_version_ds_p2_498.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "hw" / "rtl" / "deepskopion_core.vhd"
PKG = ROOT / "libs" / "routertl" / "rr_ddr_stream" / "rtl" / "ddr_stream_pkg.vhd"
REG_ADDR = 0x0178


def _strip_comments(vhdl: str) -> str:
    return re.sub(r"--[^\n]*", "", vhdl)


def _generate_block(text: str, label: str) -> str:
    m = re.search(rf"\b{label}\s*:\s*if\b(.*?)\bend\s+generate\s+{label}\s*;", text, re.S)
    assert m, f"generate block {label} not found in deepskopion_core.vhd"
    return m.group(1)


def _vendored_version() -> int:
    text = PKG.read_text()
    vals = []
    for field in ("MAJOR", "MINOR", "PATCH"):
        m = re.search(rf"constant\s+C_DDR_STREAM_VER_{field}\s*:\s*natural\s*:=\s*(\d+)\s*;", text)
        assert m, f"C_DDR_STREAM_VER_{field} not found in {PKG.relative_to(ROOT)}"
        vals.append(int(m.group(1)))
    return (vals[0] << 24) | (vals[1] << 16) | (vals[2] << 8)


def _register(path: Path) -> dict:
    regs = yaml.safe_load(path.read_text())["registers"]
    hits = [r for r in regs if r["name"] == "DDR_STREAM_VERSION"]
    assert len(hits) == 1, f"{path.relative_to(ROOT)}: {len(hits)} DDR_STREAM_VERSION entries"
    return hits[0]


def test_both_ddr_bodies_associate_version_o():
    text = _strip_comments(CORE.read_text())
    for label, entity in (("gen_ddr_axi", "ddr_stream_axi"), ("gen_ddr_fic", "ddr_stream_fic")):
        block = _generate_block(text, label)
        assert re.search(rf"entity\s+rr\.{entity}\b", block), f"{label} does not instantiate rr.{entity}"
        assert re.search(r"\bversion_o\s*=>\s*ddrStreamVersion\b", block), (
            f"{label}: rr.{entity} version_o is not associated with ddrStreamVersion")


def test_no_ddr_body_reads_zero():
    text = _strip_comments(CORE.read_text())
    m = re.search(r"\bgen_ddr_version_none\s*:\s*if\s+(.*?)\s+generate\b(.*?)\bend\s+generate\s+gen_ddr_version_none\s*;",
                  text, re.S)
    assert m, "no generate arm drives ddrStreamVersion when G_DDR_BACKEND elaborates no DDR body"
    cond, body = m.group(1), m.group(2)
    assert re.fullmatch(r'G_DDR_BACKEND\s*/=\s*"axi"\s+and\s+G_DDR_BACKEND\s*/=\s*"fic"', cond.strip()), (
        f"the zero arm must cover exactly the backends with no DDR body, condition is: {cond.strip()}")
    assert re.fullmatch(r"\s*ddrStreamVersion\s*<=\s*\(\s*others\s*=>\s*'0'\s*\)\s*;\s*", body), (
        f"the zero arm must drive ddrStreamVersion to all zeros, body is: {body.strip()}")


def test_version_feeds_the_register_slot_every_clock():
    text = _strip_comments(CORE.read_text())
    assert re.search(r"telemetryIn\(\s*C_INDEX_DDR_STREAM_VERSION\s*/\s*4\s*\)\.data\s*<=\s*ddrStreamVersion\s*;", text), (
        "telemetryIn(C_INDEX_DDR_STREAM_VERSION / 4).data is not fed from ddrStreamVersion")
    assert re.search(r"telemetryIn\(\s*C_INDEX_DDR_STREAM_VERSION\s*/\s*4\s*\)\.valid\s*<=\s*'1'\s*;", text), (
        "telemetryIn(C_INDEX_DDR_STREAM_VERSION / 4).valid is not held at '1'")
    pkg = (ROOT / "hw" / "rtl" / "pkg" / "system_regbank_pkg.vhd").read_text()
    m = re.search(r"constant\s+C_INDEX_DDR_STREAM_VERSION\s*:\s*integer\s*:=\s*(\d+)\s*;", pkg)
    assert m and int(m.group(1)) == REG_ADDR, "system_regbank_pkg: C_INDEX_DDR_STREAM_VERSION is not 0x0178 (376)"


def test_register_is_read_only_and_checked_not_exempt():
    for path in (ROOT / "project_regbank.yml", ROOT / "runtimes" / "de25_regbank_map.yml"):
        reg = _register(path)
        assert int(str(reg["address"]), 0) == REG_ADDR, f"{path.name}: DDR_STREAM_VERSION address {reg['address']}"
        assert reg["access"] == "RO", f"{path.name}: DDR_STREAM_VERSION access {reg['access']}"
        assert "exempt" not in reg, f"{path.name}: DDR_STREAM_VERSION must be checked by value, not exempt"


def test_declared_expected_value_is_the_vendored_package_and_the_locked_version():
    vendored = _vendored_version()
    assert vendored == 0x0003_0B00, f"vendored rr_ddr_stream constant is {vendored:#010x}, pinned 0x00030B00 (0.3.11)"

    lock = yaml.safe_load((ROOT / "ip.lock").read_text())
    resolved = str(lock["routertl/rr_ddr_stream"]["resolved_version"])
    major, minor, patch = (int(x) for x in resolved.split("."))
    assert (major << 24) | (minor << 16) | (patch << 8) == vendored, (
        f"ip.lock resolves rr_ddr_stream {resolved}, the vendored package declares {vendored:#010x}")

    for path in (ROOT / "project_regbank.yml", ROOT / "runtimes" / "de25_regbank_map.yml"):
        reg = _register(path)
        assert int(str(reg["expected"]), 0) == vendored, (
            f"{path.name}: DDR_STREAM_VERSION expected {reg['expected']}, the vendored package is {vendored:#010x}")
