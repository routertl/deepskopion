#!/usr/bin/env python3
# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: LicenseRef-RouteRTL-1.0
"""DS-P3.227: UART cocotb tests must draw reproducible stimulus without ``--seed``.

cocotb 2.x reseeds Python's ``random`` before EVERY test with
``regression_seed + int(sha1("<module>.<test>"), 16)``
(``cocotb/regression.py::_schedule_next_test``). The regression seed comes from
``COCOTB_RANDOM_SEED`` / ``RANDOM_SEED``, or the clock when both are unset.
A module-level ``random.seed(...)`` runs at import, before that reseed, so it
never reaches the test body.

The fix pins the regression seed itself: each UART test file that draws from
the global ``random`` sets ``COCOTB_RANDOM_SEED`` to an explicit integer
literal at module level, only when the caller gave no seed. ``rr sim run
--seed N`` exports ``RANDOM_SEED=N`` and the pin then does nothing, so the
DS-P2.236/242 seed batches replay the bytes they recorded.

The checker reports, per source: a ``random.seed()`` that seeds from the
clock; a module-level ``random.seed(...)`` (dead under cocotb, so never a pin);
a draw from the global ``random`` (also through ``import random as X``,
including inside a function) with no pin; a pin that is not an integer
literal; and a pin that overrides ``--seed N`` or an explicit
``COCOTB_RANDOM_SEED``.

This module is the checker. It reads test sources only and never imports a
cocotb test module, so it does not need the simulator SDK. The guard
``tools/tests/test_uart_random_seed_ds_p3_227.py`` runs it over
``hw/sim/cocotb/tests/datalogger/uart``; ``python3 tools/uart_seed_guard.py``
runs the same scan and exits 1 on a violation.
"""
from __future__ import annotations

import ast
import hashlib
import random
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
UART_TEST_DIR = ROOT / "hw/sim/cocotb/tests/datalogger/uart"

SEED_ENV = "COCOTB_RANDOM_SEED"
LEGACY_SEED_ENV = "RANDOM_SEED"  # what `rr sim run --seed N` exports

# Calls on the `random` module that do not draw from its global generator.
NON_DRAWING = frozenset({"seed", "Random", "SystemRandom", "getstate", "setstate"})

# Environments the pin is executed against.
BATCH_SEED = "1794167572"     # `rr sim run --seed N` (a DS-P2.242 clock seed)
EXPLICIT_SEED = "7"           # a caller's own COCOTB_RANDOM_SEED


# ── source analysis ──────────────────────────────────────────────────────────

def random_module_names(tree: ast.Module) -> frozenset[str]:
    """Every name the ``random`` module is bound to in ``tree``.

    ``random`` itself, plus each ``import random as <name>`` anywhere in the
    file, a function body included. The binding is not scoped: an alias is a
    module name wherever it is used.
    """
    names = {"random"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.asname for a in node.names if a.name == "random" and a.asname)
    return frozenset(names)


def is_random_attr_call(node: ast.AST, names: frozenset[str] = frozenset({"random"})) -> bool:
    """``<module>.<attr>(...)`` where ``<module>`` is a name bound to ``random``."""
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id in names
    )


def global_random_draws(tree: ast.Module) -> list[str]:
    """`random.<draw>(...)` calls, aliases included, and `from random import <draw>`."""
    names = random_module_names(tree)
    draws = []
    for node in ast.walk(tree):
        if is_random_attr_call(node, names) and node.func.attr not in NON_DRAWING:
            draws.append(f"{node.func.value.id}.{node.func.attr} (line {node.lineno})")
        elif isinstance(node, ast.ImportFrom) and node.module == "random":
            for alias in node.names:
                if alias.name not in NON_DRAWING:
                    draws.append(f"from random import {alias.name} (line {node.lineno})")
    return draws


def clock_seeds(tree: ast.Module) -> list[str]:
    """`random.seed()` / `random.seed(None)`: both seed from the clock."""
    names = random_module_names(tree)
    bad = []
    for node in ast.walk(tree):
        if is_random_attr_call(node, names) and node.func.attr == "seed":
            args = list(node.args) + [kw.value for kw in node.keywords]
            if not args or (isinstance(args[0], ast.Constant) and args[0].value is None):
                bad.append(f"line {node.lineno}")
    return bad


def module_level_seeds(tree: ast.Module) -> list[int]:
    """Lines of `random.seed(...)` calls that run at import, outside any def.

    cocotb reseeds `random` before every test, so such a call never reaches a
    test body. A `random.seed(...)` inside a test body runs after that reseed
    and is not reported.
    """
    names = random_module_names(tree)
    lines = []
    pending: list[ast.AST] = list(tree.body)
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if is_random_attr_call(node, names) and node.func.attr == "seed":
            lines.append(node.lineno)
        pending.extend(ast.iter_child_nodes(node))
    return sorted(lines)


def pin_statements(tree: ast.Module) -> list[ast.stmt]:
    """Top-level statements that mention COCOTB_RANDOM_SEED."""
    return [
        stmt for stmt in tree.body
        if any(isinstance(n, ast.Constant) and n.value == SEED_ENV for n in ast.walk(stmt))
    ]


def pin_literals(stmts: list[ast.stmt]) -> list[ast.expr]:
    """Values assigned to os.environ["COCOTB_RANDOM_SEED"] in the pin."""
    values = []
    for stmt in stmts:
        for node in ast.walk(stmt):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if (
                        isinstance(target, ast.Subscript)
                        and isinstance(target.slice, ast.Constant)
                        and target.slice.value == SEED_ENV
                    ):
                        values.append(node.value)
    return values


