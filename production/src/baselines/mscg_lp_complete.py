"""Independent search strategy over the production SCG and exact time semantics.

The reference enumerates complete firing histories by BFS before pairing.
No observation synchronizer or interval enclosure is used.
"""
from collections import defaultdict, deque
from time import perf_counter

from ..exact_confirmation.a1 import check
from ..exact_confirmation.path_exact import Prefix
from ..repair.algorithm import Certificate
from ..verifier import outcome, setup


def _enumerate_scg_paths_complete(tpn, graph, L, H, budget=None, depth_bound=None):
    complete = defaultdict(lambda: [[], []])
    frontier = deque([(graph.initial_id, (), False, (), Prefix.start(tpn))])
    explored = maximum_depth = infeasible = 0
    cutoffs = []
    limit = 50_000 if budget is None else budget
    while frontier and explored < limit:
        cid, history, fault, word, prefix = frontier.popleft()
        explored += 1
        maximum_depth = max(maximum_depth,len(history))
        if cid in graph.completion_ids:
            complete[word][fault].append((history,prefix.interval))
            continue
        for name,dst in graph.successors(cid):
            t = tpn.transitions[name]
            obs = word + ((t.label,) if t.is_observable else ())
            if len(obs)>L:
                continue
            seq = history + (name,)
            try:
                nxt = prefix.advance(tpn,name,H)
            except (ArithmeticError, RuntimeError, ValueError) as exc:
                cutoffs.append(("PREFIX_UNKNOWN",seq,str(exc)))
                continue
            if nxt is None:
                infeasible += 1
                continue
            if depth_bound is not None and len(seq)>depth_bound:
                raise RuntimeError(f"feasible history exceeds proven depth: {seq}")
            frontier.append((dst,seq,fault or t.is_fault,obs,nxt))
    if frontier:
        cutoffs.append(("HISTORY_LIMIT", len(frontier)))
    return complete, cutoffs, dict(trace_records=explored, maximum_depth=maximum_depth, prefix_infeasible=infeasible)


def verify_mscg_lp_complete(tpn, L, H, budget=None, complete_set=False):
    start=perf_counter()
    H, graph, stats = setup(tpn,L,H)
    if graph.scg_state_limit_reached:
        return outcome(complete_set,stats,[],["SCG_STATE_LIMIT"],start)
    clock = perf_counter()
    complete, cutoffs, trace_stats = _enumerate_scg_paths_complete(
        tpn,graph,L,H,budget,stats["termination_depth_bound"])
    stats.update(trace_stats,runtime_expansion=perf_counter()-clock)
    certificates=[]
    clock = perf_counter()
    for word,(normals,faults) in sorted(complete.items()):
        stats["terminal_normal_records"] += len(normals)
        stats["terminal_faulty_records"] += len(faults)
        if not normals or not faults:
            continue
        stats["candidate_words"] += 1
        stats["candidate_words_processed"] += 1
        for n,n_iv in normals:
            for f,f_iv in faults:
                stats["terminal_pairs"] += 1
                overlap = check(tpn,n,f,H,stats,cutoffs)
                if overlap is None:
                    continue
                certificates.append(Certificate(phi=word,sigma_N=n,sigma_F=f,overlap=overlap))
                if not complete_set:
                    stats["runtime_lp"] = perf_counter()-clock
                    return outcome(complete_set,stats,certificates,cutoffs,start,early=True)
    stats["runtime_lp"] = perf_counter()-clock
    return outcome(complete_set,stats,certificates,cutoffs,start)
