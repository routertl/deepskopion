# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: LicenseRef-RouteRTL-1.0
"""DS-P3.227: UART cocotb tests draw reproducible stimulus without ``--seed``.

cocotb 2.x reseeds ``random`` before every test from the regression seed, which
is the clock when ``COCOTB_RANDOM_SEED`` / ``RANDOM_SEED`` are unset, so a
module-level ``random.seed(...)`` never reaches the test body. Observed on
``test_integration_921k`` (2026-11-25): with only a module-level
``random.seed(0)``, the simulated stimulus hashed to
``Random(1795633126 + sha1(test)).randint`` draws, where 1795633126 was
cocotb's clock seed. The fix pins ``COCOTB_RANDOM_SEED`` at module level in
each UART file that draws from the global ``random``, only when the caller gave
no seed.

The checker is ``tools/uart_seed_guard.py``. Two groups of tests:

* the real UART sources: the whole-tree guard, the pinned-file set and its
  form, and the precedence of an explicit seed (one invariant, ``TestUartPins``,
  since all three read the same pin lines); and the plain-run stimulus hashes;
* the checker's rules, each on a synthetic source that breaks one rule. Each
  is proven against a mutant of ``uart_seed_guard`` that drops that rule, and
  reddens no other test: a module-level ``random.seed(...)`` has its own rule
  rather than leaning on the missing-pin rule, and the alias test compares the
  verdict with plain ``random`` instead of asserting a missing-pin message.

The tests read the test sources only. They never import a cocotb test module,
so they do not need the simulator SDK (``sim.cocotb`` / ``engine``).
"""
from __future__ import annotations

import ast
import hashlib
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import uart_seed_guard as guard  # noqa: E402

UART_TEST_DIR = ROOT / "hw/sim/cocotb/tests/datalogger/uart"
SEED_ENV = "COCOTB_RANDOM_SEED"
LEGACY_SEED_ENV = "RANDOM_SEED"  # what `rr sim run --seed N` exports

# The UART sources that draw from the global `random`, so carry the pin.
# Hard-coded: a file that gains or loses its pin changes this set.
EXPECTED_PINNED = frozenset({
    "test_baud_sweep.py",
    "test_edge_fifo_backlog_ds_t3_54.py",
    "test_edge_fifo_calib_50mhz_ds_t3_54.py",
    "test_integration_1M_8N1.py",
    "test_integration_921k.py",
    "test_integration_9600_8N1.py",
    "test_payload_verify.py",
    "test_simple_integration.py",
    "test_uart_datalogger.py",
    "test_uart_datalogger_smoke.py",
    "test_uart_initial_idle_repro.py",
    "test_uart_no_spurious_parity.py",
    "test_uart_precommit.py",
    "uart_datalogger_test_utils.py",
})

# Expected stimulus (sha256 of calibration bytes + payload bytes) of a plain
# `rr sim run` (no --seed), i.e. regression seed 0. Hard-coded; the same
# values were read back from a temporary stimulus-hash log line in two real
# `rr sim run` invocations of each test (2026-11-25, DS-P3.227 revision 2).
EXPECTED_STIMULUS_SHA256 = {
    ("test_integration_1M_8N1", "test_integration_1M_8N1"):
        "06f9086f236d8517701f7b85b5e56a86a63eb3e2652a0935ff06cda16b5570f6",
    ("test_integration_921k", "test_integration_921600_8n1"):
        "522b2219d742df69f10d3b0c3e806794da969cb62b83ecdb27d06fb59cc39aca",
}

PIN_BLOCK = (
    'if not (os.environ.get("COCOTB_RANDOM_SEED") or os.environ.get("RANDOM_SEED")):\n'
    '    os.environ["COCOTB_RANDOM_SEED"] = "0"\n'
)


def _pin_form(text: str) -> str:
    return re.sub(r'= "\d+"', '= "<seed>"', text.rstrip("\n"))


# ── the real UART sources ────────────────────────────────────────────────────

PIN_OVERRIDES_SEED = "UART pin overrides a caller's seed"


