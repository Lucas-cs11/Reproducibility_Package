"""Exact absolute-time prefix feasibility and completion-time projection.

Keep the origin, last firing, and reset times of active clocks. Difference
constraints are closed before any forgotten variable is projected away.
"""
from dataclasses import dataclass
from fractions import Fraction


def horizon_bound(value):
    return Fraction(str(value))


def extend_matrix(matrix, lower_edges):
    """Insert one firing variable and its constraints into a closed matrix."""
    n = len(matrix)
    expanded = [list(row) + [None] for row in matrix] + [[None] * n + [Fraction(0)]]
    for u, v, cost in lower_edges:
        old = expanded[u][v]
        if old is not None and old <= cost:
            continue
        back = expanded[v][u]
        if back is not None and cost + back < 0:
            return None
        column = [row[u] for row in expanded]
        row = expanded[v][:]
        for i, a in enumerate(column):
            if a is None:
                continue
            for j, b in enumerate(row):
                if b is not None:
                    candidate = a + cost + b
                    if expanded[i][j] is None or expanded[i][j] > candidate:
                        expanded[i][j] = candidate
    return expanded


@dataclass(frozen=True)
class Prefix:
    marking: dict
    resets: dict
    matrix: tuple

    @classmethod
    def start(cls, net):
        marking = dict(net.initial_marking)
        return cls(marking, dict.fromkeys(net.enabled_set(marking),0), ((Fraction(0),),))

    @property
    def interval(self):
        return -self.matrix[-1][0], self.matrix[0][-1]

    def advance(self, net, name, horizon):
        if name not in self.resets or net.in_completion(self.marking):
            return None
        n = len(self.matrix)
        edges = [(n,n-1,Fraction(0)), (0,n,horizon),
                 (n,self.resets[name],-net.transitions[name].interval.earliest)]
        edges.extend((r,n,net.transitions[u].interval.latest) for u,r in self.resets.items()
                     if not net.transitions[u].interval.is_infinite())
        matrix = extend_matrix(self.matrix, edges)
        if matrix is None:
            return None
        marking, persistent, new = net.firing_context(self.marking,name)
        clocks = {u:self.resets[u] for u in persistent}
        clocks.update(dict.fromkeys(new,n))
        keep = sorted({0,n,*clocks.values()})
        index = {old:i for i,old in enumerate(keep)}
        return Prefix(marking,{u:index[r] for u,r in clocks.items()},
                      tuple(tuple(matrix[i][j] for j in keep) for i in keep))


def path_bounds(net, sequence, horizon, *, require_completion=True):
    prefix = Prefix.start(net)
    H = horizon_bound(horizon)
    for name in sequence:
        prefix = prefix.advance(net,name,H)
        if prefix is None:
            return None
    if require_completion and not net.in_completion(prefix.marking):
        return None
    return prefix.interval
