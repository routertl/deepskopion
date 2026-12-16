# rr unknown-llm (AI-generated)
"""DS-P3.463: the lwh2f decode guard reads the DECERR selector from EACH of the demux's two paths.

``tools/de25_linux_image.py`` derives the decoded windows from axil_demux3.vhd: the write path
(``awaddr_r(H downto L) = "11"``) and the read path (``s_araddr_i(H downto L) = "11"``). The two
alternatives sit in one regex, so a rename that only the read-path alternative misses (the port
``s_araddr_i`` became upper case) leaves the guard green while it silently reads one path only.
Each test hides one path's comparison and requires the guard to still derive the real windows from
the other; the control hides both and requires the guard to refuse.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import re
import shutil

import pytest

ROOT = Path(os.environ.get("DE25_TEST_ROOT", Path(__file__).resolve().parents[2])).resolve()
# Hard-coded from the design as shipped: CSR 0x20000000, CAN0 0x20010000, CAN1 0x20020000, 64 KiB each.
EXPECTED = [(0x20000000, 0x10000), (0x20010000, 0x10000), (0x20020000, 0x10000)]


def _tool():
    spec = importlib.util.spec_from_file_location("de25_linux_image_under_test", ROOT / "tools/de25_linux_image.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _copy_rtl(tmp_path, mod):
    for rel in (mod.LWH2F_DEMUX_RTL, mod.LWH2F_TOP_RTL):
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, dst)
    return tmp_path / mod.LWH2F_DEMUX_RTL


def _hide(path: Path, pattern: str) -> int:
    text = path.read_text(encoding="utf-8")
    new, n = re.subn(pattern, lambda m: m.group(0).replace('= "', "= not \""), text, flags=re.I)
    path.write_text(new, encoding="utf-8")
    return n


WRITE_CMP = r'awaddr_r\(\d+ downto \d+\)\s*=\s*"[01]+"'
READ_CMP = r's_araddr_i\(\d+ downto \d+\)\s*=\s*"[01]+"'


def test_windows_derive_from_the_unmodified_design(tmp_path):
    mod = _tool()
    _copy_rtl(tmp_path, mod)
    assert mod._rtl_lwh2f_decoded_windows(tmp_path) == EXPECTED


def test_windows_derive_from_the_read_path_alone(tmp_path):
    mod = _tool()
    demux = _copy_rtl(tmp_path, mod)
    assert _hide(demux, WRITE_CMP) >= 1, "the write-path comparison was not found to hide"
    assert mod._rtl_lwh2f_decoded_windows(tmp_path) == EXPECTED


def test_windows_derive_from_the_write_path_alone(tmp_path):
    mod = _tool()
    demux = _copy_rtl(tmp_path, mod)
    assert _hide(demux, READ_CMP) >= 1, "the read-path comparison was not found to hide"
    assert mod._rtl_lwh2f_decoded_windows(tmp_path) == EXPECTED


def test_guard_refuses_when_neither_path_compares_a_selector(tmp_path):
    mod = _tool()
    demux = _copy_rtl(tmp_path, mod)
    assert _hide(demux, WRITE_CMP) >= 1 and _hide(demux, READ_CMP) >= 1
    with pytest.raises(RuntimeError, match="no DECERR selector comparison found"):
        mod._rtl_lwh2f_decoded_windows(tmp_path)
