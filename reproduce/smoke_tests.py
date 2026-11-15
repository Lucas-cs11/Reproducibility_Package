#!/usr/bin/env python3
"""Execute representative instances of the formal algorithms and compare frozen evidence."""
import argparse,csv,gzip,hashlib,json,os,subprocess,sys
sys.dont_write_bytecode = True
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
OUT=None
RESULTS=[]
PARAMS=('n_machines','n_parts','ops_per_part','wip_bound','unobservable_ratio',
        'fault_locations','interval_width_factor','adjustable_ratio','seed')
INT={'n_machines','n_parts','ops_per_part','wip_bound','fault_locations','seed'}

def record(name,passed,details):
    RESULTS.append({'test':name,'pass':bool(passed),'details':details})
    print('PASS' if passed else 'FAIL',name,details,flush=True)
    if not passed: raise RuntimeError(f'{name}: {details}')
def run(cmd,timeout=180,env=None):
    proc=subprocess.run([str(x) for x in cmd],capture_output=True,text=True,timeout=timeout,env=env)
    if proc.returncode!=0: raise RuntimeError(f'command failed {cmd}: {proc.stderr[-1000:]}')
    return proc.stdout
def model_hash(tpn):
    data={'places':sorted(tpn.places),'transitions':sorted([{'name':n,'label':t.label,'fault':t.is_fault,
      'earliest':str(t.interval.earliest),'latest':str(t.interval.latest)} for n,t in tpn.transitions.items()],key=lambda x:x['name']),
      'arcs':sorted(f'{a.from_node}->{a.to_node}' for a in tpn.arcs),
      'initial_marking':sorted(tpn.initial_marking.items()),
      'completion_markings':[sorted(m.items()) for m in tpn.completion_markings]}
    return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()[:16]
def params(row,domain='standard'):
    return {k:(int(row[k]) if k in INT else float(row[k])) for k in PARAMS}|{'n_configs':2,'machine_capacity':1,'repair_domain':domain}
