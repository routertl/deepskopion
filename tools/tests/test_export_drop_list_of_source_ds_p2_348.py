# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""DS-P2.348: an export applies the drop list of the exported source, never the stale list of the checkout running it.

Measured 2026-11-18: tools/export_github.py --sha e30f95f8, run from a checkout 117 commits behind, exported a test file
that docs/REDISTRIBUTION.md marks DROP and whose DROP_PATTERNS entry exists at e30f95f8 itself: the exporter imports
_matches_drop_list from its own tools/ directory. DS-P2.396 (d2d0303f) made the export refuse unless its checkout is at
the exported sha with no tracked change, or a separate source ships the same gate bytes. These tests pin that for the
exact case: the exported sha adds a DROP entry and a file it drops; the running checkout lacks the entry. Each test runs
a copy of both tools from a throwaway checkout, through the command line (export_github.main).
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ("export_github.py", "public_artifact_hygiene.py")
DROPPED = "docs/bench_only_notes.md"
NEW_ENTRY = f'\nDROP_LIST = DROP_LIST + ("{DROPPED}",)\n'.encode()


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          capture_output=True, text=True, check=True).stdout.strip()


def _names_file(tmp_path: Path) -> Path:
    path = tmp_path / "names.yml"
    path.write_text("- name: Zzqplaceholder\n", encoding="utf-8")
    return path


def _repo(path: Path, guide: str = "# Guide\n") -> tuple[str, str]:
    """A repository at ``path`` with two commits: (older, newer). The newer one adds a DROP entry and the file it drops.

    ``guide`` varies the content, so two repositories built in the same second get different commit shas."""
    (path / "tools").mkdir(parents=True)
    for name in TOOLS:
        (path / "tools" / name).write_bytes((ROOT / "tools" / name).read_bytes())
    (path / "docs").mkdir()
    (path / "docs" / "guide.md").write_text(guide, encoding="utf-8")
    _git(path.parent, "init", "-q", "-b", "main", str(path))
    _git(path, "add", "-A")
    _git(path, "commit", "-qm", "older")
    older = _git(path, "rev-parse", "HEAD")
    hygiene = path / "tools" / "public_artifact_hygiene.py"
    hygiene.write_bytes(hygiene.read_bytes() + NEW_ENTRY)
    (path / DROPPED).write_text("# Bench notes\n\nNot for the public tree.\n", encoding="utf-8")
    _git(path, "add", "-A")
    _git(path, "commit", "-qm", "newer: drop the bench notes")
    return older, _git(path, "rev-parse", "HEAD")


def _export(code: Path, tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(code / "tools" / "export_github.py"),
                           "--restricted-names", str(_names_file(tmp_path)), "--no-commit", *args],
                          cwd=code, capture_output=True, text=True, check=False)


def test_a_checkout_without_the_sources_drop_entry_refuses_and_publishes_nothing(tmp_path):
    co = tmp_path / "checkout"
    older, newer = _repo(co)
    _git(co, "checkout", "-q", older)
    dest = tmp_path / "dest"
    proc = _export(co, tmp_path, "--dest", str(dest), "--sha", newer)
    out = proc.stdout + proc.stderr
    assert not (dest / DROPPED).exists(), f"the stale checkout published {DROPPED}, which {newer[:8]} drops"
    assert proc.returncode != 0, out
    assert older[:8] in out and newer[:8] in out, out


def test_a_separate_source_whose_gate_adds_the_entry_is_refused(tmp_path):
    co = tmp_path / "checkout"
    older, _newer = _repo(co)
    _git(co, "checkout", "-q", older)
    src = tmp_path / "source"
    _src_older, src_newer = _repo(src, guide="# Guide of a separate source\n")
    assert subprocess.run(["git", "-C", str(co), "cat-file", "-e", f"{src_newer}^{{commit}}"],
                          capture_output=True, check=False).returncode != 0, "the fixture repositories share commits"
    dest = tmp_path / "dest"
    proc = _export(co, tmp_path, "--dest", str(dest), "--root", str(src), "--sha", src_newer)
    out = proc.stdout + proc.stderr
    assert not (dest / DROPPED).exists(), f"a checkout without the entry published {DROPPED} from the source"
    assert proc.returncode != 0, out
    assert "tools/public_artifact_hygiene.py at the source" in out, out


def test_a_checkout_at_the_source_drops_the_file_and_exports_the_rest(tmp_path):
    """Positive control on the same fixture: from a checkout at the source sha, the source's own entry drops the file."""
    co = tmp_path / "checkout"
    _older, newer = _repo(co)
    dest = tmp_path / "dest"
    proc = _export(co, tmp_path, "--dest", str(dest), "--sha", newer)
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0, out
    assert (dest / "docs" / "guide.md").is_file(), out
    assert not (dest / DROPPED).exists(), f"{DROPPED} was exported although {newer[:8]} drops it"
