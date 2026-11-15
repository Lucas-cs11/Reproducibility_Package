"""Required-behaviour regression coverage for the current formal implementation.

Remediation section 5.3.  Each test exercises the *shipped* verifier / semantics
code (never a re-implementation, never a mock) on one behaviour that the
supplement requires:

  1. normal diagnosable model                  -> VER
  2. normal/fault ambiguous model              -> AMB with an exact certificate
  3. empty or infeasible execution sequence    -> VER / no certificate
  4. strong-time urgency                       -> late or early firing rejected
  5. continuously enabled clocks               -> age retained across firings
  6. re-enabling and self-loop                 -> clock restarts, loops analysed
  7. computation limit / inconclusive result   -> INC with a reason
  8. complete time-constraint decision         -> exact interval / full enumeration
  9. model input error handling                -> validation + parser errors

Sources of truth:
  * the restored frozen micro fixtures ``code/benchmarks/micro/M01..M16``
    (``model.yaml`` + ``expected.json``) for the end-to-end verdicts, and
  * the frozen semantics contract in ``code/src/semantics/strong_time.py``
    (documented in the supplement, Module S1) for the clock behaviour.

No expected value is invented here: verdicts are produced by running the
verifier, and the only hardcoded expectations are the frozen fixture records
and exact fractions that follow from the stated intervals.
"""
from __future__ import annotations

import json
import sys
from fractions import Fraction as F
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from src.exact_confirmation.lp_solver import (  # noqa: E402
    compute_completion_time_interval,
    confirm_ambiguity,
)
from src.model.parser import parse_model  # noqa: E402
from src.model.tpn import TPN, Arc, Interval, Place, Transition  # noqa: E402
from src.model.validation import validate_model  # noqa: E402
from src.scg.builder import build_scg  # noqa: E402
from src.semantics.strong_time import (  # noqa: E402
    enabled_transitions,
    fire_transition,
    initial_timed_state,
    max_delay,
)
from src.verifier import verify  # noqa: E402

MICRO_DIR = PROJECT_ROOT / "benchmarks" / "micro"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _model(model_id: str):
    """Load a restored frozen micro fixture."""
    path = MICRO_DIR / model_id / "model.yaml"
    assert path.is_file(), f"missing frozen fixture: {path}"
    return parse_model(str(path))


def _expected(model_id: str) -> dict:
    path = MICRO_DIR / model_id / "expected.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _chain_tpn(intervals):
    """p0 -t0-> p1 -t1-> ... ; intervals = [(lo, hi), ...]."""
    n = len(intervals)
    places = {f"p{i}": Place(f"p{i}") for i in range(n + 1)}
    transitions = {
        f"t{i}": Transition(f"t{i}", "", False, False, Interval(F(lo), F(hi)))
        for i, (lo, hi) in enumerate(intervals)
    }
    arcs = []
    for i in range(n):
        arcs.append(Arc(f"p{i}", f"t{i}"))
        arcs.append(Arc(f"t{i}", f"p{i + 1}"))
    return TPN(
        places=places,
        transitions=transitions,
        arcs=arcs,
        initial_marking={"p0": 1},
        completion_markings=[{f"p{n}": 1}],
    )


def _self_loop_tpn():
    """Single observable self-loop transition p_loop -> p_loop."""
    return TPN(
        places={"p_loop": Place("p_loop")},
        transitions={
            "t_loop": Transition(
                "t_loop", "a", False, False, Interval(F(1), F(2))
            )
        },
        arcs=[Arc("p_loop", "t_loop"), Arc("t_loop", "p_loop")],
        initial_marking={"p_loop": 1},
        completion_markings=[{"p_loop": 1}],
    )


# ===========================================================================
# 1. Normal diagnosable model -> VER
# ===========================================================================

def test_normal_diagnosable_model_returns_ver():
    """M04: normal and fault branches emit distinct observable labels."""
    tpn, L, H = _model("M04")
    out = verify(tpn, L, H, complete_set=True)

    assert out["result"] == _expected("M04")["result"] == "VER"
    assert out["certificates"] == []
    assert out["enumeration_complete"] is True
    # No candidate word can ever be shared, so no LP is needed and none is run.
    assert out["stats"]["candidate_words"] == 0
    assert out["stats"]["lp_calls"] == 0


def test_hidden_fault_with_disjoint_timing_returns_ver():
    """M05: the fault is hidden (same observable label) but the completion
    windows are disjoint, so the shared word is not ambiguous."""
    tpn, L, H = _model("M05")
    out = verify(tpn, L, H, complete_set=True)

    assert out["result"] == _expected("M05")["result"] == "VER"
    assert out["certificates"] == []
    # A shared observable word does exist: the verdict depends on the timing.
    assert out["stats"]["candidate_words"] >= 1
    assert out["enumeration_complete"] is True


