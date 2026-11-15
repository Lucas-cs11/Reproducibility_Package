"""Read canonical manufacturing TPN JSON with exact rational endpoints."""
from fractions import Fraction
from src.model.tpn import TPN, Transition, Interval, Arc, Place

def from_canonical(model):
    def val(x):
        return None if x is None or x == 'inf' else Fraction(x)
    places={p['id']:Place(name=p['id']) for p in model['places']}
    transitions={}
    for t in model['transitions']:
        hi=val(t['latest'])
        transitions[t['id']]=Transition(name=t['id'],label=t['label'],is_fault=bool(t['fault']),
            is_adjustable=False,interval=Interval(val(t['earliest']),float('inf') if hi is None else hi))
    arcs=[]
    for t in model['transitions']:
        for p in t['inputs']: arcs.append(Arc(from_node=p,to_node=t['id']))
        for p in t['outputs']: arcs.append(Arc(from_node=t['id'],to_node=p))
    return TPN(places=places,transitions=transitions,arcs=arcs,
        initial_marking={p['id']:p['initial'] for p in model['places']},
        completion_markings=[dict(m) for m in model['finish_markings']])
