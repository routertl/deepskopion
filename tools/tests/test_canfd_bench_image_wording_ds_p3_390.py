# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""The CAN FD live decode is described as a bench image, in the release notes (DS-P3.390).

That run used a Zybo Z7-20 image that adds two CAN FD controllers to the data logger design; the default zybo_datalogger
image has none, and its CAN data logger needs an external CAN bus. Until 2026-12-15 the README showed the recording of that
run. It now shows one of the standard build, so it must not speak of those controllers as if they were in it, and where it
gives the CAN FD speed it must say that a separate test build was used. docs/RELEASE_NOTES.md must list CAN FD in the
default configuration row and keep the Zybo row on the CAN FD live decode: it calls the image a bench image, says that the
default image has no such controllers, and cites the picture in the tree. The bench target files are not in the public
export, so every relative link in the README and in those rows must point at a file that exists and that the export ships
(judged by the export's own drop list, tools/public_artifact_hygiene.py).
"""
from __future__ import annotations

import posixpath
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
README = ROOT / "README.md"
NOTES = ROOT / "docs" / "RELEASE_NOTES.md"
PICTURE_REL = "docs/images/datalogger_live_canfd.png"
sys.path.insert(0, str(ROOT / "tools"))
import public_artifact_hygiene as H  # noqa: E402

_LINK = re.compile(r"\]\(([^)#\s]+)")


def _unshipped_links(text: str, base: str) -> list[str]:
    """Relative link targets in *text* (resolved against the repo dir *base*) that are missing or that the export
    drops."""
    bad = []
    for target in _LINK.findall(text):
        if "://" in target or target.startswith("mailto:"):
            continue
        path = posixpath.normpath(posixpath.join(base, target) if base else target)
        if not (ROOT / path).exists() or H._matches_drop_list(path) is not None:
            bad.append(path)
    return bad


def _unshipped_targets() -> list[str]:
    """Mutation targets that the rule must report: a path that does not exist, and, where this checkout holds one,
    a tracked file the export's drop list removes (found at run time, so no dropped path is named here; the public
    export holds none, and there only the missing-file case runs)."""
    targets = ["docs/images/no_such_recording.gif"]
    try:
        tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True,
                                 errors="replace", timeout=60).stdout.splitlines()
    except (OSError, subprocess.SubprocessError):
        tracked = []
    dropped = next((p for p in tracked if p.endswith(".md") and H._matches_drop_list(p) is not None), None)
    if dropped is not None:
        targets.append(dropped)
    return targets


DEFAULT_SENTENCE = "The default image has no CAN FD controllers."
README_SPEED = "CAN 250 kbit/s and CAN FD 2 Mbit/s on the Zybo with a separate test build"
ROW_FACTS = ("2026-11-26", "`2b50f7ef`", "UART 104", "SPI 143", "I2C 63", "CAN 731", "CANFD 25", "0x1F000001",
             PICTURE_REL, DEFAULT_SENTENCE)


def _problems(readme: str, notes: str) -> list[str]:
    problems = []
    if "CAN FD controllers" in readme:
        problems.append("the README mentions the bench image's CAN FD controllers")
    if README_SPEED not in readme:
        problems.append("the README gives no CAN FD speed, or not as that of a separate test build")
    if _unshipped_links(readme, ""):
        problems.append("the README links to a file the public export does not ship")
    if "| CAN (classic CAN and CAN FD) | 1 | CAN 20 |" not in notes:
        problems.append("the release notes' default configuration row does not name CAN FD")
    rows = [r for r in notes.splitlines() if r.startswith("| Zybo Z7-20 |")]
    if not any("adds two CAN FD controllers" in r and "bench image" in r and all(x in r for x in ROW_FACTS) for r in rows):
        problems.append("the release notes have no Zybo row for the CAN FD live decode citing the picture")
    if any(_unshipped_links(r, "docs") for r in rows):
        problems.append("a release-notes Zybo row links to a file the public export does not ship")
    return problems


def test_the_readme_and_the_release_notes_describe_the_canfd_bench_image() -> None:
    assert (ROOT / PICTURE_REL).is_file()
    assert _problems(README.read_text(encoding="utf-8"), NOTES.read_text(encoding="utf-8")) == []


def test_the_release_notes_keep_each_fact_of_the_canfd_run() -> None:
    """One assertion per fact, so that a red test names the one that is gone."""
    rows = [r for r in NOTES.read_text(encoding="utf-8").splitlines() if "adds two CAN FD controllers" in r]
    assert len(rows) == 1, rows
    row = rows[0]
    assert row.startswith("| Zybo Z7-20 | A bench image that adds two CAN FD controllers"), "board, or 'bench image'"
    assert "built at `2b50f7ef`" in row, "the commit of the bench image"
    assert "on 2026-11-26" in row, "the date of the run"
    assert "RouteWave 2.7.0 decodes all four live" in row, "the RouteWave version"
    assert "UART 104, SPI 143, I2C 63, CAN 731 and CANFD 25" in row, "the counters of the last frame"
    assert "extended identifier 0x1F000001 and 8 data bytes" in row, "the frame in the picture"
    assert f"`{PICTURE_REL}`" in row, "the picture's path"
    assert DEFAULT_SENTENCE in row, "the default image has no such controllers"


def test_each_wording_regression_is_reported_alone() -> None:
    readme, notes = README.read_text(encoding="utf-8"), NOTES.read_text(encoding="utf-8")
    assert _problems(readme + "\nThe board has two CAN FD controllers.\n", notes) == [
        "the README mentions the bench image's CAN FD controllers"]
    assert _problems(readme.replace(" on the Zybo with a separate test build", "", 1), notes) == [
        "the README gives no CAN FD speed, or not as that of a separate test build"]
    row = next(r for r in notes.splitlines() if r.startswith("| Zybo Z7-20 |") and "CANFD 25" in r)
    for target in _unshipped_targets():
        assert _problems(readme + f"\n[x]({target})\n", notes) == [
            "the README links to a file the public export does not ship"], target
        rel = posixpath.relpath(target, "docs")
        assert _problems(readme, notes.replace(row, row[:-1] + f"[x]({rel}) |", 1)) == [
            "a release-notes Zybo row links to a file the public export does not ship"], target
    assert _problems(readme, notes.replace("| CAN (classic CAN and CAN FD) | 1 | CAN 20 |", "| CAN | 1 | CAN 20 |")) == [
        "the release notes' default configuration row does not name CAN FD"]
    for fact in (*ROW_FACTS, "bench image"):
        assert _problems(readme, notes.replace(row, row.replace(fact, ""), 1)) == [
            "the release notes have no Zybo row for the CAN FD live decode citing the picture"], fact
