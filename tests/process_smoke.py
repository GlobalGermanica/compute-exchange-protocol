"""Three separate OS processes: broker, provider, consumer. Local TLS, not a physical LAN test."""
import json, os, socket, subprocess, sys, tempfile, time
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from cxp.__main__ import initialize, pin, creds, write_secret
from cxp.client import Client
from cxp.protocol import encode

def main():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp); b=root/'broker';w=root/'provider';c=root/'consumer';initialize(b);w.mkdir();c.mkdir()
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        url=f'https://127.0.0.1:{port}';p=pin(b);cs=creds(b)
        for d,role,principal in ((w,'provider','provider-a'),(c,'consumer','consumer')):
            write_secret(d/(role+'.json'),encode({'url':url,'pin':p,'token':cs[principal]['token']}))
        def cli(d,*args): return [sys.executable,'-m','cxp','--state',str(d),*args]
        bp=subprocess.Popen(cli(b,'broker','--port',str(port),'--trusted-lab'),cwd=ROOT,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL);wp=None
        try:
            for i in range(50):
                try:Client(url,p,cs['consumer']['token']).call('GET','/capabilities');break
                except OSError:time.sleep(.1)
            else:raise RuntimeError('Broker failed to start')
            wp=subprocess.Popen(cli(w,'provider','--trusted-lab','--once'),cwd=ROOT,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            submitted=json.loads(subprocess.check_output(cli(c,'submit','--a','17','--b','25'),cwd=ROOT,timeout=10));result=json.loads(subprocess.check_output(cli(c,'wait',submitted['task_id'],'--timeout','15'),cwd=ROOT,timeout=20));assert result['state']=='SUCCEEDED' and result['result']=={'outcome':'ok','value':42},result
            assert wp.wait(timeout=10)==0
            print('PASS: independent broker, provider and consumer processes; 17 + 25 = 42')
        finally:
            for proc in (wp,bp):
                if proc and proc.poll() is None:
                    proc.terminate();proc.wait(timeout=5)
if __name__=='__main__':main()
