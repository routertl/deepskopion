# rr unknown-llm (AI-generated)
"""Desk test for DS-P3.228: UART payload-check assertion diagnostics.

Verifies that payload verification failures name, in the assertion message itself:
1. Expected byte list
2. Received byte list
3. First mismatching index
4. Detected format (nbitsConf_r, parityConf_r, calibrationFail_r)
"""
from pathlib import Path
import sys
from types import SimpleNamespace
import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from hw.sim.vip.datalogger.uart.payload_check import check_payload, find_first_mismatch
except ImportError:
    # Baseline fallback for test power runner on the pre-fix ancestor (8f10eced):
    # Dynamically extract and execute the original UART checker from test_uart_precommit.py
    # so we exercise the genuine baseline checker rather than substituting a fabricated assertion.
    import ast

    def _build_baseline_precommit_checker():
        precommit_file = ROOT / "hw" / "sim" / "cocotb" / "tests" / "datalogger" / "uart" / "test_uart_precommit.py"
        tree = ast.parse(precommit_file.read_text())
        func = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "run_regression_test")
        check_stmts = []
        recording = False
        for stmt in func.body:
            unparsed = ast.unparse(stmt)
            if "seq_len = len(payload)" in unparsed:
                recording = True
            if recording:
                check_stmts.append(stmt)

        if not check_stmts:
            def original_baseline_check(payload, captured_payloads, dut, test_name):
                match_found = False
                seq_len = len(payload)
                if len(captured_payloads) >= seq_len:
                    for i in range(len(captured_payloads) - seq_len + 1):
                        if captured_payloads[i : i + seq_len] == payload:
                            match_found = True
                            break
                if match_found:
                    if dut is not None and hasattr(dut, "_log"):
                        dut._log.info(f"✓ {test_name} PASSED")
                    return 0
                else:
                    if dut is not None and hasattr(dut, "_log"):
                        dut._log.error(f"✗ {test_name} FAILED. Expected: {payload}")
                    assert False, f"Payload verification failed for {test_name}"

            return original_baseline_check

        fn_def = ast.FunctionDef(
            name="check_payload",
            args=ast.arguments(
                posonlyargs=[],
                args=[
                    ast.arg(arg="expected"),
                    ast.arg(arg="received"),
                    ast.arg(arg="dut"),
                    ast.arg(arg="test_name"),
                ],
                kwonlyargs=[],
                kw_defaults=[],
                defaults=[ast.Constant(value=None), ast.Constant(value="regr_8bits_none")],
            ),
            body=[
                ast.Assign(targets=[ast.Name(id="payload", ctx=ast.Store())], value=ast.Name(id="expected", ctx=ast.Load())),
                ast.Assign(targets=[ast.Name(id="captured_payloads", ctx=ast.Store())], value=ast.Name(id="received", ctx=ast.Load())),
                ast.Assign(targets=[ast.Name(id="match_found", ctx=ast.Store())], value=ast.Constant(value=False)),
            ] + check_stmts + [
                ast.Return(value=ast.Constant(value=0))
            ],
            decorator_list=[],
        )
        mod = ast.Module(body=[fn_def], type_ignores=[])
        ast.fix_missing_locations(mod)
        ns = {}
        exec(compile(mod, str(precommit_file), "exec"), ns)
        return ns["check_payload"]

    _extracted = _build_baseline_precommit_checker()

    def check_payload(expected=None, received=None, dut=None, **kwargs):
        test_name = kwargs.get("test_name", "regr_8bits_none")
        payload = expected if expected is not None else kwargs.get("payload")
        rec = received if received is not None else kwargs.get("captured_payloads")
        if dut is not None and not hasattr(dut, "_log"):
            dut = SimpleNamespace(_log=SimpleNamespace(info=lambda *a, **k: None, error=lambda *a, **k: None))
        return _extracted(payload, rec, dut, test_name)


CALLER_DIR = ROOT / "hw" / "sim" / "cocotb" / "tests" / "datalogger" / "uart"
_VERDICT_NAMES = {"match_index", "match_found"}


