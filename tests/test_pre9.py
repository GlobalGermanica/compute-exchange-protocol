"""Durable indexed storage and replay/archiving tests."""
from contextlib import closing
import hashlib
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from cxp import storage
from cxp.broker import Market
from cxp.__main__ import vector
from cxp.protocol import PROFILE, Problem, encode, uid

OFFER={'profiles':[PROFILE],'slots':1,'memory_bytes_per_slot':16777216,'max_wall_ms':10000}

class Durable(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.path=str(Path(self.tmp.name)/'db');self.now=1000.
        self.m=Market(self.path,lambda:self.now)
    def tearDown(self): self.m.close();self.tmp.cleanup()
    def call(self,path,x=None,p='c',role='consumer',key=None):
        return self.m.call(p,role,'GET' if x is None else 'POST',path,b'' if x is None else encode(x),key or uid())
    def submit(self,k=None):return self.call('/tasks',vector(),key=k)[1]['task_id']
    def pull(self,k=None,p='w'):return self.call('/providers/pull',{'pull_id':k or uid()},p,'provider')
    def offer(self):return self.call('/providers/offer',OFFER,'w','provider')
    def finish(self,l,k=None):return self.call('/leases/'+l['lease_id']+'/complete',{'outcome':'ok','value':42},'w','provider',k)
    def restart(self):self.m.close();self.m=Market(self.path,lambda:self.now)
    def test_terminal_result_archived_and_retrievable(self):
        i=self.submit();self.offer();l=self.pull()[1];k=uid();expected=self.finish(l,k)
        self.assertNotIn(i,self.m.s['tasks']);self.assertEqual(self.m.store.terminal_count(),1)
        self.assertNotIn('request',self.m.store.terminal(i));self.assertEqual(self.call('/tasks/'+i),expected)
        self.restart();self.assertEqual(self.finish(l,k),expected);self.assertEqual(self.call('/tasks/'+i),expected)
        self.assertEqual(self.call('/tasks/'+i+'/cancel',{}),expected)
        with self.assertRaises(Problem) as e:self.call('/tasks/'+i,p='stranger')
        self.assertEqual(e.exception.status,404)
        metrics=self.call('/batch/status?ids='+i)[1]['tasks'][0]['metrics'];self.assertGreater(metrics['module_bytes'],0)
    def test_expiry_exact_boundary(self):
        k=uid();i=self.submit(k);self.call('/tasks/'+i+'/cancel',{});p=uid();self.pull(p)
        self.now+=86400;self.m.sweep();self.assertEqual(self.submit(k),i);self.assertEqual(self.pull(p),(204,None));self.assertIsNotNone(self.m.lookup_task(i))
        self.now+=.01;self.assertTrue(self.m.sweep());self.assertIsNone(self.m.lookup_task(i));self.assertEqual(self.m.store.count('pulls'),0);self.assertEqual(self.m.store.count('replays'),0)
    def test_admission_cap_retains_existing_replays_and_is_per_principal(self):
        with patch.object(storage,'PER_PRINCIPAL_LIMIT',2),patch.object(storage,'GLOBAL_LIMIT',3):
            k=uid();self.pull(k);self.pull()
            with self.assertRaises(Problem) as e:self.pull()
            self.assertEqual(e.exception.status,503);self.assertEqual(self.pull(k),(204,None))
            self.pull(p='other')
            with self.assertRaises(Problem):self.pull(p='third')
            self.now+=86401;self.m.sweep();self.assertEqual(self.m.store.count('pulls'),0);self.assertEqual(self.pull(),(204,None))
    def test_failed_commit_rolls_back_completion_and_replay(self):
        i=self.submit();self.offer();l=self.pull()[1];k=uid();n=self.m.store.count('replays')
        original=self.m.store.save
        def fail(*args):original(*args);raise sqlite3.OperationalError('injected disk failure')
        with patch.object(self.m.store,'save',side_effect=fail):
            with self.assertRaises(sqlite3.OperationalError):self.finish(l,k)
        self.assertEqual(self.m.lookup_task(i)['state'],'LEASED');self.assertEqual(self.m.store.terminal_count(),0);self.assertEqual(self.m.store.count('replays'),n)
        self.assertEqual(self.finish(l,k)[1]['state'],'SUCCEEDED');self.restart();self.assertEqual(self.finish(l,k)[1]['state'],'SUCCEEDED')
    def test_failed_batch_does_not_leave_rows(self):
        a=vector();b=vector();b['module_sha256']='0'*64
        with self.assertRaises(Problem):self.call('/batch/submit',{'tasks':[a,b]})
        self.assertEqual(len(self.m.s['tasks']),0);self.assertEqual(self.m.store.count('replays'),0)
    def test_retained_limit_does_not_evict_old_results(self):
        with patch('cxp.broker.RETAINED_LIMIT',2):
            a=self.submit();self.call('/tasks/'+a+'/cancel',{});b=self.submit()
            with self.assertRaises(Problem) as e:self.submit()
            self.assertEqual(e.exception.status,429);self.assertEqual(self.call('/tasks/'+a)[1]['state'],'CANCELLED')
            self.call('/tasks/'+b+'/cancel',{});self.assertEqual(self.m.store.terminal_count(),2)
    def test_expired_pull_never_reassigns(self):
        i=self.submit();self.offer();k=uid();l=self.pull(k)[1];self.now+=16;self.m.sweep()
        with self.assertRaises(Problem) as e:self.pull(k)
        self.assertEqual(e.exception.status,409);self.restart()
        with self.assertRaises(Problem):self.pull(k)
        self.offer();new=self.pull()[1];self.assertEqual(new['task_id'],i);self.assertNotEqual(new['lease_id'],l['lease_id'])
    def test_large_history_does_not_rewrite_active_snapshot(self):
        first=uid();self.pull(first);before=self.m.saved_body
        for _ in range(10050):self.pull()
        self.assertEqual(self.m.store.count('pulls'),10051);self.assertEqual(self.m.saved_body,before)
        self.restart();self.assertEqual(self.pull(first),(204,None));self.assertEqual(self.m.store.count('pulls'),10051)
        self.assertEqual(self.m.db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
    def test_terminal_history_exceeds_old_cap(self):
        first=None
        for _ in range(510):
            i=self.submit();self.call('/tasks/'+i+'/cancel',{});first=first or i
        self.assertEqual(self.m.store.terminal_count(),510);self.assertFalse(self.m.s['tasks']);self.restart()
        self.assertEqual(self.call('/tasks/'+first)[1]['state'],'CANCELLED')
    def test_cooperative_settlement_rollback(self):
        self.m.close();self.path=str(Path(self.tmp.name)/'coop');policy={'accounts':{'c':'a','w':'b'},'starter_units':8};self.m=Market(self.path,lambda:self.now,policy)
        i=self.submit();self.offer();l=self.pull()[1];k=uid();original=self.m.store.save
        def fail(*args):original(*args);raise sqlite3.OperationalError('injected')
        with patch.object(self.m.store,'save',side_effect=fail):
            with self.assertRaises(sqlite3.OperationalError):self.finish(l,k)
        self.assertEqual(self.call('/cooperative/account')[1]['balance'],8);self.finish(l,k);self.m.close();self.m=Market(self.path,lambda:self.now,policy)
        self.finish(l,k);self.assertEqual(self.call('/cooperative/account')[1]['balance'],7);self.assertEqual(self.call('/cooperative/account',p='w',role='provider')[1]['balance'],9)

class Migration(unittest.TestCase):
    def test_legacy_snapshot_migration_is_atomic_and_preserves_receipts(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=str(Path(tmp)/'old');now=1000.;task_id=uid();key=uid();pull=uid();req=vector();public={'task_id':task_id,'state':'SUCCEEDED','attempts':1,'result':{'outcome':'ok','value':42},'reason':None}
            task=dict(public,owner='c',request=req,terminal=now,created=now-2,last_leased=now-1,deadline=now+5,lease=None,completed_by='w')
            reply={'at':now,'hash':hashlib.sha256(encode(req)).hexdigest(),'response':[201,dict(public,state='QUEUED',attempts=0,result=None)]}
            old={'tasks':{task_id:task},'offers':{},'leases':{},'last':now,'replays':{json.dumps(['c','POST','/tasks',key]):reply},'pulls':{json.dumps(['w',pull]):{'at':now,'lease':None}}}
            # Connection context manages transactions, but does not close the file.
            with closing(sqlite3.connect(path)) as db:
                with db:
                    db.execute('CREATE TABLE market (id INTEGER PRIMARY KEY,body TEXT NOT NULL)')
                    db.execute('INSERT INTO market VALUES(1,?)',(json.dumps(old),))
            with self.assertRaises(ValueError):Market(path,lambda:now,{'accounts':{'c':'a'},'starter_units':8})
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(json.loads(db.execute('SELECT body FROM market').fetchone()[0]),old)
            m=Market(path,lambda:now)
            try:
                self.assertEqual(m.call('c','consumer','GET','/tasks/'+task_id)[1],public)
                self.assertEqual(m.call('c','consumer','POST','/tasks',encode(req),key),tuple(reply['response']))
                self.assertEqual(m.call('w','provider','POST','/providers/pull',encode({'pull_id':pull})),(204,None))
                self.assertEqual(m.store.count('replays'),1);self.assertEqual(m.store.count('pulls'),1)
                self.assertEqual(m.db.execute('SELECT body FROM market').fetchone()[0],storage.MARKER)
            finally:m.close()
            m=Market(path,lambda:now)
            try:self.assertEqual(m.store.terminal_count(),1);self.assertEqual(m.store.count('pulls'),1)
            finally:m.close()

class RecoveryAndGuard(unittest.TestCase):
    def test_committed_and_uncommitted_state_after_process_death(self):
        import subprocess,sys
        with tempfile.TemporaryDirectory() as tmp:
            path=str(Path(tmp)/'db'); key=uid(); raw=encode(vector())
            code="""from cxp.broker import Market
from cxp.__main__ import vector
from cxp.protocol import encode,uid
import json,sys,time
m=Market(sys.argv[1],lambda:1000.)
reply=m.call('c','consumer','POST','/tasks',encode(vector()),sys.argv[2])
m.db.execute('BEGIN IMMEDIATE')
m.store.put('pulls',json.dumps(['w',sys.argv[3]]),'w',{'at':1000.,'lease':None})
print(json.dumps(reply),flush=True)
time.sleep(60)
"""
            pending=uid();p=subprocess.Popen([sys.executable,'-u','-c',code,path,key,pending],cwd=Path(__file__).resolve().parents[1],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            result=[];th=threading.Thread(target=lambda:result.append(p.stdout.readline()),daemon=True);th.start()
            try:th.join(8);self.assertTrue(result and result[0]);reply=json.loads(result[0])
            finally:p.kill();p.wait(timeout=5);p.stdout.close();p.stderr.close()
            m=Market(path,lambda:1000.)
            try:
                self.assertEqual(list(m.call('c','consumer','POST','/tasks',raw,key)),reply)
                self.assertEqual(m.store.count('pulls'),0);self.assertEqual(m.db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
            finally:m.close()
    def test_clock_rollback_does_not_shorten_new_record_retention(self):
        with tempfile.TemporaryDirectory() as tmp:
            now=[100000.];m=Market(str(Path(tmp)/'db'),lambda:now[0])
            try:
                now[0]=100.;p=uid();m.call('w','provider','POST','/providers/pull',encode({'pull_id':p}))
                now[0]=100000.+86400;m.sweep();self.assertEqual(m.store.count('pulls'),1)
                now[0]+=.01;m.sweep();self.assertEqual(m.store.count('pulls'),0)
            finally:m.close()
    def test_storage_report_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'db'
            with self.assertRaises(ValueError):storage.inspect(path)
            self.assertFalse(path.exists());m=Market(str(path),lambda:1000.)
            try:
                m.call('w','provider','POST','/providers/pull',encode({'pull_id':uid()}))
                report=storage.inspect(path,True);self.assertEqual(report['pull_records'],1);self.assertEqual(report['quick_check'],['ok']);self.assertEqual(report['active_tasks'],0)
            finally:m.close()
    def test_strict_guard_denies_fork_but_allows_threads(self):
        import subprocess,sys,time
        from cxp.client import run_guest
        if not sys.platform.startswith('linux') or not Path('/usr/bin/prlimit').is_file():self.skipTest('Linux prlimit required')
        guard=str(Path(__file__).resolve().parents[1]/'cxp/linux_guard.py')
        p=subprocess.run([sys.executable,'-I','-S',guard,'--probe'],capture_output=True,timeout=5)
        if p.returncode:self.skipTest('guard unsupported: '+p.stderr.decode()[:150])
        code="""import os,threading,errno
out=[];t=threading.Thread(target=lambda:out.append(42));t.start();t.join();assert out==[42]
try:pid=os.fork()
except PermissionError as e:assert e.errno==errno.EPERM
else:
 if pid==0:os._exit(0)
 os.waitpid(pid,0);raise RuntimeError('fork permitted')
"""
        p=subprocess.run([sys.executable,'-I','-S',guard,sys.executable,'-I','-S','-c',code],capture_output=True,timeout=5)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(run_guest(vector(),time.monotonic()+5,strict_linux=True),{'outcome':'ok','value':42})

class GatewayClose(unittest.IsolatedAsyncioTestCase):
    async def test_cancelled_close_aborts_transport(self):
        import asyncio
        from cxp.gateway import close
        class Writer:
            def __init__(self):self.transport=self;self.closed=False;self.aborted=False;self.waiting=asyncio.Event()
            def close(self):self.closed=True
            async def wait_closed(self):self.waiting.set();await asyncio.Future()
            def abort(self):self.aborted=True
        w=Writer();job=asyncio.create_task(close(w));await w.waiting.wait();job.cancel()
        with self.assertRaises(asyncio.CancelledError):await job
        self.assertTrue(w.closed and w.aborted)
