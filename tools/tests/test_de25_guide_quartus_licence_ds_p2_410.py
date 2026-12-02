# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""The DE25 guide says the Quartus licence must be visible in the build shell, and names what happens otherwise
(DS-P2.410).

On a machine whose Quartus licence setup holds no licence file, Quartus sees the licence only through
LM_LICENSE_FILE. Without it in the build shell, the HPS IP generation of `rr synth run` stopped with "Unknown device
part A5ED013BB32AE4SCS" and 'deviceFamily "Agilex 5" is out of range' (Quartus Pro 25.3.1, clean machine,
2026-11-27); the same command passed with only LM_LICENSE_FILE added. Listing the Agilex 5 parts worked without the
licence, so it is no check. The guide's Preconditions table must carry that requirement, both ways of meeting it,
a check, and the two symptom lines, so a reader who hits them finds the cause.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GUIDE = ROOT / "docs" / "getting_started" / "de25.md"

FACTS = (
    "shell that runs steps 1-5",
    "`LM_LICENSE_FILE` exported in that shell",
    "a `LICENSE_FILE` line in `~/.altera.quartus/quartus2.ini`",
    "`printenv LM_LICENSE_FILE`",
    "`rr synth run` stops at its first IP generation",
    "`Unknown device part A5ED013BB32AE4SCS`",
    '`deviceFamily "Agilex 5" is out of range`',
    "Listing the Agilex 5 parts works without the licence",
)


def _preconditions(text: str) -> str:
    return text.split("Preconditions:", 1)[1].split("```", 1)[0]


def _row(text: str) -> str:
    rows = [r for r in _preconditions(text).splitlines() if r.startswith("| Quartus licence |")]
    return rows[0] if len(rows) == 1 else ""


def _missing(text: str) -> list[str]:
    row = _row(text)
    if not row:
        return ["the Preconditions table has no single Quartus licence row"]
    return [fact for fact in FACTS if fact not in row]


def test_the_quartus_licence_row_names_the_requirement_the_check_and_the_symptoms():
    assert _missing(GUIDE.read_text(encoding="utf-8")) == []


def test_the_row_sits_in_the_preconditions_table_before_the_first_build_step():
    text = GUIDE.read_text(encoding="utf-8")
    assert "| Quartus licence |" in text, "the guide has no Quartus licence row"
    assert text.index("| Quartus licence |") < text.index("```bash")


def test_each_dropped_fact_is_reported_alone():
    text = GUIDE.read_text(encoding="utf-8")
    for fact in FACTS:
        assert _missing(text.replace(fact, "", 1)) == [fact], fact
    assert _missing(re.sub(r"\| Quartus licence \|[^\n]*\n", "", text)) == [
        "the Preconditions table has no single Quartus licence row"]