def _run_caller_verdict(file_name, func_name, **bindings):
    """Run the payload verdict of a cocotb caller exactly as its file has it.

    The statements of ``func_name`` from the first one that binds
    ``match_index`` or ``match_found`` to the end of the function are compiled
    from the cocotb test file itself and run with ``bindings`` (the captured
    lists, the dut and the config names). ``check_payload`` resolves to the
    shared helper. A caller that drops an argument or stops calling the helper
    therefore changes what this returns or raises.
    """
    import ast

    path = CALLER_DIR / file_name
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    func = next(
        n for n in tree.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == func_name
    )
    start = next(
        i for i, stmt in enumerate(func.body)
        if isinstance(stmt, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id in _VERDICT_NAMES for t in stmt.targets)
    )
    params = sorted(bindings)
    verdict = ast.FunctionDef(
        name="_caller_verdict",
        args=ast.arguments(
            posonlyargs=[],
            args=[ast.arg(arg=p) for p in params],
            kwonlyargs=[],
            kw_defaults=[],
            defaults=[],
        ),
        body=func.body[start:],
        decorator_list=[],
    )
    mod = ast.Module(body=[verdict], type_ignores=[])
    ast.fix_missing_locations(mod)
    ns = {"check_payload": check_payload}
    exec(compile(mod, str(path), "exec"), ns)
    return ns["_caller_verdict"](**bindings)


def _cocotb_dut(nbits, parity, cal_fail):
    """A dut with the three format registers and a no-op cocotb logger."""
    def _noop(*_a, **_k):
        return None

    return SimpleNamespace(
        _log=SimpleNamespace(info=_noop, error=_noop, warning=_noop),
        nbitsConf_r=SimpleNamespace(value=nbits),
        parityConf_r=SimpleNamespace(value=parity),
        calibrationFail_r=SimpleNamespace(value=cal_fail),
    )


def test_payload_check_mismatch_names_all_four_fields():
    """Feed check_payload a mismatching list and assert the message carries all four."""
    expected = [0x10, 0x20, 0x30, 0x40]
    received = [0x10, 0x99, 0x30, 0x40]

    dut_mock = SimpleNamespace(
        nbitsConf_r=SimpleNamespace(value=8),
        parityConf_r=SimpleNamespace(value=0),
        calibrationFail_r=SimpleNamespace(value=0),
    )

    with pytest.raises(AssertionError) as exc_info:
        check_payload(
            expected=expected,
            received=received,
            dut=dut_mock,
            test_name="regr_8bits_none",
        )

    msg = str(exc_info.value)

    # 1. First mismatching index (index 1: 0x99 != 0x20)
    assert "first mismatching index: 1" in msg, f"first mismatching index missing from assertion: {msg}"

    # 2. Expected byte list
    assert str(expected) in msg, f"expected list missing from assertion: {msg}"
    assert "expected" in msg.lower()

    # 3. Received byte list
    assert str(received) in msg, f"received list missing from assertion: {msg}"
    assert "received" in msg.lower()

    # 4. Detected format: nbitsConf_r, parityConf_r, calibrationFail_r
    assert "nbitsConf_r=8" in msg, f"nbitsConf_r missing from assertion: {msg}"
    assert "parityConf_r=0" in msg, f"parityConf_r missing from assertion: {msg}"
    assert "calibrationFail_r=0" in msg, f"calibrationFail_r missing from assertion: {msg}"

    # Secondary check: truncated received list with direct kwargs
    exp_trunc = [0xAA, 0xBB, 0xCC]
    rec_trunc = [0xAA, 0xBB]
    with pytest.raises(AssertionError) as exc_info2:
        check_payload(
            expected=exp_trunc,
            received=rec_trunc,
            nbitsConf_r=7,
            parityConf_r=1,
            calibrationFail_r=0,
            test_name="regr_7bits_even",
        )
    msg2 = str(exc_info2.value)
    assert str(exp_trunc) in msg2, f"expected list missing from assertion: {msg2}"
    assert str(rec_trunc) in msg2, f"received list missing from assertion: {msg2}"
    assert "first mismatching index: 2" in msg2, f"first mismatching index missing from assertion: {msg2}"
    assert "nbitsConf_r=7" in msg2, f"nbitsConf_r override missing from assertion: {msg2}"
    assert "parityConf_r=1" in msg2, f"parityConf_r override missing from assertion: {msg2}"
    assert "calibrationFail_r=0" in msg2, f"calibrationFail_r override missing from assertion: {msg2}"

    # Tertiary check: pass behaviour unchanged on match
    exp_match = [0x10, 0x20, 0x30]
    rec_match = [0xFF, 0xFE, 0x10, 0x20, 0x30, 0xAA]
    assert check_payload(expected=exp_match, received=rec_match) == 2


