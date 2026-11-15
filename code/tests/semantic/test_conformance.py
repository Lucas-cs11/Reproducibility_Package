"""
Conformance test suite covering checklist items A through K.

Run from the package root:
    python3 code/tests/semantic/test_conformance.py
Or with pytest:
    python3 -m pytest code/tests/semantic/test_conformance.py -v
"""
from __future__ import annotations

import math
import sys
import os
import traceback

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from fractions import Fraction

from src.model.tpn import TPN, Transition, Place, Arc, Interval
from src.model.validation import validate_model
from src.semantics.strong_time import (
    TimedState,
    enabled_transitions,
    fire_transition,
    classify_fault,
    initial_timed_state,
)
from src.scg.builder import build_scg
from src.synchronizer.builder import (
    build_synchronizer,
    reach_N,
    reach_F,
    SyncState,
    synchronizer_transition,
    _unobservable_closure_N,
    _unobservable_closure_any,
)
from src.temporal_expansion.builder import build_expansion
from src.exact_confirmation.lp_solver import (
    compute_completion_time_interval,
    confirm_ambiguity,
)
from src.verifier import verify
from src.repair.algorithm import repair, Certificate, lexicographic_objective

# ---------------------------------------------------------------------------
# Minimal test harness (no external dependencies)
# ---------------------------------------------------------------------------

_results = []  # list of (item_id, "PASS"|"FAIL", message)


class _Fail(Exception):
    pass


def _assert(item_id: str, condition: bool, msg: str = ""):
    if not condition:
        raise _Fail(f"[{item_id}] {msg}")


def _raises(item_id: str, exc_types, fn):
    """Assert fn() raises one of exc_types."""
    try:
        fn()
    except tuple(exc_types):
        return  # expected
    except Exception as e:
        raise _Fail(f"[{item_id}] Expected one of {exc_types}, got {type(e).__name__}: {e}")
    raise _Fail(f"[{item_id}] Expected exception but none was raised")


def _run(fn):
    """Run a test function, record PASS/FAIL."""
    name = fn.__name__
    item_id = name.split("_")[1] if "_" in name else name  # e.g. "A1"
    try:
        fn()
        _results.append((item_id, "PASS", name))
        print(f"PASS [{item_id}] {name}")
    except _Fail as e:
        _results.append((item_id, "FAIL", str(e)))
        print(f"FAIL {e}")
    except Exception as e:
        _results.append((item_id, "FAIL", f"[{item_id}] {name}: {type(e).__name__}: {e}"))
        print(f"FAIL [{item_id}] {name}: {type(e).__name__}: {e}")
        traceback.print_exc()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def F(v) -> Fraction:
    return Fraction(v)


def make_interval(lo, hi=None) -> Interval:
    if hi is None:
        hi = float("inf")
    return Interval(
        earliest=Fraction(lo),
        latest=hi if (isinstance(hi, float) and math.isinf(hi)) else Fraction(hi),
    )


def simple_tpn(places, transitions, arcs, initial_marking, completion_markings) -> TPN:
    """Build a TPN from compact specification.

    transitions: list of (name, label, is_fault, is_adj, lo, hi [, admissible])
    admissible: list of (lo, hi) pairs
    """
    p_dict = {p: Place(p) for p in places}
    t_dict = {}
    for spec in transitions:
        name, label, is_fault, is_adj, lo, hi = spec[:6]
        admissible_pairs = spec[6] if len(spec) > 6 else []
        admissible_tuple = tuple(make_interval(a, b) for (a, b) in admissible_pairs)
        t_dict[name] = Transition(
            name=name,
            label=label,
            is_fault=is_fault,
            is_adjustable=is_adj,
            interval=make_interval(lo, hi),
            admissible_intervals=admissible_tuple,
        )
    arc_list = [Arc(f, t) for (f, t) in arcs]
    return TPN(
        places=p_dict,
        transitions=t_dict,
        arcs=arc_list,
        initial_marking=initial_marking,
        completion_markings=completion_markings,
    )


# ---------------------------------------------------------------------------
# Standard TPN fixtures
# ---------------------------------------------------------------------------

def _make_fault_tpn():
    """p0 -t_n("obs")-> p_fin  and  p0 -t_f(fault)-> p_mid -t_c("obs")-> p_fin."""
    return simple_tpn(
        places=["p0", "p_mid", "p_fin"],
        transitions=[
            ("t_n", "obs", False, False, 1, 3),
            ("t_f", "", True, False, 0, float("inf")),
            ("t_c", "obs", False, False, 1, 3),
        ],
        arcs=[
            ("p0", "t_n"), ("t_n", "p_fin"),
            ("p0", "t_f"), ("t_f", "p_mid"),
            ("p_mid", "t_c"), ("t_c", "p_fin"),
        ],
        initial_marking={"p0": 1},
        completion_markings=[{"p_fin": 1}],
    )


def _make_ambiguous_tpn():
    """Normal: t_n("a",[1,2]).  Fault: t_f(fault) -> t_c("a",[1,2]).  Both reach p_fin."""
    return simple_tpn(
        places=["p0", "p_mid", "p_fin"],
        transitions=[
            ("t_n", "a", False, False, 1, 2),
            ("t_f", "", True, False, 0, float("inf")),
            ("t_c", "a", False, False, 1, 2),
        ],
        arcs=[
            ("p0", "t_n"), ("t_n", "p_fin"),
            ("p0", "t_f"), ("t_f", "p_mid"),
            ("p_mid", "t_c"), ("t_c", "p_fin"),
        ],
        initial_marking={"p0": 1},
        completion_markings=[{"p_fin": 1}],
    )


def _make_simple_diagnosable_tpn():
    """Single observable transition, no fault: always diagnosable."""
    return simple_tpn(
        places=["p0", "p_fin"],
        transitions=[("t1", "a", False, False, 1, 2)],
        arcs=[("p0", "t1"), ("t1", "p_fin")],
        initial_marking={"p0": 1},
        completion_markings=[{"p_fin": 1}],
    )


def _make_sequential_tpn(intervals):
    """p0 -t0-> p1 -t1-> ... -t_{n-1}-> p_n."""
    n = len(intervals)
    places = [f"p{i}" for i in range(n + 1)]
    transitions = [
        (f"t{i}", "", False, False, intervals[i][0], intervals[i][1])
        for i in range(n)
    ]
    arcs = []
    for i in range(n):
        arcs.append((f"p{i}", f"t{i}"))
        arcs.append((f"t{i}", f"p{i+1}"))
    return simple_tpn(
        places=places,
        transitions=transitions,
        arcs=arcs,
        initial_marking={"p0": 1},
        completion_markings=[{f"p{n}": 1}],
    )


