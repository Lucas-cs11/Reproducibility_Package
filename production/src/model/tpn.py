"""
TPN model dataclasses. Strictly follows supplement Module S1.

Single-server strong-time semantics:
- Time may elapse by d>=0 only if nu(u)+d <= tau_bar_u for every enabled
  transition u with finite latest time.
- An enabled transition t may fire when tau_t <= nu(t)+d <= tau_bar_t.
- Persistently enabled clocks RETAIN their values after firing.
- Newly enabled clocks are RESET to 0.
- Self-reenabling: if t enables itself again after firing, treat as newly enabled.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Dict, FrozenSet, List, Optional, Tuple


# Sentinel for infinite upper bounds; always check with math.isinf()
INF = float("inf")


@dataclass(frozen=True)
class Interval:
    """Static firing interval I(t) = [earliest, latest].
    latest is Fraction for finite bounds or float('inf') for infinite."""

    earliest: Fraction
    latest: object  # Fraction or float('inf')

    def __post_init__(self):
        earliest = Fraction(str(self.earliest))
        latest = INF if self.latest == INF else Fraction(str(self.latest))
        object.__setattr__(self, "earliest", earliest)
        object.__setattr__(self, "latest", latest)
        if earliest < 0:
            raise ValueError(f"earliest must be >= 0, got {self.earliest}")
        if not math.isinf(self.latest) and self.latest < self.earliest:
            raise ValueError(
                f"latest ({self.latest}) must be >= earliest ({self.earliest}) or inf"
            )

    def is_infinite(self) -> bool:
        return math.isinf(self.latest)

    def __repr__(self) -> str:
        latest_str = "inf" if self.is_infinite() else str(self.latest)
        return f"[{self.earliest}, {latest_str}]"


@dataclass(frozen=True)
class AuthorizedRange:
    """Continuous authorized range for LP-based timing repair.

    For an adjustable transition t, its interval [l,u] may be varied
    continuously within:

        l in [l_min, l_max]
        u in [u_min, u_max]

    resolution: controller time-grid resolution (e.g. 0.5).
    """

    l_min: Fraction
    l_max: Fraction
    u_min: Fraction
    u_max: Fraction
    resolution: Fraction = Fraction(1, 2)

    def clamp_interval(self, iv: Interval) -> Interval:
        """Clamp an interval's endpoints into the authorized range."""
        l = max(self.l_min, min(self.l_max, iv.earliest))
        u = max(self.u_min, min(self.u_max, iv.latest))
        if u < l:
            u = l
        return Interval(l, u)

    def contains(self, iv: Interval) -> bool:
        """True if the interval endpoints lie within the authorized range."""
        return (
            self.l_min <= iv.earliest <= self.l_max
            and self.u_min <= iv.latest <= self.u_max
        )


@dataclass(frozen=True)
class Transition:
    """A TPN transition.

    Attributes:
        name: unique identifier string
        label: observable label string, or "" for unobservable (epsilon)
        is_fault: True if this is a fault transition (must be unobservable)
        is_observable: True iff label != ""
        is_adjustable: True if interval can be changed during repair
        interval: static firing interval I(t)
        admissible_intervals: for adjustable transitions, the finite set of
                              authorized intervals (must include current interval)
        authorized_range: continuous authorized range for LP-based repair
                          (None if not authorized for continuous adjustment)
    """

    name: str
    label: str  # "" means unobservable (epsilon)
    is_fault: bool
    is_adjustable: bool
    interval: Interval
    admissible_intervals: Tuple[Interval, ...] = field(default_factory=tuple)
    authorized_range: Optional[AuthorizedRange] = None

    def __post_init__(self):
        # is_observable is derived, not stored as a separate field (frozen dataclass)
        pass

    @property
    def is_observable(self) -> bool:
        return self.label != ""

    def __hash__(self):
        return hash(self.name)

    def __eq__(self, other):
        if isinstance(other, Transition):
            return self.name == other.name
        return NotImplemented


@dataclass(frozen=True)
class Place:
    """A TPN place."""

    name: str

    def __hash__(self):
        return hash(self.name)

    def __eq__(self, other):
        if isinstance(other, Place):
            return self.name == other.name
        return NotImplemented


@dataclass(frozen=True)
class Arc:
    """Directed arc: place->transition or transition->place."""

    from_node: str  # name of place or transition
    to_node: str  # name of place or transition
    weight: int = 1


