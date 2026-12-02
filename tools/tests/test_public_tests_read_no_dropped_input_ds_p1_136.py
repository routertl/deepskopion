# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: LicenseRef-RouteRTL-1.0
"""DS-P1.136: a public test that names a file the public export drops must say what it does in the export.

The export drops files by the DROP verdicts of docs/REDISTRIBUTION.md (tools/public_artifact_hygiene.py). A public
test that reads one of them fails in the export with FileNotFoundError; 25 did on the DS-P1.134 release candidate.
Each public test file that names a tracked dropped path (a string constant, or a ``/`` join of constants) must
either:

- import ``export_inputs`` (tools/tests/export_inputs.py), whose ``require()`` / ``private_tree_only()`` skip only in
  the export and only with the dropped path in the reason; or
- be listed in ``NAMES_A_DROPPED_PATH`` with the reason the name is not a read of the tree's copy.

A new file that names a dropped path with neither fails here, before the export does.
"""
from __future__ import annotations

import ast
import subprocess
import sys
import warnings
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools" / "tests"))
import export_inputs  # noqa: E402
import public_artifact_hygiene as H  # noqa: E402

from target_files import BENCH_DIR  # noqa: E402

_BENCH = BENCH_DIR.parent.as_posix()           # spelled as the split guard requires of public tests
_NOTES = H.DROP_LIST[0].rstrip("/")             # the private notes directory, spelled as the hygiene module does
_AGENT = H.DROP_LIST[1].rstrip("/")
_SPLIT = "tools/tests/test_bench_test_split_ds_p1_103.py"
#: This guard's own file is not scanned: its dropped-path literals are the allowlist and the synthetic cases, data
#: about other files, never a read of the tree. (Before this exclusion the guard reported itself once committed:
#: it scans tracked files, so it passed while untracked and failed at the land retest.)
_SELF = Path(__file__).resolve().relative_to(ROOT).as_posix()


def _split_guard_lists() -> set[str]:
    """The files the split guard judges, from its own WHOLE_FILES and CTU_DROPPED tuples."""
    tree = _parse((ROOT / _SPLIT).read_text(encoding="utf-8"))
    out = set()
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id in ("WHOLE_FILES", "CTU_DROPPED") for t in targets):
                out |= {c.value for c in ast.walk(node.value) if isinstance(c, ast.Constant) and isinstance(c.value, str)}
    return bare_dropped((ROOT / _SPLIT).read_text(encoding="utf-8"), out)   # minus a listed file it reads through the helper