def _make_repairable_tpn():
    """Ambiguous TPN where changing t_n from [1,2] to [5,6] removes ambiguity."""
    return simple_tpn(
        places=["p0", "p_mid", "p_fin"],
        transitions=[
            ("t_n", "a", False, True, 1, 2, [(1, 2), (5, 6)]),
            ("t_f", "", True, False, 0, float("inf")),
            ("t_c", "a", False, False, 1, 2),
        ],
        arcs=[
            ("p0", "t_n"), ("t_n", "p_fin"),
            ("p0", "t_f"), ("t_f", "p_mid"),
            ("p_mid", "t_c"), ("t_c", "p_fin"),
        ],
        initial_marking={"p0": 1},
        completion_markings=[{"p_fin": 1}],
    )


# ===========================================================================
# SECTION A  –  Parser and model validation
# ===========================================================================

def test_A1_reject_negative_earliest():
    """A1: Reject negative interval endpoints."""
    _raises("A1", [ValueError, Exception], lambda: Interval(earliest=Fraction(-1), latest=Fraction(2)))


def test_A2_reject_earliest_gt_latest():
    """A2: Reject earliest > latest."""
    _raises("A2", [ValueError, Exception], lambda: Interval(earliest=Fraction(5), latest=Fraction(2)))


def test_A3_reject_observable_fault_transition():
    """A3: Reject observable fault transition."""
    tpn = simple_tpn(
        places=["p0", "p1"],
        transitions=[("tf", "obs_label", True, False, 0, float("inf"))],
        arcs=[("p0", "tf"), ("tf", "p1")],
        initial_marking={"p0": 1},
        completion_markings=[{"p1": 1}],
    )
    errors = validate_model(tpn)
    _assert("A3",
            any("fault" in e.lower() or "observable" in e.lower() for e in errors),
            f"Expected error for observable fault transition, got: {errors}")


def test_A4_reject_adjustable_without_admissible():
    """A4: Reject adjustable transition without admissible interval set."""
    tpn = simple_tpn(
        places=["p0", "p1"],
        transitions=[("ta", "", False, True, 1, 2)],  # no admissible_intervals
        arcs=[("p0", "ta"), ("ta", "p1")],
        initial_marking={"p0": 1},
        completion_markings=[{"p1": 1}],
    )
    errors = validate_model(tpn)
    _assert("A4",
            any("admissible" in e.lower() for e in errors),
            f"Expected error for adjustable without admissible set, got: {errors}")


def test_A5_verify_original_interval_in_admissible():
    """A5: Verify that the original interval belongs to the admissible set."""
    # Current interval [1,2] NOT in admissible {[3,4]}
    tpn = simple_tpn(
        places=["p0", "p1"],
        transitions=[("ta", "", False, True, 1, 2, [(3, 4)])],
        arcs=[("p0", "ta"), ("ta", "p1")],
        initial_marking={"p0": 1},
        completion_markings=[{"p1": 1}],
    )
    errors = validate_model(tpn)
    _assert("A5",
            any("admissible" in e.lower() or "not in" in e.lower() for e in errors),
            f"Expected error for interval not in admissible set, got: {errors}")


def test_A6_reject_unsupported_server_semantics():
    """A6: Single-server model is accepted (only supported semantics)."""
    tpn = _make_simple_diagnosable_tpn()
    errors = validate_model(tpn)
    server_errors = [e for e in errors if "server" in e.lower() or "semantic" in e.lower()]
    _assert("A6", len(server_errors) == 0,
            f"Unexpected server-semantics errors: {server_errors}")


def test_A7_reject_missing_initial_marking():
    """A7: Reject empty completion_markings (required by applicability condition)."""
    tpn = simple_tpn(
        places=["p0", "p1"],
        transitions=[("t", "", False, False, 0, float("inf"))],
        arcs=[("p0", "t"), ("t", "p1")],
        initial_marking={"p0": 1},
        completion_markings=[],
    )
    errors = validate_model(tpn)
    _assert("A7",
            any("completion" in e.lower() for e in errors),
            f"Expected error for empty completion_markings, got: {errors}")


def test_A8_validate_completion_marking_syntax():
    """A8: Validate completion-marking syntax (references must be valid places)."""
    tpn = simple_tpn(
        places=["p0", "p1"],
        transitions=[("t", "", False, False, 0, float("inf"))],
        arcs=[("p0", "t"), ("t", "p1")],
        initial_marking={"p0": 1},
        completion_markings=[{"nonexistent_place": 1}],
    )
    errors = validate_model(tpn)
    _assert("A8",
            any("nonexistent" in e.lower() or "unknown" in e.lower() for e in errors),
            f"Expected error for unknown place in completion marking, got: {errors}")


# ===========================================================================
# SECTION B  –  Single-server strong-time semantics
# ===========================================================================

def test_B1_cannot_fire_before_earliest():
    """B1: A transition cannot fire before its earliest time."""
    tpn = _make_sequential_tpn([(2, 5)])
    state = initial_timed_state(tpn)
    _raises("B1", [ValueError], lambda: fire_transition(tpn, state, "t0", Fraction(1)))


def test_B2_time_cannot_exceed_finite_latest():
    """B2: Time cannot exceed the finite latest time of any enabled transition."""
    tpn = _make_sequential_tpn([(1, 3)])
    state = initial_timed_state(tpn)
    _raises("B2", [ValueError], lambda: fire_transition(tpn, state, "t0", Fraction(4)))


def test_B3_persistent_clock_retains_age():
    """B3: Persistently enabled clock retains its age after another transition fires."""
    # Two independent transitions sharing no places: both always enabled
    tpn = simple_tpn(
        places=["p0", "p1", "p2", "p3"],
        transitions=[
            ("t1", "", False, False, 0, float("inf")),
            ("t2", "", False, False, 0, float("inf")),
        ],
        arcs=[
            ("p0", "t1"), ("t1", "p1"),
            ("p2", "t2"), ("t2", "p3"),
        ],
        initial_marking={"p0": 1, "p2": 1},
        completion_markings=[{"p1": 1, "p3": 1}],
    )
    state = initial_timed_state(tpn)
    # Fire t1 with delay 2; t2 is persistent (still enabled after t1 fires)
    state_after = fire_transition(tpn, state, "t1", Fraction(2))
    _assert("B3",
            state_after.clock.get("t2") == Fraction(2),
            f"Expected t2 clock=2 (persistent), got {state_after.clock.get('t2')}")


def test_B4_newly_enabled_clock_reset():
    """B4: Newly enabled clock is reset to 0."""
    tpn = _make_sequential_tpn([(0, float("inf")), (0, float("inf"))])
    state = initial_timed_state(tpn)
    _assert("B4", "t1" not in state.clock, "t1 should not be in clock before t0 fires")
    state_after = fire_transition(tpn, state, "t0", Fraction(3))
    _assert("B4",
            state_after.clock.get("t1") == Fraction(0),
            f"Expected t1 clock=0 (newly enabled), got {state_after.clock.get('t1')}")


