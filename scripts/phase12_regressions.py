"""Exercise real A1 entry points with recoverable fault injection; no historical outputs."""
import json
from unittest.mock import patch
from scipy import optimize
from src.model.parser import parse_model
from src.verifier import verify
from src.baselines.no_sync import verify_no_sync
from src.baselines.no_envelope import verify_no_envelope
from src.repair.algorithm import repair
from src.repair.exhaustive import exhaustive_repair
from src.repair.task_constraint import ExactCriticalSequencePreservation,ReferenceBehaviorSet
from src.repair import task_constraint as tc
from src.identity import adjustment_problem_hash

def run():
    report=[]
    for path in ('tests/regression/R04.json','tests/regression/R03_12.json','tests/regression/dead_end.json'):
        net,L,H=parse_model(path)
        for fn in (verify_no_sync,verify_no_envelope):
            for full in (False,True):
                with patch.object(optimize,'linprog',wraps=optimize.linprog) as hook:
                    r=fn(net,L,H,complete_set=full)
                c=r['stats']['lp_calls']; report.append(dict(test='lp',fn=fn.__name__,file=path,full=full,reported=c,actual=hook.call_count,passed=c==hook.call_count))
    n,L,H=parse_model('tests/adjustment/A00.json'); initial=verify(n,L,H,complete_set=True)
    ref=ReferenceBehaviorSet.from_verification(initial,n,H,'A00',L)
    gate=ExactCriticalSequencePreservation(ref)
    with patch.object(tc,'compute_completion_time_interval',side_effect=TimeoutError('injected')):
        fail=gate.evaluate(n,n,ref)
    good=gate.evaluate(n,n,ref); hit=gate.evaluate(n,n,ref)
    report.append(dict(test='task_transient_cache',first=fail.passed,retry=good.passed,hit=hit.metrics['task_cache_hit'],passed=not fail.passed and good.passed and hit.metrics['task_cache_hit']==1))
    # Production backends must retry same candidate after injected INC; legacy cache entries must be rejected.
    bad=dict(initial,result='INC',enumeration_complete=False,inconclusive_reason='INJECTED',unresolved=['injected'],certificates=[])
    def actual(x): return verify(x,L,H,complete_set=True)
    for backend in (repair,exhaustive_repair):
        cache={}; seen=[]
        def failure(x): seen.append(adjustment_problem_hash(x,L,H)); return bad
        def invoke(fn): return backend(n,initial['certificates'],L,H,verifier_fn=fn,cache=cache,initial_analysis=initial)
        invoke(failure); bad_entries=len(cache); ks=set(seen); cache.update({k:bad for k in ks})
        seen.clear()
        def recover(x): seen.append(adjustment_problem_hash(x,L,H)); return actual(x)
        result=invoke(recover); retry=len(ks.intersection(seen)); seen.clear(); again=invoke(recover)
        report.append(dict(test='verifier_cache',backend=backend.__name__,bad_entries=bad_entries,retried=retry,remaining=len(seen),retry_status=result.status,again_status=again.status,passed=bad_entries==0 and retry>0 and len(seen)==1 and seen[0]==adjustment_problem_hash(again.repaired_tpn,L,H) and result.status==again.status))
    # LP-guided entry: choose an independently reverified legal proposal;
    # inject only the proposal generator, not candidate authorization/verification.
    from src.repair.lp_interval_search import try_lp_repair
    from src.repair.algorithm import lexicographic_objective
    chosen=repair(n,initial['certificates'],L,H,initial_analysis=initial,verifier_fn=actual)
    mod=[(t,x.interval) for t,x in chosen.repaired_tpn.transitions.items() if x.interval!=n.transitions[t].interval]
    cache={}; injected=[]
    def transient(x): injected.append(adjustment_problem_hash(x,L,H)); return bad
    def run_lp(fn):
        with patch('src.repair.lp_interval_search.compute_repair_for_certificate',return_value=mod):
            return try_lp_repair(n,initial['certificates'],initial['certificates'][0],H,fn,n,lexicographic_objective(n,initial['certificates'],n,'O0'),cache,L=L)
    fail=run_lp(transient); first_entries=len(cache); cache.update({k:bad for k in injected})
    with patch.object(optimize,'linprog',wraps=optimize.linprog) as hook:
        recovered=run_lp(actual); calls=hook.call_count
    hit=run_lp(lambda x: (_ for _ in ()).throw(AssertionError('valid cache missed')))
    report.append(dict(test='lp_repair_cache',first_entries=first_entries,recovered=bool(recovered),solver_calls=calls,hit=bool(hit),passed=fail is None and first_entries==0 and bool(recovered) and bool(hit)))
    return report
if __name__=='__main__':
    report=run();print(json.dumps(report,ensure_ascii=False,indent=2));raise SystemExit(0 if all(r['passed'] for r in report) else 1)
