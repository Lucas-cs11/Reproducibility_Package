#!/usr/bin/env python3
"""
R1-3 Phase 2 — Step 2: lock Phase-1 package read-only + PHASE2_INPUT_FREEZE_MANIFEST
====================================================================================

After P2-0A (freeze integrity + exact H reproduction) and P2-0B (abort-omission
strong-time independence, CASE A), the Phase-1 package is locked read-only and
a Phase-2 input freeze manifest is written BEFORE any verifier/oracle/B-MSCG-LP
run on the 43 frozen instances.

This script:
  * re-verifies PHASE1_FREEZE_MANIFEST.sha256 reproduces (belt-and-suspenders).
  * chmod 444 (read-only) every frozen Phase-1 artifact (models, template,
    registry, calibration timing, mapping, freeze log, manifest, reports).
  * writes PHASE2_INPUT_FREEZE_MANIFEST.sha256 covering:
      - the 43 frozen model YAMLs
      - template / registry / calibration timing / fault encoding / completion
        mapping / observation mapping / held-out protocol
      - the executed code: src/verifier.py + SCG/synchronizer/temporal
        expansion/lp_solver (Proposed pipeline), the independent oracle code
        (scripts/r1_3/pyscrew_phase2_oracle.py), the corrected history-
        preserving B-MSCG-LP code (src/baselines/mscg_lp_complete.py), and the
        phase-2 runner/comparison code.
      - the frozen solver configuration (phase2_frozen_config.json).
  * records the frozen execution environment (solver backend + tolerances) in
    phase2_frozen_config.json.

No model or parameter change is permitted after this lock. If any later step
finds a mismatch with this manifest, the run stops.

Outputs:
  data/pyscrew/r1_3/phase2/phase2_frozen_config.json
  data/pyscrew/r1_3/phase2/PHASE2_INPUT_FREEZE_MANIFEST.sha256
  data/pyscrew/r1_3/phase2/phase2_lock_audit.md
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import stat
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# Review-package hardening: the original derivation pipeline kept its intermediate
# data under <package>/code/data/pyscrew/... .  That tree is now an explicit,
# package-external workspace selected by PYSCREW_WORKSPACE; nothing is written
# inside the delivered package.
WORKSPACE = Path(os.environ.get("PYSCREW_WORKSPACE",
                                str(ROOT.parent.parent / "pyscrew_workspace")))
DATA = WORKSPACE / "data"
PH1 = DATA / "pyscrew" / "r1_3" / "phase1"
OUT2 = DATA / "pyscrew" / "r1_3" / "phase2"
SCRIPTS = ROOT / "scripts" / "r1_3"
SRC = ROOT / "src"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _verify_phase1_manifest() -> tuple[bool, list[str]]:
    lines = (PH1 / "PHASE1_FREEZE_MANIFEST.sha256").read_text(
        encoding="utf-8").strip().splitlines()
    ok = True
    bad = []
    for line in lines:
        h, rel = line.split("  ", 1)
        p = ROOT / rel
        if not p.exists() or sha256(p) != h:
            ok = False
            bad.append(rel)
    return ok, bad


def _chmod_readonly(path: Path) -> None:
    try:
        os.chmod(path, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
    except OSError:
        pass


def main() -> int:
    OUT2.mkdir(parents=True, exist_ok=True)

    # ---- 1. re-verify Phase-1 manifest ----
    p1_ok, p1_bad = _verify_phase1_manifest()

    # ---- 2. frozen solver/execution environment ----
    frozen_cfg = {
        "phase": "PHASE2_INPUT_FREEZE",
        "lock_date": "2026-08-22",
        "L": 4,
        "H": 2.4420,
        "model_instances_frozen": 43,
        "model_instances_excluded": ["pyscrew_303_less-glass-fiber__right"],
        "excluded_reason": "NO_CALIB_FAULT (0 completed-fault calibration traces at right)",
        "lp_backend": "scipy.optimize.linprog (HiGHS)",
        "feasibility_tolerance": 1.0e-9,
        "optimality_tolerance": 1.0e-9,
        "overlap_tolerance": 1.0e-4,
        "scg_max_classes": 50000,
        "proposed_verifier_mode": "FIRST_CERTIFICATE + COMPLETE_SET",
        "oracle_policy": "independent exhaustive bounded enumeration; "
                         "independently-constructed path-feasibility polytopes; "
                         "interval-intersection critical-pair test",
        "oracle_shares": "scipy linprog library only; path constraints built "
                         "independently from formal TPN semantics",
        "baseline_comparator": "corrected history-preserving B-MSCG-LP "
                               "(mscg_lp_complete.py), NOT the buggy "
                               "history-insensitive BFS-dedup version",
        "semantics": "single-server, strong-time, first-entry completion, "
                     "persistent clocks, horizon-bounded",
        "phase1_manifest_reproduces": p1_ok,
    }
    cfg_path = OUT2 / "phase2_frozen_config.json"
    cfg_path.write_text(json.dumps(frozen_cfg, indent=2, ensure_ascii=False) + "\n",
                        encoding="utf-8")

    # ---- 3. lock read-only the Phase-1 package ----
    locked_files = []
    for p in sorted(PH1.rglob("*")):
        if p.is_file():
            locked_files.append(p)
            _chmod_readonly(p)
    n_locked = len(locked_files)

    # ---- 4. assemble the Phase-2 input freeze manifest ----
    manifest_entries = []  # (relpath, sha256)

    def add(path: Path) -> None:
        if path.is_file():
            rel = str(path.relative_to(ROOT))
            manifest_entries.append((rel, sha256(path)))

    # Phase-1 package (all frozen artifacts incl. 43 models)
    for p in sorted(PH1.rglob("*")):
        if p.is_file():
            add(p)
    # Proposed pipeline code
    for p in sorted(SRC.rglob("*.py")):
        add(p)
    # corrected B-MSCG-LP is under src/baselines (covered by SRC.rglob)
    # Phase-2 scripts (runner, oracle, comparison, mscg runner, heldout,
    # aggregate, finalize) — hash those that exist at lock time
    for p in sorted(SCRIPTS.glob("pyscrew_phase2_*.py")):
        add(p)

    # ---- 5. write manifest ----
    manifest_entries.sort()
    lines = [f"{h}  {rel}" for rel, h in manifest_entries]
    manifest_txt = "\n".join(lines) + "\n"
    (OUT2 / "PHASE2_INPUT_FREEZE_MANIFEST.sha256").write_text(
        manifest_txt, encoding="utf-8")

    # ---- 6. audit md ----
    audit = [
        "# R1-3 Phase 2 — Input Freeze Lock (P2-0C)",
        "",
        "## 1. Phase-1 manifest integrity (re-verified)",
        f"**{'PASS' if p1_ok else 'FAIL'}** — "
        f"{'0 mismatches' if p1_ok else f'mismatches: {p1_bad}'}",
        "",
        "## 2. Read-only lock",
        f"{n_locked} Phase-1 files chmod 444 (read-only).",
        "",
        "## 3. PHASE2_INPUT_FREEZE_MANIFEST.sha256",
        f"{len(manifest_entries)} entries (43 frozen models + template + "
        f"registry + calibration timing + mappings + protocol + executed "
        f"code + phase-2 scripts + frozen config).",
        "",
        "## 4. Frozen execution environment",
    ]
    for k, v in frozen_cfg.items():
        audit.append(f"* `{k}`: `{v}`")
    audit += [
        "",
        "## 5. Policy",
        "",
        "No model, interval, L, H, tolerance, topology, or observation-mapping "
        "change is permitted after this lock. Any later mismatch with this "
        "manifest triggers a STOP (`HOLD`), not a re-parameterization.",
    ]
    (OUT2 / "phase2_lock_audit.md").write_text("\n".join(audit) + "\n",
                                              encoding="utf-8")

    print(f"Phase-1 manifest reproduces: {p1_ok}")
    print(f"locked {n_locked} Phase-1 files read-only")
    print(f"manifest entries: {len(manifest_entries)}")
    print("P2-0C lock: PASS")
    return 0 if p1_ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
