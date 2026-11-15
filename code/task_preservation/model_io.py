"""Read the model representation stored in task-preservation certificates."""
from fractions import Fraction
from src.model.tpn import TPN,Transition,Interval,Arc,Place

def from_experiment_model(data):
    places={name:Place(name=name) for name in data['places']}
    transitions={}
    for name,t in data['transitions'].items():
        transitions[name]=Transition(name=name,label=t['label'],is_fault=bool(t['is_fault']),
          is_adjustable=bool(t['is_adjustable']),interval=Interval(Fraction(t['interval'][0]),Fraction(t['interval'][1])))
    return TPN(places=places,transitions=transitions,
      arcs=[Arc(from_node=a,to_node=b) for a,b in data['arcs']],
      initial_marking=dict(data['initial_marking']),
      completion_markings=[dict(m) for m in data['completion_markings']])