class TestUartPins:
    """The pins in the real UART sources: present where `random` draws, in the
    form the rule tests use, and yielding to `--seed N` / COCOTB_RANDOM_SEED.

    One invariant: all three read the same pin lines (the whole-tree guard runs
    the precedence rules on them too), so a mutant of a pin reddens more than
    one of them.
    """

    def test_uart_cocotb_tests_pin_regression_seed(self):
        """Every UART test file that draws from global random pins the seed."""
        assert guard.UART_TEST_DIR == UART_TEST_DIR
        violations = guard.tree_violations(UART_TEST_DIR)
        assert not violations, "clock-seeded UART stimulus:\n" + "\n".join(violations)

    def test_guard_pin_block_is_the_real_form(self):
        """The real pins are the expected files, in the form the rule tests use."""
        pinned = guard.pinned_sources(UART_TEST_DIR)
        names = {p.name for p in pinned}
        assert names == EXPECTED_PINNED, (
            f"UART pinned-file set changed: {len(names)} pinned, "
            f"missing {sorted(EXPECTED_PINNED - names)}, extra {sorted(names - EXPECTED_PINNED)}"
        )
        odd = []
        for path in pinned:
            source = path.read_text(encoding="utf-8")
            stmts = guard.pin_statements(ast.parse(source))
            if len(stmts) != 1 or _pin_form(ast.get_source_segment(source, stmts[0])) != _pin_form(PIN_BLOCK):
                odd.append(f"{path.name}:{stmts[0].lineno}")
        assert not odd, "pin differs from the form the rule tests use: " + ", ".join(odd)

    def test_pin_yields_to_explicit_seed(self):
        """In every real pin, `--seed N` (RANDOM_SEED) and COCOTB_RANDOM_SEED win."""
        pinned = guard.pinned_sources(UART_TEST_DIR)
        assert len(pinned) == len(EXPECTED_PINNED), (
            f"{PIN_OVERRIDES_SEED}: {len(pinned)} pinned UART sources to check, "
            f"expected {len(EXPECTED_PINNED)}"
        )
        bad = []
        for path in pinned:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            if SEED_ENV in guard.run_pin(tree, {LEGACY_SEED_ENV: "42"}):
                bad.append(f"{path.name}: sets {SEED_ENV} under --seed 42 ({LEGACY_SEED_ENV})")
            got = guard.run_pin(tree, {SEED_ENV: "42"}).get(SEED_ENV)
            if got != "42":
                bad.append(f"{path.name}: {SEED_ENV}=42 becomes {got!r}")
        assert not bad, f"{PIN_OVERRIDES_SEED}:\n" + "\n".join(bad)


STIMULUS_NOT_REPRODUCED = "plain-run UART stimulus not reproduced"


@pytest.mark.parametrize(("module", "test"), sorted(EXPECTED_STIMULUS_SHA256))
def test_uart_integration_stimulus_reproducibility(module, test):
    """A plain run (no --seed) draws byte-identical, known stimulus."""
    path = UART_TEST_DIR / f"{module}.py"
    env = guard.run_pin(ast.parse(path.read_text(encoding="utf-8")), {})
    seed = env.get(SEED_ENV)
    assert seed is not None and seed.isdigit(), (
        f"{STIMULUS_NOT_REPRODUCED}: {module} leaves cocotb's regression seed "
        f"to the clock ({SEED_ENV}={seed!r}), so it draws new bytes every run"
    )
    first = guard.replay_stimulus(path, test, int(seed))
    second = guard.replay_stimulus(path, test, int(seed))
    assert first == second, f"{STIMULUS_NOT_REPRODUCED}: {module} drew twice differently"
    digest = hashlib.sha256(first).hexdigest()
    assert digest == EXPECTED_STIMULUS_SHA256[(module, test)], (
        f"{STIMULUS_NOT_REPRODUCED}: {module} drew sha256 {digest} at regression "
        f"seed {seed}, not the recorded plain-run stimulus"
    )


# ── the checker's rules, on a synthetic source ───────────────────────────────
# Each test breaks one rule in an otherwise correct source; a mutant of
# uart_seed_guard that drops that rule turns the test red.

