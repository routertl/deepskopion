# rr unknown-llm (AI-generated)
"""The PolarFire guide builds a card image whose boot script carries the static address.

On a link without DHCP the PolarFire card has no address unless one is given. The guide's steps 6-8 compose the kernel
command line with ``tools/check_bench_ip.py --target pfsoc --print-bootargs`` (the target's bootargs, plus ``ds_ip=``
from ``bench.resources.pfsoc_address`` of ``runtimes/hw.local.yml``) and pass it to ``rr linux sdcard --bootargs``.
On PolarFire the boot script sets the kernel command line before ``booti``, so the address must be in the boot script
of the card image. ``rr linux sdcard`` rebuilds that boot script itself: without ``--bootargs`` it takes
``linux.bootargs`` and drops an address an earlier ``rr linux bootscr --bootargs`` wrote (measured 2026-12-20 on a
clean machine: the image's boot partition held no ``ds_ip=``).

This module fails when:
  * the guide's ``rr linux sdcard`` no longer carries ``--bootargs "$BOOTARGS"``, or runs before ``rr linux build``,
    or the build-to-write chain is not joined with ``&&``;
  * the guide's command text, run against a recording ``rr``, does not hand the composed command line to
    ``rr linux sdcard`` as one argument, or hands an empty one when there is no address;
  * the guide stops naming the card-image host packages mtools and fdisk;
  * the composition stops adding ``ds_ip=`` from a descriptor that sets the address, or adds one from a descriptor
    that does not.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GUIDE = ROOT / "docs" / "getting_started" / "polarfire_soc_discovery.md"
CHECKER = ROOT / "tools" / "check_bench_ip.py"
TEMPLATE = ROOT / "runtimes" / "hw.example.yml"
SDCARD_WITH_BOOTARGS = r'\brr linux sdcard \$\{BOOTARGS:\+--bootargs "\$BOOTARGS"\}'
# The block as first written: the boot script rewritten by a separate step, then lost by `rr linux sdcard`.
TWO_STEP_BLOCK = """# 6-8. Build.
BOOTARGS="$(python3 tools/check_bench_ip.py --target pfsoc --print-bootargs 2>/dev/null)"
rr linux tools install &&
  sw/linux/pfsoc/build_python_overlay.sh &&
  rr linux build &&
  { [ -z "$BOOTARGS" ] || rr linux bootscr --refresh --bootargs "$BOOTARGS"; } &&
  rr linux sdcard &&
  rr linux flash-sd --image --device "$CARD"
"""


def _steps_6_to_8(text: str) -> str:
    m = re.search(r"^# 6-8\..*?(?=^# 9\.)", text, re.DOTALL | re.MULTILINE)
    assert m is not None, f"{GUIDE.name}: no steps 6-8 block"
    return m.group(0)


def _commands(block: str) -> list[str]:
    return [line.strip() for line in block.splitlines() if line.strip() and not line.lstrip().startswith("#")]


def _order_problems(block: str) -> list[str]:
    cmds = _commands(block)
    text = "\n".join(cmds)
    problems = []
    if not re.search(r'^BOOTARGS="\$\(python3 tools/check_bench_ip\.py --target pfsoc --print-bootargs\b', text, re.M):
        problems.append("BOOTARGS is not composed with check_bench_ip.py --target pfsoc --print-bootargs")

    def first(pattern: str) -> int:
        for i, c in enumerate(cmds):
            if re.search(pattern, c):
                return i
        return -1

    build, sdcard, flash = first(r"\brr linux build\b"), first(r"\brr linux sdcard\b"), first(r"\brr linux flash-sd\b")
    if sdcard >= 0 and not re.search(SDCARD_WITH_BOOTARGS, cmds[sdcard]):
        problems.append('`rr linux sdcard` does not carry --bootargs "$BOOTARGS", so the image loses the address')
    if not (0 <= build < sdcard < flash):
        problems.append(f"order build {build} < sdcard {sdcard} < flash-sd {flash} does not hold")
    chain = cmds[build:flash + 1] if 0 <= build < flash else []
    if any(not c.endswith("&&") for c in chain[:-1]):
        problems.append("the build-to-write chain is not joined with &&, so a failed step would not stop the write")
    return problems


def _run_block(tmp_path: Path, printed: str) -> list[list[str]]:
    """The guide's command text from BOOTARGS= to the flash, run with a checker that prints *printed* and an rr that
    records each call's arguments one per line; returns the argument lists of the calls."""
    lines = _steps_6_to_8(GUIDE.read_text(encoding="utf-8")).splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith("BOOTARGS="))
    end = next(i for i, ln in enumerate(lines) if "rr linux flash-sd" in ln)
    script = 'CARD=/dev/sdX\n' + "\n".join(lines[start:end + 1]) + "\n"
    log = tmp_path / "calls.log"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    rr = bin_dir / "rr"
    rr.write_text(f'#!/bin/sh\n{{ for a in "$@"; do printf "%s\\n" "$a"; done; echo "--"; }} >> "{log}"\n',
                  encoding="utf-8")
    rr.chmod(0o755)
    overlay = tmp_path / "sw" / "linux" / "pfsoc" / "build_python_overlay.sh"
    overlay.parent.mkdir(parents=True)
    overlay.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    overlay.chmod(0o755)
    checker = tmp_path / "tools" / "check_bench_ip.py"
    checker.parent.mkdir()
    checker.write_text(f"print({printed!r}, end='')\n", encoding="utf-8")
    env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    r = subprocess.run(["bash", "-c", script], cwd=tmp_path, env=env, capture_output=True, text=True, check=False,
                       timeout=60)
    assert r.returncode == 0, r.stderr
    calls, cur = [], []
    for line in log.read_text(encoding="utf-8").splitlines():
        if line == "--":
            calls.append(cur)
            cur = []
        else:
            cur.append(line)
    return calls