# ===========================================================================
# 2. Normal/fault ambiguous model -> AMB with an exact certificate
# ===========================================================================

def test_normal_fault_ambiguous_model_returns_amb():
    """M01: the running example is ambiguous, with one frozen certificate."""
    tpn, L, H = _model("M01")
    expected = _expected("M01")
    out = verify(tpn, L, H, complete_set=True)

    assert out["result"] == expected["result"] == "AMB"
    assert out["enumeration_complete"] is True
    assert len(out["certificates"]) == expected["certificate_count"] == 1

    cert = out["certificates"][0]
    assert list(cert.phi) == expected["candidate_words"][0]
    assert len(cert.sigma_N) > 0 and len(cert.sigma_F) > 0
    lo, hi = cert.overlap
    assert lo <= hi


def test_amb_certificate_is_exactly_confirmed_by_the_lp():
    """M02: the returned overlap is the exact LP optimum, not an enclosure."""
    tpn, L, H = _model("M02")
    out = verify(tpn, L, H, complete_set=True)
    assert out["result"] == "AMB"
    assert len(out["certificates"]) == 1

    cert = out["certificates"][0]
    confirmed = confirm_ambiguity(tpn, cert.sigma_N, cert.sigma_F, H)
    assert confirmed is not None
    assert confirmed["status"] == "FEASIBLE"
    assert tuple(confirmed["overlap"]) == tuple(cert.overlap)


# ===========================================================================
# 3. Empty or infeasible execution sequence
# ===========================================================================

def test_empty_execution_sequence_completes_at_zero():
    """The empty firing sequence is feasible and completes at time 0."""
    tpn = _chain_tpn([(1, 2)])
    assert compute_completion_time_interval(tpn, (), 20.0) == (F(0), F(0))


def test_empty_candidate_set_is_diagnosable():
    """M09: no fault branch exists, so no ambiguous execution word exists."""
    tpn, L, H = _model("M09")
    out = verify(tpn, L, H, complete_set=True)

    assert out["result"] == _expected("M09")["result"] == "VER"
    assert out["stats"]["candidate_words"] == 0
    assert out["stats"]["lp_calls"] == 0
    assert out["certificates"] == []
    assert out["enumeration_complete"] is True


def test_temporally_infeasible_execution_sequence_is_diagnosable():
    """M07: a shared candidate word exists, but every fault execution of it is
    excluded by strong-time urgency, so the model is diagnosable."""
    tpn, L, H = _model("M07")
    out = verify(tpn, L, H, complete_set=True)

    assert out["stats"]["candidate_words"] == 1
    assert out["result"] == _expected("M07")["result"] == "VER"
    assert out["certificates"] == []
    assert out["stats"]["lp_calls"] == 0
    assert out["enumeration_complete"] is True


def test_infeasible_time_constraint_sequence_has_no_completion_interval():
    """A firing sequence that cannot complete inside the horizon is infeasible."""
    tpn = _chain_tpn([(1, 2), (3, 4)])
    assert compute_completion_time_interval(tpn, ("t0", "t1"), 20.0) == (F(4), F(6))
    # Horizon 3 < the minimum completion time 4 -> infeasible.
    assert compute_completion_time_interval(tpn, ("t0", "t1"), 3.0) is None


# ===========================================================================
# 4. Strong-time urgency
# ===========================================================================

def _m06_after_split():
    """M06 state right after t_split: t_a[2,5] and t_b[1,3] enabled at age 0."""
    tpn, _, _ = _model("M06")
    state0 = initial_timed_state(tpn)
    state1 = fire_transition(tpn, state0, "t_split", F(0))
    return tpn, state1


def test_strong_time_urgency_rejects_firing_after_latest():
    tpn, state = _m06_after_split()
    # latest(t_a) = 5, so waiting 6 time units must be rejected as urgent.
    with pytest.raises(ValueError, match="Urgency violated"):
        fire_transition(tpn, state, "t_a", F(6))


def test_strong_time_urgency_rejects_firing_before_earliest():
    tpn, state = _m06_after_split()
    # earliest(t_a) = 2, firing after 1 time unit is too early.
    with pytest.raises(ValueError, match="too early"):
        fire_transition(tpn, state, "t_a", F(1))


def test_strong_urgency_prunes_temporally_infeasible_fault_branch():
    """M07: urgency on t_urgent[0,2] makes the fault path infeasible."""
    tpn, L, H = _model("M07")
    out = verify(tpn, L, H, complete_set=True)
    assert out["result"] == "VER"
    assert out["certificates"] == []
    assert out["stats"]["temporal_states"] > 0  # the word was really expanded


