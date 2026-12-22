"""Admission checks shared by batch, CLI, candidate scoring and preservation."""
from fractions import Fraction
from ..identity import canonical,domains,adjustment_problem_hash,model_hash,digest
from ..model.tpn import Interval

BLOCK='ADJUSTMENT_BLOCKED_INCOMPLETE_ENUMERATION'

def complete(out,initial=False):
    if not isinstance(out,dict) or out.get('certificate_mode')!='COMPLETE_SET' or out.get('enumeration_complete') is not True:
        return False
    if out.get('unresolved')!=[] or out.get('inconclusive_reason','missing') is not None:
        return False
    if any(out.get(k) for k in ('cutoffs','pending','timeout','truncated','unresolved_pairs','error')):
        return False
    cs=out.get('certificates')
    if not isinstance(cs,list): return False
    if out.get('result')=='VER': return not initial and not cs
    if out.get('result')!='AMB' or not cs: return False
    for c in cs:
        d=c if isinstance(c,dict) else vars(c) if hasattr(c,'__dict__') else {}
        try:
            if not all(isinstance(d[k],(tuple,list)) for k in ('sigma_N','sigma_F','phi')): return False
            if not d['sigma_N'] or not d['sigma_F']: return False
            lo,hi=map(Fraction,d['overlap'])
            if lo<0 or lo>hi: return False
        except (KeyError,TypeError,ValueError,ZeroDivisionError):
            return False
    return True

def cached_complete(cache, key):
    """Ignore and evict any legacy inconclusive/incomplete verifier entry."""
    value = cache.get(key)
    if complete(value):
        return True
    cache.pop(key, None)
    return False


def remember_complete(cache, key, result):
    """Only complete, conclusive analyses are reusable for repair objectives."""
    if complete(result):
        cache[key] = result


def require(out,cs):
    if not complete(out,True) or out['certificates']!=cs:
        raise ValueError(BLOCK)

def authorized(origin,candidate):
    if canonical(origin,False)!=canonical(candidate,False) or domains(origin)!=domains(candidate): return False
    for name,t in origin.transitions.items():
        x=candidate.transitions[name].interval
        if x==t.interval: continue
        if not t.is_adjustable: return False
        if x in t.admissible_intervals: continue
        r=t.authorized_range
        if not r or not r.contains(x) or r.resolution<=0: return False
        if any(v%r.resolution for v in (x.earliest,x.latest)): return False
    return True

def accept_candidate(origin,changes,verify,task):
    if not isinstance(changes,dict) or not changes.keys() <= origin.transitions.keys():
        return 'UNAUTHORIZED'
    try:
        net=origin
        for name,limits in changes.items():
            if not isinstance(limits,(list,tuple)) or len(limits)!=2:
                return 'INVALID_INTERVAL'
            net=net.copy_with_interval(name,Interval(*limits))
    except (ValueError,TypeError,KeyError,ZeroDivisionError):
        return 'INVALID_INTERVAL'
    return evaluate_candidate(origin,net,verify,task)

def evaluate_candidate(origin,net,verify,task):
    if not authorized(origin,net): return 'UNAUTHORIZED'
    try: out=verify(net)
    except TimeoutError: return BLOCK
    if not complete(out): return BLOCK
    if not task(net): return 'TASK_FAILED'
    return out['result']
