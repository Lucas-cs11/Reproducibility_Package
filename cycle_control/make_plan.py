import json, pathlib, sys, hashlib
p=pathlib.Path('.')
regraw=(p/'registry.json').read_bytes()
ctl=json.load(open(p/'cycle_control/current.json'))
assert hashlib.sha256(regraw).hexdigest()==ctl['registry_sha256']
registry=json.loads(regraw); by={r['task_id']:r for r in registry};assert len(by)==len(registry)
allids=[i for job in ctl['jobs'] for i in job]
assert len(set(allids))==len(allids)==ctl['calls'] and set(allids)<=by.keys()
assert sum(by[i]['time_budget_s']+2 for i in allids)==ctl['reserved_worker_seconds']
assert ctl['reserved_worker_seconds']<=ctl['remaining_budget_seconds']
assert 1<=len(ctl['jobs'])<=4 and ctl['workers'] in (1,2)
i=int(sys.argv[1]); rows=[by[t] for t in ctl['jobs'][i]]
for r in rows:assert hashlib.sha256(pathlib.Path(r['path']).read_bytes()).hexdigest()==r['input_sha256']
for j in ctl['jobs']:
    pairs={}
    for pos,x in enumerate(j):
        k=by[x]['pair_id']
        if k:pairs.setdefault(k,[]).append(pos)
    assert all(len(pp)==2 and pp[1]==pp[0]+1 for pp in pairs.values())
pathlib.Path(sys.argv[2]).write_text(json.dumps({'rows':rows},separators=(',',':')))
