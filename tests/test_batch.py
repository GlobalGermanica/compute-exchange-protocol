import unittest, tempfile, threading, time, math, subprocess, shutil, json
from pathlib import Path
from cxp import batch
from cxp.protocol import Problem, encode, uid, PROFILE
from cxp.broker import Market
from cxp.client import Client, provider
from cxp.__main__ import initialize, server, creds, pin

class BatchTests(unittest.TestCase):
    def test_partition(self):
        for w in batch.MODULES:
            for size,n in [(2,2),(31,31),(200,7),(10000,32)]:
                args=[t['args'] for t in batch.plan(w,size,n)]
                self.assertEqual(args[0][0],0);self.assertEqual(args[-1][1],size)
                self.assertTrue(all(a[1]>a[0] for a in args))
                self.assertTrue(all(a[1]==b[0] for a,b in zip(args,args[1:])))
    def test_limits(self):
        for w,size,n in [('primes',1,1),('pi-grid',20001,1),('primes',100,33),('primes',10,11),('other',10,1)]:
            with self.assertRaises(ValueError):batch.plan(w,size,n)
    def test_prime_result(self):
        v,_=batch.local(batch.plan('primes',100000,4));self.assertEqual(sum(v),9592)
        for size in (2,3,7,31):
            v,_=batch.local(batch.plan('primes',size,2));self.assertEqual(sum(v),sum(n>=2 and all(n%d for d in range(2,math.isqrt(n)+1)) for n in range(size)))
    def test_grid_result(self):
        size=137;v,_=batch.local(batch.plan('pi-grid',size,3));self.assertEqual(sum(v),sum(x*x+y*y<=size*size for x in range(size) for y in range(size)))
    def test_benchmark(self):
        r=batch.benchmark('primes',100000,8,2);self.assertEqual(r['broker_parallel']['result']['count'],9592);self.assertEqual(sum(r['provider_completed_chunks'].values()),8);self.assertTrue(r['verified_equal_chunks']);self.assertEqual(r['guest_process_measurements']['broker_parallel']['samples'],8);self.assertGreater(r['guest_process_measurements']['broker_parallel']['guest_cpu_us_sum'],0)
    def test_external_js_provider(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);initialize(d);s=server(d,'127.0.0.1',0);st=threading.Thread(target=s.serve_forever,daemon=True);st.start();cs=creds(d);url=f'https://127.0.0.1:{s.server_port}'
            c=Client(url,pin(d),cs['consumer']['token']);f=d/'worker.json';f.write_bytes(encode({'url':url,'pin':pin(d),'token':cs['provider-a']['token']}))
            try:
                t=batch.make_task('primes',0,100000,100000);i=c.call('POST','/tasks',t)['task_id']
                p=subprocess.run([shutil.which('node') or shutil.which('nodejs'),str(Path(__file__).resolve().parents[1]/'independent/cxp.cjs'),'provider',str(f),'--trusted-lab','--once'],capture_output=True,timeout=20)
                self.assertEqual(p.returncode,0,p.stderr);self.assertEqual(c.call('GET','/batch/status?ids='+i)['tasks'][0]['result']['value'],9592)
            finally:s.shutdown();s.server_close();st.join();s.market.close()

class MetricsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.now=1000.;self.m=Market(str(Path(self.tmp.name)/'db'),lambda:self.now)
    def tearDown(self):self.m.close();self.tmp.cleanup()
    def call(self,path,x=None,p='c',r='consumer'):
        return self.m.call(p,r,'GET' if x is None else 'POST',path,b'' if x is None else encode(x),uid())[1]
    def test_metrics_and_order(self):
        t=batch.make_task('primes',0,100,100);i=self.call('/tasks',t)['task_id'];j=self.call('/tasks',t)['task_id']
        self.call('/providers/offer',{'profiles':[PROFILE],'slots':1,'memory_bytes_per_slot':16777216,'max_wall_ms':10000},'w','provider');self.now+=2
        l=self.call('/providers/pull',{'pull_id':uid()},'w','provider');self.now+=3;self.call('/leases/'+l['lease_id']+'/complete',{'outcome':'ok','value':25},'w','provider')
        rows=self.call('/batch/status?ids='+j+','+i)['tasks'];self.assertEqual([x['task_id'] for x in rows],[j,i]);self.assertIsNone(rows[0]['metrics']['queue_to_last_lease_ms']);self.assertEqual(rows[1]['metrics']['queue_to_last_lease_ms'],2000);self.assertEqual(rows[1]['metrics']['last_lease_to_terminal_ms'],3000)
    def test_scope_and_validation(self):
        t=batch.make_task('primes',0,100,100);i=self.call('/tasks',t)['task_id'];j=self.call('/tasks',t,p='other')['task_id']
        for path,p,r,status in [('/batch/status?ids='+i+','+j,'c','consumer',404),('/batch/status?ids='+i,'w','provider',403),('/batch/status?ids='+i+','+i,'c','consumer',400),('/batch/status?ids=bad','c','consumer',400)]:
            with self.assertRaises(Problem) as e:self.call(path,p=p,r=r)
            self.assertEqual(e.exception.status,status)
