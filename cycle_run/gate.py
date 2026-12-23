"""Fail-closed receipt gate, independent replays, exact roster and LP invocation accounting."""
from fractions import Fraction
from pathlib import Path
from collections import Counter,defaultdict
import hashlib,json,sys
from independent.replay import replay as _replay
from functools import lru_cache
@lru_cache(maxsize=100000)
def cached_replay(path, seq):return _replay(path,seq)
def replay(path,seq):return cached_replay(str(path),tuple(seq))
def hjson(d):return hashlib.sha256(json.dumps(d,sort_keys=True,separators=(',',':'),default=str).encode()).hexdigest()
def norm(x):return None if x is None else tuple(map(Fraction,x))

def require(b,s):
    if not b:raise ValueError(s)
def signature(w,m):
    ks=('normal','fault','word') if m=='independent' else ('sigma_N','sigma_F','phi')
    return tuple(w[k] for k in ks),tuple(map(Fraction,w['overlap']))
def receipt(x,r):
    name=r['task_id'];method=r['method'];v=x.get('verdict');raw=x.get('raw')
    for k in ('task_id','experiment_group','method','configuration_id','evaluation_id','input_sha256','L','H','source_manifest_sha256','time_budget_s','path','canonical_model_hash','verification_hash','certificate_mode'):
        require(x.get(k)==r.get(k),f'{name}: identity {k}')
    for k in ('run_id','environment_digest','driver_digest','attempt','time_budget_s','memory_budget_bytes','wall_time_seconds','execution_status'):
        require(k in x,f'{name}: missing {k}')
    require(x['attempt']>=1 and x['wall_time_seconds']>=0 and hashlib.sha256(Path(r['path']).read_bytes()).hexdigest()==r['input_sha256'],f'{name}: invalid timing or actual input hash')
    status=x['execution_status']
    if status in ('WALL_TIMEOUT','RSS_LIMIT'):
        require(v=='INC' and not x['complete'] and x.get('inconclusive_reason')==status and raw is None and x.get('lp_calls') is None,f'{name}: invented timeout proof/count')
        require(r['experiment_group']!='SMOKE' or r.get('expected') not in ('VER','AMB'),f'{name}: smoke determinate case timed out')
        return 'INC'
    require(status=='RETURNED',f'{name}: infrastructure/implementation error {status}')
    require(v in ('VER','AMB','INC') and isinstance(raw,dict) and raw.get('result')==v,f'{name}: verdict mismatch')
    m=method;complete=x['complete'];ck='complete' if m=='independent' else 'enumeration_complete'
    require(type(complete) is bool and raw.get(ck) is complete,f'{name}: completeness mismatch')
    require(raw.get('certificate_mode')==r.get('certificate_mode'),f'{name}: mode')
    w=raw.get('pairs') if m=='independent' else raw.get('certificates')
    require(isinstance(w,list) and (v=='AMB')==bool(w),f'{name}: missing/false witness')
    require(v!='VER' or (complete and not raw.get('cutoff') and not raw.get('unresolved') and not raw.get('pending') and not raw.get('inconclusive_reason') and (m!='independent' or raw.get('finite_basis')=='FRONTIER_EXHAUSTION')),f'{name}: incomplete VER')
    require(v!='INC' or (not complete and bool(raw.get('cutoff') or raw.get('unresolved') or raw.get('inconclusive_reason'))),f'{name}: unsupported INC')
    if r['experiment_group']=='SMOKE' and r.get('expected') in ('VER','AMB','INC'):
        require(v==r['expected'],f'{name}: expected {r["expected"]}, got {v}')
    for z in w:
        (n,f,word),(lo,hi)=signature(z,m);a,b=replay(r['path'],n),replay(r['path'],f)
        require(a and b and not a['fault'] and b['fault'] and a['word']==b['word']==tuple(word) and (lo,hi)==(max(a['interval'][0],b['interval'][0]),min(a['interval'][1],b['interval'][1])) and lo<=hi,f'{name}: independent witness replay')
    # For complete-set mode, AMB can be correct with partial enumeration, but cannot be used as a complete certificate set.
    logical=[signature(z,m) for z in w]
    keys=[hjson(z) for z in logical]
    require(len(set(keys))==len(keys),f'{name}: duplicate certificate')
    if m=='independent':require(x['lp_calls'] is None,f'{name}: independent LP')
    else:
        st=raw.get('stats',{});top=st.get('topology')
        require(isinstance(top,dict) and top['states']==st['scg_classes'] and top['edges']==st['scg_edges'],f'{name}: topology receipt')
        require(sum(top['enabled_histogram'].values())==top['states'] and sum(top['marginal_overlap'].values())==top['coenabled_pairs'],f'{name}: topology denominator')
        require(top['status'] in ('COMPLETE_SCG','PARTIAL_SCG'),f'{name}: topology status')
        require(top['status']!='PARTIAL_SCG' or v=='INC',f'{name}: truncated SCG verdict')
        ledger=st.get('pair_audit',[]);hook=st.get('hook',{})
        require(type(st.get('lp_calls')) is int and x['lp_calls']==st['lp_calls']==hook.get('min',-1)+hook.get('max',-1)==2*len(ledger),f'{name}: LP count')
        require(st.get('terminal_pairs')==len(ledger) and hook['min']==hook['max']==len(ledger),f'{name}: pair/min/max count')
        require(len({z['pair_id'] for z in ledger})==len(ledger),f'{name}: duplicate pair IDs')
        for z in ledger:
            require(sorted(c['direction'] for c in z['calls'])==['max','min'],f'{name}: LP directions')
            require(z['decision'] in ('EMPTY','POINT','INTERVAL','INC'),f'{name}: unknown exact decision')
            require(z['decision']!='INC' or bool(raw.get('unresolved')),f'{name}: hidden exact unknown')
            if r.get('canonical_model_hash'):require(z['model_id']==r['canonical_model_hash'],f'{name}: pair model identity')
            require(z['pair_id']==hjson([z['model_id'],str(Fraction(r['H'])),z['normal'],z['fault']]),f'{name}: pair digest')
            if 'constraints' in z:require(hjson(z['constraints'])==z['constraint_digest'],f'{name}: constraint digest')
            if z['decision']!='INC':
                a,b=replay(r['path'],z['normal']),replay(r['path'],z['fault'])
                require(a and b and not a['fault'] and b['fault'] and a['word']==b['word'],f'{name}: pair history replay')
                require(a['interval']==norm(z['normal_interval']) and b['interval']==norm(z['fault_interval']),f'{name}: pair interval mismatch')
                lo,hi=max(a['interval'][0],b['interval'][0]),min(a['interval'][1],b['interval'][1])
                exact=(lo,hi) if lo<=hi else None
                require(norm(z['exact_interval'])==exact and z['exact_feasible']==(exact is not None),f'{name}: exact pair decision mismatch')
        require(st.get('exact_pair_checks')==sum(z['decision']!='INC' for z in ledger),f'{name}: exact count')
    return v
