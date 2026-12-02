# rr unknown-llm (AI-generated)
"""DS-P2.416: every tools/ subpackage a test imports by its bare top-level name is a regular package.

A directory without __init__.py is a namespace portion. Python's path finder returns a REGULAR package
of that name from any sys.path entry before it settles for namespace portions, so a regular `sim`
package shipped by an installed wheel shadows tools/sim even when tools/ is sys.path[0]. On a clean
machine with the published routertl wheel, `from sim import pre_sim_seed_libs` then raised ImportError
and the public desk tests stopped at collection.

Two tests:
- the guard: every bare-name import in a test file that resolves into a tools/<name>/ directory needs
  tools/<name>/__init__.py (a name owned by a tools/<name>.py module, or whose imported member is not in
  tools/<name>/, is not a tools package and is skipped);
- the effect: with a stand-in regular package of the same name on sys.path AFTER tools/, the real
  member still resolves into tools/<name>/.
"""

from __future__ import annotations

import ast
import os
import subprocess
import sys
import warnings
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
SKIP_PARTS = {".git", "build", "node_modules", "__pycache__", "out", "src", "buildroot"}


def _test_files():
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_PARTS and not d.startswith(".")]
        for n in filenames:
            if n.endswith(".py") and (n.startswith("test_") or n == "conftest.py"):
                yield Path(dirpath) / n


def _resolves_into_tools_pkg(name: str, member: str | None) -> bool:
    """True when `name[.member]` names something inside the directory tools/<name>/."""
    pkg = TOOLS / name
    if not pkg.is_dir() or (TOOLS / f"{name}.py").exists():
        return False
    if member is None:
        return True
    return (pkg / f"{member}.py").exists() or (pkg / member).is_dir()


def _bare_tools_imports():
    """{tools package name: [(file, line, imported text)]} for every bare-name import of one."""
    found: dict[str, list[tuple[str, int, str]]] = {}
    for f in _test_files():
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                warnings.simplefilter("ignore", DeprecationWarning)
                tree = ast.parse(f.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            pairs = []
            if isinstance(node, ast.Import):
                for a in node.names:
                    head, _, rest = a.name.partition(".")
                    pairs.append((head, rest.split(".")[0] or None, a.name))
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                head, _, rest = node.module.partition(".")
                if rest:
                    pairs.append((head, rest.split(".")[0], node.module))
                else:
                    for a in node.names:
                        pairs.append((head, a.name, f"{node.module}.{a.name}"))
            for head, member, text in pairs:
                if _resolves_into_tools_pkg(head, member):
                    found.setdefault(head, []).append((str(f.relative_to(ROOT)), node.lineno, text))
    return found


def test_every_bare_imported_tools_package_is_a_regular_package():
    found = _bare_tools_imports()
    # Positive control: the scan must see the import that broke on the clean machine, or it proves nothing.
    assert "sim" in found, f"scan found no bare `sim` import of tools/sim; scanned names: {sorted(found)}"
    missing = {n: uses[:3] for n, uses in found.items() if not (TOOLS / n / "__init__.py").is_file()}
    assert not missing, (
        "tools/ subpackages imported by bare name without __init__.py (a namespace portion loses to any "
        f"regular package of the same name on sys.path): {missing}")


# One real member per package the guard covers; find_spec imports the package, not the member.
MEMBERS = {"sim": "pre_sim_seed_libs", "preflight": "ds_preflight"}


def test_members_cover_every_guarded_package():
    assert set(MEMBERS) == set(_bare_tools_imports()), "MEMBERS must name one real member per guarded package"


@pytest.mark.parametrize("name", sorted(MEMBERS))
def test_tools_package_wins_over_a_regular_package_later_on_sys_path(name, tmp_path):
    stub = tmp_path / "stub"
    (stub / name).mkdir(parents=True)
    (stub / name / "__init__.py").write_text('"""stand-in: a regular package with no members."""\n')
    probe = (
        "import sys, importlib.util as u\n"
        "sys.path[:0] = sys.argv[1:]\n"
        f"pkg = u.find_spec({name!r})\n"
        f"m = u.find_spec({name + '.' + MEMBERS[name]!r})\n"
        "print(pkg.origin if pkg else None)\n"
        "print(m.origin if m else None)\n"
    )

    def run(*paths):
        r = subprocess.run([sys.executable, "-I", "-c", probe, *map(str, paths)],
                           capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr
        return r.stdout.split("\n")[:2]

    # Positive control: alone on sys.path the stand-in is found, so it is a real competitor.
    pkg_alone, _ = run(stub)
    assert pkg_alone == str(stub / name / "__init__.py")

    pkg, member = run(TOOLS, stub)
    assert pkg == str(TOOLS / name / "__init__.py"), f"`{name}` resolved to {pkg}, not tools/{name}"
    assert member == str(TOOLS / name / f"{MEMBERS[name]}.py"), f"{name}.{MEMBERS[name]} resolved to {member}"
