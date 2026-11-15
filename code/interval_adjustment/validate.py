#!/usr/bin/env python3
"""Integrity / correctness validation for the full-population adjustment experiment."""
from __future__ import annotations

import csv
import gzip
import json
import glob
import os
from collections import Counter, defaultdict
from pathlib import Path

# PORTABILITY PATCH: paths from CLI/env with package-relative defaults.
import os as _os
from pathlib import Path as _P

_HERE = _P(__file__).resolve()
PKG_ROOT = _HERE.parents[2]
# The delivered frozen 16,038-row AMB population.
POP = _P(_os.environ.get(
    "TA_POPULATION",
    str(PKG_ROOT / "experiments/interval_adjustment/ambiguous_evaluation_parameters.csv.gz")))
# Per-method run records and the validation report are read/written OUTSIDE the
# package (README section 4).
_OUT_ROOT = PKG_ROOT.parent / "reproduction_output" / "interval_adjustment"
CKPT = _P(_os.environ.get("TA_CHECKPOINTS", str(_OUT_ROOT / "checkpoints")))
OUT = _P(_os.environ.get(
    "TA_VALIDATION_OUT", str(_OUT_ROOT / "validation" / "full_adjustment_validation.json")))

METHODS = ["cpgld", "coquand", "exhaustive"]
EXPECTED_POP = 16038

SUCCESS = "VERIFIED_SUCCESS"
VALID_STATUSES = {
    "VERIFIED_SUCCESS", "FINITE_SEARCH_FAILURE", "NO_IMPROVING_CANDIDATE",
    "INC", "TIMEOUT", "ERROR", "VALIDATION_FAILURE",
}


def load_population():
    rows = []
    with gzip.open(POP, "rt", newline="") as f:
        for r in csv.DictReader(f):
            rows.append(r)
    return rows


