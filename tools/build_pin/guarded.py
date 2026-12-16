# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""DS-P3.445: run a hook only when no other job is live on this tree (internal pin target).

Usage: guarded.py <state-marker> <script> [args...]

TODO(RTL-P2.2812): remove the wrapper once a required hook stops later hooks - until then a refused guard alone would
let the generators rewrite the shared ROM/REA files. RouteRTL's hook runner counts a failed required hook and still
runs the rest of the stage, so the refusal is repeated in front of each generator: the overlap check runs first and the
wrapped script is started only when it passes. A refusal exits 3 without starting the script.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pin_generated  # noqa: E402


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("usage: guarded.py <state-marker> <script> [args...]", file=sys.stderr)
        return 2
    state, script, args = pin_generated.ROOT / argv[0], argv[1], argv[2:]
    try:
        pin_generated._refuse_overlap(state)
    except pin_generated.Refuse as err:
        print(f"pin_generated: {err}", file=sys.stderr)
        return err.code
    command = [sys.executable, script, *args] if script.endswith(".py") else [script, *args]
    os.execv(command[0], command)
    return 0  # unreachable


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