def names_a_dropped_path() -> dict[str, tuple[str, set[str]]]:
    """Public test file -> (reason, the dropped paths it may name without the helper). Each path is listed: a new
    dropped path in a listed file is not excused."""
    return {
        "sw/linux/de25/test_de25_linux_image.py": (
            "writes context.json into a temporary repository", {"context.json"}),
        "sw/linux/tests/test_deployment_contract.py": (
            "reads the bench deployment sidecar only where it is a file; without the bench tree there are no tool images",
            {f"{_BENCH}/deployment_contract.yml", BENCH_DIR.as_posix()}),
        "tools/tests/test_ash_dump_ds_p3_341.py": (
            "skips, naming the missing .forgejo workflow, where the tree has none",
            {".forgejo/workflows", ".forgejo/workflows/ci.yml"}),
        _SPLIT: ("its WHOLE_FILES and CTU_DROPPED lists name the files it judges; it reads only tracked files",
                 _split_guard_lists()),
        "tools/tests/test_de25_constraint_evidence_ds_t1_19.py": (
            "module constants naming two docs; neither is read",
            {"docs/DS-P1.72-timing-constraint-audit.md", "docs/DS-T1.19-de25-constraint-evidence.md"}),
        "tools/tests/test_deployment_contract_gate_ds_p2_205.py": (
            "asserts the tarball is absent from a staged tree", {"sw/linux/pfsoc/python_overlay.tar.gz"}),
        "tools/tests/test_export_gate_ds_p1_76.py": (
            "names dropped files to assert the export gate drops or refuses them (the tarball: that it is a DROP pattern); "
            "context.json is the private-tree marker",
            {"context.json", "demo/config1/screencast.md", "docs/GOLDEN_PATH.md", "out/pfsoc_mss.job",
             "tools/pfsoc_stall_recover.py", "sw/linux/pfsoc/python_overlay.tar.gz"}),
        "tools/tests/test_export_gitattributes_ds_p2_338.py": (
            "LFS_RULE names the tarball to match .gitattributes rules and export file lists; the file itself is not read",
            {"sw/linux/pfsoc/python_overlay.tar.gz"}),
        "tools/tests/test_export_gate_hook_ds_p1_77.py": (
            "writes context.json and an evidence directory into a temporary repository",
            {"context.json", "docs/evidence"}),
        "tools/tests/test_github_export_ds_p2_116.py": (
            "writes the dropped files into a temporary source tree to export",
            {"demo/config1/screencast.md", "docs/hardware/DE25_BOARD_FACTS.md", _NOTES,
             "sw/linux/pfsoc/python_overlay.tar.gz", "sw/linux/stage_tftp_deploy.sh"}),
        "tools/tests/test_hook_bench_siblings_ds_p1_103.py": (
            "names the bench siblings the hook passes only when present; asserts the export case leaves them out",
            {"sw/linux/de25/test_de25_linux_image_bench.py", "tools/tests/test_pkg_install_clean_clone_p3_150_bench.py"}),
        "tools/tests/test_pfsoc_autostart_ds_p2_157.py": (
            "skips with a named reason where the LFS tarball is not materialized", {"sw/linux/pfsoc/python_overlay.tar.gz"}),
        "tools/tests/test_pfsoc_gpt_build_job_ds_p2_149.py": (
            "names the LFS tarball in a stub and an assertion on a temporary staging tree",
            {"sw/linux/pfsoc/python_overlay.tar.gz"}),
        "tools/tests/test_pfsoc_hss_l2lim_link_ds_p2_145.py": (
            "reads the evidence file only where context.json marks the private tree",
            {"context.json", "docs/hardware/pf-l0e", "docs/hardware/pf-l0e/evidence",
             "docs/hardware/pf-l0e/evidence/payload_u54_next_stage_analyzer_2026-09-15.txt"}),
        "tools/tests/test_pfsoc_ka_silicon_p2_132.py": (
            "module constant EVIDENCE names the evidence directory; nothing reads it",
            {"docs/hardware/evidence", "docs/hardware/evidence/ds_p2_132"}),
        "tools/tests/test_pfsoc_mss_builder_contract.py": (
            "names disco_mss.cxz in _disco_mss_ports(), which nothing calls", {"hw/libero/pfsoc/mss/disco_mss.cxz"}),
        "tools/tests/test_public_artifact_hygiene.py": (
            "writes dropped files into temporary trees; reads docs/GOLDEN_PATH.md only where it is a file",
            {f"{_AGENT}/rules", "demo/config1/screencast.md", "docs/GOLDEN_PATH.md", "docs/hardware/DE25_BOARD_FACTS.md",
             _NOTES, f"{_NOTES}/conv", "sw/linux/stage_tftp_deploy.sh"}),
        "tools/tests/test_public_ci_ds_p2_197.py": (
            "names a dropped test file as text in the CI exclusion checks", {"tools/tests/test_de25_canfd_target_ds_p2_135.py"}),
        "tools/tests/test_readme_bash_blocks_ds_p2_371.py": (
            "requires the port plan where the private notes directory exists; compares it where it is a file",
            {"docs/design/de25_port_plan.md"}),
        "tools/tests/test_readme_de25_build_ds_p1_119.py": (
            "reads the golden-path provider only where it is a file",
            {"tools/golden_path", "tools/golden_path/providers_deg0_de25.py"}),
        "tools/tests/test_redistribution_verdicts_ds_p2_196.py": (
            "uses context.json as the private-tree marker", {"context.json"}),
        "tools/tests/test_sim_outputs_untracked_ds_p3_188.py": (
            "matches a path string against a regular expression",
            {"docs/hardware/evidence/ds_p2_132/pfsoc_ka_rea_capture.vcd"}),
        "tools/tests/test_telemetry_copy_blocks_hook_leg_ds_p3_337.py": (
            "writes context.json into a temporary repository", {"context.json"}),
    }


def _parse(source: str) -> ast.AST:
    """Parse without the invalid-escape warnings of the scanned file; they are not this guard's subject."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", (SyntaxWarning, DeprecationWarning))
        return ast.parse(source)


def _tracked() -> list[str]:
    out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, text=True,
                         check=True).stdout
    return [p for p in out.split("\0") if p]


def _dropped(rel: str) -> bool:
    return H._matches_drop_list(rel) is not None


def _dropped_names(tracked: list[str]) -> set[str]:
    """Every tracked dropped file, and every directory whose tracked files are all dropped."""
    kept_dirs, names = set(), set()
    for p in tracked:
        parts = p.split("/")
        dirs = {"/".join(parts[:i]) for i in range(1, len(parts))}
        if _dropped(p):
            names.add(p)
            names.update(dirs)
        else:
            kept_dirs.update(dirs)
    return {n for n in names - kept_dirs if "/" in n or n in tracked}


def _joined(node: ast.AST) -> list[str] | None:
    """The string parts of ``x / "a" / "b/c"``; None when the right-hand parts are not all constants."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left = _joined(node.left)
        if isinstance(node.right, ast.Constant) and isinstance(node.right.value, str):
            return (left or []) + [node.right.value]
        return None
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    return []


