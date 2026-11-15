"""Regression tests for the objective-ordering pairwise evidence pipeline.

The delivered per-pair table and the recomputation block of the evidence JSON
must both be regenerable from the frozen raw per-case table by
``reproduce/recompute_objective_ordering.py``.  These tests enforce that data
flow with independent minimal implementations, so no single script can define
the answer by itself:

1. the package script's ``--check`` mode must pass (raw table -> delivered
   CSV + JSON block);
2. recounting the delivered CSV alone must reproduce the aggregate values;
3. an independent minimal re-extraction from the raw table must reproduce the
   cohort size and both change conditions.
"""
from __future__ import annotations

import ast
import csv
import json
import statistics
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[3]
RAW = PACKAGE_ROOT / "experiments/adjustment_sensitivity/candidate_density_and_objective_results.csv"
DELIVERED_CSV = PACKAGE_ROOT / "experiments/adjustment_sensitivity/r35b_objective_cost_evidence.csv"
EVIDENCE_JSON = PACKAGE_ROOT / "experiments/adjustment_sensitivity/r35b_objective_cost_evidence.json"

csv.field_size_limit(sys.maxsize)


def test_recompute_script_check_mode_passes():
    """The package script must regenerate the delivered table from the raw data."""
    proc = subprocess.run(
        [sys.executable, str(PACKAGE_ROOT / "reproduce/recompute_objective_ordering.py"),
         "--check"],
        capture_output=True, text=True, timeout=300,
        env={"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"},
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert "CHECK PASS" in proc.stdout


def test_aggregates_recounted_from_delivered_csv():
    """Independent recount from the delivered per-pair CSV only."""
    rows = list(csv.DictReader(DELIVERED_CSV.open()))
    assert len(rows) == 50
    set_changed = [r for r in rows if int(r["modified_transition_set_changed"]) == 1]
    assignment_changed = [r for r in rows if int(r["full_interval_assignment_changed"]) == 1]
    assert len(set_changed) == 31
    assert len(assignment_changed) == 47
    deltas = [Fraction(r["delta_C_I"]) for r in set_changed]
    assert str(statistics.median(deltas)) == "9/8"
    assert sum(1 for d in deltas if d < 0) == 7
    assert statistics.median([int(r["delta_m_I"]) for r in set_changed]) == -1

    evidence = json.loads(EVIDENCE_JSON.read_text())["recomputation"]
    assert evidence["modified_transition_set_changed"] == len(set_changed)
    assert evidence["full_interval_assignment_changed"] == len(assignment_changed)
    assert evidence["median_delta_C_I_set_changed31"] == str(statistics.median(deltas))
    assert evidence["n_set_changed31_strictly_lower_C_I"] == sum(1 for d in deltas if d < 0)


def _minimal_final_map(task_audit_text):
    """Deliberately independent minimal re-extraction of the final interval map."""
    audit = ast.literal_eval(task_audit_text)
    final = {}
    for entry in audit["entries"]:
        if entry.get("disposition") != "adopted":
            continue
        for name, _before, after in (entry.get("changes") or []):
            lo, hi = after.strip().strip("[]").split(",")
            final[name] = (Fraction(lo.strip()), Fraction(hi.strip()))
    return final


def test_cohort_and_conditions_from_raw_table():
    """Independent minimal re-extraction from the frozen raw table."""
    rows = list(csv.DictReader(RAW.open()))
    selected = {}
    for row in rows:
        if row["candidate_density"] != "base" or row["objective_variant"] not in ("O0", "O2"):
            continue
        per_variant = selected.setdefault(row["objective_variant"], {})
        model = row["model_id"]
        previous = per_variant.get(model)
        if previous is None or (previous["execution_status"] != "COMPLETED"
                                and row["execution_status"] == "COMPLETED"):
            per_variant[model] = row
    o0, o2 = selected["O0"], selected["O2"]
    success = lambda r: (r["execution_status"] == "COMPLETED"
                         and r["repair_status"] == "SUCCESS")
    cohort = sorted(m for m in set(o0) & set(o2) if success(o0[m]) and success(o2[m]))
    assert len(cohort) == 50
    set_changed = 0
    assignment_changed = 0
    for model in cohort:
        f0 = _minimal_final_map(o0[model]["task_audit"])
        f2 = _minimal_final_map(o2[model]["task_audit"])
        if set(f0) != set(f2):
            set_changed += 1
        if any(f0.get(n) != f2.get(n) for n in set(f0) | set(f2)):
            assignment_changed += 1
    assert set_changed == 31
    assert assignment_changed == 47
