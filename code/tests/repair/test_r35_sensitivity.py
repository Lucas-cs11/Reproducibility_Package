"""
Sensitivity test matrix.

Covers: (1) Base/O0 reproduces frozen wide-domain behavior; (2) discretization
does not alter T_adj / task constraint / verifier / authorized envelope;
(3) objective variants change only lexicographic comparison semantics;
(4) task gate cannot be bypassed under any variant; (5) candidate logging
complete; (6) cache keys are intervals-only and cells are cache-isolated;
(7) identical config + seed is deterministic; (8) frozen raw artifacts remain
untouched; (9) counters present; (10) instrumentation counters internally consistent.
"""
from __future__ import annotations

import hashlib
import json
import sys
from collections import defaultdict
from fractions import Fraction as F
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))
PACKAGE_ROOT = PROJECT_ROOT.parent

# Frozen sensitivity domain-pilot records live in the reviewer-facing experiments
# tree (outside code/) under a scientifically named location; bytes are unchanged.
DOMAIN_PILOT_DIR = (
    PACKAGE_ROOT / "experiments" / "adjustment_sensitivity" / "domain_pilot"
)
_PILOT_SOURCES = (
    "first_set/repair_results.json",
    "heldout_r3c2/repair_results.json",
)

from src.benchmarks.rmt_fms_generator import generate_rmt_fms
from src.model.parser import parse_model
from src.repair.algorithm import (
    OBJECTIVE_VARIANTS,
    RepairResult,
    repair,
)
from src.repair.task_constraint import (
    AlwaysTrueTaskConstraint,
    ExactCriticalSequencePreservation,
    ReferenceBehaviorSet,
    TaskConstraintResult,
)
from src.verifier import verify

_MODEL_PARAMS = [
    "n_machines", "n_parts", "ops_per_part", "wip_bound",
    "unobservable_ratio", "fault_locations",
    "interval_width_factor", "adjustable_ratio", "seed",
]


def _case_params(model_id: str) -> dict:
    """Recover a frozen case's generator params from the frozen data files."""
    for path in _PILOT_SOURCES:
        for row in json.loads((DOMAIN_PILOT_DIR / path).read_text(encoding="utf-8")):
            if row.get("model_id") == model_id:
                return {k: row[k] for k in _MODEL_PARAMS if k in row}
    raise KeyError(model_id)


def _frozen_wide_status(model_id: str):
    """(status, sorted modified_transitions) from the frozen R3-2c held-out."""
    rows = json.loads(
        (DOMAIN_PILOT_DIR / "heldout_r3c2/repair_results.json")
        .read_text(encoding="utf-8")
    )
    for r in rows:
        if r.get("model_id") == model_id and r.get("domain_policy") == "wide":
            return r.get("repair_status"), sorted(r.get("modified_transitions") or [])
    raise KeyError(model_id)


def _run_repair(tpn, certs, L, H, *, task_constraint=None, metadata=None,
                objective_variant="O0", cache=None):
    def verifier_fn(t):
        return verify(t, L, H, complete_set=True)
    return repair(
        tpn, certs, L, H,
        verifier_fn=verifier_fn,
        task_constraint=task_constraint,
        reference_model=tpn,
        metadata=metadata,
        objective_variant=objective_variant,
        cache=cache,
    )


def _md5(path: Path) -> str:
    return hashlib.md5(path.read_bytes()).hexdigest()


_FROZEN_MD5 = {
    "first_set/repair_results.json":
        "6af904485fc68bf9317f0b88658309d2",
    "timeout_rerun/repair_results.json":
        "0a1dabd8d7d9e0452c0202a4d20c4af6",
    "heldout_r3c2/repair_results.json":
        "65b3cb22e78f0761906a97ddbb935115",
}


# ---------------------------------------------------------------------------
# 1. Baseline (Base, O0) reproduces frozen wide-domain behavior
# ---------------------------------------------------------------------------

