"""Stage2 control only: derive repeat IDs from immutable stage1 rows."""
import json,pathlib,sys,hashlib
p=pathlib.Path('.');sha=lambda b:hashlib.sha256(b).hexdigest()
ctl=json.load(open(p/'cycle_control/current.json'))
assert ctl['stage']==2 and ctl['workers']==1 and ctl['mem_gib']==8
regraw=(p/'registry.json').read_bytes();assert sha(regraw)==ctl['registry_sha256']=='590fce48cf21e0071a56c1f2dc72d4fe8f6295ffb88d4f68b2f6fabb1236dd2a'
reg=json.loads(regraw);by={r['task_id']:r for r in reg};assert len(by)==len(reg)==5778
rr=(p/'cycle_control/stage2_roster.json').read_bytes();assert sha(rr)==ctl['stage2_roster_sha256']
oldids=json.loads(rr);assert len(oldids)==len(set(oldids))==568 and set(oldids)<=by.keys()
def derive(i):
 r=by[i];assert r['experiment_group'] in ('INDEPENDENT_CONTROLLED','INDEPENDENT_HISTORICAL') and r['method']=='independent' and r['certificate_mode']=='FIRST_CERTIFICATE' and r['time_budget_s']==120 and not r['pair_id']
 return dict(r,task_id=sha(('cycle-stage2|'+i).encode()),first_task_id=i,time_budget_s=600)
rows=[derive(i) for i in oldids];assert len({r['task_id'] for r in rows})==len(rows)
need={r['task_id']:r for r in rows}
offset=ctl['offset'];assert type(offset) is int and 0<=offset<len(rows)
ids=[i for j in ctl['jobs'] for i in j]
assert 1<=len(ctl['jobs'])<=4 and all(0<len(j)<=15 for j in ctl['jobs'])
assert len(ids)==len(set(ids))==ctl['calls'] and set(ids)=={r['task_id'] for r in rows[offset:offset+ctl['calls']]}
assert ctl['reserved_worker_seconds']==602*len(ids) and 0<=ctl['actual_prior_seconds'] and ctl['actual_prior_seconds']+ctl['reserved_worker_seconds']<=43200
assert ctl['remaining_budget_seconds']==int(43200-ctl['actual_prior_seconds'])
i=int(sys.argv[1]); selected=[need[k] for k in ctl['jobs'][i]]
for r in selected:assert sha(pathlib.Path(r['path']).read_bytes())==r['input_sha256']
pathlib.Path(sys.argv[2]).write_text(json.dumps({'rows':selected},separators=(',',':')))