def main():
    global OUT
    ap=argparse.ArgumentParser()
    sys.path.insert(0,str(ROOT/'code'))
    from output_paths import (resolve_output_root, prepare_output_root,
                              add_output_root_argument)
    add_output_root_argument(ap, legacy=('--out-dir',))
    ap.add_argument('--skip-manufacturing',action='store_true');args=ap.parse_args()
    OUT=prepare_output_root(resolve_output_root(args.output_root,
        default_subdir='reproduction_output',tool='smoke'))
    sys.path.insert(0,str(ROOT/'code'))
    from src.benchmarks.rmt_fms_generator import generate_rmt_fms
    from src.verifier import verify
    with gzip.open(ROOT/'experiments/verification/verification_results.csv.gz','rt') as f:
        main_rows={r['model_id']:r for r in csv.DictReader(f)}
    # Two direct verifier/model checks.
    for eid in ('fs_m2_j1_k2_w1_ur10_fl1_wf5_ar10_s6','fs_m3_j1_k2_w2_ur50_fl1_wf15_ar50_s7'):
        row=main_rows[eid];tpn,L,H=generate_rmt_fms(**params(row));out=verify(tpn,L,H,complete_set=True)
        record('verification.'+eid,out['result']==row['verdict'] and model_hash(tpn)==row['model_hash'],
          {'expected':row['verdict'],'got':out['result'],'certificates':len(out.get('certificates') or [])})
    # A complete-horizon analysis on the same formal model at a different H.
    with gzip.open(ROOT/'experiments/horizon_analysis/complete/horizon_complete_records.csv.gz','rt') as f:
        hrow=next(csv.DictReader(f))
    row=main_rows[hrow['model_id']];tpn,_,_=generate_rmt_fms(**params(row))
    out=verify(tpn,int(row['L']),float(hrow['H']),complete_set=True)
    record('horizon.complete_case',out['result']==hrow['verdict'] and len(out.get('certificates') or [])==int(hrow['certificate_count']),
      {'H':hrow['H'],'verdict':out['result'],'certificates':len(out.get('certificates') or [])})
    # Formal three-method adjustment cases, including identity and objective checks.
    with gzip.open(ROOT/'experiments/interval_adjustment/ambiguous_evaluation_parameters.csv.gz','rt') as f:
        population={r['evaluation_id']:r for r in csv.DictReader(f)}
    env=dict(os.environ,OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',PYTHONHASHSEED='0')
    for method in ('cpgld','coquand','exhaustive'):
        with gzip.open(ROOT/f'experiments/interval_adjustment/adjustment_{method}_results.csv.gz','rt') as f:
            candidates=[r for r in csv.DictReader(f) if r['status']=='VERIFIED_SUCCESS']
        expected=min(candidates,key=lambda r:float(r['runtime_seconds']))
        row=population[expected['evaluation_id']]
        stdout=run([sys.executable,ROOT/'code/interval_adjustment/run_case.py',method,expected['evaluation_id'],
                    json.dumps(params(row,'extended')),row['L'],row['H']],timeout=180,env=env)
        got=json.loads(stdout.strip().splitlines()[-1])
        record('adjustment.'+method,got['status']==expected['status'] and got['final_model_hash']==expected['final_model_hash']
          and int(got['modified_transition_count'])==int(expected['modified_transition_count'])
          and abs(float(got['CI'])-float(expected['CI']))<1e-6,
          {'evaluation_id':expected['evaluation_id'],'hash':got['final_model_hash'],'CI':got['CI']})
    # Full driver task enumeration and failure behavior.
    driver_out=OUT/'adjustment_driver'
    text=run([sys.executable,ROOT/'code/interval_adjustment/run_full_adjustment.py','--dry-run','--out-root',str(driver_out)],env=env)
    summary=json.loads(text[text.index('{'):])
    record('adjustment.task_enumeration',summary['total_tasks']==48114 and summary['population_rows']==16038 and not driver_out.exists(),summary)
    proc=subprocess.run([sys.executable,ROOT/'code/interval_adjustment/run_full_adjustment.py','--dry-run',
      '--population',str(OUT/'missing_population.csv.gz')],capture_output=True,text=True)
    record('adjustment.missing_input_fails',proc.returncode!=0,{'returncode':proc.returncode})
    # Manufacturing Version-B verification with its own frozen verifier source.
    if not args.skip_manufacturing:
        for name,model_file,expected_file in [
            ('before','manufacturing_model_before.json','verification_before_complete.json'),
            ('after','manufacturing_model_after.json','verification_after_complete.json')]:
            model_path=ROOT/'experiments/manufacturing_case'/model_file
            text=run([sys.executable,ROOT/'code/manufacturing_case/verify_model.py',
                      '--model',model_path,'--L','10','--H','60'],timeout=300,env=env)
            got=json.loads(text.strip().splitlines()[-1])
            model_text=json.loads((ROOT/'experiments/manufacturing_case'/('manufacturing_model_'+name+'.json')).read_text())
            record('manufacturing.structure.'+name,True,
                   {'places':len(model_text['places']),'transitions':len(model_text['transitions']),
                    'arcs':sum(len(t['inputs'])+len(t['outputs']) for t in model_text['transitions'])})
            frozen=json.loads((ROOT/'experiments/manufacturing_case'/expected_file).read_text())
            if name=='before':
                stats=frozen['production_complete_set']['stats']
                verdict=frozen['production_complete_set']['verdict']
                ncert=frozen['production_complete_set']['certificates']
            else:
                stats=frozen; verdict=frozen['production_verdict']; ncert=frozen['certificates']
            record('manufacturing.verification.'+name,
                   got['verdict']==verdict and got['certificates']==ncert
                   and got['scg_classes']==stats['scg_classes'] and got['scg_edges']==stats['scg_edges'],
                   got)

    # All eligible industrial models, using the registry rather than file count.
    from src.model.parser import parse_model
    with (ROOT/'experiments/industrial_case/model_registry.csv').open() as f:
        registry=[r for r in csv.DictReader(f) if r['eligibility_status']=='FROZEN']
    with (ROOT/'experiments/industrial_case/verification_comparison.csv').open() as f:
        expected={r['instance_id']:r['proposed_verdict'] for r in csv.DictReader(f)}
    record('industrial.eligible_model_count',len(registry)==43,len(registry))
    tested=0
    for item in registry:
        instance=item['model_id']; filename=Path(item['model_file']).name
        model_path=ROOT/'experiments/industrial_case/models'/filename
        tpn,L,H=parse_model(str(model_path));out=verify(tpn,L,H,complete_set=False)
        if out['result']!=expected[instance]: raise RuntimeError(f'industrial {instance}: {out["result"]} != {expected[instance]}')
        tested+=1
    record('industrial.formal_verification',tested==43,{'tested':tested})
    # Full scalability model grid validation.
    text=run([sys.executable,ROOT/'code/scalability/scripts/validate_formal_grid.py',
      '--manifest',ROOT/'experiments/scalability/protocol/formal_task_manifest.json',
      '--tasks',ROOT/'experiments/scalability/protocol/formal_tasks',
      '--semantics-reference',ROOT/'experiments/scalability/protocol/semantics_reference.json',
      '--out',OUT/'scalability_model_validation.json'],timeout=300,env=env)
    grid=json.loads((OUT/'scalability_model_validation.json').read_text())
    record('scalability.model_grid',grid['PASS'] and grid['tasks']==8280 and grid['families']==12,
      {'tasks':grid['tasks'],'families':grid['families']})
    # One completed algorithm execution per scalability sub-experiment.
    task_by_id={}
    for path in sorted((ROOT/'experiments/scalability/protocol/formal_tasks').glob('shard_*.csv')):
        with path.open() as f:
            for row in csv.DictReader(f): task_by_id[row['task_id']]=row
    with (ROOT/'experiments/scalability/results/evaluation_records.csv').open() as f:
        frozen=list(csv.DictReader(f))
    for experiment in ('A_structural','B_wip','C_Lsweep','D_difficult'):
        choices=[r for r in frozen if r['experiment']==experiment and r['execution_status']=='COMPLETED' and r['verdict'] in ('VER','AMB')]
        expected=min(choices,key=lambda r:float(r['wall_s'])); task=task_by_id[expected['task_id']]
        spec={'tag':task['task_id'],'protocol_version':task.get('protocol_version'),'experiment_id':task.get('experiment_id',task['experiment']),
          'benchmark_family':task.get('benchmark_family'),'model_id':task.get('model_id') or task.get('model'),
          'bounded_problem_id':task.get('bounded_problem_id'),'configuration_id':task.get('configuration_id',task['task_id']),
          'experiment':task['experiment'],'model':task.get('model') or task.get('model_id'),'seed':int(task['seed']),
          'replicate':int(task['replicate']),'L':int(task['L']),'H':float(task['H']),'mode':task['mode'],
          'timeout_s':int(task['timeout_s']),'params':json.loads(task['params']),
          'expected_model_hash':task.get('expected_model_hash'),'expected_structure_hash':task.get('expected_structure_hash')}
        text=run([sys.executable,ROOT/'code/scalability/runner/run_cell.py',json.dumps(spec)],timeout=120,env=env)
        got=json.loads(text.strip().splitlines()[-1])
        record('scalability.execution.'+experiment,got['verdict']==expected['verdict'] and got['model_hash']==task['expected_model_hash'],
          {'task_id':task['task_id'],'verdict':got['verdict']})
    # Task-preservation predicate on complete representative models.
    from fractions import Fraction
    sys.path.insert(0,str(ROOT/'code/task_preservation'))
    from model_io import from_experiment_model
    from predicate import evaluate as evaluate_task
    from src.exact_confirmation.lp_solver import compute_completion_time_interval,_solve_lp
    for folder,expected_pass in [('verified_without_path_preservation',False),('verified_with_task_preservation',True)]:
        cert=json.loads((ROOT/'experiments/task_preservation/certificates'/folder/'certificate.json').read_text())
        candidate=from_experiment_model(cert['candidate_model'])
        reference=cert['reference']; baseline={'normal':{},'fault':{},'undetermined':[]}
        for cls in ('normal','fault'):
            for word,iv in cert['baseline_completion_intervals'][cls]:
                baseline[cls][tuple(word)]=(Fraction(iv[0]),Fraction(iv[1]))
        reference['normal']=[tuple(w) for w in reference['normal_words']]
        reference['fault']=[tuple(w) for w in reference['fault_words']]
        got=evaluate_task(candidate,float(cert['H']),reference,baseline,compute_completion_time_interval)
        record('task_preservation.'+folder,got['path_pass']==expected_pass and all(got['psi_pass'].values())==expected_pass,
          {'path_pass':got['path_pass'],'psi_pass':got['psi_pass']})
        if not expected_pass:
            direct=[v for v in cert['numeric_status_for_lost_words'].values()]
            record('task_preservation.direct_infeasible',len(direct)==2 and all(v['min_status']=='INFEASIBLE' and v['max_status']=='INFEASIBLE' for v in direct),len(direct))

    # Exact-rational re-decision on one borderline and one control pair.
    text=run([sys.executable,ROOT/'code/numerical_validation/run_exact_validation.py','--limit','1','--out-dir',str(OUT/'exact')],timeout=180,env=env)
    record('numerical.exact_simplex',json.loads(text)['failures']==0,json.loads(text))
    summary={'PASS':all(r['pass'] for r in RESULTS),'tests':RESULTS}
    (OUT/'smoke_test_report.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(json.dumps({'PASS':summary['PASS'],'tests':len(RESULTS)}))
    return 0 if summary['PASS'] else 1
if __name__=='__main__': sys.exit(main())
