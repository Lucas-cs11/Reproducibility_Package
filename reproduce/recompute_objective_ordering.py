#!/usr/bin/env python3
"""Independently recompute the objective-ordering pairwise statistics.

This script regenerates, from the frozen raw per-case records only, the pairwise
evidence table for the 50 co-successful instances comparing the baseline
lexicographic objective O0 = (|K|, W, C_I, m_I) with the cost-prioritized
objective O2 = (|K|, C_I, W, m_I) at the base candidate density.

Two DISTINCT boolean conditions are computed per paired instance and are never
conflated:

  modified_transition_set_changed
      the SET of modified transition identities differs between O0 and O2;
  full_interval_assignment_changed
      the COMPLETE firing-interval assignment differs between O0 and O2, i.e.
      there exists a transition whose final interval endpoint pair differs
      (endpoints are compared as exact rationals, never as floats).

A transition that is not modified under either objective keeps its original
interval under both (the two runs share the same original model, verified via
the identical reference fingerprint), so comparing the final interval maps over
the union of modified transitions is equivalent to comparing the full
assignment.  A pair with an equal modified-transition SET may still differ in
the full assignment; the set condition must never be used to infer the
assignment condition.

Traceability: every output row carries the model_id (the frozen record identity)
and the O0/O2 objective tuples from which the values were derived.

Usage (from the package root):
    python3 reproduce/recompute_objective_ordering.py --output-root /outside/dir
    python3 reproduce/recompute_objective_ordering.py --check

`--check` recomputes the table and compares it against the delivered
experiments/adjustment_sensitivity/r35b_objective_cost_evidence.csv; it exits
non-zero on any difference and writes nothing.

Outputs (written only outside the package):
    objective_ordering_pairwise.csv     per-pair evidence table
    objective_ordering_summary.json     cohort definition and aggregate statistics
"""
from __future__ import annotations

import argparse
import ast
import csv
import hashlib
import json
import statistics
import sys
sys.dont_write_bytecode = True
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "experiments/adjustment_sensitivity/candidate_density_and_objective_results.csv"
DELIVERED = ROOT / "experiments/adjustment_sensitivity/r35b_objective_cost_evidence.csv"

sys.path.insert(0, str(ROOT / "code"))
from output_paths import (  # noqa: E402
    resolve_output_root, prepare_output_root, add_output_root_argument,
)

csv.field_size_limit(sys.maxsize)

# Objective tuple layouts (code/src/repair/algorithm.py, OBJECTIVE_VARIANTS).
# O0 = (|K|, W, C_I, m_I); O2 = (|K|, C_I, W, m_I).
CI_INDEX = {"O0": 2, "O1": 3, "O2": 1, "O3": 2}
MI_INDEX = {"O0": 3, "O1": 2, "O2": 3}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_interval(text: str):
    lo, hi = text.strip().strip("[]").split(",")
    return (Fraction(lo.strip()), Fraction(hi.strip()))


def load_task_audit(row):
    text = row["task_audit"]
    if not text:
        return None
    return ast.literal_eval(text)


def final_objective(row):
    """Objective tuple recorded in the terminal 'final' audit entry."""
    audit = load_task_audit(row)
    if audit is None:
        return None
    for entry in audit["entries"]:
        if entry["step"] == "final":
            return entry["objective_before"]
    return None


def reconstruct_final_assignment(row):
    """Final interval map and independently derived (C_I, m_I) from the adopted chain.

    Only entries with disposition 'adopted' change the model; the final interval
    of a transition is the 'after' interval of its last adopted change.
    """
    audit = load_task_audit(row)
    if audit is None:
        return {}, Fraction(0), 0
    original, final = {}, {}
    for entry in audit["entries"]:
        if entry.get("disposition") != "adopted":
            continue
        for name, before, after in (entry.get("changes") or []):
            if name not in original:
                original[name] = parse_interval(before)
            final[name] = parse_interval(after)
    ci = sum((abs(final[n][0] - original[n][0]) + abs(final[n][1] - original[n][1])
              for n in final), Fraction(0))
    return final, ci, len(final)


def is_success(row) -> bool:
    return (row["execution_status"] == "COMPLETED"
            and row["repair_status"] == "SUCCESS")


def select_base_variants(rows):
    """One record per (variant, model_id) at base density.

    The frozen CSV contains a small number of timeout/re-run duplicate rows; the
    rule is deterministic: keep the COMPLETED record when one exists, otherwise
    the first record encountered.
    """
    selected = {}
    for row in rows:
        if row["candidate_density"] != "base":
            continue
        variant = row["objective_variant"]
        if variant not in CI_INDEX:
            continue
        per_variant = selected.setdefault(variant, {})
        model = row["model_id"]
        previous = per_variant.get(model)
        if previous is None or (previous["execution_status"] != "COMPLETED"
                                and row["execution_status"] == "COMPLETED"):
            per_variant[model] = row
    return selected


