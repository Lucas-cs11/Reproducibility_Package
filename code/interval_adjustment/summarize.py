#!/usr/bin/env python3
"""Aggregate the three independent full-population runs into the required output set."""
from __future__ import annotations

import csv
import gzip
import json
import os
from collections import Counter, defaultdict
from pathlib import Path

# PORTABILITY PATCH: paths from env with package-relative defaults.
import os as _os
from pathlib import Path as _P

_HERE = _P(__file__).resolve()
PKG_ROOT = _HERE.parents[2]
# The shared 16,038-row AMB population is the delivered frozen record.
POP = _P(_os.environ.get(
    "TA_POPULATION",
    str(PKG_ROOT / "experiments/interval_adjustment/ambiguous_evaluation_parameters.csv.gz")))
# Per-method raw run records and the derived aggregate set are written OUTSIDE the
# package (README section 4: recomputation outputs default to ../reproduction_output/).
OUT_ROOT = PKG_ROOT.parent / "reproduction_output" / "interval_adjustment"
CKPT = _P(_os.environ.get("TA_CHECKPOINTS", str(OUT_ROOT / "checkpoints")))
RES = _P(_os.environ.get("TA_RESULTS", str(OUT_ROOT / "results")))
# Frozen 612-instance historical cohort id list (delivered in code/configs/).
CONFIG_IDS = PKG_ROOT / "code/configs/balanced_600_model_ids.txt"
EXPECTED_POP = 16038
METHODS = ["cpgld", "coquand", "exhaustive"]
FACTORS = ["n_machines", "n_parts", "ops_per_part", "wip_bound",
           "unobservable_ratio", "fault_locations", "interval_width_factor",
           "adjustable_ratio"]

PRIORITY_FIELDS = [
    "evaluation_id", "method", "status", "L", "H", "adjustable_ratio",
    "initial_model_hash", "repair_problem_hash", "n_adjustable_transitions",
    "representable_assignment_count", "runtime_seconds", "iterations",
    "candidate_evaluations", "verifier_calls", "LP_calls",
    "initial_critical_pair_count", "final_critical_pair_count",
    "modified_transition_count", "CI", "W", "final_model_hash",
    "task_predicate_pass", "fresh_reverification_verdict", "timeout_seconds",
    "timeout_phase", "error_type", "solve_status", "backend_status",
]


def load_population():
    rows = {}
    with gzip.open(POP, "rt", newline="") as f:
        for r in csv.DictReader(f):
            rows[r["evaluation_id"]] = r
    return rows


def load_method(method):
    recs = {}
    p = CKPT / f"{method}.jsonl"
    if not p.exists():
        return recs
    with open(p, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            recs[r["evaluation_id"]] = r
    return recs


def write_csv_gz(path, fieldnames, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "NA") for k in fieldnames})


def write_csv(path, fieldnames, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "NA") for k in fieldnames})


