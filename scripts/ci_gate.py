"""Fail-closed correctness admission for frozen A1 regression receipts."""
import argparse,csv,hashlib,json
from collections import Counter,defaultdict
from fractions import Fraction
from pathlib import Path

def require(ok,msg):
    if not ok: raise ValueError(msg)

def plan_rows(plan): return json.loads(Path(plan).read_text())['rows']
def keypair(raw,m):
    return (raw.get('pairs') if m=='independent' else raw.get('certificates'))
def signature(w,m):
    n,f,p=(('normal','fault','word') if m=='independent' else ('sigma_N','sigma_F','phi'))
    lo,hi=map(Fraction,w['overlap']); require(0<=lo<=hi,'invalid witness time interval')
    return (tuple(w[n]),tuple(w[f]),tuple(w[p]),lo,hi)

def gate(out,groups,limit=None,plan=Path('manifests/frozen_test_plan.json')):
    from independent.replay import replay
    modes=('proposed','reference','independent')
    full=plan_rows(plan); groups=set(groups)
    require(groups and groups<={r['group'] for r in full}-{'adjustment'},'unknown/adjustment group')
    rows=[r for r in full if r['group'] in groups][:limit]
    need={f'{r["id"]}.{m}.json':(r,m) for r in rows for m in modes}
    got={p.name:p for p in Path(out).glob('*.json')}
    require(rows and len(need)==3*len(rows),'empty or duplicate frozen inputs')
    require(need.keys()==got.keys(),f'missing={sorted(need.keys()-got.keys())}, extra={sorted(got.keys()-need.keys())}')
    for r in rows:
        require(hashlib.sha256(Path(r['path']).read_bytes()).hexdigest()==r['digest'],f'{r["id"]}: actual input digest')
    source_digest=hashlib.sha256(Path("manifests/ci.sha256").read_bytes()).hexdigest()
    counts=Counter(); agree=defaultdict(set); pairs=defaultdict(list)
    for name,(r,m) in need.items():
        x=json.loads(got[name].read_text()); raw=x.get('raw',{}); v=x.get('verdict'); complete=x.get('complete')
        want={'manufacturing_before':'AMB','manufacturing_after':'VER'}.get(r['id'],r.get('expected'))
        require(all(x.get(k)==r[k] for k in ('id','group','digest')) and x.get('mode')==m,f'{name}: receipt identity')
        require(x.get('source_digest')==source_digest,f'{name}: wrong frozen source digest')
        require(x.get('execution_status')=='RETURNED' and v in ('VER','AMB','INC') and raw.get('result')==v,f'{name}: failed execution or invalid verdict')
        require(type(complete) is bool and raw.get('complete' if m=='independent' else 'enumeration_complete') is complete,f'{name}: incomplete or mismatched receipt')
        require(want not in ('VER','AMB') or v==want,f'{name}: expected {want}, got {v}')
        require(v!='VER' or (complete and not raw.get('unresolved') and not raw.get('cutoff') and not raw.get('pending') and not raw.get('inconclusive_reason') and (m!='independent' or raw.get('finite_basis')=='FRONTIER_EXHAUSTION')),f'{name}: incomplete VER')
        w=keypair(raw,m); require(isinstance(w,list),f'{name}: missing witness list')
        require((v=='AMB')==bool(w),f'{name}: witness/decision mismatch')
        require(v!='INC' or (want=='TERMINATION_BOUNDARY' and not complete and bool(raw.get('cutoff') or raw.get('unresolved') or raw.get('inconclusive_reason'))),f'{name}: unexpected/unsupported INC')
        if m!='independent':
            st=raw.get('stats',{}); hook=st.get('hook',{}); audit=st.get('pair_audit',[])
            require(type(st.get('lp_calls')) is int and st['lp_calls']==hook.get('min',-1)+hook.get('max',-1)==sum(len(z['calls']) for z in audit),f'{name}: LP accounting mismatch')
        sig={signature(z,m) for z in w}
        require(len(sig)==len(w),f'{name}: duplicate witness')
        for n,f,word,lo,hi in sig:
            a,b=replay(r['path'],n),replay(r['path'],f)
            require(a and b and not a['fault'] and b['fault'] and a['word']==b['word']==word and (lo,hi)==(max(a['interval'][0],b['interval'][0]), min(a['interval'][1],b['interval'][1])),f'{name}: independent replay mismatch')
        if complete: pairs[r['id']].append(sig)
        counts[v]+=1
        if v!='INC': agree[r['id']].add(v)
    require(all(len(v)<=1 for v in agree.values()),'opposite determinate verdicts')
    require(all(all(s==sets[0] for s in sets) for sets in pairs.values()),'complete witness set conflict')
    return dict(inputs=len(rows),calls=len(need),counts=dict(counts))

def adjustment_gate(out,plan=Path('manifests/frozen_test_plan.json')):
    out=Path(out); rows=[r for r in plan_rows(plan) if r['group']=='adjustment']
    domains={(r['id'],tuple(map(str,a)),tuple(map(str,b))) for r in rows for a in r['domain']['a'] for b in r['domain']['b']}
    actual=list(csv.DictReader((out/'adjustment_results.csv').open()))
    keys=[(r['id'],tuple(map(str,json.loads(r['a']))),tuple(map(str,json.loads(r['b'])))) for r in actual]
    require(len(keys)==len(domains) and set(keys)==domains,'missing/duplicate adjustment rows')
    require(all(x['verification_agrees']=='True' and x['verdict']==x['independent'] and x['verdict'] in ('VER','AMB') and x['gate']==x['independent_gate'] for x in actual),'adjustment verdict or task constraint conflict')
    validations=json.loads((out/'input_validation.json').read_text())
    require(validations and all(x.get('passed') is True for x in validations),'input validation failed')
    repairs=json.loads((out/'selected_repairs.json').read_text()); need={(r['id'],b) for r in rows for b in ('repair','exhaustive_repair')}; got={(r['id'],r['backend']) for r in repairs}
    require(len(repairs)==len(need) and got==need,'missing or duplicate backend receipt')
    require(all(r['status'] in ('SUCCESS','FAILURE') and (r['status']!='SUCCESS' or (r['independent']=='VER' and str(r['retained'])=='True')) for r in repairs),'unresolved or unsupported adjustment')
    return dict(inputs=len(rows),candidate_checks=len(actual),backend_checks=len(repairs))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('output');p.add_argument('--groups',nargs='+');p.add_argument('--limit',type=int);p.add_argument('--adjustment',action='store_true');a=p.parse_args()
    print(json.dumps(adjustment_gate(a.output) if a.adjustment else gate(Path(a.output),a.groups,a.limit),sort_keys=True))
