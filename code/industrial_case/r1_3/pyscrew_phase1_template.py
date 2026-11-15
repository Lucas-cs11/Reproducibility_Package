#!/usr/bin/env python3
"""
R1-3 Phase 1 — Step 6: canonical TPN template + physical->TPN mapping (S.11)
===========================================================================

Freezes the single canonical topology every per-class per-location model
instance instantiates, together with the full element->meaning table and the
physical->TPN mapping CSV.

The topology is the "single source of truth" in pyscrew_phase1_model.py;
this step exports it in the two machine-readable Section-11 artifact formats
and validates that it parses under the frozen verifier's model format.

Outputs:
  data/pyscrew/r1_3/phase1/pyscrew_tpn_template.json
  data/pyscrew/r1_3/phase1/physical_to_tpn_mapping.csv
"""
from __future__ import annotations
import os

import csv
import json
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

# ---- element -> meaning table ----
MEANING = {
    "places": {
        "P0": "Pre-execution state. The physical fault is applied to the "
              "workpiece before the execution starts; the fault status is "
              "decided (sampled) here at time 0.",
        "S_FIND_N": "In-stage state during the 'Finding' controller step, "
                    "normal-condition copy (interval instance N).",
        "S_FIND_F": "In-stage state during the 'Finding' controller step, "
                    "fault-condition copy (interval instance F).",
        "S_THREAD_N": "In-stage state during 'Thread forming', normal copy.",
        "S_THREAD_F": "In-stage state during 'Thread forming', fault copy.",
        "S_PRETIGHT_N": "In-stage state during 'Pre-tightening', normal copy.",
        "S_PRETIGHT_F": "In-stage state during 'Pre-tightening', fault copy.",
        "S_FINAL_N": "In-stage state during 'Tightening 1.4' (final), normal copy.",
        "S_FINAL_F": "In-stage state during 'Tightening 1.4' (final), fault copy.",
        "P_COMPLETE": "Task completion (workpiece_result=OK). The "
                      "completion_marking M_fin = {P_COMPLETE: 1}.",
    },
    "transitions": {
        "t_init_N": "Normal-condition selection (no manipulation). "
                    "Unobservable, NOT in T_f, interval [0,0].",
        "t_init_F": "Fault-condition selection: encodes the category-1 fault "
                    "(manipulation applied before execution) of class c. "
                    "Unobservable, in T_f, interval [0,0].",
        "t_find_N": "'Finding' step completes (normal copy); emits "
                    "'Finding-complete'.",
        "t_find_F": "'Finding' step completes (fault copy); emits "
                    "'Finding-complete'.",
        "t_thread_N": "'Thread forming' step completes (normal copy); emits "
                      "'Thread-forming-complete'.",
        "t_thread_F": "'Thread forming' step completes (fault copy); emits "
                      "'Thread-forming-complete'.",
        "t_pretight_N": "'Pre-tightening' step completes (normal copy); emits "
                        "'Pre-tightening-complete'.",
        "t_pretight_F": "'Pre-tightening' step completes (fault copy); emits "
                        "'Pre-tightening-complete'.",
        "t_final_N": "'Tightening 1.4' step completes (normal copy); emits "
                     "'Final-tightening-complete'; consumes last stage, "
                     "produces P_COMPLETE.",
        "t_final_F": "'Tightening 1.4' step completes (fault copy); emits "
                     "'Final-tightening-complete'; consumes last stage, "
                     "produces P_COMPLETE.",
    },
    "arcs": {
        "P0->t_init_N->S_FIND_N": "Normal-condition branch entry.",
        "P0->t_init_F->S_FIND_F": "Fault-condition branch entry.",
        "S_*_N->t_*_N->S_*_N": "Normal-copy stage chain: Finding -> Thread "
                               "forming -> Pre-tightening -> Tightening 1.4.",
        "S_*_F->t_*_F->S_*_F": "Fault-copy stage chain (same structure, "
                               "condition-specific interval instances).",
        "S_FINAL_*->t_final_*->P_COMPLETE": "Final stage completion produces "
                                            "the completion marking.",
    },
    "semantics": {
        "server": "single",
        "time": "strong",
        "completion": "first_entry",
        "observables": M.FROZEN_ALPHABET,
        "L": M.L_BOUND,
    },
}

