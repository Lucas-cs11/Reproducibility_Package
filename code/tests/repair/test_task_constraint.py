"""
Task-preservation constraint tests.

Covers:
  * ReferenceBehaviorSet freeze guards and fingerprint identity
  * AlwaysTrue / legacy-predicate adapters (bit-identical legacy behavior)
  * ExactCriticalSequencePreservation pass / fail / drift / scope
  * LP-internal gating at every selection stage (P1 probe, P1 fall-through,
    P2 per-point, P3, P4 combined + fallback)
  * Tightening-direction code contract
  * End-to-end repair: legacy equivalence, final recheck violation,
    no-bypass audit, schema compatibility
  * Coquand baseline explicitly out of v1 scope
"""
from __future__ import annotations

import sys
from dataclasses import FrozenInstanceError
from fractions import Fraction as F
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from src.model.parser import parse_model
from src.model.tpn import (
    Arc,
    AuthorizedRange,
    Interval,
    Place,
    Transition,
    TPN,
)
from src.repair.algorithm import RepairResult, repair
from src.repair.exhaustive import exhaustive_repair
from src.repair.lp_interval_search import (
    _assert_tightening_direction,
    compute_repair_for_certificate,
    find_tightening_interval,
)
from src.repair.task_constraint import (
    AlwaysTrueTaskConstraint,
    ExactCriticalSequencePreservation,
    LegacyPredicateTaskConstraint,
    ProposalContext,
    ReferenceBehaviorSet,
    TaskAudit,
    TaskConstraintResult,
    task_candidate_id,
)
from src.verifier import verify


# ---------------------------------------------------------------------------
# Synthetic net helpers (each net produces a real AMB certificate via verify)
# ---------------------------------------------------------------------------


def _tr(
    name: str,
    label: str,
    fault: bool,
    adj: bool,
    iv: Interval,
    ar: AuthorizedRange | None = None,
) -> Transition:
    return Transition(
        name=name,
        label=label,
        is_fault=fault,
        is_adjustable=adj,
        interval=iv,
        admissible_intervals=(iv,),
        authorized_range=ar,
    )


def _ar(lmin, lmax, umin, umax, res=1) -> AuthorizedRange:
    return AuthorizedRange(F(lmin), F(lmax), F(umin), F(umax), F(res))


def _iv(l: int, u: int) -> Interval:
    return Interval(F(l), F(u))


def _build(transitions: dict, arcs: list[tuple[str, str]]) -> TPN:
    places: dict[str, Place] = {}
    for a in arcs:
        for n in (a[0], a[1]):
            if n.startswith("p"):
                places.setdefault(n, Place(n))
    return TPN(
        places,
        transitions,
        [Arc(a, b) for a, b in arcs],
        {"p0": 1},
        [{"p_done": 1}],
    )


def _cert(net: TPN, L: int, H: float):
    out = verify(net, L, H, complete_set=True)
    assert out["result"] == "AMB", out
    assert out["certificate_mode"] == "COMPLETE_SET"
    assert out["enumeration_complete"] is True
    return out


# P1 net: two T_delta_F recovery transitions with authorized ranges.
# sigma_N=[t_choice_n,t_n_body,t_c] [2,4]; sigma_F=[t_choice_f,t_recov1,t_recov2,t_c] [2,6].
def _p1_net() -> TPN:
    return _build(
        {
            "t_choice_n": _tr("t_choice_n", "", False, False, _iv(0, 0)),
            "t_choice_f": _tr("t_choice_f", "", True, False, _iv(0, 0)),
            "t_n_body": _tr("t_n_body", "", False, False, _iv(2, 4)),
            "t_recov1": _tr(
                "t_recov1", "", False, True, _iv(1, 3), _ar(1, 5, 1, 5, 1 / 2)
            ),
            "t_recov2": _tr(
                "t_recov2", "", False, True, _iv(1, 3), _ar(1, 5, 1, 5, 1 / 2)
            ),
            "t_c": _tr("t_c", "e_c", False, False, _iv(0, 0)),
        },
        [
            ("p0", "t_choice_n"), ("t_choice_n", "p_n"),
            ("p0", "t_choice_f"), ("t_choice_f", "p_f"),
            ("p_n", "t_n_body"), ("t_n_body", "p_pre"),
            ("p_f", "t_recov1"), ("t_recov1", "p_mid"),
            ("p_mid", "t_recov2"), ("t_recov2", "p_pre"),
            ("p_pre", "t_c"), ("t_c", "p_done"),
        ],
    )


