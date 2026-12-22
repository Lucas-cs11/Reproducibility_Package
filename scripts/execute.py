"""One resource-bounded request. Output is atomic and carries raw evidence."""
from collections import defaultdict
from dataclasses import asdict,is_dataclass
from pathlib import Path
import hashlib,json,resource,sys,time,os
cpu0=time.process_time()

record=json.loads(sys.argv[1])

mode=record["mode"]
path=Path(record["path"])
assert hashlib.sha256(path.read_bytes()).hexdigest()==record["digest"]
start=time.monotonic()

def clean(x):
    return asdict(x) if is_dataclass(x) else str(x)

if mode=="independent":
    from independent.absolute_dbm import verify
    value=verify(path,max_nodes=32 if record["expected"]=="TERMINATION_BOUNDARY" else 500_000 if record["group"]=="manufacturing" else 100_000)
    verdict=value["result"]
    complete=value["complete"]
else:
    from src.model.parser import parse_model
    from src.verifier import verify
    from src.baselines.mscg_lp_complete import verify_mscg_lp_complete, _enumerate_scg_paths_complete
    from src.scg.builder import build_scg
    from src.temporal_expansion.builder import build_expansion
    from src.exact_confirmation.path_exact import path_bounds
    net,L,H=parse_model(path)
    budget=1000 if record["expected"]=="TERMINATION_BOUNDARY" else 500_000 if record["group"]=="manufacturing" else None
    solve=verify if mode=="proposed" else verify_mscg_lp_complete
    import scipy.optimize
    from unittest.mock import patch
    from src.exact_confirmation import a1
    orig=scipy.optimize.linprog
    audit=[]
    def hook(c,**kw):
        audit.append(1 if c[-1]>0 else -1)
        return orig(c,**kw)
    os.environ["A1_FULL"]="1" if record["group"]=="regression" else "0"
    with patch.object(scipy.optimize,'linprog',hook):
        value=solve(net,L,H,complete_set=True,budget=budget)
    stats=value["stats"]
    stats["hook"]=dict(min=audit.count(1),max=audit.count(-1))
    assert len(audit)==stats['lp_calls']==2*len(stats.get("pair_audit",[]))
    stats['history_limit']=budget or 50000
    verdict=value["result"]
    complete=value["enumeration_complete"]
    if mode=="reference" and complete:
        paths, cutoffs, _ = _enumerate_scg_paths_complete(net,build_scg(net),L,H,budget)
        assert not cutoffs
        value["paths"]=[dict(path=s,word=word,fault=f,interval=iv)
                        for word,both in paths.items() for f,items in enumerate(both) for s,iv in items]
    if mode=="proposed" and complete and record["group"] in ("regression","generated","metamorphic","manufacturing"):
        # Audit all candidate and noncandidate words using the actual expansion.
        paths, cutoffs, _ = _enumerate_scg_paths_complete(net,build_scg(net),L,H,budget)
        if not cutoffs:
            value["paths"]=[]
            for word in sorted(paths):
                e=build_expansion(net,word,H,budget)
                assert not e.cutoffs
                for f,items in enumerate((e.terminal_normal,e.terminal_faulty)):
                    value["paths"].extend(dict(path=item.sigma,word=word,fault=f,interval=e.exact_intervals[item.sigma])
                                          for _,item in items)
    if mode=="proposed" and record["group"] in ("regression","generated"):
        from src.scg.builder import _build_initial_class, _compute_successor
        from src.exact_confirmation.path_exact import Prefix
        state=_build_initial_class(net)
        prefix=Prefix.start(net)
        value["initial_checks"]=dict(enabled=sorted(state.enabled),
             scg_next=sorted(t for t in state.enabled if _compute_successor(net,state,t) is not None)
                      if not net.in_completion(net.initial_marking) else [],
             bounded_next=sorted(t for t in state.enabled if prefix.advance(net,t,H) is not None))
    value["production_modules"]={n:m.__file__ for n,m in sys.modules.copy().items()
        if n.startswith("src.") and getattr(m,"__file__",None)}
print(json.dumps(dict(id=record["id"],mode=mode,digest=record["digest"],verdict=verdict,complete=complete,
                      source_digest=hashlib.sha256(Path("manifests/ci.sha256").read_bytes()).hexdigest(),
                      elapsed=time.monotonic()-start,cpu=time.process_time()-cpu0,rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss//(1024 if sys.platform=="darwin" else 1),
                      raw=value),default=clean,separators=(",",":")))
