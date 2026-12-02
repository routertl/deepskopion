# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: LicenseRef-RouteRTL-1.0
"""Inputs the public export drops (DS-P1.136).

A public test that reads a file the export drops (a DROP verdict in docs/REDISTRIBUTION.md, the rules of
tools/public_artifact_hygiene.py) calls ``require(rel)`` before reading it, or ``private_tree_only(rel)`` when the
test judges something only the private tree has. Both skip only when both hold:

- this tree is the public export (it has no bench/ directory, which the export drops entirely), and
- ``rel`` is a path the export drops.

The skip reason names the path. In the private tree nothing is skipped: a missing input fails in the test itself, as
before. A path the export does not drop is never skipped either; ``require`` refuses to excuse it.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import public_artifact_hygiene as _H  # noqa: E402


def in_public_export(root: Path = ROOT) -> bool:
    """The export drops bench/ entirely (bench/** is a DROP verdict); the private tree always has it."""
    return not (root / "bench").is_dir()


def dropped(rel: str) -> bool:
    return _H._matches_drop_list(rel) is not None


def _excuse(rel: str, what: str) -> None:
    if not dropped(rel):
        raise AssertionError(f"{rel} is not a path the public export drops; a test may not skip on it")
    if in_public_export():
        pytest.skip(f"{rel}: {what} (DROP verdict, docs/REDISTRIBUTION.md)")


def require(rel: str) -> Path:
    """The path of ``rel``; in the public export, skip naming it when the export dropped it."""
    path = ROOT / rel
    if not path.exists():
        _excuse(rel, "not in the public export")
    return path


def private_tree_only(rel: str) -> None:
    """Skip in the public export, naming the dropped input whose absence makes the test meaningless there."""
    _excuse(rel, "the public export drops it, so this test has no subject there")
