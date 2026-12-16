# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""DS-P2.481: UART-REQ-20's end-to-end witness keeps asserting what it witnesses.

hw/sim/cocotb/tests/datalogger/infra/datalogger_gather/test_edge_ovf_cnt_ds_t3_54.py drives two UART lanes into a
full capture FIFO on the real gather and compares the lanes' refusals, per clock and over AXI, with EDGE_OVF_CNT_UART
(0x012C). test_contract_mapping_drift_ds_p2_139.py credits the test to UART-REQ-20 (the tag, and that SOME assert
exists), but that file needs the coverage entitlement and the desk CI jobs deselect it. This file needs no entitlement.
It reads the witness's syntax tree and requires, by expression, the checks that make it a witness:

* the register constant is 0x012C, and the witness reads it with ``mix.axil_read(dut, EDGE_OVF_CNT_UART)`` once
  after reset and once per phase (three reads stored in a1, a2, a3);
* the four read-back comparisons: 0 after reset, phase 1, phase 2 (the growth), phase 3 (the sum of both lanes);
* the two gather checks: the gather's per-clock sum agrees with the lanes' pulses, and some clock added 2;
* the checks are on the executed path: each one is a statement of the test function's own body (not under an
  ``if``, ``try`` or loop), no ``return`` or ``raise`` stands in that body, each ``aN`` is bound exactly once and
  by the register read itself (a later rebinding would make the read irrelevant to the verdict), and the
  comparison that uses ``aN`` comes after that read;
* the test is registered and runs: ``@cocotb.test`` with no ``skip``, ``expect_fail`` or ``expect_error``.