def _bootargs(tmp_path: Path, addr: str | None) -> subprocess.CompletedProcess[str]:
    """The checker on a copy of the template; with ``addr``, addr and prefix are set as the guide says."""
    text = TEMPLATE.read_text(encoding="utf-8")
    if addr is not None:
        block = re.search(r"    pfsoc_address:.*?(?=\n    \w+:|\n  \w+:)", text, re.DOTALL)
        assert block is not None and "addr: <pfsoc-static-ip>" in block.group(0)
        filled = block.group(0).replace("addr: <pfsoc-static-ip>", f"addr: {addr}")
        filled = re.sub(r"prefix: <network-prefix-length>[^\n]*", "prefix: 24", filled)
        text = text.replace(block.group(0), filled)
    hw = tmp_path / "hw.local.yml"
    hw.write_text(text, encoding="utf-8")
    return subprocess.run([sys.executable, str(CHECKER), "--target", "pfsoc", "--hw", str(hw), "--print-bootargs"],
                          cwd=ROOT, capture_output=True, text=True, timeout=120, check=False)


def test_the_guide_passes_the_composed_command_line_to_sdcard():
    assert _order_problems(_steps_6_to_8(GUIDE.read_text(encoding="utf-8"))) == []


def test_the_check_finds_the_two_step_block_that_loses_the_address():
    assert any("does not carry --bootargs" in p for p in _order_problems(TWO_STEP_BLOCK))


def test_the_check_finds_sdcard_without_bootargs():
    block = _steps_6_to_8(GUIDE.read_text(encoding="utf-8"))
    bare = block.replace('${BOOTARGS:+--bootargs "$BOOTARGS"}', "")
    assert bare != block
    assert any("does not carry --bootargs" in p for p in _order_problems(bare))


def test_the_check_finds_sdcard_before_the_build():
    lines = _steps_6_to_8(GUIDE.read_text(encoding="utf-8")).splitlines()
    i = next(n for n, line in enumerate(lines) if "rr linux sdcard" in line and not line.lstrip().startswith("#"))
    j = next(n for n, line in enumerate(lines) if "rr linux build" in line and not line.lstrip().startswith("#"))
    lines[i], lines[j] = lines[j], lines[i]
    assert any("does not hold" in p for p in _order_problems("\n".join(lines)))


def test_sdcard_receives_the_command_line_as_one_argument(tmp_path):
    args = "console=ttyS0,115200 earlycon root=/dev/mmcblk0p3 rootwait rw ds_ip=192.0.2.6/24"
    sdcard = [c for c in _run_block(tmp_path, args) if c[:2] == ["linux", "sdcard"]]
    assert sdcard == [["linux", "sdcard", "--bootargs", args]], sdcard


def test_without_an_address_sdcard_gets_no_bootargs(tmp_path):
    calls = _run_block(tmp_path, "")
    assert ["linux", "sdcard"] in calls, calls
    assert not any("--bootargs" in c for c in calls), calls


def test_the_guide_names_the_card_image_host_packages():
    text = GUIDE.read_text(encoding="utf-8")
    assert re.search(r"\bmtools\b", _steps_6_to_8(text)) and re.search(r"\bfdisk\b", _steps_6_to_8(text))
    assert "sudo apt-get install -y mtools fdisk" in text


def test_a_descriptor_with_the_address_adds_ds_ip(tmp_path):
    out = _bootargs(tmp_path, "192.0.2.6")
    assert out.returncode == 0, out.stderr
    args = out.stdout.strip()
    assert args.split()[-1] == "ds_ip=192.0.2.6/24", args
    assert args.startswith("console=ttyS0,115200 "), args


def test_a_descriptor_without_the_address_adds_no_ds_ip(tmp_path):
    # The unedited template is refused or composes no address; either way the guide writes no ds_ip.
    out = _bootargs(tmp_path, None)
    assert "ds_ip=" not in out.stdout, out.stdout
