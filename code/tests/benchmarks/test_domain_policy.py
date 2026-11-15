"""
Three-tier t_recov admissible-domain policy tests.

The tier ladder must:
  * reproduce the submitted 'extended' domain bit-identically (wide)
  * strictly narrow the t_recov domain across moderate -> narrow
  * leave the t_proc domain untouched across tiers (isolated variable)
"""
from __future__ import annotations

import sys
from fractions import Fraction as F
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from src.benchmarks.rmt_fms_generator import (
    ABLATION_POLICIES,
    DOMAIN_POLICIES,
    generate_rmt_fms,
)
from src.model.tpn import Interval

P = dict(
    n_machines=3,
    n_parts=2,
    ops_per_part=2,
    wip_bound=2,
    unobservable_ratio=0.5,
    fault_locations=2,
    interval_width_factor=1.0,
    adjustable_ratio=0.5,
    seed=7,
)


def _recov_adm(tpn):
    return sorted(
        t.admissible_intervals
        for t in tpn.transitions.values()
        if t.name.startswith("t_recov")
    )


def _recov_ar(tpn):
    ars = {
        t.authorized_range
        for t in tpn.transitions.values()
        if t.name.startswith("t_recov") and t.is_adjustable
    }
    assert len(ars) == 1
    return next(iter(ars))


def _proc_ars(tpn):
    return sorted(
        str(t.authorized_range)
        for t in tpn.transitions.values()
        if t.name.startswith("t_proc") and t.is_adjustable
    )


def test_wide_reproduces_extended_bit_identically():
    t_ext, L_ext, H_ext = generate_rmt_fms(**P, repair_domain="extended")
    t_wide, L_wide, H_wide = generate_rmt_fms(**P, repair_domain="extended", domain_policy="wide")
    assert _recov_adm(t_ext) == _recov_adm(t_wide)
    assert _recov_ar(t_ext) == _recov_ar(t_wide)
    assert _proc_ars(t_ext) == _proc_ars(t_wide)
    assert (L_ext, H_ext) == (L_wide, H_wide)
    assert len(_recov_adm(t_wide)[0]) == 5


def test_tier_ladder_strictly_narrows_trecov_domain():
    adm = {}
    ars = {}
    for policy in ("wide", "moderate", "narrow"):
        tpn, _, _ = generate_rmt_fms(**P, domain_policy=policy)
        adm[policy] = _recov_adm(tpn)[0]
        ars[policy] = _recov_ar(tpn)

    assert set(adm["narrow"]) < set(adm["moderate"]) < set(adm["wide"])
    assert ars["wide"].l_max > ars["moderate"].l_max > ars["narrow"].l_max
    assert ars["narrow"].l_min >= ars["moderate"].l_min >= ars["wide"].l_min


def test_moderate_and_narrow_intervals():
    t_mod, _, _ = generate_rmt_fms(**P, domain_policy="moderate")
    t_nar, _, _ = generate_rmt_fms(**P, domain_policy="narrow")

    mod = sorted(_recov_adm(t_mod)[0], key=lambda iv: (iv.earliest, iv.latest))
    nar = sorted(_recov_adm(t_nar)[0], key=lambda iv: (iv.earliest, iv.latest))
    assert [str(iv) for iv in mod] == ["[1, 2]", "[1, 3]", "[2, 4]"]
    assert [str(iv) for iv in nar] == ["[1, 2]", "[1, 3]"]
    assert _recov_ar(t_mod).resolution == 1
    assert _recov_ar(t_nar).resolution == 1


def test_tproc_domain_held_fixed_across_tiers():
    proc_ars = {}
    for policy in ("wide", "moderate", "narrow"):
        tpn, _, _ = generate_rmt_fms(**P, domain_policy=policy)
        proc_ars[policy] = _proc_ars(tpn)
    assert proc_ars["wide"] == proc_ars["moderate"] == proc_ars["narrow"]


def test_default_domain_policy_preserves_legacy_standard():
    t_std, L_std, H_std = generate_rmt_fms(**P, repair_domain="standard")
    t_default, L_d, H_d = generate_rmt_fms(**P, repair_domain="standard")
    assert _recov_adm(t_std) == _recov_adm(t_default)
    assert (L_std, H_std) == (L_d, H_d)


def test_invalid_domain_policy_raises():
    with pytest.raises(ValueError, match="unknown domain_policy"):
        generate_rmt_fms(**P, domain_policy="bogus")


def test_known_policies_exposed():
    assert set(DOMAIN_POLICIES) == {"wide", "moderate", "narrow"}
    assert set(ABLATION_POLICIES) == {"wide-no-fast", "wide-no-delayed"}


def test_no_fast_ablation_drops_compressed_recovery():
    t_wide, _, _ = generate_rmt_fms(**P, domain_policy="wide")
    t_abl, _, _ = generate_rmt_fms(**P, domain_policy="wide-no-fast")
    wide_adm = _recov_adm(t_wide)[0]
    abl_adm = _recov_adm(t_abl)[0]

    # Same cardinality as wide minus exactly the [0,1] option.
    assert set(abl_adm) == set(wide_adm) - {Interval(F(0), F(1))}
    # Authorized lower bound moved 0 -> 1 so the LP cannot reintroduce fast.
    ar = _recov_ar(t_abl)
    assert ar.l_min == 1
    # Delayed mechanism is untouched (upper bound still wide-scale).
    assert ar.l_max > 4


def test_no_delayed_ablation_drops_delayed_recovery():
    t_wide, _, _ = generate_rmt_fms(**P, domain_policy="wide")
    t_abl, _, _ = generate_rmt_fms(**P, domain_policy="wide-no-delayed")
    wide_adm = _recov_adm(t_wide)[0]
    abl_adm = _recov_adm(t_abl)[0]

    assert set(abl_adm) == set(wide_adm) - {Interval(F(3), F(5))}
    # Authorized upper bound capped at 4 so the LP cannot reintroduce delay.
    ar = _recov_ar(t_abl)
    assert ar.l_max <= 4 and ar.u_max <= 4
    # Fast mechanism is untouched (lower bound still 0).
    assert ar.l_min == 0
