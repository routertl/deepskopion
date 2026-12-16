# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""The README shows a real GIF of a live recording, the release notes say how it was made, and the protocol list names
CAN FD (DS-P3.370).

Owner 2026-11-26: the whole RouteWave window is shown as a GIF, and CAN FD is listed as a supported protocol. Owner
2026-12-15: the GIF stands in the README's introduction with a one-sentence caption; date and versions of the recording
are in docs/RELEASE_NOTES.md instead of the README.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
README = ROOT / "README.md"
NOTES = ROOT / "docs" / "RELEASE_NOTES.md"
GIF_REL = "docs/images/live_capture.gif"
CAPTION = ("*A live recording from a Zybo Z7-20 with the standard build. The board generates the traffic itself here; "
           "nothing is connected to it.*")
MAX_BYTES = 2_000_000


def _section(text: str, heading: str) -> str:
    if heading not in text:
        return ""
    return text.split(heading, 1)[1].split("\n## ", 1)[0]


def _problems(text: str, gif: bytes | None, notes: str) -> list[str]:
    problems = []
    if f"]({GIF_REL})\n\n{CAPTION}\n" not in text:
        problems.append("the README does not show the GIF with its caption right below it")
    if gif is None:
        problems.append("the GIF is not in the repository")
    else:
        if not gif.startswith((b"GIF87a", b"GIF89a")):
            problems.append("the GIF file is not a GIF")
        if len(gif) > MAX_BYTES:
            problems.append(f"the GIF is larger than {MAX_BYTES} bytes")
    rows = [r for r in notes.splitlines() if r.startswith("| Zybo Z7-20 | The recording in the README")]
    if len(rows) != 1 or not re.search(r"\(`" + re.escape(GIF_REL) + r"`\), made on \d{4}-\d{2}-\d{2} with RouteWave "
                                       r"\d+\.\d+\.\d+, installed by RouteRTL \d+\.\d+\.\d+: the standard build,", rows[0]):
        problems.append("the release notes have no provenance row for the GIF (date, RouteWave and RouteRTL versions, build)")
    if re.search(r"/home/|/tmp/|\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", text.split("\n## ", 1)[0] + "".join(rows)):
        problems.append("the introduction or the provenance row carries a host path or an address")
    protocols = _section(text, "\n## Supported protocols\n")
    if "\n- CAN and CAN FD\n" not in protocols:
        problems.append("Supported protocols does not list CAN FD")
    return problems


def _gif() -> bytes | None:
    path = ROOT / GIF_REL
    return path.read_bytes() if path.is_file() else None


def test_the_readme_shows_the_gif_and_the_notes_its_provenance():
    assert _problems(README.read_text(encoding="utf-8"), _gif(), NOTES.read_text(encoding="utf-8")) == []


def test_the_release_notes_name_each_fact_of_the_recording():
    """One assertion per fact, so that a red test names the one that is gone."""
    row = next(r for r in NOTES.read_text(encoding="utf-8").splitlines() if "The recording in the README" in r)
    assert row.startswith("| Zybo Z7-20 |"), "the board"
    assert f"(`{GIF_REL}`)" in row, "the file"
    assert "made on 2026-12-15" in row, "the date"
    assert "with RouteWave 2.8.2," in row, "the RouteWave version"
    assert "installed by RouteRTL 5.9.0:" in row, "the RouteRTL version"
    assert "the standard build," in row, "the build"
    assert "The board generates the UART, SPI, I2C and edge traffic itself." in row, "where the traffic comes from"


def test_a_missing_gif_provenance_or_can_fd_row_is_reported():
    text, notes = README.read_text(encoding="utf-8"), NOTES.read_text(encoding="utf-8")
    gif = _gif()
    assert gif is not None and _problems(text, gif, notes) == []
    assert "the GIF is not in the repository" in _problems(text, None, notes)
    assert "the GIF file is not a GIF" in _problems(text, b"\x89PNG" + gif[4:], notes)
    assert f"the GIF is larger than {MAX_BYTES} bytes" in _problems(text, gif[:6] + b"\0" * MAX_BYTES, notes)
    no_prov = re.sub(r"made on \d{4}-\d{2}-\d{2} with RouteWave", "made with RouteWave", notes)
    assert no_prov != notes and _problems(text, gif, no_prov) == [
        "the release notes have no provenance row for the GIF (date, RouteWave and RouteRTL versions, build)"]
    for changed in (text.replace("with the standard build.", "with a test build.", 1), text.replace(f"]({GIF_REL})", "](x.gif)", 1)):
        assert changed != text and _problems(changed, gif, notes) == [
            "the README does not show the GIF with its caption right below it"]
    no_can_fd = text.replace("- CAN and CAN FD\n", "- CAN\n")
    assert no_can_fd != text and _problems(no_can_fd, gif, notes) == ["Supported protocols does not list CAN FD"]
    leaked = text.replace(CAPTION, CAPTION + "\n\nRecorded from 198.51.100.7.", 1)
    assert _problems(leaked, gif, notes) == ["the introduction or the provenance row carries a host path or an address"]
