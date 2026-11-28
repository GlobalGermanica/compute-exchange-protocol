import base64, hashlib, json, ssl, threading, time, tempfile, unittest, concurrent.futures
from pathlib import Path
from cxp.protocol import *
from cxp.broker import Market
from cxp.client import Client,run_guest,provider
from cxp.__main__ import vector,initialize,server,pin,creds,wait
class BrokerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=str(Path(self.tmp.name)/'db');self.now=1000.;self.m=Market(self.path,lambda:self.now)
    def tearDown(self):self.m.close();self.tmp.cleanup()
    def call(self,path,x=None,p='c',r='consumer',key=None):return self.m.call(p,r,'GET' if x is None else 'POST',path,b'' if x is None else encode(x),key or uid())[1]
    def submit(self,**kw):return self.call('/tasks',vector(),**kw)['task_id']
    def offer(self,slots=1,p='w'):return self.call('/providers/offer',{'profiles':[PROFILE],'slots':slots,'memory_bytes_per_slot':16777216,'max_wall_ms':10000},p,'provider')
    def pull(self,i=None,p='w'):return self.call('/providers/pull',{'pull_id':i or uid()},p,'provider')
    def complete(self,l,key=None,p='w'):return self.call('/leases/'+l['lease_id']+'/complete',{'outcome':'ok','value':42},p,'provider',key)
    def err(self,status,fn):
        with self.assertRaises(Problem) as c:fn()
        self.assertEqual(c.exception.status,status)
    def test_submit_replay(self):
        k=uid();a=self.submit(key=k);self.assertEqual(a,self.submit(key=k));self.err(409,lambda:self.call('/tasks',vector(2,3),key=k))
    def test_bad_hash(self):
        t=vector();t['module_sha256']='0'*64;self.err(400,lambda:self.call('/tasks',t));self.assertFalse(self.m.s['tasks'])
    def test_slot_and_pull_replay(self):
        self.submit();self.submit();self.offer();k=uid();l=self.pull(k);self.now+=1;again=self.pull(k);self.assertEqual(l['lease_id'],again['lease_id']);self.assertLess(again['lease_ttl_ms'],l['lease_ttl_ms']);self.assertIsNone(self.pull())
    def test_concurrent_pull(self):
        self.submit();self.submit();self.offer()
        with concurrent.futures.ThreadPoolExecutor(2) as ex: results=list(ex.map(lambda _:self.pull(),range(2)))
        self.assertEqual(sum(r is not None for r in results),1)
    def test_expiry_retry(self):
        i=self.submit();self.offer();l=self.pull();self.now+=16;self.err(409,lambda:self.complete(l));l2=self.pull();self.assertEqual(l2['attempt'],2);self.assertEqual(self.complete(l2)['state'],'SUCCEEDED');self.assertEqual(self.call('/tasks/'+i)['result']['value'],42)
    def test_cancel_first(self):
        i=self.submit();self.offer();l=self.pull();self.call('/tasks/'+i+'/cancel',{});self.err(409,lambda:self.complete(l));self.assertEqual(self.call('/tasks/'+i)['state'],'CANCELLED')
    def test_complete_first_replay(self):
        i=self.submit();self.offer();l=self.pull();k=uid();first=self.complete(l,k);self.assertEqual(first,self.complete(l,k));self.assertEqual(self.call('/tasks/'+i+'/cancel',{})['state'],'SUCCEEDED')
    def test_offer_expiry_and_withdraw(self):
        self.submit();self.offer();self.now+=31;self.assertIsNone(self.pull());self.offer(0);self.assertIsNone(self.pull())
    def test_ownership_scope(self):
        i=self.submit();self.err(404,lambda:self.call('/tasks/'+i,p='x'));self.err(403,lambda:self.call('/tasks',vector(),p='w',r='provider'));self.offer();l=self.pull();self.err(404,lambda:self.complete(l,p='other'))
    def test_restart(self):
        i=self.submit();self.offer();l=self.pull();self.m.close();self.m=Market(self.path,lambda:self.now);self.err(409,lambda:self.complete(l));self.assertEqual(self.call('/tasks/'+i)['state'],'QUEUED')
    def test_deadline(self):
        x=vector();x['queue_ttl_ms']=1000;i=self.call('/tasks',x)['task_id'];self.now+=2;self.assertEqual(self.call('/tasks/'+i)['state'],'EXPIRED')
    def test_release(self):
        i=self.submit();self.offer();l=self.pull();self.call('/leases/'+l['lease_id']+'/release',{},'w','provider');self.err(409,lambda:self.complete(l));self.assertEqual(self.call('/tasks/'+i)['state'],'QUEUED')
    def test_renew(self):
        self.submit();self.offer();l=self.pull();self.now+=5;result=self.call('/leases/'+l['lease_id']+'/renew',{},'w','provider');self.assertEqual(result['lease_ttl_ms'],15000);self.now+=11;self.assertEqual(self.complete(l)['state'],'SUCCEEDED')
    def test_duplicate_json_and_bool(self):
        self.err(400,lambda:self.m.call('c','consumer','POST','/tasks',b'{"a":1,"a":2}',uid()));x=vector();x['args']=[True,1];self.err(400,lambda:self.call('/tasks',x))
    def test_empty_pull_replay(self):
        self.offer();k=uid();self.assertIsNone(self.pull(k));self.submit();self.assertIsNone(self.pull(k));self.assertIsNotNone(self.pull())
    def test_clock_rollback(self):
        i=self.submit();self.now-=1;self.assertEqual(self.call('/tasks/'+i)['state'],'EXPIRED')
