import asyncio
import json
import ssl
import tempfile
import threading
import unittest
from pathlib import Path
from cxp import gateway as g
from cxp.__main__ import initialize, server, creds, pin, vector, wait
from cxp.client import Client, provider
from cxp.protocol import Problem

class GatewayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.d=self.root/'gateway';g.init_state(self.d);self.info=g.info(self.d)
        self.g=g.Gateway({x:self.info[x] for x in ('publish','access')})
        self.s=await asyncio.start_server(self.g.handle,'127.0.0.1',0,ssl=g.server_context(self.d),ssl_handshake_timeout=3)
        self.port=self.s.sockets[0].getsockname()[1];self.jobs=[];self.servers=[];self.brokers=[];self.access=[]
    async def asyncTearDown(self):
        for s in self.servers+[self.s]:s.close()
        for j in self.jobs:j.cancel()
        await asyncio.gather(*self.jobs,return_exceptions=True)
        for a in self.access:await a.shutdown()
        await self.g.shutdown()
        for s in self.servers+[self.s]:await asyncio.wait_for(s.wait_closed(),4)
        for b,t in self.brokers:
            await asyncio.to_thread(b.shutdown);b.server_close();t.join();b.market.close()
        self.tmp.cleanup()
    async def pending(self,n=1):
        async def check():
            while len(self.g.pending)<n:await asyncio.sleep(.01)
        await asyncio.wait_for(check(),3)
    def args(self,role):return ('127.0.0.1',self.port,self.info['pin'],role,self.info[role])
    async def access_listener(self):
        a=g.Access('127.0.0.1',self.port,self.info['pin'],self.info['access']);self.access.append(a)
        s=await asyncio.start_server(a.handle,'127.0.0.1',0);self.servers.append(s);return s.sockets[0].getsockname()[1]
    async def broker(self,name):
        d=self.root/name;initialize(d);b=server(d,'127.0.0.1',0)
        t=threading.Thread(target=b.serve_forever,daemon=True);t.start();self.brokers.append((b,t));return d,b
    async def launch_publish(self,port,n=4):
        for _ in range(n):self.jobs.append(asyncio.create_task(g.publish_lane('127.0.0.1',self.port,self.info['pin'],self.info['publish'],port)))
        await self.pending(n)
    async def test_role_auth(self):
        with self.assertRaises(PermissionError):await g.open_gateway('127.0.0.1',self.port,self.info['pin'],'publish',self.info['access'])
        self.assertEqual(len(self.g.pending),0)
    async def test_bad_pin(self):
        with self.assertRaises(ssl.SSLError):await g.open_gateway('127.0.0.1',self.port,'0'*64,'publish',self.info['publish'])
        self.assertEqual(len(self.g.pending),0)
    async def test_unavailable(self):
        with self.assertRaises(ConnectionError):await g.open_gateway(*self.args('access'))
    async def test_disconnected_idle_lane_removed(self):
        r,w=await asyncio.open_connection('127.0.0.1',self.port,ssl=g.client_context(),server_hostname='localhost')
        await g.send(w,json.dumps({'version':'cxp-gateway/1','role':'publish','token':self.info['publish']}).encode()+b'\n');await self.pending()
        await g.close(w)
        async def check():
            while self.g.pending:await asyncio.sleep(.01)
        await asyncio.wait_for(check(),2)
    async def test_real_broker_tls_and_reuse(self):
        d,b=await self.broker('broker');await self.launch_publish(b.server_port)
        port=await self.access_listener();url=f'https://127.0.0.1:{port}';cs=creds(d)
        c=Client(url,pin(d),cs['consumer']['token']);p=Client(url,pin(d),cs['provider-a']['token'])
        def execute():
            t=c.call('POST','/tasks',vector(19,23));provider(p,once=True,show=lambda _:None);return wait(c,t['task_id'],5)
        out=await asyncio.to_thread(execute);self.assertEqual(out['result']['value'],42)
        out=await asyncio.to_thread(execute);self.assertEqual(out['result']['value'],42)
        # Gateway credentials never replace inner CXP credentials or pin.
        bad=Client(url,pin(d),'wrong')
        with self.assertRaises(Problem) as e:await asyncio.to_thread(bad.call,'GET','/capabilities')
        self.assertEqual(e.exception.status,401)
        bad=Client(url,'0'*64,cs['consumer']['token'])
        with self.assertRaises(ssl.SSLError):await asyncio.to_thread(bad.call,'GET','/capabilities')
    async def test_concurrent_access(self):
        d,b=await self.broker('broker');await self.launch_publish(b.server_port)
        port=await self.access_listener();c=Client(f'https://127.0.0.1:{port}',pin(d),creds(d)['consumer']['token'])
        out=await asyncio.gather(*(asyncio.to_thread(c.call,'GET','/capabilities') for _ in range(4)))
        self.assertEqual(len(out),4);self.assertTrue(all(x==out[0] for x in out))
    async def test_malformed_handshake(self):
        r,w=await asyncio.open_connection('127.0.0.1',self.port,ssl=g.client_context(),server_hostname='localhost')
        await g.send(w,b'{"bad":true}\n');self.assertEqual(await asyncio.wait_for(r.read(),2),b'');await g.close(w)
    async def test_gateway_state_isolated(self):
        d=self.root/'broker';initialize(d)
        with self.assertRaises(ValueError):g.init_state(d)
        self.assertNotEqual(pin(d),self.info['pin']);self.assertNotEqual(self.info['publish'],self.info['access'])
    async def test_pin_mismatch_transmits_no_gateway_credentials(self):
        got=asyncio.get_running_loop().create_future()
        async def fake(r,w):
            try:
                x=await asyncio.wait_for(r.read(512),2)
                if not got.done():got.set_result(x)
            finally:await g.close(w)
        s=await asyncio.start_server(fake,'127.0.0.1',0,ssl=g.server_context(self.d));self.servers.append(s)
        with self.assertRaises(ssl.SSLError):await g.open_gateway('127.0.0.1',s.sockets[0].getsockname()[1],'0'*64,'publish',self.info['publish'])
        self.assertEqual(await asyncio.wait_for(got,3),b'')
    async def test_reconnect_after_gateway_disconnect(self):
        d,b=await self.broker('broker');await self.launch_publish(b.server_port)
        await self.g.shutdown();await self.pending(4)
        port=await self.access_listener();c=Client(f'https://127.0.0.1:{port}',pin(d),creds(d)['consumer']['token'])
        self.assertEqual((await asyncio.to_thread(c.call,'GET','/capabilities'))['version'],'draft0')
    async def test_federated_execution_over_gateway(self):
        from cxp.federation import relay
        import secrets
        da,ba=await self.broker('a');db,bb=await self.broker('b')
        ba.credentials['relay']={'role':'relay','token':secrets.token_urlsafe(32)}
        bb.credentials['import']={'role':'federation','token':secrets.token_urlsafe(32)}
        await self.launch_publish(bb.server_port)
        port=await self.access_listener()
        ca=Client(f'https://127.0.0.1:{ba.server_port}',pin(da),creds(da)['consumer']['token'])
        source=Client(f'https://127.0.0.1:{ba.server_port}',pin(da),ba.credentials['relay']['token'])
        dest=Client(f'https://127.0.0.1:{port}',pin(db),bb.credentials['import']['token'])
        worker=Client(f'https://127.0.0.1:{bb.server_port}',pin(db),creds(db)['provider-a']['token'])
        stop=threading.Event()
        task=await asyncio.to_thread(ca.call,'POST','/tasks',vector(19,23))
        jobs=[asyncio.create_task(asyncio.to_thread(fn)) for fn in (lambda:provider(worker,stop,show=lambda _:None),lambda:relay(source,dest,stop,show=lambda _:None))]
        try:
            out=await asyncio.to_thread(wait,ca,task['task_id'],12)
            self.assertEqual(out['state'],'SUCCEEDED');self.assertEqual(out['result']['value'],42)
        finally:
            stop.set();await asyncio.wait_for(asyncio.gather(*jobs),12)

    async def test_private_bind_only(self):
        for addr in ('127.0.0.1','192.168.1.5','100.64.3.2','fd00::1','::1'):
            self.assertEqual(g.private_bind(addr),addr)
        for addr in ('0.0.0.0','::','8.8.8.8','2606:4700:4700::1111'):
            with self.assertRaises(ValueError):g.private_bind(addr)
