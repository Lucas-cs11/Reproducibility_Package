"""Tests for multi-repeat timing telemetry in _run_one_instance.py"""
import json
import os
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Use boundary family (fast, ~0.5s per run) to keep tests quick
_BASE_PARAMS = {
    "positive_cycle_count": 1,
    "include_zero_time_cycle": False,
    "n_machines": 1,
}


def _run_instance(family, model_id, params):
    result = subprocess.run(
        [sys.executable, str(PROJECT_ROOT / "drivers/_run_one_instance.py"),
         family, model_id, json.dumps(params)],
        capture_output=True, text=True, timeout=60,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout.strip())


def test_single_repeat_returns_timing_fields():
    params = {**_BASE_PARAMS, "_warmup": 0, "_repeats": 1}
    row = _run_instance("boundary", "test_model", params)
    assert row["n_repeats"] == 1
    assert row["n_warmup"] == 0
    assert row["runtime_total_median"] is not None
    assert row["runtime_total_iqr"] is not None


def test_multi_repeat_iqr_nonnegative():
    params = {**_BASE_PARAMS, "_warmup": 1, "_repeats": 3}
    row = _run_instance("boundary", "test_model", params)
    assert row["n_repeats"] == 3
    assert row["n_warmup"] == 1
    assert row["runtime_total_iqr"] >= 0
    assert row["runtime_scg_median"] is not None


def test_stage_telemetry_fields_present():
    params = {**_BASE_PARAMS, "_warmup": 0, "_repeats": 2}
    row = _run_instance("boundary", "test_model", params)
    for field in ["runtime_scg_median", "runtime_scg_iqr",
                  "runtime_sync_median", "runtime_sync_iqr",
                  "runtime_expansion_median", "runtime_expansion_iqr",
                  "runtime_lp_median", "runtime_lp_iqr"]:
        assert field in row, f"Missing field: {field}"