def _spelling(node: ast.AST) -> str | None:
    """The path a string constant or a "/"-join of constants spells; None for anything else."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value.strip("/")
    parts = _joined(node) if isinstance(node, ast.BinOp) else None
    return "/".join(p.strip("/") for p in parts) if parts else None


def _occurrences(tree: ast.AST, dropped_names: set[str]) -> list[tuple[ast.AST, str]]:
    """Every node that spells a dropped path, with the path. Each occurrence is judged on its own."""
    out = []
    for node in ast.walk(tree):
        path = _spelling(node)
        if path in dropped_names:
            out.append((node, path))
    return out


def names_dropped(source: str, dropped_names: set[str]) -> set[str]:
    return {path for _, path in _occurrences(_parse(source), dropped_names)}


_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)


def _parents(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    return {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}


def _scope_chain(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> list[ast.AST | None]:
    """The enclosing functions of ``node``, innermost first, then the module (None)."""
    chain, cur = [], node
    while cur in parents:
        cur = parents[cur]
        if isinstance(cur, _SCOPES):
            chain.append(cur)
    return chain + [None]


def _helper_names(tree: ast.AST) -> set[str]:
    """require / private_tree_only, under any name the module imports them as."""
    names = set(_HELPERS)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "export_inputs":
            names |= {a.asname or a.name for a in node.names if a.name in _HELPERS}
    return names


_HELPERS = ("require", "private_tree_only")


def _bindings(tree: ast.AST, parents: dict[ast.AST, ast.AST]) -> dict[tuple[ast.AST | None, str], list[ast.AST]]:
    """(scope, name) -> the expressions that give the name a value in that scope: assignments, for-loop
    iterables, and a test function's parametrize arguments."""
    bound: dict[tuple[ast.AST | None, str], list[ast.AST]] = {}

    def bind(scope, target: ast.AST, value: ast.AST) -> None:
        for name in ast.walk(target):
            if isinstance(name, ast.Name):
                bound.setdefault((scope, name.id), []).append(value)

    for node in ast.walk(tree):
        scope = _scope_chain(node, parents)[0]
        if isinstance(node, ast.Assign):
            for target in node.targets:
                bind(scope, target, node.value)
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)) and node.value is not None:
            bind(scope, node.target, node.value)
        elif isinstance(node, (ast.For, ast.comprehension)):
            bind(scope, node.target, node.iter)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for deco in node.decorator_list:
                if (isinstance(deco, ast.Call) and isinstance(deco.func, ast.Attribute)
                        and deco.func.attr == "parametrize" and len(deco.args) >= 2
                        and isinstance(deco.args[0], ast.Constant)):
                    for arg in str(deco.args[0].value).split(","):
                        bound.setdefault((node, arg.strip()), []).append(deco.args[1])
    return bound


def _guarded_nodes(tree: ast.AST) -> set[ast.AST]:
    """Nodes inside a require()/private_tree_only() argument, or inside a value bound to a name such an argument
    uses, resolved in the argument's own scope chain (its function, enclosing functions, then the module)."""
    parents = _parents(tree)
    bound = _bindings(tree, parents)
    helpers = _helper_names(tree)
    todo = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", None)) in helpers:
            todo.extend((arg, node) for arg in node.args)
    out, seen = set(), set()
    while todo:
        expr, anchor = todo.pop()
        out |= set(ast.walk(expr))
        chain = _scope_chain(anchor, parents)
        for name in ast.walk(expr):
            if not isinstance(name, ast.Name):
                continue
            for scope in chain:
                values = bound.get((scope, name.id))
                if values:
                    if (scope, name.id) not in seen:
                        seen.add((scope, name.id))
                        todo.extend((value, value) for value in values)
                    break
    return out


def bare_dropped(source: str, dropped_names: set[str]) -> set[str]:
    """Dropped paths with at least one occurrence that reaches no helper call."""
    tree = _parse(source)
    guarded = _guarded_nodes(tree)
    return {path for node, path in _occurrences(tree, dropped_names) if node not in guarded}


def guarded(source: str, dropped_names: set[str]) -> set[str]:
    """Dropped paths whose every occurrence reaches a helper call."""
    return names_dropped(source, dropped_names) - bare_dropped(source, dropped_names)


def _public_test_files(tracked: list[str]) -> list[str]:
    return [p for p in tracked if Path(p).name.startswith("test_") and p.endswith(".py") and not _dropped(p)
            and p != _SELF]


@pytest.fixture(scope="module")
def scan() -> dict[str, set[str]]:
    # The export carries no dropped file, so the scan has nothing to find there; the positive control's file says so.
    export_inputs.private_tree_only("docs/hardware/evidence/ds_p1_74/run3_probe_transcript.jsonl")
    tracked = _tracked()
    names = _dropped_names(tracked)
    out = {}
    for rel in _public_test_files(tracked):
        source = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
        bare = bare_dropped(source, names)
        if bare:
            out[rel] = bare
    return out