def validate_extraction(rows):
    """The recorded final objective must equal the value reconstructed from the
    adopted change chain (C_I component, m_I component, modified set)."""
    checked = 0
    inconsistencies = []
    for row in rows:
        if not is_success(row):
            continue
        variant = row["objective_variant"]
        final, ci, mi = reconstruct_final_assignment(row)
        recorded = final_objective(row)
        checked += 1
        if recorded is None:
            inconsistencies.append((row["model_id"], variant, "missing_final_objective"))
            continue
        if Fraction(str(recorded[CI_INDEX[variant]])) != ci:
            inconsistencies.append((row["model_id"], variant, "C_I"))
        if variant != "O3" and recorded[MI_INDEX[variant]] != mi:
            inconsistencies.append((row["model_id"], variant, "m_I"))
        recorded_set = set(ast.literal_eval(row["modified_transitions"])) \
            if row["modified_transitions"] else set()
        if recorded_set != set(final):
            inconsistencies.append((row["model_id"], variant, "modified_set"))
    return checked, inconsistencies


def compute_pairs():
    rows = list(csv.DictReader(RAW.open()))
    by_variant = select_base_variants(rows)
    o0, o2 = by_variant["O0"], by_variant["O2"]

    # Same original model under both objectives: reference fingerprints equal
    # (compared on the co-successful cohort, where both audits are complete).
    fingerprint_mismatch = []
    for m in sorted(set(o0) & set(o2)):
        a0, a2 = load_task_audit(o0[m]), load_task_audit(o2[m])
        if a0 is None or a2 is None:
            continue
        if (a0["reference_snapshot"]["reference_fingerprint"]
                != a2["reference_snapshot"]["reference_fingerprint"]):
            fingerprint_mismatch.append(m)

    cohort = sorted(m for m in set(o0) & set(o2) if is_success(o0[m]) and is_success(o2[m]))

    pairs = []
    for model in cohort:
        r0, r2 = o0[model], o2[model]
        f0, ci0, mi0 = reconstruct_final_assignment(r0)
        f2, ci2, mi2 = reconstruct_final_assignment(r2)
        set0, set2 = set(f0), set(f2)
        names = set0 | set2
        assignment_changed = any(f0.get(n) != f2.get(n) for n in names)
        pairs.append({
            "model_id": model,
            "modified_transition_set_changed": int(set0 != set2),
            "full_interval_assignment_changed": int(assignment_changed),
            "o0_C_I": str(ci0),
            "o2_C_I": str(ci2),
            "delta_C_I": str(ci2 - ci0),
            "o0_m_I": mi0,
            "o2_m_I": mi2,
            "delta_m_I": mi2 - mi0,
            "o0_final_objective_tuple": "|".join(str(x) for x in final_objective(r0)),
            "o2_final_objective_tuple": "|".join(str(x) for x in final_objective(r2)),
        })
    # Control comparisons: O1 and O3 against O0 (expected to leave the
    # assignment unchanged; recomputed here rather than assumed).
    controls = {}
    for variant in ("O1", "O3"):
        ov = by_variant[variant]
        changed = 0
        common = 0
        for model in cohort:
            if model not in ov or not is_success(ov[model]):
                continue
            common += 1
            fv, _, _ = reconstruct_final_assignment(ov[model])
            f0, _, _ = reconstruct_final_assignment(o0[model])
            if any(f0.get(n) != fv.get(n) for n in set(f0) | set(fv)):
                changed += 1
        controls[f"{variant}_full_interval_assignment_changed"] = changed
        controls[f"{variant}_cohort_common"] = common
    return rows, cohort, pairs, fingerprint_mismatch, controls


