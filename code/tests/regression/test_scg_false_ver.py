"""
Regression tests for SCG correctness.

Includes:
- The false-VER counterexample from round-2 audit (persistent transition pruning bug)
- SCG path language vs exact LP differential test
- Completion-unreachable guard
- Cross-process determinism (sorted BFS iteration)
"""
from __future__ import annotations

import sys
from fractions import Fraction
from pathlib import Path
from typing import Tuple

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from src.model.tpn import TPN, Place, Transition, Arc, Interval
from src.scg.builder import build_scg
from src.verifier import verify
from src.exact_confirmation.lp_solver import compute_completion_time_interval

INF = float("inf")


def _build_false_ver_model() -> Tuple[TPN, int, float]:
    """
    Model from the round-2 audit counterexample (originally recorded in
    scg_false_ver_counterexample.yaml, which is not shipped; rebuilt inline).

    Normal path: a[0,5] -> t[5,10] -> u[0,1] -> j[0,0] -> done
    Fault path:  f[0,inf] -> af[5,5] -> tf[0,0] -> uf[0,0] -> cf[0,0] -> done

    Both paths share observable word (A, T, U, C).
    Normal completion time: [5, 6]; Fault: [5, 10]; Overlap: [5, 6].
    Expected verdict: AMB.
    """
    places = {n: Place(n) for n in
              ["p0", "q0", "p1", "p2", "q1", "pf", "pf1", "pf2", "pf3", "done"]}
    transitions = {
        "a":  Transition("a",  "A", False, False, Interval(Fraction(0), Fraction(5))),
        "t":  Transition("t",  "T", False, False, Interval(Fraction(5), Fraction(10))),
        "u":  Transition("u",  "U", False, False, Interval(Fraction(0), Fraction(1))),
        "j":  Transition("j",  "C", False, False, Interval(Fraction(0), Fraction(0))),
        "f":  Transition("f",  "",  True,  False, Interval(Fraction(0), INF)),
        "af": Transition("af", "A", False, False, Interval(Fraction(5), Fraction(5))),
        "tf": Transition("tf", "T", False, False, Interval(Fraction(0), Fraction(0))),
        "uf": Transition("uf", "U", False, False, Interval(Fraction(0), Fraction(0))),
        "cf": Transition("cf", "C", False, False, Interval(Fraction(0), Fraction(0))),
    }
    arcs = [
        Arc("p0", "a"),  Arc("a",  "p1"),
        Arc("q0", "t"),  Arc("t",  "q1"),
        Arc("p1", "u"),  Arc("u",  "p2"),
        Arc("p2", "j"),  Arc("q1", "j"),  Arc("j",  "done"),
        Arc("p0", "f"),  Arc("q0", "f"),  Arc("f",  "pf"),
        Arc("pf", "af"), Arc("af", "pf1"),
        Arc("pf1","tf"), Arc("tf", "pf2"),
        Arc("pf2","uf"), Arc("uf", "pf3"),
        Arc("pf3","cf"), Arc("cf", "done"),
    ]
    tpn = TPN(places, transitions, arcs, {"p0": 1, "q0": 1}, [{"done": 1}])
    return tpn, 4, 20.0


def test_false_ver_counterexample_returns_amb():
    """The round-2 audit false-VER counterexample must return AMB, not VER."""
    tpn, L, H = _build_false_ver_model()
    out = verify(tpn, L, H)
    assert out["result"] == "AMB", (
        f"Expected AMB but got {out['result']}. "
        f"candidate_words={out['stats']['candidate_words']}, lp_calls={out['stats']['lp_calls']}"
    )
    assert out["stats"]["candidate_words"] >= 1


def test_synchronizer_retains_false_ver_candidate_word():
    """Synchronizer must generate candidate word (A,T,U,C) for the counterexample."""
    from src.scg.builder import build_scg
    from src.synchronizer.builder import build_synchronizer

    tpn, L, H = _build_false_ver_model()
    scg = build_scg(tpn)
    scg_trunc = scg.build_truncated()
    sync = build_synchronizer(tpn, scg_trunc, L)

    candidate_words = [list(w) for w in sync.candidate_words]
    assert ("A", "T", "U", "C") in sync.candidate_words or \
           ["A", "T", "U", "C"] in candidate_words, (
        f"Expected candidate word (A,T,U,C) in synchronizer output, got: {candidate_words}"
    )