class TPN:
    """Time Petri Net.

    N = (P, T, Pre, Post, M0, Sigma, l, I)

    places: dict[name -> Place]
    transitions: dict[name -> Transition]
    arcs: list[Arc]
    initial_marking: dict[place_name -> token_count]
    completion_markings: list[dict[place_name -> token_count]]
    observable_alphabet: frozenset[str]
    """

    def __init__(
        self,
        places: Dict[str, Place],
        transitions: Dict[str, Transition],
        arcs: List[Arc],
        initial_marking: Dict[str, int],
        completion_markings: List[Dict[str, int]],
    ):
        if set(places) & set(transitions) or "0" in transitions:
            raise ValueError("overlapping or reserved node identifier")
        self.places = dict(places)
        self.transitions = dict(transitions)
        self.initial_marking = self._normalize_marking(initial_marking)
        self.completion_markings = [self._normalize_marking(m) for m in completion_markings]
        if not self.completion_markings:
            raise ValueError("at least one completion marking is required")
        self.observable_alphabet = frozenset(t.label for t in transitions.values() if t.is_observable)
        self._pre = {t: {} for t in transitions}
        self._post = {t: {} for t in transitions}
        seen = set()
        self.arcs = []
        for arc in arcs:
            u, v, weight = arc.from_node, arc.to_node, arc.weight
            if type(weight) is not int or weight < 0:
                raise ValueError(f"invalid arc weight {weight!r}")
            if u in places and v in transitions:
                weights, place = self._pre[v], u
            elif u in transitions and v in places:
                weights, place = self._post[u], v
            else:
                raise ValueError(f"invalid arc {u!r} -> {v!r}")
            if (u, v) in seen:
                raise ValueError(f"duplicate arc {u!r} -> {v!r}")
            seen.add((u, v))
            if weight:
                self.arcs.append(arc)
                weights[place] = weight
        self.validate()

    def _normalize_marking(self, marking):
        if any(p not in self.places or type(n) is not int or n < 0 for p, n in marking.items()):
            raise ValueError(f"invalid marking {marking!r}")
        return {p: n for p, n in marking.items() if n}

    def preset(self, t_name):
        return frozenset(self._pre[t_name])

    def postset(self, t_name):
        return frozenset(self._post[t_name])

    def is_enabled(self, marking, t_name):
        return all(marking.get(p, 0) >= n for p, n in self._pre[t_name].items())

    def firing_markings(self, marking, t_name):
        """Compute intermediate and final weighted markings from the same firing."""
        if not self.is_enabled(marking, t_name):
            raise ValueError(f"transition {t_name!r} is disabled")
        middle = dict(marking)
        for p, n in self._pre[t_name].items():
            middle[p] -= n
        after = dict(middle)
        for p, n in self._post[t_name].items():
            after[p] = after.get(p, 0) + n
        return ({p: n for p, n in middle.items() if n},
                {p: n for p, n in after.items() if n})

    def fire(self, marking, t_name):
        return self.firing_markings(marking, t_name)[1]

    def enabled_set(self, marking):
        return [t for t in self.transitions if self.is_enabled(marking, t)]

    def firing_context(self, marking, t_name):
        middle, after = self.firing_markings(marking, t_name)
        after_set = frozenset(self.enabled_set(after))
        persistent = frozenset(u for u in after_set if u != t_name
                               and self.is_enabled(marking, u) and self.is_enabled(middle, u))
        return after, persistent, after_set - persistent

    def persistent_enabled(self, marking, t_name):
        return self.firing_context(marking, t_name)[1]

    def newly_enabled(self, marking, t_name):
        return self.firing_context(marking, t_name)[2]

    def in_completion(self, marking: Dict[str, int]) -> bool:
        """True if marking matches any completion marking."""
        for m_fin in self.completion_markings:
            if self._marking_matches(marking, m_fin):
                return True
        return False

    def _marking_matches(
        self, marking: Dict[str, int], target: Dict[str, int]
    ) -> bool:
        """True if marking satisfies target (at least target tokens at each place,
        and zero at places not in target). Treat as exact equality for named places."""
        # Exact equality: every place in target has exactly that many tokens,
        # and every place not in target has zero tokens.
        all_places = set(marking.keys()) | set(target.keys())
        for p in all_places:
            if marking.get(p, 0) != target.get(p, 0):
                return False
        return True

    def validate(self):
        """Raise ValueError if model constraints are violated."""
        for t_name, t in self.transitions.items():
            if t.is_fault and t.is_observable:
                raise ValueError(
                    f"Fault transition '{t_name}' must be unobservable"
                )
            if t.is_adjustable and t.is_fault:
                raise ValueError(
                    f"Adjustable transition '{t_name}' must not be a fault transition"
                )

    def copy_with_interval(self, t_name: str, new_interval: Interval) -> "TPN":
        """Return a new TPN with one transition's interval replaced."""
        new_transitions = {}
        for name, t in self.transitions.items():
            if name == t_name:
                new_t = Transition(
                    name=t.name,
                    label=t.label,
                    is_fault=t.is_fault,
                    is_adjustable=t.is_adjustable,
                    interval=new_interval,
                    admissible_intervals=t.admissible_intervals,
                    authorized_range=t.authorized_range,
                )
                new_transitions[name] = new_t
            else:
                new_transitions[name] = t
        return TPN(
            places=self.places,
            transitions=new_transitions,
            arcs=self.arcs,
            initial_marking=self.initial_marking,
            completion_markings=self.completion_markings,
        )
