"""Cross-implementation integration tests over real TLS; local, not physical LAN."""
import base64, hashlib, json, shutil, socket, ssl, subprocess, tempfile, threading, time, unittest
from pathlib import Path
from cxp.__main__ import initialize, server, pin, creds, vector, wait
from cxp.client import Client, provider
from cxp.protocol import encode
ROOT=Path(__file__).resolve().parent.parent
NODE=shutil.which('node') or shutil.which('nodejs')
JS=ROOT/'independent/cxp.cjs'
class Interop(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.d=Path(self.tmp.name);initialize(self.d)
        self.s=server(self.d,'127.0.0.1',0);self.th=threading.Thread(target=self.s.serve_forever,daemon=True);self.th.start()
        self.url=f'https://127.0.0.1:{self.s.server_port}';self.p=pin(self.d);self.cs=creds(self.d)
        for role in self.cs:self.config(role)
        self.c=self.client('consumer');self.w=self.client('provider-a')
    def tearDown(self):
        self.s.shutdown();self.s.server_close();self.th.join();self.s.market.close();self.tmp.cleanup()
    def config(self,role,**kw):
        file=self.d/(role+'.json');x={'url':self.url,'pin':self.p,'token':self.cs[role]['token']};x.update(kw);file.write_bytes(encode(x));return file
    def client(self,role):return Client(self.url,self.p,self.cs[role]['token'])
    def js(self,cmd,role,*args,ok=True):
        p=subprocess.run([NODE,str(JS),cmd,str(self.d/(role+'.json')),*map(str,args)],capture_output=True,text=True,timeout=20,cwd=ROOT)
        if ok:self.assertEqual(p.returncode,0,p.stderr);return json.loads(p.stdout)
        self.assertNotEqual(p.returncode,0);return p.stderr
    def task_file(self,t):
        path=self.d/'task.json';path.write_bytes(encode(t));return path
    def module(self,h,args):
        t=vector();b=bytes.fromhex(h);t.update(module_b64=base64.b64encode(b).decode(),module_sha256=hashlib.sha256(b).hexdigest(),args=args);return t
    def test_python_consumer_js_provider_vectors(self):
        for a,b,v in [(17,25,42),(-1,1,0),(2147483647,1,-2147483648)]:
            t=self.c.call('POST','/tasks',vector(a,b));r=self.js('provider','provider-b','--trusted-lab','--once');self.assertEqual(r['task_id'],t['task_id']);self.assertEqual(wait(self.c,t['task_id'],5)['result'],{'outcome':'ok','value':v})
    def test_js_consumer_python_provider(self):
        t=self.js('submit','consumer',self.task_file(vector(9,8)));provider(self.w,once=True,show=lambda _:None);self.assertEqual(self.js('wait','consumer',t['task_id'])['result'],{'outcome':'ok','value':17})
    def test_js_both_roles(self):
        t=self.js('submit','consumer',self.task_file(vector(30,12)));self.js('provider','provider-b','--trusted-lab','--once');self.assertEqual(self.js('status','consumer',t['task_id'])['result']['value'],42)
    def test_wrong_token(self):
        self.config('consumer',token='not-a-real-token');self.assertIn('401',self.js('capabilities','consumer',ok=False))
    def test_bad_pin_no_http_bytes(self):
        # Independent TLS listener records whether any HTTP bytes arrive after handshake.
        observed=[];ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.minimum_version=ssl.TLSVersion.TLSv1_3;ctx.load_cert_chain(self.d/'cert.pem',self.d/'key.pem')
        with socket.socket() as listener:
            listener.bind(('127.0.0.1',0));listener.listen();listener.settimeout(5)
            def serve():
                try:
                    conn,_=listener.accept()
                    with conn,ctx.wrap_socket(conn,server_side=True) as secure:
                        secure.settimeout(3)
                        try:observed.append(secure.recv(8192))
                        except ssl.SSLEOFError:observed.append(b'') # peer aborts without close_notify
                except ssl.SSLEOFError:observed.append(b'') # handshake aborted before HTTP
                except Exception as e:observed.append(e)
            th=threading.Thread(target=serve);th.start()
            self.config('consumer',url=f'https://127.0.0.1:{listener.getsockname()[1]}',pin='0'*64)
            self.assertIn('pin mismatch',self.js('capabilities','consumer',ok=False));th.join(6)
            self.assertEqual(observed,[b''])
    def test_provider_scope(self):
        self.assertIn('403',self.js('submit','provider-b',self.task_file(vector()),ok=False))
    def test_js_invalid_import(self):
        x=self.module('0061736d01000000010401600000020701016d01660000',[]);t=self.c.call('POST','/tasks',x);self.js('provider','provider-b','--trusted-lab','--once');self.assertEqual(wait(self.c,t['task_id'],5)['result']['code'],'invalid_module')
    def test_js_invalid_signature(self):
        x=vector();x['args']=[1];t=self.c.call('POST','/tasks',x);self.js('provider','provider-b','--trusted-lab','--once');self.assertEqual(wait(self.c,t['task_id'],5)['result']['code'],'invalid_module')
    def test_js_loop_timeout(self):
        x=self.module('0061736d010000000105016000017f030201000707010372756e00000a0b01090003400c000b41000b',[]);x['limits']['wall_ms']=200;t=self.c.call('POST','/tasks',x);self.js('provider','provider-b','--trusted-lab','--once');self.assertEqual(wait(self.c,t['task_id'],5)['result']['code'],'limit')
    def test_js_trap(self):
        x=self.module('0061736d010000000105016000017f030201000707010372756e00000a05010300000b',[]);t=self.c.call('POST','/tasks',x);self.js('provider','provider-b','--trusted-lab','--once');self.assertEqual(wait(self.c,t['task_id'],5)['result']['code'],'trap')
    def test_distinct_workload_multiply(self):
        x=vector(7,6);raw=bytearray(base64.b64decode(x['module_b64']));self.assertEqual(raw[-2],0x6a);raw[-2]=0x6c
        x.update(module_b64=base64.b64encode(raw).decode(),module_sha256=hashlib.sha256(raw).hexdigest())
        t=self.js('submit','consumer',self.task_file(x));self.js('provider','provider-b','--trusted-lab','--once');self.assertEqual(self.js('status','consumer',t['task_id'])['result']['value'],42)
        t=self.c.call('POST','/tasks',x);provider(self.w,once=True,show=lambda _:None);self.assertEqual(wait(self.c,t['task_id'],5)['result']['value'],42)
    def test_js_cancel(self):
        t=self.js('submit','consumer',self.task_file(vector()));self.assertEqual(self.js('cancel','consumer',t['task_id'])['state'],'CANCELLED');self.assertEqual(self.js('status','consumer',t['task_id'])['state'],'CANCELLED')
    def test_js_explicit_opt_in(self):
        self.assertIn('--trusted-lab',self.js('provider','provider-b','--once',ok=False))
if __name__=='__main__':unittest.main()