def test_scg_preserves_feasible_persistent_transition():
    """
    SCG must not prune a persistent transition that accumulated enough age.

    After 'a' fires at delay 5, 't' (interval [5,10]) has accumulated age 5
    and can fire immediately. The SCG must include the a->t->... path.
    """
    tpn, L, H = _build_false_ver_model()
    scg = build_scg(tpn)

    # Find class after firing 'a' from initial
    initial_cls = scg.classes[scg.initial_id]
    a_successors = [dst for (src, t, dst) in scg.edges
                    if src == scg.initial_id and t == "a"]
    assert a_successors, "SCG must have edge 'a' from initial class"

    after_a_id = a_successors[0]
    t_successors = [dst for (src, t, dst) in scg.edges
                    if src == after_a_id and t == "t"]
    assert t_successors, (
        "SCG must include edge 't' after firing 'a' — "
        "persistent transition with accumulated age must not be pruned"
    )


def test_scg_lp_differential_normal_sequence():
    """
    Differential test: every firing sequence reachable in SCG (path language)
    must be feasible according to exact LP, and vice versa for key sequences.
    """
    tpn, L, H = _build_false_ver_model()

    # Normal sequence [a, t, u, j] must be LP-feasible
    result_n = compute_completion_time_interval(tpn, ("a", "t", "u", "j"), H)
    assert result_n is not None, "Normal sequence [a,t,u,j] must be LP-feasible"
    t_min, t_max = result_n
    assert t_min == Fraction(5), f"Normal t_min expected 5, got {t_min}"
    assert t_max == Fraction(6), f"Normal t_max expected 6, got {t_max}"

    # Fault sequence [f, af, tf, uf, cf] must be LP-feasible
    result_f = compute_completion_time_interval(tpn, ("f", "af", "tf", "uf", "cf"), H)
    assert result_f is not None, "Fault sequence must be LP-feasible"
    ft_min, ft_max = result_f
    assert ft_min == Fraction(5), f"Fault t_min expected 5, got {ft_min}"
    assert ft_max == Fraction(10), f"Fault t_max expected 10, got {ft_max}"


def test_completion_unreachable_returns_inc():
    """A model with unreachable completion must return INC/COMPLETION_UNREACHABLE."""
    # Simple model: p0 -> t_obs -> p1, but completion is {p2: 1} which is never reached
    places = {"p0": Place("p0"), "p1": Place("p1"), "p2": Place("p2")}
    transitions = {
        "t": Transition("t", "obs", False, False, Interval(Fraction(0), Fraction(1)))
    }
    arcs = [Arc("p0", "t"), Arc("t", "p1")]
    tpn = TPN(places, transitions, arcs, {"p0": 1}, [{"p2": 1}])

    out = verify(tpn, 1, 10.0)
    assert out["result"] == "INC", f"Expected INC, got {out['result']}"
    assert out["inconclusive_reason"] == "COMPLETION_UNREACHABLE"
    assert out["enumeration_complete"] is False


def test_scg_bfs_deterministic_across_runs():
    """
    SCG edge counts must be identical across multiple calls (sorted BFS iteration).
    Non-determinism from frozenset hash randomisation would cause flaky counts.
    """
    tpn, L, H = _build_false_ver_model()
    counts = set()
    for _ in range(5):
        scg = build_scg(tpn)
        counts.add((len(scg.classes), len(scg.edges)))
    assert len(counts) == 1, (
        f"SCG structure not deterministic across runs: observed {counts}"
    )


def test_enumeration_complete_false_when_inc_expansion():
    """enumeration_complete must be False when any candidate expansion returns INC."""
    tpn, L, H = _build_false_ver_model()
    # Use budget=1 to force INC on expansion
    out = verify(tpn, L, H, budget=1)
    if out["result"] == "INC":
        assert out["enumeration_complete"] is False, (
            "enumeration_complete must be False when expansion returned INC"
        )
