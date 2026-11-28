import copy, hashlib, hmac, secrets, json, sqlite3, threading, time, ssl, socket, sys, base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from .protocol import *
from . import cooperative as coop
from .state_lock import StateLock
from .storage import Store, ACTIVE_LIMIT, RETAINED_LIMIT, WINDOW
from .gateway import private_bind
TERMINAL={'SUCCEEDED','FAILED','CANCELLED','EXPIRED'}
def public(t): return {k:t[k] for k in ('task_id','state','attempts','result','reason')}
class Market:
    # Active tasks remain bounded in memory; history is indexed on disk.
    # One lock + transaction covers all state, credit and replay transitions.
    def __init__(self,path,clock=time.time,cooperative=None):
        self.allocation_secret=secrets.token_bytes(32)
        self.clock=clock; self.lock=threading.RLock(); self.changed=threading.Condition(self.lock)
        self.owner=StateLock(path); self.db=None
        try:
            self.db=sqlite3.connect(path,check_same_thread=False,isolation_level=None)
            self.db.execute('PRAGMA journal_mode=WAL')
            self.db.execute('PRAGMA synchronous=FULL')
            self.db.execute('BEGIN IMMEDIATE')
            self.store=Store(self.db)
            self.s,existing,self.saved_body=self.store.load()
            policy=coop.validate(cooperative) if cooperative is not None else None
            if existing and (self.s.get('cooperative') or {}).get('policy')!=policy:
                raise ValueError('Cooperative policy differs from stored policy; use a new state directory')
            if not existing and policy is not None: self.s['cooperative']=coop.initialize(policy)
            now=self.clock(); self.s['offers']={}
            self.clean_clock(now)
            for t in self.s['tasks'].values():
                if t['state']=='LEASED': self.retry(t,now)
            self.commit(now)
        except BaseException:
            self.close(); raise
    def close(self):
        with self.lock:
            try:
                if self.db is not None:
                    db,self.db=self.db,None; db.close()
            finally: self.owner.close()
    def lookup_task(self, task_id):
        return self.s['tasks'].get(task_id) or self.store.terminal(task_id)
    def clean_clock(self,now):
        if now<self.s['last']:
            for t in self.s['tasks'].values():
                if t['state'] not in TERMINAL: self.finish(t,'EXPIRED','deadline',now)
            self.s['offers']={}
        self.clean(now)
    def commit(self,now):
        # Archiving inside this transaction preserves terminal status and any
        # cooperative settlement together, including after process death.
        for i,t in list(self.s['tasks'].items()):
            if t['state'] in TERMINAL:
                self.store.archive(t); del self.s['tasks'][i]
        self.s['last']=max(self.s['last'],now)
        body=self.store.save(self.s,self.saved_body)
        self.db.commit(); self.saved_body=body
    def sweep(self):
        with self.lock:
            now=self.clock(); s=self.s
            due=((now<s['last'] and (s['tasks'] or s['offers'])) or
                 any(now>=t['deadline'] for t in s['tasks'].values()) or
                 any(l['expires']<=now for l in s['leases'].values()) or
                 any(o['expires']<=now for o in s['offers'].values()) or self.store.due(now))
            if not due: return False
            before=copy.deepcopy(s)
            self.db.execute('BEGIN IMMEDIATE')
            try:
                self.clean_clock(now); self.commit(now)
            except BaseException:
                self.db.rollback(); self.s=before; raise
            self.changed.notify_all(); return True
    def detach(self,t):
        if t.get('lease'): self.s['leases'].pop(t['lease'],None)
        t['lease']=None
    def finish(self,t,state,reason,now,result=None):
        self.detach(t); t.update(state=state,reason=reason,result=result,terminal=now,retention_at=max(now,self.s['last']))
    def retry(self,t,now):
        self.detach(t)
        if now>=t['deadline']: self.finish(t,'EXPIRED','deadline',now)
        elif t['attempts']>=t['request']['max_attempts']: self.finish(t,'FAILED','attempts_exhausted',now)
        else: t.update(state='QUEUED',reason=None,result=None)
    def clean(self,now):
        for t in list(self.s['tasks'].values()):
            if t['state'] in TERMINAL:
                if now-t.get('retention_at',t['terminal'])>WINDOW: del self.s['tasks'][t['task_id']]
            elif now>=t['deadline']: self.finish(t,'EXPIRED','deadline',now)
            elif t['state']=='LEASED' and self.s['leases'][t['lease']]['expires']<=now: self.retry(t,now)
        self.store.clean(now)
        self.s['offers']={k:v for k,v in self.s['offers'].items() if v['expires']>now}
    def call(self,principal,role,method,path,raw=b'',key=None):
        with self.lock:
            now=self.clock(); before=copy.deepcopy(self.s)
            self.db.execute('BEGIN IMMEDIATE')
            try:
                self.clean_clock(now)
                cleaned=copy.deepcopy(self.s)
                self.db.execute('SAVEPOINT dispatch')
                error=None
                try:
                    replay=None; digest=hashlib.sha256(raw).hexdigest()
                    if method=='POST' and path!='/providers/pull':
                        if not isid(key): bad()
                        replay=json.dumps([principal,method,path,key]); old=self.store.get('replays',replay)
                        if old:
                            if old['hash']!=digest: raise Problem(409,'idempotency_conflict')
                            status,body=old['response']; replay=None
                        elif self.store.full('replays',principal): raise Problem(503,'unavailable')
                        else: status,body=self.dispatch(principal,role,method,path,decode(raw),now)
                    else:
                        status,body=self.dispatch(principal,role,method,path,decode(raw) if method=='POST' else None,now)
                    if replay: self.store.put('replays',replay,principal,{'at':max(now,self.s['last']),'hash':digest,'response':[status,body]})
                except Problem as exc:
                    self.db.execute('ROLLBACK TO dispatch'); self.s=cleaned; error=exc
                self.db.execute('RELEASE dispatch')
                self.commit(now)
            except BaseException:
                self.db.rollback(); self.s=before; raise
            self.changed.notify_all()
            if error: raise error
            return status,body
    def pull_wait(self,p,r,raw):
        """Optional bounded long poll; use the *same* replay namespace as pull."""
        if r!='provider': raise Problem(403,'forbidden')
        x=decode(raw); obj(x,'pull_id')
        if not isid(x['pull_id']): bad()
        k=json.dumps([p,x['pull_id']]); end=time.monotonic()+1.5
        with self.changed:
            while True:
                now=self.clock(); s=self.s; o=s['offers'].get(p)
                if (self.store.get('pulls',k) is not None or now<s['last'] or not o or o['expires']<=now or
                    sum(l['provider']==p for l in s['leases'].values())>=o['value']['slots']):break
                v=o['value']; candidates=[t for t in s['tasks'].values() if t['state']=='QUEUED' and t['deadline']>now and
                    t['request']['profile'] in v['profiles'] and t['request']['limits']['memory_bytes']<=v['memory_bytes_per_slot'] and t['request']['limits']['wall_ms']<=v['max_wall_ms']]
                # Conservative wake-up: cooperative eligibility is decided only by dispatch.
                if candidates:break
                left=end-time.monotonic()
                if left<=0:break
                self.changed.wait(left)
            return self.call(p,r,'POST','/providers/pull',raw)
    def dispatch(self,p,r,m,path,x,now):
        s=self.s
        original_role=r
        cooperative='cooperative' in s
        if cooperative:
            if r not in ('consumer','provider') or path.startswith('/federation/'):
                raise Problem(403,'forbidden')
            coop.account(s,p)
        if m=='GET' and path=='/cooperative/account':
            if not cooperative: raise Problem(404,'not_found')
            return 200,coop.view(s,p)
        # Federation credentials are separately provisioned; relay providers cannot
        # claim imported tasks. Ordinary Draft 0 credentials retain their scopes.
        if m=='GET' and path=='/federation/identity':
            if r not in ('relay','federation'): raise Problem(403,'forbidden')
            return 200,{'extension':'federation-v1','role':r,'principal':p}
        if m=='GET' and path=='/federation/capacity':
            if r!='federation': raise Problem(403,'forbidden')
            offers=[]
            for provider_id,o in s['offers'].items():
                if o.get('kind','provider')!='provider': continue
                v=o['value']; free=v['slots']-sum(l['provider']==provider_id for l in s['leases'].values())
                if free>0: offers.append(dict(v,slots=free))
            return 200,{'extension':'federation-v1','offers':offers[:64]}
        if m=='GET' and path=='/federation/usage':
            if r not in ('relay','federation'): raise Problem(403,'forbidden')
            rows=[t for t in s['tasks'].values() if (r=='federation' and t['owner']==p) or (r=='relay' and t.get('completed_by')==p)]
            archived=self.store.usage(p,r)
            return 200,{'extension':'federation-v1','retention_ms':86400000,'states':{state:archived.get(state,0)+sum(t['state']==state for t in rows) for state in ('QUEUED','LEASED','SUCCEEDED','FAILED','CANCELLED','EXPIRED')}}
        if r=='relay' and m=='GET' and path.startswith('/federation/leases/'):
            l=s['leases'].get(path.rsplit('/',1)[1])
            if not l or l['provider']!=p: raise Problem(409,'lease_inactive')
            return 200,{'lease_ttl_ms':max(0,int((l['expires']-now)*1000))}
        r={'relay':'provider','federation':'consumer'}.get(r,r)
        def require(role):
            if r!=role: raise Problem(403,'forbidden')
        def missing(): raise Problem(404,'not_found')
        if m=='GET' and path=='/capabilities': return 200,{'version':'draft0','roles':['broker'],'profiles':[PROFILE],'max_module_bytes':65536,'max_body_bytes':MAX_BODY,'lease_ttl_ms':15000}
        if m=='GET' and path=='/allocation/capacity':
            if original_role!='consumer': raise Problem(403,'forbidden')
            # Fixed requirements of the pre4 batch SDK; no provider identifiers exposed.
            entries=[]; free=0; relays=0
            for name,o in sorted(s['offers'].items()):
                v=o['value']
                if PROFILE not in v['profiles'] or v['memory_bytes_per_slot']<1048576 or v['max_wall_ms']<8000 or not v['slots']:continue
                if o.get('kind','provider')!='provider':relays+=v['slots'];continue
                entries.append([name,v])
                free+=max(0,v['slots']-sum(l['provider']==name for l in s['leases'].values()))
            return 200,{'extension':'allocation-v1','profile':PROFILE,'slots':sum(v['slots'] for _,v in entries),'free_slots':free,'relay_slots':relays,'queued':sum(t['state']=='QUEUED' for t in s['tasks'].values()),'leased':len(s['leases']),'cooperative':cooperative,'capacity_id':hmac.new(self.allocation_secret,encode(entries),hashlib.sha256).hexdigest()}
        if m=='GET' and path.startswith('/batch/status?ids='):
            require('consumer'); ids=path.removeprefix('/batch/status?ids=').split(',')
            if not 1<=len(ids)<=32 or len(set(ids))!=len(ids) or not all(isid(i) for i in ids): bad()
            rows=[]
            for i in ids:
                t=self.lookup_task(i)
                if not t or t['owner']!=p: missing()
                created=t.get('created'); leased=t.get('last_leased'); terminal=t.get('terminal')
                def delta(a,b): return None if a is None or b is None or b<a else round((b-a)*1000)
                rows.append(dict(public(t),metrics={'queue_to_last_lease_ms':delta(created,leased),'last_lease_to_terminal_ms':delta(leased,terminal),'module_bytes':t['module_bytes'] if 'module_bytes' in t else len(base64.b64decode(t['request']['module_b64']))}))
            return 200,{'extension':'batch-metrics-v1','tasks':rows}
        if m=='POST' and path=='/batch/submit':
            require('consumer')
            if original_role!='consumer': raise Problem(403,'forbidden')
            obj(x,'tasks')
            if type(x['tasks']) is not list or not 1<=len(x['tasks'])<=32: bad()
            # All children share this call's rollback and durable replay transaction.
            for item in x['tasks']: task(item)
            rows=[self.dispatch(p,original_role,'POST','/tasks',item,now)[1] for item in x['tasks']]
            return 201,{'extension':'batch-submit-v1','tasks':rows}
        if m=='POST' and path=='/tasks':
            require('consumer'); task(x)
            if original_role=='federation' and (x['queue_ttl_ms']>15000 or x['max_attempts']!=1): bad()
            if len(s['tasks'])>=ACTIVE_LIMIT or len(s['tasks'])+self.store.terminal_count()>=RETAINED_LIMIT or sum(t['owner']==p and t['state'] not in TERMINAL for t in s['tasks'].values())>=(1 if original_role=='federation' else 100): raise Problem(429,'rate_limited')
            i=uid(); t={'task_id':i,'owner':p,'state':'QUEUED','attempts':0,'result':None,'reason':None,'request':x,'deadline':now+x['queue_ttl_ms']/1000,'lease':None,'imported':original_role=='federation','created':now}
            s['tasks'][i]=t; return 201,public(t)
        parts=path.strip('/').split('/')
        if len(parts) in (2,3) and parts[0]=='tasks':
            require('consumer'); t=self.lookup_task(parts[1]);
            if not t or t['owner']!=p: missing()
            if m=='GET' and len(parts)==2: return 200,public(t)
            if m=='POST' and len(parts)==3 and parts[2]=='cancel':
                obj(x,'')
                if t['state'] not in TERMINAL: self.finish(t,'CANCELLED','cancelled',now)
                return 200,public(t)
            missing()
        if m=='POST' and path=='/providers/offer':
            require('provider'); offer(x)
            if original_role=='relay' and x['slots']>1: bad()
            s['offers'][p]={'value':x,'expires':now+30,'kind':original_role}; return 200,{'accepted':True}
        if m=='POST' and path=='/providers/pull':
            require('provider'); obj(x,'pull_id')
            if not isid(x['pull_id']): bad()
            k=json.dumps([p,x['pull_id']]); old=self.store.get('pulls',k)
            if old:
                if old['lease'] is None: return 204,None
                l=s['leases'].get(old['lease'])
                if not l: raise Problem(409,'lease_inactive')
                return 200,self.lease(l,now)
            if self.store.full('pulls',p): raise Problem(503,'unavailable')
            o=s['offers'].get(p); chosen=None
            if o and sum(l['provider']==p for l in s['leases'].values())<o['value']['slots']:
                v=o['value']
                candidates=[]
                for t in s['tasks'].values():
                    q=t['request']; lim=q['limits']
                    if t['state']=='QUEUED' and not (original_role=='relay' and t.get('imported',False)) and q['profile'] in v['profiles'] and lim['memory_bytes']<=v['memory_bytes_per_slot'] and lim['wall_ms']<=v['max_wall_ms']:
                        if not cooperative:
                            chosen=t; break
                        candidates.append(t)
                if cooperative: chosen=coop.choose(s,p,candidates)
            if chosen:
                i=uid(); l={'lease_id':i,'task_id':chosen['task_id'],'provider':p,'expires':min(now+15,chosen['deadline'])}
                s['leases'][i]=l; chosen.update(state='LEASED',lease=i,attempts=chosen['attempts']+1,last_leased=now)
                self.store.put('pulls',k,p,{'at':max(now,s['last']),'lease':i}); return 200,self.lease(l,now)
            self.store.put('pulls',k,p,{'at':max(now,s['last']),'lease':None}); return 204,None
        if m=='POST' and len(parts)==3 and parts[0]=='leases':
            require('provider'); l=s['leases'].get(parts[1])
            if not l: raise Problem(409,'lease_inactive')
            if l['provider']!=p: missing()
            t=s['tasks'][l['task_id']]; op=parts[2]
            if op=='renew':
                if original_role=='relay': raise Problem(403,'forbidden')
                obj(x,''); l['expires']=min(now+15,t['deadline']); return 200,{'lease_id':l['lease_id'],'lease_ttl_ms':int((l['expires']-now)*1000)}
            if op=='release': obj(x,''); self.retry(t,now); return 200,public(t)
            if op=='complete':
                completion(x)
                if x['outcome']=='ok':
                    if cooperative: coop.settle(s,t,p,now)
                    t['completed_by']=p; self.finish(t,'SUCCEEDED',None,now,x)
                elif x['code']=='provider_failure': self.retry(t,now)
                else:
                    t['completed_by']=p; self.finish(t,'FAILED',x['code'],now,x)
                return 200,public(t)
        missing()
    def lease(self,l,now):
        t=self.s['tasks'][l['task_id']]
        return {'lease_id':l['lease_id'],'task_id':t['task_id'],'attempt':t['attempts'],'lease_ttl_ms':max(0,int((l['expires']-now)*1000)),'task':t['request']}
