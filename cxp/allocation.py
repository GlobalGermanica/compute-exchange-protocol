"""Conservative, opt-in calibrated routing for the known batch workloads."""
import hashlib, json, math, os, platform, re, ssl, time, tempfile, statistics, shutil, subprocess
from pathlib import Path
from . import batch
from .protocol import PROFILE, Problem

MAX_AGE=86400
MARGIN=.20
FIELDS={'extension','profile','slots','free_slots','relay_slots','queued','leased','cooperative','capacity_id'}

def capacity(c):
    start=time.perf_counter(); v=c.call('GET','/allocation/capacity'); rtt=time.perf_counter()-start
    if not isinstance(v,dict) or set(v)!=FIELDS or v['extension']!='allocation-v1' or v['profile']!=PROFILE:raise ValueError('Unsupported allocation capacity')
    if any(type(v[k]) is not int or not 0<=v[k]<=10**6 for k in ('slots','free_slots','relay_slots','queued','leased')) or v['free_slots']>v['slots'] or type(v['cooperative']) is not bool or not isinstance(v['capacity_id'],str) or not re.fullmatch('[a-f0-9]{64}',v['capacity_id']):raise ValueError('Malformed allocation capacity')
    return v,rtt

def eligible(v):
    if v['cooperative']:return 'cooperative broker: automatic credit spending disabled'
    if v['relay_slots']:return 'relay capacity is not calibrated'
    if not v['slots']:return 'no compatible providers'
    if v['queued'] or v['leased'] or v['free_slots']!=v['slots']:return 'broker is busy; calibration does not model contention'
    return None

def identity(c):
    return hashlib.sha256(json.dumps([c.host,c.port,c.pin],separators=(',',':')).encode()).hexdigest()

def host_id():
    node=shutil.which('node') or shutil.which('nodejs')
    if not node:raise RuntimeError('Install Node.js 22 or newer first')
    # Detect a changed runtime or machine without recording identifiers in plain text.
    runtime=subprocess.check_output([node,'--version'],timeout=5).decode().strip()
    return hashlib.sha256(json.dumps([platform.node(),platform.machine(),platform.system(),os.cpu_count(),runtime]).encode()).hexdigest()

def work(w,n):return n**(1.5 if w=='primes' else 2)

def read_model(path):
    try:
        if path.stat().st_size>65536: return None
        v=json.loads(path.read_text());return v if isinstance(v,dict) else None
    except (OSError,ValueError,UnicodeError):return None

def write_model(path,model):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False) as f:
        name=f.name
        try:json.dump(model,f,indent=2,allow_nan=False);f.write('\n');f.flush();os.fsync(f.fileno())
        except BaseException:f.close();os.unlink(name);raise
    try:os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)

def calibrate(c,w,small,large,chunks,workers,repeats=3,timeout=120):
    if not 2<=small<large or not 2<=repeats<=5:raise ValueError('Require increasing sizes and 2..5 repetitions')
    plans=[batch.plan(w,n,chunks) for n in (small,large)]
    host=host_id();v,rtt=capacity(c)
    if eligible(v):raise ValueError('Calibration refused: '+eligible(v))
    points=[];rtts=[rtt]
    for n,tasks in zip((small,large),plans):
        ls=[];rs=[]
        for i in range(repeats):
            current,rt=capacity(c);rtts.append(rt)
            if eligible(current) or current['capacity_id']!=v['capacity_id']:raise RuntimeError('Broker availability changed during calibration; retry later')
            def local():return batch.local(tasks,workers)
            def remote():return batch.distributed(c,tasks,timeout)[:2]
            if i%2: rv,rt=remote();lv,lt=local()
            else:lv,lt=local();rv,rt=remote()
            if lv!=rv:raise RuntimeError('Local and broker calibration results differ')
            ls.append(lt);rs.append(rt)
            current,rt=capacity(c);rtts.append(rt)
            if eligible(current) or current['capacity_id']!=v['capacity_id']:raise RuntimeError('Broker availability changed during calibration; retry later')
        points.append({'size':n,'local_s':ls,'broker_s':rs,'verified_count':sum(lv)})
    return {'version':1,'created':time.time(),'broker':identity(c),'host':host,'workload':w,'chunks':chunks,'workers':workers,'capacity_id':v['capacity_id'],'slots':v['slots'],'rtt_s':statistics.median(rtts),'points':points}

