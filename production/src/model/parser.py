"""
Parse YAML model files into TPN objects.

Expected YAML format:
  model_id: example
  semantics:
    server: single
    time: strong
    completion: first_entry
  places: [p1, p2, p3]
  transitions:
    - id: t1
      label: "a"          # empty string or missing = unobservable
      fault: false
      adjustable: false
      interval: [2, 3]    # [earliest, latest], use "inf" for infinite
      admissible_intervals: [[1,3],[2,4]]  # optional, for adjustable
  arcs:
    - [p1, t1]  # place -> transition
    - [t1, p2]  # transition -> place
  initial_marking:
    p1: 1
  completion_markings:
    - {p3: 1}
  bounds:
    L: 10
    H: 100.0

Returns (tpn, L, H).
"""
from __future__ import annotations

import math
from fractions import Fraction
from typing import Any, Dict, List, Optional, Tuple

import yaml

class ExactTimeLoader(yaml.SafeLoader):
    pass

def exact_decimal(loader, node):
    return loader.construct_scalar(node)

ExactTimeLoader.add_constructor("tag:yaml.org,2002:float", exact_decimal)

from .tpn import Arc, AuthorizedRange, INF, Interval, Place, TPN, Transition


def _parse_endpoint(value: Any) -> object:
    if value == INF or (isinstance(value, str) and value.lower() in
                        {"inf", "infinity", "+inf", ".inf", "+.inf"}):
        return INF
    if not isinstance(value, (str, int, Fraction)) or type(value) is bool:
        raise ValueError("finite endpoints must retain their exact input representation")
    return Fraction(value)


def _parse_interval(raw: Any) -> Interval:
    """Parse [earliest, latest] list from YAML."""
    if not (isinstance(raw, (list, tuple)) and len(raw) == 2):
        raise ValueError(f"Interval must be [earliest, latest], got {raw!r}")
    earliest = Fraction(_parse_endpoint(raw[0]))
    latest = _parse_endpoint(raw[1])
    if not math.isinf(latest):
        latest = Fraction(latest)
    return Interval(earliest=earliest, latest=latest)


def parse_model(path: str) -> Tuple[TPN, int, Fraction]:
    """Parse a YAML model file.

    Returns:
        (tpn, L, H) where L is int label bound and H is float time horizon.
    """
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.load(f, Loader=ExactTimeLoader)

    return parse_data(data)


def parse_data(data):
    # Places
    place_names: List[str] = data.get("places", [])
    if any(type(n) is not str for n in place_names) or len(set(place_names)) != len(place_names):
        raise ValueError("invalid or duplicate place identifier")
    places: Dict[str, Place] = {name: Place(name=name) for name in place_names}

    # Transitions
    transitions: Dict[str, Transition] = {}
    for t_data in data.get("transitions", []):
        t_id = t_data["id"]
        if type(t_id) is not str or not t_id or t_id in transitions:
            raise ValueError("invalid or duplicate transition identifier")
        label: str = str(t_data.get("label", "") or "")
        is_fault = t_data.get("fault", False)
        is_adjustable = t_data.get("adjustable", False)
        if type(is_fault) is not bool or type(is_adjustable) is not bool:
            raise ValueError("fault and adjustable fields must be boolean")
        raw_range = t_data.get("authorized_range")
        authorized_range = None if raw_range is None else AuthorizedRange(
            *(_parse_endpoint(raw_range[k]) for k in ("l_min", "l_max", "u_min", "u_max")),
            resolution=_parse_endpoint(raw_range.get("resolution", "1/2")))

        raw_interval = t_data.get("interval", [0, INF])
        interval = _parse_interval(raw_interval)

        raw_admissible = t_data.get("admissible_intervals", None)
        if raw_admissible:
            admissible_intervals = tuple(
                _parse_interval(ri) for ri in raw_admissible
            )
        elif is_adjustable:
            # Default: current interval only
            admissible_intervals = (interval,)
        else:
            admissible_intervals = ()

        transitions[t_id] = Transition(
            name=t_id,
            label=label,
            is_fault=is_fault,
            is_adjustable=is_adjustable,
            interval=interval,
            admissible_intervals=admissible_intervals,
            authorized_range=authorized_range,
        )

    # Arcs
    arcs: List[Arc] = []
    for arc_data in data.get("arcs", []):
        if isinstance(arc_data, (list, tuple)) and len(arc_data) in (2, 3):
            arcs.append(Arc(*arc_data))
        elif isinstance(arc_data, dict):
            arcs.append(Arc(arc_data["from"], arc_data["to"], arc_data.get("weight", 1)))
        else:
            raise ValueError(f"Cannot parse arc: {arc_data!r}")

    # Initial marking
    raw_initial = data.get("initial_marking", {})
    initial_marking: Dict[str, int] = {
        p: v for p, v in raw_initial.items()
    }

    # Completion markings
    completion_markings: List[Dict[str, int]] = []
    for cm in data.get("completion_markings", []):
        completion_markings.append({p: v for p, v in cm.items()})

    # Bounds
    bounds = data.get("bounds", {})
    L = bounds.get("L", 10)
    H_raw = bounds.get("H", 100)
    H = _parse_endpoint(H_raw)

    if type(L) is not int or L < 0 or H == INF or H < 0:
        raise ValueError("L and H must be finite nonnegative bounds")
    tpn = TPN(
        places=places,
        transitions=transitions,
        arcs=arcs,
        initial_marking=initial_marking,
        completion_markings=completion_markings,
    )

    return tpn, L, H