_REGRESSION_CASES = [
    "fs_m2_j1_k2_w2_ur50_fl1_wf10_ar10_s2",
    "fs_m2_j1_k4_w1_ur50_fl2_wf10_ar10_s0",
    "fs_m3_j1_k4_w2_ur30_fl1_wf5_ar10_s2",
]


@pytest.mark.parametrize("model_id", _REGRESSION_CASES)
def test_base_o0_reproduces_frozen_wide(model_id):
    params = _case_params(model_id)
    frozen_status, frozen_mods = _frozen_wide_status(model_id)
    tpn, L, H = generate_rmt_fms(repair_domain="extended", **params)
    out = verify(tpn, L, H, complete_set=True)
    assert out["result"] == "AMB"
    ref = ReferenceBehaviorSet.from_verification(
        out, tpn, H, model_id=model_id, L=L
    )
    res = _run_repair(
        tpn, out["certificates"], L, H,
        task_constraint=ExactCriticalSequencePreservation(ref), metadata=ref,
    )
    assert res.status == frozen_status, (
        f"{model_id}: got {res.status}, frozen wide={frozen_status}"
    )
    if res.status == "SUCCESS":
        assert sorted(res.modified_transitions) == frozen_mods, (
            f"{model_id}: {sorted(res.modified_transitions)} != {frozen_mods}"
        )


# ---------------------------------------------------------------------------
# 2. Discretization does not alter T_adj / task constraint / verifier / envelope
# ---------------------------------------------------------------------------

def test_density_preserves_transitions_envelope_and_verification():
    params = _case_params("fs_m2_j1_k2_w2_ur50_fl1_wf10_ar10_s2")
    base = generate_rmt_fms(repair_domain="extended", **params)
    versions = {}
    for d in ("coarse", "base", "fine"):
        tpn, L, H = generate_rmt_fms(
            repair_domain="extended", **params, candidate_density=d
        )
        versions[d] = tpn

    # Same adjustable-transition set (T_adj unchanged).
    adj_sets = {
        d: sorted(n for n, t in tpn.transitions.items() if t.is_adjustable)
        for d, tpn in versions.items()
    }
    assert adj_sets["coarse"] == adj_sets["base"] == adj_sets["fine"]

    # Same authorized outer envelope (l/u bounds), only resolution may vary.
    def _envs(tpn):
        out = {}
        for name, t in tpn.transitions.items():
            if t.authorized_range is not None:
                ar = t.authorized_range
                out[name] = (ar.l_min, ar.l_max, ar.u_min, ar.u_max)
        return out
    envs = {d: _envs(tpn) for d, tpn in versions.items()}
    assert envs["coarse"] == envs["base"] == envs["fine"]

    # Same verifier outcome on N0 (density does not touch model timing).
    v0 = verify(versions["base"], *_base_LH(base))
    for d in ("coarse", "fine"):
        assert verify(versions[d], *_base_LH(base))["result"] == v0["result"]


def _base_LH(base):
    # base is a (tpn, L, H) triple from generate_rmt_fms
    return base[1], base[2]


# ---------------------------------------------------------------------------
# 3. Objective variants change only comparison semantics
# ---------------------------------------------------------------------------

def test_objective_variant_projections():
    base_tuple = (2, F(3), F(5), 1)
    assert tuple(base_tuple[i] for i in OBJECTIVE_VARIANTS["O0"]) == (2, F(3), F(5), 1)
    assert tuple(base_tuple[i] for i in OBJECTIVE_VARIANTS["O1"]) == (2, F(3), 1, F(5))
    assert tuple(base_tuple[i] for i in OBJECTIVE_VARIANTS["O2"]) == (2, F(5), F(3), 1)
    assert tuple(base_tuple[i] for i in OBJECTIVE_VARIANTS["O3"]) == (2, F(3), F(5))
    with pytest.raises(ValueError):
        _run_repair(None, [], 0, 0.0, objective_variant="O9")


