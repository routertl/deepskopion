# rr unknown-llm (AI-generated)
"""DS-P2.463: `rr linting` on a fresh clone generates the gitignored packages it reads.

`rom_info_pkg.vhd` and `rr_rea_build_id_pkg.vhd` are build outputs. Only the
target's `hooks.pre_sim` entries wrote them, and `rr linting` runs
`hooks.pre_lint`, so on a fresh clone the compile leg failed on a package that
did not exist.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
TARGET = "targets/de25_datalogger.yml"
GENERATED = ("hw/rtl/pkg/rom_info_pkg.vhd", "generated/rr_rea_build_id_pkg.vhd")


def _hooks() -> dict:
    return yaml.safe_load((ROOT / TARGET).read_text(encoding="utf-8"))["hooks"]


def _clean_env() -> dict:
    """Without GIT_*: under a commit hook those would point at the real repository."""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _fresh_copy(dst: Path) -> Path:
    """The tracked files as they are in the working tree, plus what `rr workspace sync` writes: `libs/` and the list
    of the library each of its files belongs to, without which `rr linting` can't place them."""
    listed = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True,
                            text=True, check=True).stdout.split("\0")
    for rel in filter(None, listed):
        src = ROOT / rel
        if src.is_file() and not rel.startswith("libs/"):
            (dst / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst / rel)
    shutil.copytree(ROOT / "libs", dst / "libs", symlinks=True)
    libraries = ROOT / ".routertl_cache" / "libraries"
    assert libraries.is_dir(), "no .routertl_cache/libraries in this checkout: run `rr workspace sync` first"
    shutil.copytree(libraries, dst / ".routertl_cache" / "libraries")
    # One commit: the build-ID generator reads the checkout's revision.
    for args in (["init", "-q"], ["add", "-A"],
                 ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=/dev/null",
                  "commit", "-qm", "copy"]):
        subprocess.run(["git", *args], cwd=dst, check=True, env=_clean_env())
    for rel in GENERATED:
        assert not (dst / rel).exists(), f"{rel} is tracked: this test needs it absent"
    return dst


def _lint(project: Path) -> subprocess.CompletedProcess:
    rr = shutil.which("rr")
    assert rr, "`rr` is not on PATH, so `rr linting` cannot be exercised"
    return subprocess.run([rr, "linting"], cwd=project, capture_output=True, env=_clean_env(),
                          text=True, timeout=1800)


def test_pre_lint_runs_the_same_generators_pre_sim_runs():
    hooks = _hooks()
    pre_sim = {h["name"]: h for h in hooks["pre_sim"]}
    assert {h["name"]: h for h in hooks.get("pre_lint", [])} == {
        n: pre_sim[n] for n in ("rom-info-sim", "rr_rea_build_id_sim")}


def test_rr_linting_passes_on_a_fresh_copy(tmp_path):
    project = _fresh_copy(tmp_path / "ds")
    proc = _lint(project)
    assert proc.returncode == 0, (proc.stdout + proc.stderr)[-3000:]
    for rel in GENERATED:
        assert (project / rel).is_file(), f"pre_lint did not write {rel}"


def test_without_pre_lint_a_fresh_copy_fails_on_the_missing_package(tmp_path):
    """Control: the copy really lacks the packages, so the pass above is the hooks' work."""
    project = _fresh_copy(tmp_path / "ds")
    cfg = yaml.safe_load((project / TARGET).read_text(encoding="utf-8"))
    del cfg["hooks"]["pre_lint"]
    (project / TARGET).write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    proc = _lint(project)
    out = proc.stdout + proc.stderr
    assert proc.returncode != 0, out[-3000:]
    assert 'unit "rom_info_pkg" not found' in out, out[-3000:]