def test_truncated_payload_after_calibration_traffic_mismatch_index():
    """Verify Finding 1: truncated payload following calibration traffic reports correct index.

    For expected [16, 32, 48, 64, 80] and received [255, 16, 32, 48], the capture
    is shorter than the payload: one calibration byte, then the first three
    expected bytes. The capture ended early, so the first missing byte is at
    index 3.
    """
    expected = [16, 32, 48, 64, 80]
    received = [255, 16, 32, 48]

    dut_mock = SimpleNamespace(
        nbitsConf_r=SimpleNamespace(value=8),
        parityConf_r=SimpleNamespace(value=0),
        calibrationFail_r=SimpleNamespace(value=0),
    )
    with pytest.raises(AssertionError) as exc_info:
        check_payload(
            expected=expected,
            received=received,
            dut=dut_mock,
            test_name="regr_8bits_none",
        )
    msg = str(exc_info.value)
    # The message is checked first, so the checker under test (the original
    # inline one on the pre-fix tree) decides this test's verdict.
    assert "first mismatching index: 3" in msg
    assert str(expected) in msg
    assert str(received) in msg
    assert find_first_mismatch(expected, received) == 3


def test_full_capture_outranks_one_byte_suffix_mismatch_index():
    """A full-length alignment beats a one-byte truncated tail.

    For expected [16, 32, 48, 16] and received [17, 32, 48, 16] only byte 0
    differs. The trailing 16 must not be read as the start of a truncated
    payload, so the first mismatching index is 0. A capture that is exactly the
    payload still passes.
    """
    expected = [16, 32, 48, 16]
    received = [17, 32, 48, 16]

    dut_mock = SimpleNamespace(
        nbitsConf_r=SimpleNamespace(value=8),
        parityConf_r=SimpleNamespace(value=0),
        calibrationFail_r=SimpleNamespace(value=0),
    )
    with pytest.raises(AssertionError) as exc_info:
        check_payload(
            expected=expected,
            received=received,
            dut=dut_mock,
            test_name="regr_8bits_none",
        )
    msg = str(exc_info.value)
    assert "first mismatching index: 0" in msg
    assert str(expected) in msg
    assert str(received) in msg
    assert find_first_mismatch(expected, received) == 0

    # Pass behaviour unchanged: the exact payload matches at offset 0.
    assert check_payload(expected=expected, received=list(expected), dut=dut_mock) == 0


def test_full_capture_beats_matching_truncated_tail_in_both_callers():
    """A capture at least the payload length is judged on full-length alignments only.

    Expected [16, 32, ..., 128] against the full capture
    [17, 17, 48, 64, 17, 16, 32, 48]: the trailing [16, 32, 48] matches more
    bytes than any full-length alignment, but it is not the payload, so both
    callers report first mismatching index 0. The same holds for expected
    [16, 32, 48] against [255, 254, 253, 16, 32].
    """
    expected = [16, 32, 48, 64, 80, 96, 112, 128]
    received = [17, 17, 48, 64, 17, 16, 32, 48]

    with pytest.raises(AssertionError) as exc_info:
        _run_caller_verdict(
            "test_payload_verify.py",
            "run_payload_test",
            payload=expected,
            captured_payloads=received,
            dut=_cocotb_dut(nbits=8, parity=0, cal_fail=0),
            data_bits=8,
            parity="none",
        )
    msg = str(exc_info.value)
    assert "first mismatching index: 0" in msg
    assert "Payload verify failed for Config: 8 bits, none" in msg

    with pytest.raises(AssertionError) as exc_info:
        _run_caller_verdict(
            "test_uart_precommit.py",
            "run_regression_test",
            payload=expected,
            captured_payloads=received,
            dut=_cocotb_dut(nbits=8, parity=0, cal_fail=0),
            test_name="regr_8bits_none",
        )
    msg = str(exc_info.value)
    assert "first mismatching index: 0" in msg
    assert "Payload verification failed for regr_8bits_none" in msg
    assert find_first_mismatch(expected, received) == 0

    assert find_first_mismatch([16, 32, 48], [255, 254, 253, 16, 32]) == 0