# ===========================================================================
# 5. Continuously enabled clocks
# ===========================================================================

def test_continuously_enabled_clocks_retain_their_age():
    """M06: t_a's clock keeps running while t_b fires (persistent clocks)."""
    tpn, state1 = _m06_after_split()
    assert set(enabled_transitions(tpn, state1)) == {"t_a", "t_b"}
    # t_b's deadline (latest 3) is the binding one.
    assert max_delay(tpn, state1) == F(3)

    state2 = fire_transition(tpn, state1, "t_b", F(1))
    assert set(enabled_transitions(tpn, state2)) == {"t_a"}
    # Age retained, not reset: 1 time unit has elapsed since t_a became enabled.
    assert state2.clock["t_a"] == F(1)
    assert max_delay(tpn, state2) == F(4)

    # t_a may now fire with absolute age 4, inside [2, 5].
    state3 = fire_transition(tpn, state2, "t_a", F(3))
    assert state3.marking.get("p_mid_a") == 1
    assert state3.clock["t_join"] == F(0)  # newly enabled join gets a fresh clock

    state4 = fire_transition(tpn, state3, "t_join", F(0))
    assert state4.marking.get("p_done") == 1


def test_continuously_enabled_clock_model_verdict():
    tpn, L, H = _model("M06")
    out = verify(tpn, L, H, complete_set=True)
    assert out["result"] == _expected("M06")["result"] == "VER"
    assert out["certificates"] == []


# ===========================================================================
# 6. Re-enabling and self-loop
# ===========================================================================

def test_self_reenabling_transition_is_treated_as_newly_enabled():
    tpn = _self_loop_tpn()
    state0 = initial_timed_state(tpn)
    assert state0.clock["t_loop"] == F(0)

    state1 = fire_transition(tpn, state0, "t_loop", F(1))
    assert state1.marking == {"p_loop": 1}  # self-loop preserves the marking
    # Documented semantics: self-reenabling => treated as newly enabled => reset.
    assert state1.clock["t_loop"] == F(0)


def test_re_enabled_transition_restarts_its_clock():
    """t1 disables itself, t2 re-enables it: the new clock starts at 0."""
    tpn = TPN(
        places={"p0": Place("p0"), "p1": Place("p1")},
        transitions={
            "t1": Transition("t1", "a", False, False, Interval(F(1), F(2))),
            "t2": Transition("t2", "", False, False, Interval(F(0), F(0))),
        },
        arcs=[
            Arc("p0", "t1"), Arc("t1", "p1"),
            Arc("p1", "t2"), Arc("t2", "p0"),
        ],
        initial_marking={"p0": 1},
        completion_markings=[{"p0": 1}],
    )
    state0 = initial_timed_state(tpn)
    assert set(enabled_transitions(tpn, state0)) == {"t1"}

    state1 = fire_transition(tpn, state0, "t1", F(1))
    assert set(enabled_transitions(tpn, state1)) == {"t2"}
    assert state1.clock["t2"] == F(0)

    state2 = fire_transition(tpn, state1, "t2", F(0))
    assert set(enabled_transitions(tpn, state2)) == {"t1"}
    assert state2.clock["t1"] == F(0)  # re-enabled => clock restarted


def test_self_loop_model_is_built_and_verified():
    tpn = _self_loop_tpn()
    scg = build_scg(tpn)
    assert len(scg.classes) == 1
    assert len(scg.edges) == 1
    out = verify(tpn, 3, 20.0)
    assert out["result"] == "VER"  # no fault branch => diagnosable
    assert out["certificates"] == []


def test_zero_time_unobservable_self_loop_is_inconclusive():
    """M10: a zero-time unobservable cycle is reported as INC, never as VER."""
    tpn, L, H = _model("M10")
    out = verify(tpn, L, H)
    assert out["result"] == _expected("M10")["result"] == "INC"
    assert out["inconclusive_reason"] == "ZERO_TIME_UNOBSERVABLE_CYCLE"
    assert out["certificates"] == []
    assert out["enumeration_complete"] is False


# ===========================================================================
# 7. Computation limit / inconclusive result
# ===========================================================================

def test_computation_limit_returns_inconclusive_with_reason():
    """M02 with a too-small temporal-expansion budget must be INC, and the very
    same model must be AMB with a sufficient budget (the limit is the only
    difference)."""
    tpn, L, H = _model("M02")

    limited = verify(tpn, L, H, budget=2, complete_set=True)
    assert limited["result"] == "INC"
    assert limited["inconclusive_reason"] == "BUDGET_EXHAUSTED"
    assert limited["certificates"] == []
    assert limited["enumeration_complete"] is False

    enough = verify(tpn, L, H, budget=50, complete_set=True)
    assert enough["result"] == "AMB"
    assert enough["enumeration_complete"] is True


