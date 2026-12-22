"""Real receipts + adversarial mutations; failure must be observable, not only nonzero process exit."""
from pathlib import Path
from tempfile import TemporaryDirectory
from shutil import copytree
import json,sys
from ci_gate import gate
src=Path(sys.argv[1]); groups=['regression']; limit=int(sys.argv[2]) if len(sys.argv)>2 else 16
report=[]
base=gate(src,groups,limit); report.append(dict(case='real_receipts',passed=True,result=base))
name=sorted(src.glob('*.json'))[0].name

def modify(root,func):
    p=root/name;data=json.loads(p.read_text());func(data);p.write_text(json.dumps(data))

def reject(case, edit):
    with TemporaryDirectory() as d:
        dest=Path(d)/'receipts';copytree(src,dest);edit(dest)
        try: gate(dest,groups,limit)
        except (ValueError,KeyError,TypeError) as e:report.append(dict(case=case,passed=True,reason=str(e)))
        else: report.append(dict(case=case,passed=False))
reject('missing',lambda p:(p/name).unlink())
reject('duplicate_receipt',lambda p:(p/'extra.json').write_bytes((p/name).read_bytes()))
reject('wrong_source',lambda p:modify(p,lambda x:x.update(source_digest='0'*64)))
reject('wrong_digest',lambda p:modify(p,lambda x:x.update(digest='0'*64)))
reject('wrong_mode',lambda p:modify(p,lambda x:x.update(mode='invented')))
reject('timeout_process',lambda p:modify(p,lambda x:x.update(execution_status='WALL_TIMEOUT')))
reject('unknown_verdict',lambda p:modify(p,lambda x:x.update(verdict='PASS')))
def incomplete(x):
    x.update(complete=False);x['raw']['complete' if x['mode']=='independent' else 'enumeration_complete']=False
reject('incomplete_ver',lambda p:modify(p,incomplete))
def coherent_inc(x):
    x.update(verdict='INC',complete=False);x['raw'].update(result='INC');x['raw']['complete' if x['mode']=='independent' else 'enumeration_complete']=False
reject('unexpected_inc',lambda p:modify(p,coherent_inc))
def fake_amb(x):
    x.update(verdict='AMB');x['raw'].update(result='AMB')
reject('wrong_determinate_verdict',lambda p:modify(p,fake_amb))
def corrupt_lp(p):
    target=next(p.glob('*.proposed.json'));x=json.loads(target.read_text());x['raw']['stats']['lp_calls']+=1;target.write_text(json.dumps(x))
reject('wrong_actual_lp_count',corrupt_lp)
if limit>=16:
    def forge(p):
        target=next(p.glob('T08.proposed.json'));x=json.loads(target.read_text());x['raw']['certificates'][0]['overlap']=['0','0'];target.write_text(json.dumps(x))
    reject('forged_witness_interval',forge)
print(json.dumps(report,indent=2));raise SystemExit(0 if all(x['passed'] for x in report) else 1)
