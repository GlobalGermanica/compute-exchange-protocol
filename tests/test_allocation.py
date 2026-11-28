import json, tempfile, time, unittest, threading, ssl
from pathlib import Path
from unittest.mock import patch, Mock
from cxp import allocation as a, batch
from cxp.broker import Market
from cxp.protocol import PROFILE, Problem, encode, uid
from cxp.__main__ import initialize, server, creds, pin, vector
from cxp.client import Client, provider

def snapshot(**kw):
    return dict({'extension':'allocation-v1','profile':PROFILE,'slots':2,'free_slots':2,'relay_slots':0,'queued':0,'leased':0,'cooperative':False,'capacity_id':'a'*64},**kw)
def model(**kw):
    return dict({'version':1,'created':1000,'broker':'b','host':'h','workload':'primes','chunks':8,'workers':2,'capacity_id':'a'*64,'slots':2,'rtt_s':.01,'points':[{'size':1000,'local_s':[2,2.1],'broker_s':[1,1.1]},{'size':2000,'local_s':[4,4.1],'broker_s':[2,2.1]}]},**kw)
class Policy(unittest.TestCase):
    def pick(self,m=None,v=None,**kw):
        args=dict(model=model() if m is None else m,w='primes',size=1500,chunks=8,workers=2,host='h',broker='b',v=snapshot() if v is None else v,rtt=.01,now=1001);args.update(kw);return a.choose(**args)
    def test_remote_when_advantage(self):self.assertEqual(self.pick()['route'],'broker')
    def test_small_advantage_local(self):
        m=model();m['points'][0]['broker_s']=[1.9,1.95];m['points'][1]['broker_s']=[3.8,3.9];self.assertEqual(self.pick(m)['route'],'local')
    def test_latency_penalty(self):self.assertEqual(self.pick(rtt=.2)['route'],'local')
    def test_busy_or_unavailable(self):
        for v in [snapshot(queued=1),snapshot(leased=1,free_slots=1),snapshot(slots=0,free_slots=0),snapshot(relay_slots=1),snapshot(cooperative=True)]:self.assertEqual(self.pick(v=v)['route'],'local')
    def test_mismatch_and_staleness(self):
        for kw in [dict(now=90000),dict(now=999),dict(chunks=4),dict(workers=1),dict(host='different'),dict(broker='different'),dict(size=2001),dict(v=snapshot(capacity_id='b'*64))]:self.assertEqual(self.pick(**kw)['route'],'local')
    def test_invalid_samples(self):
        for bad in [float('nan'),float('inf'),0,-1,'1',True]:
            m=model();m['points'][0]['local_s']=[bad,2];self.assertEqual(self.pick(m)['route'],'local')
    def test_storage(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'model.json';self.assertIsNone(a.read_model(path));a.write_model(path,model());self.assertEqual(a.read_model(path),model());path.write_text('{');self.assertIsNone(a.read_model(path))
    def test_local_does_not_submit(self):
        c=Mock()
        with patch.object(a.batch,'distributed') as remote,patch.object(a.batch,'local',return_value=([1,2],.01)):
            out=a.execute(c,None,'primes',100,2,2);self.assertEqual(out['allocation']['route'],'local');remote.assert_not_called();c.call.assert_not_called()
    def test_remote_failure_not_retried_locally(self):
        with patch.object(a.batch,'distributed',side_effect=RuntimeError('unknown result')),patch.object(a.batch,'local') as local:
            with self.assertRaises(RuntimeError):a.execute(Mock(),None,'primes',100,2,2,'broker')
            local.assert_not_called()
    def test_auth_failure_not_downgraded(self):
        c=Mock()
        for exc in (Problem(401,'unauthorized'),Problem(403,'forbidden'),ssl.SSLError('pin mismatch')):
            with patch.object(a,'capacity',side_effect=exc):
                with self.assertRaises((Problem,ssl.SSLError)):a.decision(c,model(),'primes',1500,8,2)
    def test_malformed_capacity(self):
        c=Mock();c.call.return_value=snapshot(free_slots=9)
        with self.assertRaises(ValueError):a.capacity(c)
    def test_no_credit_calibration(self):
        with patch.object(a,'capacity',return_value=(snapshot(cooperative=True),.01)),patch.object(a,'host_id',return_value='h'),patch.object(a.batch,'distributed') as remote:
            with self.assertRaises(ValueError):a.calibrate(Mock(),'primes',100,200,2,2)
            remote.assert_not_called()
    def test_calibration_rejects_bad_results(self):
        with patch.object(a,'capacity',return_value=(snapshot(),.01)),patch.object(a,'host_id',return_value='h'),patch.object(a,'identity',return_value='b'),patch.object(a.batch,'local',return_value=([1,2],.1)),patch.object(a.batch,'distributed',return_value=([3,4],.1,[])):
            with self.assertRaises(RuntimeError):a.calibrate(Mock(),'primes',100,200,2,2)
class Capacity(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.m=Market(str(Path(self.tmp.name)/'db'))
    def tearDown(self):self.m.close();self.tmp.cleanup()
    def offer(self,p='w',role='provider',slots=1,wall=10000):self.m.call(p,role,'POST','/providers/offer',encode({'profiles':[PROFILE],'slots':slots,'memory_bytes_per_slot':16777216,'max_wall_ms':wall}),uid())
    def get(self,p='c',role='consumer'):return self.m.call(p,role,'GET','/allocation/capacity')[1]
    def test_scope_and_anonymity(self):
        self.offer('private-provider');v=self.get();self.assertEqual(v['free_slots'],1);self.assertNotIn('private-provider',json.dumps(v));self.assertEqual(v['capacity_id'],self.get()['capacity_id'])
        for role in ('provider','federation','relay'):
            with self.assertRaises(Problem) as e:self.get(role=role)
            self.assertEqual(e.exception.status,403)
    def test_compatibility_busy_and_relay(self):
        self.offer();self.offer('small',wall=100);self.offer('relay','relay');v=self.get();self.assertEqual((v['slots'],v['relay_slots']),(1,1));self.m.call('c','consumer','POST','/tasks',encode(vector()),uid());self.assertEqual(self.get()['queued'],1);self.m.call('w','provider','POST','/providers/pull',encode({'pull_id':uid()}));v=self.get();self.assertEqual((v['free_slots'],v['queued'],v['leased']),(0,0,1))
    def test_configuration_change(self):
        self.offer();v=self.get();self.offer('w2');self.assertNotEqual(v['capacity_id'],self.get()['capacity_id']);self.offer('w2',slots=0);self.assertEqual(v['capacity_id'],self.get()['capacity_id'])
    def test_expiry(self):
        now=[1000];m=Market(':memory:',clock=lambda:now[0]);self.m.close();self.m=m;self.offer();self.assertEqual(self.get()['slots'],1);now[0]+=31;self.assertEqual(self.get()['slots'],0)
    def test_restart_changes_identifier(self):
        self.offer();v=self.get();self.m.close();self.m=Market(str(Path(self.tmp.name)/'db'));self.offer();self.assertNotEqual(v['capacity_id'],self.get()['capacity_id'])
class Wire(unittest.TestCase):
    def test_calibrate_and_execute(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);initialize(d);s=server(d,'127.0.0.1',0);st=threading.Thread(target=s.serve_forever,daemon=True);st.start();cs=creds(d);url=f'https://127.0.0.1:{s.server_port}'
            c=Client(url,pin(d),cs['consumer']['token']);w=Client(url,pin(d),cs['provider-a']['token']);stop=threading.Event();th=threading.Thread(target=provider,args=(w,),kwargs={'stop':stop,'show':lambda _:None},daemon=True);th.start()
            try:
                until=time.monotonic()+5
                while a.capacity(c)[0]['slots']!=1:
                    if time.monotonic()>until:self.fail('provider failed to register')
                    time.sleep(.05)
                m=a.calibrate(c,'primes',100,1000,2,1,repeats=2);result=a.execute(c,m,'primes',500,2,1);self.assertEqual(result['result']['count'],95)
                # Force remote and test it separately; selection itself is timing-dependent.
                r=a.execute(c,m,'primes',500,2,1,'broker');self.assertEqual(r['result'],result['result'])
            finally:stop.set();th.join(12);s.shutdown();s.server_close();st.join();s.market.close()
