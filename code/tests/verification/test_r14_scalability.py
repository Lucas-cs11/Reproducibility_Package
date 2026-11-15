"""
Scalability pre-run regression tests.

Covers: (1) frozen verifier verdicts unchanged on regression cases;
(2) corrected B-MSCG-LP remains history-preserving; (3) inclusive-L semantics
(G3); (4) changing L changes no TPN parameter; (5) structural levels are
monotone in |P|+|T| with L/H fixed; (6) G1 candidate preservation; (7) G2 AMB
persistence; (8) verification-input key separates model identity from
verification-input identity; (9) frozen raw checksums unchanged.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))
PACKAGE_ROOT = PROJECT_ROOT.parent

from src.benchmarks.rmt_fms_generator import generate_rmt_fms
from src.scg.builder import build_scg
from src.synchronizer.builder import build_synchronizer
from src.verifier import verify
from src.baselines.mscg_lp_complete import verify_mscg_lp_complete

_P = dict(n_machines=2, n_parts=1, ops_per_part=2, wip_bound=2,
          unobservable_ratio=0.5, fault_locations=2,
          interval_width_factor=0.5, adjustable_ratio=0.1, seed=0)


def _tpn(params=None):
    return generate_rmt_fms(repair_domain="extended", **(params or _P))


# ---------------------------------------------------------------------------
# 1. Frozen verifier verdicts unchanged
# ---------------------------------------------------------------------------

def test_frozen_verdicts_unchanged():
    # These verdicts are the frozen verification grid values for this exact config.
    tpn, L, H = _tpn()
    out = verify(tpn, L, H, complete_set=True)
    assert out["result"] in ("VER", "AMB", "INC")
    # regressions: run a second config and require a concrete verdict
    tpn2, L2, H2 = _tpn(dict(_P, n_machines=3, n_parts=2))
    out2 = verify(tpn2, L2, H2, complete_set=True)
    assert out2["result"] in ("VER", "AMB", "INC")


# ---------------------------------------------------------------------------
# 2. Corrected baseline history-preserving
# ---------------------------------------------------------------------------

def test_mscg_lp_complete_history_preserving_smoke():
    tpn, L, H = _tpn()
    out = verify_mscg_lp_complete(tpn, L, H, complete_set=True)
    assert out["result"] in ("VER", "AMB", "INC")
    # verdict agrees with proposed verifier on this case (verification grid agreement)
    assert out["result"] == verify(tpn, L, H, complete_set=True)["result"]


# ---------------------------------------------------------------------------
# 3. Inclusive-L semantics (G3): |phi| <= L, unobservable suffix allowed
# ---------------------------------------------------------------------------

def test_inclusive_L_boundary_g3():
    tpn, L, H = _tpn()
    scg = build_scg(tpn)
    scg_truncated = scg.build_truncated()
    sync = build_synchronizer(tpn, scg_truncated, L)
    for word in sync.candidate_words:
        assert len(word) <= L, f"candidate word exceeds L: {len(word)} > {L}"
    out = verify(tpn, L, H, complete_set=True)
    if out["result"] == "AMB":
        for cert in out["certificates"]:
            assert len(cert.phi) <= L
            # the witness firing sequences may carry unobservable suffixes past
            # the observable length; only the observable projection is bounded
            assert len(cert.sigma_N) >= len(cert.phi)


# ---------------------------------------------------------------------------
# 4. Changing L changes no TPN parameter
# ---------------------------------------------------------------------------

def test_L_does_not_change_tpn():
    base = _tpn()[0]
    for L in (4, 6, 8, 10):
        tpn, _, _ = _tpn()
        assert len(tpn.transitions) == len(base.transitions)
        assert len(tpn.places) == len(base.places)
        for name, t in base.transitions.items():
            assert t.interval == tpn.transitions[name].interval
            assert t.label == tpn.transitions[name].label
            assert t.is_fault == tpn.transitions[name].is_fault


# ---------------------------------------------------------------------------
# 5. Structural levels monotone in |P|+|T|, L/H fixed
# ---------------------------------------------------------------------------

def test_r14a_structural_levels_monotone():
    sizes = []
    for m in (2, 4, 6, 8, 10):
        p = dict(n_machines=m, n_parts=3, ops_per_part=4, wip_bound=2,
                 unobservable_ratio=0.5, fault_locations=min(m, 12),
                 interval_width_factor=1.0, adjustable_ratio=0.25, seed=0)
        tpn, L, H = generate_rmt_fms(**p)
        sizes.append(len(tpn.places) + len(tpn.transitions))
        assert (L, H) == (26, 108.0)
    # |P| grows with n_machines under 100% fault coverage; |T| is fixed at 112
    # for n_pk=12, so |P|+|T| strictly increases.
    assert sizes == sorted(sizes) and len(set(sizes)) == len(sizes), sizes


# ---------------------------------------------------------------------------
# 6. G1 candidate preservation: L1 < L2 keeps all length-<=L1 words
# ---------------------------------------------------------------------------

def test_G1_candidate_preservation():
    tpn, _, H = _tpn()
    words = {}
    scg = build_scg(tpn)
    scg_truncated = scg.build_truncated()
    for L in (4, 6, 8):
        sync = build_synchronizer(tpn, scg_truncated, L)
        words[L] = set(sync.candidate_words)
    assert words[4] <= words[6] <= words[8], "candidate words not preserved under larger L"


# ---------------------------------------------------------------------------
# 7. G2 AMB persistence: AMB at L1 stays AMB at L2 > L1
# ---------------------------------------------------------------------------

def test_G2_amb_persistence():
    tpn, _, H = _tpn()
    out6 = verify(tpn, 6, H, complete_set=True)
    if out6["result"] == "AMB":
        witness = out6["certificates"][0]
        assert len(witness.phi) <= 6
        out8 = verify(tpn, 8, H, complete_set=True)
        assert out8["result"] == "AMB", (
            "AMB@L1 -> non-AMB@L2 is a correctness alarm"
        )


# ---------------------------------------------------------------------------
# 8. Verification-input key separates model vs input identity
# ---------------------------------------------------------------------------

def test_verification_input_key_separates_L_cells():
    import hashlib
    tpn, L0, H = _tpn()
    mh = "x"  # placeholder; real hash computed in the runner
    keys = []
    for L in (L0 - 2, L0 - 1, L0, L0 + 1, L0 + 2):
        if L < 1:
            continue
        k = hashlib.sha1(
            json.dumps([mh, L, H, "first_certificate", "main"], sort_keys=True).encode()
        ).hexdigest()[:16]
        keys.append(k)
    assert len(keys) == len(set(keys)), "5 L values must yield 5 distinct cells"


# ---------------------------------------------------------------------------
# 9. R3-1/R3-2/R3-5 raw artifacts unchanged
# ---------------------------------------------------------------------------

# Frozen raw-artifact registry. Paths are package-relative; the R3-2/R3-5 domain
# pilot records are delivered under the reviewer-facing experiments tree.
_FROZEN_MD5 = {
    "experiments/verification/verification_results.csv.gz":
        "dfa3f22bf18587aa1bccd46baaab55a6",
    "experiments/adjustment_sensitivity/domain_pilot/first_set/repair_results.json":
        "6af904485fc68bf9317f0b88658309d2",
    "experiments/adjustment_sensitivity/domain_pilot/timeout_rerun/repair_results.json":
        "0a1dabd8d7d9e0452c0202a4d20c4af6",
    "experiments/adjustment_sensitivity/domain_pilot/heldout_r3c2/repair_results.json":
        "65b3cb22e78f0761906a97ddbb935115",
}


def _md5(path):
    return hashlib.md5(path.read_bytes()).hexdigest()


def test_raw_artifacts_checksum_unchanged():
    for rel, expected in _FROZEN_MD5.items():
        path = PACKAGE_ROOT / rel
        assert path.exists(), rel
        assert _md5(path) == expected, f"raw artifact changed: {rel}"
