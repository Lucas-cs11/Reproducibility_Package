#!/usr/bin/env python3
"""Freeze the full AMB adjustment population from the baseline verification benchmark.

Source of truth: the delivered canonical per-evaluation record
`experiments/verification/verification_results.csv.gz` (36,450 baseline evaluations
of the corrected history-preserving reference run).

Rules (per task spec):
  * exactly 36,450 baseline evaluations
  * select verdict == AMB  -> must be exactly 16,038
  * NO dedup by configuration, NO old-612 list, NO result-oriented filtering
  * evaluation_id must be unique
"""
from __future__ import annotations

import csv
import gzip
import hashlib
import json
import os
import sys
from collections import Counter

# PORTABILITY PATCH: paths resolve from this file / CLI instead of the author's workspace.
# The source record is the same canonical 36,450-row benchmark result (shipped as .csv.gz).
from pathlib import Path as _P

_HERE = _P(__file__).resolve()
PKG_ROOT = _HERE.parents[2]
SRC = os.environ.get(
    "TA_POPULATION_SOURCE",
    str(PKG_ROOT / "experiments/verification/verification_results.csv.gz"))
# Outputs are written OUTSIDE the package (README section 4).
OUT_DIR = os.environ.get(
    "TA_POPULATION_OUT",
    str(PKG_ROOT.parent / "reproduction_output" / "interval_adjustment" / "population"))
OUT_CSV = os.path.join(OUT_DIR, "full_amb_population.csv.gz")
OUT_SHA = os.path.join(OUT_DIR, "full_amb_population_sha256.txt")
OUT_JSON = os.path.join(OUT_DIR, "full_amb_population_meta.json")

PARAM_FIELDS = [
    "n_machines", "n_parts", "ops_per_part", "wip_bound",
    "unobservable_ratio", "fault_locations",
    "interval_width_factor", "adjustable_ratio", "seed",
]
KEEP = ["evaluation_id", *PARAM_FIELDS, "L", "H", "family", "n_places", "n_transitions"]


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    if not os.path.exists(SRC):
        sys.exit(f"missing source: {SRC}")

    rows = []
    _op = gzip.open if SRC.endswith(".gz") else open   # PORTABILITY PATCH: accept .csv.gz
    with _op(SRC, "rt", newline="") as f:
        reader = csv.DictReader(f)
        header = reader.fieldnames
        for r in reader:
            rows.append(r)

    n_rows = len(rows)
    verdicts = Counter(r["verdict"] for r in rows)
    ids = [r["model_id"] for r in rows]

    amb = [r for r in rows if r["verdict"] == "AMB"]
    amb_ids = [r["model_id"] for r in amb]

    checks = {
        "source_rows": n_rows,
        "expected_rows": 36450,
        "rows_ok": n_rows == 36450,
        "verdict_counts": dict(verdicts),
        "amb_rows": len(amb),
        "expected_amb": 16038,
        "amb_ok": len(amb) == 16038,
        "unique_model_ids_all": len(set(ids)) == len(ids),
        "unique_model_ids_amb": len(set(amb_ids)) == len(amb_ids),
        "dup_amb_ids": len(amb_ids) - len(set(amb_ids)),
        "source_header": header,
    }
    print(json.dumps(checks, indent=1, default=str))

    if not (checks["rows_ok"] and checks["amb_ok"] and checks["unique_model_ids_amb"]):
        sys.exit("FATAL: population preconditions failed")

    amb.sort(key=lambda r: (
        int(r["n_machines"]), int(r["n_parts"]), int(r["ops_per_part"]),
        int(r["wip_bound"]), float(r["unobservable_ratio"]), int(r["fault_locations"]),
        float(r["interval_width_factor"]), float(r["adjustable_ratio"]), int(r["seed"]),
    ))

    os.makedirs(os.path.dirname(OUT_CSV), exist_ok=True)
    with gzip.open(OUT_CSV, "wt", newline="") as f:
        w = csv.DictWriter(f, fieldnames=KEEP, extrasaction="ignore")
        w.writeheader()
        for r in amb:
            row = {k: r.get(k) for k in KEEP}
            row["evaluation_id"] = r["model_id"]
            w.writerow(row)

    digest = sha256_file(OUT_CSV)
    with open(OUT_SHA, "w") as f:
        f.write(f"{digest}  full_amb_population.csv.gz\n")

    meta = {
        "source_file": os.path.relpath(SRC, PKG_ROOT),  # PORTABILITY PATCH
        "source_sha256": sha256_file(SRC),
        "population_file": os.path.basename(OUT_CSV),  # PORTABILITY PATCH
        "population_sha256": digest,
        "population_size": len(amb),
        "frozen_at": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
        "param_fields": PARAM_FIELDS,
        "no_dedup": True,
        "no_612_ids_used": True,
        "checks": checks,
    }
    with open(OUT_JSON, "w") as f:
        json.dump(meta, f, indent=1, default=str)
    print(f"\npopulation written: {len(amb)} rows -> {OUT_CSV}")
    print(f"sha256: {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
