"""
Integration tests for the upgraded RMT-FMS generator (v2 features):
machine resource tokens, configuration state (selected at job-arrival),
config-specific transfer and processing transitions.

Design note: configs are selected at job-arrival time via config-specific
transfer transitions (t_trans_j{j}_op{k}_m{m}_cfg{c}). There are no
standalone reconfig transitions — this avoids cfg1↔cfg2 cycles that would
cause an unbounded SCG. Machine cap and cfg tokens are consumed at transfer
and returned at processing completion.
"""
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from src.benchmarks.rmt_fms_generator import generate_rmt_fms


def test_machine_resource_places_present():
    tpn, L, H = generate_rmt_fms(
        n_machines=2, n_parts=1, ops_per_part=2, wip_bound=1,
        unobservable_ratio=0.0, fault_locations=1, interval_width_factor=1.0,
        adjustable_ratio=0.0, seed=0, machine_capacity=1, n_configs=2,
    )
    # Machine capacity places
    assert "p_machine_1_cap" in tpn.places
    assert "p_machine_2_cap" in tpn.places
    # Config places for n_configs=2: cfg_1 and cfg_2
    assert "p_machine_1_cfg_1" in tpn.places
    assert "p_machine_1_cfg_2" in tpn.places
    # No standalone reconfig transitions — config selected at arrival
    reconfig_t = [t for t in tpn.transitions if "reconfig" in t]
    assert len(reconfig_t) == 0
    # Config-specific transfer transitions (config selected at arrival)
    trans_cfg_t = [t for t in tpn.transitions if "trans" in t and "cfg" in t]
    assert len(trans_cfg_t) > 0
    # Config-split proc transitions
    proc_t = [t for t in tpn.transitions if "proc" in t and "cfg" in t]
    assert len(proc_t) > 0
    # Initial marking: machine caps and config 1 only
    assert tpn.initial_marking.get("p_machine_1_cap") == 1
    assert tpn.initial_marking.get("p_machine_1_cfg_1") == 1
    assert tpn.initial_marking.get("p_machine_1_cfg_2", 0) == 0


def test_n_configs_1_no_reconfig():
    tpn, L, H = generate_rmt_fms(
        n_machines=2, n_parts=1, ops_per_part=2, wip_bound=1,
        unobservable_ratio=0.0, fault_locations=1, interval_width_factor=1.0,
        adjustable_ratio=0.0, seed=0, machine_capacity=1, n_configs=1,
    )
    reconfig_t = [t for t in tpn.transitions if "reconfig" in t]
    assert len(reconfig_t) == 0  # No reconfigs (never had them — by design)


def test_completion_marking_has_wip_and_task_done():
    # Completion marking includes task_done_place and wip tokens.
    # Machine caps are NOT in completion marking: their final state depends on
    # which config each job selected, which is not statically determinable.
    tpn, L, H = generate_rmt_fms(
        n_machines=2, n_parts=1, ops_per_part=2, wip_bound=1,
        unobservable_ratio=0.0, fault_locations=1, interval_width_factor=1.0,
        adjustable_ratio=0.0, seed=0, machine_capacity=1, n_configs=2,
    )
    comp = tpn.completion_markings[0]
    assert comp.get("task_done_place") == 1
    assert comp.get("p_wip_capacity") == 1


def test_model_validates():
    from src.model.validation import validate_model
    tpn, L, H = generate_rmt_fms(
        n_machines=2, n_parts=1, ops_per_part=2, wip_bound=1,
        unobservable_ratio=0.3, fault_locations=1, interval_width_factor=1.0,
        adjustable_ratio=0.25, seed=0, machine_capacity=1, n_configs=2,
    )
    errors = validate_model(tpn)
    assert errors == []