# P3 net: single T_delta_N t_adj with authorized range; no other adjustable.
# sigma_N=[t_choice_n,t_adj,t_c] [1,4]; sigma_F=[t_choice_f,t_f_body,t_c] [3,4].
def _p3_net() -> TPN:
    return _build(
        {
            "t_choice_n": _tr("t_choice_n", "", False, False, _iv(0, 0)),
            "t_choice_f": _tr("t_choice_f", "", True, False, _iv(0, 0)),
            "t_adj": _tr("t_adj", "", False, True, _iv(1, 4), _ar(1, 4, 1, 4)),
            "t_f_body": _tr("t_f_body", "", False, False, _iv(3, 4)),
            "t_c": _tr("t_c", "e_c", False, False, _iv(0, 0)),
        },
        [
            ("p0", "t_choice_n"), ("t_choice_n", "p_n"),
            ("p0", "t_choice_f"), ("t_choice_f", "p_f"),
            ("p_n", "t_adj"), ("t_adj", "p_pre"),
            ("p_f", "t_f_body"), ("t_f_body", "p_pre"),
            ("p_pre", "t_c"), ("t_c", "p_done"),
        ],
    )


# P4 net: shared T_cap prefix, then branch. P1 fails alone (l_recov l_max too
# small), P2 tightens only partially (width stays > 0), P4 combination
# eliminates.  sigma_N=[t_cap,t_choice_n,t_n_var,t_c] [1,5];
# sigma_F=[t_cap,t_choice_f,t_recov,t_c] [2,6].
def _p4_net() -> TPN:
    return _build(
        {
            "t_cap": _tr("t_cap", "", False, True, _iv(1, 3), _ar(1, 3, 1, 3, 1)),
            "t_choice_n": _tr("t_choice_n", "", False, False, _iv(0, 0)),
            "t_choice_f": _tr("t_choice_f", "", True, False, _iv(0, 0)),
            "t_n_var": _tr("t_n_var", "", False, False, _iv(0, 2)),
            "t_recov": _tr("t_recov", "", False, True, _iv(1, 3), _ar(1, 3, 1, 3, 1)),
            "t_c": _tr("t_c", "e_c", False, False, _iv(0, 0)),
        },
        [
            ("p0", "t_cap"), ("t_cap", "p_mid"),
            ("p_mid", "t_choice_n"), ("t_choice_n", "p_n"), ("p_n", "t_n_var"),
            ("t_n_var", "p_pre"),
            ("p_mid", "t_choice_f"), ("t_choice_f", "p_f"), ("p_f", "t_recov"),
            ("t_recov", "p_pre"),
            ("p_pre", "t_c"), ("t_c", "p_done"),
        ],
    )


def _m14():
    return parse_model(str(PROJECT_ROOT / "benchmarks/micro/M14/model.yaml"))


def _gate(result: bool):
    """A candidate_gate that returns a fixed acceptance decision."""

    def gate(candidate, ctx):
        return TaskConstraintResult(
            passed=result, constraint_name="test_gate"
        )

    return gate


# ---------------------------------------------------------------------------
# 1. ReferenceBehaviorSet freeze guards
# ---------------------------------------------------------------------------


def test_reference_behavior_set_frozen_lifetime():
    net, L, H = _m14()
    out = _cert(net, L, H)
    ref = ReferenceBehaviorSet.from_verification(
        out, net, 10.0, model_id="M14", L=2
    )
    with pytest.raises(FrozenInstanceError):
        ref.normal_sequences = ()  # type: ignore[misc]