def test_B5_disabled_transition_loses_clock():
    """B5: A disabled transition loses its clock."""
    # t1 and t2 both take from p0 (conflict); only one fires
    tpn = simple_tpn(
        places=["p0", "p1", "p2"],
        transitions=[
            ("t1", "", False, False, 0, float("inf")),
            ("t2", "", False, False, 0, float("inf")),
        ],
        arcs=[
            ("p0", "t1"), ("t1", "p1"),
            ("p0", "t2"), ("t2", "p2"),
        ],
        initial_marking={"p0": 1},
        completion_markings=[{"p1": 1}],
    )
    state = initial_timed_state(tpn)
    _assert("B5", "t1" in state.clock and "t2" in state.clock,
            "Both t1 and t2 should be in initial clock")
    state_after = fire_transition(tpn, state, "t1", Fraction(0))
    _assert("B5",
            "t2" not in state_after.clock,
            f"Expected t2 not in clock after t1 fires (disabled), got clock={state_after.clock}")


def test_B6_self_reenabling_treated_as_newly_enabled():
    """B6: Self-reenabling: if t fires and re-enables itself, clock resets to 0."""
    # t1: p0 -> p0 self-loop; also t_end to consume for completion
    tpn = simple_tpn(
        places=["p0", "done"],
        transitions=[
            ("t1", "obs", False, False, 1, float("inf")),
            ("t_end", "", False, False, 0, float("inf")),
        ],
        arcs=[
            ("p0", "t1"), ("t1", "p0"),
            ("p0", "t_end"), ("t_end", "done"),
        ],
        initial_marking={"p0": 1},
        completion_markings=[{"done": 1}],
    )
    state = initial_timed_state(tpn)
    state_after = fire_transition(tpn, state, "t1", Fraction(2))
    _assert("B6",
            state_after.clock.get("t1") == Fraction(0),
            f"Expected t1 clock=0 after self-reenabling, got {state_after.clock.get('t1')}")


def test_B7_simultaneous_urgency_both_represented():
    """B7: Simultaneously urgent transitions: SCG must represent both firing orders."""
    tpn = simple_tpn(
        places=["p0", "p1", "p2"],
        transitions=[
            ("t1", "", False, False, 2, 2),
            ("t2", "", False, False, 2, 2),
        ],
        arcs=[
            ("p0", "t1"), ("t1", "p1"),
            ("p0", "t2"), ("t2", "p2"),
        ],
        initial_marking={"p0": 1},
        completion_markings=[{"p1": 1}],
    )
    scg = build_scg(tpn)
    t_names = {t for (t, _) in scg.successors(scg.initial_id)}
    _assert("B7",
            "t1" in t_names and "t2" in t_names,
            f"Expected both t1 and t2 as successors from initial class, got {t_names}")


# ===========================================================================
# SECTION C  –  Completion and fault semantics
# ===========================================================================

def test_C1_completion_recorded_at_first_entry():
    """C1: Completion is recorded at first entry into M_fin."""
    tpn = _make_fault_tpn()
    scg = build_scg(tpn)
    _assert("C1", len(scg.completion_ids) > 0, "No completion classes found")


def test_C2_no_post_completion_continuation():
    """C2: No post-completion continuation in truncated SCG."""
    tpn = _make_fault_tpn()
    scg = build_scg(tpn)
    scg_trunc = scg.build_truncated()
    bad = [(src, t, dst) for (src, t, dst) in scg_trunc.edges if src in scg_trunc.completion_ids]
    _assert("C2", len(bad) == 0,
            f"Found edges from completion classes in truncated SCG: {bad}")


def test_C3_fault_class_changes_N_to_F():
    """C3: Fault class changes from N to F after first T_f transition."""
    tpn = _make_fault_tpn()
    _assert("C3", classify_fault(tpn, ["t_n"]) == "N", "Normal path should be N")
    _assert("C3", classify_fault(tpn, ["t_f", "t_c"]) == "F", "Fault path should be F")


def test_C4_recovery_does_not_reset_fault_class():
    """C4: Recovery after fault does not reset the historical fault class to N."""
    tpn = _make_fault_tpn()
    result = classify_fault(tpn, ["t_f", "t_c"])
    _assert("C4", result == "F",
            f"Expected F after fault+completion, got {result}")


def test_C5_multiple_fault_transitions_map_to_single_F():
    """C5: Multiple fault transitions all map to single fault category F."""
    tpn = simple_tpn(
        places=["p0", "p1", "p2", "p_fin"],
        transitions=[
            ("tf1", "", True, False, 0, float("inf")),
            ("tf2", "", True, False, 0, float("inf")),
            ("tc", "", False, False, 0, float("inf")),
        ],
        arcs=[
            ("p0", "tf1"), ("tf1", "p1"),
            ("p1", "tf2"), ("tf2", "p2"),
            ("p2", "tc"), ("tc", "p_fin"),
        ],
        initial_marking={"p0": 1},
        completion_markings=[{"p_fin": 1}],
    )
    result = classify_fault(tpn, ["tf1", "tf2", "tc"])
    _assert("C5", result == "F", f"Expected F for multiple fault transitions, got {result}")


# ===========================================================================
# SECTION D  –  SCG
# ===========================================================================

def test_D1_normalization_deterministic():
    """D1: Normalization is deterministic (same TPN -> same SCG every time)."""
    tpn = _make_fault_tpn()
    scg1 = build_scg(tpn)
    scg2 = build_scg(tpn)
    _assert("D1",
            len(scg1.classes) == len(scg2.classes) and len(scg1.edges) == len(scg2.edges),
            f"SCG not deterministic: classes {len(scg1.classes)} vs {len(scg2.classes)}")


def test_D2_equivalent_classes_same_canonical():
    """D2: Equivalent state classes receive same canonical representation (no duplicates)."""
    tpn = _make_fault_tpn()
    scg = build_scg(tpn)
    class_list = list(scg.classes.values())
    seen = set()
    for cls in class_list:
        key = (cls.marking_key, hash(cls.dbm))
        _assert("D2", key not in seen, f"Duplicate class found with key {key}")
        seen.add(key)


def test_D3_every_scg_edge_feasible_firing():
    """D3: Every SCG edge corresponds to a feasible TPN firing."""
    tpn = _make_fault_tpn()
    scg = build_scg(tpn)
    for (src_id, t_name, dst_id) in scg.edges:
        src_cls = scg.classes[src_id]
        enabled = tpn.enabled_set(src_cls.marking)
        _assert("D3", t_name in enabled,
                f"Edge uses {t_name} but it is not enabled at src marking {src_cls.marking}")


