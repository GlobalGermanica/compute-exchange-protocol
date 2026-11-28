import json, tempfile, time, threading, secrets, unittest, ssl
from pathlib import Path
from cxp.protocol import *
from cxp.broker import Market
from cxp.client import Client, provider
from cxp.__main__ import initialize, pin, creds, server, vector, wait
from cxp.federation import capacity, check_identity, relay, forward, EMPTY

O={'profiles':[PROFILE],'slots':1,'memory_bytes_per_slot':16777216,'max_wall_ms':10000}
def imported(): return dict(vector(),queue_ttl_ms=10000,max_attempts=1)

class FederationMarket(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.now=1000.;self.m=Market(str(Path(self.tmp.name)/'db'),lambda:self.now)
    def tearDown(self): self.m.close();self.tmp.cleanup()
    def call(self,p,r,path,x=None,key=None):return self.m.call(p,r,'GET' if x is None else 'POST',path,b'' if x is None else encode(x),key or uid())[1]
    def offer(self,p,r,v=O):return self.call(p,r,'/providers/offer',v)
    def pull(self,p,r):return self.call(p,r,'/providers/pull',{'pull_id':uid()})
    def err(self,status,fn):
        with self.assertRaises(Problem) as c:fn()
        self.assertEqual(c.exception.status,status)
    def test_scopes(self):
        self.err(403,lambda:self.call('c','consumer','/federation/capacity'))
        self.err(403,lambda:self.call('f','federation','/providers/offer',O))
        self.err(403,lambda:self.call('r','relay','/tasks',vector()))
        self.err(403,lambda:self.call('p','provider','/federation/usage'))
    def test_import_bounds_and_replay(self):
        self.err(400,lambda:self.call('f','federation','/tasks',vector()))
        k=uid();a=self.call('f','federation','/tasks',imported(),k)
        self.assertEqual(a,self.call('f','federation','/tasks',imported(),k))
        self.err(429,lambda:self.call('f','federation','/tasks',imported()))
        self.err(404,lambda:self.call('other','federation','/tasks/'+a['task_id']))
    def test_no_recursive_forwarding(self):
        t=self.call('f','federation','/tasks',imported());self.offer('r','relay');self.assertIsNone(self.pull('r','relay'))
        local=self.call('c','consumer','/tasks',vector());self.assertEqual(self.pull('r','relay')['task_id'],local['task_id'])
        self.offer('p','provider');self.assertEqual(self.pull('p','provider')['task_id'],t['task_id'])
    def test_capacity_excludes_relay_and_busy_and_stale(self):
        self.offer('r','relay');self.assertEqual(self.call('f','federation','/federation/capacity')['offers'],[])
        self.offer('p','provider');self.assertEqual(self.call('f','federation','/federation/capacity')['offers'],[O]);self.call('f','federation','/tasks',imported());self.pull('p','provider');self.assertEqual(self.call('f','federation','/federation/capacity')['offers'],[])
        self.now+=31;self.assertEqual(self.call('f','federation','/federation/capacity')['offers'],[])
    def test_relay_lease_scope_and_cancel(self):
        t=self.call('c','consumer','/tasks',vector());self.offer('r','relay');l=self.pull('r','relay');path='/federation/leases/'+l['lease_id'];self.assertGreater(self.call('r','relay',path)['lease_ttl_ms'],0)
        self.err(409,lambda:self.call('other','relay',path));self.err(403,lambda:self.call('r','relay','/leases/'+l['lease_id']+'/renew',{}));self.call('c','consumer','/tasks/'+t['task_id']+'/cancel',{});self.err(409,lambda:self.call('r','relay',path))
        self.err(409,lambda:self.call('r','relay','/leases/'+l['lease_id']+'/complete',{'outcome':'ok','value':42}))
    def test_relay_one_slot(self):self.err(400,lambda:self.offer('r','relay',dict(O,slots=2)))
    def test_usage_persist(self):
        t=self.call('c','consumer','/tasks',vector());self.offer('r','relay');l=self.pull('r','relay');self.call('r','relay','/leases/'+l['lease_id']+'/complete',{'outcome':'ok','value':42});self.assertEqual(self.call('r','relay','/federation/usage')['states']['SUCCEEDED'],1)
        self.m.close();self.m=Market(str(Path(self.tmp.name)/'db'),lambda:self.now);self.assertEqual(self.call('r','relay','/federation/usage')['states']['SUCCEEDED'],1)

class FederationWire(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.servers=[];self.threads=[];self.stop=threading.Event();self.workers=[]
        self.a=self.create('a','relay-a','relay');self.b=self.create('b','import-b','federation')
        self.c=self.client(self.a,'consumer');self.src=self.client(self.a,'relay-a');self.dst=self.client(self.b,'import-b');self.w=self.client(self.b,'provider-a')
    def create(self,name,p,r):
        d=Path(self.tmp.name)/name;initialize(d);cs=creds(d);cs[p]={'role':r,'token':secrets.token_urlsafe(32)};(d/'credentials.json').write_bytes(encode(cs));s=server(d,'127.0.0.1',0);self.servers.append(s);th=threading.Thread(target=s.serve_forever,daemon=True);th.start();self.threads.append(th);return d,s
    def client(self,pair,p):
        d,s=pair;return Client(f'https://127.0.0.1:{s.server_port}',pin(d),creds(d)[p]['token'])
    def start(self,target,*args):
        th=threading.Thread(target=target,args=args,daemon=True);self.workers.append(th);th.start()
    def tearDown(self):
        self.stop.set()
        for th in self.workers:th.join(12)
        for s in self.servers:s.shutdown();s.server_close();s.market.close()
        for th in self.threads:th.join()
        self.tmp.cleanup()
    def test_cross_broker(self):
        t=self.c.call('POST','/tasks',vector(20,22));self.start(provider,self.w,self.stop,False,lambda _:None);self.start(relay,self.src,self.dst,self.stop,False,lambda _:None)
        self.assertEqual(wait(self.c,t['task_id'],20)['result'],{'outcome':'ok','value':42});self.assertEqual(self.src.call('GET','/federation/usage')['states']['SUCCEEDED'],1);self.assertEqual(self.dst.call('GET','/federation/usage')['states']['SUCCEEDED'],1)
    def test_cancel_propagates(self):
        self.w.call('POST','/providers/offer',O);t=self.c.call('POST','/tasks',vector());self.start(relay,self.src,self.dst,self.stop,False,lambda _:None)
        end=time.monotonic()+5
        while time.monotonic()<end:
            if self.dst.call('GET','/federation/usage')['states']['QUEUED']==1:break
            time.sleep(.1)
        else:self.fail('Not forwarded')
        self.c.call('POST','/tasks/'+t['task_id']+'/cancel',{})
        end=time.monotonic()+5
        while time.monotonic()<end:
            if self.dst.call('GET','/federation/usage')['states']['CANCELLED']==1:break
            time.sleep(.1)
        else:self.fail('Cancel not propagated')
        self.assertEqual(self.c.call('GET','/tasks/'+t['task_id'])['state'],'CANCELLED')
    def test_unavailable_destination_releases(self):
        self.src.call('POST','/providers/offer',O);t=self.c.call('POST','/tasks',vector());start=time.monotonic();l=self.src.call('POST','/providers/pull',{'pull_id':uid()})
        class Offline:
            def call(self,*args,**kwargs):raise ConnectionRefusedError('offline')
        with self.assertRaises(ConnectionRefusedError):forward(self.src,Offline(),l,start,lambda _:None)
        self.assertEqual(self.c.call('GET','/tasks/'+t['task_id'])['state'],'QUEUED')
    def test_wrong_role_and_pin(self):
        with self.assertRaises(Problem):check_identity(self.src,self.w)
        d,s=self.b
        with self.assertRaises(ssl.SSLError):check_identity(self.src,Client(f'https://127.0.0.1:{s.server_port}','0'*64,creds(d)['import-b']['token']))
        with self.assertRaises(ValueError):check_identity(self.src,self.src)

if __name__=='__main__':unittest.main()
