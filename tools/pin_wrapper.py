# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""Reading a target hook that may run through the DS-P3.445 overlap-guard wrapper.

A pin-variant target runs a generator as ``tools/build_pin/guarded.py <state> <script> <config args...>``. A test that
asks what a hook really runs unwraps it with ``unwrap``, which refuses a malformed wrapper loudly instead of slicing
it into something that looks like a different, valid hook.
"""
from __future__ import annotations

WRAPPER = "tools/build_pin/guarded.py"


def unwrap(hook: dict, where: str, *, need_args: int = 0, positional_first: bool = False) -> tuple[str, list]:
    """``(script, args)`` the hook runs, unwrapping the overlap guard; ``where`` names the target and hook.

    Raises AssertionError (a test failure with the diagnostic) when the wrapper has no state path, no script, or fewer
    than ``need_args`` arguments for the wrapped script, or (``positional_first``) when its first argument is an option
    (the positional config was deleted and the next option slid into its place).
    """
    script, args = hook.get("script"), hook.get("args", [])
    if not isinstance(script, str) or not script:
        raise AssertionError(f"{where}: the hook has no script (got {script!r})")
    if not isinstance(args, list):
        raise AssertionError(f"{where}: hook args are {args!r}, not a list")
    if script != WRAPPER:
        if len(args) < need_args:
            raise AssertionError(f"{where}: hook {script!r} has {len(args)} args, needs {need_args}")
        _check_first(args, script, where, positional_first)
        return script, list(args)
    if len(args) < 2 or not all(isinstance(a, str) and a for a in args[:2]):
        raise AssertionError(f"{where}: malformed {WRAPPER} wrapper: needs <state> <script> then the script's own "
                             f"arguments, got {args!r}")
    if args[1].startswith("-"):
        raise AssertionError(f"{where}: the wrapped script is {args[1]!r}, an option, not a script path: {args!r}")
    if args[0].startswith("-"):
        raise AssertionError(f"{where}: the wrapper's state path is {args[0]!r}, an option, not a path: {args!r}")
    if len(args) - 2 < need_args:
        raise AssertionError(f"{where}: wrapped script {args[1]!r} has {len(args) - 2} arguments, needs {need_args} "
                             f"(a config argument was dropped or the wrapper is malformed): {args!r}")
    _check_first(args[2:], args[1], where, positional_first)
    return args[1], list(args[2:])


def _check_first(args: list, script: str, where: str, positional_first: bool) -> None:
    if positional_first and args and (not isinstance(args[0], str) or not args[0] or args[0].startswith("-")):
        raise AssertionError(f"{where}: the first argument of {script!r} is {args[0]!r}, an option or empty where the "
                             f"positional config belongs (the config argument was deleted)")
