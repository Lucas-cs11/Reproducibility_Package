#!/usr/bin/env python3
"""Independently recompute the two task-preservation analysis denominators."""
import csv,gzip,json,sys
sys.dont_write_bytecode = True
from collections import Counter
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT.parent/'reproduction_output'/'task_preservation'
OUT.mkdir(parents=True,exist_ok=True)
METHODS=('cpgld','coquand','exhaustive')
records=[json.loads(line) for line in (ROOT/'experiments/task_preservation/records/evaluation_records.jsonl').read_text().splitlines() if line.strip()]
original={}
for method in METHODS:
    with gzip.open(ROOT/f'experiments/interval_adjustment/adjustment_{method}_results.csv.gz','rt') as f:
        for row in csv.DictReader(f): original[(row['evaluation_id'],method)]=row['status']
byid={(r['evaluation_id'],r['method']):r for r in records}
fresh=[r for r in records if r.get('fresh_success')]
exact=[r for r in fresh if original[(r['evaluation_id'],r['method'])]=='VERIFIED_SUCCESS' and r.get('reconstruction',{}).get('hash_match')]
flips=[r for r in fresh if original[(r['evaluation_id'],r['method'])]!='VERIFIED_SUCCESS']
checks=[]
def check(name,got,expected): checks.append({'check':name,'recomputed':got,'expected':expected,'pass':got==expected})
check('records.total',len(records),5826)
check('records.unique_pairs',len(byid),5826)
check('records.evaluations',len({r['evaluation_id'] for r in records}),1942)
check('revalidated.successes',len(fresh),3181)
check('primary.consistent_models',len(exact),3060)
for name,subset,expected in [('revalidated',fresh,{'path':2867,'psi0':2324,'psi5':2612,'psi10':2867}),
                            ('primary',exact,{'path':2852,'psi0':2310,'psi5':2597,'psi10':2852})]:
    for metric,key in [('path','path_pass'),('psi0','0'),('psi5','5'),('psi10','10')]:
        if metric=='path': got=sum(r['predicate']['path_pass'] for r in subset)
        else: got=sum(r['predicate']['psi_pass'][key] for r in subset)
        check(f'{name}.{metric}',got,expected[metric])
check('excluded.original_status_changes',len(flips),120)
check('excluded.unreconciled_models',sum(original[(r['evaluation_id'],r['method'])]=='VERIFIED_SUCCESS' and not r.get('reconstruction',{}).get('hash_match') for r in fresh),1)
# Reference regimes remain separate.
for regime,n,path,psi0,psi5,psi10 in [('full',2822,2755,2244,2507,2755),('sampled',359,112,80,105,112)]:
    subset=[r for r in fresh if r.get('reference',{}).get('regime')==regime]
    check(f'reference.{regime}.n',len(subset),n)
    check(f'reference.{regime}.path',sum(r['predicate']['path_pass'] for r in subset),path)
    check(f'reference.{regime}.psi0',sum(r['predicate']['psi_pass']['0'] for r in subset),psi0)
    check(f'reference.{regime}.psi5',sum(r['predicate']['psi_pass']['5'] for r in subset),psi5)
    check(f'reference.{regime}.psi10',sum(r['predicate']['psi_pass']['10'] for r in subset),psi10)
# Per-method primary counts.
for method,n,path,zero in [('cpgld',1773,1622,1080),('coquand',1060,1014,1014),('exhaustive',227,216,216)]:
    subset=[r for r in exact if r['method']==method]
    check(f'primary.{method}.n',len(subset),n)
    check(f'primary.{method}.path',sum(r['predicate']['path_pass'] for r in subset),path)
    check(f'primary.{method}.psi0',sum(r['predicate']['psi_pass']['0'] for r in subset),zero)
report={'PASS':all(c['pass'] for c in checks),'checks':checks}
(OUT/'task_preservation_checks.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({'PASS':report['PASS'],'checks':len(checks),'failures':[c for c in checks if not c['pass']]},indent=2))
sys.exit(0 if report['PASS'] else 1)