def gate(plan,files):
    need={r['task_id']:r for r in plan};require(len(need)==len(plan),'duplicate plan task')
    got={p.stem:p for p in files};require(len(got)==len(files) and got.keys()==need.keys(),f'roster mismatch missing={len(need.keys()-got.keys())} extra={len(got.keys()-need.keys())}')
    counts=Counter();agree=defaultdict(set);environment=defaultdict(set);drivers=set();runs=set();sets=defaultdict(list)
    for tid,r in need.items():
        x=json.loads(got[tid].read_text());v=receipt(x,r)
        counts[v]+=1;counts['calls']+=1;counts['worker_seconds']+=x['wall_time_seconds'];drivers.add(x['driver_digest']);runs.add(x['run_id'])
        if x['lp_calls'] is not None:counts['lp_calls']+=x['lp_calls']
        if v!='INC':agree[r['configuration_id']].add(v)
        if r['certificate_mode']=='COMPLETE_SET' and x['complete'] and r.get('pair_id'):
            m=r['method'];sets[r['pair_id']].append({hjson(signature(z,m)) for z in x['raw']['certificates']})
        environment[r.get('evaluation_id') or tid].add(x['environment_digest'])
    require(all(len(v)<=1 for v in agree.values()),'opposite determinate verdicts');require(all(len(v)<2 or v[0]==v[1] for v in sets.values()),'complete pair set disagreement');require(len(drivers)==1 and len(runs)==1,'mixed driver/run in shard')
    require(all(len(v)==1 for v in environment.values()),'pair environment mismatch')
    return dict(counts)
if __name__=='__main__':
    plan=json.loads(Path(sys.argv[1]).read_text())['rows'];root=Path(sys.argv[2]);result=gate(plan,list(root.glob('*.json')))
    print(json.dumps(result,sort_keys=True))