def test_reference_behavior_set_rejects_incomplete_verification():
    net = _m14()[0]
    good = _cert(net, 2, 10.0)
    cert = good["certificates"][0]

    base = dict(good)
    base["result"] = "VER"
    with pytest.raises(ValueError, match="AMB"):
        ReferenceBehaviorSet.from_verification(base, net, 10.0)

    base = dict(good)
    base["certificate_mode"] = "FIRST_CERTIFICATE"
    with pytest.raises(ValueError, match="COMPLETE_SET"):
        ReferenceBehaviorSet.from_verification(base, net, 10.0)

    base = dict(good)
    base["enumeration_complete"] = False
    with pytest.raises(ValueError, match="enumeration_complete"):
        ReferenceBehaviorSet.from_verification(base, net, 10.0)

    base = dict(good)
    base["certificates"] = []
    with pytest.raises(ValueError, match="at least one certificate"):
        ReferenceBehaviorSet.from_verification(base, net, 10.0)

    # dict-shaped certificates (mapping protocol) must be accepted too.
    ref = ReferenceBehaviorSet.from_verification(
        good, net, 10.0, model_id="M14", L=2
    )
    assert cert.sigma_N in ref.normal_sequences
    assert cert.sigma_F in ref.fault_sequences


def test_reference_fingerprint_includes_model_identity():
    net, L, H = _m14()
    out = _cert(net, L, H)
    ref1 = ReferenceBehaviorSet.from_verification(out, net, H, model_id="M14", L=L)
    ref2 = ReferenceBehaviorSet.from_verification(out, net, H, model_id="OTHER", L=L)
    ref3 = ReferenceBehaviorSet.from_verification(out, net, H, model_id="M14", L=L + 1)
    assert ref1.reference_fingerprint == ref1.reference_fingerprint
    assert ref1.reference_fingerprint != ref2.reference_fingerprint
    assert ref1.reference_fingerprint != ref3.reference_fingerprint


# ---------------------------------------------------------------------------
# 2. Constraint semantics
# ---------------------------------------------------------------------------


def test_always_true_accepts_every_candidate():
    c = AlwaysTrueTaskConstraint()
    res = c.evaluate(None, None, None)
    assert res.passed
    assert res.constraint_name == "always_true"


def test_legacy_predicate_adapter_preserves_side_effects():
    calls = []
    seen = []

    def pred(tpn):
        calls.append(tpn)
        seen.append(len(calls))
        return len(calls) <= 1

    c = LegacyPredicateTaskConstraint(pred)
    r1 = c.evaluate(None, None, None)
    r2 = c.evaluate(None, None, None)
    assert r1.passed and not r2.passed
    assert len(calls) == 2 and len(seen) == 2  # callable invoked each time


def test_exact_preservation_pass_with_completion_drift():
    net, L, H = _m14()
    out = _cert(net, L, H)
    ref = ReferenceBehaviorSet.from_verification(out, net, H, model_id="M14", L=L)
    c = ExactCriticalSequencePreservation(ref)

    # N0 itself passes.
    assert c.evaluate(net, net, ref).passed
    # Moving the normal window still keeps the sequence feasible under H=10.
    for new_iv in (_iv(1, 3), _iv(5, 6)):
        cand = net.copy_with_interval("t_adj", new_iv)
        res = c.evaluate(cand, net, ref)
        assert res.passed, res.failed_constraints
        assert res.metrics["n_normal_retained"] == 1
        assert res.metrics["n_fault_retained"] == 1


def test_exact_preservation_fails_when_sequence_infeasible():
    net = _p3_net()
    H = 5.0
    out = _cert(net, 2, H)
    ref = ReferenceBehaviorSet.from_verification(out, net, H, model_id="p3", L=2)
    c = ExactCriticalSequencePreservation(ref)

    cand = net.copy_with_interval("t_adj", _iv(6, 7))  # normal window [6,7] > H
    res = c.evaluate(cand, net, ref)
    assert not res.passed
    assert res.failed_constraints == ("normal:0",)
    assert res.details["lost_normal"] == [["t_choice_n", "t_adj", "t_c"]]


