#!/usr/bin/env python3
"""Reconstruct all frozen benchmark models from their frozen parameters.

This is a CODE-LEVEL reproduction, independent of the verification results:
it re-runs the frozen model generator on the recorded parameter values and compares the
resulting model to the frozen per-evaluation record (model identity digest, place count,
transition count, observable-word bound L and completion horizon H).

It does not re-run the verifier (that needs an LP solver and the full 36,450-evaluation
campaign; see README "What is and is not reproduced").

Usage:  python3 reproduce/reconstruct_models.py [--limit N] [--quiet]
Exit 0 only if every reconstructed model matches.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import sys

sys.dont_write_bytecode = True
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "experiments"
CODE = ROOT / "code"
# Report is written OUTSIDE the package so re-running never breaks manifest.sha256.
OUT_DIR = ROOT.parent / "reproduction_output"

sys.path.insert(0, str(CODE))
from output_paths import (resolve_output_root, prepare_output_root,  # noqa: E402
                          add_output_root_argument)
from src.benchmarks.rmt_fms_generator import generate_rmt_fms  # noqa: E402

# Construction constants that are generator defaults, not protocol parameters.
# They are part of the frozen construction and must be passed explicitly here.
GENERATOR_CONSTANTS = {"n_configs": 2, "machine_capacity": 1, "repair_domain": "standard"}


def model_identity(tpn) -> str:
    """Independent re-implementation of the frozen model-identity digest.

    Canonical JSON over place names, transitions (name, label, fault flag, interval bounds),
    arcs, initial marking and completion markings; SHA-256, first 16 hex characters.
    """
    data = {
        "places": sorted(tpn.places.keys()),
        "transitions": sorted(
            [
                {
                    "name": n,
                    "label": t.label,
                    "fault": t.is_fault,
                    "earliest": str(t.interval.earliest),
                    "latest": str(t.interval.latest),
                }
                for n, t in tpn.transitions.items()
            ],
            key=lambda x: x["name"],
        ),
        "arcs": sorted(f"{a.from_node}->{a.to_node}" for a in tpn.arcs),
        "initial_marking": sorted(tpn.initial_marking.items()),
        "completion_markings": [sorted(m.items()) for m in tpn.completion_markings],
    }
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:16]


def expected_bounds(n_parts: int, ops_per_part: int, w_f: float):
    L = 2 * (n_parts * ops_per_part) + 2
    H = 1.5 * (2 + 3 + w_f) * n_parts * ops_per_part
    return L, H


def rows():
    p = DATA / "verification/verification_results.csv.gz"
    with gzip.open(p, "rt", newline="") as f:
        yield from csv.DictReader(f)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="only check the first N evaluations")
    ap.add_argument("--quiet", action="store_true")
    add_output_root_argument(ap, legacy=("--out-dir",))
    args = ap.parse_args()
    global OUT_DIR
    OUT_DIR = prepare_output_root(resolve_output_root(
        args.output_root, default_subdir="reproduction_output", tool="model_reconstruction"))

    n = 0
    mismatches = []
    for r in rows():
        if args.limit and n >= args.limit:
            break
        n += 1
        params = dict(
            n_machines=int(r["n_machines"]),
            n_parts=int(r["n_parts"]),
            ops_per_part=int(r["ops_per_part"]),
            wip_bound=int(r["wip_bound"]),
            unobservable_ratio=float(r["unobservable_ratio"]),
            fault_locations=int(r["fault_locations"]),
            interval_width_factor=float(r["interval_width_factor"]),
            adjustable_ratio=float(r["adjustable_ratio"]),
            seed=int(r["seed"]),
            **GENERATOR_CONSTANTS,
        )
        tpn, L, H = generate_rmt_fms(**params)
        digest = model_identity(tpn)
        expL, expH = expected_bounds(params["n_parts"], params["ops_per_part"],
                                     params["interval_width_factor"])
        problems = []
        if digest != r["model_hash"]:
            problems.append(f"identity {digest} != frozen {r['model_hash']}")
        if len(tpn.places) != int(r["n_places"]):
            problems.append(f"places {len(tpn.places)} != {r['n_places']}")
        if len(tpn.transitions) != int(r["n_transitions"]):
            problems.append(f"transitions {len(tpn.transitions)} != {r['n_transitions']}")
        if abs(L - int(r["L"])) > 1e-9:
            problems.append(f"L {L} != {r['L']}")
        if abs(H - float(r["H"])) > 1e-9:
            problems.append(f"H {H} != {r['H']}")
        if abs(L - expL) > 1e-9 or abs(H - expH) > 1e-9:
            problems.append(f"bound formula L={expL} H={expH} vs generator L={L} H={H}")
        if problems:
            mismatches.append({"model_id": r["model_id"], "problems": problems})
        if not args.quiet and n % 5000 == 0:
            print(f"  reconstructed {n} ...", flush=True)

    summary = {"checked": n, "mismatches": len(mismatches), "examples": mismatches[:10]}
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "model_reconstruction_report.json").write_text(
        json.dumps(summary, indent=2) + "\n")
    print(f"reconstructed {n} models, mismatches {len(mismatches)}")
    for m in mismatches[:10]:
        print("  -", m)
    return 0 if not mismatches else 1


if __name__ == "__main__":
    sys.exit(main())