# Every fixture in this file, plus the exact-payload and calibration-prefixed
# passing captures, with the verdict the merge-base inline checkers of
# test_payload_verify.py and test_uart_precommit.py gave (match offset, or None
# for a failure). The alignment rule may change only the reported index.
_MERGE_BASE_VERDICTS = [
    ([0x10, 0x20, 0x30, 0x40], [0x10, 0x99, 0x30, 0x40], None),
    ([0xAA, 0xBB, 0xCC], [0xAA, 0xBB], None),
    ([0x10, 0x20, 0x30], [0xFF, 0xFE, 0x10, 0x20, 0x30, 0xAA], 2),
    ([16, 32, 48, 64, 80], [255, 16, 32, 48], None),
    ([16, 32, 48], [255, 254, 253, 16, 32], None),
    ([16, 32, 48, 16], [17, 32, 48, 16], None),
    ([16, 32, 48, 16], [16, 32, 48, 16], 0),
    ([16, 32, 48, 64, 80, 96, 112, 128], [17, 17, 48, 64, 17, 16, 32, 48], None),
    ([0x10, 0x20, 0x30, 0x40], [0xFF, 0xFE, 0x10, 0x20, 0x30, 0x40, 0xAA], 2),
    ([0x15, 0x2A, 0x3F], [0x7F, 0x15, 0x99, 0x3F], None),
    ([0x15, 0x2A, 0x3F], [0x7F, 0x15, 0x2A, 0x3F], 1),
    ([0x15, 0x2A, 0x3F], [0x15, 0x2A, 0x3F], 0),
]


def _recording_dut():
    """A dut whose cocotb logger records every message, for the callers' own output."""
    lines = []

    def _record(msg, *_a, **_k):
        lines.append(str(msg))

    dut = SimpleNamespace(
        _log=SimpleNamespace(info=_record, error=_record, warning=_record),
        nbitsConf_r=SimpleNamespace(value=8),
        parityConf_r=SimpleNamespace(value=0),
        calibrationFail_r=SimpleNamespace(value=0),
    )
    return dut, lines


def test_pass_fail_verdicts_match_merge_base_checkers():
    """Pass/fail is unchanged: every capture passes or fails as it did at merge-base.

    Runs both callers' own verdict code for each fixture in _MERGE_BASE_VERDICTS,
    which includes an exact payload (passes at 0) and payloads preceded by
    calibration traffic (pass at 2 and at 1). The match offset is compared
    through test_payload_verify.py's own pass log line, which names it both at
    merge-base and now; test_uart_precommit.py's merge-base pass line names no
    offset, so only its verdict is compared.
    """
    for expected, received, old_match in _MERGE_BASE_VERDICTS:
        old_verdict = "pass" if old_match is not None else "fail"

        dut, lines = _recording_dut()
        try:
            _run_caller_verdict(
                "test_payload_verify.py",
                "run_payload_test",
                payload=expected,
                captured_payloads=received,
                dut=dut,
                data_bits=8,
                parity="none",
            )
            verdict = "pass"
        except AssertionError:
            verdict = "fail"
        assert verdict == old_verdict, (
            f"test_payload_verify.py verdict changed for {expected} vs {received}: "
            f"merge-base {old_verdict}, now {verdict}"
        )
        if old_match is not None:
            found = f"Payload found at index {old_match}"
            assert any(found in line for line in lines), (
                f"test_payload_verify.py match offset changed for {expected} vs "
                f"{received}: merge-base {old_match}, log {lines}"
            )

        dut, _lines = _recording_dut()
        try:
            _run_caller_verdict(
                "test_uart_precommit.py",
                "run_regression_test",
                payload=expected,
                captured_payloads=received,
                dut=dut,
                test_name="regr_8bits_none",
            )
            verdict = "pass"
        except AssertionError:
            verdict = "fail"
        assert verdict == old_verdict, (
            f"test_uart_precommit.py verdict changed for {expected} vs {received}: "
            f"merge-base {old_verdict}, now {verdict}"
        )


