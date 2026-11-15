#!/usr/bin/env python3
"""
R1-3 Phase 1 — Step 0: input verification + data firewall
==========================================================

Establishes the Phase-1 data firewall (Section 2 of the Phase-1 protocol):

  * CALIBRATION  = ops whose workpiece_id is in the frozen calibration split.
  * HELD_OUT     = ops whose workpiece_id is in the frozen held-out split.

The split is the frozen Phase-0 workpiece-level split (seed 20260822). It is
NOT regenerated here; it is read from the Phase-0 artifact `split_plan.csv`.

Rules enforced:
  * raw/ is never modified.
  * The calibration view carries full timing (extracted from the immutable raw
    JSON operation records of CALIBRATION workpieces only).
  * The held-out view carries IDENTIFIERS ONLY (no timing fields). Phase-1
    scripts must not read held-out timing; the freeze log records file access.
  * A machine-readable freeze log records every input/output of this step.

Outputs (data/pyscrew/r1_3/phase1/):
  phase1_inputs_verified.csv      SHA-256 of every Phase-0/raw input used
  calibration_view.csv            CALIBRATION ops with full timing + words
  heldout_view.csv                HELD_OUT ops, identifiers only
  phase1_freeze_log.json          machine-readable access log
"""
from __future__ import annotations
import os

import csv
import hashlib
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
# Review-package hardening: the original derivation pipeline kept its intermediate
# data under <package>/code/data/pyscrew/... .  That tree is now an explicit,
# package-external workspace selected by PYSCREW_WORKSPACE; nothing is written
# inside the delivered package.
WORKSPACE = Path(os.environ.get("PYSCREW_WORKSPACE",
                                str(ROOT.parent.parent / "pyscrew_workspace")))
DATA = WORKSPACE / "data"
RAW = DATA / "pyscrew" / "raw" / "unpacked"
R13 = DATA / "pyscrew" / "r1_3"
OUT = R13 / "phase1"

SPLIT_SEED = 20260822

# Phase-0 / raw inputs required by Phase 1 (Section 1 of the protocol).
PHASE0_INPUTS = [
    R13 / "PYScrew_DATASET_PROVENANCE.md",
    R13 / "PYScrew_PHASE0_RESULTS.md",
    R13 / "labels_audit.csv",
    R13 / "independence_crosstab.csv",
    R13 / "completed_fault_counts.csv",
    R13 / "observation_words.csv",
    R13 / "completion_time_overlap.csv",
    R13 / "split_plan.csv",
    R13 / "split_coverage.csv",
    R13 / "gates_evaluation.csv",
    RAW / "labels.csv",
]

