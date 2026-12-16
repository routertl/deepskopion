# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""DS-P3.451 item 6: the shared unwrap of the overlap-guard wrapper refuses a malformed wrapper loudly."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from pin_wrapper import WRAPPER, unwrap  # noqa: E402

WHERE = "some_target.yml hook 'datalogger-builder'"


def test_a_plain_hook_is_returned_as_it_is() -> None:
    assert unwrap({"script": "tools/x.py", "args": ["--mix", "a"]}, WHERE) == ("tools/x.py", ["--mix", "a"])
    assert unwrap({"script": "tools/x.py"}, WHERE) == ("tools/x.py", [])


def test_a_wrapped_hook_yields_the_script_and_the_arguments_it_really_runs() -> None:
    hook = {"script": WRAPPER, "args": ["build/s/state.json", "tools/gen.py", "--mix", "a"]}
    assert unwrap(hook, WHERE, need_args=1) == ("tools/gen.py", ["--mix", "a"])
    assert unwrap({"script": WRAPPER, "args": ["state.json", "tools/gen.sh"]}, WHERE) == ("tools/gen.sh", [])


@pytest.mark.parametrize("args", [[], ["state.json"], ["state.json", ""], ["", "tools/gen.py"], [1, "tools/gen.py"],
                                  "state.json tools/gen.py"], ids=["empty", "no-script", "empty-script", "empty-state",
                                                                   "non-string-state", "not-a-list"])
def test_a_malformed_wrapper_is_refused_and_names_the_target_and_hook(args) -> None:
    with pytest.raises(AssertionError) as err:
        unwrap({"script": WRAPPER, "args": args}, WHERE)
    assert WHERE in str(err.value)


def test_a_wrapper_that_dropped_the_config_argument_is_refused_where_one_is_needed() -> None:
    hook = {"script": WRAPPER, "args": ["state.json", "tools/gen.py"]}  # the slice would have returned [] and skipped
    with pytest.raises(AssertionError) as err:
        unwrap(hook, WHERE, need_args=1)
    assert WHERE in str(err.value) and "needs 1" in str(err.value)
    with pytest.raises(AssertionError):
        unwrap({"script": "tools/x.py", "args": []}, WHERE, need_args=1)  # and for a plain hook too


REAL_BUILDER = ["build/out/bitstream/state.json", "tools/datalogger-builder/datalogger_gather_gen.py",
                "tools/datalogger-builder/config/datalogger_config.yml", "--pkg-dir", "hw/rtl/pkg", "--rtl-dir",
                "hw/rtl/infra", "--regbank-dir", "hw/rtl/regbank"]  # the shape of a real wrapped generator


def test_deleting_only_the_config_from_a_realistic_wrapper_is_refused() -> None:
    hook = {"script": WRAPPER, "args": REAL_BUILDER}
    assert unwrap(hook, WHERE, need_args=1, positional_first=True)[1][0].endswith("datalogger_config.yml")  # control
    without = {"script": WRAPPER, "args": REAL_BUILDER[:2] + REAL_BUILDER[3:]}  # six arguments remain, --pkg-dir first
    assert len(unwrap(without, WHERE, need_args=1)[1]) == 6  # a count check alone would pass this
    with pytest.raises(AssertionError) as err:
        unwrap(without, WHERE, need_args=1, positional_first=True)
    assert WHERE in str(err.value) and "'--pkg-dir'" in str(err.value)
    plain = {"script": "tools/x.py", "args": REAL_BUILDER[3:]}
    with pytest.raises(AssertionError):
        unwrap(plain, WHERE, positional_first=True)


def test_an_option_in_the_script_position_is_refused() -> None:
    hook = {"script": WRAPPER, "args": ["state.json", "--not-a-script", "tools/datalogger-builder/config/c.yml"]}
    with pytest.raises(AssertionError) as err:
        unwrap(hook, WHERE, need_args=1, positional_first=True)
    assert WHERE in str(err.value) and "--not-a-script" in str(err.value)


def test_an_option_in_the_state_slot_and_an_empty_config_are_refused() -> None:
    with pytest.raises(AssertionError) as err:
        unwrap({"script": WRAPPER, "args": ["--state", "tools/gen.py", "cfg.yml"]}, WHERE, need_args=1)
    assert WHERE in str(err.value) and "'--state'" in str(err.value)
    with pytest.raises(AssertionError):
        unwrap({"script": WRAPPER, "args": ["state.json", "tools/gen.py", "", "--pkg-dir", "x"]}, WHERE,
               need_args=1, positional_first=True)


@pytest.mark.parametrize("hook", [{"args": ["x"]}, {"script": None, "args": ["x"]}, {"script": "", "args": []}])
def test_a_hook_without_a_script_is_refused_not_returned_as_none(hook) -> None:
    with pytest.raises(AssertionError) as err:
        unwrap(hook, WHERE)
    assert WHERE in str(err.value) and "no script" in str(err.value)


@pytest.mark.parametrize("args", [False, 0, None, "x"])
def test_a_falsy_or_non_list_args_value_is_refused_not_defaulted_to_empty(args) -> None:
    with pytest.raises(AssertionError) as err:
        unwrap({"script": "gen.py", "args": args}, WHERE)
    assert "not a list" in str(err.value)