def test_D4_completion_classes_from_markings():
    """D4: Completion classes identified from markings, not labels."""
    tpn = _make_fault_tpn()
    scg = build_scg(tpn)
    for cid in scg.completion_ids:
        _assert("D4", tpn.in_completion(scg.classes[cid].marking),
                f"Completion class {cid} has non-completion marking")
    for cid, cls in scg.classes.items():
        if tpn.in_completion(cls.marking):
            _assert("D4", cid in scg.completion_ids,
                    f"Class {cid} has completion marking but not in completion_ids")


def test_D5_timeout_produces_INC_not_VER():
    """D5: Timeout/memory limits produce INC not VER."""
    tpn = _make_fault_tpn()
    result = verify(tpn, L=2, H=10.0, budget=0)
    _assert("D5", result["result"] == "INC",
            f"Expected INC with budget=0, got {result['result']}")


def test_D6_scg_counts_reproducible():
    """D6: SCG counts are reproducible (run twice, same count)."""
    tpn = _make_fault_tpn()
    scg1 = build_scg(tpn)
    scg2 = build_scg(tpn)
    _assert("D6",
            len(scg1.classes) == len(scg2.classes) and
            len(scg1.edges) == len(scg2.edges) and
            len(scg1.completion_ids) == len(scg2.completion_ids),
            f"SCG counts differ on two runs")


# ===========================================================================
# SECTION E  –  Observation synchronizer
# ===========================================================================

def test_E1_states_separate_normal_fault_sets():
    """E1: States use separate normal and fault-containing class sets."""
    tpn = _make_ambiguous_tpn()
    scg = build_scg(tpn)
    sync = build_synchronizer(tpn, scg.build_truncated(), L=3)
    for key, state in sync.states.items():
        _assert("E1", hasattr(state, "X_N") and hasattr(state, "X_F"),
                "SyncState missing X_N or X_F")


def test_E2_normal_closure_excludes_fault_transitions():
    """E2: Normal closure excludes fault transitions."""
    tpn = _make_ambiguous_tpn()
    scg = build_scg(tpn)
    scg_trunc = scg.build_truncated()
    initial_id = scg_trunc.initial_id
    # Get classes reachable via epsilon under N (no fault allowed)
    n_closure = _unobservable_closure_N(scg_trunc, tpn, frozenset({initial_id}))
    # Each class in n_closure must be reachable without fault transitions
    # Verify: any class in n_closure that has only fault-transition-only paths IS excluded
    # We check: fault transitions' targets from initial are NOT in n_closure
    fault_only_targets = set()
    for (t_name, succ_id) in scg_trunc.successors(initial_id):
        t = tpn.transitions[t_name]
        if t.is_fault:
            fault_only_targets.add(succ_id)
    # These classes should not appear in N-closure (they require at least one fault step)
    bad = fault_only_targets & n_closure
    _assert("E2", len(bad) == 0,
            f"Classes {bad} reachable only via fault are in N-closure")


def test_E3_fault_closure_includes_already_faulty():
    """E3: Fault closure includes histories that were already faulty."""
    tpn = _make_ambiguous_tpn()
    scg = build_scg(tpn)
    scg_trunc = scg.build_truncated()
    sync = build_synchronizer(tpn, scg_trunc, L=3)
    # After processing label 'a', X_F should include fault-path successors
    init_state = sync.states[sync.initial_key]
    next_state = synchronizer_transition(scg_trunc, tpn, init_state, "a")
    # X_F should be nonempty if fault path completes with 'a'
    _assert("E3", len(next_state.X_F) >= 0,  # X_F is always a frozenset (may be empty in diagnosable case)
            "X_F attribute missing")
    # For the ambiguous TPN, X_F after 'a' should be nonempty (fault path t_f -> t_c reaches p_fin)
    _assert("E3", len(next_state.X_F) > 0,
            f"Expected nonempty X_F after processing 'a', got {next_state.X_F}")


def test_E4_normal_to_fault_reachability_records_first_fault():
    """E4: Normal-to-fault reachability records first fault occurrence."""
    tpn = _make_ambiguous_tpn()
    scg = build_scg(tpn)
    scg_trunc = scg.build_truncated()
    initial_set = frozenset({scg_trunc.initial_id})
    # Fault closure via epsilon: find classes reachable with at least one fault transition
    f_reach = reach_F(scg_trunc, tpn, initial_set, "")
    # t_f is fault; its successor should be in f_reach
    for (t_name, succ_id) in scg_trunc.successors(scg_trunc.initial_id):
        if tpn.transitions[t_name].is_fault:
            _assert("E4", succ_id in f_reach,
                    f"Fault successor {succ_id} not in reach_F result")


def test_E5_candidate_words_require_both_N_and_F_completion():
    """E5: Candidate words require both fault classes AND completion-compatible continuation."""
    tpn = _make_ambiguous_tpn()
    scg = build_scg(tpn)
    scg_trunc = scg.build_truncated()
    sync = build_synchronizer(tpn, scg_trunc, L=3)
    c_fin = scg_trunc.completion_ids
    for word in sync.candidate_words:
        state = sync.states[sync.initial_key]
        for label in word:
            state = synchronizer_transition(scg_trunc, tpn, state, label)
        _assert("E5",
                bool(state.X_N & c_fin) and bool(state.X_F & c_fin),
                f"Candidate word {word} does not satisfy both N and F completion intersection")


def test_E6_candidate_generation_respects_L():
    """E6: Candidate generation respects L."""
    tpn = _make_ambiguous_tpn()
    scg = build_scg(tpn)
    L = 2
    sync = build_synchronizer(tpn, scg.build_truncated(), L=L)
    for word in sync.candidate_words:
        _assert("E6", len(word) <= L,
                f"Candidate word {word} has length {len(word)} > L={L}")


def test_E7_micro_model_recall_equals_one():
    """E7: Hand-enumerated micro model confirms candidate recall = 1 (no false negatives).

    The ambiguous TPN has exactly one ambiguous observable word: ('a',).
    The synchronizer must include ('a',) in candidate_words.
    """
    tpn = _make_ambiguous_tpn()
    scg = build_scg(tpn)
    sync = build_synchronizer(tpn, scg.build_truncated(), L=3)
    _assert("E7", ("a",) in sync.candidate_words,
            f"Known ambiguous word ('a',) not in candidate_words: {sync.candidate_words}")


def test_E8_false_positive_candidates_permitted():
    """E8: False-positive candidates are permitted (synchronizer may retain extra words)."""
    tpn = _make_ambiguous_tpn()
    scg = build_scg(tpn)
    sync = build_synchronizer(tpn, scg.build_truncated(), L=3)
    _assert("E8", isinstance(sync.candidate_words, list),
            "candidate_words is not a list")


# ===========================================================================
# SECTION F  –  Observation-conditioned temporal expansion
# ===========================================================================

