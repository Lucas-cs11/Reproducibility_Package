"""Deterministic regeneration of approved task IDs from immutable compact evaluation/config registry."""
import csv,gzip,hashlib,json,pathlib,sys
r=pathlib.Path('campaign_registry')
SOURCE="74617baaf6632faaf50c31c2f0f48caf11fbf9c773e3f7e54b101a28047c15a6"
VERSION='R31-A1-P2-plan-v1'
def read(p):
 with gzip.open(p,'rt') as f:return list(csv.DictReader(f))
def task(c,group,m,ev='',pos='',order=''):
 h=hashlib.sha256(json.dumps([VERSION,group,m,ev,c['verification_hash']],separators=(',',':')).encode()).hexdigest()
 return dict(task_id=h,experiment_group=group,method=m,evaluation_id=ev,configuration_id=c['configuration_id'],input_sha256=c['input_sha256'],canonical_model_hash=c['canonical_model_hash'],verification_hash=c['verification_hash'],L=c['L'],H=c['H'],pair_order=pos,order_index=order,source_manifest_sha256=SOURCE,time_budget_s=120,certificate_mode='FIRST_CERTIFICATE',path='benchmark_inputs/history/'+c['configuration_id']+'.json')
def digest(rows):return hashlib.sha256(json.dumps(rows,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def derive(root,group,start,end):
 cfgs=read(root/'configurations.csv.gz');cfg={c['configuration_id']:c for c in cfgs}
 assert len(cfg)==5589 and len(cfgs)==5589
 if group=='A4':
  evs=read(root/'pairs.csv.gz');assert len(evs)==36450 and len({x['evaluation_id'] for x in evs})==36450
  assert 0<=start<end<=36450 and end-start<=128
  rows=[]
  for i in range(start,end):
   x=evs[i];assert int(x['order_index'])==i
   methods=(x['first_method'],'reference' if x['first_method']=='proposed' else 'proposed');assert set(methods)=={'proposed','reference'}
   for pos,m in enumerate(methods,1):rows.append(task(cfg[x['configuration_id']],group,m,x['evaluation_id'],str(pos),str(i)))
 else:
  assert group=='A3' and 0<=start<end<=5589 and end-start<=128
  rows=[task(c,group,'independent') for c in cfgs[start:end]]
 return rows
if __name__=='__main__':
 c=json.loads(pathlib.Path('campaign_control/wave.json').read_text());cfg=c['jobs'][int(sys.argv[1])]
 rows=derive(r,cfg['group'],cfg['start'],cfg['end']);assert digest(rows)==cfg['plan_sha256']
 assert len(rows)==cfg['calls'];pathlib.Path(sys.argv[2]).write_text(json.dumps(dict(rows=rows),separators=(',',':')))