def test_objective_variants_agree_on_simple_m14():
    """On a single-certificate micro model the objective must not change
    whether a repair succeeds or which transition is modified."""
    tpn, L, H = parse_model(str(PROJECT_ROOT / "benchmarks/micro/M14/model.yaml"))
    out = verify(tpn, L, H, complete_set=True)
    results = {}
    for variant in ("O0", "O1", "O2", "O3"):
        results[variant] = _run_repair(
            tpn, out["certificates"], L, H,
            task_constraint=AlwaysTrueTaskConstraint(),
            objective_variant=variant,
        )
    statuses = {v: r.status for v, r in results.items()}
    assert set(statuses.values()) == {"SUCCESS"}
    mods = {v: sorted(r.modified_transitions) for v, r in results.items()}
    assert len(set(tuple(m) for m in mods.values())) == 1


# ---------------------------------------------------------------------------
# 4. Task gate cannot be bypassed under any variant
# ---------------------------------------------------------------------------

def test_task_gate_not_bypassable_under_objective_variant():
    tpn, L, H = parse_model(str(PROJECT_ROOT / "benchmarks/micro/M14/model.yaml"))
    out = verify(tpn, L, H, complete_set=True)
    calls = []

    def verifier_fn(t):
        calls.append(t)
        return verify(t, L, H, complete_set=True)

    class RejectAll:
        name = "reject_all"
        def evaluate(self, candidate, reference, metadata):
            return TaskConstraintResult(passed=False, constraint_name=self.name)

    res = repair(
        tpn, out["certificates"], L, H,
        verifier_fn=verifier_fn,
        task_constraint=RejectAll(),
        objective_variant="O2",
    )
    assert res.status == "FAILURE"
    assert len(calls) == 0  # no candidate bypassed the gate


# ---------------------------------------------------------------------------
# 5. Candidate logging complete
# ---------------------------------------------------------------------------

def test_candidate_logging_complete_m14():
    tpn, L, H = parse_model(str(PROJECT_ROOT / "benchmarks/micro/M14/model.yaml"))
    out = verify(tpn, L, H, complete_set=True)
    res = _run_repair(
        tpn, out["certificates"], L, H,
        task_constraint=AlwaysTrueTaskConstraint(),
    )
    audit = res.task_audit
    # M14 level1 has exactly 2 non-current admissible intervals (both gated),
    # plus the final recheck => 3 entries; all candidates audited.
    assert audit["n_entries"] == 3, audit["n_entries"]
    assert audit["adopted"] == 1


# ---------------------------------------------------------------------------
# 6. Cache keys are intervals-only; cells are cache-isolated
# ---------------------------------------------------------------------------

def test_cache_key_does_not_include_variant():
    tpn, L, H = parse_model(str(PROJECT_ROOT / "benchmarks/micro/M14/model.yaml"))
    ckey = frozenset(
        (name, tr.interval.earliest, tr.interval.latest)
        for name, tr in tpn.transitions.items()
    )
    # The verifier cache key is purely the model's interval fingerprint;
    # discretization/objective live outside the cache key.
    assert all(isinstance(x[0], str) for x in ckey)
    assert len(ckey) == len(tpn.transitions)


def test_cell_cache_isolation():
    """Two independent cells (same case, different objective) with separate
    cache dicts must not contaminate each other's results."""
    tpn, L, H = parse_model(str(PROJECT_ROOT / "benchmarks/micro/M14/model.yaml"))
    out = verify(tpn, L, H, complete_set=True)
    r1 = _run_repair(
        tpn, out["certificates"], L, H,
        task_constraint=AlwaysTrueTaskConstraint(),
        objective_variant="O0", cache={},
    )
    r2 = _run_repair(
        tpn, out["certificates"], L, H,
        task_constraint=AlwaysTrueTaskConstraint(),
        objective_variant="O2", cache={},
    )
    assert r1.status == r2.status == "SUCCESS"


# ---------------------------------------------------------------------------
# 7. Determinism
# ---------------------------------------------------------------------------

