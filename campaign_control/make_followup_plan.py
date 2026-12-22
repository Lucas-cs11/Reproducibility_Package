"""Regenerate exact first-stage task identity; only approved WALL_TIMEOUT continuation budget changes."""
import json,pathlib,sys
from make_plan import read,task,digest
r=pathlib.Path('campaign_registry')
c=json.loads(pathlib.Path('campaign_control/stage2.json').read_text())
assert c['protocol']=='bounded-followup-v1' and c['calls']==9
assert c['reserved_worker_seconds']==602*c['calls']<=24*3600
cfg={x['configuration_id']:x for x in read(r/'configurations.csv.gz')}
assert len(cfg)==5589
allrows=[x for j in c['jobs'] for x in j['rows']]
assert len(allrows)==len({x['task_id'] for x in allrows})==9
for j in c['jobs']:
 assert digest(j['rows'])==j['plan_sha256']
 for x in j['rows']:
  orig=task(cfg[x['configuration_id']],'A3','independent')
  assert x==dict(orig,time_budget_s=600)
rows=c['jobs'][int(sys.argv[1])]['rows']
pathlib.Path(sys.argv[2]).write_text(json.dumps(dict(rows=rows),separators=(',',':')))
