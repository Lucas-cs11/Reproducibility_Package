"""Exact candidate, task-preservation, parser and fault-injection integration controls."""
from copy import deepcopy
from dataclasses import asdict
from fractions import Fraction as F
from itertools import product
from pathlib import Path
import csv,json,sys
import tempfile
from unittest.mock import patch

from independent.absolute_dbm import verify as independent
from independent.replay import replay
from src.model.parser import parse_data,parse_model
from src.model.tpn import Interval
from src.verifier import verify
from src.exact_confirmation import lp_solver
from src.repair.algorithm import repair
from src.repair.task_constraint import ExactCriticalSequencePreservation,ReferenceBehaviorSet

def load(path):
    return json.loads(Path(path).read_text())

def check_candidate(path, candidate, L, H, before, gate, reference):
    result=verify(candidate,L,H,complete_set=True)
    external=independent(path,max_nodes=150)
    agreement=result["result"]==external["result"]
    checked=gate.evaluate(candidate,before,reference) if gate else None
    wanted=all(replay(path, seq) is not None for seq in (*reference.normal_sequences,*reference.fault_sequences)) if gate else None
    return dict(verdict=result["result"],independent=external["result"],verification_agrees=agreement,
                gate=checked.passed if checked is not None else None, independent_gate=wanted,
                cache_hit=checked.metrics["task_cache_hit"] if checked else None)

def adjustment(rows,tmp):
    outcomes=[]
    for row in rows:
        source=load(row["path"])
        model,L,H=parse_data(source)
        b=verify(model,L,H,complete_set=True)
        reference=ReferenceBehaviorSet.from_verification(b,model,H,row["id"],L) if b["result"]=="AMB" else None
        gate=ExactCriticalSequencePreservation(reference) if reference else None
        verifier=lambda n:verify(n,L,H,complete_set=True)
        strategy=repair(model,b["certificates"],L,H,initial_analysis=b,verifier_fn=verifier,task_constraint=gate,
                        reference_model=model,metadata=reference)
        for a,bounds in product(row["domain"]["a"],row["domain"]["b"]):
            data=deepcopy(source)
            for t in data["transitions"]:
                if t["id"]=="a":t["interval"]=a
                elif t["id"]=="b":t["interval"]=bounds
            path=tmp/"candidate.json"
            path.write_text(json.dumps(data))
            n,_,_=parse_data(data)
            outcome=check_candidate(path,n,L,H,model,gate,reference)
            outcomes.append(dict(id=row["id"],a=json.dumps(a),b=json.dumps(bounds),
                                 repair_implementation_status=strategy.status,**outcome))
    return outcomes

def invalid_models():
    data=load("tests/regression/weighted_update.json")
    changes={
        "fractional_weight":lambda m:m["arcs"][0].__setitem__(2,1.5),
        "negative_weight":lambda m:m["arcs"][0].__setitem__(2,-1),
        "bool_weight":lambda m:m["arcs"][0].__setitem__(2,True),
        "repeated_arc":lambda m:m["arcs"].append(m["arcs"][0][:]),
        "undeclared_place":lambda m:m["arcs"][0].__setitem__(0,"undeclared"),
        "fractional_tokens":lambda m:m["initial_marking"].update(p=1.5),
        "negative_tokens":lambda m:m["initial_marking"].update(p=-1),
        "fractional_H_text_ok":lambda m:m["bounds"].update(H="13/7"),
        "fractional_L":lambda m:m["bounds"].update(L=0.5),
        "zero_weight_ok":lambda m:m["arcs"][0].__setitem__(2,0),
    }
    result=[]
    for name,change in changes.items():
        m=deepcopy(data)
        change(m)
        try:
            parse_data(m)
            status="ACCEPT"
        except (ValueError,TypeError):
            status="REJECT"
        result.append(dict(case=name,result=status,passed=(status=="ACCEPT")==name.endswith("_ok")))
    return result

def main(out):
    out.mkdir()
    rows=[r for r in load("manifests/frozen_test_plan.json")["rows"] if r["group"]=="adjustment"]
    with tempfile.TemporaryDirectory() as tmp:
        adjusted=adjustment(rows,Path(tmp))
    with (out/"adjustment_results.csv").open("w",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=list(adjusted[0]))
        writer.writeheader()
        writer.writerows(adjusted)
    for name,results in (("input_validation",invalid_models()),):
        (out/f"{name}.json").write_text(json.dumps(results,indent=2,default=str)+"\n")

if __name__=="__main__":
    main(Path(sys.argv[1]))