def test_exact_preservation_scope_ignores_non_reference_behaviors():
    # M14 has exactly one certificate; a complete firing sequence that is not
    # in it (empty-word normal branch) is NOT part of the reference set and
    # may become infeasible without failing the constraint.
    net, L, H = _m14()
    # Add an adjustable side branch p0 -> t_side -> p_done (unobservable,
    # empty word).  It never pairs with the fault sequence, so no certificate
    # contains it.
    t_side = _tr("t_side", "", False, True, _iv(0, 0))
    transitions = dict(net.transitions)
    transitions["t_side"] = t_side
    arcs = list(net.arcs) + [Arc("p0", "t_side"), Arc("t_side", "p_done")]
    net2 = TPN(
        net.places | {"p_side": Place("p_side")},
        transitions,
        arcs,
        net.initial_marking,
        net.completion_markings,
    )
    out = _cert(net2, L, H)
    assert "t_side" not in {x for s in out["certificates"] for x in s.sigma_N}
    ref = ReferenceBehaviorSet.from_verification(out, net2, H, model_id="M14b", L=L)
    c = ExactCriticalSequencePreservation(ref)

    # Make t_side infeasible under H — non-reference, must still pass.
    cand = net2.copy_with_interval("t_side", Interval(F(10), F(11)))
    res = c.evaluate(cand, net2, ref)
    assert res.passed
    assert res.metrics["n_normal_retained"] == 1


def test_exact_preservation_metadata_mismatch_raises():
    net, L, H = _m14()
    out = _cert(net, L, H)
    ref_a = ReferenceBehaviorSet.from_verification(out, net, H, model_id="A", L=L)
    ref_b = ReferenceBehaviorSet.from_verification(out, net, H, model_id="B", L=L)
    c = ExactCriticalSequencePreservation(ref_a)
    with pytest.raises(ValueError, match="does not match"):
        c.evaluate(net, net, ref_b)


def test_task_cache_namespaced_by_reference():
    net, L, H = _m14()
    out = _cert(net, L, H)
    ref = ReferenceBehaviorSet.from_verification(out, net, H, model_id="M14", L=L)
    c = ExactCriticalSequencePreservation(ref)
    cand = net.copy_with_interval("t_adj", _iv(1, 3))

    r1 = c.evaluate(cand, net, ref)
    assert r1.metrics["task_cache_hit"] == 0
    assert r1.metrics["task_lp_calls_actual"] == 2
    r2 = c.evaluate(cand, net, ref)
    assert r2.metrics["task_cache_hit"] == 1
    assert r2.metrics["task_lp_calls_actual"] == 0
    assert r2.passed == r1.passed


# ---------------------------------------------------------------------------
# 3. LP-internal gating (P1-P4 selection stages)
# ---------------------------------------------------------------------------


def test_p1_proposal_gated_and_falls_through():
    net = _p1_net()
    out = _cert(net, 2, 10.0)
    cert = out["certificates"][0]

    # Ungated: P1 picks t_recov1's minimal separating bound (singleton 7/2).
    res = compute_repair_for_certificate(net, cert, 10.0)
    assert res == [("t_recov1", Interval(F(7, 2), F(7, 2)))]

    # Reject every proposal that modifies t_recov1 -> falls through to t_recov2.
    def gate(candidate, ctx):
        modified = str(candidate.transitions["t_recov1"].interval) != "[1, 3]"
        return TaskConstraintResult(
            passed=not modified, constraint_name="test"
        )

    res2 = compute_repair_for_certificate(net, cert, 10.0, candidate_gate=gate)
    assert res2 is not None and res2[0][0] == "t_recov2"


def test_p1_singleton_monotone_probe():
    net = _p1_net()
    out = _cert(net, 2, 10.0)
    cert = out["certificates"][0]

    # Minimal separating bound is the singleton [7/2,7/2] with 7/2 > u0=3.
    # Reject it; the monotone-continuation probe at l_max=[5,5] must be tried.
    def gate(candidate, ctx):
        iv = candidate.transitions["t_recov1"].interval
        return TaskConstraintResult(
            passed=str(iv) != "[7/2, 7/2]", constraint_name="test"
        )

    res = compute_repair_for_certificate(net, cert, 10.0, candidate_gate=gate)
    assert res == [("t_recov1", Interval(F(5), F(5)))]


def test_p2_per_point_gate_skips_rejected_points():
    net = _p4_net()
    out = _cert(net, 2, 10.0)
    cert = out["certificates"][0]
    ar = net.transitions["t_cap"].authorized_range

    seen = []

    def gate(candidate, ctx):
        seen.append((ctx.lp_stage, str(candidate.transitions["t_cap"].interval)))
        return TaskConstraintResult(
            passed=str(candidate.transitions["t_cap"].interval) != "[1, 1]",
            constraint_name="test",
        )

    best = find_tightening_interval(
        net, cert.sigma_N, cert.sigma_F, 10.0, "t_cap", ar, gate
    )
    assert best is not None
    assert str(best) != "[1, 1]"  # the width-minimizing point was gated out
    assert any(stage == "P2" for stage, _ in seen)
    assert any(iv == "[1, 1]" for _, iv in seen)  # rejected point recorded


