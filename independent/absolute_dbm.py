"""Standalone first-completion verifier. No dependency on the TII solver."""
from collections import defaultdict
from fractions import Fraction
from pathlib import Path
import json


def load(path):
    data = json.loads(Path(path).read_text(), parse_float=Fraction)
    places = data["places"]
    assert len(set(places)) == len(places)
    transitions = {tr["id"]: tr for tr in data["transitions"]}
    assert len(transitions) == len(data["transitions"]) and not set(places) & transitions.keys()
    pre, post = defaultdict(dict), defaultdict(dict)
    arcs = set()
    for edge in data["arcs"]:
        if isinstance(edge,dict):
            source,target,weight = edge["from"],edge["to"],edge.get("weight",1)
        else:
            source,target,*rest=edge
            if len(rest)>1:
                raise ValueError("wrong arity")
            weight=rest[0] if rest else 1
        if type(weight) is not int or weight<0 or (source,target) in arcs:
            raise ValueError("invalid or duplicate arc")
        arcs.add((source,target))
        if source in places and target in transitions:
            pre[target][source]=weight
        elif target in places and source in transitions:
            post[source][target]=weight
        else:
            raise ValueError("invalid arc")
    marks = [data["initial_marking"], *data["completion_markings"]]
    assert len(marks) > 1
    for mark in marks:
        if not set(mark) <= set(places) or any(type(x) is not int or x < 0 for x in mark.values()):
            raise ValueError("invalid marking")
    initial, *ends = [{p:n for p,n in m.items() if n} for m in marks]
    for tr in transitions.values():
        lo, hi = tr["interval"]
        tr["lo"] = Fraction(lo)
        tr["hi"] = None if str(hi).lower() in ("inf","infinity","+inf") else Fraction(hi)
        assert tr["lo"] >= 0 and (tr["hi"] is None or tr["hi"] >= tr["lo"])
        assert not (tr.get("fault") and tr.get("label"))
    L = data["bounds"]["L"]
    H = Fraction(data["bounds"]["H"])
    assert type(L) is int and L >= 0 and H >= 0
    return initial, ends, transitions, pre, post, L, H


def tighten(d, u, v, bound):
    # d[u][v] bounds tau_v - tau_u. A new shortest path needs
    # the new edge at most once when there is no negative cycle.
    if d[u][v] is not None and d[u][v] <= bound:
        return True
    if d[v][u] is not None and d[v][u] + bound < 0:
        return False
    column, row = [entry[u] for entry in d], d[v][:]
    for i, left in enumerate(column):
        if left is None:
            continue
        for j, right in enumerate(row):
            if right is None:
                continue
            candidate = left + bound + right
            if d[i][j] is None or candidate < d[i][j]:
                d[i][j] = candidate
    return True


def verify(path, max_nodes=None, max_depth=None, record=False, complete_set=True):
    initial, ends, ts, pre, post, L, H = load(path)

    def enabled(mark):
        return {name for name in ts if all(mark.get(p,0)>=w for p,w in pre[name].items())}

    stack = [(initial, dict.fromkeys(enabled(initial),0), [[Fraction(0)]], (), (), False)]
    from collections import deque
    stack = deque(stack)
    completed = defaultdict(lambda: [[],[]])
    evidence = []
    pairs = []
    paths = []
    cutoffs = set()
    nodes = maximum_depth = 0
    normal_paths = fault_paths = 0
    witness = None
    while stack and (max_nodes is None or nodes < max_nodes):
        mark, clocks, zone, history, word, fault = stack.popleft()
        nodes += 1
        maximum_depth = max(maximum_depth, len(history))
        if mark in ends:
            fault_paths += int(fault)
            normal_paths += int(not fault)
            lo, hi = -zone[-1][0], zone[0][-1]
            paths.append(dict(path=history, word=word, fault=fault, interval=[lo,hi]))
            for left,right,other in completed[word][not fault]:
                if max(lo,left) <= min(hi,right):
                    pair = dict(word=word, normal=other if fault else history,
                                   fault=history if fault else other,
                                   overlap=[max(lo,left),min(hi,right)],
                                   normal_interval=[left,right] if fault else [lo,hi],
                                   fault_interval=[lo,hi] if fault else [left,right],
                                   fault_flags=[False,True])
                    pairs.append(pair)
                    if witness is None:
                        witness = pair
            completed[word][fault].append((lo,hi,history))
            if witness is not None and not complete_set:
                break
            continue
        for name in sorted(clocks):
            tr = ts[name]
            obs = word + ((tr["label"],) if tr.get("label") else ())
            if len(obs) > L:
                continue
            i = len(zone)
            if max_depth is not None and i > max_depth:
                cutoffs.add("DEPTH_LIMIT")
                continue
            extended = [row + [None] for row in zone]
            extended.append([None]*i + [Fraction(0)])
            edges = [(i,i-1,Fraction(0)), (0,i,H), (i,clocks[name],-tr["lo"])]
            edges += [(since,i,ts[u]["hi"]) for u,since in clocks.items() if ts[u]["hi"] is not None]
            if not all(tighten(extended,*edge) for edge in edges):
                if record:
                    evidence.append(dict(path=history+(name,), feasible=False))
                continue
            middle = mark.copy()
            for p,w in pre[name].items():
                middle[p] = middle.get(p,0)-w
            after = middle.copy()
            for p,w in post[name].items():
                after[p] = after.get(p,0)+w
            after = {p:n for p,n in after.items() if n}
            persistent = clocks.keys() & enabled(middle) & enabled(after) - {name}
            ages = {u: clocks[u] if u in persistent else i for u in enabled(after)}
            if record:
                evidence.append(dict(path=history+(name,), marking=after,
                                     persistent=sorted(persistent), enabled_at=ages))
            stack.append((after,ages,extended,history+(name,),obs,fault or tr.get("fault",False)))
    if stack and (complete_set or witness is None):
        cutoffs.add("NODE_LIMIT")
    return dict(paths=paths, pairs=pairs, result="AMB" if witness else "INC" if cutoffs else "VER",
                nodes=nodes, maximum_depth=maximum_depth, normal_paths=normal_paths, fault_paths=fault_paths,
                pending=len(stack), finite_basis="FRONTIER_EXHAUSTION" if not stack and not cutoffs else None, complete=not stack and not cutoffs,
                cutoff=sorted(cutoffs), witness=witness, evidence=evidence)
