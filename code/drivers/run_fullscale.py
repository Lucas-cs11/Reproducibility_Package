"""
Full-scale stratified experiment runner.

Takes the first N values from each parameter list in the protocol YAML
(param_slice=3 by default), forming a Cartesian product filtered by
concurrency cap. Runs main + 3 baselines on every instance in parallel.

Features:
  - Incremental checkpoint saving (every checkpoint_interval tasks)
  - Resume mode: skip already-completed (model_id, method) pairs
  - Per-method CSVs + combined JSON/CSV output

Usage (from the package root; outputs are written OUTSIDE the package):
    python3 code/drivers/run_fullscale.py --enumerate
    python3 code/drivers/run_fullscale.py --protocol code/configs/fullscale_protocol_proposed.yaml
    python3 code/drivers/run_fullscale.py --dry-run --output-root /outside/dir
    python3 code/drivers/run_fullscale.py --resume
    python3 code/drivers/run_fullscale.py --workers N
"""
from __future__ import annotations


import argparse
import csv
import itertools
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from multiprocessing import cpu_count
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

sys.dont_write_bytecode = True

PROJECT_ROOT = Path(__file__).resolve().parents[1]   # <package>/code
PACKAGE_ROOT = PROJECT_ROOT.parent                    # <package>
sys.path.insert(0, str(PROJECT_ROOT))
from output_paths import resolve_output_root, prepare_output_root, add_output_root_argument

try:
    import yaml
except ImportError:
    raise SystemExit("PyYAML required: pip install pyyaml")

from src.benchmarks.rmt_fms_generator import generate_rmt_fms
from src.model.validation import validate_model

HELPER = str(Path(__file__).resolve().parent / "_run_one_instance.py")
DEFAULT_PROTOCOL = PROJECT_ROOT / "configs" / "fullscale_protocol_corrected.yaml"
# Default output root is a SIBLING of the delivered package (never inside it).
# It can be overridden with --output-root/--output-dir or $REPRO_OUTPUT_ROOT.
OUTPUT_DIR = PACKAGE_ROOT.parent / "reproduction_output" / "fullscale"


# ---------------------------------------------------------------------------
# Protocol loading
# ---------------------------------------------------------------------------

def load_protocol(path: Path) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


# ---------------------------------------------------------------------------
# Instance generation: first N values from each parameter list
# ---------------------------------------------------------------------------

