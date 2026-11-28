"""Separate-process private gateway smoke test, no existing state required."""
import socket, subprocess, sys, tempfile, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from cxp.__main__ import initialize, pin, creds, vector, wait
from cxp.client import Client
from cxp.gateway import init_state, info


def port():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0));return s.getsockname()[1]


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);broker=root/'broker';gateway=root/'gateway';initialize(broker);init_state(gateway)
        state=info(gateway);bp,gp,ap=port(),port(),port()
        while len({bp,gp,ap})<3:bp,gp,ap=port(),port(),port()
        processes=[];logs=[]
        def start(args,name,stdin=None):
            log=(root/(name+'.log')).open('w+');logs.append(log)
            p=subprocess.Popen([sys.executable,'-u','-m','cxp',*args],cwd=ROOT,stdin=subprocess.PIPE if stdin else subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,text=True)
            processes.append(p)
            if stdin:p.stdin.write(stdin+'\n');p.stdin.flush();p.stdin.close()
            return p
        def ready(check,seconds=30):
            end=time.monotonic()+seconds
            last=None
            while time.monotonic()<end:
                if any(p.poll() is not None for p in processes):raise RuntimeError('A service exited early')
                try:return check()
                except OSError as exc:
                    last=exc;time.sleep(.15)
            raise TimeoutError('Service not ready') from last
        try:
            start(['--state',str(broker),'broker','--port',str(bp),'--trusted-lab'],'broker')
            start(['--state',str(gateway),'gateway','--port',str(gp),'--trusted-lab'],'gateway')
            # Avoid a bare probe of the TLS gateway; the tunnel retries until available.
            args=['--gateway','127.0.0.1','--port',str(gp),'--pin',state['pin'],'--trusted-lab','--token-stdin']
            start(['tunnel','--role','publish','--local-port',str(bp),*args],'publisher',state['publish'])
            start(['tunnel','--role','access','--local-port',str(ap),*args],'access',state['access'])
            url=f'https://127.0.0.1:{ap}';cs=creds(broker);c=Client(url,pin(broker),cs['consumer']['token'])
            ready(lambda:c.call('GET','/capabilities'))
            # Provider is a fifth OS process, configured to use only the local access tunnel.
            import json
            pd=root/'provider';pd.mkdir();(pd/'provider.json').write_text(json.dumps({'url':url,'pin':pin(broker),'token':cs['provider-a']['token']}))
            start(['--state',str(pd),'provider','--trusted-lab'],'provider')
            t=c.call('POST','/tasks',vector(19,23));result=wait(c,t['task_id'],12)
            assert result['state']=='SUCCEEDED' and result['result']=={'outcome':'ok','value':42},result
            print('PASS: consumer -> access -> gateway -> publisher -> broker -> provider -> result 42')
            print('Five separate service processes; consumer in smoke-test process; loopback only.')
        except BaseException:
            for log in logs:
                log.seek(0); print(log.read()[-2500:],file=sys.stderr)
            raise
        finally:
            for p in reversed(processes):
                if p.poll() is None:p.terminate()
            for p in processes:
                try:p.wait(timeout=4)
                except subprocess.TimeoutExpired:p.kill();p.wait()
            for log in logs:log.close()

if __name__=='__main__':main()
