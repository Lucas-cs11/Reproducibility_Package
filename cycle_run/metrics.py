"""Read-only topology metrics after timed algorithm. Never changes graph or verdict."""
from collections import Counter
from itertools import combinations
from fractions import Fraction as F
from math import isinf,ceil
from src.scg.builder import termination_bound

def topology(net,graph,L,H):
    counts=Counter();joint=Counter();overlap=Counter();finite_width=F(0);max_width=F(0)
    wip_cap=net.initial_marking.get('p_wip_capacity')
    max_wip=None if wip_cap is None else 0
    for cls in graph.classes.values():
        names=sorted(cls.enabled);counts[len(names)]+=1
        if max_wip is not None:max_wip=max(max_wip,wip_cap-cls.marking.get('p_wip_capacity',0))
        for a,b in combinations(names,2):
            # marginal projected residual firing-date intervals: DBM upper and lower
            lo=max(-cls.dbm.get('0',a),-cls.dbm.get('0',b));hi=min(cls.dbm.get(a,'0'),cls.dbm.get(b,'0'))
            if lo>hi:overlap['disjoint']+=1
            elif isinf(hi) or isinf(lo):overlap['unbounded']+=1
            elif lo==hi:overlap['point']+=1
            else:
                overlap['positive_finite']+=1;finite_width+=hi-lo;max_width=max(max_width,hi-lo)
            # concurrency is co-enabled, not simultaneous firability; separate jointly equal-date possibility.
            joint['equal_date_compatible' if cls.dbm.get(a,b)>=0 and cls.dbm.get(b,a)>=0 else 'equal_date_incompatible']+=1
    size=sum(counts.values());rank=lambda p:next(k for k in sorted(counts) if sum(v for n,v in counts.items() if n<=k)>=ceil(p*size))
    return dict(status='COMPLETE_SCG' if not graph.scg_state_limit_reached else 'PARTIAL_SCG',places=len(net.places),transitions=len(net.transitions),arcs=len(net.arcs),observable_transitions=sum(t.is_observable for t in net.transitions.values()),states=size,edges=len(graph.edges),reachable_markings=len({c.marking_key for c in graph.classes.values()}),completion_classes=len(graph.completion_ids),enabled_histogram=dict(counts),enabled_mean=sum(k*v for k,v in counts.items())/size,enabled_p50=rank(.5),enabled_p95=rank(.95),enabled_max=max(counts),coenabled_pairs=sum(overlap.values()),marginal_overlap=dict(overlap),equal_date_compatibility=dict(joint),finite_positive_overlap_sum=str(finite_width),finite_positive_overlap_max=str(max_width),max_observed_wip=max_wip,depth_sufficient_bound=termination_bound(net,graph,L,H))