def main() -> int:
    pop = load_population()
    data = {m: load_method(m) for m in METHODS}
    RES.mkdir(parents=True, exist_ok=True)

    # ---- raw + per-method ------------------------------------------------
    raw_fields = PRIORITY_FIELDS + FACTORS + ["seed", "family"]
    all_rows = []
    for m in METHODS:
        rows = []
        for eid, rec in data[m].items():
            prow = pop.get(eid, {})
            row = dict(rec)
            for k in FACTORS + ["seed", "family"]:
                row[k] = prow.get(k, "NA")
            row["method"] = m
            rows.append(row)
        write_csv_gz(RES / f"full_adjustment_{m}.csv.gz", raw_fields, rows)
        all_rows.extend(rows)
    write_csv_gz(RES / "full_adjustment_raw.csv.gz", raw_fields, all_rows)

    # ---- summary (denominator is ALWAYS the frozen population) -----------
    summary = []
    for m in METHODS:
        c = Counter(r.get("status") for r in data[m].values())
        n = len(data[m])
        summary.append({
            "method": m,
            "population_denominator": EXPECTED_POP,
            "records": n,
            "VERIFIED_SUCCESS": c.get("VERIFIED_SUCCESS", 0),
            "FINITE_SEARCH_FAILURE": c.get("FINITE_SEARCH_FAILURE", 0),
            "NO_IMPROVING_CANDIDATE": c.get("NO_IMPROVING_CANDIDATE", 0),
            "INC": c.get("INC", 0),
            "TIMEOUT": c.get("TIMEOUT", 0),
            "ERROR": c.get("ERROR", 0),
            "VALIDATION_FAILURE": c.get("VALIDATION_FAILURE", 0),
            "success_rate_over_population": round(c.get("VERIFIED_SUCCESS", 0) / EXPECTED_POP, 6),
            "timeout_rate_over_population": round(c.get("TIMEOUT", 0) / EXPECTED_POP, 6),
        })
    write_csv(RES / "full_adjustment_summary.csv", list(summary[0].keys()), summary)

    # ---- by factor -------------------------------------------------------
    by_factor = []
    for m in METHODS:
        for fac in FACTORS:
            groups = defaultdict(Counter)
            for eid, rec in data[m].items():
                key = pop.get(eid, {}).get(fac, "NA")
                groups[key][rec.get("status")] += 1
            for key in sorted(groups, key=lambda x: str(x)):
                c = groups[key]
                by_factor.append({
                    "method": m, "factor": fac, "value": key,
                    "n": sum(c.values()),
                    "VERIFIED_SUCCESS": c.get("VERIFIED_SUCCESS", 0),
                    "FINITE_SEARCH_FAILURE": c.get("FINITE_SEARCH_FAILURE", 0),
                    "NO_IMPROVING_CANDIDATE": c.get("NO_IMPROVING_CANDIDATE", 0),
                    "INC": c.get("INC", 0),
                    "TIMEOUT": c.get("TIMEOUT", 0),
                    "ERROR": c.get("ERROR", 0),
                    "VALIDATION_FAILURE": c.get("VALIDATION_FAILURE", 0),
                    "success_rate_within_group": round(c.get("VERIFIED_SUCCESS", 0) / max(1, sum(c.values())), 6),
                })
    if by_factor:
        write_csv(RES / "full_adjustment_by_factor.csv",
                  list(by_factor[0].keys()), by_factor)

    # ---- common success (paired comparisons only; never a denominator) ---
    S = {m: {eid for eid, r in data[m].items() if r.get("status") == "VERIFIED_SUCCESS"}
         for m in METHODS}
    common = set.intersection(*S.values())
    rows = []
    for eid in sorted(common):
        row = {"evaluation_id": eid}
        for m in METHODS:
            r = data[m][eid]
            row[f"{m}_runtime_seconds"] = r.get("runtime_seconds", "NA")
            row[f"{m}_modified_transition_count"] = r.get("modified_transition_count", "NA")
            row[f"{m}_CI"] = r.get("CI", "NA")
            row[f"{m}_verifier_calls"] = r.get("verifier_calls", "NA")
            row[f"{m}_LP_calls"] = r.get("LP_calls", "NA")
        rows.append(row)
    cs_fields = ["evaluation_id"] + [f"{m}_{s}" for m in METHODS for s in
                                     ("runtime_seconds", "modified_transition_count", "CI",
                                      "verifier_calls", "LP_calls")]
    write_csv_gz(RES / "full_adjustment_common_success.csv.gz", cs_fields, rows)

    # ---- legacy 612 regression (historical; needs the frozen id list) -----
    if CONFIG_IDS.exists():
        legacy_ids = [l.strip() for l in
                      CONFIG_IDS.read_text(encoding="utf-8").splitlines() if l.strip()]
    else:
        # not shipped: the legacy-612 comparison is historical-only and is skipped
        legacy_ids = []
    inter = [i for i in legacy_ids if i in pop]
    old = {}
    for m, fn in (("cpgld", "repair_greedy_lp/repair_results.csv"),
                  ("coquand", "repair_coquand/repair_results.csv"),
                  ("exhaustive", "repair_exhaustive/repair_results.csv")):
        # PORTABILITY PATCH: the legacy-612 regression is historical-only; skip it when the
        # historical source directory is absent (it is not shipped with the reviewer package).
        p = _P(_os.environ.get("TA_LEGACY_RESULTS", "")) / fn
        if p.exists():
            with open(p, newline="") as f:
                old[m] = {r["model_id"]: r for r in csv.DictReader(f)}
        else:
            old[m] = {}
    reg = []
    for eid in inter:
        row = {"evaluation_id": eid, "in_new_population": True}
        for m in METHODS:
            o = old[m].get(eid, {})
            n = data[m].get(eid, {})
            row[f"old_{m}_status"] = o.get("repair_status", "NA")
            row[f"new_{m}_status"] = n.get("status", "NOT_RUN")
            row[f"old_{m}_modified"] = o.get("n_modified_transitions", "NA")
            row[f"new_{m}_modified"] = n.get("modified_transition_count", "NA")
            row[f"old_{m}_solve_status"] = o.get("solve_status", "NA")
            row[f"new_{m}_solve_status"] = n.get("solve_status", "NA")
        reg.append(row)
    reg_fields = ["evaluation_id", "in_new_population"] + \
        [f"{p}_{m}_{s}" for m in METHODS for p in ("old", "new")
         for s in ("status", "modified", "solve_status")]
    write_csv_gz(RES / "legacy_612_regression.csv.gz", reg_fields, reg)

    # ---- figure data -----------------------------------------------------
    panel_a = []
    for m in METHODS:
        c = Counter(r.get("status") for r in data[m].values())
        for st in ("VERIFIED_SUCCESS", "FINITE_SEARCH_FAILURE", "NO_IMPROVING_CANDIDATE",
                   "INC", "TIMEOUT", "ERROR", "VALIDATION_FAILURE"):
            if c.get(st):
                panel_a.append({"method": m, "status": st, "count": c[st],
                                "share_of_population": round(c[st] / EXPECTED_POP, 6)})
    write_csv(RES / "fig_panel_a_outcomes.csv", ["method", "status", "count", "share_of_population"], panel_a)
    paired = [r for r in rows if r.get("cpgld_runtime_seconds") not in (None, "NA")
              and r.get("coquand_runtime_seconds") not in (None, "NA")]
    write_csv(RES / "fig_panel_b_paired_runtime.csv",
              ["evaluation_id", "cpgld_runtime_seconds", "coquand_runtime_seconds"],
              paired)
    write_csv(RES / "fig_panel_c_modified_transitions.csv",
              ["evaluation_id", "cpgld_modified_transition_count", "coquand_modified_transition_count"],
              [r for r in rows])

    meta = {
        "methods": {m: len(data[m]) for m in METHODS},
        "population": len(pop),
        "common_success": {m: len(S[m]) for m in METHODS},
        "common_all_three": len(common),
        "common_cpgld_coquand": len(S["cpgld"] & S["coquand"]),
        "legacy_612_ids": len(legacy_ids),
        "legacy_ids_intersect_population": len(inter),
        "legacy_ids_not_in_population": len(legacy_ids) - len(inter),
    }
    with open(RES / "full_adjustment_config.json", "w") as f:
        json.dump(meta, f, indent=1)
    print(json.dumps(meta, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