class GuestTests(unittest.TestCase):
    def execute(self,x):return run_guest(x,time.monotonic()+3)
    def module(self,hex_,args):
        t=vector();b=bytes.fromhex(hex_);t.update(module_b64=base64.b64encode(b).decode(),module_sha256=hashlib.sha256(b).hexdigest(),args=args);return t
    def test_vectors(self):
        for a,b,v in [(17,25,42),(-1,1,0),(2147483647,1,-2147483648)]:self.assertEqual(self.execute(vector(a,b)),{'outcome':'ok','value':v})
    def test_signature(self):
        t=vector();t['args']=[1];self.assertEqual(self.execute(t)['code'],'invalid_module')
    def test_import(self):
        t=self.module('0061736d01000000010401600000020701016d01660000',[]);self.assertEqual(self.execute(t)['code'],'invalid_module')
    def test_loop_timeout(self):
        # ()->i32, loop forever, unreachable result constant after loop.
        t=self.module('0061736d010000000105016000017f030201000707010372756e00000a0b01090003400c000b41000b',[]);t['limits']['wall_ms']=200
        self.assertEqual(self.execute(t)['code'],'limit')
    def test_trap(self):
        t=self.module('0061736d010000000105016000017f030201000707010372756e00000a05010300000b',[]);self.assertEqual(self.execute(t)['code'],'trap')
class WireTests(unittest.TestCase):
    def test_tls_and_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);initialize(d);s=server(d,'127.0.0.1',0);thread=threading.Thread(target=s.serve_forever,daemon=True);thread.start();url=f'https://127.0.0.1:{s.server_port}';p=pin(d);cs=creds(d);c=Client(url,p,cs['consumer']['token']);w=Client(url,p,cs['provider-a']['token'])
            try:
                self.assertEqual(c.call('GET','/capabilities')['version'],'draft0')
                with self.assertRaises(ssl.SSLError):Client(url,'0'*64,'invalid').call('GET','/capabilities')
                with self.assertRaises(Problem) as ctx:Client(url,p,'invalid').call('GET','/capabilities')
                self.assertEqual(ctx.exception.status,401)
                t=c.call('POST','/tasks',vector());provider(w,once=True,show=lambda _:None);self.assertEqual(wait(c,t['task_id'],5)['result']['value'],42)
            finally:s.shutdown();s.server_close();thread.join();s.market.close()
if __name__=='__main__':unittest.main()
