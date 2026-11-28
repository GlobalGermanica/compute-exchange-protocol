import json, socket, ssl, subprocess, sys, tempfile, threading, time, unittest
from pathlib import Path
from cxp import batch
from cxp.broker import Market
from cxp.client import Client, run_guest, provider
from cxp.__main__ import vector, initialize, server, creds, pin
from cxp.protocol import Problem, encode, uid

class BatchSubmit(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.m=Market(str(Path(self.tmp.name)/'db'))
    def tearDown(self):self.m.close();self.tmp.cleanup()
    def submit(self,tasks,key=None,p='a',role='consumer'):
        return self.m.call(p,role,'POST','/batch/submit',encode({'tasks':tasks}),key or uid())
    def test_atomic_replay(self):
        k=uid();tasks=batch.plan('primes',100,4);a=self.submit(tasks,k);self.assertEqual(a,self.submit(tasks,k));self.assertEqual(len(self.m.s['tasks']),4)
        with self.assertRaises(Problem) as e:self.submit(tasks[::-1],k)
        self.assertEqual(e.exception.status,409)
    def test_invalid_is_atomic(self):
        tasks=[vector(),dict(vector(),args=[True,1])]
        with self.assertRaises(Problem):self.submit(tasks)
        self.assertEqual(len(self.m.s['tasks']),0)
    def test_admission_is_atomic(self):
        for _ in range(3):self.submit([vector()]*32)
        with self.assertRaises(Problem) as e:self.submit([vector()]*5)
        self.assertEqual(e.exception.status,429);self.assertEqual(len(self.m.s['tasks']),96)
    def test_scope_size(self):
        for tasks,role in [([vector()],'provider'),([vector()],'federation'),([], 'consumer'),([vector()]*33,'consumer')]:
            with self.assertRaises(Problem):self.submit(tasks,role=role)
        self.assertEqual(len(self.m.s['tasks']),0)
    def test_restart_replay(self):
        k=uid();a=self.submit([vector()],k);self.m.close();self.m=Market(str(Path(self.tmp.name)/'db'));self.assertEqual(a,self.submit([vector()],k));self.assertEqual(len(self.m.s['tasks']),1)

class WireHardening(unittest.TestCase):
    def test_duplicate_headers(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);initialize(d);s=server(d,'127.0.0.1',0);th=threading.Thread(target=s.serve_forever,daemon=True);th.start()
            token=creds(d)['consumer']['token'];ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT);ctx.check_hostname=False;ctx.verify_mode=ssl.CERT_NONE;ctx.minimum_version=ssl.TLSVersion.TLSv1_3
            try:
                for headers in [f'Authorization: Bearer {token}\r\nAuthorization: Bearer {token}',f'Authorization: Bearer {token}\r\nContent-Length: 0\r\nContent-Length: 0',f'Authorization: Bearer {token}\r\nTransfer-Encoding:']:
                    with ctx.wrap_socket(socket.create_connection(('127.0.0.1',s.server_port),timeout=4),server_hostname='localhost') as conn:
                        conn.sendall(('GET /cxp/draft0/capabilities HTTP/1.1\r\nHost: localhost\r\n'+headers+'\r\nConnection: close\r\n\r\n').encode());self.assertIn(b' 400 ',conn.recv(4096).split(b'\r\n')[0])
            finally:s.shutdown();s.server_close();th.join();s.market.close()

