#!/usr/bin/env python3
"""
R1-3 Phase 1 — Step 4: location audit (Section 9)
=================================================

Each workpiece (DMC) is screwed at two positions, left and right
(workpiece_location). The FROZEN DEFAULT is to STRATIFY the frozen models by
location: the protocol's Section-9 default is "stratified", and this
audit documents that the station asymmetry is systematic (normal-condition
final-tightening Cohen's d(left-right) ~= 1.7, uniform across all classes).
Stratification conditions on the known nuisance variable instead of letting
it inflate the normal envelope; conformance then checks each trace against
the model for its own (class, location, condition) cell.

This audit (CALIBRATION view only) documents the evidence:
  * per-stage duration distribution by location (left vs right),
  * completion rate by location,
  * a simple effect-size check (Cohen's d) per stage.

Consequence recorded here: class 303_less-glass-fiber at the RIGHT position
has ZERO completed-fault calibration traces (the fault blocks completion in
~98% of full-dataset executions; 25/25 calibration right-side executions
abort). That (class, location) instance therefore has no calibratable fault
branch and is NOT frozen (registry status NO_CALIB_FAULT); the other 43
instances are frozen. Held-out traces of 303-right will be handled by the
pre-registered held-out protocol (Section 15).

Output:
  data/pyscrew/r1_3/phase1/location_audit.csv
"""
from __future__ import annotations
import os

import csv
import statistics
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
OUT = DATA / "pyscrew" / "r1_3" / "phase1"
sys.path.insert(0, str(ROOT / "scripts" / "r1_3"))
import pyscrew_phase1_model as M

STAGE_DUR_COLS = {
    "find": "Finding__duration",
    "thread": "Thread forming__duration",
    "pretight": "Pre-tightening__duration",
    "final": "Tightening 1.4__duration",
}

G5_CLASSES = [
    "101_deformed-thread", "102_filed-screw-tip", "103_glued-screw-tip",
    "104_coated-screw", "105_worn-out-screw", "201_damaged-contact-surface",
    "202_broken-contact-surface", "203_metal-ring-upper-part",
    "204_rubber-ring-upper-part", "205_different-material",
    "301_plastic-pin-screw-hole", "303_less-glass-fiber", "304_glued-screw-hole",
    "305_gap-between-parts", "402_surface-moisture", "403_plastic-chip",
    "404_increased-temperature", "405_decreased-temperature",
    "501_increased-ang-velocity", "502_decreased-ang-velocity",
    "503_increased-torque", "504_decreased-torque",
]


def _dur(r, k):
    v = r[STAGE_DUR_COLS[k]]
    return float(v) if v != "" else None


def cohen_d(a, b):
    if len(a) < 2 or len(b) < 2:
        return float("nan")
    sa = statistics.stdev(a)
    sb = statistics.stdev(b)
    sp = statistics.sqrt(((len(a) - 1) * sa ** 2 + (len(b) - 1) * sb ** 2) /
                         (len(a) + len(b) - 2))
    if sp == 0:
        return 0.0
    return (statistics.mean(a) - statistics.mean(b)) / sp


def main() -> int:
    cal = list(csv.DictReader(open(OUT / "calibration_view.csv", encoding="utf-8")))

    rows = []
    # completion rate by location
    for loc in ("left", "right"):
        ops = [r for r in cal if r["location"] == loc]
        ok = sum(1 for r in ops if r["result"] == "OK")
        rows.append({
            "quantity": "completion rate", "location": loc, "n_ops": len(ops),
            "n_completed": ok, "rate": f"{ok / len(ops):.4f}",
        })
    # completed-fault trace counts per (class, location): documents the
    # 303-right NO_CALIB_FAULT exclusion (fault blocks completion on the
    # right station; 0 eligible completed-fault calibration traces).
    for c in sorted({r["class"] for r in cal if r["condition"] == "faulty"}):
        if c not in G5_CLASSES:
            continue
        a = sum(1 for r in cal if r["class"] == c and r["location"] == "left"
                and r["condition"] == "faulty" and r["result"] == "OK")
        b = sum(1 for r in cal if r["class"] == c and r["location"] == "right"
                and r["condition"] == "faulty" and r["result"] == "OK")
        rows.append({
            "quantity": f"completed-fault calibration traces ({c})",
            "location": "left", "n_ops": a, "n_completed": a, "rate": "",
        })
        rows.append({
            "quantity": f"completed-fault calibration traces ({c})",
            "location": "right", "n_ops": b, "n_completed": b, "rate": "",
        })
    # per-stage duration stats by location and condition
    for cond in ("normal", "faulty"):
        for k in M.STAGE_KEYS:
            a = [d for r in cal if r["location"] == "left" and r["condition"] == cond
                 for d in [_dur(r, k)] if d is not None]
            b = [d for r in cal if r["location"] == "right" and r["condition"] == cond
                 for d in [_dur(r, k)] if d is not None]
            rows.append({
                "quantity": f"stage duration ({k})",
                "location": "left", "n_ops": len(a),
                "n_completed": "", "rate": "",
                "mean_dur": f"{statistics.mean(a):.6f}" if a else "",
                "median_dur": f"{statistics.median(a):.6f}" if a else "",
            })
            rows.append({
                "quantity": f"stage duration ({k})",
                "location": "right", "n_ops": len(b),
                "n_completed": "", "rate": "",
                "mean_dur": f"{statistics.mean(b):.6f}" if b else "",
                "median_dur": f"{statistics.median(b):.6f}" if b else "",
            })
            rows.append({
                "quantity": f"stage duration ({k}) cohen_d(left-right)",
                "location": "both", "n_ops": len(a) + len(b),
                "n_completed": "", "rate": "",
                "mean_dur": f"{cohen_d(a, b):.4f}",
                "median_dur": "",
            })

    with open(OUT / "location_audit.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["quantity", "location", "n_ops",
                                           "n_completed", "rate", "mean_dur",
                                           "median_dur"])
        w.writeheader()
        w.writerows(rows)

    print("location audit written (calibration-only, no held-out timing read)")
    for r in rows:
        if "cohen_d" in r["quantity"]:
            print(f"   {r['quantity']}: d={r['mean_dur']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
