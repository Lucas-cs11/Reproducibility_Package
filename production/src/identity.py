"""Canonical mathematical identities, distinct from input file checksums."""
from fractions import Fraction
from dataclasses import asdict
import json, hashlib

def digest(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':'),default=str).encode()).hexdigest()

def iv(x):
    return str(x.earliest),str(x.latest)

def canonical(m,times=True):
    places=sorted(m.places)
    mark=lambda d: tuple(d.get(p,0) for p in places)
    return [places,sorted((n,t.label,t.is_fault,iv(t.interval) if times else None)
                          for n,t in m.transitions.items()),
            sorted((a.from_node,a.to_node,a.weight) for a in m.arcs if a.weight),
            mark(m.initial_marking),sorted(set(map(mark,m.completion_markings)))]

def model_hash(m):
    return digest(canonical(m))

def verification_hash(m,L,H,conditions="first-completion/word-duration"):
    return digest([model_hash(m),L,str(Fraction(str(H))),conditions])

def domains(m):
    return sorted((n,t.is_adjustable,sorted(set(map(iv,t.admissible_intervals or ()))),
                   {k:str(Fraction(str(v))) for k,v in asdict(t.authorized_range).items()}
                   if t.authorized_range else None) for n,t in m.transitions.items())

def adjustment_problem_hash(m,L,H,objective='O0',task='AlwaysTrue'):
    return digest([verification_hash(m,L,H),domains(m),objective,task])

def run_hash(problem,version,budget,solver,environment):
    return digest([problem,version,budget,solver,environment])