def choose(model,w,size,chunks,workers,host,broker,v,rtt,now=None):
    def local(reason):return {'route':'local','reason':reason}
    if v is None:return local('broker unavailable or unsupported; no tasks submitted')
    reason=eligible(v)
    if reason:return local(reason)
    if not model:return local('no valid calibration; run calibrate first')
    now=time.time() if now is None else now
    def finite(x):return type(x) in (float,int) and math.isfinite(x) and x>0
    try:
        if model['version']!=1 or not finite(model['created']) or not 0<=now-model['created']<=MAX_AGE:return local('calibration expired or invalid')
        if (model['workload'],model['chunks'],model['workers'],model['host'],model['broker'])!=(w,chunks,workers,host,broker):return local('calibration does not match workload, client or broker')
        if model['capacity_id']!=v['capacity_id'] or model['slots']!=v['slots']:return local('provider configuration changed; recalibrate')
        a,b=model['points'];low,high=a['size'],b['size']
        if type(low) is not int or type(high) is not int or not 2<=low<high or not low<=size<=high:return local('outside calibrated size range')
        if not finite(model['rtt_s']) or not finite(rtt):return local('invalid latency measurements')
        for p in (a,b):
            for k in ('local_s','broker_s'):
                x=p[k]
                if type(x) is not list or not 2<=len(x)<=5 or not all(finite(y) for y in x):return local('invalid calibration samples')
        f=(work(w,size)-work(w,low))/(work(w,high)-work(w,low))
        def interp(x,y):return x+(y-x)*f
        # Favor local when uncertain: fastest measured local vs slowest measured broker.
        lt=interp(min(a['local_s']),min(b['local_s']))
        rt=interp(max(a['broker_s']),max(b['broker_s']))
        # Heuristic surcharge for a slower HTTPS path; never discount observed broker time.
        rt+=max(0,rtt-model['rtt_s'])*(chunks*3+2)
        remote=rt<=lt*(1-MARGIN)
        return {'route':'broker' if remote else 'local','reason':'predicted broker advantage clears 20% margin' if remote else 'broker advantage does not clear 20% margin','estimated_local_s':round(lt,4),'estimated_broker_s':round(rt,4),'capacity_slots':v['slots'],'probe_rtt_s':round(rtt,5),'minimum_saving_fraction':MARGIN}
    except (KeyError,TypeError,ValueError,OverflowError,IndexError):return local('invalid calibration data')

def decision(c,model,w,size,chunks,workers):
    if c is None or model is None:return {'route':'local','reason':'no broker configuration or calibration; no tasks submitted'}
    try:v,rtt=capacity(c)
    except ssl.SSLError:raise # Never silently downgrade a failed authentication or pin.
    except Problem as e:
        if e.status in (401,403):raise
        return {'route':'local','reason':'broker capacity query failed; no tasks submitted'}
    except (OSError,ValueError):return {'route':'local','reason':'broker unavailable or unsupported; no tasks submitted'}
    return choose(model,w,size,chunks,workers,host_id(),identity(c),v,rtt)

def execute(c,model,w,size,chunks,workers,route='auto',timeout=120):
    tasks=batch.plan(w,size,chunks)
    start=time.perf_counter()
    d=decision(c,model,w,size,chunks,workers) if route=='auto' else {'route':route,'reason':'explicit user override'}
    decision_s=time.perf_counter()-start
    if d['route']=='local':
        vals,elapsed=batch.local(tasks,workers);out=batch.report(w,size,vals,elapsed)
    else:
        if c is None:raise ValueError('Broker connection required')
        vals,elapsed,rows=batch.distributed(c,tasks,timeout);out=batch.report(w,size,vals,elapsed,rows)
    # Never automatically rerun a failed submitted remote job locally: outcome/spend may be ambiguous.
    return dict(out,allocation=d,decision_s=round(decision_s,4),total_elapsed_s=round(time.perf_counter()-start,4))

def demo():
    """Temporary one-host broker; no existing credentials or model modified."""
    import threading
    from .__main__ import initialize, server, creds, pin
    from .client import Client, provider
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);initialize(d);s=server(d,'127.0.0.1',0)
        st=threading.Thread(target=s.serve_forever,daemon=True);st.start();cs=creds(d);url=f'https://127.0.0.1:{s.server_port}'
        def client(name):return Client(url,pin(d),cs[name]['token'])
        stop=threading.Event();threads=[];c=client('consumer')
        try:
            for name in ('provider-a','provider-b'):
                t=threading.Thread(target=provider,args=(client(name),),kwargs={'stop':stop,'show':lambda _:None},daemon=True);t.start();threads.append(t)
            deadline=time.monotonic()+8
            while capacity(c)[0]['free_slots']!=2:
                if time.monotonic()>deadline:raise RuntimeError('Providers did not register')
                time.sleep(.1)
            model=calibrate(c,'primes',500000,4000000,8,2,repeats=3)
            size=2000000
            automatic=execute(c,model,'primes',size,8,2)
            local=execute(None,None,'primes',size,8,2,'local')
            remote=execute(c,None,'primes',size,8,2,'broker')
            if not automatic['result']==local['result']==remote['result']=={'count':148933}:raise RuntimeError('Allocation demo result mismatch')
            return {'scope':'one physical host; two provider threads; loopback HTTPS','calibration':model,'automatic':automatic,'forced_local':local,'forced_broker':remote,'verified_equal_results':True}
        finally:
            stop.set()
            for t in threads:t.join(12)
            s.shutdown();s.server_close();st.join();s.market.close()