def test_payload_verify_assertion_names_all_four_fields():
    """test_payload_verify.py's own verdict code names all four fields with its prefix.

    Runs the verdict statements of ``run_payload_test`` from
    hw/sim/cocotb/tests/datalogger/uart/test_payload_verify.py, so the caller's
    arguments (prefix, test name, dut) are the ones under test.
    """
    expected = [0x10, 0x20, 0x30, 0x40]
    received = [0x10, 0x99, 0x30, 0x40]
    dut_mock = _cocotb_dut(nbits=8, parity=0, cal_fail=0)
    with pytest.raises(AssertionError) as exc_info:
        _run_caller_verdict(
            "test_payload_verify.py",
            "run_payload_test",
            payload=expected,
            captured_payloads=received,
            dut=dut_mock,
            data_bits=8,
            parity="none",
        )
    msg = str(exc_info.value)
    assert "Payload verify failed for Config: 8 bits, none" in msg
    assert "first mismatching index: 1" in msg
    assert str(expected) in msg
    assert str(received) in msg
    assert "nbitsConf_r=8" in msg
    assert "parityConf_r=0" in msg
    assert "calibrationFail_r=0" in msg

    # Pass behaviour unchanged: a capture that holds the payload passes quietly.
    assert _run_caller_verdict(
        "test_payload_verify.py",
        "run_payload_test",
        payload=expected,
        captured_payloads=[0xFF, 0xFE] + expected + [0xAA],
        dut=dut_mock,
        data_bits=8,
        parity="none",
    ) is None


def test_uart_precommit_assertion_names_all_four_fields():
    """test_uart_precommit.py's own verdict code names all four fields with its prefix.

    Runs the verdict statements of ``run_regression_test`` from
    hw/sim/cocotb/tests/datalogger/uart/test_uart_precommit.py, so the
    caller's arguments (prefix, test name, dut) are the ones under test.
    """
    # A mid-payload corruption (0x2A received as 0x99), not a truncated tail,
    # so this test depends on the caller and not on the partial-suffix search
    # that test_truncated_payload_after_calibration_traffic_mismatch_index guards.
    expected = [0x15, 0x2A, 0x3F]
    received = [0x7F, 0x15, 0x99, 0x3F]
    dut_mock = _cocotb_dut(nbits=7, parity=1, cal_fail=0)
    with pytest.raises(AssertionError) as exc_info:
        _run_caller_verdict(
            "test_uart_precommit.py",
            "run_regression_test",
            payload=expected,
            captured_payloads=received,
            dut=dut_mock,
            test_name="regr_7bits_even",
        )
    msg = str(exc_info.value)
    assert "Payload verification failed for regr_7bits_even" in msg
    assert "first mismatching index: 1" in msg
    assert str(expected) in msg
    assert str(received) in msg
    assert "nbitsConf_r=7" in msg
    assert "parityConf_r=1" in msg
    assert "calibrationFail_r=0" in msg

    # Pass behaviour unchanged: a capture that holds the payload passes quietly.
    assert _run_caller_verdict(
        "test_uart_precommit.py",
        "run_regression_test",
        payload=expected,
        captured_payloads=[0x7F] + expected,
        dut=dut_mock,
        test_name="regr_7bits_even",
    ) is None
