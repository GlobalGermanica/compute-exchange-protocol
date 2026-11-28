import concurrent.futures, tempfile, unittest, threading
from pathlib import Path
from cxp.broker import Market
from cxp.protocol import PROFILE, Problem, encode, uid
from cxp.__main__ import vector, coop_init, server, creds, pin
from cxp.client import Client, provider

POLICY={'accounts':{'ca':'a','ca2':'a','wa':'a','cb':'b','wb':'b','cc':'c','wc':'c'},'starter_units':8}
OFFER={'profiles':[PROFILE],'slots':4,'memory_bytes_per_slot':16777216,'max_wall_ms':10000}
OK={'outcome':'ok','value':42}

class CooperativeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=str(Path(self.tmp.name)/'market');self.now=1000
        self.m=Market(self.path,lambda:self.now,cooperative=POLICY)
    def tearDown(self): self.m.close();self.tmp.cleanup()
    def call(self,p,path,x=None,key=None,r=None):
        return self.m.call(p,r or ('provider' if p.startswith('w') else 'consumer'),'GET' if x is None else 'POST',path,b'' if x is None else encode(x),key or uid())[1]
    def submit(self,p='ca'):return self.call(p,'/tasks',vector())['task_id']
    def offer(self,p='wb'):self.call(p,'/providers/offer',OFFER)
    def pull(self,p='wb',i=None):return self.call(p,'/providers/pull',{'pull_id':i or uid()})
    def complete(self,l,p='wb',key=None,x=OK):return self.call(p,'/leases/'+l['lease_id']+'/complete',x,key=key)
    def balance(self,p):return self.call(p,'/cooperative/account')
    def error(self,status,fn):
        with self.assertRaises(Problem) as c:fn()
        self.assertEqual(c.exception.status,status)
    def invariant(self):
        a=self.m.s['cooperative']['accounts']; self.assertEqual(sum(x['balance'] for x in a.values()),24)
        self.assertEqual(sum(x['earned'] for x in a.values()),sum(x['spent'] for x in a.values()))
        for p in ('ca','cb','cc'):
            x=self.balance(p);self.assertGreaterEqual(x['available'],0)
    def test_transfer_and_shared_identity(self):
        self.submit();self.offer();l=self.pull();self.assertEqual(self.balance('wa')['reserved'],1)
        self.complete(l);self.assertEqual(self.balance('ca2')['balance'],7);self.assertEqual(self.balance('cb')['balance'],9)
        self.assertEqual(self.balance('cb')['earned'],1);self.invariant()
    def test_completion_replay_exactly_once(self):
        self.submit();self.offer();l=self.pull();k=uid();first=self.complete(l,key=k);self.assertEqual(first,self.complete(l,key=k))
        self.error(409,lambda:self.complete(l));self.assertEqual(self.balance('cb')['earned'],1);self.invariant()
    def test_self_dealing_and_unmapped(self):
        self.submit();self.offer('wa');self.assertIsNone(self.pull('wa'))
        self.error(403,lambda:self.balance('cx'));self.error(403,lambda:self.call('wa','/federation/identity',r='relay'))
        self.invariant()
    def test_reservation_concurrent_no_overspend(self):
        # Spend seven of A's starter units, then competing providers race for the last one.
        for _ in range(7):
            self.submit();self.offer();self.complete(self.pull())
        self.submit();self.submit('ca2');self.offer('wb');self.offer('wc')
        with concurrent.futures.ThreadPoolExecutor(2) as ex: result=list(ex.map(self.pull,['wb','wc']))
        self.assertEqual(sum(x is not None for x in result),1);self.assertEqual(self.balance('ca')['available'],0);self.invariant()
        for p,l in zip(('wb','wc'),result):
            if l:self.complete(l,p)
        self.assertEqual(self.balance('ca')['balance'],0);self.assertIsNone(self.pull());self.invariant()
        # A can earn back capacity and resume pending requests.
        self.submit('cb');self.offer('wa');self.complete(self.pull('wa'),'wa')
        self.assertEqual(self.balance('ca')['balance'],1);self.assertIsNotNone(self.pull());self.invariant()
    def test_cancel_releases(self):
        i=self.submit();self.offer();l=self.pull();self.call('ca','/tasks/'+i+'/cancel',{})
        self.assertEqual(self.balance('ca')['reserved'],0);self.error(409,lambda:self.complete(l));self.invariant()
    def test_expired_releases_and_retry_only_charges_once(self):
        self.submit();self.offer();l=self.pull();self.now+=16
        self.assertEqual(self.balance('ca')['reserved'],0);self.error(409,lambda:self.complete(l));self.complete(self.pull());self.invariant()
        self.assertEqual(self.balance('ca')['spent'],1)
    def test_failures_and_release_no_payment(self):
        self.submit();self.offer();l=self.pull();self.call('wb','/leases/'+l['lease_id']+'/release',{})
        self.assertEqual(self.balance('ca')['reserved'],0);l=self.pull();self.complete(l,x={'outcome':'error','code':'trap'})
        self.assertEqual(self.balance('ca')['spent'],0);self.invariant()
    def test_equal_weight_interleaving(self):
        ids_a=[self.submit('ca') for _ in range(2)];ids_b=[self.submit('cb') for _ in range(2)]
        self.offer('wc');order=[self.pull('wc')['task_id'] for _ in range(4)]
        self.assertEqual(order,[ids_a[0],ids_b[0],ids_a[1],ids_b[1]]);self.invariant()
    def test_weighted_access(self):
        # B contributes to A three times, increasing B's weight and decreasing A's.
        for _ in range(3):self.submit();self.offer();self.complete(self.pull())
        self.assertGreater(self.balance('cb')['weight'],self.balance('ca')['weight'])
        a=[self.submit('ca') for _ in range(4)];b=[self.submit('cb') for _ in range(4)];self.offer('wc')
        order=[self.pull('wc')['task_id'] for _ in range(4)]
        self.assertGreater(sum(i in b for i in order),sum(i in a for i in order));self.invariant()
    def test_receipt_scope(self):
        self.submit();self.offer();self.complete(self.pull());self.assertEqual(len(self.balance('ca')['recent_receipts']),1)
        self.assertEqual(self.balance('cc')['recent_receipts'],[])
    def test_restart_persists_balances_and_unreserves(self):
        self.submit();self.offer();self.complete(self.pull());self.submit();l=self.pull();self.m.close()
        self.m=Market(self.path,lambda:self.now,cooperative=POLICY)
        self.assertEqual(self.balance('ca')['balance'],7);self.assertEqual(self.balance('ca')['reserved'],0)
        self.error(409,lambda:self.complete(l));self.assertEqual(len(self.balance('ca')['recent_receipts']),1);self.invariant()
    def test_policy_change_refused(self):
        # pre8 requires exclusive database ownership even for policy probes.
        self.m.close()
        with self.assertRaises(ValueError):Market(self.path,lambda:self.now)
        with self.assertRaises(ValueError):Market(self.path,lambda:self.now,cooperative=dict(POLICY,starter_units=9))
        self.m=Market(self.path,lambda:self.now,cooperative=POLICY)
        self.invariant()
    def test_ordinary_mode_unchanged(self):
        m=Market(':memory:')
        try:
            with self.assertRaises(Problem) as c:m.call('c','consumer','GET','/cooperative/account')
            self.assertEqual(c.exception.status,404)
            self.assertEqual(m.call('c','consumer','POST','/tasks',encode(vector()),uid())[0],201)
        finally:m.close()

class CooperativeWire(unittest.TestCase):
    def test_real_wasm_and_scoped_balance(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);coop_init(d);s=server(d,'127.0.0.1',0);th=threading.Thread(target=s.serve_forever,daemon=True);th.start()
            def c(name):return Client(f'https://127.0.0.1:{s.server_port}',pin(d),creds(d)[name]['token'])
            a,b=c('consumer'),c('provider-b')
            try:
                t=a.call('POST','/tasks',vector());provider(b,once=True,show=lambda _:None)
                self.assertEqual(a.call('GET','/tasks/'+t['task_id'])['result'],OK)
                self.assertEqual(a.call('GET','/cooperative/account')['balance'],7);self.assertEqual(b.call('GET','/cooperative/account')['balance'],9)
                with self.assertRaises(Problem):b.call('GET','/tasks/'+t['task_id'])
            finally:s.shutdown();s.server_close();th.join();s.market.close()