@unittest.skipUnless(sys.platform.startswith('linux') and Path('/usr/bin/prlimit').is_file(),'Linux guard requires Linux and prlimit')
class LinuxGuard(unittest.TestCase):
    def setUp(self):
        self.guard=str(Path(__file__).resolve().parents[1]/'cxp/linux_guard.py')
        p=subprocess.run([sys.executable,'-I','-S',self.guard,'--probe'],capture_output=True,timeout=5)
        if p.returncode:self.skipTest('seccomp unavailable: '+p.stderr.decode()[:150])
    def test_network_denied_after_exec(self):
        code='import socket,errno;\nfor family in (socket.AF_INET,socket.AF_INET6,socket.AF_UNIX):\n try: s=socket.socket(family); s.close()\n except PermissionError as e: assert e.errno==errno.EPERM\n else: raise RuntimeError("network allowed")\n'
        p=subprocess.run([sys.executable,'-I','-S',self.guard,sys.executable,'-I','-S','-c',code],capture_output=True,timeout=5)
        self.assertEqual(p.returncode,0,p.stderr)
    def test_guarded_wasm(self):
        self.assertEqual(run_guest(vector(),time.monotonic()+5,strict_linux=True),{'outcome':'ok','value':42})
    def test_guarded_provider(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);initialize(d);s=server(d,'127.0.0.1',0);th=threading.Thread(target=s.serve_forever,daemon=True);th.start();cs=creds(d);url=f'https://127.0.0.1:{s.server_port}'
            try:
                c=Client(url,pin(d),cs['consumer']['token']);w=Client(url,pin(d),cs['provider-a']['token']);i=c.call('POST','/tasks',vector())['task_id'];provider(w,once=True,show=lambda _:None,strict_linux=True);self.assertEqual(c.call('GET','/tasks/'+i)['result']['value'],42)
            finally:s.shutdown();s.server_close();th.join();s.market.close()

class LongPoll(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.m=Market(str(Path(self.tmp.name)/'db'))
        self.m.call('w','provider','POST','/providers/offer',encode({'profiles':['wasm-i32-v1'],'slots':1,'memory_bytes_per_slot':16777216,'max_wall_ms':10000}),uid())
    def tearDown(self):self.m.close();self.tmp.cleanup()
    def test_wakes_on_submit_and_replays(self):
        raw=encode({'pull_id':uid()});results=[];started=threading.Event()
        def get():started.set();results.append(self.m.pull_wait('w','provider',raw))
        t=threading.Thread(target=get);t.start();started.wait(1);time.sleep(.12);self.assertTrue(t.is_alive())
        task_id=self.m.call('c','consumer','POST','/tasks',encode(vector()),uid())[1]['task_id'];t.join(3)
        self.assertFalse(t.is_alive());self.assertEqual(results[0][1]['task_id'],task_id)
        old=self.m.call('w','provider','POST','/providers/pull',raw)[1];self.assertEqual(old['lease_id'],results[0][1]['lease_id']);self.assertEqual(len(self.m.s['leases']),1)
    def test_empty_timeout_and_scope(self):
        raw=encode({'pull_id':uid()});start=time.monotonic();self.assertEqual(self.m.pull_wait('w','provider',raw),(204,None));self.assertGreater(time.monotonic()-start,1)
        start=time.monotonic();self.assertEqual(self.m.pull_wait('w','provider',raw),(204,None));self.assertLess(time.monotonic()-start,1)
        with self.assertRaises(Problem) as e:self.m.pull_wait('c','consumer',raw)
        self.assertEqual(e.exception.status,403)

class WaitAdmission(unittest.TestCase):
    def test_wait_slot_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);initialize(d);s=server(d,'127.0.0.1',0);th=threading.Thread(target=s.serve_forever,daemon=True);th.start();cs=creds(d);url=f'https://127.0.0.1:{s.server_port}'
            c=Client(url,pin(d),cs['provider-a']['token']);c.call('POST','/providers/offer',{'profiles':['wasm-i32-v1'],'slots':1,'memory_bytes_per_slot':16777216,'max_wall_ms':10000})
            for _ in range(8):self.assertTrue(s.wait_slots.acquire(False))
            try:
                start=time.monotonic();self.assertIsNone(c.call('POST','/providers/pull-wait',{'pull_id':uid()}));self.assertLess(time.monotonic()-start,1)
            finally:
                for _ in range(8):s.wait_slots.release()
                s.shutdown();s.server_close();th.join();s.market.close()