def run_pin(tree: ast.Module, env: dict[str, str]) -> dict[str, str]:
    """Execute only the module-level pin against a private environ copy."""
    environ = dict(env)
    code = compile(ast.Module(body=pin_statements(tree), type_ignores=[]), "<pin>", "exec")
    exec(code, {"__builtins__": {}, "os": SimpleNamespace(environ=environ)})
    return environ


def seed_violations(source: str, name: str) -> list[str]:
    """Why `source` would draw clock-seeded stimulus under a plain run."""
    tree = ast.parse(source, filename=name)
    out = [f"{name}: random.seed() without a value at {loc}" for loc in clock_seeds(tree)]
    out += [
        f"{name}: module-level random.seed at line {line} is overwritten by cocotb's "
        f"per-test reseed; pin {SEED_ENV} instead"
        for line in module_level_seeds(tree)
    ]
    draws = global_random_draws(tree)
    if not draws:
        return out
    stmts = pin_statements(tree)
    if not stmts:
        return out + [f"{name}: draws {draws[0]} but never pins {SEED_ENV} at module level"]
    literals = pin_literals(stmts)
    if not literals or not all(
        isinstance(v, ast.Constant) and isinstance(v.value, str) and v.value.isdigit()
        for v in literals
    ):
        return out + [f"{name}: {SEED_ENV} pin is not an explicit integer literal"]
    try:
        default = run_pin(tree, {})
        batch = run_pin(tree, {LEGACY_SEED_ENV: BATCH_SEED})
        explicit = run_pin(tree, {SEED_ENV: EXPLICIT_SEED})
    except Exception as exc:  # the pin must run with nothing but os.environ
        return out + [f"{name}: {SEED_ENV} pin is not self-contained ({exc!r})"]
    if not default.get(SEED_ENV, "").isdigit():
        out.append(f"{name}: plain run leaves {SEED_ENV} unset (clock seed)")
    if SEED_ENV in batch:
        out.append(f"{name}: pin overrides `rr sim run --seed N` ({LEGACY_SEED_ENV})")
    if explicit.get(SEED_ENV) != EXPLICIT_SEED:
        out.append(f"{name}: pin overrides an explicit {SEED_ENV}")
    return out


def uart_sources(directory: Path = UART_TEST_DIR) -> list[Path]:
    """The Python sources the guard scans (fails loud on an empty directory)."""
    files = sorted(Path(directory).glob("*.py"))
    if not files:
        raise FileNotFoundError(f"no Python sources in {directory}")
    return files


def pinned_sources(directory: Path = UART_TEST_DIR) -> list[Path]:
    """The scanned sources that carry a module-level pin."""
    return [
        path for path in uart_sources(directory)
        if pin_statements(ast.parse(path.read_text(encoding="utf-8"), filename=str(path)))
    ]


def tree_violations(directory: Path = UART_TEST_DIR) -> list[str]:
    """Every seed violation under ``directory``."""
    out = []
    for path in uart_sources(directory):
        out += seed_violations(path.read_text(encoding="utf-8"), path.name)
    return out


# ── stimulus replay (cocotb 2.x per-test seeding) ────────────────────────────

def cocotb_test_seed(regression_seed: int, module: str, test: str) -> int:
    """The seed cocotb 2.x gives ``random`` before ``<module>.<test>``."""
    digest = hashlib.sha1(f"{module}.{test}".encode()).hexdigest()
    return regression_seed + int(digest, 16)


def replay_stimulus(path: Path, test: str, regression_seed: int) -> bytes:
    """Evaluate the test body's own `x = [random.…]` assignments, in order."""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"), filename=str(path))
    consts = {
        stmt.targets[0].id: stmt.value.value
        for stmt in tree.body
        if isinstance(stmt, ast.Assign)
        and len(stmt.targets) == 1
        and isinstance(stmt.targets[0], ast.Name)
        and isinstance(stmt.value, ast.Constant)
        and isinstance(stmt.value.value, int)
    }
    funcs = [n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == test]
    if len(funcs) != 1:
        raise ValueError(f"{Path(path).name}: {len(funcs)} definitions of {test}")
    (func,) = funcs
    stim_assigns = sorted(
        (
            n for n in ast.walk(func)
            if isinstance(n, ast.Assign)
            and any(is_random_attr_call(c) for c in ast.walk(n.value))
        ),
        key=lambda n: n.lineno,
    )
    modelled = {id(c) for a in stim_assigns for c in ast.walk(a.value)}
    unmodelled = [
        c.lineno for c in ast.walk(func)
        if is_random_attr_call(c) and c.func.attr not in NON_DRAWING
        and id(c) not in modelled
    ]
    if unmodelled:
        raise ValueError(f"{Path(path).name}: draws outside a stimulus list at {unmodelled}")
    if not stim_assigns:
        raise ValueError(f"{Path(path).name}::{test} draws no stimulus")
    rng = random.Random(cocotb_test_seed(regression_seed, Path(path).stem, test))
    ns = {"random": rng, "range": range, **consts}
    out = b""
    for assign in stim_assigns:
        out += bytes(eval(compile(ast.Expression(assign.value), "<stim>", "eval"), ns))
    return out


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    directory = Path(args[0]) if args else UART_TEST_DIR
    violations = tree_violations(directory)
    for line in violations:
        print(line)
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
