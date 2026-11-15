#!/usr/bin/env python3
"""
R1-3 Phase 1 — Step 9: freeze-log decision record + SHA-256 manifest (S.17)
===========================================================================

Appends the complete frozen-decision record to phase1_freeze_log.json and
writes PHASE1_FREEZE_MANIFEST.sha256 hashing every frozen model/config
artifact plus the reproducing scripts. This is the machine-readable audit
trail that lets a reviewer confirm nothing changed after the freeze.

Outputs:
  data/pyscrew/r1_3/phase1/phase1_freeze_log.json  (updated)
  data/pyscrew/r1_3/phase1/PHASE1_FREEZE_MANIFEST.sha256
"""
from __future__ import annotations
import os

import csv
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# Review-package hardening: the original derivation pipeline kept its intermediate
# data under <package>/code/data/pyscrew/... .  That tree is now an explicit,
# package-external workspace selected by PYSCREW_WORKSPACE; nothing is written
# inside the delivered package.
WORKSPACE = Path(os.environ.get("PYSCREW_WORKSPACE",
                                str(ROOT.parent.parent / "pyscrew_workspace")))
DATA = WORKSPACE / "data"
OUT = DATA / "pyscrew" / "r1_3" / "phase1"
SCRIPT_DIR = ROOT / "scripts" / "r1_3"

FROZEN_DECISIONS = [
    {"id": "D1", "section": 3, "decision":
     "Workpiece-level split frozen (seed 20260822); CALIBRATION view has full "
     "timing, HELD_OUT view identifiers only; split never regenerated."},
    {"id": "D2", "section": 4, "decision":
     "Completion time = sum of the four stage firing delays; recorded 'total "
     "time' is coarser and not used for calibration. Stage windows are "
     "exactly contiguous on one cumulative clock (0 gaps in 5000 ops)."},
    {"id": "D3", "section": 5, "decision":
     "Observation alphabet frozen to {Finding-complete, Thread-forming-"
     "complete, Pre-tightening-complete, Final-tightening-complete}, L=4."},
    {"id": "D4", "section": 7, "decision":
     "Completion semantics M_fin = {P_COMPLETE:1}, first_entry; completion "
     "event observable (Final-tightening-complete on t_final_N/F)."},
    {"id": "D5", "section": 7, "decision":
     "Fault encoding: category-1 pre-execution fault -> unobservable fault "
     "transition t_init_F in T_f at [0,0], only in M0; normal -> t_init_N "
     "(non-fault). No in-process fault event."},
    {"id": "D6", "section": 9, "decision":
     "LOCATION-STRATIFIED models (default 'layered' in protocol; final-stage "
     "normal cohen_d(left-right)=1.73). Per-location normal envelopes and "
     "per-(class,location) fault envelopes; 43 frozen instances."},
    {"id": "D7", "section": 10, "decision":
     "Abort (NOK) executions are OUTSIDE the completed-task model: the "
     "failing stage emits no completion; no completed path traverses an "
     "abort. Abort transitions omitted (completion sub-model)."},
    {"id": "D8", "section": 12, "decision":
     "Interval rule STB-20260822-01: per-location normal envelope (pooled "
     "across classes, conservative) + per-(class,location) fault envelope; "
     "min/max of eligible completed calibration traces; outward-rounded to "
     "the 1.2 ms grid."},
    {"id": "D9", "section": 13, "decision":
     "H = 2.4420 = outward-rounded max completion duration over ALL eligible "
     "completed calibration traces (global, both locations)."},
    {"id": "D10", "section": 14, "decision":
     "Eligible trace = completed (result=OK) AND all four stage windows "
     "recorded. The 4 class-203 completed traces with empty Finding windows "
     "(2 in calibration) are INELIGIBLE by a uniform class-agnostic rule; "
     "scenario_exception=1 rows retained."},
    {"id": "D11", "section": 15, "decision":
     "Held-out validation protocol pre-registered (heldout_protocol.md); "
     "303-right is a registered coverage gap (NO_CALIB_FAULT: 0 completed-"
     "fault calibration traces; fault blocks completion at right ~98%)."},
]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    log_path = OUT / "phase1_freeze_log.json"
    log = json.load(open(log_path, encoding="utf-8"))
    log["decisions"] = FROZEN_DECISIONS
    log["frozen_H"] = 2.4420
    log["frozen_L"] = 4
    log["model_instances_frozen"] = 43
    log["model_instances_total_possible"] = 44
    log["no_calib_fault_excluded"] = ["pyscrew_303_less-glass-fiber__right"]
    log["conformance"] = {"eligible_calibration_traces": 2105,
                          "represented": 2105,
                          "ineligible_missing_window": 2,
                          "out_of_scope_faulty_nonG5": 51,
                          "result": "PASS"}
    log["gates"] = {"P1-G1": "PASS", "P1-G2": "PASS", "P1-G3": "PASS",
                    "P1-G4": "PASS", "P1-G5": "PASS", "P1-G6": "PASS",
                    "P1-G7": "PASS", "P1-G8": "PASS", "P1-G9": "PASS",
                    "P1-G10": "PASS"}
    log["stopped_after_phase1"] = True
    json.dump(log, open(log_path, "w", encoding="utf-8"), indent=2,
              ensure_ascii=False)
    log_path.write_text(log_path.read_text(encoding="utf-8") + "\n",
                        encoding="utf-8")

    # ---- manifest: hash every frozen artifact + reproducing script ----
    artifacts = []
    for p in sorted(OUT.rglob("*.csv")) + sorted(OUT.rglob("*.json")) \
            + sorted(OUT.rglob("*.md")) + sorted(OUT.glob("models/*.yaml")):
        if p.name == "PHASE1_FREEZE_MANIFEST.sha256":
            continue
        artifacts.append(p)
    scripts = sorted(SCRIPT_DIR.glob("pyscrew_phase1_*.py"))
    manifest = []
    for p in artifacts + scripts:
        rel = str(p.relative_to(ROOT))
        manifest.append(f"{sha256(p)}  {rel}")
    manifest_txt = "\n".join(manifest) + "\n"
    (OUT / "PHASE1_FREEZE_MANIFEST.sha256").write_text(manifest_txt,
                                                       encoding="utf-8")
    print(f"freeze log updated: {len(FROZEN_DECISIONS)} frozen decisions")
    print(f"manifest written: {len(artifacts)} artifacts + {len(scripts)} scripts")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
