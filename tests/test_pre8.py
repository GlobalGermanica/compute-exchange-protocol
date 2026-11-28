"""Release-hardening regression tests. No public traffic or untrusted execution."""
import json, os, socket, ssl, subprocess, sys, tempfile, threading, time, unittest
from pathlib import Path
from cxp.broker import Market, validate_credentials
from cxp.__main__ import initialize, server, creds, pin, vector
from cxp.client import Client, run_guest
from cxp.protocol import encode, uid, Problem, PROFILE

ROOT=Path(__file__).resolve().parents[1]
OFFER={'profiles':[PROFILE],'slots':1,'memory_bytes_per_slot':16777216,'max_wall_ms':10000}

class StateOwnership(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=str(Path(self.tmp.name)/'market.sqlite')
    def tearDown(self):self.tmp.cleanup()
    def test_second_market_rejected_and_reopen(self):
        m=Market(self.path)
        try:
            task=m.call('c','consumer','POST','/tasks',encode(vector()),uid())[1]
            with self.assertRaises(RuntimeError):Market(self.path)
        finally:m.close()
        m=Market(self.path)
        try:self.assertEqual(m.call('c','consumer','GET','/tasks/'+task['task_id'])[1],task)
        finally:m.close()
    def test_cross_process_lock_and_crash_release(self):
        p=subprocess.Popen([sys.executable,'-u','-c','from cxp.broker import Market; import sys,time; m=Market(sys.argv[1]); print("READY",flush=True); time.sleep(60)',self.path],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        try:
            # Bound readiness read even if a platform fails to start the child.
            result=[];t=threading.Thread(target=lambda:result.append(p.stdout.readline()),daemon=True);t.start();t.join(5)
            # Windows uses CRLF for subprocess stdout; Linux uses LF.
            self.assertEqual([line.rstrip(b'\r\n') for line in result],[b'READY'])
            with self.assertRaises(RuntimeError):Market(self.path)
        finally:p.kill();p.wait(timeout=5);p.stdout.close();p.stderr.close()
        m=Market(self.path);m.close()
    def test_failed_initialization_releases_lock(self):
        m=Market(self.path);m.close()
        policy={'accounts':{'c':'a','w':'b'},'starter_units':8}
        with self.assertRaises(ValueError):Market(self.path,cooperative=policy)
        m=Market(self.path);m.close()
    def test_close_is_idempotent(self):
        m=Market(self.path);m.close();m.close();m2=Market(self.path);m.close()
        try:
            with self.assertRaises(RuntimeError):Market(self.path)
        finally:m2.close()

class IdleExpiry(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=str(Path(self.tmp.name)/'market.sqlite');self.now=1000.;self.m=Market(self.path,lambda:self.now)
    def tearDown(self):self.m.close();self.tmp.cleanup()
    def submit(self,**kwargs):
        x=vector();x.update(kwargs);return self.m.call('c','consumer','POST','/tasks',encode(x),uid())[1]['task_id']
    def offer_and_pull(self):
        self.m.call('w','provider','POST','/providers/offer',encode(OFFER),uid());return self.m.call('w','provider','POST','/providers/pull',encode({'pull_id':uid()}))[1]
    def test_idle_lease_retry_is_persisted(self):
        i=self.submit();l=self.offer_and_pull();self.now+=16;self.assertTrue(self.m.sweep());self.assertEqual(self.m.s['tasks'][i]['state'],'QUEUED');self.assertNotIn(l['lease_id'],self.m.s['leases'])
        row=self.m.db.execute('SELECT body FROM market_v9 WHERE id=1').fetchone();self.assertEqual(json.loads(row[0])['tasks'][i]['state'],'QUEUED')
        self.assertFalse(self.m.sweep())
    def test_idle_queue_and_offer_expiry(self):
        i=self.submit(queue_ttl_ms=1000);self.m.call('w','provider','POST','/providers/offer',encode(OFFER),uid());self.now+=31
        self.assertTrue(self.m.sweep());self.assertEqual(self.m.lookup_task(i)['state'],'EXPIRED');self.assertFalse(self.m.s['offers'])
    def test_clock_rollback_without_request(self):
        i=self.submit();self.now-=1;self.assertTrue(self.m.sweep());self.assertEqual(self.m.lookup_task(i)['state'],'EXPIRED');self.assertFalse(self.m.sweep())
    def test_idle_cleanup_preserves_replay_window(self):
        key=uid();self.m.call('c','consumer','POST','/tasks',encode(vector()),key)
        self.now+=86400;self.m.sweep();self.assertEqual(self.m.store.count('replays'),1)
        self.now+=1;self.assertTrue(self.m.sweep());self.assertEqual(self.m.store.count('replays'),0)

class Admission(unittest.TestCase):
    def test_duplicate_and_invalid_credentials(self):
        a={'role':'consumer','token':'a'*43};b={'role':'provider','token':'b'*43}
        validate_credentials({'a':a,'b':b})
        for invalid in ({'a':a,'b':dict(b,token=a['token'])},{'a':dict(a,token='short')},{'a':dict(a,role='admin')},{'a':dict(a,extra=True)},{'a b':a},{}):
            with self.assertRaises(ValueError):validate_credentials(invalid)
    def test_duplicate_json_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);initialize(d);(d/'credentials.json').write_text('{"a":{},"a":{}}')
            with self.assertRaises(Problem):creds(d)
    def test_broker_public_bind_denied(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);initialize(d)
            for host in ('0.0.0.0','8.8.8.8','::','::1'):
                with self.assertRaises(ValueError):server(d,host,0)
            s=server(d,'127.0.0.1',0);s.server_close();s.market.close()

class WireLifecycle(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.d=Path(self.tmp.name);initialize(self.d)
        self.s=server(self.d,'127.0.0.1',0);self.s.connection_budget=.6
        self.th=threading.Thread(target=self.s.serve_forever,kwargs={'poll_interval':.05},daemon=True);self.th.start()
        self.c=Client(f'https://127.0.0.1:{self.s.server_port}',pin(self.d),creds(self.d)['consumer']['token'])
    def tearDown(self):self.s.shutdown();self.s.server_close();self.th.join();self.s.market.close();self.tmp.cleanup()
    def connect(self):
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT);ctx.check_hostname=False;ctx.verify_mode=ssl.CERT_NONE;ctx.minimum_version=ssl.TLSVersion.TLSv1_3
        return ctx.wrap_socket(socket.create_connection(('127.0.0.1',self.s.server_port),timeout=2),server_hostname='localhost')
    def test_slow_trickle_has_absolute_deadline(self):
        with self.connect() as c:
            c.sendall(b'GET /cxp/draft0/capabilities HTTP/1.1\r\nX-Slow: ')
            start=time.monotonic()
            for _ in range(10):
                try:c.sendall(b'a')
                except OSError:break
                time.sleep(.10)
            try:data=c.recv(1024)
            except OSError:data=b''
            self.assertEqual(data,b'');self.assertLess(time.monotonic()-start,1.8)
        self.assertEqual(self.c.call('GET','/capabilities')['version'],'draft0')
    def test_partial_body_cannot_commit(self):
        with self.connect() as c:
            req=f'POST /cxp/draft0/tasks HTTP/1.1\r\nAuthorization: Bearer {self.c.token}\r\nContent-Type: application/json\r\nContent-Length: 100\r\nIdempotency-Key: {uid()}\r\n\r\n{{'
            c.sendall(req.encode());time.sleep(.8)
            try:data=c.recv(4096)
            except OSError:data=b''
            self.assertNotIn(b' 201 ',data)
        with self.s.market.lock:self.assertFalse(self.s.market.s['tasks'])
    def test_server_sweeps_while_idle(self):
        i=self.c.call('POST','/tasks',dict(vector(),queue_ttl_ms=1000))['task_id'];end=time.monotonic()+3
        while time.monotonic()<end:
            with self.s.market.lock:
                if self.s.market.lookup_task(i)['state']=='EXPIRED':break
            time.sleep(.05)
        else:self.fail('Idle sweep did not expire task')

@unittest.skipUnless(sys.platform.startswith('linux') and Path('/usr/bin/prlimit').is_file(),'Linux guard required')
class GuardSignals(unittest.TestCase):
    def test_signal_denial_and_wasm(self):
        guard=str(ROOT/'cxp/linux_guard.py')
        p=subprocess.run([sys.executable,'-I','-S',guard,'--probe'],capture_output=True,timeout=5)
        if p.returncode:self.skipTest('seccomp unavailable: '+p.stderr.decode()[:150])
        code='import os,errno\ntry: os.kill(os.getpid(),0)\nexcept PermissionError as e: assert e.errno==errno.EPERM\nelse: raise RuntimeError("signal allowed")'
        p=subprocess.run([sys.executable,'-I','-S',guard,sys.executable,'-I','-S','-c',code],capture_output=True,timeout=5)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(run_guest(vector(),time.monotonic()+5,strict_linux=True),{'outcome':'ok','value':42})

if __name__=='__main__':unittest.main()