STEP_ORDER = ["Finding", "Thread forming", "Pre-tightening", "Tightening 1.4"]
ALPHABET = {
    "Finding": "Finding-complete",
    "Thread forming": "Thread-forming-complete",
    "Pre-tightening": "Pre-tightening-complete",
    "Tightening 1.4": "Final-tightening-complete",
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_split() -> dict:
    """Load the frozen workpiece->split map from the Phase-0 artifact."""
    plan = {}
    with open(R13 / "split_plan.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            plan[r["workpiece_id"]] = r["split"]
    return plan


def stage_durations(d: dict) -> dict:
    """Per-stage window [start, end, duration] from the step graph time values."""
    out = {}
    for s in d["tightening steps"]:
        name = s["name"]
        tv = (s.get("graph") or {}).get("time values") if isinstance(s.get("graph"), dict) else None
        if tv:
            out[name] = {"start": float(tv[0]), "end": float(tv[-1]),
                         "duration": float(tv[-1]) - float(tv[0]), "n": len(tv)}
        else:
            out[name] = {"start": None, "end": None, "duration": None, "n": 0}
    return out


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)

    log = {"phase": "1", "step": "firewall", "timestamp": datetime.now(timezone.utc).isoformat(),
           "split_seed": SPLIT_SEED, "read": [], "wrote": []}

    # ---- 1. verify Phase-0 inputs (hash table) ----
    verified = []
    for p in PHASE0_INPUTS:
        if not p.exists():
            print(f"MISSING INPUT: {p}", file=sys.stderr)
            return 1
        verified.append({"path": str(p.relative_to(ROOT)), "sha256": sha256(p)})
        log["read"].append(str(p.relative_to(ROOT)))
    with open(OUT / "phase1_inputs_verified.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["path", "sha256"])
        w.writeheader()
        w.writerows(verified)
    log["wrote"].append("phase1_inputs_verified.csv")

    # ---- 2. load labels + split ----
    split = load_split()
    labels = list(csv.DictReader(open(RAW / "labels.csv", encoding="utf-8")))
    assert len(labels) == 5000
    assert len(split) == 2500
    # every label op maps to a split workpiece, and vice versa
    wp_in_split = set(split)
    wp_in_labels = {r["workpiece_id"] for r in labels}
    assert wp_in_split == wp_in_labels, "split/labels workpiece mismatch"
    # both ops of every workpiece co-split (frozen Phase-0 invariant, re-checked)
    per_wp = defaultdict(set)
    for r in labels:
        per_wp[r["workpiece_id"]].add(split[r["workpiece_id"]])
    assert all(len(v) == 1 for v in per_wp.values()), "workpiece leaked across splits"

    # ---- 3. extract timing for CALIBRATION ops only ----
    cal_rows = []
    held_rows = []
    n_json_read = 0
    for r in labels:
        wp = r["workpiece_id"]
        sp = split[wp]
        base = {"run_id": r["run_id"], "file_name": r["file_name"], "class": r["class_value"],
                "workpiece_id": wp, "date": r["workpiece_date"], "location": r["workpiece_location"],
                "condition": r["scenario_condition"], "result": r["workpiece_result"],
                "exception": int(r["scenario_exception"])}
        if sp == "calibration":
            # full timing is extracted and stored ONLY for calibration workpieces
            d = json.load(open(RAW / "json" / r["class_value"] / r["file_name"]))
            n_json_read += 1
            st = stage_durations(d)
            row = dict(base)
            for k in STEP_ORDER:
                s = st.get(k)
                if s and s["duration"] is not None:
                    row[f"{k}__duration"] = round(s["duration"], 6)
                    row[f"{k}__start"] = round(s["start"], 6)
                    row[f"{k}__end"] = round(s["end"], 6)
                    row[f"{k}__n"] = s["n"]
                else:
                    row[f"{k}__duration"] = ""
                    row[f"{k}__start"] = ""
                    row[f"{k}__end"] = ""
                    row[f"{k}__n"] = ""
            row["total_time"] = float(d["total time"])
            row["n_steps"] = len(d["tightening steps"])
            row["result_json"] = d["result"]
            cal_rows.append(row)
        else:
            # identifiers ONLY — no timing fields (firewall)
            held_rows.append(base)

    assert len(cal_rows) == 2500, f"expected 2500 calibration ops, got {len(cal_rows)}"
    assert len(held_rows) == 2500, f"expected 2500 held-out ops, got {len(held_rows)}"

    # calibration view
    cal_cols = list(cal_rows[0].keys())
    with open(OUT / "calibration_view.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cal_cols)
        w.writeheader()
        w.writerows(cal_rows)
    log["wrote"].append("calibration_view.csv")

    # held-out view (identifiers only)
    held_cols = list(held_rows[0].keys())
    with open(OUT / "heldout_view.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=held_cols)
        w.writeheader()
        w.writerows(held_rows)
    log["wrote"].append("heldout_view.csv")

    # ---- 4. structural validity of held-out (counts only, no timing) ----
    hd = pd.DataFrame(held_rows)
    summary = {
        "calibration_ops": len(cal_rows),
        "heldout_ops": len(held_rows),
        "heldout_unique_workpieces": hd["workpiece_id"].nunique(),
        "heldout_classes": int(hd["class"].nunique()),
        "heldout_normal_ops": int((hd["condition"] == "normal").sum()),
        "heldout_faulty_ops": int((hd["condition"] == "faulty").sum()),
        "heldout_OK_ops": int((hd["result"] == "OK").sum()),
        "heldout_NOK_ops": int((hd["result"] == "NOK").sum()),
        "heldout_timing_read": False,
    }
    with open(OUT / "heldout_structural.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(summary.keys()))
        w.writeheader()
        w.writerow(summary)
    log["wrote"].append("heldout_structural.csv")

    # ---- 5. freeze log ----
    with open(OUT / "phase1_freeze_log.json", "w", encoding="utf-8") as f:
        json.dump(log, f, indent=2)
    print(f"firewall OK: {len(cal_rows)} calibration ops (timing), "
          f"{len(held_rows)} held-out ops (identifiers only), "
          f"{n_json_read} calibration JSON records read")

    # human-readable summary of held-out structure (allowed: counts/identifiers)
    print("held-out structural:", summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
