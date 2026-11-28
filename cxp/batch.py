"""Experimental batch SDK: deterministic, independent integer workloads.
No automatic parallelization; consumer decomposes and reduces explicitly.
"""
import base64, hashlib, time, threading, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from collections import Counter
from .protocol import PROFILE, task, Problem, uid, encode, MAX_BODY, isid
from .client import Client, run_guest, provider
from .broker import TERMINAL

# Small auditable binary builder for the existing restricted i32 Wasm profile.
def uleb(n):
    out=bytearray()
    while n>=128: out.append((n&127)|128); n >>=7
    out.append(n); return bytes(out)
def sleb(n):
    out=bytearray()
    while True:
        b=n&127; n >>=7
        done=(n==0 and not b&64) or (n==-1 and b&64)
        out.append(b if done else b|128)
        if done:return bytes(out)
def op(code,*args): return bytes([code])+b''.join(uleb(a) for a in args)
def get(i):return op(0x20,i)
def set_(i):return op(0x21,i)
def c(n):return b'\x41'+sleb(n)
def section(i,b):return bytes([i])+uleb(len(b))+b
def module(nargs,nlocals,code):
    typ=b'\x01\x60'+uleb(nargs)+b'\x7f'*nargs+b'\x01\x7f'
    body=b'\x01'+uleb(nlocals)+b'\x7f'+code+b'\x0b'
    return b'\0asm\x01\0\0\0'+section(1,typ)+section(3,b'\x01\0')+section(7,b'\x01\x03run\0\0')+section(10,b'\x01'+uleb(len(body))+body)
ADD=b'\x6a'; MUL=b'\x6c'; LT=b'\x48'; GE=b'\x4e'; GT=b'\x4a'; EQZ=b'\x45'; REM=b'\x6f'; END=b'\x0b'; BLOCK=b'\x02\x40'; LOOP=b'\x03\x40'; IF=b'\x04\x40'
def inc(i):return get(i)+c(1)+ADD+set_(i)
def prime_module():
    # params: n,end; locals: d,count,prime. All intermediates bounded by SDK.
    return module(2,3,BLOCK+LOOP+get(0)+get(1)+GE+op(0x0d,1)+
        get(0)+c(2)+GE+IF+c(1)+set_(4)+c(2)+set_(2)+BLOCK+LOOP+
        get(2)+get(2)+MUL+get(0)+GT+op(0x0d,1)+
        get(0)+get(2)+REM+EQZ+IF+c(0)+set_(4)+op(0x0c,2)+END+
        inc(2)+op(0x0c,0)+END+END+get(3)+get(4)+ADD+set_(3)+END+
        inc(0)+op(0x0c,0)+END+END+get(3))
def grid_module():
    # params: row,end,grid; locals: x,count. Count lattice points inside quarter circle.
    # (x*x+y*y <= grid*grid); n <= 20000, so sum fits signed i32.
    return module(3,2,BLOCK+LOOP+get(0)+get(1)+GE+op(0x0d,1)+c(0)+set_(3)+BLOCK+LOOP+
        get(3)+get(2)+GE+op(0x0d,1)+get(3)+get(3)+MUL+get(0)+get(0)+MUL+ADD+
        get(2)+get(2)+MUL+GT+EQZ+IF+inc(4)+END+inc(3)+op(0x0c,0)+END+END+
        inc(0)+op(0x0c,0)+END+END+get(4))
MODULES={'primes':prime_module(),'pi-grid':grid_module()}

def make_task(workload,start,end,size):
    if workload not in MODULES or type(size) is not int or type(start) is not int or type(end) is not int:raise ValueError('Invalid workload or range')
    limit=50_000_000 if workload=='primes' else 20_000
    if not 2<=size<=limit or not (0<=start<end<=size):raise ValueError('Workload range out of bounds')
    raw=MODULES[workload]
    t={'profile':PROFILE,'module_b64':base64.b64encode(raw).decode(),'module_sha256':hashlib.sha256(raw).hexdigest(),
       'args':[start,end]+([size] if workload=='pi-grid' else []),'limits':{'wall_ms':8000,'memory_bytes':1048576},'max_attempts':3,'queue_ttl_ms':300000}
    task(t);return t

def plan(workload,size,chunks):
    if type(chunks) is not int or not 1<=chunks<=32 or chunks>size:raise ValueError('Use 1..32 nonempty chunks')
    edges=[0]
    for i in range(1,chunks):
        guess=round(size*(i/chunks)**(2/3)) if workload=='primes' else i*size//chunks
        edges.append(max(edges[-1]+1,min(guess,size-(chunks-i))))
    edges.append(size)
    return [make_task(workload,a,b,size) for a,b in zip(edges,edges[1:])]

def reduce_result(workload,size,values):
    n=sum(values)
    return {'count':n,**({'pi_estimate':4*n/(size*size)} if workload=='pi-grid' else {})}

def local(tasks,workers=1,measure=None):
    start=time.perf_counter()
    def execute(t):
        m={} if measure is not None else None
        r=run_guest(t,time.monotonic()+9,m)
        if measure is not None:measure.append(m)
        if r['outcome']!='ok':raise RuntimeError('Local computation failed: '+str(r))
        return r['value']
    if workers==1:values=list(map(execute,tasks))
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:values=list(pool.map(execute,tasks))
    return values,time.perf_counter()-start

