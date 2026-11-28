"""Repeatable synthetic storage load, not a network or guest CPU benchmark.
Usage: python tests/storage_load.py --polls 50000 --tasks 1000 --workers 4
All data lives in a temporary local database, never the default broker state.
"""
import argparse
import concurrent.futures
import json
import platform
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from cxp.broker import Market
from cxp.__main__ import vector
from cxp.protocol import encode,uid,PROFILE
from cxp.storage import inspect


def run(polls=50000,tasks=1000,workers=4):
    if not 100<=polls<=200000 or not 1<=tasks<=10000 or not 1<=workers<=32 or polls<workers:
        raise ValueError('polls 100..200000; tasks 1..10000; workers 1..32; polls >= workers')
    with tempfile.TemporaryDirectory(prefix='cxp-storage-load-') as tmp:
        path=Path(tmp)/'market.sqlite';now=[1000000.];m=Market(str(path),lambda:now[0]);first=uid()
        try:
            def pull(p,k=None):return m.call(p,'provider','POST','/providers/pull',encode({'pull_id':k or uid()}))
            assert pull('probe',first)==(204,None)
            def group(n):
                start=time.perf_counter()
                def loop(i):
                    for _ in range(n//workers+(i<n%workers)):
                        if pull('idle-'+str(i))!=(204,None):raise RuntimeError('Unexpected lease')
                with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:list(pool.map(loop,range(workers)))
                return time.perf_counter()-start
            first_count=polls//2;early=group(first_count);late=group(polls-first_count)
            offer={'profiles':[PROFILE],'slots':1,'memory_bytes_per_slot':16777216,'max_wall_ms':10000}
            m.call('worker','provider','POST','/providers/offer',encode(offer),uid());first_task=None;first_key=None
            start=time.perf_counter()
            for i in range(tasks):
                key=uid();t=m.call('consumer','consumer','POST','/tasks',encode(vector()),key)[1];l=pull('worker')[1]
                if l['task_id']!=t['task_id']:raise RuntimeError('Wrong lease')
                result=m.call('worker','provider','POST','/leases/'+l['lease_id']+'/complete',encode({'outcome':'ok','value':42}),uid())[1]
                if result['state']!='SUCCEEDED':raise RuntimeError('Unexpected completion')
                if first_task is None:first_task=t['task_id'];first_key=key
            task_seconds=time.perf_counter()-start
            report=inspect(path,True);assert report['pull_records']==polls+tasks+1 and report['terminal_results']==tasks and report['quick_check']==['ok']
            start=time.perf_counter();m.close();m=Market(str(path),lambda:now[0]);restart=time.perf_counter()-start
            assert pull('probe',first)==(204,None)
            assert m.call('consumer','consumer','POST','/tasks',encode(vector()),first_key)[1]['task_id']==first_task
            assert m.call('consumer','consumer','GET','/tasks/'+first_task)[1]['result']['value']==42
            now[0]+=86400; m.sweep();assert m.store.count('pulls')==polls+tasks+1 and m.store.terminal_count()==tasks
            now[0]+=.01;start=time.perf_counter();m.sweep();purge=time.perf_counter()-start
            assert m.store.count('pulls')==0 and m.store.count('replays')==0 and m.store.terminal_count()==0
            assert m.db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
            return {'scope':'direct Market calls with simulated clock and synthetic successful completions; no HTTPS, real Wasm, or elapsed 24h endurance',
                'python':platform.python_version(),'platform':platform.platform(),'sqlite':sqlite3.sqlite_version,
                'idle_pulls':polls,'task_lifecycles':tasks,'poll_threads':workers,
                'first_half_seconds':round(early,4),'second_half_seconds':round(late,4),'first_half_pulls_per_second':round(first_count/early,1),'second_half_pulls_per_second':round((polls-first_count)/late,1),
                'task_lifecycles_seconds':round(task_seconds,4),'restart_seconds':round(restart,4),'expiry_purge_seconds':round(purge,4),
                'storage_before_expiry':report,'replay_after_restart':'PASS','24h_boundary_and_purge':'PASS','integrity_after_purge':'ok'}
        finally:m.close()

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--polls',type=int,default=50000);p.add_argument('--tasks',type=int,default=1000);p.add_argument('--workers',type=int,default=4);a=p.parse_args();print(json.dumps(run(a.polls,a.tasks,a.workers),indent=2))
