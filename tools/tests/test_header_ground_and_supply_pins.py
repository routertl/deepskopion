# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""A sentence that names the ground or the supply pins of a signal header names the right ones.

SUPPORTED_ENVIRONMENT.md told a user to ground a probe on Pmod pin 5 or 6. Pin 6 is the 3.3 V supply, so a user who
followed it could short-circuit the supply of the board.

The pins, with their sources:

- Pmod, 12 pins: ground 5 and 11, supply 6 and 12. Digilent: "Each 12-pin Pmod port provides two 3.3V VCC signals
  (pins 6 and 12), two Ground signals (pins 5 and 11), and eight logic signals" (ZYBO FPGA Board Reference Manual,
  revised 2017-02-27, section 16, page 24).
- JP1 of the DE25-Standard: ground 12 and 30, supply 11 and 29, as docs/hardware/DEFAULT_MIX_PINS.md states them. The
  Terasic manual (2025-11-21, page 30) names the two ground pins and the two supplies without their numbers.

The RouteRTL board registry records no ground and no supply pins, so this table is kept here.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HEADERS = {"Pmod": {"ground": {5, 11}, "supply": {6, 12}}, "JP1": {"ground": {12, 30}, "supply": {11, 29}}}

WORD = {"ground": r"(?:\bground\w*|\bGND\b)", "supply": r"(?:\bsupply\b|\bsupplies\b|\bpower\b|\bVCC\b|\bVCC3P3\b)"}
#: "pins 6 and 12 are the 3.3 V supply", "ground ... pin 5 or 11".
PIN_LIST = re.compile(r"\bpins?\s+(\d{1,2}(?:\s*(?:,|/|&|and|or)\s*\d{1,2})*)(?![\d.]|\s*V\b)()", re.I)
#: The same without the word "pin": "GND on 5 & 11", "12 and 30 ground". The role stands right beside the numbers.
BARE_LIST = re.compile(r"(?:\b(?:GND|VCC|ground|power)\s+on\s+(\d{1,2}\s*(?:,|/|&|and|or)\s*\d{1,2})\b"
                       r"|\b(\d{1,2}\s*(?:,|/|&|and|or)\s*\d{1,2})\s+(?:GND|VCC|ground|power)\b)", re.I)
TEXTS = ("*.md", "*.yml", "*.svg", "*.py", "*.vhd", "*.xdc", "*.tcl", "*.sh")
SKIP = {"internal", "evidence", "node_modules", "build", "libs", "runs", "waves", ".git", "migration"}


def _role(clause: str) -> str | None:
    """'ground' or 'supply' when the clause names exactly one of them."""
    roles = [role for role, word in WORD.items() if re.search(word, clause, re.I)]
    return roles[0] if len(roles) == 1 else None


def wrong_pins(text: str) -> list[str]:
    """Clauses that give a header's ground or supply pins a number no header of HEADERS has for that role."""
    out = []
    flat = re.sub(r"\s*\n[\s#>*|-]*", " ", text)
    for clause in re.split(r"[;|]|\.(?=\s)|,\s*(?=\d+\s+and|VCC|GND|never|[\d.]+ ?V\s*=)|\s[—–+]\s", flat):
        role = _role(clause)
        if role is None:
            continue
        for match in list(PIN_LIST.finditer(clause)) or list(BARE_LIST.finditer(clause)):
            pins = {int(n) for n in re.findall(r"\d+", match.group(1) or match.group(2))}
            if not any(pins <= header[role] for header in HEADERS.values()):
                out.append(f"{role} pins {sorted(pins)}: {clause.strip()[:140]}")
    return out


def _about_a_header(text: str) -> bool:
    return bool(re.search(r"\bpmod\b|\bJP1\b", text, re.I))


def public_texts() -> list[Path]:
    files = [ROOT / "README.md", ROOT / "CONTRIBUTING.md"]
    for folder in ("docs", "contracts", "hw", "sw", "targets", "tools/preflight", "tools/datalogger-builder"):
        for pattern in TEXTS:
            files += [p for p in (ROOT / folder).rglob(pattern) if not SKIP & set(p.relative_to(ROOT).parts)]
    return sorted(p for p in files if p.is_file())


def test_every_ground_and_supply_pin_named_in_public_text_is_right():
    checked, found = 0, []
    for path in public_texts():
        text = path.read_text(encoding="utf-8", errors="replace")
        if not _about_a_header(text):
            continue
        checked += 1
        found += [f"{path.relative_to(ROOT)}: {problem}" for problem in wrong_pins(text)]
    assert checked >= 5, "the scan no longer reaches the files that describe the headers"
    assert found == []


def test_the_supported_environment_page_names_both_pin_pairs():
    text = re.sub(r"\s+", " ", (ROOT / "docs/SUPPORTED_ENVIRONMENT.md").read_text(encoding="utf-8"))
    assert "to pin 5 or 11 of the same header" in text
    assert "Pins 6 and 12 are the 3.3 V supply" in text


@pytest.mark.parametrize("sentence", [
    "Ground the probe on pin 5 or 6 of the same\nheader",
    "ground: PMOD pin 5 or 6 of the same header",
    "signals on pins 1-4 / 7-10, GND on 5 & 12, VCC on 6 & 11",
    "Pins 5 and 11 are the 3.3 V supply of the board",
    "pins 11 and 29 power, 12 and 29 ground",
])
def test_a_wrong_pin_is_reported(sentence):
    assert wrong_pins(sentence)


@pytest.mark.parametrize("sentence", [
    "Connect the ground of the\nobserved circuit to pin 5 or 11 of the same header. Pins 6 and 12 are the 3.3 V\nsupply",
    "signals on pins 1-4 / 7-10, GND on 5 & 11, VCC on 6 & 12",
    "pins 11 and 29\npower, 12 and 30 ground",
    "Use JP1 pin 12 for the common ground",
    "The supply current is 1 A on 2 boards",
])
def test_a_right_pin_is_accepted(sentence):
    assert wrong_pins(sentence) == []
