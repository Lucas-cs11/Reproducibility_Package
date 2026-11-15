"""Package-external output policy tests for the formal reproduction drivers.

These tests address F2 of the remediation instruction:

* every formal entry point supports ``--output-root`` (with legacy aliases) and
  ``$REPRO_OUTPUT_ROOT``;
* the default output root is OUTSIDE the delivered package;
* paths are normalised before checking, so relative paths, ``..`` components and
  symbolic links that resolve inside the package are rejected with a non-zero
  exit code;
* a driver never writes inside the package;
* missing configuration / input / empty task lists / unwritable output roots
  produce a non-zero exit code.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

PACKAGE_ROOT = Path(__file__).resolve().parents[3]
CODE_ROOT = PACKAGE_ROOT / "code"
PYTHON = sys.executable
DRIVERS = PACKAGE_ROOT / "code" / "drivers"

sys.path.insert(0, str(CODE_ROOT))
from output_paths import (  # noqa: E402
    PACKAGE_ROOT as OP_PACKAGE_ROOT,
    UnsafeOutputPath,
    check_output_root,
    resolve_output_root,
)


def run_driver(script: Path, *args: str, cwd: Path | None = None, env: dict | None = None):
    run_env = dict(os.environ)
    run_env["PYTHONDONTWRITEBYTECODE"] = "1"
    run_env.pop("REPRO_OUTPUT_ROOT", None)
    if env:
        run_env.update(env)
    return subprocess.run(
        [PYTHON, str(script), *args],
        cwd=str(cwd or PACKAGE_ROOT),
        capture_output=True,
        text=True,
        timeout=180,
        env=run_env,
    )


# ---------------------------------------------------------------------------
# Unit-level policy tests
# ---------------------------------------------------------------------------

def test_default_output_root_is_outside_package():
    root = resolve_output_root(None, tool="unit_test_default")
    assert OP_PACKAGE_ROOT not in root.parents and root != OP_PACKAGE_ROOT
    assert "reproduction_output" in root.parts


def test_explicit_external_output_root_accepted():
    with tempfile.TemporaryDirectory() as td:
        root = resolve_output_root(Path(td) / "out", tool="unit_test")
        assert root == (Path(td) / "out").resolve()


def test_package_root_rejected():
    with pytest.raises(SystemExit):
        resolve_output_root(PACKAGE_ROOT, tool="unit_test")


def test_package_subdirectory_rejected():
    with pytest.raises(SystemExit):
        resolve_output_root(PACKAGE_ROOT / "reproduction_output", tool="unit_test")


def test_parent_traversal_into_package_rejected():
    # <package>/.. -> sibling; then back into the package via a child name.
    sneaky = PACKAGE_ROOT / ".." / PACKAGE_ROOT.name / "reproduction_output"
    with pytest.raises(SystemExit):
        resolve_output_root(sneaky, tool="unit_test")


def test_symlink_into_package_rejected(tmp_path):
    link = tmp_path / "sneaky_link"
    link.symlink_to(PACKAGE_ROOT, target_is_directory=True)
    with pytest.raises(SystemExit):
        resolve_output_root(link / "reproduction_output", tool="unit_test")


def test_check_output_root_raises_on_inside():
    with pytest.raises(UnsafeOutputPath):
        check_output_root(PACKAGE_ROOT / "code")


# ---------------------------------------------------------------------------
# CLI boundary tests (all eight required scenarios)
# ---------------------------------------------------------------------------

def test_driver_from_package_root_default_output():
    """1. Run from the package root with no output argument."""
    proc = run_driver(DRIVERS / "run_fullscale.py", "--enumerate", cwd=PACKAGE_ROOT)
    assert proc.returncode == 0, proc.stderr


def test_driver_from_outside_cwd_default_output():
    """2. Run from a directory outside the package with no output argument."""
    with tempfile.TemporaryDirectory() as td:
        proc = run_driver(DRIVERS / "run_fullscale.py", "--enumerate", cwd=Path(td))
        assert proc.returncode == 0, proc.stderr


def test_driver_explicit_external_output():
    """3./4. Explicit legal output root outside the package succeeds."""
    with tempfile.TemporaryDirectory() as td:
        proc = run_driver(
            DRIVERS / "run_fullscale.py", "--enumerate",
            "--output-root", str(Path(td) / "external_out"),
        )
        assert proc.returncode == 0, proc.stderr


def test_driver_explicit_in_package_output_rejected():
    """5. Explicit output path inside the package is refused."""
    proc = run_driver(
        DRIVERS / "run_fullscale.py", "--enumerate",
        "--output-root", str(PACKAGE_ROOT / "reproduction_output"),
    )
    assert proc.returncode != 0
    assert "refusing to write inside the delivered package" in proc.stderr


def test_driver_dotdot_into_package_rejected():
    """6. A ``..`` path that normalises inside the package is refused."""
    sneaky = PACKAGE_ROOT / ".." / PACKAGE_ROOT.name / "results"
    proc = run_driver(
        DRIVERS / "run_fullscale.py", "--enumerate", "--output-root", str(sneaky)
    )
    assert proc.returncode != 0
    assert "refusing to write inside the delivered package" in proc.stderr


def test_driver_symlink_into_package_rejected(tmp_path):
    """7. A symbolic link pointing inside the package is refused."""
    link = tmp_path / "pkg_link"
    link.symlink_to(PACKAGE_ROOT, target_is_directory=True)
    proc = run_driver(
        DRIVERS / "run_fullscale.py", "--enumerate",
        "--output-root", str(link / "reproduction_output"),
    )
    assert proc.returncode != 0
    assert "refusing to write inside the delivered package" in proc.stderr


def test_driver_read_only_in_package_directory_rejected():
    """8. A read-only in-package directory is still refused before any write."""
    ro = PACKAGE_ROOT / "reproduction_output"
    if ro.exists():  # never create inside the package for the test
        pytest.skip("package already contains reproduction_output; refusing to use it")
    proc = run_driver(
        DRIVERS / "run_fullscale.py", "--enumerate", "--output-root", str(ro)
    )
    assert proc.returncode != 0
    assert "refusing to write inside the delivered package" in proc.stderr


# ---------------------------------------------------------------------------
# Environment-variable interface and legacy aliases
# ---------------------------------------------------------------------------

def test_env_var_output_root():
    with tempfile.TemporaryDirectory() as td:
        proc = run_driver(
            DRIVERS / "run_fullscale.py", "--enumerate",
            env={"REPRO_OUTPUT_ROOT": str(Path(td) / "env_out")},
        )
        assert proc.returncode == 0, proc.stderr


def test_legacy_output_dir_alias():
    with tempfile.TemporaryDirectory() as td:
        proc = run_driver(
            DRIVERS / "run_fullscale.py", "--enumerate",
            "--output-dir", str(Path(td) / "legacy_out"),
        )
        assert proc.returncode == 0, proc.stderr


# ---------------------------------------------------------------------------
# Actual writes land outside the package
# ---------------------------------------------------------------------------

def test_real_write_lands_outside_package():
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "numerical_out"
        before = sorted(p for p in PACKAGE_ROOT.rglob("*") if p.is_file())
        proc = run_driver(
            CODE_ROOT / "numerical_validation" / "run_exact_validation.py",
            "--limit", "1", "--output-root", str(out),
        )
        assert proc.returncode == 0, proc.stderr
        result_file = out / "exact_validation_results.json"
        assert result_file.is_file()
        after = sorted(p for p in PACKAGE_ROOT.rglob("*") if p.is_file())
        assert before == after, "driver wrote inside the delivered package"


# ---------------------------------------------------------------------------
# Non-zero exit on error conditions (3.5)
# ---------------------------------------------------------------------------

def test_missing_protocol_nonzero_exit():
    proc = run_driver(
        DRIVERS / "run_fullscale.py", "--enumerate",
        "--protocol", str(PACKAGE_ROOT / "does_not_exist.yaml"),
    )
    assert proc.returncode != 0


def test_empty_task_enumeration_nonzero_exit(tmp_path):
    cfg = tmp_path / "empty_protocol.yaml"
    cfg.write_text(
        "protocol_version: 3\n"
        "param_slice: 0\n"
        "concurrency_cap: 8\n"
        "repetition:\n  simulation_seeds: 1\n"
        "methods: [mscg_lp_complete]\n"
        "benchmark_families:\n  rmt_fms:\n"
        "    machine_counts: [2]\n"
        "    part_type_counts: [1]\n"
        "    operations_per_part: [2]\n"
        "    wip_bounds: [1]\n"
        "    unobservable_ratios: [0.5]\n"
        "    fault_locations: [1]\n"
        "    interval_width_factors: [0.5]\n"
        "    adjustable_ratios: [0.1]\n",
        encoding="utf-8",
    )
    proc = run_driver(
        DRIVERS / "run_fullscale.py", "--enumerate",
        "--protocol", str(cfg), "--output-root", str(tmp_path / "out"),
    )
    assert proc.returncode != 0
    assert "zero instances" in (proc.stdout + proc.stderr)


def test_missing_population_nonzero_exit(tmp_path):
    proc = run_driver(
        CODE_ROOT / "interval_adjustment" / "run_full_adjustment.py",
        "--dry-run", "--population", str(tmp_path / "missing.csv.gz"),
        "--output-root", str(tmp_path / "out"),
    )
    assert proc.returncode != 0
    assert "population file not found" in (proc.stdout + proc.stderr)


def test_unwritable_external_output_nonzero_exit(tmp_path):
    out = tmp_path / "readonly"
    out.mkdir()
    out.chmod(0o500)
    try:
        proc = run_driver(
            CODE_ROOT / "numerical_validation" / "run_exact_validation.py",
            "--limit", "1", "--output-root", str(out),
        )
        assert proc.returncode != 0
    finally:
        out.chmod(0o700)


def test_missing_scalability_task_dir_nonzero_exit(tmp_path):
    proc = run_driver(
        CODE_ROOT / "scalability" / "runner" / "run_shard.py",
        "000", "--output-root", str(tmp_path / "scal_out"),
        env={"TASKS_DIR": str(tmp_path / "no_such_tasks")},
    )
    assert proc.returncode != 0
    assert "task directory not found" in (proc.stdout + proc.stderr)
