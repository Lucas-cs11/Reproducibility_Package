"""
Helper script: run a single repair instance and print JSON result to stdout.
Called via subprocess by the exploratory repair-experiment runner.

Usage:
    python3 code/drivers/_run_one_repair.py <model_id> <params_json> <repair_domain> [backend] [task_constraint] [domain_policy] [candidate_density] [lp_resolution] [objective_variant]

backend: 'greedy' (default, Algorithm S4.3) or 'exhaustive'
         (certificate-scoped exhaustive search).
task_constraint: 'always_true' (default; psi_task == 1, legacy batch behavior)
    or 'exact_critical_sequence_preservation' (R3-2a: the repaired model must
    keep every critical sequence frozen from the N0 complete-set AMB
    certificate enumeration timed-feasible under the horizon).
domain_policy: 'wide'|'moderate'|'narrow' (R3-2b Tadj-controllability tier
    ladder over the t_recov admissible/authorized domain; default 'wide' =
    the submitted extended domain, bit-identical).
candidate_density: 'coarse'|'base'|'fine' (R3-5A nested discretization over
    the wide semantic envelope; default None = unchanged current behavior).
lp_resolution: optional LP-search resolution override (e.g. '1/2'), used by
    the R3-5A D1/D2 mechanism diagnostics; default aligned with density.
objective_variant: 'O0'..'O3' (R3-5B lexicographic projection; default O0).
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from src.benchmarks.rmt_fms_generator import generate_rmt_fms
from src.verifier import verify
from src.repair.algorithm import repair
from src.repair.exhaustive import exhaustive_repair
from fractions import Fraction

from src.repair.task_constraint import (
    AlwaysTrueTaskConstraint,
    ExactCriticalSequencePreservation,
    ReferenceBehaviorSet,
)

_TASK_CONSTRAINTS = ("always_true", "exact_critical_sequence_preservation")
_OBJECTIVE_VARIANTS = ("O0", "O1", "O2", "O3")

_MODEL_PARAMS = [
    "n_machines", "n_parts", "ops_per_part", "wip_bound",
    "unobservable_ratio", "fault_locations",
    "interval_width_factor", "adjustable_ratio", "seed",
]


def main():
    model_id = sys.argv[1]
    params = json.loads(sys.argv[2])
    repair_domain = sys.argv[3] if len(sys.argv) > 3 else "standard"
    backend = sys.argv[4] if len(sys.argv) > 4 else "greedy"
    task_constraint_name = sys.argv[5] if len(sys.argv) > 5 else "always_true"
    if task_constraint_name not in _TASK_CONSTRAINTS:
        result = {
            "model_id": model_id,
            "repair_domain": repair_domain,
            "backend": backend,
            "task_constraint": task_constraint_name,
            "execution_status": "ERROR",
            "error": f"unknown task_constraint: {task_constraint_name}",
        }
        print(json.dumps(result))
        return

    domain_policy = sys.argv[6] if len(sys.argv) > 6 and sys.argv[6] else None
    candidate_density = sys.argv[7] if len(sys.argv) > 7 and sys.argv[7] else None
    lp_resolution_raw = sys.argv[8] if len(sys.argv) > 8 and sys.argv[8] else None
    objective_variant = sys.argv[9] if len(sys.argv) > 9 else "O0"
    if objective_variant not in _OBJECTIVE_VARIANTS:
        result = {
            "model_id": model_id,
            "repair_domain": repair_domain,
            "backend": backend,
            "task_constraint": task_constraint_name,
            "objective_variant": objective_variant,
            "execution_status": "ERROR",
            "error": f"unknown objective_variant: {objective_variant}",
        }
        print(json.dumps(result))
        return
    lp_resolution = (
        Fraction(lp_resolution_raw) if lp_resolution_raw else None
    )

    result = {
        "model_id": model_id,
        "repair_domain": repair_domain,
        "backend": backend,
        "task_constraint": task_constraint_name,
        "domain_policy": domain_policy,
        "candidate_density": candidate_density,
        "lp_resolution": lp_resolution_raw,
        "objective_variant": objective_variant,
        **{k: params.get(k) for k in _MODEL_PARAMS},
        "n_places": None,
        "n_transitions": None,
        "n_adjustable_transitions": None,
        "verify_complete_verdict": None,
        "n_certificates": None,
        "verify_complete_time_s": None,
        "repair_status": None,
        "repair_iterations": None,
        "n_modified_transitions": None,
        "modified_transitions": None,
        "repair_time_s": None,
        # Exhaustive-backend diagnostics (None for greedy).
        "solve_status": None,
        "candidates_evaluated": None,
        "scope_size": None,
        "scoped_transitions": None,
        "independent_final_verdict": None,
        # Task-preservation diagnostics.
        "n_rejected_by_task": None,
        "task_failure_reason": None,
        "task_audit": None,
        "execution_status": "ERROR",
        "error": None,
    }

    try:
        model_params = {k: params[k] for k in _MODEL_PARAMS}
        tpn, L, H = generate_rmt_fms(
            **model_params, repair_domain=repair_domain, domain_policy=domain_policy,
            candidate_density=candidate_density, lp_resolution=lp_resolution,
        )

        result["n_places"] = len(tpn.places)
        result["n_transitions"] = len(tpn.transitions)
        result["n_adjustable_transitions"] = sum(
            1 for t in tpn.transitions.values() if t.is_adjustable
        )

        if result["n_adjustable_transitions"] == 0:
            result["repair_status"] = "NO_ADJUSTABLE"
            result["execution_status"] = "SKIPPED"
            print(json.dumps(result))
            return

        # verify with complete_set=True
        t0 = time.perf_counter()
        out = verify(tpn, L, H, complete_set=True)
        result["verify_complete_time_s"] = round(time.perf_counter() - t0, 4)
        result["verify_complete_verdict"] = out.get("result")
        certs = out.get("certificates", [])
        result["n_certificates"] = len(certs)

        if not certs:
            result["repair_status"] = "NO_CERTIFICATES"
            result["execution_status"] = "COMPLETED"
            print(json.dumps(result))
            return

        # repair
        def verifier_fn(t):
            return verify(t, L, H, complete_set=True)

        if task_constraint_name == "exact_critical_sequence_preservation":
            # Freeze the reference behavior from the initial (N0) complete
            # AMB certificate enumeration.  Hard preconditions are enforced
            # inside from_verification (AMB + COMPLETE_SET +
            # enumeration_complete=True + non-empty certificates); a
            # violation surfaces as execution_status=ERROR rather than a
            # silently unconstrained run.
            reference = ReferenceBehaviorSet.from_verification(
                out, tpn, H, model_id=model_id, L=L,
            )
            task_constraint = ExactCriticalSequencePreservation(reference)
            task_kwargs = {
                "task_constraint": task_constraint,
                "reference_model": tpn,
                "metadata": reference,
            }
        else:
            task_kwargs = {"task_constraint": AlwaysTrueTaskConstraint()}

        t0 = time.perf_counter()
        if backend == "exhaustive":
            repair_result = exhaustive_repair(
                tpn, certs, L, H,
                verifier_fn=verifier_fn,
                **task_kwargs,
            )
        else:
            repair_result = repair(
                tpn, certs, L, H,
                verifier_fn=verifier_fn,
                objective_variant=objective_variant,
                **task_kwargs,
            )
        result["repair_time_s"] = round(time.perf_counter() - t0, 4)
        result["repair_status"] = repair_result.status
        result["repair_iterations"] = repair_result.iterations
        result["modified_transitions"] = sorted(repair_result.modified_transitions)
        result["n_modified_transitions"] = len(repair_result.modified_transitions)
        result["solve_status"] = repair_result.solve_status
        result["candidates_evaluated"] = repair_result.candidates_evaluated
        result["scope_size"] = repair_result.scope_size
        result["scoped_transitions"] = sorted(repair_result.scoped_transitions)
        result["independent_final_verdict"] = repair_result.independent_final_verdict
        task_audit = repair_result.task_audit or {}
        result["n_rejected_by_task"] = task_audit.get("rejected_by_task", 0)
        result["task_failure_reason"] = repair_result.failure_reason
        result["task_audit"] = task_audit
        # Sensitivity instrumentation counters (explicit, namespaced).
        result["counters"] = repair_result.counters or {}
        result["execution_status"] = "COMPLETED"

    except Exception as e:
        result["error"] = str(e)[:300]
        result["execution_status"] = "ERROR"

    print(json.dumps(result))


if __name__ == "__main__":
    main()
