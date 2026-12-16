# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""The public Markdown docs call the set of data loggers in a build a "configuration", never a "mix" (DS-P3.395).

Owner rulings 2026-11-27: "mix" is not used for the data logger set (the default configuration, a data logger
configuration); the word is "configuration". The rule covers the prose of every tracked Markdown file the public
export ships, judged by the export's own drop list (tools/public_artifact_hygiene.py), so "public" means exactly
what ships. Link targets name files and are skipped; file names, targets and identifiers keep their names
(docs/hardware/DEFAULT_MIX_PINS.md, default_mix/, my_mix), and the word must stand alone, so they do not match.
Code comments and code spans are prose for this rule.
A tracked symlink to a doc of another tree (SDK_USER_GUIDE.md) is not this repository's prose and is skipped.

"mix" in an unrelated sense (mixing channels in one batch) is allowed only as a
listed exact phrase in a listed file, once per file (owner: "Mix is avoided when it refers to the datalogger
combinations"); every listed phrase must still be present, so a stale exception fails too, and a second copy of
the phrase, or another "mix" on its line, is reported.
A hit is reported as file:line with the line's text.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import public_artifact_hygiene as H  # noqa: E402

WORD = re.compile(r"\bmix(es)?\b", re.IGNORECASE)
LINK_TARGET = re.compile(r"\]\([^)]*\)")

# Unrelated senses of the word, as (file, exact phrase on one line).
ALLOWED = (
    ("docs/software/data_plane/message_formats/payloads/edge_batch.md", "mix channels in one batch"),
)


def _prose_lines(text: str):
    """(line number, text) for each line, with link targets removed: a target names a file, not prose. Code spans and
    fenced code are scanned too, so the word in a code comment counts; identifiers such as my_mix or default_mix/ do
    not match, because the word must stand alone."""
    for number, line in enumerate(text.splitlines(), 1):
        yield number, LINK_TARGET.sub("]()", line)


def hits(path: str, text: str) -> list[str]:
    """file:line: text for each prose line of *text* that uses "mix" outside the allowed phrases."""
    unused = [phrase for f, phrase in ALLOWED if f == path]
    found = []
    for number, prose in _prose_lines(text):
        for phrase in list(unused):
            if phrase in prose:
                prose = prose.replace(phrase, "", 1)
                unused.remove(phrase)
        if WORD.search(prose):
            found.append(f"{path}:{number}: {text.splitlines()[number - 1].strip()}")
    return found


def _public_docs() -> list[str]:
    """Tracked .md files the export ships; a tracked symlink (mode 120000) points at another tree's doc and is skipped."""
    staged = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-s", "*.md"], capture_output=True, text=True,
                            errors="replace", timeout=60, check=True).stdout.splitlines()
    files = [line.split("\t", 1)[1] for line in staged if not line.startswith("120000 ")]
    return [p for p in files if H._matches_drop_list(p) is None]


def test_no_public_doc_calls_the_data_logger_set_a_mix():
    docs = _public_docs()
    assert "README.md" in docs and "docs/RELEASE_NOTES.md" in docs, "the public doc list misses README or notes"
    found = [h for p in docs for h in hits(p, (ROOT / p).read_text(encoding="utf-8", errors="replace"))]
    assert found == [], "public docs use \"mix\"; the word is \"configuration\":\n" + "\n".join(found)


def test_each_allowed_phrase_is_still_present():
    for path, phrase in ALLOWED:
        assert phrase in (ROOT / path).read_text(encoding="utf-8"), f"{path} no longer has {phrase!r}"
        assert path in _public_docs(), f"{path} is not shipped, so its exception is not needed"


def test_a_reinserted_mix_is_reported_with_its_file_and_line():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    old = "The standard build has nine loggers"
    assert old in text
    line = text[:text.index(old)].count("\n") + 1
    found = hits("README.md", text.replace(old, "The standard mix has nine loggers", 1))
    assert len(found) == 1 and found[0].startswith(f"README.md:{line}: "), found
    assert hits("README.md", text.replace(old, "The standard Mixes have nine loggers", 1)) != []


def test_link_targets_and_identifiers_are_not_prose_but_code_comments_are():
    doc = ("See [pins](hardware/DEFAULT_MIX_PINS.md) and [notes](DS-P2.163-datalogger-mix-synthesis-evidence.md)"
           " and `default_mix/`.\n```bash\nrr target set my_mix\n```\n")
    assert hits("docs/x.md", doc) == []
    assert hits("docs/x.md", doc + "The mix ships.\n") == ["docs/x.md:5: The mix ships."]
    assert hits("docs/x.md", doc.replace("set my_mix", "set my_mix  # the PoC mix")) == [
        "docs/x.md:3: rr target set my_mix  # the PoC mix"]
    assert hits("docs/x.md", doc + "Uses `the mix` file.\n") == ["docs/x.md:5: Uses `the mix` file."]


def test_an_allowed_phrase_counts_only_in_its_own_file():
    edge = "docs/software/data_plane/message_formats/payloads/edge_batch.md"
    line = "mix channels in one batch by relaxing this, at the cost of one extra\n"
    assert hits(edge, line) == []
    assert hits("README.md", line) != []
    twice = line + line
    assert hits(edge, twice) == [f"{edge}:2: {line.strip()}"]
    other = line.replace(" by", " and the mix by")
    assert hits(edge, other) != []
