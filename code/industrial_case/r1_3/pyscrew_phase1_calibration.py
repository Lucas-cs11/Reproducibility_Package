#!/usr/bin/env python3
"""
R1-3 Phase 1 — Step 6: interval + horizon calibration, LOCATION-STRATIFIED
==========================================================================

Frozen calibration rule (Section 12), applied to a STRATIFIED model set
(Section 9): each G5 class yields one binary model per screw position
(workpiece_location in {left, right}), because the location audit documents a
systematic station asymmetry (normal-condition final-tightening duration:
left vs right Cohen's d ~= 1.7). Stratification conditions on the known,
measured nuisance variable instead of conflating it with the condition.

  * Calibration data = CALIBRATION view ONLY (workpiece split, seed 20260822,
    re-verified by the firewall). Held-out timing is never read.
  * Normal branch (N): pooled over ALL eligible calibration completed traces
    with scenario_condition = normal AT THE SAME LOCATION. Pooling across
    classes is conservative (wider envelope -> VER harder).
  * Fault branch (F): per (class, location), from eligible calibration
    completed traces of class c, condition faulty, at that location.
  * Eligible trace = completed (result=OK) AND all four stage windows recorded
    (n_samples >= 1 each). A completed trace with a missing window (4 class-203
    traces with empty Finding graph.time; 2 in calibration) cannot be assigned
    a firing delay and is INELIGIBLE — a uniform, class-agnostic
    data-completeness rule (retained in dataset, reported in conformance).
  * scenario_exception=1 rows are RETAINED (no documented exclusion).
  * If a (class, location) cell has ZERO eligible completed-fault traces, the
    fault branch cannot be calibrated; that instance is NOT frozen and is
    reported with status NO_CALIB_FAULT. (303_less-glass-fiber right: the
    fault blocks completion in 49/50 full-dataset executions -> 0 calibration
    completed-faults.)

Frozen horizon (Section 13):
  * H = outward-rounded max completion duration over ALL eligible completed
    calibration traces (completion duration = sum of four stage firing delays,
    Section-4 convention). Single global horizon for both locations.

Outputs:
  data/pyscrew/r1_3/phase1/timing_calibration.csv
  data/pyscrew/r1_3/phase1/horizon_freeze.csv
  data/pyscrew/r1_3/phase1/timing_sensitivity.csv
  data/pyscrew/r1_3/phase1/models/{class}__{location}.yaml
  data/pyscrew/r1_3/phase1/model_instance_registry.csv
"""
from __future__ import annotations
import os

import csv
import sys
from pathlib import Path

import yaml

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
LOCATIONS = ["left", "right"]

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


def _dur(r, key):
    v = r[STAGE_DUR_COLS[key]]
    return float(v) if v != "" else None


