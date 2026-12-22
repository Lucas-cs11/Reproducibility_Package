from pathlib import Path
from contextlib import redirect_stdout
from unittest.mock import patch
from types import SimpleNamespace as NS
from copy import deepcopy
import sys,json,csv,io
from src.model.parser import parse_data,parse_model
from src.verifier import verify
from src.identity import *
from src.repair.integrity import complete,accept_candidate,BLOCK
from src.repair.task_constraint import ReferenceBehaviorSet,ExactCriticalSequencePreservation
from src.exact_confirmation import a1
from interval_adjustment import run_case as rc
out=Path(sys.argv[1]);out.mkdir(exist_ok=True)
def save(name,rows):
    with (out/(name+'.csv')).open('w') as f:
        w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
    assert all(x['passed'] for x in rows),[x for x in rows if not x['passed']]
def load(name):
    return json.loads(Path('tests/regression/'+name+'.json').read_text())
def ids(d):
    m,l,h=parse_data(d)
    return [model_hash(m),verification_hash(m,l,h),adjustment_problem_hash(m,l,h)]
d=load('weighted_update')
rows=[]
for name,fn,expect in [
 ('weight',lambda x:x['arcs'][0].__setitem__(2,3),'111'),
 ('output',lambda x:x['arcs'][1].__setitem__(2,2),'111'),
 ('initial',lambda x:x['initial_marking'].update(p=4),'111'),
 ('completion',lambda x:x['completion_markings'][0].update(p=1),'111'),
 ('time',lambda x:x['transitions'][0].update(interval=[1,2]),'111'),
 ('fault',lambda x:x['transitions'][0].update(fault=True,label=''),'111'),
 ('label',lambda x:x['transitions'][0].update(label='y'),'111'),
 ('L',lambda x:x['bounds'].update(L=2),'011'),('H',lambda x:x['bounds'].update(H=4),'011'),
 ('domain',lambda x:x['transitions'][0].update(adjustable=True,admissible_intervals=[[0,2]]),'001'),
 ('order',lambda x:x['arcs'].reverse(),'000'),('rational',lambda x:x['transitions'][0].update(interval=['2/2','1.0']),'000'),
 ('zero',lambda x:x['arcs'].pop(),'000'),('repeat',lambda x:None,'000')]:
    base=deepcopy(d)
    if name=='zero':base['arcs'][-1][2]=0
    v=deepcopy(base);fn(v)
    before,after=ids(base),ids(v)
    got=''.join(str(int(a!=b)) for a,b in zip(before,after))
    rows.append(dict(name=name,expected=expect,actual=got,before=before,after=after,passed=got==expect))
save('model_identity_tests',rows)
net,l,h=parse_model('tests/regression/R04.json')
def solve(m):return verify(m,l,h,complete_set=True)
ok=solve(net)
rows=[]
for method,backend in [('cpgld','repair'),('coquand','global_constraint_repair'),('exhaustive','exhaustive_repair')]:
 for name,delta in [('good',{}),('partial',dict(enumeration_complete=False)),('missing',{}),
     ('frontier',dict(unresolved=['x'])),('first',dict(certificate_mode='FIRST_CERTIFICATE')),
     ('empty',dict(certificates=[])),('ver',dict(result='VER',enumeration_complete=False)),
     ('inc',dict(result='INC')),('initial_timeout',{}),('candidate_timeout',{}),('final_partial',{}),
     ('candidate_partial',{}),('bad_cert',dict(certificates=[{}]))]:
    event=dict(ok,**delta)
    if name=='missing':del event['enumeration_complete']
    accepted=name in ('good','candidate_timeout','candidate_partial','final_partial')
    def mock_backend(*a,**kw):
        if name=='candidate_timeout':raise rc._Timeout()
        if name=='candidate_partial':
            bad=kw['verifier_fn'](net)
            assert not complete(bad)
        return dict(status='SUCCESS',modified_tpn=net) if method=='coquand' else NS(status='SUCCESS',iterations=1,candidates_evaluated=1,solve_status=None,repaired_tpn=net)
    if method=='coquand' and name=='candidate_partial':continue
    stream=io.StringIO()
    with patch.object(rc,'generate_rmt_fms',return_value=(net,l,int(h))),patch.object(rc,'verify',side_effect=[
        rc._Timeout() if name=='initial_timeout' else event,dict(ok,enumeration_complete=False),dict(ok,enumeration_complete=False)]),patch.object(rc,backend,side_effect=mock_backend) as spy,patch.object(sys,'argv',['run',method,'test',json.dumps(dict.fromkeys(rc.PARAM_FIELDS,1)),str(l),str(h)]),redirect_stdout(stream):
        rc.main()
    row=json.loads(stream.getvalue())
    rows.append(dict(method=method,case=name,calls=spy.call_count,status=row['status'],passed=spy.call_count==int(accepted) and row['status']!='VERIFIED_SUCCESS'))
