# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: LicenseRef-RouteRTL-1.0
"""DS-P1.139: every target that lints declares, as pre_lint hooks, the generators whose output its lint reads.

`rr linting` reads the target's sources before anything is built. Some of those sources are gitignored files a
pre_sim generator writes (the ROM-info package, the REA build-ID package, the datalogger-builder package), so on a
fresh clone they do not exist and lint fails unless the target also runs those generators as hooks.pre_lint (the
DS-P2.463 fix for de25_datalogger). The rule checked here: every pre_sim hook whose expected outputs are gitignored
is also a pre_lint hook of the same target (equal entries, which YAML aliases of the pre_sim entries guarantee).
`extends` chains are followed: a target inherits its parent's hooks unless it declares its own.

hooks.pre_lint is a RouteRTL 5.9.0 key (RTL-P2.3010); the 5.8.x floor ignores it until DS-P2.497. This test judges
the declaration, which is what a 5.9 `rr linting` acts on.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def _load(path: Path) -> dict:
    """The target's yml with its extends chain applied to `hooks` (child keys win per hook stage)."""
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    parent = data.get("extends")
    if not parent:
        return data
    base = _load((path.parent / parent).resolve())
    hooks = dict(base.get("hooks") or {})
    hooks.update(data.get("hooks") or {})
    merged = {**base, **data}
    merged["hooks"] = hooks
    return merged


def _ignored(root: Path, rel: str) -> bool:
    return subprocess.run(["git", "-C", str(root), "check-ignore", "-q", rel]).returncode == 0


def missing_pre_lint(path: Path, root: Path = ROOT) -> list[str]:
    """Names of the target's pre_sim generators with a gitignored output that are not also pre_lint hooks."""
    hooks = _load(path).get("hooks") or {}
    lint = hooks.get("pre_lint") or []
    return [entry.get("name") for entry in hooks.get("pre_sim") or []
            if isinstance(entry, dict)
            and any(_ignored(root, str(out)) for out in entry.get("expected_outputs") or [])
            and entry not in lint]


def product_targets(root: Path = ROOT) -> list[Path]:
    return sorted((root / "targets").glob("*.yml"))


# ── the checker itself, on synthetic targets ──

def _repo(tmp_path: Path) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gitignore").write_text("gen/\n", encoding="utf-8")
    (tmp_path / "variants").mkdir()
    return tmp_path


GEN = {"name": "gen-pkg", "script": "tools/gen.sh", "expected_outputs": ["gen/pkg.vhd"]}
TRACKED = {"name": "seed", "script": "tools/seed.sh", "expected_outputs": ["hw/seed.vhd"]}


def _write(path: Path, data: dict) -> Path:
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def test_a_target_without_pre_lint_for_a_gitignored_generator_is_flagged(tmp_path):
    root = _repo(tmp_path)
    t = _write(root / "variants" / "t.yml", {"hooks": {"pre_sim": [GEN, TRACKED]}})
    assert missing_pre_lint(t, root) == ["gen-pkg"]


def test_a_target_whose_pre_lint_repeats_the_generator_passes(tmp_path):
    root = _repo(tmp_path)
    t = _write(root / "variants" / "t.yml", {"hooks": {"pre_sim": [GEN, TRACKED], "pre_lint": [GEN]}})
    assert missing_pre_lint(t, root) == []


def test_a_generator_with_only_tracked_outputs_needs_no_pre_lint(tmp_path):
    root = _repo(tmp_path)
    t = _write(root / "variants" / "t.yml", {"hooks": {"pre_sim": [TRACKED]}})
    assert missing_pre_lint(t, root) == []


def test_a_child_inherits_its_parents_hooks_through_extends(tmp_path):
    root = _repo(tmp_path)
    (root / "base").mkdir()
    _write(root / "base" / "parent.yml", {"hooks": {"pre_sim": [GEN]}})
    child = _write(root / "variants" / "child.yml", {"extends": "../base/parent.yml"})
    assert missing_pre_lint(child, root) == ["gen-pkg"]
    _write(root / "base" / "parent.yml", {"hooks": {"pre_sim": [GEN], "pre_lint": [GEN]}})
    assert missing_pre_lint(child, root) == []


# ── the product targets ──

def test_every_product_target_runs_its_lint_generators_as_pre_lint_hooks():
    targets = product_targets()
    # The three product targets this rule was written for must be among those judged.
    assert {"de25_datalogger", "zybo_datalogger", "pfsoc_datalogger"} <= {t.stem for t in targets}
    bad = {t.name: m for t in targets if (m := missing_pre_lint(t))}
    assert bad == {}, f"targets whose lint would miss a generated source on a fresh clone: {bad}"