def envelope(durs):
    return (min(durs), max(durs))


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "models").mkdir(parents=True, exist_ok=True)

    cal = list(csv.DictReader(open(OUT / "calibration_view.csv", encoding="utf-8")))

    def _all_windows(r):
        return all(_dur(r, k) is not None for k in M.STAGE_KEYS)

    completed = [r for r in cal if r["result"] == "OK"]
    eligible = [r for r in completed if _all_windows(r)]
    ineligible = [r for r in completed if not _all_windows(r)]
    print(f"calibration ops: {len(cal)}  completed: {len(completed)}  "
          f"eligible: {len(eligible)}  ineligible(missing window): {len(ineligible)}")

    # ---- per-location pooled normal intervals ----
    norm_durs = {loc: {k: [] for k in M.STAGE_KEYS} for loc in LOCATIONS}
    for r in eligible:
        if r["condition"] == "normal":
            loc = r["location"]
            for k in M.STAGE_KEYS:
                norm_durs[loc][k].append(_dur(r, k))
    norm_iv = {loc: {k: M.round_outward_interval(*envelope(norm_durs[loc][k]))
                     for k in M.STAGE_KEYS} for loc in LOCATIONS}
    for loc in LOCATIONS:
        print(f"  normal[{loc:5s}] n={len(norm_durs[loc]['find'])}  "
              + "  ".join(f"{k}={norm_iv[loc][k]}" for k in M.STAGE_KEYS))

    # ---- per-(class, location) fault intervals ----
    fault_durs = {c: {loc: {k: [] for k in M.STAGE_KEYS} for loc in LOCATIONS}
                  for c in G5_CLASSES}
    for r in eligible:
        c, loc = r["class"], r["location"]
        if c in G5_CLASSES and r["condition"] == "faulty":
            for k in M.STAGE_KEYS:
                fault_durs[c][loc][k].append(_dur(r, k))

    # ---- H: global max completion duration over eligible traces ----
    comp_times = [sum(_dur(r, k) for k in M.STAGE_KEYS) for r in eligible]
    H = M.round_outward_interval(max(comp_times), max(comp_times))[1]
    print(f"completion durations: n={len(comp_times)} max={max(comp_times):.4f}  H={H:.6f}")

    # ---- timing_calibration.csv ----
    rows = []
    for loc in LOCATIONS:
        for k in M.STAGE_KEYS:
            durs = norm_durs[loc][k]
            lo, hi = norm_iv[loc][k]
            rows.append({
                "class": "ALL", "location": loc, "condition": "normal", "stage": k,
                "n_traces": len(durs), "min_observed": min(durs), "max_observed": max(durs),
                "frozen_earliest": lo, "frozen_latest": hi,
            })
    for c in G5_CLASSES:
        for loc in LOCATIONS:
            for k in M.STAGE_KEYS:
                durs = fault_durs[c][loc][k]
                if not durs:
                    rows.append({
                        "class": c, "location": loc, "condition": "faulty", "stage": k,
                        "n_traces": 0, "min_observed": "", "max_observed": "",
                        "frozen_earliest": "", "frozen_latest": "",
                    })
                    continue
                lo, hi = M.round_outward_interval(*envelope(durs))
                rows.append({
                    "class": c, "location": loc, "condition": "faulty", "stage": k,
                    "n_traces": len(durs), "min_observed": min(durs), "max_observed": max(durs),
                    "frozen_earliest": lo, "frozen_latest": hi,
                })
    with open(OUT / "timing_calibration.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["class", "location", "condition", "stage",
                                           "n_traces", "min_observed", "max_observed",
                                           "frozen_earliest", "frozen_latest"])
        w.writeheader()
        w.writerows(rows)

    # ---- horizon_freeze.csv ----
    with open(OUT / "horizon_freeze.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["quantity", "value", "note"])
        w.writeheader()
        w.writerows([
            {"quantity": "H", "value": f"{H:.6f}",
             "note": "outward-rounded max completed calibration trace duration (global, both locations)"},
            {"quantity": "L", "value": str(M.L_BOUND), "note": "frozen observation bound"},
            {"quantity": "grid", "value": str(float(M.GRID)), "note": "native quantization (s)"},
            {"quantity": "n_eligible_completed_cal", "value": str(len(eligible)), "note": ""},
            {"quantity": "max_completion_observed", "value": f"{max(comp_times):.6f}", "note": ""},
        ])

    # ---- sensitivity table (informational; frozen rule unchanged) ----
    sens = []
    for loc in LOCATIONS:
        # S1: exclude scenario_exception=1
        ex = [r for r in eligible if r["condition"] == "normal" and r["location"] == loc
              and int(r["exception"]) == 0]
        ex_iv = {k: M.round_outward_interval(*envelope([_dur(r, k) for r in ex]))
                 for k in M.STAGE_KEYS}
        # S2: pool both locations
        pool = [r for r in eligible if r["condition"] == "normal"]
        pool_iv = {k: M.round_outward_interval(*envelope([_dur(r, k) for r in pool]))
                   for k in M.STAGE_KEYS}
        # S3: include aborted traces' completed-stage durations
        ab = [r for r in cal if r["condition"] == "normal" and r["location"] == loc]
        ab_iv = {k: M.round_outward_interval(*envelope([v for r in ab
                                                        for v in [_dur(r, k)] if v is not None]))
                 for k in M.STAGE_KEYS}
        for k in M.STAGE_KEYS:
            f, u = norm_iv[loc][k]
            sens.append({
                "location": loc, "stage": k, "rule": "frozen (location normal, exceptions retained)",
                "earliest": f, "latest": u,
                "delta_e_excl_exc": ex_iv[k][0] - f, "delta_u_excl_exc": ex_iv[k][1] - u,
                "delta_e_pool_locs": pool_iv[k][0] - f, "delta_u_pool_locs": pool_iv[k][1] - u,
                "delta_e_incl_aborts": ab_iv[k][0] - f, "delta_u_incl_aborts": ab_iv[k][1] - u,
            })
    with open(OUT / "timing_sensitivity.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(sens[0].keys()))
        w.writeheader()
        w.writerows(sens)

    # ---- held-out structural counts (identifiers only; no timing read) ----
    ho = list(csv.DictReader(open(OUT / "heldout_view.csv", encoding="utf-8")))
    ho_norm = {(r["class"], r["location"]): 0 for c in G5_CLASSES for r in []}
    ho_fault = {(r["class"], r["location"]): 0 for c in G5_CLASSES for r in []}
    for r in ho:
        c, loc = r["class"], r["location"]
        if c in G5_CLASSES:
            if r["condition"] == "normal":
                ho_norm[(c, loc)] = ho_norm.get((c, loc), 0) + 1
            else:
                ho_fault[(c, loc)] = ho_fault.get((c, loc), 0) + 1

    # calibration counts per (class, location)
    cal_norm = {loc: sum(1 for r in eligible if r["condition"] == "normal"
                         and r["location"] == loc) for loc in LOCATIONS}
    cal_fault = {(c, loc): len(fault_durs[c][loc]["find"])
                 for c in G5_CLASSES for loc in LOCATIONS}

    # ---- write per-(class, location) frozen models + registry ----
    INTERVAL_POLICY = "STB-20260822-01 (per-location normal envelope; per-(class,location) fault envelope; outward-round to 1.2ms grid)"
    LOC_POLICY = "stratified (per-location envelopes; 303-right not frozen)"
    reg = []
    n_frozen = 0
    for c in G5_CLASSES:
        for loc in LOCATIONS:
            model_id = f"pyscrew_{c}__{loc}"
            if not fault_durs[c][loc]["find"]:
                reg.append({"class": c, "location_policy": LOC_POLICY,
                            "calibration_n_normal": cal_norm[loc],
                            "calibration_n_faulty": cal_fault[(c, loc)],
                            "heldout_n_normal": ho_norm.get((c, loc), 0),
                            "heldout_n_faulty": ho_fault.get((c, loc), 0),
                            "model_file": "", "model_id": model_id,
                            "L": "", "H": "", "interval_policy_id": "",
                            "eligibility_status": "NO_CALIB_FAULT"})
                continue
            intervals = {}
            for k in M.STAGE_KEYS:
                intervals[("N", k)] = norm_iv[loc][k]
                intervals[("F", k)] = M.round_outward_interval(*envelope(fault_durs[c][loc][k]))
            y = M.model_yaml(model_id, intervals, H)
            with open(OUT / "models" / f"{c}__{loc}.yaml", "w", encoding="utf-8") as fh:
                yaml.safe_dump(y, fh, sort_keys=False)
            reg.append({"class": c, "location_policy": LOC_POLICY,
                        "calibration_n_normal": cal_norm[loc],
                        "calibration_n_faulty": cal_fault[(c, loc)],
                        "heldout_n_normal": ho_norm.get((c, loc), 0),
                        "heldout_n_faulty": ho_fault.get((c, loc), 0),
                        "model_file": f"models/{c}__{loc}.yaml", "model_id": model_id,
                        "L": str(M.L_BOUND), "H": f"{H:.6f}",
                        "interval_policy_id": INTERVAL_POLICY,
                        "eligibility_status": "FROZEN"})
            n_frozen += 1
    with open(OUT / "model_instance_registry.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["class", "location_policy",
                                           "calibration_n_normal",
                                           "calibration_n_faulty",
                                           "heldout_n_normal", "heldout_n_faulty",
                                           "model_file", "model_id", "L", "H",
                                           "interval_policy_id",
                                           "eligibility_status"])
        w.writeheader()
        w.writerows(reg)

    print(f"frozen models: {n_frozen}/44 possible instances")
    skipped = [r["model_id"] for r in reg if r["eligibility_status"] == "NO_CALIB_FAULT"]
    print("skipped (no calibration completed-faults):", skipped)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
