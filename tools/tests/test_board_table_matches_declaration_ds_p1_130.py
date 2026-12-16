# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""The board table states what tools/preflight/supported_environment.yml declares (DS-P1.130).

A blind review of the public release found the README listing three boards as supported while the release notes
said two of them do not build from a clean clone. The declaration's per-target `verified` block is now the single
source: the table under "Measured results" in docs/SUPPORTED_ENVIRONMENT.md (until 2026-12-15 in the README) renders it
cell by cell, and the status columns of RELEASE_NOTES.md and SUPPORTED_ENVIRONMENT.md name the same status. Editing one side alone fails here.

Rules on the declaration itself:
- each target declares clean_clone_build, boot and decoded_capture, each `yes`, `no` or `not measured`;
- a `yes` or `no` carries a date, the rr that ran it (a release X.Y.Z, "main <sha>", or "not recorded") and
  evidence;
- "not recorded" only on a preview target or one marked `remeasure: pending`;
- `status: supported` only when clean_clone_build is yes on a release at or above routertl.min, or the target is
  marked `remeasure: pending`.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
DECL = ROOT / "tools/preflight/supported_environment.yml"
TABLE_DOC = ROOT / "docs" / "SUPPORTED_ENVIRONMENT.md"
STEPS = ("clean_clone_build", "boot", "decoded_capture")
COLUMNS = ("Clean-clone build", "Boot", "Decoded capture")
RELEASE = re.compile(r"^\d+\.\d+\.\d+$")
RR = re.compile(r"^(\d+\.\d+\.\d+|main [0-9a-f]{7,40}|not recorded)$")
DATE = re.compile(r"^20\d\d-\d\d-\d\d$")


def declaration() -> dict:
    return yaml.safe_load(DECL.read_text(encoding="utf-8"))


def _version(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.split("."))


def rule_problems(decl: dict) -> list[str]:
    floor = _version(str(decl["routertl"]["min"]))
    out = []
    for name, target in decl["targets"].items():
        status, verified = target.get("status"), target.get("verified") or {}
        pending = target.get("remeasure") == "pending"
        if set(verified) != set(STEPS):
            out.append(f"{name}: verified declares {sorted(verified)}, expected {list(STEPS)}")
            continue
        for step in STEPS:
            entry = verified[step]
            result = str(entry.get("result"))
            if result not in ("yes", "no", "not measured"):
                out.append(f"{name}.{step}: result {result!r}")
                continue
            if result == "not measured":
                continue
            rr = str(entry.get("rr", ""))
            if not DATE.match(str(entry.get("date", ""))) or not RR.match(rr) or not entry.get("evidence"):
                out.append(f"{name}.{step}: a {result} needs a date, an rr (X.Y.Z, main <sha>, not recorded) and evidence")
            if rr == "not recorded" and status != "preview" and not pending:
                out.append(f"{name}.{step}: 'rr not recorded' on a {status} target without remeasure: pending")
        if status == "supported":
            cc = verified["clean_clone_build"]
            on_floor = str(cc.get("result")) == "yes" and RELEASE.match(str(cc.get("rr", ""))) \
                and _version(str(cc["rr"])) >= floor
            if not on_floor and not pending:
                out.append(f"{name}: supported without a clean-clone build on rr >= {decl['routertl']['min']}")
        elif status != "preview":
            out.append(f"{name}: status {status!r}")
    return out


def render(entry: dict) -> str:
    result = str(entry["result"])
    return result if result == "not measured" else f"{result}, {entry['date']}, rr {entry['rr']}"


def table_rows(text: str) -> dict:
    """{target: {column: cell}} from the Measured results table."""
    lines = text.split("## Measured results", 1)[1].split("\n## ", 1)[0].splitlines()
    table = [line for line in lines if line.startswith("|")]
    header = [c.strip() for c in table[0].strip("|").split("|")]
    rows = {}
    for line in table[2:]:
        cells = dict(zip(header, (c.strip() for c in line.strip("|").split("|"))))
        target = re.search(r"`([a-z0-9_]+)`", cells["Target"]).group(1)
        rows[target] = cells
    return rows


def table_problems(decl: dict, rows: dict) -> list[str]:
    out = []
    if set(rows) != set(decl["targets"]):
        out.append(f"table targets {sorted(rows)} != declared {sorted(decl['targets'])}")
    for name, target in decl["targets"].items():
        row = rows.get(name)
        if row is None:
            continue
        if row.get("Status", "").lower() != target["status"]:
            out.append(f"{name}: table status {row.get('Status')!r}, declared {target['status']!r}")
        for step, column in zip(STEPS, COLUMNS):
            want = render(target["verified"][step])
            if row.get(column) != want:
                out.append(f"{name}: table {column} {row.get(column)!r}, declared {want!r}")
    return out


def status_column(path: Path, target_col: int, status_col: int) -> dict:
    rows = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip("|").split("|")]
        if line.startswith("|") and len(cells) > max(target_col, status_col):
            m = re.fullmatch(r"`([a-z0-9_]+_datalogger)`", cells[target_col])
            if m:
                rows[m.group(1)] = cells[status_col].lower()
    return rows


def test_the_declaration_follows_its_rules():
    assert rule_problems(declaration()) == []


def test_the_table_renders_the_declaration():
    decl = declaration()
    rows = table_rows(TABLE_DOC.read_text(encoding="utf-8"))
    assert len(rows) == 3, rows
    assert table_problems(decl, rows) == []


def test_the_other_status_tables_name_the_declared_status():
    want = {name: t["status"] for name, t in declaration()["targets"].items()}
    assert status_column(ROOT / "docs/RELEASE_NOTES.md", 1, 4) == want
    assert status_column(ROOT / "docs/SUPPORTED_ENVIRONMENT.md", 0, 3) == want


def test_a_disagreement_is_reported():
    decl = declaration()
    rows = table_rows(TABLE_DOC.read_text(encoding="utf-8"))
    rows["de25_datalogger"]["Status"] = "Preview"
    rows["pfsoc_datalogger"]["Boot"] = "yes, 2026-11-19, rr 5.7.0"
    found = table_problems(decl, rows)
    assert any("de25_datalogger: table status" in p for p in found)
    assert any("pfsoc_datalogger: table Boot" in p for p in found)
    # The planted states do not depend on the live declaration: a supported target whose clean-clone build is a
    # "no", a boot run on an unparsable rr, and a supported target with "rr not recorded" and no remeasure flag.
    bad = declaration()
    bad["targets"]["de25_datalogger"]["status"] = "supported"
    bad["targets"]["de25_datalogger"]["verified"]["clean_clone_build"] = {
        "result": "no", "date": "2026-11-23", "rr": "5.7.0", "evidence": "planted"}
    bad["targets"]["pfsoc_datalogger"]["verified"]["boot"]["rr"] = "5.7"
    bad["targets"]["zybo_datalogger"].pop("remeasure", None)
    bad["targets"]["zybo_datalogger"]["verified"]["boot"]["rr"] = "not recorded"
    found = rule_problems(bad)
    assert any(p.startswith("de25_datalogger: supported without") for p in found)
    assert any(p.startswith("pfsoc_datalogger.boot") for p in found)
    assert any(p.startswith("zybo_datalogger.boot: 'rr not recorded'") for p in found)
