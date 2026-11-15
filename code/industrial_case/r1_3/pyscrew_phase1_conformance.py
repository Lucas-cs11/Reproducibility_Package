#!/usr/bin/env python3
"""
R1-3 Phase 1 — Step 7: calibration conformance test (Section 14), STRATIFIED
===========================================================================

Every eligible calibration trace must be represented by the frozen model for
its (class, location, condition) cell:

  * normal-condition completed trace at location loc -> per-location pooled
    normal branch intervals (models/{any}__{loc}.yaml)
  * faulty-condition completed trace of G5 class c at location loc ->
    class-c location-loc fault branch intervals (models/{c}__{loc}.yaml)
  * completion duration (= sum of the four stage firing delays, Section-4
    convention) <= H

The frozen intervals are read from the frozen per-instance model YAML files
(models/{class}__{location}.yaml), which are the single source of truth
produced by the calibration step. A trace is represented iff every stage
duration lies inside the interval of the matching branch AND the completion
duration does not exceed the horizon H.

Because the intervals are the min/max envelopes of exactly these traces,
conformance is guaranteed by construction; the test verifies the frozen
artifacts are internally consistent (no representation gap). If any eligible
trace falls outside the frozen intervals, the protocol STOP condition fires.

Cells with NO frozen model (303_less-glass-fiber right: 0 completed-fault
calibration traces) have no fault branch to check; any completed fault trace
there would be reported as NO_FROZEN_MODEL (none occur by construction).

Output:
  data/pyscrew/r1_3/phase1/calibration_conformance.csv
"""
from __future__ import annotations
import os

import csv
import sys
from collections import Counter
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
# transition name -> stage key (both branches)
TRANS_TO_STAGE = {f"t_{M.STAGE_KEYS[i]}_{cond}": M.STAGE_KEYS[i]
                  for i in range(4) for cond in ("N", "F")}