def validate_credentials(credentials):
    if type(credentials) is not dict or not 1<=len(credentials)<=256:
        raise ValueError('Invalid credential registry size')
    tokens=set()
    for p,c in credentials.items():
        if (not isinstance(p,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',p) or type(c) is not dict
            or set(c)!= {'role','token'} or c['role'] not in ('consumer','provider','relay','federation')
            or not isinstance(c['token'],str) or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',c['token'])
            or c['token'] in tokens):
            raise ValueError('Invalid or duplicate broker credential')
        tokens.add(c['token'])

class Server(ThreadingHTTPServer):
    # Wait for accepted handlers before callers close the market database.
    daemon_threads=False
    block_on_close=True
    connection_budget=8.0
    def __init__(self,address,market,credentials,cert,key):
        host=private_bind(address[0]);
        if ':' in host: raise ValueError('Reference broker supports private IPv4 listeners only')
        validate_credentials(credentials)
        self.market=market; self.credentials=credentials; self.rate={}; self.guard=threading.Lock(); self.slots=threading.BoundedSemaphore(32); self.wait_slots=threading.BoundedSemaphore(8)
        self.context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); self.context.minimum_version=ssl.TLSVersion.TLSv1_3; self.context.load_cert_chain(cert,key)
        super().__init__(address,Handler)
    def service_actions(self):
        # serve_forever invokes this even without incoming requests.
        self.market.sweep()
    def handle_error(self,request,address):
        if isinstance(sys.exc_info()[1],OSError): return
        super().handle_error(request,address)
    def get_request(self):
        sock,addr=super().get_request(); sock.settimeout(4); return sock,addr
    def process_request(self,request,address):
        if not self.slots.acquire(False): request.close(); return
        try: super().process_request(request,address)
        except BaseException: self.slots.release(); raise
    def process_request_thread(self,request,address):
        try:
            try: tls=self.context.wrap_socket(request,server_side=True)
            except OSError: request.close(); return
            # A socket timeout alone allows indefinite slow trickles. Bound the
            # post-handshake connection lifetime, including partial HTTP bodies.
            def expire():
                try: tls.shutdown(socket.SHUT_RDWR)
                except OSError: pass
            timer=threading.Timer(self.connection_budget,expire); timer.daemon=True; timer.start()
            try: super().process_request_thread(tls,address)
            finally: timer.cancel()
        finally: self.slots.release()
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def do_GET(self): self.handle_cxp('GET')
    def do_POST(self): self.handle_cxp('POST')
    def handle_cxp(self,method):
        try:
            if not self.path.startswith(PREFIX+'/'): raise Problem(404,'not_found')
            for h in ('Authorization','Idempotency-Key','Content-Type','Content-Length','Transfer-Encoding','Content-Encoding'):
                if len(self.headers.get_all(h,[]))>1: bad()
            auth=self.headers.get('Authorization',''); principal=None
            for p,c in self.server.credentials.items():
                if hmac.compare_digest(auth.encode(),('Bearer '+c['token']).encode()): principal=p; role=c['role']; break
            if principal is None: raise Problem(401,'unauthenticated')
            with self.server.guard:
                now=time.monotonic(); ts=[t for t in self.server.rate.get(principal,[]) if now-t<60]
                if len(ts)>=240: raise Problem(429,'rate_limited')
                ts.append(now); self.server.rate[principal]=ts
            if 'Transfer-Encoding' in self.headers or 'Content-Encoding' in self.headers: bad()
            raw=b''
            if method=='POST':
                if self.headers.get_content_type()!='application/json': raise Problem(415,'unsupported_media_type')
                lens=self.headers.get_all('Content-Length',[])
                if len(lens)!=1 or not lens[0].isascii() or not lens[0].isdigit() or len(lens[0])>9: bad()
                n=int(lens[0]);
                if n>MAX_BODY: raise Problem(413,'too_large')
                raw=self.rfile.read(n)
                if len(raw)!=n: bad()
            elif self.headers.get('Content-Length','0')!='0': bad()
            route=self.path[len(PREFIX):]
            if method=='POST' and route=='/providers/pull-wait':
                if role!='provider':raise Problem(403,'forbidden')
                if self.server.wait_slots.acquire(False):
                    try:status,body=self.server.market.pull_wait(principal,role,raw)
                    finally:self.server.wait_slots.release()
                else:status,body=self.server.market.call(principal,role,method,'/providers/pull',raw)
            else:status,body=self.server.market.call(principal,role,method,route,raw,self.headers.get('Idempotency-Key'))
        except Problem as e: status=e.status; body={'type':'about:blank','title':e.code,'status':status,'code':e.code}
        except (OSError,ValueError): return
        except Exception: status=503; body={'type':'about:blank','title':'unavailable','status':503,'code':'unavailable'}
        data=b'' if body is None else encode(body)
        self.send_response(status); self.send_header('Cache-Control','no-store'); self.send_header('Connection','close')
        if status==429: self.send_header('Retry-After','60')
        if data: self.send_header('Content-Type','application/problem+json' if status>=400 else 'application/json')
        self.send_header('Content-Length',str(len(data))); self.end_headers()
        try: self.wfile.write(data)
        except OSError: pass