save('enumeration_gate_tests',rows)
rows=[]
for case in ['R04','R03_12']:
    m,_,H=parse_model('tests/regression/'+case+'.json')
    for name,res in [('unknown',NS(status=4,message='unknown')),('infeasible',NS(status=2,message='none')),
       ('timeout',TimeoutError()),('nan',NS(status=0,fun=float('nan'),message='bad')),
       ('point',NS(status=0,fun=0,x=[0],message='zero'))]:
        kw={'side_effect':res} if isinstance(res,Exception) else {'return_value':res}
        with patch.object(a1.optimize,'linprog',**kw) as spy:
            x=verify(m,1,H,complete_set=True) if case=='R04' else None
            stats=dict(lp_calls=0,exact_pair_checks=0)
            pair=a1.check(m,('normal','a'),('fault','b'),H,stats,[])
            rows.append(dict(case=case,injection=name,count=spy.call_count,status=stats['pair_audit'][0]['consistency'],
                    passed=(pair is not None)==(case=='R04') and spy.call_count==(4 if x else 2)))
with patch.object(a1,'path_bounds',side_effect=TimeoutError()):
    x=solve(net)
    rows.append(dict(case='R04',injection='exact_timeout',count=x['stats']['lp_calls'],status=x['result'],passed=x['result']=='INC' and not x['enumeration_complete']))
save('numeric_injections',rows)
raw=load('R04')
for t in raw['transitions'][2:]:
    t.update(adjustable=True,admissible_intervals=[[1,1],[3,3],[13,13]])
raw['transitions'][2]['authorized_range']=dict(l_min=1,l_max=2,u_min=1,u_max=2,resolution='1/2')
m,l,h=parse_data(raw)
ref=ReferenceBehaviorSet.from_verification(solve(m),m,h,'test',l)
gate=ExactCriticalSequencePreservation(ref)
def preserve(x):return gate.evaluate(x,m,ref).passed
rows=[]
def attempt(name,m,changes,expected,check=solve,task=preserve):
    seen=[]
    def wrapped(x):
        a=check(x);seen.append((model_hash(x),a['result'],a['enumeration_complete']));return a
    result=accept_candidate(m,changes,wrapped,task)
    rows.append(dict(case=name,model=model_hash(m),changes=changes,expected=expected,actual=result,verified=seen,passed=result==expected))
for name,changes,want in [('single',{'a':[1,1]},'VER'),('multi',{'a':[1,1],'b':[3,3]},'VER'),
    ('locked',{'normal':[2,2]},'UNAUTHORIZED'),('lower',{'a':[0,1]},'UNAUTHORIZED'),
    ('upper',{'a':[2,4]},'UNAUTHORIZED'),('inverse',{'a':[2,1]},'INVALID_INTERVAL'),
    ('discrete',{'b':[2,2]},'UNAUTHORIZED'),('continuous',{'a':[1.5,1.5]},'VER'),
    ('boundary',{'a':[2,2]},'AMB'),('grid',{'a':[1.25,1.25]},'UNAUTHORIZED'),
    ('false_VER',{'b':[5,5]},'UNAUTHORIZED'),('normal_lost',{'a':[13,13]},'TASK_FAILED'),
    ('fault_lost',{'b':[13,13]},'TASK_FAILED')]:
    attempt(name,m,changes,want)
attempt('incomplete',m,{'a':[1,1]},BLOCK,lambda x:dict(solve(x),enumeration_complete=False))
attempt('task',m,{'a':[1,1]},'TASK_FAILED',task=lambda x:False)
other=deepcopy(raw);other['transitions'].append(dict(id='c',label='x',interval=[1,1]))
other['places'].append('w')
other['transitions'].append(dict(id='f2',label='',fault=True,interval=[0,0]))
other['arcs'] += [['p','f2',1],['f2','w',1],['w','c',1],['c','z',1]]
other['transitions'][2]['interval']=[2,2]
other=parse_data(other)[0]

assert [c.sigma_F for c in solve(other)['certificates']]==[('fault','b')]
attempt('new_ambiguity',other,{'a':[1,1]},'AMB',task=lambda x:True)
loop=load('zero_loop');loop['transitions'][0].update(adjustable=True,interval=[1,1],admissible_intervals=[[0,0],[2,2]])
loop['transitions'].append(dict(id='bad',label='',fault=True,interval=[0,0]))
loop['places'].append('extra')
loop['transitions'].append(dict(id='fx',label='x',interval=[0,0]))
loop['arcs'] += [['p','bad',1],['bad','extra',1],['extra','fx',1],['fx','z',1]]
loop=parse_data(loop)[0]
def cycles(x):return verify(x,1,3,budget=15,complete_set=True)
attempt('zero_cycle',loop,{'repeat':[0,0]},BLOCK,cycles,lambda x:True)
attempt('new_earliest',loop,{'repeat':[2,2]},'AMB',cycles,lambda x:True)
attempt('cache_switch',m,{'b':[13,13]},'TASK_FAILED')
attempt('undefined_mixed',m,{'a':[1,1],'b':[3,3],'undeclared':[0,0]},'UNAUTHORIZED')
attempt('unknown_only',m,{'undeclared':[0,0]},'UNAUTHORIZED')
attempt('invalid_shape',m,{'b':'33'},'INVALID_INTERVAL')
assert all(not x['verified'] for x in rows if x['actual'] in ('UNAUTHORIZED','INVALID_INTERVAL'))
save('authorization_tests',rows)
rows=[]
for t,v,want in [('a',1,True),('a',13,False),('a',1,True),('b',13,False)]:
    from src.model.tpn import Interval
    n=m.copy_with_interval(t,Interval(v,v))
    a=gate.evaluate(n,m,ref)
    rows.append(dict(name=t,value=v,model=model_hash(n),hit=a.metrics['task_cache_hit'],passed=a.passed==want))
save('cache_isolation_tests',rows)