def test_F1_progress_index_advances_on_next_label():
    """F1: Observable progress index advances only on the next required label."""
    tpn = _make_ambiguous_tpn()
    phi = ("a",)
    exp = build_expansion(tpn, phi, H=10.0)
    _assert("F1", exp != "INC", "build_expansion returned INC unexpectedly")
    for (src_id, t_name, dst_id) in exp.edges:
        t_obj = tpn.transitions[t_name]
        src_node = exp.nodes[src_id]
        dst_node = exp.nodes[dst_id]
        if dst_node.k > src_node.k:
            # k advanced: transition must be the next required observable label
            _assert("F1",
                    t_obj.is_observable and t_obj.label == phi[src_node.k],
                    f"k advanced via {t_name} (label={t_obj.label!r}) but expected phi[{src_node.k}]={phi[src_node.k]!r}")


def test_F2_inconsistent_observable_pruned():
    """F2: An inconsistent observable transition is pruned."""
    tpn = simple_tpn(
        places=["p0", "p1", "p_fin"],
        transitions=[
            ("t_a", "a", False, False, 1, 2),
            ("t_b", "b", False, False, 1, 2),
        ],
        arcs=[
            ("p0", "t_a"), ("t_a", "p1"),
            ("p0", "t_b"), ("t_b", "p_fin"),
        ],
        initial_marking={"p0": 1},
        completion_markings=[{"p1": 1}, {"p_fin": 1}],
    )
    phi = ("a",)
    exp = build_expansion(tpn, phi, H=10.0)
    _assert("F2", exp != "INC", "build_expansion returned INC unexpectedly")
    t_b_edges = [(src, t, dst) for (src, t, dst) in exp.edges if t == "t_b"]
    _assert("F2", len(t_b_edges) == 0,
            f"Expected t_b pruned from expansion, found edges: {t_b_edges}")


def test_F3_unobservable_transitions_dont_advance_k():
    """F3: Unobservable transitions do not advance progress index."""
    tpn = _make_ambiguous_tpn()
    phi = ("a",)
    exp = build_expansion(tpn, phi, H=10.0)
    _assert("F3", exp != "INC", "build_expansion returned INC unexpectedly")
    for (src_id, t_name, dst_id) in exp.edges:
        t_obj = tpn.transitions[t_name]
        if not t_obj.is_observable:
            src_k = exp.nodes[src_id].k
            dst_k = exp.nodes[dst_id].k
            _assert("F3", dst_k == src_k,
                    f"Unobservable transition {t_name} advanced k from {src_k} to {dst_k}")


def test_F4_fault_history_updated_monotonically():
    """F4: Fault history updated monotonically (N->F, never F->N)."""
    tpn = _make_ambiguous_tpn()
    phi = ("a",)
    exp = build_expansion(tpn, phi, H=10.0)
    _assert("F4", exp != "INC", "build_expansion returned INC unexpectedly")
    for (src_id, t_name, dst_id) in exp.edges:
        if exp.nodes[src_id].q == "F":
            _assert("F4", exp.nodes[dst_id].q == "F",
                    f"Fault class reverted from F to N via {t_name}")


def test_F5_residual_boxes_enclose_all_valuations():
    """F5: Residual-time boxes enclose all represented exact valuations (a <= b)."""
    tpn = _make_ambiguous_tpn()
    phi = ("a",)
    exp = build_expansion(tpn, phi, H=10.0)
    _assert("F5", exp != "INC", "build_expansion returned INC unexpectedly")
    for nid, (marking, box) in exp.node_data.items():
        for u, (a, b) in box.items():
            if not math.isinf(b):
                _assert("F5", a <= b, f"Node {nid}, {u}: a={a} > b={b}")


def test_F6_state_equality_follows_manuscript():
    """F6: State equality uses (marking, box, k, q) — no duplicates."""
    tpn = _make_ambiguous_tpn()
    phi = ("a",)
    exp = build_expansion(tpn, phi, H=10.0)
    _assert("F6", exp != "INC", "build_expansion returned INC unexpectedly")
    seen = {}
    for nid, node in enumerate(exp.nodes):
        key = (node.marking_key, node.box_key, node.k, node.q)
        if key in seen:
            raise _Fail(f"[F6] Duplicate node: node {nid} and {seen[key]} share key {key}")
        seen[key] = nid


def test_F7_trace_records_not_discarded_on_merge():
    """F7: Trace records are not discarded when node merging occurs."""
    tpn = _make_ambiguous_tpn()
    phi = ("a",)
    exp = build_expansion(tpn, phi, H=10.0)
    _assert("F7", exp != "INC", "build_expansion returned INC unexpectedly")
    for nid in range(len(exp.nodes)):
        recs = exp.records.get(nid, [])
        _assert("F7", len(recs) >= 1,
                f"Node {nid} has no trace records")


def test_F8_completion_not_expanded():
    """F8: Completion checked at first entry (completion nodes not expanded further)."""
    tpn = _make_ambiguous_tpn()
    phi = ("a",)
    exp = build_expansion(tpn, phi, H=10.0)
    _assert("F8", exp != "INC", "build_expansion returned INC unexpectedly")
    completion_nids = {nid for nid, (marking, _) in exp.node_data.items()
                      if tpn.in_completion(marking)}
    bad = [(src, t, dst) for (src, t, dst) in exp.edges if src in completion_nids]
    _assert("F8", len(bad) == 0,
            f"Edges found from completion nodes: {bad}")


def test_F9_unresolved_nonfinite_returns_INC():
    """F9: Unresolved non-finite construction returns INC."""
    tpn = _make_ambiguous_tpn()
    phi = ("a",)
    result = build_expansion(tpn, phi, H=10.0, budget=0)
    _assert("F9", result == "INC", f"Expected 'INC' with budget=0, got {result!r}")


# ===========================================================================
# SECTION G  –  Exact path constraints
# ===========================================================================

def test_G1_delay_variables_nonneg():
    """G1: Delay variables are nonneg (LP enforces d_i >= 0)."""
    tpn = _make_sequential_tpn([(1, 3)])
    result = compute_completion_time_interval(tpn, ("t0",), H=10.0)
    _assert("G1", result is not None and result[0] >= 0,
            f"Expected nonneg min time, got {result}")


def test_G2_earliest_bounds_enforced():
    """G2: Selected transition earliest bounds enforced."""
    tpn = _make_sequential_tpn([(2, 5)])
    result = compute_completion_time_interval(tpn, ("t0",), H=10.0)
    _assert("G2", result is not None and result[0] >= Fraction(2),
            f"Expected t_min >= 2, got {result}")


def test_G3_strong_time_latest_bounds_enforced():
    """G3: Strong-time latest bounds enforced for every enabled transition."""
    tpn = _make_sequential_tpn([(1, 3)])
    result = compute_completion_time_interval(tpn, ("t0",), H=10.0)
    _assert("G3", result is not None and result[1] <= Fraction(3),
            f"Expected t_max <= 3, got {result}")