An assert replaced by a copy of another one, removed, weakened, made unreachable or fed by something other than the
read leaves the set short. Each expression is compared as a syntax tree, so spacing and comments do not matter.
"""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WITNESS = ROOT / "hw/sim/cocotb/tests/datalogger/infra/datalogger_gather/test_edge_ovf_cnt_ds_t3_54.py"
WITNESS_TEST = "test_edge_ovf_cnt_uart_counts_each_lanes_refusals_end_to_end"
REGISTER = "EDGE_OVF_CNT_UART"
ADDRESS = 0x012C

READ = "await mix.axil_read(dut, EDGE_OVF_CNT_UART)"
#: What the witness must assert, one entry per check: label -> the assert's expression.
REQUIRED_ASSERTS = {
    "0x012C is 0 after reset": f"{READ} == 0",
    "phase 1: 0x012C equals lane id 1's refusals": "a1 == r1[1]",
    "phase 2: 0x012C grew by lane id 2's refusals only": "a2 - a1 == r2[2]",
    "phase 3: 0x012C grew by the sum of both lanes' refusals": "a3 - a2 == r3[1] + r3[2]",
    "the gather's per-clock sum agrees with the lanes' pulses": "not gs.mismatch",
    "some clock added 2 (two lanes refused in one cycle)": "gs.adds.get(2, 0) > twos_before",
}


def _dump(expr: str) -> str:
    return ast.dump(ast.parse(expr, mode="eval").body)


def witness_function(source: str) -> ast.AsyncFunctionDef:
    found = [n for n in ast.walk(ast.parse(source))
             if isinstance(n, ast.AsyncFunctionDef) and n.name == WITNESS_TEST]
    assert len(found) == 1, f"{len(found)} functions named {WITNESS_TEST} in the witness file, expected 1"
    return found[0]


def _stores(fn: ast.AST, name: str) -> int:
    return sum(1 for n in ast.walk(fn) if isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, ast.Store))


def missing_checks(source: str) -> list[str]:
    """Labels of the checks the witness no longer carries on its executed path, and of the register reads it lost."""
    fn = witness_function(source)
    body = fn.body
    problems = []
    if any(isinstance(s, (ast.Return, ast.Raise)) for s in body):
        problems.append("a top-level return or raise ends the test before its checks")
    position = {}  # expression dump -> index of the first top-level assert that makes it
    for index, stmt in enumerate(body):
        if isinstance(stmt, ast.Assert):
            position.setdefault(ast.dump(stmt.test), index)
    read_at = {}
    for index, stmt in enumerate(body):
        if isinstance(stmt, ast.Assign) and ast.dump(stmt.value) == _dump(READ) and len(stmt.targets) == 1 \
                and isinstance(stmt.targets[0], ast.Name):
            read_at.setdefault(stmt.targets[0].id, index)
    for name in ("a1", "a2", "a3"):
        if name not in read_at or _stores(fn, name) != 1:
            problems.append(f"{name} is not bound exactly once, by the {REGISTER} read, in the test body")
    for label, expr in REQUIRED_ASSERTS.items():
        at = position.get(_dump(expr))
        if at is None:
            problems.append(label)
            continue
        used = {n.id for n in ast.walk(ast.parse(expr, mode="eval")) if isinstance(n, ast.Name) and n.id in read_at}
        if any(read_at.get(name, len(body)) > at for name in used):
            problems.append(f"{label}: asserted before the read it uses")
    return problems


def not_registered_or_skipped(source: str) -> list[str]:
    """Why the witness would not run as a cocotb test, empty when it is registered and enabled."""
    fn = witness_function(source)
    found = [d for d in fn.decorator_list if ast.unparse(d.func if isinstance(d, ast.Call) else d) == "cocotb.test"]
    if len(found) != 1:
        return [f"{len(found)} cocotb.test decorators, expected 1"]
    keywords = {kw.arg for kw in found[0].keywords} if isinstance(found[0], ast.Call) else set()
    return [f"cocotb.test({k}=...) changes or disables the run" for k in sorted(keywords & {"skip", "expect_fail", "expect_error"})]


def register_address(source: str) -> int | None:
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == REGISTER for t in node.targets) \
                and isinstance(node.value, ast.Constant) and isinstance(node.value.value, int):
            return node.value.value
    return None


def test_the_witness_file_exists_and_places_the_register_at_0x012c():
    assert WITNESS.is_file(), f"UART-REQ-20 lost its end-to-end witness file {WITNESS.relative_to(ROOT)}"
    assert register_address(WITNESS.read_text(encoding="utf-8")) == ADDRESS, (
        f"{REGISTER} is not the module constant {hex(ADDRESS)} in {WITNESS.name}")


def test_the_witness_still_asserts_every_readback_and_both_gather_checks():
    assert WITNESS.is_file(), f"UART-REQ-20 lost its end-to-end witness file {WITNESS.relative_to(ROOT)}"
    problems = missing_checks(WITNESS.read_text(encoding="utf-8"))
    assert not problems, f"{WITNESS_TEST} lost: {problems}"


def test_the_witness_is_registered_and_not_skipped():
    assert not_registered_or_skipped(WITNESS.read_text(encoding="utf-8")) == []


def test_the_witness_is_tagged_uart_req20():
    fn = witness_function(WITNESS.read_text(encoding="utf-8"))
    tags = [d for d in fn.decorator_list if isinstance(d, ast.Call) and ast.unparse(d.func) == "requires"
            and [a.value for a in d.args if isinstance(a, ast.Constant)] == ["UART-REQ-20"]]
    assert len(tags) == 1, f"{WITNESS_TEST} carries {len(tags)} @requires(\"UART-REQ-20\") tags, expected 1"


def test_the_pin_fires_on_each_seeded_defect():
    """Negative control on the real witness source, in memory: every defect below must be reported, none is silent."""
    source = WITNESS.read_text(encoding="utf-8")
    assert missing_checks(source) == [], "the unmutated witness must pass"
    assert not_registered_or_skipped(source) == [], "the unmutated witness must be registered and enabled"

    def without(line_fragment: str) -> str:
        kept = [ln for ln in source.splitlines() if line_fragment not in ln]
        assert len(kept) == len(source.splitlines()) - 1, line_fragment
        return "\n".join(kept)

    swapped = source.replace("assert a2 - a1 == r2[2]", "assert a1 == r1[1]")
    assert swapped != source
    weakened = source.replace("assert a3 - a2 == r3[1] + r3[2]", "assert a3 - a2 >= r3[1]")
    assert weakened != source
    reads_other = source.replace("a2 = await mix.axil_read(dut, EDGE_OVF_CNT_UART)", "a2 = await mix.axil_read(dut, 0)")
    assert reads_other != source
    unreachable = source.replace("    assert a3 - a2 == r3[1] + r3[2], f", "    if False:\n        assert a3 - a2 == r3[1] + r3[2], f")
    assert unreachable != source
    rebound = source.replace("    assert a3 - a2 == r3[1] + r3[2], f", "    a3 = a2 + r3[1] + r3[2]\n    assert a3 - a2 == r3[1] + r3[2], f")
    assert rebound != source
    early_return = source.replace("    assert a3 - a2 == r3[1] + r3[2], f", "    return\n    assert a3 - a2 == r3[1] + r3[2], f")
    assert early_return != source
    assert_before_read = source.replace("    r2 = await _phase(", "    assert a2 - a1 == r2[2]\n    r2 = await _phase(")
    assert assert_before_read != source
    for label, mutant in {
        "phase 1 assert removed": without("assert a1 == r1[1]"),
        "phase 2 assert replaced by a copy of phase 1's": swapped,
        "phase 3 assert weakened": weakened,
        "reset read-back removed": without("EDGE_OVF_CNT_UART is not 0 after reset"),
        "gather sum check removed": without("assert not gs.mismatch"),
        "simultaneous +2 check removed": without("assert gs.adds.get(2, 0) > twos_before"),
        "phase 2 reads another register": reads_other,
        "phase 3 assert unreachable (if False)": unreachable,
        "a3 rebound before its assert": rebound,
        "return before the phase 3 assert": early_return,
    }.items():
        assert missing_checks(mutant), f"the pin did not fire on: {label}"
    for label, decorator in {
        "skip=True": "@cocotb.test(skip=True)",
        "expect_fail=True": "@cocotb.test(expect_fail=True)",
        "no cocotb.test decorator": "",
    }.items():
        mutant = source.replace("@cocotb.test()\nasync def " + WITNESS_TEST, decorator + "\nasync def " + WITNESS_TEST)
        assert mutant != source
        assert not_registered_or_skipped(mutant), f"the pin did not fire on: {label}"