def load_method(method):
    recs, dups = {}, []
    p = CKPT / f"{method}.jsonl"
    if not p.exists():
        return recs, dups
    with open(p, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            eid = r.get("evaluation_id")
            if eid in recs:
                dups.append(eid)
            recs[eid] = r
    return recs, dups


def is_na(v):
    return v in (None, "", "NA")


def main() -> int:
    pop = load_population()
    pop_ids = [r["evaluation_id"] for r in pop]
    pop_by_id = {r["evaluation_id"]: r for r in pop}

    report = {
        "generated_at": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
        "population": {
            "expected": EXPECTED_POP,
            "actual": len(pop),
            "unique_ids": len(set(pop_ids)),
            "duplicate_rows": len(pop_ids) - len(set(pop_ids)),
        },
        "population_sha256_file":
            "experiments/interval_adjustment/ambiguous_evaluation_parameters.sha256",
        # PORTABILITY PATCH: was an absolute author-machine path
        "methods": {},
    }

    hash_by_case = defaultdict(set)
    status_union = Counter()
    all_ok = True

    for method in METHODS:
        recs, dups = load_method(method)
        ids = set(recs)
        missing = sorted(set(pop_ids) - ids)
        unexpected = sorted(ids - set(pop_ids))
        statuses = Counter(r.get("status") for r in recs.values())
        status_union.update(statuses)

        invalid_status = {s: n for s, n in statuses.items() if s not in VALID_STATUSES}

        # success validation
        bad_success = []
        for eid, r in recs.items():
            if r.get("status") != SUCCESS:
                continue
            ok = (
                not is_na(r.get("final_model_hash"))
                and r.get("fresh_reverification_verdict") == "VER"
                and r.get("final_critical_pair_count") in (0, "0")
                and r.get("task_predicate_pass") is True
                and r.get("timeout_phase") in (None, "NA")
            )
            if not ok:
                bad_success.append(eid)
        n_success = statuses.get(SUCCESS, 0)

        # fixed-field consistency vs population
        lh_mismatch = []
        ar_mismatch = []
        for eid, r in recs.items():
            prow = pop_by_id.get(eid)
            if not prow:
                continue
            try:
                if int(r.get("L")) != int(prow["L"]) or abs(float(r.get("H")) - float(prow["H"])) > 1e-9:
                    lh_mismatch.append(eid)
            except (TypeError, ValueError):
                lh_mismatch.append(eid)
            try:
                if abs(float(r.get("adjustable_ratio")) - float(prow["adjustable_ratio"])) > 1e-12:
                    ar_mismatch.append(eid)
            except (TypeError, ValueError):
                ar_mismatch.append(eid)

        for eid, r in recs.items():
            h = r.get("initial_model_hash")
            if not is_na(h):
                hash_by_case[eid].add(h)

        closed = sum(statuses.values())
        closure_ok = (closed == EXPECTED_POP) if not missing else None

        methods_report = {
            "records": len(recs),
            "expected": EXPECTED_POP,
            "missing_ids": len(missing),
            "unexpected_ids": len(unexpected),
            "duplicate_keys": len(dups),
            "status_counts": dict(statuses),
            "invalid_statuses": invalid_status,
            "success_count": n_success,
            "success_rate_of_population": (n_success / EXPECTED_POP) if EXPECTED_POP else None,
            "sum_of_statuses": closed,
            "closure_equals_population": closure_ok,
            "success_validation_failures": bad_success[:20],
            "n_success_validation_failures": len(bad_success),
            "L_H_mismatch_vs_population": lh_mismatch[:20],
            "n_L_H_mismatch": len(lh_mismatch),
            "adjustable_ratio_mismatch": ar_mismatch[:20],
            "n_adjustable_ratio_mismatch": len(ar_mismatch),
            "missing_sample": missing[:10],
            "unexpected_sample": unexpected[:10],
        }
        report["methods"][method] = methods_report

        if (missing or unexpected or dups or invalid_status or bad_success
                or lh_mismatch or ar_mismatch):
            all_ok = False

    # cross-method model hash consistency
    hash_conflicts = {eid: sorted(hs) for eid, hs in hash_by_case.items() if len(hs) > 1}
    report["cross_method_initial_model_hash_conflicts"] = {
        "n": len(hash_conflicts), "sample": dict(list(hash_conflicts.items())[:5])}
    if hash_conflicts:
        all_ok = False

    total_records = sum(m["records"] for m in report["methods"].values())
    report["totals"] = {
        "method_case_records": total_records,
        "expected_if_all_three_complete": EXPECTED_POP * 3,
        "status_union": dict(status_union),
    }

    # common success cohorts (only meaningful once all three methods are complete)
    s = {}
    for method in METHODS:
        recs, _ = load_method(method)
        s[method] = {eid for eid, r in recs.items() if r.get("status") == SUCCESS}
    common_all = set.intersection(*[s[m] for m in METHODS]) if all(s[m] for m in METHODS) else set()
    report["common_success"] = {
        "cpgld": len(s["cpgld"]),
        "coquand": len(s["coquand"]),
        "exhaustive": len(s["exhaustive"]),
        "all_three": len(common_all),
        "cpgld_and_coquand": len(s["cpgld"] & s["coquand"]),
        "cpgld_and_exhaustive": len(s["cpgld"] & s["exhaustive"]),
    }

    complete = all(report["methods"][m]["records"] == EXPECTED_POP for m in METHODS)
    report["experiment_complete"] = complete
    report["PASS"] = bool(all_ok and complete and not hash_conflicts)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w") as f:
        json.dump(report, f, indent=1)
    print(json.dumps({k: report[k] for k in (
        "population", "totals", "common_success", "experiment_complete", "PASS")},
        indent=1))
    for m in METHODS:
        mr = report["methods"][m]
        print(f"[{m}] records={mr['records']}/{EXPECTED_POP} status={mr['status_counts']} "
              f"bad_success={mr['n_success_validation_failures']} "
              f"missing={mr['missing_ids']} dup={mr['duplicate_keys']}")
    return 0 if report["PASS"] or not complete else 1


if __name__ == "__main__":
    raise SystemExit(main())
