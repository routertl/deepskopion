# rr unknown-llm (AI-generated)
"""DS-P1.134 D1: the sim-group tests pass in one pytest session with the builder tests.

tools/ci/run_desk_tests.sh runs tools/tests and tools/datalogger-builder/tests in one
session. The builder's conftest.py (DS-P3.414) then owned the module name
`conftest`, and test_sim_xdist_group_ds_p2_223.py's `import conftest as C` got it:
8 of its tests failed with "module 'conftest' has no attribute
'sim_driving_modules'" (measured 2026-12-01 under routertl 5.8.0 and under the bench
rr alike). This runs both files in one subprocess session, the way the desk runner
does, and needs every test to pass.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_sim_group_tests_pass_beside_the_builder_tests_in_one_session():
    cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
           "tools/tests/test_sim_xdist_group_ds_p2_223.py",
           "tools/datalogger-builder/tests/test_id_gen.py"]
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, errors="replace",
                          env={**os.environ, "PYTEST_ADDOPTS": ""}, timeout=600)
    tail = "\n".join(proc.stdout.splitlines()[-15:])
    assert "has no attribute 'sim_driving_modules'" not in proc.stdout, tail
    assert proc.returncode == 0, f"one session with the builder tests failed (rc {proc.returncode}):\n{tail}"