def test_p3_proposal_gated_and_falls_through():
    net = _p3_net()
    out = _cert(net, 2, 10.0)
    cert = out["certificates"][0]

    res = compute_repair_for_certificate(net, cert, 10.0)
    assert res == [("t_adj", _iv(1, 1))]

    def gate(candidate, ctx):
        return TaskConstraintResult(
            passed=str(candidate.transitions["t_adj"].interval) != "[1, 1]",
            constraint_name="test",
        )

    res2 = compute_repair_for_certificate(net, cert, 10.0, candidate_gate=gate)
    assert res2 == [("t_adj", Interval(F(1), F(5, 2)))]


def test_p4_combined_candidate_gated_with_fallback():
    net = _p4_net()
    out = _cert(net, 2, 10.0)
    cert = out["certificates"][0]

    # Ungated: P4 returns the combined [t_cap tightening, t_recov bound].
    res = compute_repair_for_certificate(net, cert, 10.0)
    assert res is not None and len(res) == 2
    assert res[0][0] == "t_cap" and res[1][0] == "t_recov"

    # Reject the combined candidate -> P4 fallback returns the tightening alone.
    def gate(candidate, ctx):
        cap = str(candidate.transitions["t_cap"].interval)
        rec = str(candidate.transitions["t_recov"].interval)
        return TaskConstraintResult(
            passed=not (cap == "[1, 1]" and rec == "[3, 3]"),
            constraint_name="test",
        )

    res2 = compute_repair_for_certificate(net, cert, 10.0, candidate_gate=gate)
    assert res2 == [("t_cap", _iv(1, 1))]

    # Reject all proposals that move t_recov -> fallback, never the combined.
    def gate2(candidate, ctx):
        return TaskConstraintResult(
            passed=str(candidate.transitions["t_recov"].interval) == "[1, 3]",
            constraint_name="test",
        )

    res3 = compute_repair_for_certificate(net, cert, 10.0, candidate_gate=gate2)
    assert res3 == [("t_cap", _iv(1, 1))]


def test_tightening_direction_contract():
    with pytest.raises(AssertionError):
        _assert_tightening_direction("P1", _iv(1, 3), _iv(0, 4))  # lowers earliest
    with pytest.raises(AssertionError):
        _assert_tightening_direction("P1", _iv(1, 3), _iv(2, 4))  # not a P1 family
    with pytest.raises(AssertionError):
        _assert_tightening_direction("P3", _iv(1, 4), _iv(2, 3))  # moves earliest
    with pytest.raises(AssertionError):
        _assert_tightening_direction("P3", _iv(1, 4), _iv(1, 5))  # raises latest
    # Valid families pass.
    _assert_tightening_direction("P1", _iv(1, 3), Interval(F(7, 2), F(7, 2)))
    _assert_tightening_direction("P3", _iv(1, 4), _iv(1, 1))


# ---------------------------------------------------------------------------
# 4. End-to-end repair behavior
# ---------------------------------------------------------------------------


def test_repair_legacy_predicate_equivalence():
    net, L, H = _m14()
    out = _cert(net, L, H)
    certs = out["certificates"]

    def verifier_fn(t):
        return verify(t, L, H, complete_set=True)

    r_legacy = repair(
        net, certs, L, H, task_predicate=lambda t: True,
        verifier_fn=verifier_fn,
    )
    r_constraint = repair(
        net, certs, L, H, task_constraint=AlwaysTrueTaskConstraint(),
        verifier_fn=verifier_fn,
    )
    assert r_legacy.status == "SUCCESS"
    assert r_constraint.status == "SUCCESS"
    assert r_legacy.modified_transitions == r_constraint.modified_transitions
    assert r_legacy.repaired_tpn is not None and r_constraint.repaired_tpn is not None
    for name, t in r_legacy.repaired_tpn.transitions.items():
        assert t.interval == r_constraint.repaired_tpn.transitions[name].interval
    assert r_constraint.task_audit["constraint_name"] == "always_true"


