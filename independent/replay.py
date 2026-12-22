"""Independent exact replay using edge-list shortest paths, without the production core."""
from fractions import Fraction
from .absolute_dbm import load


def replay(path, history, require_completion=True, bounded=True):
    marking, finish, events, pre, post, L, H = load(path)

    def enabled(m):
        return {name for name in events if all(m.get(p,0)>=w for p,w in pre[name].items())}

    resets = dict.fromkeys(enabled(marking),0)
    edge = []
    word = []
    fault = False
    for i, name in enumerate(history,1):
        if marking in finish or name not in resets:
            return None
        tr = events[name]
        edge.extend([(i,i-1,Fraction(0)),(i,resets[name],-tr["lo"])])
        if bounded:
            edge.append((0,i,H))
        edge.extend((resets[u],i,events[u]["hi"]) for u in resets if events[u]["hi"] is not None)
        middle = marking.copy()
        for p,w in pre[name].items():
            middle[p] = middle.get(p,0)-w
        after = middle.copy()
        for p,w in post[name].items():
            after[p] = after.get(p,0)+w
        marking = {p:n for p,n in after.items() if n}
        persistent = (enabled(middle) & resets.keys()) - {name}
        resets = {u:resets[u] if u in persistent else i for u in enabled(marking)}
        if tr["label"]:
            word.append(tr["label"])
        fault |= tr["fault"]
    if require_completion and marking not in finish or bounded and len(word)>L:
        return None

    def distance(src):
        d = [None]*(len(history)+1)
        d[src]=Fraction(0)
        for _ in d:
            changed=False
            for u,v,w in edge:
                if d[u] is not None and (d[v] is None or d[u]+w<d[v]):
                    d[v]=d[u]+w
                    changed=True
            if not changed:
                return d
        return None

    a,b=distance(0),distance(len(history))
    if a is None or b is None:
        return None
    return dict(interval=(-b[0],a[-1]),word=tuple(word),fault=fault,
                complete=marking in finish, marking=marking, enabled=sorted(resets),reset_indices=resets)