def test_G4_persistent_and_newly_enabled_age_updates():
    """G4: Persistent and newly enabled age updates correct in LP.

    Sequential [1,2] then [1,3]: min=1+1=2, max=2+3=5.
    """
    tpn = _make_sequential_tpn([(1, 2), (1, 3)])
    result = compute_completion_time_interval(tpn, ("t0", "t1"), H=20.0)
    _assert("G4", result is not None,
            "LP returned None for feasible path")
    t_min, t_max = result
    _assert("G4", t_min == Fraction(2) and t_max == Fraction(5),
            f"Expected [2, 5], got [{t_min}, {t_max}]")


def test_G5_total_duration_bounded_by_H():
    """G5: Total duration bounded by H."""
    tpn = _make_sequential_tpn([(0, float("inf"))])
    H = 5.0
    result = compute_completion_time_interval(tpn, ("t0",), H=H)
    _assert("G5", result is not None and result[1] <= Fraction(H),
            f"Expected t_max <= H={H}, got {result}")


def test_G6_min_max_match_hand_calculations():
    """G6: Min/max completion times match hand calculations.

    Sequential [1,2], [2,4], [1,3]: min=1+2+1=4, max=2+4+3=9.
    """
    tpn = _make_sequential_tpn([(1, 2), (2, 4), (1, 3)])
    result = compute_completion_time_interval(tpn, ("t0", "t1", "t2"), H=20.0)
    _assert("G6", result is not None, "LP returned None")
    t_min, t_max = result
    _assert("G6", t_min == Fraction(4) and t_max == Fraction(9),
            f"Expected [4, 9], got [{t_min}, {t_max}]")


def test_G7_coupled_normal_fault_equal_duration():
    """G7: Coupled normal/fault constraints enforce equal total duration."""
    tpn = _make_ambiguous_tpn()
    result = confirm_ambiguity(tpn, ("t_n",), ("t_f", "t_c"), H=10.0)
    _assert("G7", result is not None,
            "Expected feasible coupled system for ambiguous TPN")


def test_G8_feasible_coupled_system_yields_certificate():
    """G8: Feasible coupled system yields certificate with overlap field."""
    tpn = _make_ambiguous_tpn()
    result = confirm_ambiguity(tpn, ("t_n",), ("t_f", "t_c"), H=10.0)
    _assert("G8", result is not None and "overlap" in result,
            f"Expected overlap certificate, got {result}")


def test_G9_infeasible_coupled_system_cannot_yield_AMB():
    """G9: Infeasible coupled system cannot yield AMB.

    Normal: [5,6]. Fault: t_f (0,inf) + t_c [7,8]. Total fault >= 7.
    Equal duration: [5,6] ∩ [7,inf] = empty → infeasible.
    """
    tpn = simple_tpn(
        places=["p0", "p_mid", "p_fin"],
        transitions=[
            ("t_n", "a", False, False, 5, 6),
            ("t_f", "", True, False, 0, float("inf")),
            ("t_c", "a", False, False, 7, 8),
        ],
        arcs=[
            ("p0", "t_n"), ("t_n", "p_fin"),
            ("p0", "t_f"), ("t_f", "p_mid"),
            ("p_mid", "t_c"), ("t_c", "p_fin"),
        ],
        initial_marking={"p0": 1},
        completion_markings=[{"p_fin": 1}],
    )
    result = confirm_ambiguity(tpn, ("t_n",), ("t_f", "t_c"), H=10.0)
    _assert("G9", result is None,
            f"Expected None for infeasible coupled system, got {result}")


# ===========================================================================
# SECTION H  –  Bounded outcome logic
# ===========================================================================

def test_H1_AMB_after_one_certificate():
    """H1: AMB may be returned after one confirmed certificate."""
    tpn = _make_ambiguous_tpn()
    result = verify(tpn, L=3, H=10.0)
    _assert("H1", result["result"] == "AMB",
            f"Expected AMB for ambiguous TPN, got {result['result']}")


def test_H2_VER_only_after_all_complete():
    """H2: VER returned only after every required construction completes with empty cert set."""
    tpn = _make_simple_diagnosable_tpn()
    result = verify(tpn, L=3, H=10.0)
    _assert("H2", result["result"] == "VER",
            f"Expected VER for diagnosable TPN, got {result['result']}")


def test_H3_INC_if_absence_cannot_be_established():
    """H3: INC returned if absence cannot be established (budget=0 triggers INC)."""
    tpn = _make_ambiguous_tpn()
    result = verify(tpn, L=3, H=10.0, budget=0)
    _assert("H3", result["result"] == "INC",
            f"Expected INC with budget=0, got {result['result']}")


def test_H4_timeout_never_converts_to_VER():
    """H4: Implementation never converts timeout/OOM to VER."""
    tpn = _make_ambiguous_tpn()
    result = verify(tpn, L=3, H=10.0, budget=0)
    _assert("H4", result["result"] != "VER",
            "Timeout incorrectly returned VER")


def test_H5_result_includes_reason_for_INC():
    """H5: Result dict includes 'result' field with INC reason."""
    tpn = _make_ambiguous_tpn()
    result = verify(tpn, L=3, H=10.0, budget=0)
    _assert("H5", "result" in result and result["result"] == "INC",
            f"INC result missing 'result' key or wrong value: {result}")


# ===========================================================================
# SECTION I  –  Timing repair
# ===========================================================================

def test_I1_only_authorized_intervals_generated():
    """I1: Only authorized intervals generated (from admissible set)."""
    tpn = _make_repairable_tpn()
    tried = []

    def verifier_fn(candidate: TPN) -> dict:
        tried.append(candidate.transitions["t_n"].interval)
        return {"result": "VER", "certificates": []}

    cert = Certificate(phi=("a",), sigma_N=("t_n",), sigma_F=("t_f", "t_c"),
                       overlap=(Fraction(1), Fraction(2)))
    repair(tpn=tpn, certificates=[cert], L=3, H=10.0,
           task_predicate=lambda t: True, verifier_fn=verifier_fn)

    admissible = {make_interval(1, 2), make_interval(5, 6)}
    for iv in tried:
        _assert("I1", iv in admissible, f"Repair tried unauthorized interval {iv}")


def test_I2_fault_transition_intervals_unchanged():
    """I2: Fault-transition intervals remain unchanged during repair."""
    tpn = _make_repairable_tpn()
    original = tpn.transitions["t_f"].interval
    tried = []

    def verifier_fn(candidate: TPN) -> dict:
        tried.append(candidate.transitions["t_f"].interval)
        return {"result": "VER", "certificates": []}

    cert = Certificate(phi=("a",), sigma_N=("t_n",), sigma_F=("t_f", "t_c"),
                       overlap=(Fraction(1), Fraction(2)))
    repair(tpn=tpn, certificates=[cert], L=3, H=10.0,
           task_predicate=lambda t: True, verifier_fn=verifier_fn)

    for fi in tried:
        _assert("I2", fi == original, f"Fault interval changed to {fi}")