def test_the_scan_finds_a_dropped_path_a_public_test_names(scan):
    """Positive control: a file the scan must report (the split guard's own lists) is reported."""
    assert _SPLIT in scan and _split_guard_lists() & scan[_SPLIT]


def test_every_dropped_path_a_public_test_names_goes_through_the_helper_or_says_why(scan):
    allowed = names_a_dropped_path()
    bare = {rel: sorted(paths - allowed.get(rel, ("", set()))[1]) for rel, paths in scan.items()}
    bare = {rel: paths for rel, paths in bare.items() if paths}
    assert bare == {}, (
        "dropped paths named in public tests that reach no export_inputs.require()/private_tree_only() call and have "
        f"no reason in names_a_dropped_path(): {bare}")


def test_every_listed_path_is_still_named_bare(scan):
    stale = {rel: sorted(paths - scan.get(rel, set())) for rel, (_, paths) in names_a_dropped_path().items()}
    stale = {rel: paths for rel, paths in stale.items() if paths}
    assert stale == {}, f"names_a_dropped_path() entries no longer named bare (remove them): {stale}"


def test_a_read_counts_only_when_it_reaches_the_helper():
    run, forge = "docs/hardware/evidence/x/run.jsonl", ".forgejo/workflows/ci.yml"
    names = {run, forge}
    covered = ('from export_inputs import require\nROOT = None\n'
               'RUN = ROOT / "docs" / "hardware" / "evidence" / "x" / "run.jsonl"\n'
               'def test_a():\n    require(RUN.relative_to(ROOT).as_posix()).read_text()\n'
               'def test_b():\n    for rel in (".github/workflows/ci.yml", ".forgejo/workflows/ci.yml"):\n'
               '        require(rel)\n')
    assert names_dropped(covered, names) == names and bare_dropped(covered, names) == set()
    # The import stays, the calls are gone: both reads are bare again.
    import_only = covered.replace("require(RUN.relative_to(ROOT).as_posix())", "RUN").replace(
        "        require(rel)\n", "        (ROOT / rel).read_text()\n")
    assert bare_dropped(import_only, names) == names
    # A second occurrence of a guarded constant is judged on its own.
    twice = covered + 'def test_c():\n    (ROOT / ".forgejo/workflows/ci.yml").read_text()\n'
    assert bare_dropped(twice, names) == {forge}
    # A name bound in another function is not the name the helper call uses.
    other_scope = ('from export_inputs import require\nROOT = None\n'
                   'def test_a(workflow):\n    require(workflow)\n'
                   'def test_b():\n    workflow = ".forgejo/workflows/ci.yml"\n    (ROOT / workflow).read_text()\n')
    assert bare_dropped(other_scope, names) == {forge}
    # An aliased import of the helper still counts.
    aliased = ('from export_inputs import require as _req\nROOT = None\n'
               'def test_a():\n    _req(".forgejo/workflows/ci.yml")\n')
    assert bare_dropped(aliased, names) == set()


def test_the_guard_excludes_only_itself_and_is_tracked():
    """The self-exclusion covers exactly this file, and this file is tracked, so the scan above judged every other
    public test (the guard once passed only while it was untracked)."""
    tracked = _tracked()
    assert _SELF in tracked, f"{_SELF} is not tracked: the scan cannot have seen the committed tree"
    every = [p for p in tracked if Path(p).name.startswith("test_") and p.endswith(".py") and not _dropped(p)]
    assert sorted(set(every) - set(_public_test_files(tracked))) == [_SELF]


def test_require_refuses_a_path_the_export_keeps():
    with pytest.raises(AssertionError, match="is not a path the public export drops"):
        export_inputs.private_tree_only("README.md")
    with pytest.raises(AssertionError, match="is not a path the public export drops"):
        export_inputs.require("no/such/kept_file.txt")


def test_the_helper_skips_only_in_the_export_and_names_the_path(monkeypatch):
    rel = ".forgejo/workflows/ci.yml"
    monkeypatch.setattr(export_inputs, "in_public_export", lambda root=ROOT: False)
    export_inputs.private_tree_only(rel)              # private tree: no skip
    monkeypatch.setattr(export_inputs, "in_public_export", lambda root=ROOT: True)
    with pytest.raises(pytest.skip.Exception, match=r"\.forgejo/workflows/ci\.yml"):
        export_inputs.private_tree_only(rel)
    with pytest.raises(pytest.skip.Exception, match=r"tools/tests/data/no_such_witness\.json"):
        export_inputs.require("tools/tests/data/no_such_witness.json")
