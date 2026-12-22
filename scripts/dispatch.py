"""Server-only correctness dispatch with one resource-limited worker per request."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse,json,os,subprocess,sys,time

parser=argparse.ArgumentParser()
parser.add_argument("output")
parser.add_argument("--groups",nargs="+",required=True)
parser.add_argument("--limit",type=int)
parser.add_argument("--workers",type=int,default=4)
args=parser.parse_args()
out=Path(args.output)
out.mkdir(exist_ok=False,parents=True)
root=Path.cwd()
scope=json.loads(Path("manifests/frozen_test_plan.json").read_text())["rows"]
chosen=[r for r in scope if r["group"] in args.groups]
if args.limit is not None:chosen=chosen[:args.limit]
env=dict(os.environ,PYTHONPATH=os.pathsep.join((str(root/"production"),str(root))),
         PYTHONDONTWRITEBYTECODE="1",PYTHONHASHSEED="0",OMP_NUM_THREADS="1",
         OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="1",BLIS_NUM_THREADS="1",NUMEXPR_NUM_THREADS="1")
times=dict(regression=(60,2),generated=(120,4),historical=(300,4),manufacturing=(1800,8),
           adjustment=(120,4),metamorphic=(120,4))

def call(job):
    mode,row=job
    seconds,gib=times[row["group"]]
    row=dict(row,mode=mode,memory_bytes=gib<<30)
    start=time.monotonic()
    try:
        import psutil
        from tempfile import TemporaryFile
        with TemporaryFile(mode='w+') as stdout, TemporaryFile(mode='w+') as stderr:
            proc=subprocess.Popen([sys.executable,"scripts/execute.py",json.dumps(row)],
                env=dict(env,A1_FULL=str(int(row["group"]=="regression"))),stdout=stdout,stderr=stderr)
            live=psutil.Process(proc.pid)
            while proc.poll() is None:
                try:
                    if live.memory_info().rss>gib<<30:
                        proc.kill(); proc.wait(); break
                except psutil.NoSuchProcess: pass
                if time.monotonic()-start>=seconds:
                    proc.kill(); proc.wait()
                    raise subprocess.TimeoutExpired(proc.args,seconds)
                time.sleep(.05)
            stdout.seek(0); stderr.seek(0)
            proc.stdout=stdout.read(); proc.stderr=stderr.read()
        if proc.returncode:
            result=dict(verdict="INC",complete=False,execution_status="EXCEPTION",stderr=proc.stderr,exit=proc.returncode)
        else:
            result=json.loads(proc.stdout)
            result["execution_status"]="RETURNED"
            if proc.stderr:
                result["stderr"]=proc.stderr
    except subprocess.TimeoutExpired:
        result=dict(verdict="INC",complete=False,execution_status="WALL_TIMEOUT")
    result.update(id=row["id"],mode=mode,group=row["group"],digest=row["digest"],wall_seconds=time.monotonic()-start,
                  time_limit=seconds,memory_limit=gib<<30)
    dst=out/f"{row['id']}.{mode}.json"
    tmp=dst.with_suffix(".tmp")
    tmp.write_text(json.dumps(result,separators=(",",":"))+"\n")
    tmp.replace(dst)
    return result["id"],mode,result["verdict"],result["execution_status"]

with ThreadPoolExecutor(max_workers=args.workers) as pool:
    for result in pool.map(call,((mode,row) for row in chosen for mode in ("proposed","reference","independent"))):
        print(*result,flush=True)