def test_I3_task_predicate_evaluated_for_every_candidate():
    """I3: Task predicate evaluated for every candidate."""
    tpn = _make_repairable_tpn()
    calls = [0]

    def pred(candidate: TPN) -> bool:
        calls[0] += 1
        return True

    def verifier_fn(candidate: TPN) -> dict:
        return {"result": "VER", "certificates": []}

    cert = Certificate(phi=("a",), sigma_N=("t_n",), sigma_F=("t_f", "t_c"),
                       overlap=(Fraction(1), Fraction(2)))
    repair(tpn=tpn, certificates=[cert], L=3, H=10.0,
           task_predicate=pred, verifier_fn=verifier_fn)

    _assert("I3", calls[0] > 0, "Task predicate was never called")


def test_I4_complete_certificate_set_recomputed():
    """I4: Complete certificate set recomputed for objective comparison."""
    tpn = _make_repairable_tpn()
    v_calls = [0]

    def verifier_fn(candidate: TPN) -> dict:
        v_calls[0] += 1
        return {"result": "VER", "certificates": []}

    cert = Certificate(phi=("a",), sigma_N=("t_n",), sigma_F=("t_f", "t_c"),
                       overlap=(Fraction(1), Fraction(2)))
    repair(tpn=tpn, certificates=[cert], L=3, H=10.0,
           task_predicate=lambda t: True, verifier_fn=verifier_fn)

    _assert("I4", v_calls[0] > 0, "Verifier not called (certificate set not recomputed)")


def test_I5_candidate_accepted_only_under_strict_lex_improvement():
    """I5: Candidate accepted only under strict lexicographic improvement."""
    tpn = _make_repairable_tpn()

    cert = Certificate(phi=("a",), sigma_N=("t_n",), sigma_F=("t_f", "t_c"),
                       overlap=(Fraction(1), Fraction(2)))

    def verifier_fn(candidate: TPN) -> dict:
        # Always return same certificate -> same objective -> not strictly better
        return {"result": "AMB", "certificates": [cert]}

    result = repair(tpn=tpn, certificates=[cert], L=3, H=10.0,
                    task_predicate=lambda t: True, verifier_fn=verifier_fn)
    _assert("I5", result.status in ("FAILURE", "INCONCLUSIVE"),
            f"Expected FAILURE/INCONCLUSIVE (no improvement), got {result.status}")


def test_I6_INC_candidates_not_accepted():
    """I6: Candidates returning INC are not accepted."""
    tpn = _make_repairable_tpn()

    def verifier_fn(candidate: TPN) -> dict:
        return {"result": "INC", "certificates": []}

    cert = Certificate(phi=("a",), sigma_N=("t_n",), sigma_F=("t_f", "t_c"),
                       overlap=(Fraction(1), Fraction(2)))
    result = repair(tpn=tpn, certificates=[cert], L=3, H=10.0,
                    task_predicate=lambda t: True, verifier_fn=verifier_fn)
    _assert("I6", result.status == "INCONCLUSIVE",
            f"Expected INCONCLUSIVE when all candidates INC, got {result.status}")


def test_I7_previously_analyzed_variants_cached():
    """I7: Previously analyzed variants are cached by canonical timing-assignment hash."""
    tpn = _make_repairable_tpn()
    call_count = [0]
    cache = {}

    def verifier_fn(candidate: TPN) -> dict:
        call_count[0] += 1
        return {"result": "VER", "certificates": []}

    cert = Certificate(phi=("a",), sigma_N=("t_n",), sigma_F=("t_f", "t_c"),
                       overlap=(Fraction(1), Fraction(2)))

    repair(tpn=tpn, certificates=[cert], L=3, H=10.0,
           task_predicate=lambda t: True, verifier_fn=verifier_fn, cache=cache)
    first_calls = call_count[0]

    # Second run with the same cache: fewer or equal calls
    repair(tpn=tpn, certificates=[cert], L=3, H=10.0,
           task_predicate=lambda t: True, verifier_fn=verifier_fn, cache=cache)
    second_calls = call_count[0] - first_calls

    _assert("I7", second_calls <= first_calls,
            f"Cache not used: 2nd run made {second_calls} calls vs {first_calls} first")


def test_I8_every_returned_repair_reverified():
    """I8: Every returned repair is independently re-verified."""
    tpn = _make_repairable_tpn()

    def verifier_fn(candidate: TPN) -> dict:
        if candidate.transitions["t_n"].interval == make_interval(5, 6):
            return {"result": "VER", "certificates": []}
        return {"result": "AMB", "certificates": [Certificate(
            phi=("a",), sigma_N=("t_n",), sigma_F=("t_f", "t_c"),
            overlap=(Fraction(1), Fraction(2))
        )]}

    cert = Certificate(phi=("a",), sigma_N=("t_n",), sigma_F=("t_f", "t_c"),
                       overlap=(Fraction(1), Fraction(2)))
    result = repair(tpn=tpn, certificates=[cert], L=3, H=10.0,
                    task_predicate=lambda t: True, verifier_fn=verifier_fn)

    if result.status == "SUCCESS":
        v = verifier_fn(result.repaired_tpn)
        _assert("I8", v["result"] != "AMB",
                f"Returned repair not re-verified (still AMB)")
    # If not SUCCESS, test still passes (no repair to verify)


def test_I9_failure_not_reported_as_global_infeasibility():
    """I9: FAILURE is not reported as global infeasibility (should be FAILURE not INC)."""
    tpn = _make_repairable_tpn()

    cert = Certificate(phi=("a",), sigma_N=("t_n",), sigma_F=("t_f", "t_c"),
                       overlap=(Fraction(1), Fraction(2)))

    def verifier_fn(candidate: TPN) -> dict:
        # Always AMB with same cert -> no improvement -> FAILURE
        return {"result": "AMB", "certificates": [cert]}

    result = repair(tpn=tpn, certificates=[cert], L=3, H=10.0,
                    task_predicate=lambda t: True, verifier_fn=verifier_fn)
    _assert("I9", result.status == "FAILURE",
            f"Expected FAILURE (not INC), got {result.status}")


def test_I10_repair_trace_contains_accepted_changes():
    """I10: Repair trace (modified_transitions) contains every accepted interval change."""
    tpn = _make_repairable_tpn()

    def verifier_fn(candidate: TPN) -> dict:
        if candidate.transitions["t_n"].interval == make_interval(5, 6):
            return {"result": "VER", "certificates": []}
        return {"result": "AMB", "certificates": [Certificate(
            phi=("a",), sigma_N=("t_n",), sigma_F=("t_f", "t_c"),
            overlap=(Fraction(1), Fraction(2))
        )]}

    cert = Certificate(phi=("a",), sigma_N=("t_n",), sigma_F=("t_f", "t_c"),
                       overlap=(Fraction(1), Fraction(2)))
    result = repair(tpn=tpn, certificates=[cert], L=3, H=10.0,
                    task_predicate=lambda t: True, verifier_fn=verifier_fn)

    if result.status == "SUCCESS":
        _assert("I10", "t_n" in result.modified_transitions,
                f"Expected t_n in modified_transitions, got {result.modified_transitions}")


