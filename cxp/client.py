import ssl, http.client, hashlib, hmac, time, subprocess, shutil, os, sys, json, tempfile
from pathlib import Path
from urllib.parse import urlsplit
from .protocol import *
class Client:
    def __init__(self,url,pin,token):
        u=urlsplit(url)
        if u.scheme!='https' or not u.hostname or u.username or u.password or u.path not in ('','/') or u.query or u.fragment: raise ValueError('Use https://HOST:PORT only')
        if not re.fullmatch('[0-9a-f]{64}',pin): raise ValueError('Pin must be 64 lowercase hex characters')
        self.host=u.hostname; self.port=u.port or 443; self.pin=pin; self.token=token
    def call(self,method,path,x=None,key=None):
        context=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT); context.minimum_version=ssl.TLSVersion.TLSv1_3; context.check_hostname=False; context.verify_mode=ssl.CERT_NONE
        c=http.client.HTTPSConnection(self.host,self.port,timeout=4,context=context)
        try:
            c.connect(); actual=hashlib.sha256(c.sock.getpeercert(binary_form=True)).hexdigest()
            if not hmac.compare_digest(actual,self.pin): raise ssl.SSLError('Certificate pin mismatch; no credentials sent')
            headers={'Authorization':'Bearer '+self.token,'Accept':'application/json','Connection':'close'}
            raw=None
            if method=='POST':
                raw=encode(x); headers['Content-Type']='application/json'
                if path!='/providers/pull': headers['Idempotency-Key']=key or uid()
            c.request(method,PREFIX+path,body=raw,headers=headers)
            response=c.getresponse(); data=response.read(MAX_BODY+1)
            if len(data)>MAX_BODY: raise ValueError('Oversize response')
            obj_=decode(data) if data else None
            if response.status>=400: raise Problem(response.status,obj_.get('code','unknown') if isinstance(obj_,dict) else 'unknown')
            if response.status not in (200,201,204): raise ValueError('Unexpected response; redirects are not followed')
            return obj_
        finally: c.close()

def run_guest(t,deadline,metrics=None,strict_linux=False):
    node=shutil.which('node') or shutil.which('nodejs')
    if not node: return {'outcome':'error','code':'provider_failure'}
    try: task(t)
    except Problem: return {'outcome':'error','code':'invalid_module'}
    left=min(t['limits']['wall_ms']/1000,deadline-time.monotonic()-.1)
    if left<=0: return {'outcome':'error','code':'limit'}
    # Deliberately omit credentials, PATH and inherited application environment.
    env={k:os.environ[k] for k in ('SystemRoot','WINDIR','TEMP','TMP') if k in os.environ}
    try:
        with tempfile.TemporaryDirectory() as work:
            guest=str(Path(__file__).with_name('guest.js').resolve())
            command=[node,'--permission','--allow-fs-read='+guest,'--disable-wasm-trap-handler','--max-old-space-size=64',guest]
            if strict_linux:
                if not sys.platform.startswith('linux') or not Path('/usr/bin/prlimit').is_file():return {'outcome':'error','code':'provider_failure'}
                command=[sys.executable,'-I','-S',str(Path(__file__).with_name('linux_guard.py').resolve()),*command]
            if sys.platform.startswith('linux') and Path('/usr/bin/prlimit').is_file():
                command=['/usr/bin/prlimit','--as=2147483648','--cpu=11','--fsize=0','--nofile=64','--core=0','--']+command
            p=subprocess.run(command,input=encode(t),stdout=subprocess.PIPE,stderr=subprocess.PIPE if metrics is not None else subprocess.DEVNULL,timeout=left,env=env,cwd=work,check=False)
        if p.returncode: return {'outcome':'error','code':'provider_failure'}
        result=decode(p.stdout); completion(result)
        if metrics is not None and result['outcome']=='ok':
            for line in p.stderr.splitlines():
                if line.startswith(b'CXP_METRICS '):
                    try:
                        v=decode(line[len(b'CXP_METRICS '):]);obj(v,'guest_cpu_us guest_wall_us')
                        for n in v.values():integer(n,0,10**12)
                    except Problem:continue
                    metrics.update(v);break
        return result
    except subprocess.TimeoutExpired: return {'outcome':'error','code':'limit'}
    except (OSError,Problem,ValueError): return {'outcome':'error','code':'provider_failure'}

def provider(c,stop=None,once=False,show=print,measure=None,strict_linux=False):
    if not (shutil.which('node') or shutil.which('nodejs')): raise RuntimeError('Install Node.js 22 or newer first')
    if strict_linux:
        if not sys.platform.startswith('linux') or not Path('/usr/bin/prlimit').is_file():raise RuntimeError('--strict-linux requires Linux and /usr/bin/prlimit')
        probe=subprocess.run([sys.executable,'-I','-S',str(Path(__file__).with_name('linux_guard.py').resolve()),'--probe'],capture_output=True,timeout=5)
        if probe.returncode!=0:raise RuntimeError('Linux seccomp guard unavailable: '+probe.stderr.decode(errors='replace')[:200])
    last=0; pull_path="/providers/pull-wait"
    try:
        while not (stop and stop.is_set()):
            try:
                if time.monotonic()-last>=8:
                    c.call('POST','/providers/offer',{'profiles':[PROFILE],'slots':1,'memory_bytes_per_slot':16777216,'max_wall_ms':10000});last=time.monotonic()
                start=time.monotonic(); request={'pull_id':uid()}
                try:l=c.call('POST',pull_path,request)
                except Problem as e:
                    if e.status!=404 or pull_path=='/providers/pull':raise
                    pull_path='/providers/pull';start=time.monotonic();l=c.call('POST',pull_path,request)
                if l:
                    deadline=start+l['lease_ttl_ms']/1000
                    if deadline-time.monotonic()>.2:
                        metrics={} if measure is not None else None
                        result=run_guest(l['task'],deadline,metrics,strict_linux=strict_linux)
                        if time.monotonic()<deadline:
                            c.call('POST','/leases/'+l['lease_id']+'/complete',result)
                            show(f"Task {l['task_id']} -> {result}")
                            if measure is not None and metrics and result['outcome']=='ok':measure(l['task_id'],metrics)
                    if once: return
                else:
                    pause=1.1 if time.monotonic()-start<1 else .1
                    if stop: stop.wait(pause)
                    else: time.sleep(pause)
            except Problem as e:
                if e.status in (401,403): raise
                show(str(e)); time.sleep(60 if e.status==429 else 2)
            except ssl.SSLError: raise
            except OSError as e: show(f'Broker unavailable: {e}'); time.sleep(2)
    finally:
        try: c.call('POST','/providers/offer',{'profiles':[PROFILE],'slots':0,'memory_bytes_per_slot':16777216,'max_wall_ms':10000})
        except Exception: pass