# ===========================================================================
# 8. Complete time-constraint decision
# ===========================================================================

def test_complete_time_constraint_interval_is_exact():
    """Exact rational bounds, not a sampled enclosure."""
    one_step = _chain_tpn([(2, 4)])
    assert compute_completion_time_interval(one_step, ("t0",), 20.0) == (F(2), F(4))

    two_steps = _chain_tpn([(1, 2), (3, 4)])
    assert compute_completion_time_interval(
        two_steps, ("t0", "t1"), 20.0
    ) == (F(4), F(6))


def test_complete_set_decision_enumerates_every_certificate():
    """M02 in COMPLETE_SET mode analyses every candidate word and reports the
    frozen certificate count, with the complete-time-constraint overlap."""
    tpn, L, H = _model("M02")
    expected = _expected("M02")
    out = verify(tpn, L, H, complete_set=True)

    assert out["certificate_mode"] == "COMPLETE_SET"
    assert out["enumeration_complete"] is True
    assert out["stats"]["candidate_words_processed"] == out["stats"]["candidate_words"]
    assert len(out["certificates"]) == expected["certificate_count"]
    for cert in out["certificates"]:
        assert list(cert.phi) == expected["candidate_words"][0]


def test_first_certificate_mode_does_not_claim_completeness():
    """FIRST_CERTIFICATE mode may stop at the first certificate; it must not
    claim a complete enumeration."""
    tpn, L, H = _model("M01")
    out = verify(tpn, L, H)  # complete_set defaults to False

    assert out["result"] == "AMB"
    assert out["certificate_mode"] == "FIRST_CERTIFICATE"
    assert len(out["certificates"]) >= 1
    assert out["enumeration_complete"] is False


# ===========================================================================
# 9. Model input error handling
# ===========================================================================

def test_validate_model_reports_observable_fault_transition():
    tpn = TPN(
        places={"p0": Place("p0"), "p1": Place("p1")},
        transitions={
            "t_fault": Transition(
                "t_fault", "a", True, False, Interval(F(0), F(1))
            )
        },
        arcs=[Arc("p0", "t_fault"), Arc("t_fault", "p1")],
        initial_marking={"p0": 1},
        completion_markings=[{"p1": 1}],
    )
    errors = validate_model(tpn)
    assert any("must be unobservable" in e for e in errors), errors


def test_validate_model_rejects_missing_completion_markings():
    tpn = _chain_tpn([(1, 2)])
    tpn.completion_markings = []
    errors = validate_model(tpn)
    assert any("completion_markings is empty" in e for e in errors), errors


def test_validate_model_rejects_isolated_place():
    tpn = TPN(
        places={"p0": Place("p0"), "p1": Place("p1"), "p_iso": Place("p_iso")},
        transitions={
            "t0": Transition("t0", "", False, False, Interval(F(1), F(2)))
        },
        arcs=[Arc("p0", "t0"), Arc("t0", "p1")],
        initial_marking={"p0": 1},
        completion_markings=[{"p1": 1}],
    )
    errors = validate_model(tpn)
    assert any("isolated" in e for e in errors), errors


def test_interval_rejects_inverted_bounds():
    with pytest.raises(ValueError, match="latest"):
        Interval(F(3), F(1))


def test_parse_model_rejects_malformed_interval(tmp_path):
    bad = tmp_path / "bad_model.yaml"
    bad.write_text(
        "places: [p0, p1]\n"
        "transitions:\n"
        "  - id: t0\n"
        "    interval: [0, 1, 2]\n"
        "arcs:\n"
        "  - [p0, t0]\n"
        "  - [t0, p1]\n"
        "initial_marking: {p0: 1}\n"
        "completion_markings:\n"
        "  - {p1: 1}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Interval must be"):
        parse_model(str(bad))


def test_verifier_reports_unreachable_completion_as_inc():
    """An input model whose completion marking is unreachable is reported as
    INC with a reason instead of crashing or claiming VER."""
    tpn = TPN(
        places={"p0": Place("p0"), "p1": Place("p1"), "p_done": Place("p_done")},
        transitions={
            "t0": Transition("t0", "a", False, False, Interval(F(1), F(2)))
        },
        arcs=[Arc("p0", "t0"), Arc("t0", "p1")],
        initial_marking={"p0": 1},
        completion_markings=[{"p_done": 1}],
    )
    out = verify(tpn, 5, 20.0)
    assert out["result"] == "INC"
    assert out["inconclusive_reason"] == "COMPLETION_UNREACHABLE"
    assert out["certificates"] == []
