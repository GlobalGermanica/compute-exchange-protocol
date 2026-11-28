"""Five separate processes, two distinct databases/certs, no local A provider."""
import json, socket, subprocess, sys, tempfile, time
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from cxp.__main__ import initialize, pin, creds, write_secret
from cxp.protocol import encode
from cxp.client import Client

def main():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);a=root/'a';b=root/'b';r=root/'relay';c=root/'consumer';w=root/'worker'
        initialize(a);initialize(b)
        for d in (r,c,w):d.mkdir()
        def cli(d,*args):return [sys.executable,'-m','cxp','--state',str(d),*args]
        for d,name,role in ((a,'a-relay','relay'),(b,'b-import','federation')):
            subprocess.check_output(cli(d,'grant-federation','--name',name,'--role',role),cwd=ROOT,timeout=10)
        def free_port():
            with socket.socket() as sock:
                sock.bind(('127.0.0.1',0));return sock.getsockname()[1]
        pa=free_port();pb=free_port()
        while pb==pa:pb=free_port()
        def conf(d,port,principal):return {'url':f'https://127.0.0.1:{port}','pin':pin(d),'token':creds(d)[principal]['token']}
        configs=[(c,'consumer',conf(a,pa,'consumer')),(r,'relay',conf(a,pa,'a-relay')),(r,'federation',conf(b,pb,'b-import')),(w,'provider',conf(b,pb,'provider-a'))]
        for d,role,v in configs:write_secret(d/(role+'.json'),encode(v))
        processes=[]
        def launch(d,*args):
            proc=subprocess.Popen(cli(d,*args),cwd=ROOT,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL);processes.append(proc);return proc
        try:
            launch(a,'broker','--port',str(pa),'--trusted-lab');launch(b,'broker','--port',str(pb),'--trusted-lab')
            for d,role,v in configs[:3]:
                for i in range(50):
                    try:Client(**v).call('GET','/capabilities');break
                    except OSError:time.sleep(.1)
                else:raise RuntimeError('Broker failed to start')
            launch(w,'provider','--trusted-lab');launch(r,'relay','--trusted-lab')
            t=json.loads(subprocess.check_output(cli(c,'submit','--a','19','--b','23'),cwd=ROOT,timeout=10))
            result=json.loads(subprocess.check_output(cli(c,'wait',t['task_id'],'--timeout','30'),cwd=ROOT,timeout=35))
            assert result['state']=='SUCCEEDED' and result['result']=={'outcome':'ok','value':42},result
            usage=json.loads(subprocess.check_output(cli(r,'federation-usage'),cwd=ROOT,timeout=10))
            assert usage['source']['states']['SUCCEEDED']==usage['destination']['states']['SUCCEEDED']==1,usage
            print('PASS: independent Broker A, Broker B, relay, provider B and consumer A processes; result 42; both usage counts 1')
        finally:
            for p in reversed(processes):
                if p.poll() is None:p.terminate()
            for p in processes:
                try:p.wait(timeout=5)
                except subprocess.TimeoutExpired:p.kill();p.wait()
if __name__=='__main__':main()