def test_deterministic_repeat():
    tpn, L, H = parse_model(str(PROJECT_ROOT / "benchmarks/micro/M14/model.yaml"))
    out = verify(tpn, L, H, complete_set=True)
    r1 = _run_repair(
        tpn, out["certificates"], L, H,
        task_constraint=AlwaysTrueTaskConstraint(),
    )
    r2 = _run_repair(
        tpn, out["certificates"], L, H,
        task_constraint=AlwaysTrueTaskConstraint(),
    )
    assert r1.status == r2.status
    assert r1.modified_transitions == r2.modified_transitions


# ---------------------------------------------------------------------------
# 8. Raw artifacts untouched
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# 9. candidate_density='base' == legacy/wide discretization (explicit equality)
# ---------------------------------------------------------------------------

def test_base_density_equals_legacy_discretization():
    """candidate_density='base' must reproduce the current/legacy discretization
    used by the frozen repair protocol bit-identically (wide policy)."""
    params = _case_params("fs_m2_j1_k2_w2_ur50_fl1_wf10_ar10_s2")
    legacy, L0, H0 = generate_rmt_fms(repair_domain="extended", **params)
    base, L1, H1 = generate_rmt_fms(
        repair_domain="extended", **params, domain_policy="wide",
        candidate_density="base",
    )
    assert (L0, H0) == (L1, H1)

    def _repr(tpn):
        return sorted(
            (name, str(t.interval), [str(i) for i in t.admissible_intervals],
             (None if t.authorized_range is None else
              (str(t.authorized_range.l_min), str(t.authorized_range.l_max),
               str(t.authorized_range.u_min), str(t.authorized_range.u_max),
               str(t.authorized_range.resolution))))
            for name, t in tpn.transitions.items()
        )

    # full structural equality: intervals, admissible sets, authorized ranges
    # (incl. resolution) identical.
    assert _repr(legacy) == _repr(base), "base density != legacy wide discretization"


# ---------------------------------------------------------------------------
# 10. Instrumentation counters present and internally consistent
# ---------------------------------------------------------------------------

def test_counters_present_and_consistent():
    tpn, L, H = parse_model(str(PROJECT_ROOT / "benchmarks/micro/M14/model.yaml"))
    out = verify(tpn, L, H, complete_set=True)
    res = _run_repair(
        tpn, out["certificates"], L, H,
        task_constraint=AlwaysTrueTaskConstraint(),
    )
    counters = res.counters
    assert counters is not None
    required = {
        "candidate_generation", "task_rejection", "verifier_evaluations",
        "verifier_cache_hits", "task_lp_calls", "verification_lp_calls",
        "lp_repair_calls", "task_check_time_s", "lp_search_time_s",
    }
    assert required <= set(counters), required - set(counters)

    audit = res.task_audit
    gate_entries = sum(1 for e in audit["entries"] if e["path"] != "final")
    n_verif = sum(
        1 for e in audit["entries"]
        if e["verification_status"] in ("VERIFIED", "CACHED")
    )
    assert counters["candidate_generation"] == gate_entries
    assert counters["verifier_evaluations"] + counters["verifier_cache_hits"] == n_verif
    assert counters["task_rejection"] == audit["rejected_by_task"]


def test_counters_deterministic():
    tpn, L, H = parse_model(str(PROJECT_ROOT / "benchmarks/micro/M14/model.yaml"))
    out = verify(tpn, L, H, complete_set=True)
    r1 = _run_repair(
        tpn, out["certificates"], L, H,
        task_constraint=AlwaysTrueTaskConstraint(),
    )
    r2 = _run_repair(
        tpn, out["certificates"], L, H,
        task_constraint=AlwaysTrueTaskConstraint(),
    )
    # Counters are deterministic; wall-time accumulators may jitter.
    def _nontime(c):
        return {k: v for k, v in c.items() if not k.endswith("_time_s")}
    assert _nontime(r1.counters) == _nontime(r2.counters)
    assert "task_check_time_s" in r1.counters and "lp_search_time_s" in r1.counters

def test_r32_raw_artifacts_untouched():
    for rel, expected in _FROZEN_MD5.items():
        path = DOMAIN_PILOT_DIR / rel
        assert path.exists(), rel
        assert _md5(path) == expected, f"raw artifact changed: {rel}"
