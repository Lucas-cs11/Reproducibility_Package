"""
Helper script: run a single pilot instance and print JSON result to stdout.
Called by run_pilot.py via subprocess with a timeout.

Usage:
    python3 code/drivers/_run_one_instance.py <family> <model_id> <params_json>
"""
from __future__ import annotations

import hashlib
import json as _json
import json
import platform
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from src.benchmarks.rmt_fms_generator import generate_rmt_fms
from src.benchmarks.boundary_generator import generate_boundary
from src.model.validation import validate_model
from src.verifier import verify
from src.baselines.no_sync import verify_no_sync
from src.baselines.no_envelope import verify_no_envelope
from src.baselines.mscg_lp_complete import verify_mscg_lp_complete

_METHOD_FNS = {
    "main": verify,
    "no_sync": verify_no_sync,
    "no_envelope": verify_no_envelope,
        "mscg_lp_complete": verify_mscg_lp_complete,
}


def _model_hash(tpn) -> str:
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
    return hashlib.sha256(_json.dumps(data, sort_keys=True).encode()).hexdigest()[:16]


def _peak_memory_mb() -> "float | None":
    try:
        import resource
        peak_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        if platform.system() == "Linux":
            return peak_kb / 1024
        else:
            # macOS: ru_maxrss is in bytes
            return peak_kb / (1024 * 1024)
    except Exception:
        return None


def _solver_info() -> str:
    solver_info = "scipy_highs"
    try:
        import scipy
        solver_info = f"scipy_highs/{scipy.__version__}"
    except Exception:
        pass
    return solver_info


def _median_iqr(values):
    if not values:
        return None, None
    if len(values) == 1:
        return values[0], 0.0
    import statistics
    med = statistics.median(values)
    sorted_v = sorted(values)

    def percentile(data, p):
        idx = p / 100 * (len(data) - 1)
        lo = int(idx)
        hi = min(lo + 1, len(data) - 1)
        frac = idx - lo
        return data[lo] + frac * (data[hi] - data[lo])

    q1 = percentile(sorted_v, 25)
    q3 = percentile(sorted_v, 75)
    return med, q3 - q1


