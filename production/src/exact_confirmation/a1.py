"""Two real objectives over one coupled system. Rational check follows the solves."""
import math
from time import perf_counter
import warnings
import numpy as np
from scipy import optimize
from ..identity import digest, model_hash
from .path_exact import path_bounds

def coupled(net,n,f,H):
    from .lp_solver import _build_lp_variables, _build_constraints
    parts=[]
    for seq in (n,f):
        variables=_build_lp_variables(net,seq)
        parts.append((variables[0],_build_constraints(net,seq,H,*variables)))
    size=sum(len(v) for v,_ in parts)+1
    names=[side+x for side,(vs,_) in zip(('N_','F_'),parts) for x in vs]+['theta']
    rows=[[],[]]
    rhs=[[],[]]
    offset=0
    for seq,(vs,mats) in zip((n,f),parts):
        for k in (0,1):
            a,b=mats[2*k:2*k+2]
            rows[k].append(np.pad(a,((0,0),(offset,size-len(vs)-offset))))
            rhs[k].extend(b.tolist())
        eq=np.zeros((1,size))
        eq[0,offset:offset+len(seq)]=1
        eq[0,-1]=-1
        rows[1].append(eq)
        rhs[1].append(0.)
        offset+=len(vs)
    return names,dict(A_ub=np.vstack(rows[0]),b_ub=rhs[0],A_eq=np.vstack(rows[1]),b_eq=rhs[1],bounds=(0,None))

def check(net,n,f,H,stats,cutoffs,*,full=False):
    start=perf_counter()
    names,kwargs=coupled(net,n,f,H)
    constraints={k:v.tolist() if hasattr(v,'tolist') else v for k,v in kwargs.items()}
    constraints['variables']=names
    mid=stats.get('model_id') or model_hash(net)
    stats['model_id']=mid
    calls=[]
    rec=dict(model_id=mid,pair_id=digest([mid,str(H),n,f]),normal_sequence_id=digest(n),
             fault_sequence_id=digest(f),normal=n,fault=f,constraint_digest=digest(constraints),
             solver='scipy.optimize.linprog/highs',calls=calls)
    for direction,sign in [('min',1),('max',-1)]:
        c=np.zeros(len(names)); c[-1]=sign
        item=dict(direction=direction)
        calls.append(item)
        try:
            with warnings.catch_warnings():
                warnings.filterwarnings("ignore",message="Unrecognized options detected.*threads",category=optimize.OptimizeWarning)
                res=optimize.linprog(c,**kwargs,method='highs',options={'threads':1,'primal_feasibility_tolerance':1e-9,
                                  'dual_feasibility_tolerance':1e-9})
            item.update(status=int(res.status),message=res.message)
            if res.status==0:
                if not math.isfinite(res.fun) or not np.isfinite(res.x).all():
                    raise ArithmeticError('nonfinite optimum')
                item['value']=sign*float(res.fun)
        except (ArithmeticError,RuntimeError,TimeoutError,ValueError) as e:
            item.update(status='ERROR',detail=repr(e))
    stats['lp_calls']+=len(calls)
    stats['lp_min']=stats.get('lp_min',0)+1
    stats['lp_max']=stats.get('lp_max',0)+1
    status=[x['status'] for x in calls]
    numeric=True if status==[0,0] else False if status==[2,2] else None
    ni=[a['value'] for a in calls] if numeric else None
    rec.update(numeric_seconds=perf_counter()-start,numeric_feasible=numeric,numeric_interval=ni)
    start=perf_counter()
    overlap=None
    try:
        word=lambda s:tuple(net.transitions[u].label for u in s if net.transitions[u].label)
        faulty=lambda s:any(net.transitions[u].is_fault for u in s)
        if faulty(n) or not faulty(f) or word(n)!=word(f):
            raise AssertionError('invalid pair classes or observation')
        a,b=[path_bounds(net,s,H) for s in (n,f)]
        if (a is None or b is None) and not stats.get("repair_probe"):
            raise AssertionError('invalid terminal path')
        low,high=(max(a[0],b[0]),min(a[1],b[1])) if a and b else (1,0)
        exact=low<=high
        overlap=(low,high) if exact else None
        stats['exact_pair_checks']+=1
        tag=('RECOVERED' if numeric is None else
             'NUMERIC_FALSE_FEASIBLE' if numeric and not exact else
             'NUMERIC_FALSE_INFEASIBLE' if not numeric and exact else
             'ENDPOINT_DIFFERENCE' if exact and ni!=list(map(float,overlap)) else 'MATCH')
        rec.update(normal_interval=a,fault_interval=b,exact_feasible=exact,exact_interval=overlap,
                   decision='EMPTY' if not exact else 'POINT' if low==high else 'INTERVAL',consistency=tag)
    except (ArithmeticError,RuntimeError,TimeoutError,ValueError) as exc:
        cutoffs.append(('EXACT_UNKNOWN',rec['pair_id'],repr(exc)))
        rec.update(decision='INC',consistency='EXACT_UNKNOWN')
    rec['exact_seconds']=perf_counter()-start
    if full or stats.get('retain_constraints') or rec['consistency']!='MATCH':
        rec['constraints']=constraints
    stats.setdefault('pair_audit',[]).append(rec)
    return overlap
