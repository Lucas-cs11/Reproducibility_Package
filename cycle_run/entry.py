"""New orchestration-only entry: calls the frozen A1 and independent DBM, never alters semantics."""
from pathlib import Path
from dataclasses import asdict,is_dataclass
from collections import Counter
import hashlib,json,os,sys,time,resource
SOURCE="74617baaf6632faaf50c31c2f0f48caf11fbf9c773e3f7e54b101a28047c15a6"
def serial(v):
    if is_dataclass(v):return asdict(v)
    return str(v)
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def run(r):
    begin=time.monotonic();cpu0=time.process_time()
    p=Path(r['path']);assert sha(p)==r['input_sha256'],r['task_id']
    assert r['source_manifest_sha256']==SOURCE
    from fractions import Fraction
    L,H=int(r['L']),Fraction(r['H'])
    method=r['method'];expected=r.get('expected');is_smoke=r['experiment_group']=='SMOKE'
    mode=r['certificate_mode'];assert mode in ('FIRST_CERTIFICATE','COMPLETE_SET');full=mode=='COMPLETE_SET'
    os.environ['A1_FULL']='0'
    before=time.monotonic()
    # Independent path does not import production parsing or solving modules.
    if method=='independent':
        from independent.absolute_dbm import verify,load
        *_,l,h=load(p);assert (l,h)==(L,H)
        setup=time.monotonic()-before;start=time.monotonic()
        raw=verify(p,max_nodes=32 if is_smoke and expected=='TERMINATION_BOUNDARY' else None,max_depth=None,record=False,complete_set=full)
        algorithm=time.monotonic()-start; verdict=raw['result'];complete=raw['complete']
        # Preserve proof data and counts, not every irrelevant intermediate path.
        proof={k:v for k,v in raw.items() if k not in ('paths','evidence','pairs')}
        proof['pairs']=raw['pairs']; proof['completed_path_count']=len(raw['paths'])
        proof['complete_path_digest']=hashlib.sha256(json.dumps(raw['paths'],default=serial,separators=(',',':')).encode()).hexdigest()
        proof['certificate_mode']=mode
        lp=None
    else:
        from src.model.parser import parse_model
        from src.identity import model_hash,verification_hash
        from src.verifier import verify
        from src.baselines.mscg_lp_complete import verify_mscg_lp_complete
        from unittest.mock import patch
        from contextlib import ExitStack
        import src.verifier as verifier_module
        import src.baselines.no_sync as nosync
        import src.baselines.no_envelope as noenv
        from cycle_run.metrics import topology
        import scipy.optimize
        n,l,h=parse_model(p);assert (l,h)==(L,H)
        if r.get('canonical_model_hash'): assert model_hash(n)==r['canonical_model_hash']
        if r.get('verification_hash'): assert verification_hash(n,l,h)==r['verification_hash']
        solve={'proposed':verify,'reference':verify_mscg_lp_complete,'NoSync':nosync.verify_no_sync,'NoEnvelope':noenv.verify_no_envelope}.get(method)
        assert solve is not None
        orig=scipy.optimize.linprog;hook=Counter()
        def actual(c,**kw):
            assert c[-1] in (1,-1)
            hook['min' if c[-1]>0 else 'max']+=1
            return orig(c,**kw)
        setup=time.monotonic()-before;start=time.monotonic()
        graphs=[]; audits=[]; build_module={'proposed':verifier_module,'reference':verifier_module,'NoSync':nosync,'NoEnvelope':noenv}[method]
        orig_build=build_module.build_scg
        def capture(*a,**k):
            g=orig_build(*a,**k);graphs.append(g);return g
        with ExitStack() as stack:
            stack.enter_context(patch.object(scipy.optimize,'linprog',actual))
            stack.enter_context(patch.object(build_module,'build_scg',capture))
            if method in ('NoSync','NoEnvelope'):
                orig_confirm=build_module.confirm_ambiguity
                def audited(*a,**k):
                    ret=orig_confirm(*a,**k);audits.append(ret['numeric']);return ret
                stack.enter_context(patch.object(build_module,'confirm_ambiguity',audited))
            raw=solve(n,L,H,budget=1000 if is_smoke and expected=='TERMINATION_BOUNDARY' else 50000,complete_set=full)
        algorithm=time.monotonic()-start;verdict=raw['result'];complete=raw['enumeration_complete']
        st=raw['stats'];assert len(graphs)==1
        if method in ('NoSync','NoEnvelope'):
            assert 'pair_audit' not in st;st['pair_audit']=audits
            # The ablation returns only a generic budget reason; preserve exact returned cutoffs and any numeric unknown.
            if any(x['decision']=='INC' for x in audits):raw['unresolved']=[['EXACT_UNKNOWN',x['pair_id']] for x in audits if x['decision']=='INC']
        metric_start=time.monotonic();st['topology']=topology(n,graphs[0],L,H);st['runtime_topology_audit']=time.monotonic()-metric_start
        st['hook']={'min':hook['min'],'max':hook['max']}
        ledger=st.get('pair_audit',[]); assert st['lp_calls']==hook['min']+hook['max']==sum(len(a['calls']) for a in ledger)
        assert len(ledger)==st['terminal_pairs'] and hook['min']==hook['max']==len(ledger)
        lp=st['lp_calls'];proof=raw
    now=time.monotonic()
    result=dict(r,execution_status='RETURNED',verdict=verdict,complete=complete,raw=proof,lp_calls=lp,
                model_setup_seconds=setup,algorithm_time_seconds=algorithm,cpu_time_seconds=time.process_time()-cpu0,
                child_begin=begin,child_end=now,child_peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    return result
def main():
    r=json.loads(Path(sys.argv[1]).read_text());dst=Path(sys.argv[2]);result=run(r)
    t=time.monotonic()
    data=json.dumps(result,default=serial,separators=(',',':')).encode()
    result['serialization_seconds']=time.monotonic()-t
    result['child_finished']=time.monotonic()
    temp=dst.with_suffix('.tmp');temp.write_text(json.dumps(result,default=serial,separators=(',',':')));temp.replace(dst)
if __name__=='__main__':main()