def main():
    family = sys.argv[1]
    model_id = sys.argv[2]
    params = json.loads(sys.argv[3])

    warmup = params.pop("_warmup", 0)
    repeats = params.pop("_repeats", 1)
    method = params.pop("method", "main")
    if method not in _METHOD_FNS:
        raise ValueError(f"Unknown method: {method!r}. Choose from {sorted(_METHOD_FNS)}")
    verify_fn = _METHOD_FNS[method]

    result_row = {
        # Identification
        "model_id": model_id,
        "family": family,
        "method": method,
        # Model params (expanded)
        **params,
        # Static metadata
        "n_places": None,
        "n_transitions": None,
        "L": None,
        "H": None,
        "model_hash": None,
        # Execution status
        "verdict": None,
        "execution_status": "ERROR",
        "inconclusive_reason": None,
        "certificate_mode": None,
        "enumeration_complete": None,
        # Verification stats
        "scg_classes": None,
        "scg_edges": None,
        "sync_states": None,
        "candidate_words": None,
        "candidate_words_processed": None,
        "lp_calls": None,
        "terminal_pairs": None,
        # Stage runtimes
        "runtime_scg": None,
        "runtime_sync": None,
        "runtime_expansion": None,
        "runtime_lp": None,
        "runtime_total": None,
        # Timing statistics
        "runtime_total_median": None,
        "runtime_total_iqr": None,
        "runtime_scg_median": None,
        "runtime_scg_iqr": None,
        "runtime_sync_median": None,
        "runtime_sync_iqr": None,
        "runtime_expansion_median": None,
        "runtime_expansion_iqr": None,
        "runtime_lp_median": None,
        "runtime_lp_iqr": None,
        "n_repeats": None,
        "n_warmup": None,
        # Resources
        "peak_memory_mb": None,
        # Environment
        "solver_info": _solver_info(),
        # Error
        "error": None,
        # Legacy field (backward compat)
        "result": None,
    }

    try:
        if family == "rmt_fms":
            tpn, L, H = generate_rmt_fms(**params)
        elif family == "boundary":
            tpn, L, H = generate_boundary(**params)
        else:
            raise ValueError(f"Unknown family: {family}")

        errors = validate_model(tpn)
        if errors:
            result_row["error"] = "VALIDATION: " + "; ".join(errors)
            result_row["verdict"] = "INC"
            result_row["result"] = "INC"
            result_row["execution_status"] = "ERROR"
            result_row["inconclusive_reason"] = "VALIDATION_ERROR"
            result_row["peak_memory_mb"] = _peak_memory_mb()
            print(json.dumps(result_row))
            return

        result_row["n_places"] = len(tpn.places)
        result_row["n_transitions"] = len(tpn.transitions)
        result_row["L"] = L
        result_row["H"] = H
        result_row["model_hash"] = _model_hash(tpn)

        total_runs = warmup + repeats
        all_results = []
        for _ in range(total_runs):
            t0 = time.perf_counter()
            out = verify_fn(tpn, L, H)
            elapsed = time.perf_counter() - t0
            all_results.append((out, elapsed))

        # Discard warmup runs
        repeat_results = all_results[warmup:]
        last_out, last_elapsed = repeat_results[-1]

        # Collect timing arrays
        def _get_timing(results, key, fallback_elapsed=None):
            vals = []
            for out_i, elapsed_i in results:
                v = out_i.get("stats", {}).get(key)
                if v is not None:
                    vals.append(v)
                elif fallback_elapsed is not None:
                    vals.append(round(elapsed_i, 4))
            return vals if vals else None

        total_vals = _get_timing(repeat_results, "runtime_total", fallback_elapsed=True)
        scg_vals = _get_timing(repeat_results, "runtime_scg")
        sync_vals = _get_timing(repeat_results, "runtime_sync")
        expansion_vals = _get_timing(repeat_results, "runtime_expansion")
        lp_vals = _get_timing(repeat_results, "runtime_lp")

        # Compute median/IQR
        total_med, total_iqr = _median_iqr(total_vals) if total_vals else (None, None)
        scg_med, scg_iqr = _median_iqr(scg_vals) if scg_vals else (None, None)
        sync_med, sync_iqr = _median_iqr(sync_vals) if sync_vals else (None, None)
        exp_med, exp_iqr = _median_iqr(expansion_vals) if expansion_vals else (None, None)
        lp_med, lp_iqr = _median_iqr(lp_vals) if lp_vals else (None, None)

        stats = last_out.get("stats", {})
        verdict = last_out.get("result")
        result_row["verdict"] = verdict
        result_row["result"] = verdict  # backward compat
        result_row["execution_status"] = "COMPLETED"
        result_row["inconclusive_reason"] = last_out.get("inconclusive_reason")
        result_row["certificate_mode"] = last_out.get("certificate_mode")
        result_row["enumeration_complete"] = last_out.get("enumeration_complete")

        result_row["scg_classes"] = stats.get("scg_classes")
        result_row["scg_edges"] = stats.get("scg_edges")
        result_row["sync_states"] = stats.get("sync_states")
        result_row["candidate_words"] = stats.get("candidate_words")
        result_row["candidate_words_processed"] = stats.get("candidate_words_processed")
        result_row["lp_calls"] = stats.get("lp_calls")
        result_row["terminal_pairs"] = stats.get("terminal_pairs")

        result_row["runtime_scg"] = stats.get("runtime_scg")
        result_row["runtime_sync"] = stats.get("runtime_sync")
        result_row["runtime_expansion"] = stats.get("runtime_expansion")
        result_row["runtime_lp"] = stats.get("runtime_lp")
        result_row["runtime_total"] = total_med if total_med is not None else stats.get("runtime_total", round(last_elapsed, 4))

        result_row["runtime_total_median"] = total_med
        result_row["runtime_total_iqr"] = total_iqr
        result_row["runtime_scg_median"] = scg_med
        result_row["runtime_scg_iqr"] = scg_iqr
        result_row["runtime_sync_median"] = sync_med
        result_row["runtime_sync_iqr"] = sync_iqr
        result_row["runtime_expansion_median"] = exp_med
        result_row["runtime_expansion_iqr"] = exp_iqr
        result_row["runtime_lp_median"] = lp_med
        result_row["runtime_lp_iqr"] = lp_iqr
        result_row["n_repeats"] = repeats
        result_row["n_warmup"] = warmup

    except Exception as e:
        result_row["verdict"] = "INC"
        result_row["result"] = "ERROR"
        result_row["execution_status"] = "ERROR"
        result_row["inconclusive_reason"] = "INTERNAL_ERROR"
        result_row["error"] = str(e)

    result_row["peak_memory_mb"] = _peak_memory_mb()
    print(json.dumps(result_row))


if __name__ == "__main__":
    main()
