# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: LicenseRef-RouteRTL-1.0
"""DS-P2.200: a vendored SDK-builtin unit is the unit the SDK ships.

The vendored edge_detector kept a reset defect the SDK had fixed. Sims that also
listed the SDK copy were refused as a duplicate design unit, and a design binding
the vendored copy carried the defect. A later SDK fix makes this test red on the
commit-gate run after the upgrade, not at some unrelated sim.

To fix a red here: rr pkg add <package> --yes refreshes that package alone. A
plain rr pkg update or install leaves the old copy, and rr pkg install --force
re-resolves every other package as well.

One difference is accepted: the e-mail address in a comment line. RouteRTL 5.9.0
ships phase_accumulator.vhd with an address that must not be public, and the copy
here names the public one. Both files are compared with every address in a comment
line replaced by the same word; nothing else is normalised. This exception goes
away when the required RouteRTL release ships the public address itself.
"""
from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SEARCHED = ("hw", "sw", "tools")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


_ADDRESS = re.compile(rb"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")


def _without_comment_addresses(data: bytes) -> bytes:
    """The bytes with each e-mail address in a whole-line VHDL comment replaced by one fixed word."""
    return b"".join(_ADDRESS.sub(b"<address>", line) if line.lstrip().startswith(b"--") else line
                    for line in data.splitlines(keepends=True))


def _same_unit(one: Path, other: Path) -> bool:
    return _without_comment_addresses(one.read_bytes()) == _without_comment_addresses(other.read_bytes())


def _builtin_entries() -> dict[str, dict]:
    lock = yaml.safe_load((ROOT / "ip.lock").read_text(encoding="utf-8"))
    packages = lock.get("packages", lock)
    return {
        name: entry for name, entry in packages.items()
        if isinstance(entry, dict) and entry.get("commit") == "sdk-builtin"
    }


def _sdk_root() -> Path:
    rr = shutil.which("rr")
    assert rr, "PRECONDITION: rr is not on PATH; the SDK copy cannot be located"
    out = subprocess.run([rr, "sdk-path"], cwd=ROOT, capture_output=True,
                         text=True, check=True).stdout
    return Path(out.strip().splitlines()[-1])


def test_the_lock_has_sdk_builtin_packages():
    assert "routertl/edge_detector" in _builtin_entries()


def test_the_vendored_file_has_the_hash_the_lock_records():
    stale = {}
    for entry in _builtin_entries().values():
        for rel, want in (entry.get("file_hashes") or {}).items():
            got = _sha256(ROOT / rel)
            if got != want:
                stale[rel] = (want[:12], got[:12])
    assert stale == {}


def test_every_sdk_builtin_package_matches_the_sdk_unit():
    sdk = _sdk_root()
    checked = 0
    stale = {}
    for name, entry in _builtin_entries().items():
        unit = sdk / entry["url"].removeprefix("sdk://")
        if not unit.is_file():
            continue
        checked += 1
        vendored = ROOT / entry["files"][0]
        if not _same_unit(unit, vendored):
            stale[name] = str(vendored.relative_to(ROOT))
    assert checked > 0, f"no SDK-builtin unit was found under {sdk}"
    assert stale == {}, f"refresh each with: rr pkg add <package> --yes: {stale}"


UNIT = b"-- Author : D  one@example.com\n-- a counter\nq <= a + 1;  -- by one@example.com\n"


@pytest.mark.parametrize("old,new,same", [
    (b"D  one@example.com", b"D  two.b@example.org", True),        # the address in a comment line alone
    (b"q <= a + 1;", b"q <= a + 2;", False),                       # a code line
    (b"-- a counter", b"-- a timer", False),                       # a comment without an address
    (b"D  one@example.com", b"E  two.b@example.org", False),       # the rest of the comment that has the address
    (b"by one@example.com", b"by two.b@example.org", False),       # an address behind code
    (b"-- a counter\n", b"-- a counter\r\n", False),              # a line end
])
def test_only_the_address_in_a_comment_line_may_differ(tmp_path, old, new, same):
    one, other = tmp_path / "one.vhd", tmp_path / "other.vhd"
    assert UNIT.count(old) == 1
    one.write_bytes(UNIT)
    other.write_bytes(UNIT.replace(old, new))
    assert _same_unit(one, other) is same


@pytest.mark.parametrize("directory", SEARCHED)
def test_no_test_or_tool_allows_a_duplicate_design_unit(directory):
    word = "RR_ALLOW_DUPLICATE" + "_DESIGN_UNITS"
    proc = subprocess.run(["git", "grep", "-l", word, "--", directory], cwd=ROOT,
                          capture_output=True, text=True, check=False)
    assert proc.stdout.split() == []
