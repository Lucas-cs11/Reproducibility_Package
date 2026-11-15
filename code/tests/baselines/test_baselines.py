"""
Smoke tests for the three baseline methods.

Tests:
1. All three baselines can be imported.
2. M04 (VER model): all three return a valid result string.
3. M13 (AMB model with repair): all three find AMB or INC (no crash).
4. NoEnvelope finds at least as many certificates as the main method
   (since it skips the enclosure pruning guard).
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from src.model.parser import parse_model
from src.verifier import verify
from src.baselines.no_sync import verify_no_sync
from src.baselines.no_envelope import verify_no_envelope
from src.baselines.mscg_lp_complete import verify_mscg_lp_complete

MICRO_DIR = PROJECT_ROOT / "benchmarks" / "micro"

VALID_RESULTS = {"VER", "AMB", "INC"}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _load(model_id: str):
    path = MICRO_DIR / model_id / "model.yaml"
    return parse_model(str(path))


# ---------------------------------------------------------------------------
# Test 1: imports (just importing them above is the test; add explicit check)
# ---------------------------------------------------------------------------

def test_imports():
    from src.baselines import no_sync, no_envelope, mscg_lp_complete  # noqa: F401
    assert hasattr(no_sync, "verify_no_sync")
    assert hasattr(no_envelope, "verify_no_envelope")
    assert hasattr(mscg_lp_complete, "verify_mscg_lp_complete")


# ---------------------------------------------------------------------------
# Test 2: M04 (VER model) — all three return a valid result string
# ---------------------------------------------------------------------------

def test_no_sync_ver_model():
    tpn, L, H = _load("M04")
    out = verify_no_sync(tpn, L, H)
    assert out["result"] in VALID_RESULTS


def test_no_envelope_ver_model():
    tpn, L, H = _load("M04")
    out = verify_no_envelope(tpn, L, H)
    assert out["result"] in VALID_RESULTS


def test_mscg_lp_ver_model():
    tpn, L, H = _load("M04")
    out = verify_mscg_lp_complete(tpn, L, H)
    assert out["result"] in VALID_RESULTS


# ---------------------------------------------------------------------------
# Test 3: M13 (AMB model) — all three return AMB or INC (not VER, no crash)
# ---------------------------------------------------------------------------

def test_no_sync_amb_model():
    tpn, L, H = _load("M13")
    out = verify_no_sync(tpn, L, H)
    assert out["result"] in VALID_RESULTS
    # M13 is AMB; baselines should not claim VER
    assert out["result"] in {"AMB", "INC"}


def test_no_envelope_amb_model():
    tpn, L, H = _load("M13")
    out = verify_no_envelope(tpn, L, H)
    assert out["result"] in VALID_RESULTS
    assert out["result"] in {"AMB", "INC"}


def test_mscg_lp_amb_model():
    tpn, L, H = _load("M13")
    out = verify_mscg_lp_complete(tpn, L, H)
    assert out["result"] in VALID_RESULTS
    assert out["result"] in {"AMB", "INC"}


# ---------------------------------------------------------------------------
# Test 4: NoEnvelope finds >= certificates as main method (complete_set mode)
# ---------------------------------------------------------------------------

def test_no_envelope_at_least_as_many_certs_as_main():
    tpn, L, H = _load("M13")
    main_out = verify(tpn, L, H, complete_set=True)
    ne_out = verify_no_envelope(tpn, L, H, complete_set=True)

    main_certs = len(main_out.get("certificates", []))
    ne_certs = len(ne_out.get("certificates", []))

    # NoEnvelope calls LP on all pairs (no pruning), so it must find
    # at least as many confirmed certificates as the main method
    assert ne_certs >= main_certs, (
        f"NoEnvelope found {ne_certs} certs, main found {main_certs}"
    )


# ---------------------------------------------------------------------------
# Test 5: Return dict structure is correct for all baselines
# ---------------------------------------------------------------------------

_REQUIRED_KEYS = {
    "result", "inconclusive_reason", "certificates",
    "certificate_mode", "enumeration_complete", "stats",
}
_REQUIRED_STAT_KEYS = {
    "scg_classes", "scg_edges", "sync_states", "candidate_words",
    "candidate_words_processed", "temporal_states", "trace_records",
    "terminal_pairs", "lp_calls",
    "runtime_scg", "runtime_sync", "runtime_expansion", "runtime_lp",
    "runtime_total",
}


@pytest.mark.parametrize("model_id", ["M04", "M13"])
@pytest.mark.parametrize("baseline_fn", [
    verify_no_sync,
    verify_no_envelope,
])
def test_return_dict_structure(model_id, baseline_fn):
    tpn, L, H = _load(model_id)
    out = baseline_fn(tpn, L, H)
    assert _REQUIRED_KEYS <= set(out.keys()), f"Missing keys: {_REQUIRED_KEYS - set(out.keys())}"
    assert _REQUIRED_STAT_KEYS <= set(out["stats"].keys()), (
        f"Missing stat keys: {_REQUIRED_STAT_KEYS - set(out['stats'].keys())}"
    )
    assert out["certificate_mode"] in {"FIRST_CERTIFICATE", "COMPLETE_SET"}
    assert isinstance(out["certificates"], list)
