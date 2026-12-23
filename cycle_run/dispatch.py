"""External RSS/wall budget, isolated children, same-slot sequential pairs, receipts and atomic writes."""
import argparse,hashlib,json,os,platform,subprocess,sys,time,signal
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import psutil
from cycle_run.gate import gate
def digest(x):return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def environment():
    import numpy,scipy
    cpu=next((x.split(':',1)[1].strip() for x in Path('/proc/cpuinfo').read_text().splitlines() if x.startswith('model name')),platform.processor())
    return dict(host=platform.node(),cpu=cpu,os=platform.platform(),python=platform.python_version(),numpy=numpy.__version__,scipy=scipy.__version__,psutil=psutil.__version__,cpu_count=os.cpu_count(),runner=os.getenv('RUNNER_NAME','local'),runner_image=os.getenv('ImageVersion','local'),job=os.getenv('GITHUB_JOB','local'),run_id=os.getenv('GITHUB_RUN_ID','local'),threads={k:os.getenv(k) for k in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','NUMEXPR_NUM_THREADS','BLIS_NUM_THREADS')})
def terminate(p):
    try:os.killpg(p.pid,signal.SIGKILL)
    except ProcessLookupError:pass
    p.wait()
def run_one(r,out,env,driver,runid,mem_gib):
    tid=r['task_id'];target=out/(tid+'.json');assert not target.exists()
    req=out.parent/'requests';req.mkdir(exist_ok=True);rp=req/(tid+'.json');cp=req/(tid+'.child.json');log=req/(tid+'.stderr')
    bound=float(r['time_budget_s']);maxrss=int(mem_gib*2**30);base=dict(r,run_id=runid,environment_digest=digest(env),driver_digest=driver,attempt=1,memory_budget_bytes=maxrss)
    rp.write_text(json.dumps(r,separators=(',',':')))
    start=time.monotonic();peak=0;stop=None
    with log.open('wb') as lf:
        p=subprocess.Popen([sys.executable,'cycle_run/entry.py',str(rp),str(cp)],stdout=lf,stderr=lf,start_new_session=True)
        try:
            q=psutil.Process(p.pid)
            while p.poll() is None:
                try:peak=max(peak,sum(x.memory_info().rss for x in [q,*q.children(recursive=True)]))
                except (psutil.NoSuchProcess,psutil.AccessDenied):pass
                if peak>maxrss:stop='RSS_LIMIT';break
                if time.monotonic()-start>bound:stop='WALL_TIMEOUT';break
                time.sleep(.02)
            if stop:terminate(p)
        finally:
            if p.poll() is None:terminate(p)
    elapsed=time.monotonic()-start
    if stop:
        value=dict(base,execution_status=stop,verdict='INC',complete=False,raw=None,lp_calls=None,inconclusive_reason=stop,wall_time_seconds=elapsed,sampled_peak_rss_bytes=peak)
    elif p.returncode!=0 or not cp.is_file():
        value=dict(base,execution_status='PROCESS_ERROR',verdict=None,complete=False,raw=None,lp_calls=None,wall_time_seconds=elapsed,sampled_peak_rss_bytes=peak,worker_exit=p.returncode,stderr=log.read_text(errors='replace')[-3000:])
    else:
        x=json.loads(cp.read_text())
        if max(x['child_finished']-start,elapsed)>bound:
            value=dict(base,execution_status='WALL_TIMEOUT',verdict='INC',complete=False,raw=None,lp_calls=None,inconclusive_reason='WALL_TIMEOUT',wall_time_seconds=elapsed,sampled_peak_rss_bytes=peak)
        elif max(peak,x['child_peak_rss_kib']*1024)>maxrss:
            value=dict(base,execution_status='RSS_LIMIT',verdict='INC',complete=False,raw=None,lp_calls=None,inconclusive_reason='RSS_LIMIT',wall_time_seconds=elapsed,sampled_peak_rss_bytes=max(peak,x['child_peak_rss_kib']*1024))
        else:value=dict(x,**{k:v for k,v in base.items() if k not in x},wall_time_seconds=elapsed,sampled_peak_rss_bytes=max(peak,x['child_peak_rss_kib']*1024))
        cp.unlink()
    tmp=target.with_suffix('.tmp');tmp.write_text(json.dumps(value,separators=(',',':')));tmp.replace(target)
    print(tid[:12],r['method'],value['execution_status'],value['verdict'],flush=True)
    return value
def main():
    ap=argparse.ArgumentParser();ap.add_argument('plan');ap.add_argument('output');ap.add_argument('--workers',type=int,default=2);ap.add_argument('--mem-gib',type=float,default=4);a=ap.parse_args()
    plan=json.loads(Path(a.plan).read_text())['rows'];out=Path(a.output);out.mkdir(parents=True)
    env=environment();runid=os.getenv('GITHUB_RUN_ID','local')+'-'+out.parent.name
    driver=hashlib.sha256(b''.join(Path('cycle_run',f).read_bytes() for f in ('entry.py','dispatch.py','gate.py','metrics.py'))).hexdigest()
    out.parent.joinpath('environment.json').write_text(json.dumps(env,indent=2));out.parent.joinpath('driver.sha256').write_text(driver+'\n')
    grouped=[]
    # Each evaluator's paired A4 methods run serially in one worker slot.
    for r in plan:
        if r.get('pair_id') and grouped and grouped[-1][-1].get('pair_id')==r['pair_id']:grouped[-1].append(r)
        else:grouped.append([r])
    assert all(not g[0].get('pair_id') or len(g)==2 and {r['method'] for r in g}=={'proposed','reference'} for g in grouped)
    assert len({g[0]['pair_id'] for g in grouped if g[0].get('pair_id')})==sum(bool(g[0].get('pair_id')) for g in grouped)
    def pair(g):
        for r in g:run_one(r,out,env,driver,runid,a.mem_gib)
    with ThreadPoolExecutor(a.workers) as pool:list(pool.map(pair,grouped))
    summary=gate(plan,list(out.glob('*.json')));out.parent.joinpath('gate.json').write_text(json.dumps(summary,indent=2));print(summary)
if __name__=='__main__':main()
