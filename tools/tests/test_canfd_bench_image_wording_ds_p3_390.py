# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""The CAN FD live capture is described as a bench image, and the release notes carry it (DS-P3.390).

The README's Live capture recording ran on a Zybo Z7-20 image that adds two CAN FD controllers to the data logger
design; the default zybo_datalogger image has none, and its CAN data logger needs an external CAN bus. Each place in
the Live capture section that mentions those controllers (the GIF's alt text and the caption paragraph) must call the
image a bench image, the section must say the default image has none, and the provenance line's image must be tied to
that bench image. docs/RELEASE_NOTES.md must list CAN FD in the default configuration row and record the Zybo CAN FD live decode,
citing the recording in the tree. The bench target files are not in the public export, so every relative link in the
Live capture section and in those rows must point at a file that exists and that the export ships (judged by the
export's own drop list, tools/public_artifact_hygiene.py).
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
GIF_REL = "docs/images/live_capture.gif"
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


def _section(text: str, heading: str) -> str:
    if heading not in text:
        return ""
    return text.split(heading, 1)[1].split("\n## ", 1)[0]


DEFAULT_SENTENCE = "The default `zybo_datalogger` image has no CAN FD controllers"
ROW_FACTS = ("2026-11-26", "`2b50f7ef`", "UART 104", "SPI 143", "I2C 63", "CAN 731", "CANFD 25", "0x1F000001",
             GIF_REL)


def _parts(live: str) -> tuple[str, str, str]:
    """(alt text of the GIF, the ONE caption paragraph right after it, the provenance paragraph)."""
    m = re.search(r"!\[([^\]]*)\]\(" + re.escape(GIF_REL) + r"\)\n\n", live)
    if not m:
        return ("", "", "")
    paras = live[m.end():].split("\n\n")
    prov = next((p for p in paras if p.startswith("Recorded ")), "")
    return (m.group(1), paras[0], prov)


def _problems(readme: str, notes: str) -> list[str]:
    problems = []
    live = _section(readme, "\n## Live capture\n")
    alt, caption, provenance = _parts(live)
    if not caption:
        problems.append("the Live capture section has no GIF, caption and provenance paragraphs in that order")
    for name, part in (("alt text", alt), ("caption", caption)):
        if "CAN FD controllers" in part and "bench image" not in part:
            problems.append(f"the GIF {name} mentions CAN FD controllers without calling the image a bench image")
    if DEFAULT_SENTENCE not in live:
        problems.append("the Live capture section does not say the default image has no CAN FD controllers")
    if "That image is the bench image" not in provenance:
        problems.append("the provenance line does not tie its image to the bench image")
    if _unshipped_links(live, ""):
        problems.append("the Live capture section links to a file the public export does not ship")
    if "| CAN (classic CAN and CAN FD) | 1 | CAN 20 |" not in notes:
        problems.append("the release notes' default configuration row does not name CAN FD")
    rows = [r for r in notes.splitlines() if r.startswith("| Zybo Z7-20 |")]
    if not any("CAN FD controllers" in r and "bench image" in r and all(x in r for x in ROW_FACTS) for r in rows):
        problems.append("the release notes have no Zybo row for the CAN FD live decode citing the recording")
    if any(_unshipped_links(r, "docs") for r in rows):
        problems.append("a release-notes Zybo row links to a file the public export does not ship")
    return problems


def test_readme_and_release_notes_describe_the_canfd_bench_image() -> None:
    readme, notes = README.read_text(encoding="utf-8"), NOTES.read_text(encoding="utf-8")
    alt, caption, _ = _parts(_section(readme, "\n## Live capture\n"))
    assert "CAN FD controllers" in alt and "CAN FD controllers" in caption
    assert _problems(readme, notes) == []


def test_each_wording_regression_is_reported_alone() -> None:
    readme, notes = README.read_text(encoding="utf-8"), NOTES.read_text(encoding="utf-8")
    alt, caption, provenance = _parts(_section(readme, "\n## Live capture\n"))
    assert _problems(readme.replace(alt, alt.replace("a bench image with two added", "two"), 1), notes) == [
        "the GIF alt text mentions CAN FD controllers without calling the image a bench image"]
    assert _problems(readme.replace(caption, caption.replace("a bench image that adds", "a board with"), 1), notes) == [
        "the GIF caption mentions CAN FD controllers without calling the image a bench image"]
    assert _problems(readme.replace(DEFAULT_SENTENCE, "The bench image has no CAN FD controllers", 1), notes) == [
        "the Live capture section does not say the default image has no CAN FD controllers"]
    assert _problems(readme.replace(" That image is the bench image", " The image", 1), notes) == [
        "the provenance line does not tie its image to the bench image"]
    row = next(r for r in notes.splitlines() if r.startswith("| Zybo Z7-20 |") and "CANFD 25" in r)
    for target in _unshipped_targets():
        assert _problems(readme.replace("decoded live.\n", f"decoded live ([x]({target})).\n", 1), notes) == [
            "the Live capture section links to a file the public export does not ship"], target
        rel = posixpath.relpath(target, "docs")
        assert _problems(readme, notes.replace(row, row[:-1] + f"[x]({rel}) |", 1)) == [
            "a release-notes Zybo row links to a file the public export does not ship"], target
    assert _problems(readme, notes.replace("| CAN (classic CAN and CAN FD) | 1 | CAN 20 |", "| CAN | 1 | CAN 20 |")) == [
        "the release notes' default configuration row does not name CAN FD"]
    for fact in ROW_FACTS:
        assert _problems(readme, notes.replace(fact, "", 1)) == [
            "the release notes have no Zybo row for the CAN FD live decode citing the recording"], fact
    # the old caption back, with "bench image" only in the next paragraph, is still caught
    old = caption.replace("running a bench image that adds two CAN FD controllers, while the\nself-test sends",
                          "while the self-test sends").replace("then the two controllers", "then the board's two CAN FD controllers")
    assert old != caption
    assert _problems(readme.replace(caption, old, 1), notes) == [
        "the GIF caption mentions CAN FD controllers without calling the image a bench image"]
    assert _problems(readme, notes.replace("(`" + GIF_REL + "`)", "", 1)) == [
        "the release notes have no Zybo row for the CAN FD live decode citing the recording"]
