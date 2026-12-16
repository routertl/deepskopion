# rr unknown-llm (AI-generated)
"""DS-P2.417: every `rr eda install` step in CI runs non-interactively.

On a GitHub runner (a non-root user with sudo) `rr eda install nvc` prints its sudo pre-flight notice and asks
"Continue? [Y/n]". A CI step has no terminal, so the question reads EOF and the step aborts ("Aborted!", exit 1):
both desk-checks legs of the public workflow failed there on every main run, before the desk tests. `--yes` (in
the RouteRTL floor, 5.8.0) answers the notice. The bench Forgejo job runs as root and never sees the question, so
only this guard catches a step that drops the flag.
"""

from __future__ import annotations

import shlex
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "tests"))
from export_inputs import require  # noqa: E402  (DS-P1.136: names the dropped input in the public export)

PUBLIC = ROOT / ".github/workflows/ci.yml"
FORGE = ROOT / ".forgejo/workflows/ci.yml"
WORKFLOWS = [PUBLIC, FORGE]


def _eda_install_commands(path: Path) -> list[str]:
    """Every command line of a run step that calls `rr eda install`, comments dropped."""
    out = []
    for job in yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"].values():
        for step in job.get("steps", []):
            for line in str(step.get("run", "")).splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "rr eda install" in line:
                    out.append(line)
    return out


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: str(p.relative_to(ROOT)))
def test_every_eda_install_in_ci_answers_the_sudo_notice(path: Path) -> None:
    if path == FORGE:
        require(FORGE.relative_to(ROOT).as_posix())  # the public export drops .forgejo/
    commands = _eda_install_commands(path)
    # GHDL for lint and NVC for the simulation tests: a scan that finds fewer has stopped seeing the steps
    assert len(commands) >= 2, f"{path}: expected the GHDL and NVC install steps, found {commands}"
    missing = [c for c in commands if not {"--yes", "-y"} & set(shlex.split(c))]
    assert not missing, (
        f"{path}: `rr eda install` without --yes aborts at the sudo 'Continue?' notice on a CI runner "
        f"(no terminal): {missing}")
