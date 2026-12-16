# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""DS-P3.410: the public export names no bench user and host from a power-audit or lease holder field.

rr power-audit lines quoted in evidence carry holder=<user>@<bench host>. The export drops the evidence directories,
but nothing checked the content: a holder line quoted anywhere else would ship. Now the export rewrites every
holder=<user>@<host> (and the JSON "holder": "<user>@<host>") in its exported copy to holder=<redacted>, without
touching the tracked file, and the export gate refuses an exported tree that still carries one.

The fixture accounts are built from split literals so this file, which ships, carries no real-shaped holder line.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "public_artifact_hygiene.py"
sys.path.insert(0, str(ROOT / "tools"))

import export_github as E  # noqa: E402

ACCOUNT = "alice" + "@" + "benchhost"
LINE = ("2026-11-30T10:00:00.000Z board=zybo-z7-20 outlet=1 action=off state=off holder="
        + ACCOUNT + " source=anel_power.sh\n")
JSON_LINE = '{"board": "zybo-z7-20", "holder": "' + ACCOUNT + '", "state": "off"}\n'
EVIDENCE = "docs/hardware/boot_session.md"     # an exported path, not under a dropped directory
LEASES = "runs/lease_snapshot.json"


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    files = {
        EVIDENCE: "# Boot session\n\nPower audit:\n\n    " + LINE,
        LEASES: JSON_LINE,
        "hw/rtl/top.vhd": "-- top\n",
    }
    for rel, body in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "user.name", "test")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "fixture")
    return repo


def _export(repo: Path, tmp_path: Path) -> Path:
    """The two tree steps export_github() and gate_staged_tree() run before the gate."""
    dest = tmp_path / "out"
    dest.mkdir()
    sha = _git(repo, "rev-parse", "HEAD").strip()
    E._export_tree_from_sha(dest, sha, repo)
    E.regenerate_host_paths(dest, sha, repo)
    return dest


def _gate(tree: Path, tmp_path: Path) -> subprocess.CompletedProcess[str]:
    names = tmp_path / "names.yml"
    names.write_text("- name: Zzqplaceholder\n", encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(TOOL), "--export-gate", "--no-index", "--restricted-names", str(names), str(tree)],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )


def test_the_exported_copy_is_redacted_and_the_source_untouched(tmp_path):
    repo = _repo(tmp_path)
    before = (repo / EVIDENCE).read_bytes(), (repo / LEASES).read_bytes()
    dest = _export(repo, tmp_path)

    exported = (dest / EVIDENCE).read_text()
    assert ACCOUNT not in exported
    assert "holder=<redacted> source=anel_power.sh" in exported
    assert "board=zybo-z7-20 outlet=1 action=off state=off" in exported, "only the account may change"
    leases = (dest / LEASES).read_text()
    assert ACCOUNT not in leases
    assert '"holder": "<redacted>"' in leases

    assert ((repo / EVIDENCE).read_bytes(), (repo / LEASES).read_bytes()) == before
    assert _git(repo, "status", "--porcelain") == ""


def test_the_redacted_export_passes_the_gate(tmp_path):
    proc = _gate(_export(_repo(tmp_path), tmp_path), tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "PUBLIC EXPORT GATE PASS" in proc.stdout


@pytest.mark.parametrize(("rel", "body"), [(EVIDENCE, "# Boot\n\n    " + LINE), (LEASES, JSON_LINE)])
def test_an_exported_tree_still_carrying_a_holder_account_is_refused(tmp_path, rel, body):
    tree = tmp_path / "tree"
    (tree / rel).parent.mkdir(parents=True)
    (tree / rel).write_text(body)
    proc = _gate(tree, tmp_path)
    out = proc.stdout + proc.stderr
    assert proc.returncode != 0, out
    assert f"{rel}:" in out and "power-audit holder account" in out, out


@pytest.mark.parametrize("value", ["holder=<redacted>", 'holder=dispatch:d-1234', '"holder": "<redacted>"',
                                   "holder=runlease-4711"])
def test_a_holder_without_a_user_at_host_account_passes(tmp_path, value):
    tree = tmp_path / "tree"
    (tree / "docs").mkdir(parents=True)
    (tree / "docs" / "guide.md").write_text(f"# Guide\n\n    {value} state=off\n")
    proc = _gate(tree, tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_binary_files_are_not_rewritten(tmp_path):
    dest = tmp_path / "out"
    dest.mkdir()
    blob = b"\0\x01holder=" + ACCOUNT.encode() + b"\0"
    (dest / "image.bin").write_bytes(blob)
    assert E.redact_holder_accounts(dest) == []
    assert (dest / "image.bin").read_bytes() == blob