def distributed(c,tasks,timeout=120):
    """Use owner-scoped batched status reads. Cancellation is best effort on error."""
    ids=[]; keys=[uid() for _ in tasks];start=time.perf_counter();deadline=time.monotonic()+timeout
    try:
        def post(path,payload,key):
            try:return c.call('POST',path,payload,key=key)
            except OSError as e:
                import ssl
                if isinstance(e,ssl.SSLError):raise
                return c.call('POST',path,payload,key=key)
        payload={'tasks':tasks}
        grouped=False
        if len(encode(payload))<=MAX_BODY:
            try:
                r=post('/batch/submit',payload,uid())
                rows=r['tasks']
                if r.get('extension')!='batch-submit-v1' or len(rows)!=len(tasks) or not all(isid(row['task_id']) for row in rows):raise RuntimeError('Invalid batch submit response')
                ids.extend(row['task_id'] for row in rows)
                if len(set(ids))!=len(ids):raise RuntimeError('Duplicate task IDs')
                grouped=True
            except Problem as e:
                if e.status!=404:raise
        if not grouped:
            for t,key in zip(tasks,keys):
                if time.monotonic()>=deadline:raise TimeoutError('Batch deadline reached')
                ids.append(post('/tasks',t,key)['task_id'])
        path='/batch/status?ids='+','.join(ids)
        while time.monotonic()<deadline:
            data=c.call('GET',path)
            if data.get('extension')!='batch-metrics-v1':raise RuntimeError('Unsupported batch metrics extension')
            rows=data['tasks']
            if [r['task_id'] for r in rows]!=ids:raise RuntimeError('Invalid batch status response')
            if any(r['state'] in TERMINAL and r['state']!='SUCCEEDED' for r in rows):raise RuntimeError('Batch task failed: '+str([(r['task_id'],r['state'],r['reason']) for r in rows if r['state'] in TERMINAL and r['state']!='SUCCEEDED']))
            if all(r['state']=='SUCCEEDED' for r in rows):return [r['result']['value'] for r in rows],time.perf_counter()-start,rows
            time.sleep(.35)
        raise TimeoutError('Batch still pending; task IDs: '+','.join(ids))
    except (Exception,KeyboardInterrupt):
        for i in ids:
            try:c.call('POST','/tasks/'+i+'/cancel',{})
            except Exception:pass
        raise

def report(workload,size,values,elapsed,rows=None):
    r={'workload':workload,'size':size,'chunks':len(values),'result':reduce_result(workload,size,values),'elapsed_s':round(elapsed,4)}
    if rows is not None:
        ms=[x['metrics'] for x in rows]
        r['broker_metrics']={'attempts':sum(x['attempts'] for x in rows),'queue_to_last_lease_ms_sum':sum(x['queue_to_last_lease_ms'] or 0 for x in ms),'last_lease_to_terminal_ms_sum':sum(x['last_lease_to_terminal_ms'] or 0 for x in ms),'module_bytes_submitted':sum(x['module_bytes'] for x in ms)}
    return r

def benchmark(workload,size,chunks,workers):
    from .__main__ import initialize, server, creds, pin
    tasks=plan(workload,size,chunks)
    # Same module, same ranges, same isolated process model in both runs.
    local_measure=[];parallel_measure=[];remote_measure=[]
    vals,elapsed=local(tasks,measure=local_measure)
    parallel,parallel_s=local(tasks,workers,measure=parallel_measure)
    if parallel!=vals:raise RuntimeError('Local parallel results differ')
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);initialize(d);s=server(d,'127.0.0.1',0);st=threading.Thread(target=s.serve_forever,daemon=True);st.start()
        cs=creds(d);url=f'https://127.0.0.1:{s.server_port}'
        def client(name):return Client(url,pin(d),cs[name]['token'])
        stop=threading.Event();counts=Counter();guard=threading.Lock();threads=[]
        def work(name):
            def show(msg):
                if msg.startswith('Task ') and "'outcome': 'ok'" in msg:
                    with guard:counts[name]+=1
            def measure(i,m):
                with guard:remote_measure.append(dict(m,task_id=i))
            provider(client(name),stop=stop,show=show,measure=measure)
        try:
            for name in ('provider-a','provider-b')[:workers]:
                th=threading.Thread(target=work,args=(name,),daemon=True);th.start();threads.append(th)
            remote,seconds,rows=distributed(client('consumer'),tasks)
            if vals!=remote:raise RuntimeError('Local and broker results differ')
        finally:
            stop.set()
            for th in threads:th.join(12)
            s.shutdown();s.server_close();st.join();s.market.close()
        def totals(ms):return {'samples':len([m for m in ms if 'guest_cpu_us' in m]),'guest_cpu_us_sum':sum(m.get('guest_cpu_us',0) for m in ms),'guest_wall_us_sum':sum(m.get('guest_wall_us',0) for m in ms)}
        return {'guest_process_measurements':{'local_sequential':totals(local_measure),'local_parallel':totals(parallel_measure),'broker_parallel':totals(remote_measure)},'scope':'one physical host; loopback HTTPS; separate guest processes','local_sequential':report(workload,size,vals,elapsed),'local_parallel':report(workload,size,parallel,parallel_s),'broker_parallel':report(workload,size,remote,seconds,rows),'provider_completed_chunks':dict(counts),'speedup_vs_sequential':round(elapsed/seconds,3),'speedup_vs_local_parallel':round(parallel_s/seconds,3),'verified_equal_chunks':True}