def load_model_branches(path: Path):
    """Return (H, {('N'|'F', stage_key): (l, u)}) for a frozen model YAML."""
    data = yaml.safe_load(open(path, encoding="utf-8"))
    H = float(data["bounds"]["H"])
    iv = {}
    for t in data["transitions"]:
        key = TRANS_TO_STAGE.get(t["id"])
        if key is not None:
            cond = "N" if t["id"].endswith("_N") else "F"
            iv[(cond, key)] = (float(t["interval"][0]), float(t["interval"][1]))
    return H, iv


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    cal = list(csv.DictReader(open(OUT / "calibration_view.csv", encoding="utf-8")))

    # Load frozen intervals keyed by (class, location) from the model YAMLs.
    norm_iv = {}        # location -> {stage_key: (l, u)}
    fault_iv = {}       # (class, location) -> {stage_key: (l, u)}
    H_global = None
    for mf in sorted((OUT / "models").glob("*.yaml")):
        stem = mf.stem
        cls, loc = stem.rsplit("__", 1)
        H, iv = load_model_branches(mf)
        if H_global is None:
            H_global = H
        assert H == H_global, f"mismatched H in {mf.name}"
        if loc not in norm_iv:
            norm_iv[loc] = {k: iv[("N", k)] for k in M.STAGE_KEYS}
        fault_iv[(cls, loc)] = {k: iv[("F", k)] for k in M.STAGE_KEYS}

    def _dur(r, k):
        v = r[STAGE_DUR_COLS[k]]
        return float(v) if v != "" else None

    def _all_windows(r):
        return all(_dur(r, k) is not None for k in M.STAGE_KEYS)

    rows = []
    counter = Counter()
    for r in cal:
        if r["result"] != "OK":
            continue  # eligible = completed traces only
        cls = r["class"]
        cond = r["condition"]
        loc = r["location"]

        if cond == "normal":
            branch_iv = norm_iv[loc]
            branch = "N"
        elif (cls, loc) in fault_iv:
            branch_iv = fault_iv[(cls, loc)]
            branch = "F"
        else:
            # faulty completed trace of a non-G5 class, or a cell with no
            # frozen model (303-right): out of model scope
            status = "NO_FROZEN_MODEL" if cls in norm_iv and loc in norm_iv \
                else "OUT_OF_SCOPE_F_NON_G5"
            counter[status] += 1
            rows.append({
                "run_id": r["run_id"], "file_name": r["file_name"], "class": cls,
                "location": loc, "condition": cond, "exception": r["exception"],
                "branch": "", **{f"{k}_dur": "" for k in M.STAGE_KEYS},
                **{f"{k}_l": "" for k in M.STAGE_KEYS},
                **{f"{k}_u": "" for k in M.STAGE_KEYS},
                **{f"{k}_in": "" for k in M.STAGE_KEYS},
                "completion_dur": "", "H": f"{H_global:.6f}", "completion_le_H": "",
                "missing_windows": "", "overall_represented": status,
            })
            continue

        row = {
            "run_id": r["run_id"], "file_name": r["file_name"], "class": cls,
            "location": loc, "condition": cond, "exception": r["exception"],
            "branch": branch,
        }

        # Eligibility: a completed trace with a missing stage window cannot be
        # assigned a firing delay for that stage (raw step result=OK but empty
        # graph.time values; 4 traces, all class 203). It is NOT representable
        # by a model whose completion time = sum of four firing delays. This is
        # a uniform class-agnostic data-completeness rule (documented).
        if not _all_windows(r):
            missing = [k for k in M.STAGE_KEYS if _dur(r, k) is None]
            row.update({f"{k}_dur": "" for k in M.STAGE_KEYS})
            row.update({f"{k}_l": "" for k in M.STAGE_KEYS})
            row.update({f"{k}_u": "" for k in M.STAGE_KEYS})
            row.update({f"{k}_in": "" for k in M.STAGE_KEYS})
            row["completion_dur"] = ""
            row["H"] = f"{H_global:.6f}"
            row["completion_le_H"] = ""
            row["missing_windows"] = "+".join(missing)
            row["overall_represented"] = "INELIGIBLE"
            rows.append(row)
            counter[("ineligible", tuple(missing))] += 1
            continue

        overall = True
        stage_durs = []
        for k in M.STAGE_KEYS:
            d = _dur(r, k)
            l, u = branch_iv[k]
            inside = (d is not None and l <= d <= u)
            row[f"{k}_dur"] = "" if d is None else f"{d:.6f}"
            row[f"{k}_l"] = f"{l:.6f}"
            row[f"{k}_u"] = f"{u:.6f}"
            row[f"{k}_in"] = "1" if inside else "0"
            overall = overall and inside
            if d is not None:
                stage_durs.append(d)
        comp = sum(stage_durs)
        row["completion_dur"] = f"{comp:.6f}"
        row["H"] = f"{H_global:.6f}"
        row["completion_le_H"] = "1" if comp <= H_global + 1e-9 else "0"
        row["missing_windows"] = ""
        row["overall_represented"] = "1" if (overall and comp <= H_global + 1e-9) else "0"
        rows.append(row)
        key = (cls, loc, cond, branch)
        counter[key] += 1
        if row["overall_represented"] == "0":
            counter["NOT_REPRESENTED"] += 1

    cols = ["run_id", "file_name", "class", "location", "condition", "exception", "branch"] + \
        [f"{k}_{s}" for k in M.STAGE_KEYS for s in ("dur", "l", "u", "in")] + \
        ["completion_dur", "H", "completion_le_H", "missing_windows", "overall_represented"]
    with open(OUT / "calibration_conformance.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)

    n = len(rows)
    n_bad = sum(1 for r in rows if r["overall_represented"] == "0")
    n_elig = sum(1 for r in rows if r["overall_represented"] in ("0", "1"))
    n_inelig = sum(1 for r in rows if r["overall_represented"] == "INELIGIBLE")
    n_nofz = sum(1 for r in rows if r["overall_represented"] == "NO_FROZEN_MODEL")
    n_oot = sum(1 for r in rows if r["overall_represented"] == "OUT_OF_SCOPE_F_NON_G5")
    inelig_detail = {k[1]: v for k, v in counter.items() if isinstance(k, tuple) and k[0] == "ineligible"}
    n_N = sum(1 for r in rows if r["branch"] == "N")
    n_F = sum(1 for r in rows if r["branch"] == "F" and r["overall_represented"] in ("0", "1"))
    print(f"completed calibration traces: {n}")
    print(f"  eligible (all 4 windows): {n_elig}  (N={n_N}, F-G5={n_F})")
    print(f"  ineligible (missing window): {n_inelig} {dict(inelig_detail) if inelig_detail else ''}")
    print(f"  no frozen model (303-right): {n_nofz}   out-of-scope faulty non-G5: {n_oot}")
    print(f"eligible traces represented by frozen model: {n_elig - n_bad}/{n_elig} "
          f"({(n_elig - n_bad) / n_elig * 100:.2f}%)  not-represented: {n_bad}")
    if n_bad > 0:
        print("STOP-CONDITION: eligible calibration traces fall outside the frozen model")
        return 2
    print("Section 14 conformance: PASS (no representation gap over eligible traces)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