PINNED_SOURCE = (
    "import os\n"
    "import random\n"
    "from pathlib import Path\n"
    "\n"
    + PIN_BLOCK
    + "\n"
    "import cocotb\n"
    "\n"
    "N = 4\n"
    "\n"
    "\n"
    "@cocotb.test()\n"
    "async def test_x(dut):\n"
    "    data = [random.randint(0, 255) for _ in range(N)]\n"
)


def _drop_pin(source: str) -> str:
    lines = source.splitlines(keepends=True)
    for stmt in reversed(guard.pin_statements(ast.parse(source))):
        del lines[stmt.lineno - 1:stmt.end_lineno]
    return "".join(lines)


def test_guard_reddens_when_pin_removed():
    mutant = _drop_pin(PINNED_SOURCE)
    assert guard.pin_statements(ast.parse(mutant)) == []
    found = guard.seed_violations(mutant, "mutant")
    assert any("never pins" in v for v in found), f"unpinned draw accepted: {found}"


def test_guard_rejects_module_level_random_seed_alone():
    """The first DS-P3.227 fix: overwritten by cocotb, so it must not pass."""
    mutant = _drop_pin(PINNED_SOURCE).replace(
        "from pathlib import Path\n", "from pathlib import Path\nrandom.seed(0)\n", 1
    )
    assert "random.seed(0)" in mutant
    found = guard.seed_violations(mutant, "mutant")
    assert any("overwritten by cocotb" in v for v in found), (
        f"random.seed(0) accepted as a pin: {found}"
    )


@pytest.mark.parametrize("bare", ["random.seed()", "random.seed(None)", "random.seed(a=None)"])
def test_guard_rejects_clock_seed(bare):
    mutant = PINNED_SOURCE.replace(
        "from pathlib import Path\n", f"from pathlib import Path\n{bare}\n", 1
    )
    found = guard.seed_violations(mutant, "mutant")
    assert any("without a value" in v for v in found), f"{bare} accepted: {found}"


@pytest.mark.parametrize(
    "value",
    ['str(int(time.time()))', 'os.environ.get("X", "0")', '"abc"'],
)
def test_guard_rejects_non_literal_pin(value):
    mutant = PINNED_SOURCE.replace(
        f'os.environ["{SEED_ENV}"] = "0"', f'os.environ["{SEED_ENV}"] = {value}', 1
    )
    assert mutant != PINNED_SOURCE
    found = guard.seed_violations(mutant, "mutant")
    assert any("integer literal" in v for v in found), f"pin {value} accepted: {found}"


def test_guard_rejects_pin_that_overrides_seed_batches():
    mutant = PINNED_SOURCE.replace(
        'if not (os.environ.get("COCOTB_RANDOM_SEED") or os.environ.get("RANDOM_SEED")):',
        "if True:",
        1,
    )
    assert mutant != PINNED_SOURCE
    found = guard.seed_violations(mutant, "mutant")
    assert any("--seed N" in v for v in found), f"pin over --seed N accepted: {found}"
    assert any("explicit" in v for v in found), f"pin over explicit seed accepted: {found}"


ALIAS_MISSED = "aliased random draw missed"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            "import random as rnd\ndata = [rnd.randint(0, 255) for _ in range(4)]\n",
            ["rnd.randint (line 2)"],
        ),
        (
            "def stim():\n    import random as r\n    return r.randbytes(4)\n",
            ["r.randbytes (line 3)"],
        ),
    ],
    ids=["module-alias", "function-alias"],
)
def test_guard_sees_aliased_random(source, expected):
    """`import random as X` draws are draws: the verdict matches plain `random`."""
    draws = guard.global_random_draws(ast.parse(source))
    assert draws == expected, f"{ALIAS_MISSED}: {draws}, expected {expected}"
    plain = re.sub(r"\b(rnd|r)\.", "random.", source).replace(
        "import random as rnd", "import random").replace("import random as r", "import random")
    assert "as r" not in plain and plain != source
    aliased = [("never pins" in v) for v in guard.seed_violations(source, "alias")]
    unaliased = [("never pins" in v) for v in guard.seed_violations(plain, "alias")]
    assert aliased == unaliased, (
        f"{ALIAS_MISSED}: verdict {aliased} differs from plain `random` {unaliased}"
    )