def test_repair_result_schema_compat_additive_fields():
    # Old-field construction still works; new fields default cleanly.
    r = RepairResult(
        status="FAILURE",
        repaired_tpn=None,
        iterations=3,
        modified_transitions=["t_adj"],
        independent_final_verdict="AMB",
        repair_backend="greedy",
    )
    assert r.task_audit is None and r.failure_reason is None


def test_repair_no_bypass_audit_records_rejected_candidates():
    net, L, H = _m14()
    out = _cert(net, L, H)
    certs = out["certificates"]
    calls = []

    def verifier_fn(t):
        calls.append(t)
        return verify(t, L, H, complete_set=True)

    class RejectAll:
        name = "reject_all"

        def evaluate(self, candidate, reference, metadata):
            return TaskConstraintResult(
                passed=False, constraint_name=self.name
            )

    r = repair(
        net, certs, L, H, task_constraint=RejectAll(),
        verifier_fn=verifier_fn,
    )
    assert r.status == "FAILURE"
    assert len(calls) == 0  # no candidate bypassed the gate into verification
    audit = r.task_audit
    assert audit["rejected_by_task"] > 0
    rejected = [
        e for e in audit["entries"] if e["verification_status"] == "SKIPPED_TASK"
    ]
    assert rejected, "gate-rejected candidates must be audited"
    for e in rejected:
        assert e["objective_before"] is not None
        assert e["changes"] is not None
    assert audit["adopted"] == 0


def test_repair_final_recheck_violation():
    net, L, H = _m14()
    out = _cert(net, L, H)
    certs = out["certificates"]

    def verifier_fn(t):
        return verify(t, L, H, complete_set=True)

    class PassThenFail:
        """Pass during search, fail at the final recheck (belt-and-suspenders)."""

        name = "pass_then_fail"

        def __init__(self):
            self.remaining = 2

        def evaluate(self, candidate, reference, metadata):
            passed = self.remaining > 0
            self.remaining -= 1
            return TaskConstraintResult(
                passed=passed, constraint_name=self.name
            )

    r = repair(
        net, certs, L, H, task_constraint=PassThenFail(),
        verifier_fn=verifier_fn,
    )
    assert r.status == "FAILURE"
    assert r.failure_reason == "TASK_PRESERVATION_VIOLATION"
    final_entries = [
        e for e in r.task_audit["entries"] if e["step"] == "final"
    ]
    assert final_entries and final_entries[-1]["task_passed"] is False


def test_exact_constraint_repair_succeeds_on_m14():
    net, L, H = _m14()
    out = _cert(net, L, H)
    ref = ReferenceBehaviorSet.from_verification(out, net, H, model_id="M14", L=L)
    c = ExactCriticalSequencePreservation(ref)

    def verifier_fn(t):
        return verify(t, L, H, complete_set=True)

    r = repair(
        net, out["certificates"], L, H, task_constraint=c,
        reference_model=net, metadata=ref, verifier_fn=verifier_fn,
    )
    assert r.status == "SUCCESS"
    assert r.modified_transitions == ["t_adj"]
    assert r.task_audit["adopted"] == 1
    final = [
        e for e in r.task_audit["entries"] if e["step"] == "final"
    ]
    assert final and final[-1]["task_passed"] is True


def test_exhaustive_backend_accepts_constraint():
    net, L, H = _m14()
    out = _cert(net, L, H)
    r = exhaustive_repair(
        net, out["certificates"], L, H, verifier_fn=lambda t: verify(t, L, H, complete_set=True),
    )
    assert r.status == "SUCCESS"
    assert r.task_audit["constraint_name"] == "always_true"


# ---------------------------------------------------------------------------
# 5. Scope contract
# ---------------------------------------------------------------------------


def test_coquand_baseline_out_of_scope():
    from src.repair import global_constraint_repair

    sig = global_constraint_repair.global_constraint_repair.__code__
    assert "task_constraint" not in sig.co_varnames[: sig.co_argcount]
    assert "task_predicate" not in sig.co_varnames[: sig.co_argcount]