def _build_stratified_instances(cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Build Cartesian product taking first param_slice values per parameter."""
    n_slice = cfg.get("param_slice", 3)
    n_seeds = cfg["repetition"]["simulation_seeds"]
    cap = cfg.get("concurrency_cap", 8)
    rmt = cfg["benchmark_families"]["rmt_fms"]

    grid = {
        "n_machines":           rmt["machine_counts"][:n_slice],
        "n_parts":              rmt["part_type_counts"][:n_slice],
        "ops_per_part":         rmt["operations_per_part"][:n_slice],
        "wip_bound":            rmt["wip_bounds"][:n_slice],
        "unobservable_ratio":   rmt["unobservable_ratios"][:n_slice],
        "fault_locations":      rmt["fault_locations"][:n_slice],
        "interval_width_factor": rmt["interval_width_factors"][:n_slice],
        "adjustable_ratio":     rmt["adjustable_ratios"][:n_slice],
        "seed":                 list(range(n_seeds)),
    }

    keys = list(grid.keys())
    instances: List[Dict[str, Any]] = []

    for combo in itertools.product(*grid.values()):
        params = dict(zip(keys, combo))
        conc = params["n_parts"] * params["ops_per_part"] * params["wip_bound"]
        if conc > cap:
            continue
        model_id = (
            f"fs_m{params['n_machines']}_j{params['n_parts']}"
            f"_k{params['ops_per_part']}_w{params['wip_bound']}"
            f"_ur{int(params['unobservable_ratio'] * 100)}"
            f"_fl{params['fault_locations']}"
            f"_wf{int(params['interval_width_factor'] * 10)}"
            f"_ar{int(params['adjustable_ratio'] * 100)}"
            f"_s{params['seed']}"
        )
        instances.append({"family": "rmt_fms", "model_id": model_id, "params": params})

    return instances


# ---------------------------------------------------------------------------
# Static metadata
# ---------------------------------------------------------------------------

def _compute_static_metadata(family: str, params: Dict[str, Any]) -> Dict[str, Any]:
    try:
        if family == "rmt_fms":
            tpn, L, H = generate_rmt_fms(**params)
        else:
            return {"n_places": None, "n_transitions": None, "L": None, "H": None}
        return {"n_places": len(tpn.places), "n_transitions": len(tpn.transitions), "L": L, "H": H}
    except Exception:
        return {"n_places": None, "n_transitions": None, "L": None, "H": None}


# ---------------------------------------------------------------------------
# Base result row
# ---------------------------------------------------------------------------

def _base_row(protocol_version: int, instance: Dict[str, Any], method: str) -> Dict[str, Any]:
    return {
        "protocol_version": protocol_version,
        "model_id": instance["model_id"],
        "family": instance["family"],
        "method": method,
        **instance["params"],
        "n_places": None, "n_transitions": None, "L": None, "H": None,
        "verdict": None,
        "execution_status": None,
        "inconclusive_reason": None,
        "certificate_mode": None,
        "enumeration_complete": None,
        "scg_classes": None, "scg_edges": None,
        "sync_states": None,
        "candidate_words": None, "candidate_words_processed": None,
        "lp_calls": None, "terminal_pairs": None,
        "runtime_scg": None, "runtime_sync": None,
        "runtime_expansion": None, "runtime_lp": None,
        "runtime_total": None,
        "runtime_total_median": None, "runtime_total_iqr": None,
        "runtime_scg_median": None, "runtime_scg_iqr": None,
        "runtime_sync_median": None, "runtime_sync_iqr": None,
        "runtime_expansion_median": None, "runtime_expansion_iqr": None,
        "runtime_lp_median": None, "runtime_lp_iqr": None,
        "n_repeats": None, "n_warmup": None,
        "peak_memory_mb": None,
        "solver_info": None,
        "model_hash": None,
        "error": None,
    }


# ---------------------------------------------------------------------------
# Dry-run
# ---------------------------------------------------------------------------

def _dry_run_instance(instance: Dict[str, Any], protocol_version: int, method: str) -> Dict[str, Any]:
    row = _base_row(protocol_version, instance, method)
    try:
        tpn, L, H = generate_rmt_fms(**instance["params"])
        errors = validate_model(tpn)
        if errors:
            row["error"] = "VALIDATION: " + "; ".join(errors)
            row["verdict"] = "INC"
            row["execution_status"] = "ERROR"
        else:
            row["execution_status"] = "COMPLETED"
            row["verdict"] = "VALIDATION_ONLY_NOT_A_RESULT"
            row["n_places"] = len(tpn.places)
            row["n_transitions"] = len(tpn.transitions)
            row["L"] = L
            row["H"] = H
    except Exception as e:
        row["verdict"] = "INC"
        row["execution_status"] = "ERROR"
        row["error"] = str(e)
    return row


# ---------------------------------------------------------------------------
# Subprocess runner
# ---------------------------------------------------------------------------

def _run_instance_subprocess(
    instance: Dict[str, Any],
    protocol_version: int,
    timeout_seconds: int,
    static_meta: Dict[str, Any],
    warmup: int,
    repeats: int,
    method: str,
) -> Dict[str, Any]:
    params = dict(instance["params"])
    row = _base_row(protocol_version, instance, method)
    row.update(static_meta)

    params["_warmup"] = warmup
    params["_repeats"] = repeats
    params["method"] = method

    t_start = time.perf_counter()
    try:
        sub_env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1",
                          OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1",
                          MKL_NUM_THREADS="1")
        proc = subprocess.run(
            [sys.executable, HELPER, instance["family"], instance["model_id"], json.dumps(params)],
            capture_output=True, text=True, timeout=timeout_seconds,
            env=sub_env,
        )
        elapsed = time.perf_counter() - t_start

        if proc.returncode != 0:
            row["execution_status"] = "ERROR"
            row["verdict"] = "INC"
            row["inconclusive_reason"] = "INTERNAL_ERROR"
            row["runtime_total"] = round(elapsed, 4)
            row["error"] = (proc.stderr or "subprocess failed")[:300]
            return row

        sub = json.loads(proc.stdout.strip())

        verdict = sub.get("verdict") or sub.get("result")
        if verdict in ("VER", "AMB", "INC"):
            row["verdict"] = verdict
            row["execution_status"] = "COMPLETED"
        elif verdict == "ERROR":
            row["verdict"] = "INC"
            row["execution_status"] = "ERROR"
            row["inconclusive_reason"] = "INTERNAL_ERROR"
        else:
            row["verdict"] = verdict
            row["execution_status"] = "COMPLETED"

        row["method"] = sub.get("method", method)
        if sub.get("inconclusive_reason") is not None:
            row["inconclusive_reason"] = sub["inconclusive_reason"]

        for field in ("n_places", "n_transitions", "L", "H"):
            if sub.get(field) is not None:
                row[field] = sub[field]

        for field in ("scg_classes", "scg_edges", "sync_states", "candidate_words",
                      "candidate_words_processed", "lp_calls", "terminal_pairs",
                      "certificate_mode", "enumeration_complete", "model_hash",
                      "solver_info", "peak_memory_mb", "error", "n_repeats", "n_warmup"):
            row[field] = sub.get(field)

        for field in ("runtime_scg", "runtime_sync", "runtime_expansion", "runtime_lp",
                      "runtime_total", "runtime_total_median", "runtime_total_iqr",
                      "runtime_scg_median", "runtime_scg_iqr", "runtime_sync_median",
                      "runtime_sync_iqr", "runtime_expansion_median", "runtime_expansion_iqr",
                      "runtime_lp_median", "runtime_lp_iqr"):
            row[field] = sub.get(field)

        if sub.get("runtime_total_median") is not None:
            row["runtime_total"] = sub["runtime_total_median"]

    except subprocess.TimeoutExpired:
        elapsed = time.perf_counter() - t_start
        row["verdict"] = "INC"
        row["execution_status"] = "TIMEOUT"
        row["inconclusive_reason"] = "TIMEOUT"
        row["runtime_total"] = round(elapsed, 4)
    except Exception as e:
        elapsed = time.perf_counter() - t_start
        row["verdict"] = "INC"
        row["execution_status"] = "ERROR"
        row["inconclusive_reason"] = "INTERNAL_ERROR"
        row["runtime_total"] = round(elapsed, 4)
        row["error"] = str(e)

    return row


# ---------------------------------------------------------------------------
# Task wrapper (must be top-level for multiprocessing)
# ---------------------------------------------------------------------------

def _run_task(task_args: Tuple, protocol_version: int, timeout_seconds: int,
              warmup: int, repeats: int) -> Dict[str, Any]:
    instance, method = task_args
    static_meta = _compute_static_metadata(instance["family"], instance["params"])
    return _run_instance_subprocess(
        instance, protocol_version, timeout_seconds, static_meta, warmup, repeats, method
    )


# ---------------------------------------------------------------------------
# Checkpoint save
# ---------------------------------------------------------------------------

def _save_checkpoint(results: List[Dict], output_dir: Path, methods: List[str]) -> None:
    """Write results to disk (called periodically for incremental save)."""
    output_dir.mkdir(parents=True, exist_ok=True)

    json_path = output_dir / "fullscale_results.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, default=str)

    if not results:
        return

    all_keys: List[str] = []
    seen_keys: set = set()
    for row in results:
        for k in row:
            if k not in seen_keys:
                all_keys.append(k)
                seen_keys.add(k)

    all_csv = output_dir / "fullscale_results_all.csv"
    with open(all_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=all_keys, extrasaction="ignore")
        writer.writeheader()
        for row in results:
            writer.writerow(row)

    for method in methods:
        method_rows = [r for r in results if r.get("method") == method]
        if not method_rows:
            continue
        method_csv = output_dir / f"fullscale_results_{method}.csv"
        with open(method_csv, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=all_keys, extrasaction="ignore")
            writer.writeheader()
            for row in method_rows:
                writer.writerow(row)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Full-scale stratified experiment runner")
    parser.add_argument("--dry-run", action="store_true", help="Validate models only (output marked as validation, not results)")
    parser.add_argument("--enumerate", action="store_true", help="Count tasks and exit without computing")
    parser.add_argument("--protocol", type=Path, default=DEFAULT_PROTOCOL)
    parser.add_argument("--workers", type=int, default=None,
                        help="Parallel workers (default: cpu_count - 1)")
    parser.add_argument("--resume", action="store_true",
                        help="Skip already-completed (model_id, method) pairs")
    add_output_root_argument(parser, legacy=("--output-dir",))
    args = parser.parse_args()

    dry_run: bool = args.dry_run
    resume: bool = args.resume
    # Enforce the package-external output policy before doing any work.  Task
    # enumeration / dry-run validate the policy but do not create directories.
    output_dir: Path = resolve_output_root(
        args.output_root, default_subdir="reproduction_output", tool="fullscale"
    )
    if not getattr(args, "enumerate", False):
        # Dry-run also writes its validation rows, so it must have a writable root.
        output_dir = prepare_output_root(output_dir)

    protocol_path = args.protocol
    if not protocol_path.is_absolute():
        protocol_path = Path(os.getcwd()) / protocol_path
    if not protocol_path.exists():
        raise SystemExit(f"Protocol file not found: {protocol_path}")

    if getattr(args, 'enumerate', False):
        cfg_enum = load_protocol(protocol_path)
        instances_enum = _build_stratified_instances(cfg_enum)
        methods_list = cfg_enum.get("methods", ["main"])
        if not instances_enum:
            print("EXIT 1: task enumeration produced zero instances — check protocol "
                  "parameters", file=sys.stderr)
            raise SystemExit(1)
        print(json.dumps({"total_tasks": len(instances_enum) * len(methods_list),
                          "instances": len(instances_enum), "methods": methods_list,
                          "protocol": str(protocol_path)}))
        return

    cfg = load_protocol(protocol_path)
    protocol_version: int = cfg.get("protocol_version", 3)
    timeout_seconds: int = cfg.get("limits", {}).get("timeout_seconds", 60)
    rep = cfg.get("repetition", {})
    warmup: int = rep.get("deterministic_warmup", 0)
    repeats: int = rep.get("deterministic_repeats", 3)
    methods: List[str] = cfg.get("methods", ["main"])
    checkpoint_interval: int = cfg.get("checkpoint_interval", 500)
    n_workers = args.workers or max(1, cpu_count() - 1)

    # Build instances
    instances = _build_stratified_instances(cfg)
    if not instances:
        raise SystemExit("EXIT 1: task enumeration produced zero instances — check protocol parameters")
    if not Path(HELPER).is_file():
        raise SystemExit(f"EXIT 2: per-instance runner not found: {HELPER}")

    # Load existing results for resume
    results: List[Dict[str, Any]] = []
    completed_keys: Set[Tuple[str, str]] = set()
    if resume:
        existing_json = output_dir / "fullscale_results.json"
        if existing_json.exists():
            with open(existing_json, encoding="utf-8") as f:
                results = json.load(f)
            for r in results:
                if r.get("execution_status") in ("COMPLETED", "TIMEOUT"):
                    completed_keys.add((r.get("model_id"), r.get("method")))
            print(f"Resume: loaded {len(results)} existing rows, "
                  f"{len(completed_keys)} already completed.")

    # Build task list
    tasks = [
        (instance, method)
        for instance in instances
        for method in methods
        if (instance["model_id"], method) not in completed_keys
    ]

    total_all = len(instances) * len(methods)
    total = len(tasks)
    n_slice = cfg.get("param_slice", 3)

    print(f"Full-scale stratified experiment (first {n_slice} values × {rep.get('simulation_seeds',15)} seeds)")
    print(f"  Instances:      {len(instances):,}")
    print(f"  Methods:      {len(methods)}  {methods}")
    print(f"  Total tasks:      {total:,}  (all={total_all:,}, skipped={total_all-total:,})")
    print(f"  Workers:     {n_workers}")
    print(f"  Warmup/Reps: {warmup}/{repeats}")
    print(f"  Timeout:     {timeout_seconds}s/task")
    print(f"  Checkpoint:  every {checkpoint_interval} tasks")
    print(f"  Dry run:     {dry_run}  Resume: {resume}")
    print("-" * 60)

    completed_count = 0
    t_run_start = time.perf_counter()
    last_checkpoint = 0

    if dry_run:
        for instance, method in tasks:
            row = _dry_run_instance(instance, protocol_version, method)
            results.append(row)
            completed_count += 1
            if completed_count % 1000 == 0 or completed_count == total:
                ok = sum(1 for r in results if r.get("verdict") == "VALIDATION_ONLY_NOT_A_RESULT")
                err = sum(1 for r in results if r.get("execution_status") == "ERROR")
                print(f"  [{completed_count:6d}/{total:,}] VALIDATION={ok} ERROR={err}")
    else:
        with ProcessPoolExecutor(max_workers=n_workers) as executor:
            future_to_task = {
                executor.submit(_run_task, task, protocol_version, timeout_seconds, warmup, repeats): task
                for task in tasks
            }

            for future in as_completed(future_to_task):
                instance, method = future_to_task[future]
                try:
                    row = future.result()
                except Exception as e:
                    row = _base_row(protocol_version, instance, method)
                    row["execution_status"] = "ERROR"
                    row["verdict"] = "INC"
                    row["error"] = str(e)

                results.append(row)
                completed_count += 1

                # Progress line every 20 tasks
                if completed_count % 20 == 0 or completed_count == total:
                    elapsed = time.perf_counter() - t_run_start
                    eta = (elapsed / completed_count) * (total - completed_count)
                    rt = row.get("runtime_total")
                    rt_str = f"t={rt:.3f}s" if rt is not None else ""
                    print(
                        f"  [{completed_count:6d}/{total:,}] "
                        f"{instance['model_id'][:38]} [{method}] "
                        f"{row.get('execution_status','?')} {rt_str}  "
                        f"ETA:{eta:.0f}s"
                    )

                # Incremental checkpoint
                if completed_count - last_checkpoint >= checkpoint_interval:
                    _save_checkpoint(results, output_dir, methods)
                    last_checkpoint = completed_count
                    elapsed = time.perf_counter() - t_run_start
                    print(f"  >>> Checkpoint saved ({completed_count:,}/{total:,} tasks, "
                          f"{elapsed:.0f}s elapsed) <<<")

    # Final save
    _save_checkpoint(results, output_dir, methods)

    # ---------------------------------------------------------------------------
    # Summary
    # ---------------------------------------------------------------------------
    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)

    if dry_run:
        ok = sum(1 for r in results if r.get("verdict") == "VALIDATION_ONLY_NOT_A_RESULT")
        err = sum(1 for r in results if r.get("execution_status") == "ERROR")
        print(f"Total: {len(results):,}  DRY_OK: {ok:,}  ERROR: {err}")
    else:
        for method in methods:
            m_rows = [r for r in results if r.get("method") == method]
            statuses: Dict[str, int] = {}
            verdicts: Dict[str, int] = {}
            for r in m_rows:
                s = r.get("execution_status") or "?"
                statuses[s] = statuses.get(s, 0) + 1
                if s == "COMPLETED":
                    v = r.get("verdict") or "?"
                    verdicts[v] = verdicts.get(v, 0) + 1
            rts = sorted(r["runtime_total"] for r in m_rows
                         if r.get("runtime_total") is not None
                         and r.get("execution_status") == "COMPLETED")
            rt_str = ""
            if rts:
                n = len(rts)
                rt_str = (f"  median={rts[n//2]:.3f}s"
                          f"  mean={sum(rts)/n:.3f}s"
                          f"  max={rts[-1]:.3f}s")
            print(f"\n  [{method}]  n={len(m_rows):,}")
            print(f"    Status:   {statuses}")
            print(f"    Verdicts: {verdicts}")
            print(f"    Runtime:{rt_str}")

        elapsed = time.perf_counter() - t_run_start
        print(f"\n  Wall time: {elapsed:.1f}s ({elapsed/60:.1f} min)")

        # Output file locations
        print(f"\n  Results saved to: {output_dir}/")
        print(f"    fullscale_results.json")
        print(f"    fullscale_results_all.csv")
        for m in methods:
            print(f"    fullscale_results_{m}.csv")

    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
