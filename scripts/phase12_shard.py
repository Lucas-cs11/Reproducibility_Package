"""Frozen bounded regression subset dispatcher. Reuse imports only, fresh request namespace, no retries."""
import json,time,subprocess,sys,psutil,os,threading,queue
from pathlib import Path
if sys.argv[1]=='worker':
    import runpy,traceback
    for line in sys.stdin:
        sys.argv=['scripts/execute.py',line]
        try:
            runpy.run_path('scripts/execute.py',run_name='__main__')
        except Exception:
            print(json.dumps(dict(execution_status='EXCEPTION',verdict='INC',complete=False,stderr=traceback.format_exc())))
        sys.stdout.flush()
    sys.exit()
from concurrent.futures import ThreadPoolExecutor
import argparse
parser=argparse.ArgumentParser();parser.add_argument("output");parser.add_argument("--groups",nargs="+",required=True);parser.add_argument("--workers",type=int,default=1);parser.add_argument("--shard",type=int,required=True);args=parser.parse_args()
out=Path(args.output);out.mkdir()
limits=dict(regression=(60,2),generated=(120,4),historical=(1800,4),manufacturing=(1800,8),metamorphic=(120,4))
import hashlib
manifest=Path('manifests/frozen_test_plan.json')
selection=json.load(open('manifests/remaining_plan.json'))
assert hashlib.sha256(manifest.read_bytes()).hexdigest()==selection['source_manifest_sha256']
ids=selection['shards'][args.shard]
rows=[r for r in json.loads(manifest.read_text())['rows'] if r['id'] in ids]
assert len(rows)==len(set(ids)) and {r['id'] for r in rows}==set(ids)
(out.parent/'shard_plan.json').write_text(json.dumps({'rows':rows}))
jobs=queue.Queue()
for row in sorted(rows,key=lambda r:{'historical':0,'manufacturing':1}.get(r['group'],2)):
    if row['group'] in limits and row['group'] in args.groups:
        for mode in ('proposed','reference','independent'):jobs.put(dict(row,mode=mode))
def worker(i):
    import selectors
    proc=None
    try:
        while True:
            try: r=jobs.get_nowait()
            except queue.Empty:break
            if proc is None:
                proc=subprocess.Popen([sys.executable,'-u',__file__,'worker'],stdin=subprocess.PIPE,stdout=subprocess.PIPE)
                watch=psutil.Process(proc.pid)
                sel=selectors.DefaultSelector();sel.register(proc.stdout,selectors.EVENT_READ)
            t=time.monotonic()
            sec,gib=limits[r['group']]
            proc.stdin.write(json.dumps(r).encode()+b'\n');proc.stdin.flush()
            peak=0
            while True:
                try:peak=max(peak,watch.memory_info().rss)
                except psutil.NoSuchProcess:pass
                why='WALL_TIMEOUT' if time.monotonic()-t>sec else 'RSS_LIMIT' if peak>gib<<30 else None
                if not why and not sel.select(.05):continue
                data=None if why else proc.stdout.readline()
                if not data:
                    proc.kill();proc.wait();sel.close();proc=None
                    v=dict(complete=False,verdict='INC',execution_status=why or 'WORKER_EXIT')
                else:
                    v=json.loads(data)
                    v.setdefault('execution_status','RETURNED')
                break
            v.update({k:r[k] for k in ('id','mode','group','digest')})
            v.update(wall_seconds=time.monotonic()-t,time_limit=sec,memory_limit=gib<<30,worker=i,sampled_process_peak=peak)
            dst=out/(r['id']+'.'+r['mode']+'.json')
            tmp=dst.with_suffix('.tmp')
            tmp.write_text(json.dumps(v,separators=(',',':')));tmp.replace(dst)
            print(r['id'],r['mode'],v['verdict'],v['execution_status'],flush=True)
    finally:
        if proc:
            proc.stdin.close();proc.wait();sel.close()
with ThreadPoolExecutor(args.workers) as pool:list(pool.map(worker,range(args.workers)))
assert len(list(out.glob('*.json')))==sum(3 for row in rows if row['group'] in limits and row['group'] in args.groups)
