"""Check selected repairs against exhaustive independent discrete candidate evidence."""
import csv,json,sys
from pathlib import Path
from src.model.parser import parse_data
from src.identity import iv,model_hash
from src.repair.algorithm import repair
from src.repair.exhaustive import exhaustive_repair
from src.repair.integrity import authorized,complete
from src.repair.task_constraint import ReferenceBehaviorSet,ExactCriticalSequencePreservation
from src.verifier import verify
from unittest.mock import patch
from scipy import optimize
from copy import deepcopy
from independent.absolute_dbm import verify as oracle
from independent.replay import replay
import tempfile
out=Path(sys.argv[1])
decisions=list(csv.DictReader(open(out/'adjustment_results.csv')))
rows=[]
for row in json.load(open('manifests/frozen_test_plan.json'))['rows']:
    if row['group']!='adjustment':continue
    data=json.load(open(row['path']))
    net,L,H=parse_data(data)
    def v(n):return verify(n,L,H,complete_set=True)
    initial=v(net)
    if not complete(initial,True): raise ValueError(row)
    ref=ReferenceBehaviorSet.from_verification(initial,net,H,row['id'],L)
    gate=ExactCriticalSequencePreservation(ref)
    cases=[z for z in decisions if z['id']==row['id']]
    assert len(cases)==9
    for z in cases:
        changed=deepcopy(data)
        for t in changed['transitions']:
            if t['id'] in ('a','b'):
                key=t['id']
                target=json.loads(z[key])
                assert target in row['domain'][key] and target in t['admissible_intervals']
                t['interval']=target
        assert authorized(net,parse_data(changed)[0])
        assert z['gate']==z['independent_gate'] and z['verification_agrees']=='True'
    for backend in (repair,exhaustive_repair):
        calls=[]
        real=optimize.linprog
        def tracked(*a,**kw):
            calls.append(int(a[0][-1]))
            return real(*a,**kw)
        with patch.object(optimize,'linprog',tracked):
            r=backend(net,initial['certificates'],L,H,initial_analysis=initial,verifier_fn=v,task_constraint=gate,reference_model=net,metadata=ref)
        result=dict(id=row['id'],backend=backend.__name__,status=r.status,min_calls=calls.count(1),max_calls=calls.count(-1))
        if r.status=='SUCCESS':
            fixed=r.repaired_tpn
            assert authorized(net,fixed)
            item=next(x for x in cases if all(tuple(json.loads(x[k]))==iv(fixed.transitions[k].interval) for k in ('a','b')))
            assert item['independent']=='VER' and item['independent_gate']=='True'
            result.update(model=model_hash(fixed),a=item['a'],b=item['b'],independent=item['independent'],retained=item['independent_gate'])
        rows.append(result)
(out/'selected_repairs.json').write_text(json.dumps(rows,indent=2))