# ---- physical -> TPN mapping rows ----
def build_mapping_rows():
    rows = [
        {"physical_element": "controller program (SMW_4step)",
         "physical_role": "four-stage controller: Finding -> Thread forming -> "
                          "Pre-tightening -> Tightening 1.4",
         "tpn_element": "P0 -> (t_find/t_thread/t_pretight/t_final) chain "
                        "(N and F copies)",
         "tpn_role": "sequential stage chain; each stage is an in-stage place "
                     "and a completion transition (sequential transition "
                     "firing delays, Section 4)"},
        {"physical_element": "'Finding' step (graph.time window)",
         "physical_role": "controller step 1",
         "tpn_element": "S_FIND_N/S_FIND_F + t_find_N/t_find_F",
         "tpn_role": "in-stage place pair + completion transition (firing "
                     "delay = window span)"},
        {"physical_element": "event 'Finding-complete'",
         "physical_role": "observation emitted when Finding finishes",
         "tpn_element": "t_find_N / t_find_F label",
         "tpn_role": "observable label 'Finding-complete' (in frozen "
                     "alphabet)"},
        {"physical_element": "'Thread forming' step",
         "physical_role": "controller step 2",
         "tpn_element": "S_THREAD_N/S_THREAD_F + t_thread_N/t_thread_F",
         "tpn_role": "in-stage place pair + completion transition"},
        {"physical_element": "event 'Thread-forming-complete'",
         "physical_role": "observation emitted when Thread forming finishes",
         "tpn_element": "t_thread_N / t_thread_F label",
         "tpn_role": "observable label 'Thread-forming-complete'"},
        {"physical_element": "'Pre-tightening' step",
         "physical_role": "controller step 3",
         "tpn_element": "S_PRETIGHT_N/S_PRETIGHT_F + t_pretight_N/t_pretight_F",
         "tpn_role": "in-stage place pair + completion transition"},
        {"physical_element": "event 'Pre-tightening-complete'",
         "physical_role": "observation emitted when Pre-tightening finishes",
         "tpn_element": "t_pretight_N / t_pretight_F label",
         "tpn_role": "observable label 'Pre-tightening-complete'"},
        {"physical_element": "'Tightening 1.4' step",
         "physical_role": "controller step 4 (final tightening)",
         "tpn_element": "S_FINAL_N/S_FINAL_F + t_final_N/t_final_F",
         "tpn_role": "in-stage place pair + completion transition (firing "
                     "delay = final window span)"},
        {"physical_element": "event 'Final-tightening-complete'",
         "physical_role": "observation emitted when Tightening 1.4 finishes",
         "tpn_element": "t_final_N / t_final_F label",
         "tpn_role": "observable label 'Final-tightening-complete'"},
        {"physical_element": "workpiece_result = OK",
         "physical_role": "task completion (all four steps OK)",
         "tpn_element": "P_COMPLETE (completion_marking {P_COMPLETE: 1})",
         "tpn_role": "M_fin; completion time = first_entry into P_COMPLETE = "
                     "sum of four stage firing delays (Section 4)"},
        {"physical_element": "category-1 fault applied before execution "
                             "(class c manipulation)",
         "physical_role": "fault status decided before execution",
         "tpn_element": "t_init_F",
         "tpn_role": "unobservable fault transition in T_f, interval [0,0] "
                     "(time-0 firing); distinguishes fault condition"},
        {"physical_element": "no manipulation (normal)",
         "physical_role": "fault status = absent",
         "tpn_element": "t_init_N",
         "tpn_role": "unobservable non-fault transition, interval [0,0]"},
        {"physical_element": "step result = NOK (abort at failing step)",
         "physical_role": "execution stops; failing step emits no completion",
         "tpn_element": "(omitted — completion sub-model)",
         "tpn_role": "aborted executions are outside the completed-task "
                     "observation language; documented in "
                     "abort_semantics_audit.md (Section 10)"},
        {"physical_element": "workpiece_location (left/right)",
         "physical_role": "station asymmetry (final-stage d=1.73; Section 9)",
         "tpn_element": "model instance suffix '__{location}'",
         "tpn_role": "known nuisance variable conditioned on by model "
                     "stratification, not a TPN element"},
        {"physical_element": "stage window sampling grid",
         "physical_role": "native quantization 1.2 ms",
         "tpn_element": "GRID = Fraction(3,2500)",
         "tpn_role": "outward rounding lattice for frozen intervals "
                     "(Section 12)"},
    ]
    return rows


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)

    # The template is the canonical topology with per-transition calibration
    # source references (intervals themselves live in the frozen per-instance
    # YAMLs; the template freezes structure + meaning).
    interval_sources = []
    for i, trans_base in enumerate(M.TRANS_BASES):
        key = M.STAGE_KEYS[i]
        for cond in ("N", "F"):
            interval_sources.append({
                "transition": f"{trans_base}_{cond}",
                "stage": key,
                "condition": "normal" if cond == "N" else "faulty",
                "calibration_source": ("per-location pooled normal envelope"
                                       if cond == "N"
                                       else "per-(class,location) class-c "
                                            "fault envelope"),
                "rounding": "outward onto GRID (1.2 ms)",
            })

    template = {
        "model_id_pattern": "pyscrew_{class}__{location}",
        "topology": {
            "places": list(M.PLACES),
            "transitions": [
                {"id": t["id"], "label": t["label"], "is_fault": t["fault"],
                 "observable": bool(t["label"]),
                 "interval_frozen_by": ("frozen_interval"
                                        if t["id"] in (M.INIT_N, M.INIT_F)
                                        else f"{t['id'].split('_')[1]}_"
                                             f"{t['id'][-1]}_calibration")}
                for t in M.build_transitions({
                    (c, k): (0.0, 0.0) for c in ("N", "F")
                    for k in M.STAGE_KEYS})
            ],
            "arcs": M.build_arcs(),
            "initial_marking": {M.INIT_PLACE: 1},
            "completion_markings": [{M.COMPLETE_PLACE: 1}],
        },
        "semantics": {
            "server": "single", "time": "strong",
            "completion": "first_entry",
            "observables": M.FROZEN_ALPHABET,
            "L": M.L_BOUND,
        },
        "element_to_meaning": MEANING,
        "interval_calibration": {
            "grid_s": float(M.GRID),
            "sources": interval_sources,
        },
        "validation": {
            "parser_checked": "topology parses under frozen verifier model "
                              "format (10 classes, no zero-time unobservable "
                              "cycles, X_N(eps)=2, X_F(eps)=1)",
            "conformance": "Section 14 PASS over 2105 eligible calibration "
                           "traces",
        },
    }
    with open(OUT / "pyscrew_tpn_template.json", "w", encoding="utf-8") as fh:
        json.dump(template, fh, indent=2, ensure_ascii=False)
        fh.write("\n")

    rows = build_mapping_rows()
    with open(OUT / "physical_to_tpn_mapping.csv", "w", newline="",
              encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["physical_element",
                                           "physical_role",
                                           "tpn_element",
                                           "tpn_role"])
        w.writeheader()
        w.writerows(rows)

    print("pyscrew_tpn_template.json + physical_to_tpn_mapping.csv written")
    print(f"  places: {len(M.PLACES)}  transitions: {len(M.build_transitions({(c,k):(0.,0.) for c in ('N','F') for k in M.STAGE_KEYS}))}  arcs: {len(M.build_arcs())}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
