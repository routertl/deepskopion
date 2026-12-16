#!/usr/bin/env python3
# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: MPL-2.0
"""EXPERIMENTAL: pin generated build-identity packages equal between two builds (DS-P3.445).

Two pfsoc builds of different commits differ in generated packages (``rom_info_pkg.vhd``,
``rr_rea_build_id_pkg.vhd``) as well as in the change under test, so a utilisation delta cannot be attributed
to the change alone. This hook makes those files identical between a base and an after build. It is wired only
into the internal attribution target ``bench/targets/pfsoc_datalogger_pin.yml``; no shipped target runs it.

Control file ``.routertl_cache/pin_generated.json``, written by ``arm`` and removed by ``disarm``::

    {"mode": "record" | "apply", "store": "<abs dir>", "head": "<sha of this tree's HEAD>",
     "expires": <epoch seconds, finite>, "store_digest": "<sha256 of K-meta.json, apply only>"}

Rules (each failure exits 2 with a message; none builds quietly):
* Pin lifecycle. The marker (``deepskopion.pin_state.json``) carries the phase; the receipt and a tombstone sit
  beside it in the bitstream directory.

  | State | Files | finish | abandon | check (implementation entry) |
  |---|---|---|---|---|
  | idle, armed | none | nothing to finish | nothing | unpinned: passes |
  | pre_build done (synthesis running or failed) | marker | refused | clears, tombstone | refused |
  | synthesis done | marker, receipt | refused | clears, tombstone | passes, marker becomes impl_started |
  | implementation running, failed or unknown | marker impl_started, receipt | refused (job not terminal success) | clears, tombstone | passes again |
  | implementation succeeded | as above; the queue reports the recorded implementation job done (exit 0, stage impl, this tree) | clears, tombstone | clears, tombstone | passes |
  | finished or abandoned | tombstone | nothing to finish | rewrites tombstone | refused until a fresh unpinned synthesis |
  | orphan receipt | receipt only | refused | clears, tombstone | refused |

  Later stages and later builds refuse while a marker exists and the control file is gone, so disarming between
  stages fails the build. The tombstone keeps a standalone implementation from reading the pinned netlist after
  finish; only a successful fresh unpinned synthesis (post_synthesis) removes it, and a pinned synthesis replaces it
  with its own receipt. Job success is read from ``rr queue status <job> --json``: id, state done, stage impl, exit code 0 and the job's
  cwd equal to this tree (``RR_BIN`` overrides ``rr``). The tombstone is lifted only by the post_synthesis of a
  build that began unpinned (an unpinned pre_build leaves ``deepskopion.unpinned_build.json``). post_synthesis
  of a pinned build must come from the arm instance (``arm_id``) and the job whose pre_build wrote the marker, and
  ``--abandon`` never queries the queue. The unpinned marker also carries its job id and only that job's
  post_synthesis lifts the tombstone; implementation refuses between a new pre_build and its own post_synthesis
  (marker phase) and refuses a receipt of another arm or synthesis job; post_synthesis, the implementation check, finish and abandon take one
  lock (``.routertl_cache/pin_generated.lock``), so they cannot interleave; finish validates
  before it removes the control file, so a refusal leaves a running pinned job able to complete.
* One pinned build per tree: a pre_build (pinned or unpinned) or an ``arm`` that finds another job on this tree
  queued or running (the ``rr queue status --json`` listing, independent of any pin marker) refuses with exit code 3 and names the job; it
  never waits or guesses. Overlapping jobs are therefore unreachable, not handled.
* HEAD binding and expiry are checked at every stage the hook runs (pre_build, pre_implementation,
  post_synthesis), so an other-HEAD, expired or disarmed pin refuses a standalone or queued ``rr impl`` instead of
  letting it consume a pinned netlist. ``arm`` refuses non-finite or non-positive ``--hours`` (default 6).
* ``record`` publishes a complete snapshot (every file, a sha256 per file, the file list, the recording HEAD) by one
  directory rename and refuses an existing store; ``apply`` refuses unless the store's meta digest equals
  ``store_digest`` from the control file, the file list equals the hook's files, and every recorded file verifies.
* Files with volatile lines in tools/generated_sources.yml (rom_info_pkg.vhd) are pinned line by line: only those
  lines take the recorded value; any other differing line (for instance C_REGBANK_WORDS) refuses. Other listed
  files are pinned whole.
* Every stage reruns the generators before this hook; the hook runs last in pre_build and re-applies the same pin,
  so the sources, the REA build-id sidecar and the job's rom_info stage stamp agree. A banner goes to stdout and
  stderr on each application. ``--receipt <json>`` (post_synthesis, so only after synthesis succeeded) writes a
  hook receipt with the job id, the pinned and live commits and a sha256 of each pinned file. Microchip has no
  USR_ACCESS readback, so the receipt is the only record; nothing here confirms a bitstream. ``--check`` takes the
  receipt path: a receipt without a control file (disarmed after synthesis) refuses the implementation.

Usage: pin_generated.py --guard --state <marker>   (first pre_build hook: overlap refusal before any generator)
       pin_generated.py arm record|apply <store> [--hours N]   |   pin_generated.py disarm [--finish | --abandon]
       pin_generated.py [--check <receipt json> | --receipt <json>] <file> [<file> ...]   (hook form; paths relative to the root)
No control file in the hook form: one line is printed and the target builds as before (``--check``/``--receipt``
too). A control file that is present but invalid always refuses.
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CONTROL = ROOT / ".routertl_cache" / "pin_generated.json"
LOCK = ROOT / ".routertl_cache" / "pin_generated.lock"
MANIFEST = ROOT / "tools" / "generated_sources.yml"
MODES = ("record", "apply")
META = "K-meta.json"
DEFAULT_HOURS = 6.0


OVERLAP_EXIT = 3


class Refuse(Exception):
    """A pin rule failed; the message is printed and the hook exits with ``code`` (2, or 3 for an overlap)."""

    def __init__(self, message: str, code: int = 2) -> None:
        super().__init__(message)
        self.code = code


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _head() -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}  # never another repository's HEAD
    out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, errors="replace",
                         capture_output=True, check=False, env=env)
    head = out.stdout.strip()
    if out.returncode != 0 or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", head):
        raise Refuse(f"cannot read the tree HEAD (git exit {out.returncode}, output {head!r}): a pin cannot be bound "
                     f"to an unknown commit")
    return head


def _volatile_patterns(rel: str) -> list[re.Pattern]:
    manifest = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))
    rules = (manifest.get("volatile_lines") or {}).get(rel) or []
    return [re.compile(rule["pattern"]) for rule in rules]


CONSTANT = re.compile(r'^(\s*constant (C_GIT_HASH|C_BUILD_DATE|C_SYSTEM_VERSION)\s*:[^;=]*:=\s*x")([0-9a-fA-F]{8})(";\s*(?:--.*)?)$')


def _same_constant(rec_line: str, cur_line: str) -> bool:
    """One declaration per line, equal but for its hex literal; C_SYSTEM_VERSION keeps major and minor (the patch
    byte is the git commit count and the last byte the dirty bit, both vary)."""
    rec, cur = CONSTANT.match(rec_line), CONSTANT.match(cur_line)
    if rec is None or cur is None or rec.group(1) != cur.group(1) or rec.group(4) != cur.group(4):
        return False
    keep = 4 if rec.group(2) == "C_SYSTEM_VERSION" else 0
    return rec.group(3)[:keep].lower() == cur.group(3)[:keep].lower()


def _merge_volatile(rel: str, recorded: str, current: str, patterns: list[re.Pattern]) -> str:
    """The current file with every volatile line taken from the recorded one; refuse any other difference."""
    rec, cur = recorded.split("\n"), current.split("\n")
    if len(rec) != len(cur):
        raise Refuse(f"{rel}: recorded has {len(rec)} lines, current {len(cur)}")
    merged = []
    for number, (rec_line, cur_line) in enumerate(zip(rec, cur), 1):
        volatile = any(p.match(cur_line) and p.match(rec_line) for p in patterns)
        if volatile and re.search(r"C_GIT_HASH|C_BUILD_DATE|C_SYSTEM_VERSION", cur_line) \
                and not _same_constant(rec_line, cur_line):
            raise Refuse(f"refusing to pin: {rel}:{number} is not the same single constant declaration apart from its "
                         f"hex literal (C_SYSTEM_VERSION: major and minor included): {cur_line.strip()!r} vs recorded "
                         f"{rec_line.strip()!r}")
        if rec_line == cur_line or volatile:
            merged.append(rec_line)
        else:
            raise Refuse(f"refusing to pin: {rel}:{number} differs outside the volatile lines: "
                         f"{cur_line.strip()!r} vs recorded {rec_line.strip()!r}")
    return "\n".join(merged)


def _finite_positive(value: float, what: str) -> float:
    if not math.isfinite(value) or value <= 0:
        raise Refuse(f"{what} must be a finite number above zero, got {value!r}")
    return value


def _arm(argv: list[str]) -> None:
    if len(argv) < 2 or argv[0] not in MODES:
        raise Refuse("usage: arm record <store> [--hours N] | arm apply <store> --expect-digest <sha256 of K-meta.json> [--hours N]")
    mode, store = argv[0], Path(argv[1]).resolve()
    _refuse_overlap(None)
    for marker in (ROOT / "build").glob(f"*/bitstream/{STATE}"):
        _refuse_overlap(marker)
    try:
        hours = float(argv[argv.index("--hours") + 1]) if "--hours" in argv else DEFAULT_HOURS
    except (ValueError, IndexError) as err:
        raise Refuse(f"--hours needs a number: {err!r}") from err
    hours = _finite_positive(hours, "--hours")
    conf = {"mode": mode, "store": str(store), "head": _head(), "expires": time.time() + hours * 3600,
            "arm_id": uuid.uuid4().hex}
    if mode == "apply":
        if not (store / META).is_file():
            raise Refuse(f"no recorded snapshot at {store}")
        conf["store_digest"] = _sha(store / META)
        want = argv[argv.index("--expect-digest") + 1] if "--expect-digest" in argv[:-1] else ""
        if not want:
            raise Refuse("arm apply needs --expect-digest <store_digest of the archived base receipt>: the store "
                         "present at arm time is not trusted on its own")
        if conf["store_digest"] != want:
            raise Refuse(f"the store at {store} has digest {conf['store_digest']}, the archived base receipt names "
                         f"{want}: a different snapshot replaced the recorded one")
    elif store.exists():
        raise Refuse(f"record refuses an existing store {store}: choose a new directory")
    CONTROL.parent.mkdir(parents=True, exist_ok=True)
    CONTROL.write_text(json.dumps(conf), encoding="utf-8")
    print(f"pin_generated: armed {mode} for {hours:g} h at {conf['head']}")


def _load_control() -> dict | None:
    """None when no control file exists; the validated control otherwise (HEAD, expiry, shape)."""
    try:
        kind = CONTROL.lstat()
    except FileNotFoundError:
        return None  # only a confirmed missing entry is "no control file"
    except OSError as err:  # inspection denied or failed: not a confirmed absence
        raise Refuse(f"cannot inspect {CONTROL}: {err!r}: refusing to treat the build as unpinned") from err
    try:
        regular = CONTROL.is_file()
    except OSError as err:  # following a link failed
        raise Refuse(f"cannot inspect {CONTROL}: {err!r}: refusing to treat the build as unpinned") from err
    if not regular:  # a directory or a dangling link
        raise Refuse(f"{CONTROL} exists but is not a readable regular file (directory or dangling link; mode "
                     f"{kind.st_mode:o}): refusing to treat the build as unpinned; remove the dangling link or the "
                     f"directory by hand (disarm cannot unlink a directory)")
    try:
        conf = json.loads(CONTROL.read_text(encoding="utf-8"))
        conf = {"mode": conf["mode"], "store": Path(conf["store"]), "head": conf["head"],
                "expires": float(conf["expires"]), "store_digest": conf.get("store_digest"),
                "arm_id": conf.get("arm_id", "")}
    except (ValueError, KeyError, TypeError, OSError) as err:  # OSError: a regular file that cannot be read
        raise Refuse(f"unreadable {CONTROL.name}: {err!r}") from err
    if conf["mode"] not in MODES:
        raise Refuse(f"mode {conf['mode']!r} must be one of {MODES}")
    if not math.isfinite(conf["expires"]):
        raise Refuse(f"{CONTROL.name} has a non-finite expiry")
    live = _head()
    if conf["head"] != live:
        raise Refuse(f"{CONTROL.name} names head {conf['head']!r} but this tree is at {live!r}: stale control file, "
                     f"refusing to pin (delete it or arm one for this tree)")
    if time.time() > conf["expires"]:
        raise Refuse(f"{CONTROL.name} expired: it pins build identity and must not outlive its experiment; "
                     f"run 'pin_generated.py disarm' or arm it again")
    return conf


def _record(conf: dict, files: list[str]) -> None:
    store = conf["store"]
    if store.exists():
        try:
            same = json.loads((store / META).read_text(encoding="utf-8"))["head"] == conf["head"]
        except (OSError, ValueError, KeyError):
            same = False
        if not same:
            raise Refuse(f"record refuses an existing store {store} that is not a snapshot of this HEAD")
        print(f"pin_generated: {store} already holds the snapshot of this HEAD, re-applying it")
        _apply({**conf, "store_digest": _sha(store / META)}, files)
        return
    tmp = store.parent / f".{store.name}.tmp-{os.getpid()}"
    tmp.mkdir(parents=True)
    try:
        digests = {}
        for name in files:
            src = ROOT / name
            if not src.is_file():
                raise Refuse(f"cannot record missing {name}")
            shutil.copyfile(src, tmp / f"K-{Path(name).name}")
            digests[name] = _sha(src)
        (tmp / META).write_text(json.dumps({"head": conf["head"], "files": files, "sha256": digests}, indent=1),
                                encoding="utf-8")
        tmp.rename(store)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    print(f"pin_generated: recorded {len(files)} files and their digests -> {store}")


def _verified_meta(conf: dict, files: list[str]) -> dict:
    store = conf["store"]
    meta_path = store / META
    if not meta_path.is_file():
        raise Refuse(f"no usable {META} in the store {store}")
    if _sha(meta_path) != conf["store_digest"]:
        raise Refuse(f"{META} digest differs from the armed store_digest: the store was replaced after arming")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if sorted(meta["files"]) != sorted(files):
        raise Refuse(f"the store holds {meta['files']} but the hook lists {files}")
    for name in files:
        key = store / f"K-{Path(name).name}"
        if not key.is_file() or _sha(key) != meta["sha256"][name]:
            raise Refuse(f"recorded {key} is missing or does not match its digest")
    return meta


def _apply(conf: dict, files: list[str]) -> dict:
    meta = _verified_meta(conf, files)
    pinned = []
    for name in files:
        src, key = ROOT / name, conf["store"] / f"K-{Path(name).name}"
        patterns = _volatile_patterns(name)
        if name.endswith("rom_info_pkg.vhd") and not patterns:
            raise Refuse(f"{name} has no volatile_lines rules in {MANIFEST.name}: refusing to pin it whole")
        recorded = key.read_text(encoding="utf-8")
        body = _merge_volatile(name, recorded, src.read_text(encoding="utf-8"), patterns) if patterns else recorded
        src.write_text(body, encoding="utf-8")
        pinned.append(name)
        if name.endswith("rom_info_pkg.vhd") and os.environ.get("RR_JOB_ID"):
            stamp = ROOT / "build" / f".rom_info_stage_stamp_{os.environ['RR_JOB_ID']}"
            stamp.parent.mkdir(parents=True, exist_ok=True)
            stamp.write_text(body, encoding="utf-8")
        print(f"pin_generated: pinned {name} <- {key}")
    banner = (f"PIN-GENERATED APPLIED: this build carries the build-identity constants of {meta['head']} "
              f"while the tree is at {conf['head']}")
    print(banner)
    print(banner, file=sys.stderr)
    return meta


def _check_imported_copies(out_dir: Path, shas: dict[str, str]) -> None:
    """Libero copies each VHDL package into ``<out>/project/hdl/`` and Synplify reads that copy; RouteRTL reuses a warm
    project without comparing it with the checkout. Exactly one copy of each pinned package must exist, at that path
    (observed on a real synthesis of the pin target), and equal the checkout file the receipt hashes."""
    project = out_dir / "project"
    for rel, want in shas.items():
        if not rel.endswith(".vhd"):
            continue
        name = Path(rel).name
        found = sorted(p for p in project.rglob(name) if p.is_file()) if project.is_dir() else []
        expected = project / "hdl" / name
        if not found:
            raise Refuse(f"no imported copy of {name} under {project}: the synthesis did not read the pinned package, "
                         f"or the project is not the one this build created; use a clean output directory")
        if found != [expected]:
            raise Refuse(f"imported copies of {name} are {[str(f) for f in found]}, expected exactly {expected}")
        if _sha(expected) != want:
            raise Refuse(f"the synthesis project's copy of {name} differs from the checkout file ({expected}): a warm "
                         f"project synthesized stale constants; remove {out_dir} and rerun synthesis")


NETLIST_DIR = "project/synthesis"
SIDECAR_SUFFIX = ".provenance.json"


def _active_target(target: str | None) -> tuple[str, Path]:
    """The top module and the output directory of the target this hook is wired into, named by the hook's own
    ``--target`` argument (declared in that target's tcl_hooks, so a report cannot select it). RouteRTL's Microchip
    implementation freshness gate opens ``<top>.vm`` and resolves its output directory as
    ``makefile_overrides.output_dir`` over ``project.output_dir`` (project_manager.resolve_output_dir)."""
    if not target:
        raise Refuse("the hook was not told which target it serves (--target <target yml>): the netlist cannot be "
                     "bound to the top module RouteRTL will implement")
    path = (ROOT / target).resolve()
    if ROOT.resolve() not in path.parents:
        raise Refuse(f"the target {target} is outside the tree {ROOT}")
    try:
        config = yaml.safe_load(path.read_text(encoding="utf-8", errors="replace"))
        top = config["project"]["top_module"]
        overrides = config.get("makefile_overrides")
        explicit = (overrides.get("output_dir") if isinstance(overrides, dict) else None) or config["project"].get("output_dir")
    except (OSError, yaml.YAMLError, KeyError, TypeError, AttributeError) as err:
        raise Refuse(f"cannot read project.top_module from the target {target}: {err!r}") from err
    if not isinstance(top, str) or not top:
        raise Refuse(f"{target} project.top_module is {top!r}")
    if not isinstance(explicit, str) or not explicit:
        raise Refuse(f"{target} declares no output_dir (makefile_overrides.output_dir or project.output_dir): the "
                     f"directory RouteRTL writes the netlist to cannot be bound")
    return top, (ROOT / explicit).resolve()


def _netlist(out_dir: Path, target: str | None) -> tuple[str, str]:
    """The synthesized netlist RouteRTL reports for this build. RouteRTL stamps each synthesized artifact with a
    ``<name>.vm.provenance.json`` sidecar (``artifact_name``, ``stage``) before the post_synthesis hooks run; observed on
    a real synthesis of the pin target (sidecar 1.4 s before the receipt). The netlist is the ``.vm`` such a sidecar
    names, so an unrelated ``.vm`` beside it is never hashed in its place. Returns its path relative to the output
    dir and its sha256."""
    top, resolved = _active_target(target)
    if out_dir.resolve() != resolved:
        raise Refuse(f"the receipt lives under {out_dir} but target {target} resolves its output directory to "
                     f"{resolved}: the netlist beside the receipt is not the one RouteRTL writes for this target")
    folder = out_dir / NETLIST_DIR
    sidecars = sorted(folder.glob("*.vm" + SIDECAR_SUFFIX)) if folder.is_dir() else []
    if len(sidecars) != 1:
        raise Refuse(f"expected exactly one RouteRTL netlist report {folder}/*.vm{SIDECAR_SUFFIX}, found "
                     f"{[str(f) for f in sidecars]}: a vacuous hash would accept any netlist")
    try:
        report = json.loads(sidecars[0].read_text(encoding="utf-8", errors="replace"))
    except ValueError as err:
        raise Refuse(f"{sidecars[0]} is not valid JSON: {err}") from err
    if not isinstance(report, dict):
        raise Refuse(f"{sidecars[0]} is not a JSON object")
    named = report.get("artifact_name")
    netlist = sidecars[0].with_name(sidecars[0].name[:-len(SIDECAR_SUFFIX)])
    if (named != netlist.name or named != f"{top}.vm" or report.get("top_module") != top
            or report.get("target_yml") != target or report.get("stage") != "synthesis" or not netlist.is_file()):
        raise Refuse(f"RouteRTL reports artifact {named!r} (top {report.get('top_module')!r}, target "
                     f"{report.get('target_yml')!r}, stage {report.get('stage')!r}) in {sidecars[0].name}; target "
                     f"{target} has top module {top!r} and needs "
                     f"{top}.vm. {netlist} is {'present' if netlist.is_file() else 'absent'}")
    return str(netlist.relative_to(out_dir)), _sha(netlist)


def _receipt(conf: dict, files: list[str], path: Path, target: str | None) -> None:
    store = conf["store"]
    digest = conf["store_digest"] if conf["mode"] == "apply" else _sha(store / META)
    meta = _verified_meta({**conf, "store_digest": digest}, files)
    now = {name: _sha(ROOT / name) for name in files}
    if now != meta["sha256"]:
        raise Refuse("a pinned file no longer matches the snapshot at post_synthesis")
    _check_imported_copies(path.parent.parent, now)
    netlist, netlist_sha = _netlist(path.parent.parent, target)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"kind": "pin_generated hook receipt (not a bitstream confirmation)",
                                "mode": conf["mode"], "job": os.environ.get("RR_JOB_ID", ""), "arm_id": conf["arm_id"],
                                "pinned_from_head": meta["head"], "live_head": conf["head"], "files": files,
                                "sha256_now": now, "store": str(store), "store_digest": digest,
                                "netlist": netlist, "netlist_sha256": netlist_sha}, indent=2),
                    encoding="utf-8")
    print(f"pin_generated: wrote hook receipt {path}")


def _check_receipt(conf: dict, files: list[str], path: Path, state: Path | None, target: str | None) -> None:
    """Implementation entry: the receipt must exist and describe THIS pin and the files synthesis consumed."""
    if not path.is_file():
        raise Refuse(f"no receipt {path.name}: synthesis did not complete under this pin, run synthesis first")
    receipt = json.loads(path.read_text(encoding="utf-8"))
    info = _read_state(state) if state is not None else {}
    if info.get("phase") not in ("synthesized", "impl_started") or info.get("arm_id") != conf["arm_id"]:
        raise Refuse(f"no completed synthesis of the current arm: the marker phase is {info.get('phase')!r}; a newer "
                     f"synthesis attempt has not reached post_synthesis, rerun it")
    if receipt.get("arm_id") != conf["arm_id"] or receipt.get("job", "") != info.get("synth_job", ""):
        raise Refuse(f"{path.name} belongs to another arm or synthesis job than the current attempt: rerun synthesis")
    digest = conf["store_digest"] if conf["mode"] == "apply" else _sha(conf["store"] / META)
    _verified_meta({**conf, "store_digest": digest}, files)
    for key, want in (("mode", conf["mode"]), ("live_head", conf["head"]), ("store", str(conf["store"])),
                      ("store_digest", digest), ("files", files)):
        if receipt.get(key) != want:
            raise Refuse(f"{path.name} {key} is {receipt.get(key)!r}, the active pin has {want!r}: the netlist was "
                         f"not synthesized under this pin, rerun synthesis")
    live = {name: _sha(ROOT / name) for name in files}
    if receipt.get("sha256_now") != live or live != _verified_meta({**conf, "store_digest": digest}, files)["sha256"]:
        raise Refuse(f"the pinned files changed since {path.name} was written or differ from the snapshot: "
                     f"rerun synthesis")
    _check_imported_copies(path.parent.parent, live)
    netlist, netlist_sha = _netlist(path.parent.parent, target)
    if receipt.get("netlist") != netlist or receipt.get("netlist_sha256") != netlist_sha:
        raise Refuse(f"the synthesized netlist {netlist} has sha256 {netlist_sha}, but {path.name} recorded "
                     f"{receipt.get('netlist')} sha256 {receipt.get('netlist_sha256')}: the netlist was replaced "
                     f"between synthesis and implementation, rerun synthesis")


STATE = "deepskopion.pin_state.json"
TOMBSTONE = "deepskopion.pin_consumed.json"
UNPINNED_BUILD = "deepskopion.unpinned_build.json"
RECEIPT_NAME = "deepskopion.pin_receipt.json"
RR_BIN = os.environ.get("RR_BIN", "rr")


@contextlib.contextmanager
def _locked():
    """Serialises the lifecycle transitions that can race: post_synthesis, finish and abandon."""
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    with LOCK.open("a", encoding="utf-8") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _read_state(state: Path) -> dict:
    try:
        return json.loads(state.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_state(state: Path, **fields) -> None:
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({**_read_state(state), **fields}), encoding="utf-8")


def _hook(argv: list[str]) -> None:
    state, guard, target = None, False, None
    if argv[:1] == ["--target"] and len(argv) >= 2:
        target, argv = argv[1], argv[2:]
    if argv[:1] == ["--guard"]:
        guard, argv = True, argv[1:]
    if argv[:1] == ["--state"] and len(argv) >= 2:
        state, argv = ROOT / argv[1], argv[2:]
    if guard:
        _refuse_overlap(state)
        print("pin_generated: no other job is live on this tree")
        return
    check, receipt = None, None
    if argv[:1] == ["--check"] and len(argv) >= 2:
        check, argv = ROOT / argv[1], argv[2:]
    elif argv[:1] == ["--receipt"] and len(argv) >= 2:
        receipt, argv = ROOT / argv[1], argv[2:]
    state = state or (((receipt or check).with_name(STATE)) if (receipt or check) else None)
    tomb = state.with_name(TOMBSTONE) if state is not None else None
    conf = _load_control()
    if conf is None:
        if receipt is None and check is None:
            _refuse_overlap(state)
            # TODO(DS-P3.515): a queued abandoned submission is read as unpinned — the pin gate passes a build the operator abandoned
        began = state is not None and state.is_file()
        if began or (check is not None and (check.is_file() or tomb.is_file())) or (receipt is not None and receipt.is_file()):
            raise Refuse(f"this build began pinned or its netlist was synthesized under a pin that is no longer armed "
                         f"({(state or check or receipt).name}, {TOMBSTONE}): re-arm the same pin, finish it with "
                         f"'pin_generated.py disarm --finish', or rerun synthesis unpinned; refusing to continue it "
                         f"unchecked")
        unpinned = tomb.with_name(UNPINNED_BUILD) if tomb is not None else None
        if receipt is None and check is None and unpinned is not None:
            unpinned.parent.mkdir(parents=True, exist_ok=True)
            unpinned.write_text(json.dumps({"began_unpinned": time.time(), "job": os.environ.get("RR_JOB_ID", "")}),
                                encoding="utf-8")
        elif receipt is not None and unpinned is not None and unpinned.is_file():
            with _locked():
                began = _read_state(unpinned)
                if unpinned.is_file() and began.get("job", "") == os.environ.get("RR_JOB_ID", ""):
                    # this very build began unpinned and its synthesis succeeded: the pinned netlist is replaced
                    if tomb.is_file():  # only a build that lifts a tombstone needs the recovery evidence
                        _require_build_cache_off()
                        _check_imported_copies(receipt.parent.parent, {name: _sha(ROOT / name) for name in argv})
                    unpinned.unlink()
                    tomb.unlink(missing_ok=True)
        print(f"pin_generated: no {CONTROL.relative_to(ROOT)}, nothing pinned")
        return
    if receipt is None and check is None and state is not None:
        _refuse_overlap(state)
        _require_build_cache_off()
        _require_cold_project(state)
        state.with_name(UNPINNED_BUILD).unlink(missing_ok=True)
        _write_state(state, mode=conf["mode"], head=conf["head"], store=str(conf["store"]), phase="pre_build",
                     arm_id=conf["arm_id"], synth_job=os.environ.get("RR_JOB_ID", ""))
    if not argv:
        raise Refuse("files are required")
    if check is not None:
        with _locked():
            conf = _load_control()
            if conf is None:
                raise Refuse(f"{CONTROL.name} was removed before implementation could start (disarm or abandon): "
                             f"re-arm the same pin or rerun synthesis; refusing to continue it unchecked")
            _check_receipt(conf, argv, check, state, target)
            _refuse_second_implementation(state)
            _write_state(state, phase="impl_started", impl_job=os.environ.get("RR_JOB_ID", ""),
                         impl_started=time.time())
        print(f"pin_generated: receipt matches the active pin ({conf['mode']}, head {conf['head']})")
    elif receipt is not None:
        with _locked():
            locked_conf = _load_control()
            if locked_conf is None:
                raise Refuse(f"{CONTROL.name} was removed before post_synthesis (disarm or abandon): rerun synthesis "
                             f"under a current arm")
            _bind_synthesis(locked_conf, state)
            _require_build_cache_off()
            _receipt(locked_conf, argv, receipt, target)
            _write_state(state, phase="synthesized")
            tomb.unlink(missing_ok=True)
    elif conf["mode"] == "record":
        _record(conf, argv)
    else:
        _apply(conf, argv)


# RouteRTL's JobState values (module sdk.engine.build_queue). An unrecognised state refuses: it is not read as "not live".
JOB_STATES = frozenset({"queued", "running", "done", "failed", "cancelled", "oom-killed", "reclaimed"})


def _known_state(state: object) -> bool:
    return isinstance(state, str) and state in JOB_STATES  # type first: a list or dict is unhashable


def _queue(*args: str) -> dict:
    """The ``data`` of a successful ``rr queue status ... --json`` reply; anything else raises Refuse (fail closed)."""
    try:
        out = subprocess.run([RR_BIN, "queue", "status", *args, "--json"], text=True, errors="replace",
                             capture_output=True, check=False, stdin=subprocess.DEVNULL)
        reply = json.loads(out.stdout)
        if out.returncode != 0 or reply.get("ok") is not True or not isinstance(reply.get("data"), dict):
            raise ValueError(f"exit {out.returncode}, ok={reply.get('ok')!r}")
        return reply["data"]
    except (OSError, ValueError, AttributeError) as err:
        raise Refuse(f"the queue could not be read ({err!r}): refusing rather than assuming it is empty",
                     code=OVERLAP_EXIT) from err


def _job_live(job: str) -> bool:
    """True while rr reports the queue job queued or running."""
    info = _queue(job).get("job")
    if not isinstance(info, dict) or not _known_state(info.get("state")):
        raise Refuse(f"the queue reply for job {job} has no recognised job state: {info!r}", code=OVERLAP_EXIT)
    return info["state"] in ("queued", "running")


def _live_jobs_on_this_tree() -> list[str]:
    """Queue jobs queued or running with this tree as cwd, found from the queue itself, not from pin markers.

    An unreadable or malformed queue reply refuses: no answer is never read as an empty queue.
    """
    jobs = _queue().get("jobs")
    if not isinstance(jobs, list):
        raise Refuse("the queue listing has no jobs list", code=OVERLAP_EXIT)
    live = []
    for row in jobs:
        if not isinstance(row, dict) or not _known_state(row.get("state")):
            raise Refuse(f"the queue listing has a malformed row: {row!r}", code=OVERLAP_EXIT)
        if row["state"] not in ("queued", "running"):
            continue
        if not isinstance(row.get("cwd"), str) or not row["cwd"] or not isinstance(row.get("id"), str):
            raise Refuse(f"a live queue row has no id or cwd, so its tree is unknown: {row!r}", code=OVERLAP_EXIT)
        if Path(row["cwd"]).resolve() == ROOT:
            live.append(row["id"])
    return live


def _refuse_overlap(state: Path | None) -> None:
    """One pinned build per tree: another job's live synthesis or implementation refuses, never waits or guesses."""
    me = os.environ.get("RR_JOB_ID", "")
    for other in _live_jobs_on_this_tree():
        if other != me:
            raise Refuse(f"overlap: queue job {other} is queued or running on this tree; one pinned build runs at a "
                         f"time. Wait for it to finish, or end it with 'pin_generated.py disarm --abandon'",
                         code=OVERLAP_EXIT)
    marks = []
    if state is not None:
        marks = [_read_state(state), _read_state(state.with_name(UNPINNED_BUILD))]
    for info in marks:
        for key in ("synth_job", "impl_job", "job"):
            other = info.get(key, "")
            if other and other != me and _job_live(other):
                raise Refuse(f"overlap: job {other} ({key}) is still live on this tree; one pinned build runs at a "
                             f"time. Wait for it to finish, or end it with 'pin_generated.py disarm --abandon'",
                             code=OVERLAP_EXIT)


def _refuse_second_implementation(state: Path | None) -> None:
    """An implementation that is already started and live under this receipt is not replaced by a second one."""
    info = _read_state(state) if state is not None else {}
    other = info.get("impl_job", "")
    if info.get("phase") == "impl_started" and other and other != os.environ.get("RR_JOB_ID", "") and _job_live(other):
        raise Refuse(f"overlap: implementation job {other} is still live under this receipt; a second implementation "
                     f"is refused and the first job's state is left unchanged", code=OVERLAP_EXIT)


def _require_cold_project(state: Path) -> None:
    """RouteRTL reuses an existing Libero project without refreshing its imported HDL, so a project left by an earlier
    build can feed the synthesis stale design RTL while every pinned hash matches. pre_build runs before the project is
    created (observed on a real synthesis of this target), so an existing one is refused."""
    project = state.parent.parent / "project"
    if project.exists():
        raise Refuse(f"{project} exists: a warm Libero project may hold stale imported RTL; remove "
                     f"{project.parent} and rerun")


def _require_build_cache_off() -> None:
    """RouteRTL's build cache can serve a synthesis without running a tool and still run post_synthesis, and its hit
    bookkeeping is fail-soft. A pinned or unpinned-lifting build therefore runs with the cache off, stated up front."""
    if os.environ.get("RR_NO_BUILD_CACHE") != "1":
        raise Refuse("RR_NO_BUILD_CACHE=1 is required: a synthesis served from RouteRTL's build cache runs no tool, so "
                     "no receipt could vouch for it (submit with RR_NO_BUILD_CACHE=1 set; the queue forwards it)")


def _bind_synthesis(conf: dict, state: Path | None) -> None:
    """post_synthesis belongs to the arm instance and the synthesis job whose pre_build wrote the marker."""
    info = _read_state(state) if state is not None else {}
    if info.get("phase") != "pre_build" or info.get("arm_id") != conf["arm_id"]:
        raise Refuse("no pinned pre_build of the current arm preceded this post_synthesis (an abandoned or older "
                     "synthesis finished late): rerun synthesis under the current arm")
    job = os.environ.get("RR_JOB_ID", "")
    if info.get("synth_job") and info["synth_job"] != job:
        raise Refuse(f"post_synthesis of job {job!r} does not belong to the pre_build of job {info['synth_job']!r}")


def _job_succeeded(job: str) -> bool:
    """Terminal success of this tree's implementation job, read from ``rr queue status <job> --json``."""
    try:
        info = _queue(job)["job"]
        return (info["id"] == job and info["state"] == "done" and info["stage"] == "impl"
                and info["exit_code"] == 0 and Path(info["cwd"]).resolve() == ROOT)
    except (Refuse, KeyError, TypeError, OSError):
        return False


def _unfinished_reason(folder: Path, query: bool = True) -> str:
    """Why the pinned build in this bitstream folder is not a finished, successful one; empty when it is."""
    state, receipt = folder / STATE, folder / RECEIPT_NAME
    if not state.is_file():
        return "orphan receipt without a marker"
    info = _read_state(state)
    if not receipt.is_file():
        return "pinned build began but synthesis did not complete (marker, no receipt)"
    if info.get("phase") != "impl_started":
        return "synthesis completed but implementation was not started under this pin"
    if not query:
        return "implementation started and not proven finished (abandoned without querying the queue)"
    job = info.get("impl_job") or ""
    if not job:
        return "implementation started but no job id was recorded, so its result cannot be proven"
    if not _job_succeeded(job):
        return f"implementation job {job} has not reached terminal success (still running, failed or unknown)"
    return ""


def _finish(abandon: bool) -> None:
    """End a pinned build; refuses every state but a proven success, ``abandon`` discards any.

    Clearing leaves a tombstone so that a standalone implementation cannot read the pinned netlist afterwards:
    ``--check`` refuses while it exists, and only a successful fresh unpinned synthesis (post_synthesis) removes it.
    """
    folders = {p.parent for name in (STATE, RECEIPT_NAME) for p in (ROOT / "build").glob(f"*/bitstream/{name}")}
    if not folders:
        live = [] if abandon else [job for job in _live_jobs_on_this_tree() if job != os.environ.get("RR_JOB_ID", "")]
        if live:
            raise Refuse(f"no pin state yet, but queue job {live[0]} is queued or running on this tree: finishing now "
                         f"would leave it unpinned; wait for it or use 'disarm --abandon'", code=OVERLAP_EXIT)
        print("pin_generated: no pinned build state found, nothing to finish")
    for folder in sorted(folders):
        reason = _unfinished_reason(folder, query=not abandon)
        if reason and not abandon:
            raise Refuse(f"{folder}: {reason}; 'disarm --abandon' discards it")
        (folder / STATE).unlink(missing_ok=True)
        (folder / RECEIPT_NAME).unlink(missing_ok=True)
        (folder / TOMBSTONE).write_text(json.dumps({"abandoned": reason or None, "cleared_at": time.time()}),
                                        encoding="utf-8")
        print(f"pin_generated: cleared {folder}" + (f" (abandoned: {reason})" if reason else ""))


def main(argv: list[str]) -> int:
    try:
        if argv[:1] == ["arm"]:
            _arm(argv[1:])
        elif argv[:1] == ["disarm"]:
            with _locked():
                if "--finish" in argv[1:] or "--abandon" in argv[1:]:
                    _finish(abandon="--abandon" in argv[1:])
                CONTROL.unlink(missing_ok=True)
            print("pin_generated: disarmed")
        else:
            _hook(argv)
    except Refuse as err:
        print(f"pin_generated: {err}", file=sys.stderr)
        return err.code
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
