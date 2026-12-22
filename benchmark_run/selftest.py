"""Actual returned smoke receipts + negative mutations and real resource-kill tests."""
from copy import deepcopy
from pathlib import Path
import json,sys,tempfile,hashlib
from benchmark_run.gate import receipt,gate
from benchmark_run.dispatch import run_one,environment
def main():
 plan=json.loads(Path(sys.argv[1]).read_text())['rows'];data=Path(sys.argv[2]);out=Path(sys.argv[3]);out.mkdir(parents=True)
 rows={r['task_id']:r for r in plan}
 allx={p.stem:json.loads(p.read_text()) for p in data.glob('*.json')}
 v=next(x for x in allx.values() if x['verdict']=='VER' and x['method']=='proposed')
 a=next(x for x in allx.values() if x['verdict']=='AMB' and x['method']=='proposed' and x['raw']['stats']['lp_calls']>0)
 inc=next(x for x in allx.values() if x['verdict']=='INC')
 tests=[]
 def reject(n,fn):
  try:fn()
  except (ValueError,AssertionError):tests.append({'test':n,'pass':True});return
  raise AssertionError(f'negative gate incorrectly accepted: {n}')
 def change(n,x,fn):
  y=deepcopy(x);fn(y);reject(n,lambda:receipt(y,rows[x['task_id']]))
 change('wrong source digest',v,lambda y:y.update(source_manifest_sha256='bad'))
 change('wrong input SHA',v,lambda y:y.update(input_sha256='bad'))
 change('wrong time budget',v,lambda y:y.update(time_budget_s=1))
 change('incomplete VER',v,lambda y:(y.update(complete=False),y['raw'].update(enumeration_complete=False)))
 change('hidden failure',v,lambda y:y.update(execution_status='PROCESS_ERROR'))
 change('mode mismatch',v,lambda y:y['raw'].update(certificate_mode='COMPLETE_SET'))
 change('wrong verdict',v,lambda y:y.update(verdict='AMB'))
 change('empty AMB proof',a,lambda y:y['raw'].update(certificates=[]))
 change('wrong AMB time',a,lambda y:y['raw']['certificates'][0].update(overlap=['999','999']))
 change('fake LP count',a,lambda y:y['raw']['stats'].update(lp_calls=999))
 change('fake min/max direction',a,lambda y:y['raw']['stats']['pair_audit'][0]['calls'][0].update(direction='max'))
 change('incorrect exact pair interval',a,lambda y:y['raw']['stats']['pair_audit'][0].update(exact_interval=['999','999']))
 change('unknown INC without reason',inc,lambda y:(y['raw'].update(unresolved=[],cutoff=[],inconclusive_reason=None),y.update(inconclusive_reason=None)))
 files=list(data.glob('*.json'))
 reject('missing receipt',lambda:gate(plan,files[:-1]))
 reject('duplicate receipt',lambda:gate(plan,files+[files[0]]))
 # Actual child process budget guard: convert known input to calibration (no hard expectation).
 for label,seconds,mem in [('wall budget',0.001,4),('RSS budget',60,0.0001)]:
  r=deepcopy(rows[a['task_id']]);r.update(task_id=hashlib.sha256(label.encode()).hexdigest(),experiment_group='CAL',time_budget_s=seconds);r.pop('expected',None)
  sub=out/label.replace(' ','_');sub.mkdir()
  got=run_one(r,sub,environment(),'negative-only','negative-only',mem)
  assert got['execution_status']==('WALL_TIMEOUT' if label=='wall budget' else 'RSS_LIMIT'),got
  assert receipt(got,r)=='INC' and got['lp_calls'] is None;tests.append({'test':label,'pass':True})
  reject('stale receipt overwrite '+label,lambda:run_one(r,sub,environment(),'negative-only','negative-only',mem))
 (out/'selftest_summary.json').write_text(json.dumps(tests,indent=2));print('PASS',len(tests))
if __name__=='__main__':main()
