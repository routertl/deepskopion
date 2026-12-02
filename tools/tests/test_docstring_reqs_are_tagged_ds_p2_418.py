# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""A requirement a test file lists in a docstring is also an @requires tag in that file (DS-P2.418).

rr sim coverage-map credits a requirement only through `@requires("<ID>")` on a test function. The CAN tests named
24 of their 26 requirements only in docstrings ("CAN-REQ-3  standard data frame, byte-exact"), so the map read
2/26 while the tests existed. A docstring line that starts with a requirement id followed by its description is a
claim that the file tests that requirement; this test holds every such claim to a tag in the same file, for every
cocotb test file under hw/sim. A requirement checked only in part is written as a sentence, not as a list line.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SIM = ROOT / "hw" / "sim"
LIST_LINE = re.compile(r"^\s+([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*-REQ-\d+)(?:/\d+)?\s+\S", re.M)


def _docstrings(tree: ast.Module) -> list[str]:
    nodes = [tree, *[n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]]
    return [ast.get_docstring(n, clean=False) or "" for n in nodes]


def _tags(tree: ast.Module) -> set[str]:
    tags = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "requires":
            tags |= {a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)}
    return tags


def untagged(source: str) -> list[str]:
    """Requirement ids the file's docstrings list as '<ID> <description>' but no @requires in it tags."""
    tree = ast.parse(source)
    listed = {m for doc in _docstrings(tree) for m in LIST_LINE.findall(doc)}
    return sorted(listed - _tags(tree))


def _test_files() -> list[Path]:
    return sorted(SIM.rglob("test_*.py"))


def test_every_listed_requirement_is_tagged():
    files = _test_files()
    assert len(files) > 100, f"only {len(files)} test files found under {SIM}"
    listing = [f for f in files if LIST_LINE.search("\n".join(_docstrings(ast.parse(f.read_text(encoding="utf-8")))))]
    assert len(listing) >= 3, "the list convention vanished; the check would be vacuous"
    bad = {f.relative_to(ROOT).as_posix(): u for f in files if (u := untagged(f.read_text(encoding="utf-8")))}
    assert bad == {}, f"docstrings list requirements no @requires in the file tags: {bad}"


def test_a_listed_but_untagged_requirement_is_reported():
    src = '"""Covers:\n  CAN-REQ-3  standard frame\n  CAN-REQ-10 back to back\n"""\n' \
          '@requires("CAN-REQ-3")\nasync def a(dut):\n    pass\n'
    assert untagged(src) == ["CAN-REQ-10"]
    assert untagged(src.replace('@requires("CAN-REQ-3")', '@requires("CAN-REQ-3", "CAN-REQ-10")')) == []
    assert untagged('"""CAN-REQ-1 is not checked here, as a sentence."""\n') == []
