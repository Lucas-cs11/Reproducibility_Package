"""SCG, observation synchronizer, enclosure expansion, then exact pair confirmation."""
from __future__ import annotations

from time import perf_counter

from .scg.builder import build_scg, termination_bound
from .synchronizer.builder import build_synchronizer
from .temporal_expansion.builder import build_expansion
from .exact_confirmation.a1 import check
from .exact_confirmation.path_exact import horizon_bound
from .repair.algorithm import Certificate


def outcome(complete_set, stats, witnesses, cutoffs, start, early=False):
    stats["runtime_total"] = perf_counter() - start
    return dict(result="AMB" if witnesses else "INC" if cutoffs else "VER",
                certificate_mode="COMPLETE_SET" if complete_set else "FIRST_CERTIFICATE",
                enumeration_complete=not cutoffs and not early,
                certificates=witnesses,
                inconclusive_reason=(cutoffs[0] if isinstance(cutoffs[0],str) else cutoffs[0][0]) if cutoffs else None,
                unresolved=cutoffs, stats=stats)


def setup(tpn, L, H):
    H = horizon_bound(H)
    if type(L) is not int or L < 0 or H < 0:
        raise ValueError("L and H must be nonnegative")
    start = perf_counter()
    scg = build_scg(tpn)
    import os
    stats = dict(retain_constraints=os.getenv("A1_FULL")=="1",scg_classes=len(scg.classes), scg_edges=len(scg.edges),
                 runtime_scg=perf_counter()-start, sync_states=0, candidate_words=0,
                 candidate_words_processed=0, temporal_states=0, trace_records=0, terminal_pairs=0,
                 lp_calls=0, exact_pair_checks=0, enclosure_rejected_pairs=0, terminal_normal_records=0,
                 terminal_faulty_records=0, runtime_sync=0.0, runtime_expansion=0.0, runtime_lp=0.0,
                 maximum_depth=0, prefix_infeasible=0,
                 termination_depth_bound=termination_bound(tpn, scg, L, H),
                 unreachable_completion=not scg.completion_ids and not scg.scg_state_limit_reached)
    return H, scg, stats


def verify(tpn, L, H, budget=None, complete_set=False, *, progress_hook=None, profile=None):
    start=perf_counter()
    H, scg, stats = setup(tpn, L, H)
    if scg.scg_state_limit_reached:
        return outcome(complete_set,stats,[],["SCG_STATE_LIMIT"],start)
    if progress_hook:
        progress_hook("SCG_BUILT")
    clock = perf_counter()
    sync = build_synchronizer(tpn, scg.build_truncated(), L)
    stats.update(runtime_sync=perf_counter()-clock, sync_states=len(sync.states),
                 candidate_words=len(sync.candidate_words))
    certificates, cutoffs = [], []
    for word in sync.candidate_words:
        clock = perf_counter()
        exp = build_expansion(tpn, word, H, budget=budget, depth_bound=stats["termination_depth_bound"])
        stats["runtime_expansion"] += perf_counter()-clock
        stats["candidate_words_processed"] += 1
        stats["temporal_states"] += len(exp.nodes)
        stats["trace_records"] += sum(map(len,exp.records.values()))
        stats["maximum_depth"] = max(stats["maximum_depth"],exp.maximum_depth)
        stats["prefix_infeasible"] += exp.prefix_infeasible
        stats["terminal_normal_records"] += len(exp.terminal_normal)
        stats["terminal_faulty_records"] += len(exp.terminal_faulty)
        cutoffs.extend(("WORD_EXPANSION",word,why) for why in exp.cutoffs)
        clock = perf_counter()
        for _, n in exp.terminal_normal:
            for _, f in exp.terminal_faulty:
                if max(n.J_hat[0], f.J_hat[0]) > min(n.J_hat[1], f.J_hat[1]):
                    stats["enclosure_rejected_pairs"] += 1
                    continue
                stats["terminal_pairs"] += 1
                overlap = check(tpn,n.sigma,f.sigma,H,stats,cutoffs)
                if overlap is None:
                    continue
                certificates.append(Certificate(phi=word, sigma_N=n.sigma, sigma_F=f.sigma, overlap=overlap))
                if not complete_set:
                    stats["runtime_lp"] += perf_counter()-clock
                    return outcome(complete_set,stats,certificates,cutoffs,start,early=True)
        stats["runtime_lp"] += perf_counter()-clock
    if profile is not None:
        profile.update(stats)
    return outcome(complete_set,stats,certificates,cutoffs,start)
