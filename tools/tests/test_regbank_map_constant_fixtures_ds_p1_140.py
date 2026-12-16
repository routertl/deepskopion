# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""DS-P1.140: the desk boards of the DE25 replay tests seed exactly the constants the register map declares.

routertl's map-access preamble reads every register of runtimes/de25_regbank_map.yml that declares an ``expected:``
value before it grades a requirement. The desk tests run on a fake board that answers only the constants they seed and
reads 0 everywhere else. When f4af70d8 added DDR_STREAM_VERSION (0x0178, expected 0x00030B00) to the map, the three
fixtures below kept seeding the three older constants, the preamble failed with "map-access-unproven" on every desk
run, and only the nightly suite noticed. This test compares each fixture with the map, so the next declared constant
fails here, at the desk, in the commit that adds it.
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from export_inputs import require  # noqa: E402  (the public export drops one of the three files)

ROOT = Path(__file__).resolve().parents[2]
MAP = ROOT / "runtimes" / "de25_regbank_map.yml"
TESTS = ROOT / "tools" / "tests"
#: test file -> the name its seeded-constants dict is assigned to.
FIXTURES = {
    "test_de25_hw_contract_p2_161.py": "MAP_CONSTANTS",
    "test_de25_sustained_drain_ds_p2_267.py": "CONSTANTS",
    "test_hw_run_hps_devmem_ds_t2_88.py": "CONSTANTS",
}


def _int(value) -> int:
    return value if isinstance(value, int) else int(str(value), 0)


def declared_constants() -> dict[int, int]:
    """Absolute address -> value for every map register whose declared ``expected:`` is not 0 (0 is what an
    unseeded fake board already reads)."""
    data = yaml.safe_load(MAP.read_text(encoding="utf-8"))
    base = _int(data["base_address"])
    assert data.get("address_mode") == "bytes", "the map's addresses are no longer byte offsets"
    return {base + _int(r["address"]): _int(r["expected"])
            for r in data["registers"] if "expected" in r and _int(r["expected"]) != 0}


def seeded_constants(path: Path, name: str) -> dict[int, int]:
    """The dict literal assigned to *name* anywhere in *path*, read with the Python parser (never a regex)."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found = [node.value for node in ast.walk(tree) if isinstance(node, ast.Assign)
             and any(isinstance(t, ast.Name) and t.id == name for t in node.targets)]
    assert len(found) == 1, f"{path.name}: expected one assignment to {name}, found {len(found)}"
    return {_int(k): _int(v) for k, v in ast.literal_eval(found[0]).items()}


def test_the_map_declares_the_known_constants():
    """Control: the reader finds the map's constants, so the comparison below cannot pass on an empty set."""
    declared = declared_constants()
    assert declared[0x2000000C] == 0x00030000, "REGBANK_VERSION"
    assert declared[0x20000178] == 0x00030B00, "DDR_STREAM_VERSION"
    assert len(declared) >= 4


@pytest.mark.parametrize("filename", sorted(FIXTURES))
def test_fixture_seeds_exactly_the_declared_constants(filename):
    seeded = seeded_constants(require(f"tools/tests/{filename}"), FIXTURES[filename])
    declared = declared_constants()
    missing = {hex(a): hex(v) for a, v in declared.items() if seeded.get(a) != v}
    extra = {hex(a): hex(v) for a, v in seeded.items() if a not in declared}
    assert not missing and not extra, (
        f"{filename} {FIXTURES[filename]} differs from {MAP.relative_to(ROOT)}: missing or wrong {missing}, "
        f"not declared {extra}. A fake board without a declared constant fails routertl's map-access preamble.")
