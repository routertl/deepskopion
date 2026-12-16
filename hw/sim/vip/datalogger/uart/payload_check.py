# rr unknown-llm (AI-generated)
"""UART datalogger payload verification and mismatch diagnostics.

DS-P3.228: UART payload-check tests must name in the assertion message:
1. Expected byte list
2. Received byte list
3. First mismatching index
4. Detected format (nbitsConf_r, parityConf_r, calibrationFail_r)
"""
from __future__ import annotations

from typing import Any, List, Optional


def find_first_mismatch(expected: List[int], received: List[int]) -> int:
    """Find the first mismatching index within expected.

    If expected is found as a contiguous subsequence in received, returns -1.
    Otherwise expected is aligned against candidate offsets of received and the
    offset with the most matched positions wins (the earliest on a tie).
    Returns the first mismatching index within that alignment, or the overlap
    length when a truncated overlap matches completely (the capture ended
    before the rest of the payload arrived).

    Examples, each pinned by a desk test in
    tools/tests/test_uart_payload_check_ds_p3_228.py:

    - [16, 32, 48, 16] vs [17, 32, 48, 16] -> 0 (full capture)
    - [16, 32, 48] vs [255, 254, 253, 16, 32] -> 0 (full capture)
    - [16, 32, ..., 128] vs [17, 17, 48, 64, 17, 16, 32, 48] -> 0 (full capture)
    - [16, 32, 48, 64, 80] vs [255, 16, 32, 48] -> 3 (short capture)
    """
    if not expected:
        return 0
    if not received:
        return 0

    exp_len = len(expected)
    rec_len = len(received)

    best_offset = 0
    best_window = 0
    best_matches = -1
    # Rule: a capture at least the payload length scores only full-length alignments; truncated alignments only when it is shorter.
    last_offset = rec_len - exp_len if rec_len >= exp_len else rec_len - 1

    for offset in range(last_offset + 1):
        window_len = min(exp_len, rec_len - offset)
        matches = sum(1 for j in range(window_len) if received[offset + j] == expected[j])
        if matches == exp_len:
            return -1  # exact subsequence match found
        if matches > best_matches:
            best_matches = matches
            best_offset = offset
            best_window = window_len

    for j in range(best_window):
        if received[best_offset + j] != expected[j]:
            return j
    return best_window


def _read_format_signal(dut: Any, name: str, override: Any) -> Any:
    if override is not None:
        return override
    if dut is not None and hasattr(dut, name):
        sig = getattr(dut, name)
        val = getattr(sig, "value", sig)
        try:
            return int(val)
        except (ValueError, TypeError):
            return str(val)
    return None


def check_payload(
    expected: Optional[List[int]] = None,
    received: Optional[List[int]] = None,
    dut: Any = None,
    *,
    payload: Optional[List[int]] = None,
    captured_payloads: Optional[List[int]] = None,
    nbitsConf_r: Any = None,
    parityConf_r: Any = None,
    calibrationFail_r: Any = None,
    test_name: str = "",
    prefix: str = "Payload verification failed",
) -> int:
    """Verify that expected payload is present in received payload bytes.

    If expected is not found as a contiguous subsequence in received, asserts
    False naming in the assertion message:
    - expected byte list
    - received byte list
    - first mismatching index
    - detected format (nbitsConf_r, parityConf_r, calibrationFail_r)

    Returns the match offset (>= 0) when verified.
    """
    exp = expected if expected is not None else payload
    rec = received if received is not None else captured_payloads

    if exp is None:
        raise ValueError("expected (or payload) must be provided")
    if rec is None:
        rec = []

    # Check for exact subsequence match
    seq_len = len(exp)
    match_index = -1
    if len(rec) >= seq_len:
        for i in range(len(rec) - seq_len + 1):
            if rec[i : i + seq_len] == exp:
                match_index = i
                break

    if match_index >= 0:
        return match_index

    # Mismatch detected: compute diagnostics
    first_mismatch_idx = find_first_mismatch(exp, rec)

    nbits = _read_format_signal(dut, "nbitsConf_r", nbitsConf_r)
    parity = _read_format_signal(dut, "parityConf_r", parityConf_r)
    cal_fail = _read_format_signal(dut, "calibrationFail_r", calibrationFail_r)

    name_str = f" for {test_name}" if test_name else ""
    msg = (
        f"{prefix}{name_str}: "
        f"expected: {exp}, received: {rec}, "
        f"first mismatching index: {first_mismatch_idx}, "
        f"detected format: (nbitsConf_r={nbits}, parityConf_r={parity}, calibrationFail_r={cal_fail})"
    )

    if dut is not None and hasattr(dut, "_log"):
        dut._log.error(f"✗ {test_name or 'Payload check'} FAILED: Expected: {exp}")
        tail = rec[-16:] if len(rec) > 16 else rec
        dut._log.info(f"  Captured Tail: {tail}")
        dut._log.info(f"  First mismatching index: {first_mismatch_idx}")
        dut._log.info(
            f"  Detected format: nbitsConf_r={nbits}, parityConf_r={parity}, calibrationFail_r={cal_fail}"
        )

    assert False, msg


verify_payload = check_payload