def summarize(cohort, pairs, controls):
    n = len(pairs)
    set_changed = [p for p in pairs if p["modified_transition_set_changed"]]
    assignment_changed = [p for p in pairs if p["full_interval_assignment_changed"]]
    dci_all = [Fraction(p["delta_C_I"]) for p in pairs]
    dmi_all = [p["delta_m_I"] for p in pairs]
    dci_set = [Fraction(p["delta_C_I"]) for p in set_changed]
    dmi_set = [p["delta_m_I"] for p in set_changed]

    def med_frac(values):
        return str(statistics.median(values)) if values else None

    # Keys intentionally match the "recomputation" block of the delivered
    # experiments/adjustment_sensitivity/r35b_objective_cost_evidence.json so the
    # two can be compared directly (see reproduce_sensitivity.py and
    # code/tests/regression/test_objective_ordering_evidence.py).
    return {
        "cohort_definition": ("base candidate density; execution_status COMPLETED and "
                              "repair_status SUCCESS under BOTH O0 and O2 (intersection); "
                              "one record per model (deterministic timeout/rerun dedup)"),
        "cohort_size": n,
        "modified_transition_set_changed": len(set_changed),
        "full_interval_assignment_changed": len(assignment_changed),
        "median_delta_m_I_all": statistics.median(dmi_all),
        "median_delta_m_I_set_changed31": statistics.median(dmi_set),
        "median_delta_C_I_all50": med_frac(dci_all),
        "median_delta_C_I_set_changed31": med_frac(dci_set),
        "n_set_changed31_strictly_lower_C_I": sum(1 for v in dci_set if v < 0),
        "n_set_changed31_strictly_higher_C_I": sum(1 for v in dci_set if v > 0),
        "n_set_changed31_equal_C_I": sum(1 for v in dci_set if v == 0),
        "n_all50_strictly_lower_C_I": sum(1 for v in dci_all if v < 0),
        "all_set_changed_fewer_modified_transitions": all(v < 0 for v in dmi_set),
        "O1_full_interval_assignment_changed": controls["O1_full_interval_assignment_changed"],
        "O3_full_interval_assignment_changed": controls["O3_full_interval_assignment_changed"],
        "definitions": {
            "modified_transition_set_changed": "set of modified transition identities differs between O0 and O2",
            "full_interval_assignment_changed": "complete firing-interval assignment differs between O0 and O2 (exact rational endpoint comparison)",
        },
    }


FIELDS = ["model_id", "modified_transition_set_changed",
          "full_interval_assignment_changed", "o0_C_I", "o2_C_I", "delta_C_I",
          "o0_m_I", "o2_m_I", "delta_m_I",
          "o0_final_objective_tuple", "o2_final_objective_tuple"]


def write_pairwise(path: Path, pairs):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS)
        writer.writeheader()
        for pair in pairs:
            writer.writerow(pair)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    add_output_root_argument(parser)
    parser.add_argument("--check", action="store_true",
                        help="compare the recomputed table with the delivered evidence CSV "
                             "and exit non-zero on any difference (writes nothing)")
    args = parser.parse_args()

    rows, cohort, pairs, fingerprint_mismatch, controls = compute_pairs()

    checked, inconsistencies = validate_extraction(rows)
    print(json.dumps({
        "raw_table": str(RAW.relative_to(ROOT)),
        "raw_sha256": sha256(RAW),
        "raw_rows": len(rows),
        "extraction_validation_records": checked,
        "extraction_validation_inconsistencies": len(inconsistencies),
        "reference_fingerprint_mismatches": len(fingerprint_mismatch),
    }, indent=2))
    if inconsistencies or fingerprint_mismatch:
        print("FAIL: extraction validation failed", file=sys.stderr)
        return 1

    summary = summarize(cohort, pairs, controls)
    print(json.dumps(summary, indent=2))

    if args.check:
        failures = []
        # 1. delivered per-pair CSV must equal the recomputation
        delivered = list(csv.DictReader(DELIVERED.open()))
        recomputed = [{k: str(p[k]) for k in FIELDS} for p in pairs]
        delivered_norm = [{k: row[k] for k in FIELDS} for row in delivered]
        if recomputed != delivered_norm:
            failures.append(f"pairwise table differs from {DELIVERED.relative_to(ROOT)}")
        # 2. delivered evidence JSON recomputation block must equal this summary
        evidence_json = ROOT / "experiments/adjustment_sensitivity/r35b_objective_cost_evidence.json"
        ev = json.loads(evidence_json.read_text())["recomputation"]
        for key, value in summary.items():
            if key in ("cohort_definition", "definitions"):
                continue
            if key not in ev:
                failures.append(f"evidence JSON recomputation block missing key {key}")
            elif ev[key] != value:
                failures.append(
                    f"evidence JSON recomputation[{key}]={ev[key]!r} != recomputed {value!r}")
        if failures:
            for f_ in failures:
                print(f"CHECK FAIL: {f_}", file=sys.stderr)
            return 1
        print(f"CHECK PASS: delivered pairwise table matches recomputation ({len(recomputed)} pairs) "
              f"and evidence JSON recomputation block matches this summary")
        return 0

    out_root = prepare_output_root(resolve_output_root(
        args.output_root, default_subdir="reproduction_output",
        tool="objective_ordering"))
    write_pairwise(out_root / "objective_ordering_pairwise.csv", pairs)
    (out_root / "objective_ordering_summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"written: {out_root / 'objective_ordering_pairwise.csv'}")
    print(f"written: {out_root / 'objective_ordering_summary.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