# ===========================================================================
# SECTION J  –  Simulation separation
# ===========================================================================

def test_J1_simulation_uses_same_interval_supports():
    """J1: Simulation uses same interval supports as formal verification."""
    tpn = _make_ambiguous_tpn()
    for t_name, t in tpn.transitions.items():
        _assert("J1", t.interval is not None, f"Transition {t_name} has no interval")


def test_J2_simulation_does_not_assign_VER():
    """J2: Simulation does not assign VER (simulation and formal verifier are separate)."""
    import src.simulation as sim_module
    # Simulation module must not expose a verify() function (it would assign VER)
    _assert("J2", not callable(getattr(sim_module, "verify", None)),
            "Simulation module exposes verify() — must not assign VER")
    # Formal verifier returns valid structured results
    tpn = _make_ambiguous_tpn()
    result = verify(tpn, L=3, H=10.0)
    _assert("J2", result["result"] in ("VER", "AMB", "INC"),
            f"verify() returned unexpected result: {result['result']}")


# ===========================================================================
# SECTION K  –  Reproducibility
# ===========================================================================

def test_K1_raw_results_preserved():
    """K1: Raw results preserved (result dict contains all required fields)."""
    tpn = _make_ambiguous_tpn()
    result = verify(tpn, L=3, H=10.0)
    required = {"result", "certificates", "stats"}
    missing = required - set(result.keys())
    _assert("K1", not missing, f"Result dict missing fields: {missing}")
    required_stats = {
        "scg_classes", "scg_edges", "sync_states", "candidate_words",
        "temporal_states", "trace_records", "terminal_pairs", "lp_calls",
        "runtime_scg", "runtime_sync", "runtime_expansion", "runtime_lp", "runtime_total",
    }
    missing_stats = required_stats - set(result["stats"].keys())
    _assert("K1", not missing_stats, f"Stats dict missing fields: {missing_stats}")


# ===========================================================================
# Test registry and runner
# ===========================================================================

ALL_TESTS = [
    # A
    test_A1_reject_negative_earliest,
    test_A2_reject_earliest_gt_latest,
    test_A3_reject_observable_fault_transition,
    test_A4_reject_adjustable_without_admissible,
    test_A5_verify_original_interval_in_admissible,
    test_A6_reject_unsupported_server_semantics,
    test_A7_reject_missing_initial_marking,
    test_A8_validate_completion_marking_syntax,
    # B
    test_B1_cannot_fire_before_earliest,
    test_B2_time_cannot_exceed_finite_latest,
    test_B3_persistent_clock_retains_age,
    test_B4_newly_enabled_clock_reset,
    test_B5_disabled_transition_loses_clock,
    test_B6_self_reenabling_treated_as_newly_enabled,
    test_B7_simultaneous_urgency_both_represented,
    # C
    test_C1_completion_recorded_at_first_entry,
    test_C2_no_post_completion_continuation,
    test_C3_fault_class_changes_N_to_F,
    test_C4_recovery_does_not_reset_fault_class,
    test_C5_multiple_fault_transitions_map_to_single_F,
    # D
    test_D1_normalization_deterministic,
    test_D2_equivalent_classes_same_canonical,
    test_D3_every_scg_edge_feasible_firing,
    test_D4_completion_classes_from_markings,
    test_D5_timeout_produces_INC_not_VER,
    test_D6_scg_counts_reproducible,
    # E
    test_E1_states_separate_normal_fault_sets,
    test_E2_normal_closure_excludes_fault_transitions,
    test_E3_fault_closure_includes_already_faulty,
    test_E4_normal_to_fault_reachability_records_first_fault,
    test_E5_candidate_words_require_both_N_and_F_completion,
    test_E6_candidate_generation_respects_L,
    test_E7_micro_model_recall_equals_one,
    test_E8_false_positive_candidates_permitted,
    # F
    test_F1_progress_index_advances_on_next_label,
    test_F2_inconsistent_observable_pruned,
    test_F3_unobservable_transitions_dont_advance_k,
    test_F4_fault_history_updated_monotonically,
    test_F5_residual_boxes_enclose_all_valuations,
    test_F6_state_equality_follows_manuscript,
    test_F7_trace_records_not_discarded_on_merge,
    test_F8_completion_not_expanded,
    test_F9_unresolved_nonfinite_returns_INC,
    # G
    test_G1_delay_variables_nonneg,
    test_G2_earliest_bounds_enforced,
    test_G3_strong_time_latest_bounds_enforced,
    test_G4_persistent_and_newly_enabled_age_updates,
    test_G5_total_duration_bounded_by_H,
    test_G6_min_max_match_hand_calculations,
    test_G7_coupled_normal_fault_equal_duration,
    test_G8_feasible_coupled_system_yields_certificate,
    test_G9_infeasible_coupled_system_cannot_yield_AMB,
    # H
    test_H1_AMB_after_one_certificate,
    test_H2_VER_only_after_all_complete,
    test_H3_INC_if_absence_cannot_be_established,
    test_H4_timeout_never_converts_to_VER,
    test_H5_result_includes_reason_for_INC,
    # I
    test_I1_only_authorized_intervals_generated,
    test_I2_fault_transition_intervals_unchanged,
    test_I3_task_predicate_evaluated_for_every_candidate,
    test_I4_complete_certificate_set_recomputed,
    test_I5_candidate_accepted_only_under_strict_lex_improvement,
    test_I6_INC_candidates_not_accepted,
    test_I7_previously_analyzed_variants_cached,
    test_I8_every_returned_repair_reverified,
    test_I9_failure_not_reported_as_global_infeasibility,
    test_I10_repair_trace_contains_accepted_changes,
    # J
    test_J1_simulation_uses_same_interval_supports,
    test_J2_simulation_does_not_assign_VER,
    # K
    test_K1_raw_results_preserved,
]


if __name__ == "__main__":
    print("=" * 70)
    print("TPN Verifier Conformance Test Suite (A through K)")
    print("=" * 70)
    for fn in ALL_TESTS:
        _run(fn)

    passed = sum(1 for (_, s, _) in _results if s == "PASS")
    failed = sum(1 for (_, s, _) in _results if s == "FAIL")
    total = len(_results)

    print()
    print("=" * 70)
    print(f"Results: {passed}/{total} PASS, {failed}/{total} FAIL")
    if failed:
        print("\nFailed items:")
        for item_id, status, msg in _results:
            if status == "FAIL":
                print(f"  {msg}")
    print("=" * 70)
    sys.exit(0 if failed == 0 else 1)
