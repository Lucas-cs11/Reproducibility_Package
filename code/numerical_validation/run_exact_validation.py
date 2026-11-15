#!/usr/bin/env python3
"""Re-decide selected borderline/control pairs using exact rational simplex."""
import argparse,csv,gzip,json,sys,time
sys.dont_write_bytecode = True
from pathlib import Path
CODE=Path(__file__).resolve().parents[1]
ROOT=CODE.parent
sys.path.insert(0,str(CODE))
from output_paths import resolve_output_root,prepare_output_root,add_output_root_argument
from exact_coupled import build_exact_coupled,exact_lp_feasible,exact_phase1_residual
from src.benchmarks.rmt_fms_generator import generate_rmt_fms

def open_text(path): return gzip.open(path,'rt',newline='') if path.suffix=='.gz' else open(path,newline='')
def load(path):
    with open_text(path) as f: return list(csv.DictReader(f))
def params(case_id):
    import re
    m=re.fullmatch(r'fs_m(\d+)_j(\d+)_k(\d+)_w(\d+)_ur(\d+)_fl(\d+)_wf(\d+)_ar(\d+)_s(\d+)',case_id)
    if not m: raise ValueError(case_id)
    return dict(n_machines=int(m[1]),n_parts=int(m[2]),ops_per_part=int(m[3]),wip_bound=int(m[4]),
      unobservable_ratio=int(m[5])/100,fault_locations=int(m[6]),interval_width_factor=int(m[7])/10,
      adjustable_ratio=int(m[8])/100,seed=int(m[9]))
def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--limit',type=int,default=0,help='pairs per input set; 0 means all')
    add_output_root_argument(ap,legacy=('--out-dir',))
    args=ap.parse_args()
    args.out_dir=prepare_output_root(resolve_output_root(args.output_root,
        default_subdir='reproduction_output',tool='numerical_validation'))
    expected={}
    for name in ('exact_borderline_validation.csv.gz','control_validation.csv'):
        for r in load(ROOT/'experiments/numerical_validation'/name):
            expected[(r['model_id'],r['word_idx'],r['pair_idx'])]=r
    outputs=[]; failures=[]
    for input_name in ('borderline_pairs.csv.gz','control_pairs.csv'):
        rows=load(ROOT/'experiments/numerical_validation'/input_name)
        if args.limit: rows=rows[:args.limit]
        for r in rows:
            key=(r['model_id'],r['word_idx'],r['pair_idx'])
            try:
                tpn,_,_=generate_rmt_fms(**params(r['model_id']))
                sigN=tuple(r['sigma_N'].split('|')) if r['sigma_N'] else ()
                sigF=tuple(r['sigma_F'].split('|')) if r['sigma_F'] else ()
                matrices=build_exact_coupled(tpn,sigN,sigF,float(r['H']))
                feasible=exact_lp_feasible(*matrices)
                residual=exact_phase1_residual(*matrices)
                stored=expected[key]
                ok=(int(feasible)==int(stored['exact_feasible']) and str(residual)==stored['exact_phase1_residual'])
                outputs.append({'model_id':key[0],'word_idx':key[1],'pair_idx':key[2],
                  'exact_feasible':int(feasible),'exact_phase1_residual':str(residual),'matches_frozen':ok})
                if not ok: failures.append(outputs[-1])
            except Exception as exc:
                failures.append({'model_id':key[0],'error':f'{type(exc).__name__}: {exc}'})
    (args.out_dir/'exact_validation_results.json').write_text(json.dumps({'checked':len(outputs),'failures':failures,'results':outputs},indent=2)+'\n')
    print(json.dumps({'checked':len(outputs),'failures':len(failures)}))
    return 0 if not failures else 1
if __name__=='__main__': sys.exit(main())
