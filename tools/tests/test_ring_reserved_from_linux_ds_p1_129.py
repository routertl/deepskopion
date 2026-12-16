# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""Every target whose fabric writes a DDR ring keeps that ring out of Linux's RAM (DS-P1.129).

The PL's DDR stream writer owns G_DDR_BASE_ADDR .. + 2**G_DDR_WIN_WIDTH. When that range lies inside a memory node
of the device tree, Linux may hand its pages to a process or the page cache and the fabric overwrites them: silent
memory corruption. The Zybo ring (0x1000_0000, 256 MiB) sat inside memory@0 with no reservation until DS-P1.129.

The ring is read from the RTL generics, never retyped: the top's own default or the generic map that instantiates
the core. Every target with a linux block and one of those tops must declare a /reserved-memory child with no-map
whose reg covers the ring. A new top that sets the ring generics without an entry in RING_SOURCES fails this test.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]

# top module -> the file whose generics or generic map give its ring
RING_SOURCES = {
    "deepskopion_top": "hw/rtl/deepskopion_top.vhd",
    "deepskopion_de25_top": "hw/rtl/de25/deepskopion_de25_top.vhd",
    "deepskopion_pfsoc_top": "hw/rtl/pfsoc/deepskopion_pfsoc_fabric.vhd",
}
CORE = "hw/rtl/deepskopion_core.vhd"  # the core declares the generics; its default is set again by deepskopion_top
_HEX = r'x"([0-9A-Fa-f_]+)"'


def ring_of(vhdl: str) -> tuple[int, int] | None:
    """(base, size) from a generic map `G_DDR_BASE_ADDR => x"..", G_DDR_WIN_WIDTH => n` or the entity defaults."""
    base = re.search(r"G_DDR_BASE_ADDR\s*(?:=>|:\s*unsigned\([^)]*\)\s*:=)\s*" + _HEX, vhdl)
    width = re.search(r"G_DDR_WIN_WIDTH\s*(?:=>|:\s*integer\s*:=)\s*(\d+)", vhdl)
    if not base or not width:
        return None
    return int(base.group(1).replace("_", ""), 16), 1 << int(width.group(1))


def _targets() -> list[Path]:
    """The shipped products. The bench targets are checked by the _bench.py sibling, which the export drops."""
    return sorted((ROOT / "targets").glob("*.yml"))


def _cells(reg: list[int]) -> tuple[int, int]:
    if len(reg) == 2:
        return reg[0], reg[1]
    if len(reg) == 4:
        return (reg[0] << 32) | reg[1], (reg[2] << 32) | reg[3]
    raise ValueError(f"reg {reg} is neither 1/1 nor 2/2 cells")


def problems(name: str, target: dict, ring: tuple[int, int]) -> list[str]:
    linux = target.get("linux") or {}
    nodes = linux.get("dt_nodes") or []
    base, size = ring
    for node in nodes:
        path, props = node.get("path", ""), node.get("properties") or {}
        if path.startswith("/reserved-memory/") and "no-map" in props and "reg" in props:
            start, length = _cells(list(props["reg"]))
            if start <= base and base + size <= start + length:
                return []
    return [f"{name}: ring {base:#x}+{size:#x} has no /reserved-memory no-map node covering it"]


def test_every_ring_bearing_top_is_listed():
    files = subprocess.run(["git", "-C", str(ROOT), "grep", "-l", "-E", r"G_DDR_BASE_ADDR\s*(=>|:)", "--", "*.vhd"],
                           capture_output=True, text=True, check=True).stdout.split()
    setting = {f for f in files if not f.startswith("libs/") and "/sim/" not in f and ring_of((ROOT / f).read_text(
        encoding="utf-8", errors="replace")) is not None}
    assert setting - {CORE} == set(RING_SOURCES.values()), setting


def check_targets(paths: list[Path]) -> tuple[list[str], list[str]]:
    """(checked target stems, problems) for every target in *paths* with a linux block and a ring-bearing top."""
    checked, bad = [], []
    for path in paths:
        target = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        top = (target.get("project") or {}).get("top_module") or target.get("top_module")
        if top not in RING_SOURCES or not target.get("linux"):
            continue
        ring = ring_of((ROOT / RING_SOURCES[top]).read_text(encoding="utf-8"))
        assert ring is not None, f"{RING_SOURCES[top]} no longer sets the ring generics"
        checked.append(path.stem)
        bad += problems(path.stem, target, ring)
    return checked, bad


def test_every_linux_target_with_a_ring_reserves_it():
    checked, bad = check_targets(_targets())
    assert {"zybo_datalogger", "de25_datalogger", "pfsoc_datalogger"} <= set(checked), checked
    assert bad == [], bad


def test_a_missing_or_short_reservation_is_reported():
    ring = (0x1000_0000, 0x1000_0000)
    node = {"path": "/reserved-memory/r@10000000", "properties": {"reg": [0x1000_0000, 0x1000_0000], "no-map": ""}}
    assert problems("t", {"linux": {"dt_nodes": [node]}}, ring) == []
    assert problems("t", {"linux": {"dt_nodes": []}}, ring) != []
    short = {**node, "properties": {"reg": [0x1000_0000, 0x0800_0000], "no-map": ""}}
    assert problems("t", {"linux": {"dt_nodes": [short]}}, ring) != []
    mapped = {**node, "properties": {"reg": [0x1000_0000, 0x1000_0000]}}
    assert problems("t", {"linux": {"dt_nodes": [mapped]}}, ring) != []
    assert ring_of('G_DDR_BASE_ADDR : unsigned(31 downto 0) := x"1000_0000";\n'
                   'G_DDR_WIN_WIDTH : integer := 28') == ring
