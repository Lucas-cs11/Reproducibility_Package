"""
R1-3 Phase 1 — Canonical frozen TPN topology (single source of truth)
=====================================================================

The frozen per-class binary model. For each G5-qualifying fault class c:

    TPN_c = (P, T, Pre, Post, M0, Sigma_o, l, I)

Places (10):
    P0           pre-execution state (fault status decided here)
    S_FIND_N/S_FIND_F ... S_FINAL_N/S_FINAL_F
                 the four native controller stages, normal (N) / fault (F)
                 branch copies (condition-specific interval instances)
    P_COMPLETE   completion place (completion_marking = {P_COMPLETE: 1})

Transitions (10):
    t_init_N     P0 -> S_FIND_N     unobservable, NOT in T_f, interval [0,0]
    t_init_F     P0 -> S_FIND_F     unobservable, in T_f,     interval [0,0]
    t_find_N/F   S_FIND -> S_THREAD observable label Finding-complete
    t_thread_N/F S_THREAD -> S_PRETIGHT observable label Thread-forming-complete
    t_pretight_N/F S_PRETIGHT -> S_FINAL observable label Pre-tightening-complete
    t_final_N/F  S_FINAL -> P_COMPLETE observable label Final-tightening-complete

The physical fault (category-1 manipulation, applied before the execution)
is encoded as the time-0 firing of the unobservable fault init transition
t_init_F in T_f. Normal executions take t_init_N (not in T_f). Both branches
enter the SAME four-stage structure with condition-specific interval instances
(calibrated in Section 12). Fault transitions are unobservable by construction.

Observation alphabet (frozen, Section 6):
    Sigma_o = {Finding-complete, Thread-forming-complete,
               Pre-tightening-complete, Final-tightening-complete}
    L = 4.

All classes share the same topology; only the fault-branch intervals (and the
model_id / fault-class label) differ per class.
"""
from __future__ import annotations

from fractions import Fraction

# Native stage-window quantization grid: 1.2 ms = 1/833.33 Hz sampling period.
GRID = Fraction(3, 2500)  # = 0.0012 s

# (place_suffix, stage_key, observable_label)
STAGES = [
    ("FIND", "find", "Finding-complete"),
    ("THREAD", "thread", "Thread-forming-complete"),
    ("PRETIGHT", "pretight", "Pre-tightening-complete"),
    ("FINAL", "final", "Final-tightening-complete"),
]
STAGE_PLACES = [f"S_{p}" for p, _, _ in STAGES]          # S_FIND, S_THREAD, ...
STAGE_KEYS = [k for _, k, _ in STAGES]                    # find, thread, ...
LABELS = [l for _, _, l in STAGES]                        # observable labels
TRANS_BASES = ["t_find", "t_thread", "t_pretight", "t_final"]

INIT_N = "t_init_N"
INIT_F = "t_init_F"
INIT_PLACE = "P0"
COMPLETE_PLACE = "P_COMPLETE"

FROZEN_ALPHABET = sorted(LABELS)
L_BOUND = 4

PLACES = (
    [INIT_PLACE]
    + [f"{p}_N" for p in STAGE_PLACES]
    + [f"{p}_F" for p in STAGE_PLACES]
    + [COMPLETE_PLACE]
)


def build_arcs() -> list:
    """Canonical arc list [[from, to], ...]."""
    arcs = [
        [INIT_PLACE, INIT_N],
        [INIT_N, "S_FIND_N"],
        [INIT_PLACE, INIT_F],
        [INIT_F, "S_FIND_F"],
    ]
    for i, trans_base in enumerate(TRANS_BASES):
        stage = STAGE_PLACES[i]
        for cond in ("N", "F"):
            t_id = f"{trans_base}_{cond}"
            src = f"{stage}_{cond}"
            dst = (COMPLETE_PLACE if trans_base == "t_final"
                   else f"{STAGE_PLACES[i + 1]}_{cond}")
            arcs.append([src, t_id])
            arcs.append([t_id, dst])
    return arcs


def build_transitions(intervals: dict) -> list:
    """intervals: {(condition, stage_key): (l, u)} with condition in {"N","F"}.
    Returns the YAML transitions list with concrete intervals."""
    trans = [
        {"id": INIT_N, "label": "", "fault": False, "adjustable": False,
         "interval": [0, 0]},
        {"id": INIT_F, "label": "", "fault": True, "adjustable": False,
         "interval": [0, 0]},
    ]
    for i, trans_base in enumerate(TRANS_BASES):
        key = STAGE_KEYS[i]
        for cond in ("N", "F"):
            l, u = intervals[(cond, key)]
            trans.append({
                "id": f"{trans_base}_{cond}",
                "label": LABELS[i],
                "fault": False,
                "adjustable": False,
                "interval": [float(l), float(u)],
            })
    return trans


def model_yaml(model_id: str, intervals: dict, H: float) -> dict:
    """Build the YAML model dict for one class."""
    return {
        "model_id": model_id,
        "semantics": {"server": "single", "time": "strong", "completion": "first_entry"},
        "places": PLACES,
        "transitions": build_transitions(intervals),
        "arcs": build_arcs(),
        "initial_marking": {INIT_PLACE: 1},
        "completion_markings": [{COMPLETE_PLACE: 1}],
        "bounds": {"L": L_BOUND, "H": H},
    }


def _to_frac(v: float) -> Fraction:
    """Exact decimal Fraction of a float (avoids binary float noise)."""
    return Fraction(str(round(v, 6)))


def round_outward_interval(min_dur: float, max_dur: float) -> tuple:
    """Outward-round [min_dur, max_dur] onto the native 1.2 ms grid.
    l = largest grid multiple <= min_dur; u = smallest grid multiple >= max_dur."""
    g = GRID
    l_val = _to_frac(min_dur)
    u_val = _to_frac(max_dur)
    l = (l_val // g) * g
    u = -((-u_val) // g) * g   # ceil division (FloorDiv toward -inf)
    return float(l), float(u)
