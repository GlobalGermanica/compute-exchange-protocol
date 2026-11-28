"""Experimental private gateway binding; carries opaque, end-to-end CXP TLS.
One fixed broker per gateway instance. No arbitrary destination or public discovery.
"""
import asyncio
import datetime
import hashlib
import hmac
import ipaddress
import json
import secrets
import ssl
from collections import deque
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

AUTH_TIMEOUT = 3
WAIT_PUBLISH = 20
WAIT_ACCESS = 1
SESSION_LIMIT = 90
MAX_CONNECTIONS = 32
MAX_WAITING = 12
MAX_BYTES = 16 * 1024 * 1024  # per direction, per CXP HTTP connection
FRAME = 512


def init_state(path):
    from .__main__ import write_secret
    path = Path(path)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if any((path / x).exists() for x in ('key.pem', 'cert.pem', 'gateway.json')):
        raise ValueError('Gateway already initialized; use a separate state directory')
    key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.datetime.now(datetime.timezone.utc)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'CXP private gateway')])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now-datetime.timedelta(minutes=5))
            .not_valid_after(now+datetime.timedelta(days=365)).add_extension(x509.BasicConstraints(ca=False,path_length=None),critical=True)
            .sign(key,hashes.SHA256()))
    write_secret(path/'key.pem',key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    write_secret(path/'cert.pem',cert.public_bytes(serialization.Encoding.PEM))
    write_secret(path/'gateway.json',json.dumps({r:secrets.token_urlsafe(32) for r in ('publish','access')}).encode())


def info(path):
    path = Path(path)
    return {'pin':hashlib.sha256(ssl.PEM_cert_to_DER_cert((path/'cert.pem').read_text())).hexdigest(),
            **json.loads((path/'gateway.json').read_text())}


def server_context(path):
    c=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); c.minimum_version=ssl.TLSVersion.TLSv1_3
    c.load_cert_chain(str(path/'cert.pem'),str(path/'key.pem')); return c


def client_context():
    c=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT);c.minimum_version=ssl.TLSVersion.TLSv1_3
    c.check_hostname=False;c.verify_mode=ssl.CERT_NONE;return c


async def close(writer):
    if writer is None:return
    writer.close()
    try:
        await asyncio.wait_for(writer.wait_closed(),1)
    except (OSError, asyncio.TimeoutError):
        writer.transport.abort()
    except asyncio.CancelledError:
        # Cancellation during TLS shutdown must not strand the transport.
        writer.transport.abort();raise


async def frame(reader):
    line=await asyncio.wait_for(reader.readline(),AUTH_TIMEOUT)
    if not line.endswith(b'\n') or len(line)>FRAME:raise ValueError('Invalid gateway frame')
    return line


async def send(writer,data):
    writer.write(data);await asyncio.wait_for(writer.drain(),AUTH_TIMEOUT)


async def pipe(reader, writer):
    total=0
    while True:
        data=await reader.read(32768)
        if not data:return
        total+=len(data)
        if total>MAX_BYTES:raise ValueError('Gateway stream limit')
        await send(writer,data)


async def bridge(ar,aw,br,bw):
    # CXP uses Connection: close; no half-close semantics required. Finish on
    # first EOF/error and terminate both halves, with a finite lifetime.
    tasks=[asyncio.create_task(pipe(ar,bw)),asyncio.create_task(pipe(br,aw))]
    try:
        done,_=await asyncio.wait(tasks,timeout=SESSION_LIMIT,return_when=asyncio.FIRST_COMPLETED)
        for task in done:task.result()
    finally:
        for task in tasks:task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)


class Gateway:
    def __init__(self,tokens):
        if set(tokens)!= {'publish','access'} or any(not isinstance(x,str) or len(x)<32 or not x.isascii() for x in tokens.values()) or tokens['publish']==tokens['access']:
            raise ValueError('Separate strong gateway role tokens required')
        self.tokens=tokens;self.pending=deque();self.changed=asyncio.Event();self.active=0
        self.handlers=set();self.writers=set()

    async def handle(self,r,w):
        task=asyncio.current_task();self.handlers.add(task);self.writers.add(w)
        if self.active>=MAX_CONNECTIONS:
            try:await close(w)
            finally:self.handlers.discard(task);self.writers.discard(w)
            return
        self.active+=1
        try:
            msg=json.loads(await frame(r))
            if not isinstance(msg,dict) or set(msg)!= {'version','role','token'} or msg['version']!='cxp-gateway/1':raise ValueError('Bad request')
            role=msg['role']; token=msg['token']
            if not isinstance(role,str) or role not in self.tokens or not isinstance(token,str) or not token.isascii() or not hmac.compare_digest(token,self.tokens[role]):
                await send(w,b'DENIED\n');return
            if role=='publish':await self.publish(r,w)
            else:await self.access(r,w)
        except (OSError,ValueError,TypeError,asyncio.TimeoutError):pass
        finally:
            try:await close(w)
            finally:self.active-=1;self.handlers.discard(task);self.writers.discard(w)

    async def publish(self,r,w):
        if len(self.pending)>=MAX_WAITING:
            await send(w,b'BUSY\n');return
        loop=asyncio.get_running_loop(); assigned=loop.create_future(); done=loop.create_future()
        record=(assigned,done,r,w);self.pending.append(record);self.changed.set()
        # Watch for a disconnected or misbehaving idle publisher. Stop reading
        # before access starts moving opaque bytes.
        idle=asyncio.create_task(r.read(1)); ready=None
        try:
            completed,_=await asyncio.wait([assigned,idle],timeout=WAIT_PUBLISH,return_when=asyncio.FIRST_COMPLETED)
            if assigned in completed and not assigned.cancelled():ready=assigned.result()
            if ready is None or idle in completed:return
            idle.cancel();await asyncio.gather(idle,return_exceptions=True)
            if not ready.done():ready.set_result(True)
            await asyncio.wait_for(asyncio.shield(done),SESSION_LIMIT+2*AUTH_TIMEOUT+2)
        finally:
            idle.cancel();await asyncio.gather(idle,return_exceptions=True)
            if ready is not None and not ready.done():ready.set_result(False)
            if record in self.pending:self.pending.remove(record)
            if not assigned.done():assigned.cancel()

    async def access(self,r,w):
        deadline=asyncio.get_running_loop().time()+WAIT_ACCESS
        while True:
            while self.pending:
                assigned,done,pr,pw=self.pending.popleft()
                if assigned.done() or pw.is_closing() or pr.at_eof():continue
                ready=asyncio.get_running_loop().create_future();assigned.set_result(ready)
                try:
                    if not await asyncio.wait_for(ready,AUTH_TIMEOUT):continue
                    await send(pw,b'OK\n');await send(w,b'OK\n')
                    await bridge(r,w,pr,pw);return
                finally:
                    if not done.done():done.set_result(None)
            self.changed.clear();left=deadline-asyncio.get_running_loop().time()
            if left<=0:break
            try:await asyncio.wait_for(self.changed.wait(),left)
            except asyncio.TimeoutError:break
        await send(w,b'UNAVAILABLE\n')

    async def shutdown(self):
        handlers=list(self.handlers)
        for task in handlers:task.cancel()
        await asyncio.gather(*handlers,return_exceptions=True)


async def open_gateway(host,port,pin,role,token):
    if role not in ('access','publish') or len(pin)!=64 or any(c not in '0123456789abcdef' for c in pin):raise ValueError('Invalid gateway role or SHA256 pin')
    if not isinstance(token,str) or not token.isascii() or not 32<=len(token)<=128:raise ValueError('Invalid gateway token')
    r,w=await asyncio.wait_for(asyncio.open_connection(host,port,ssl=client_context(),server_hostname=host,ssl_handshake_timeout=AUTH_TIMEOUT,limit=65536),AUTH_TIMEOUT+1)
    try:
        actual=hashlib.sha256(w.get_extra_info('ssl_object').getpeercert(binary_form=True)).hexdigest()
        if not hmac.compare_digest(actual,pin):raise ssl.SSLError('Gateway certificate pin mismatch; no gateway token sent')
        await send(w,json.dumps({'version':'cxp-gateway/1','role':role,'token':token},separators=(',',':')).encode()+b'\n')
        response=await asyncio.wait_for(r.readline(),WAIT_PUBLISH+2*AUTH_TIMEOUT+2 if role=='publish' else WAIT_ACCESS+2*AUTH_TIMEOUT+1)
        if response==b'DENIED\n':raise PermissionError('Gateway credential rejected')
        if response!=b'OK\n':raise ConnectionError('Gateway lane unavailable')
        return r,w
    except BaseException:
        await close(w);raise


async def publish_lane(host,port,pin,token,local_port,once=False):
    while True:
        gw=lw=None
        try:
            gr,gw=await open_gateway(host,port,pin,'publish',token)
            lr,lw=await asyncio.wait_for(asyncio.open_connection('127.0.0.1',local_port),AUTH_TIMEOUT)
            await bridge(gr,gw,lr,lw)
            if once:return
        except (ssl.SSLError,PermissionError,ValueError):raise
        except (OSError,asyncio.TimeoutError):
            if once:raise
            await asyncio.sleep(.5)
        finally:
            try:await close(gw)
            finally:await close(lw)


class Access:
    def __init__(self,host,port,pin,token):
        self.args=(host,port,pin,'access',token);self.active=0;self.handlers=set();self.fatal=asyncio.Event();self.error=None
    async def handle(self,r,w):
        task=asyncio.current_task();self.handlers.add(task)
        if self.active>=8 or self.fatal.is_set():
            try:await close(w)
            finally:self.handlers.discard(task)
            return
        self.active+=1;gw=None
        try:
            gr,gw=await open_gateway(*self.args);await bridge(r,w,gr,gw)
        except (ssl.SSLError,PermissionError,ValueError) as e:
            self.error=e;self.fatal.set()
        except (OSError,asyncio.TimeoutError):pass
        finally:
            try:
                try:await close(gw)
                finally:await close(w)
            finally:self.active-=1;self.handlers.discard(task)
    async def shutdown(self):
        handlers=list(self.handlers)
        for task in handlers:task.cancel()
        await asyncio.gather(*handlers,return_exceptions=True)


def private_bind(bind):
    addr=ipaddress.ip_address(bind)
    ranges=('127.0.0.0/8','10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','100.64.0.0/10','::1/128','fc00::/7')
    if not any(addr in ipaddress.ip_network(r) for r in ranges):
        raise ValueError('Gateway must bind to loopback, a private LAN or private VPN address; no wildcard/public bind')
    return str(addr)


async def serve_gateway(path,bind,port):
    bind=private_bind(bind)
    state=info(path);g=Gateway({k:state[k] for k in ('publish','access')})
    s=await asyncio.start_server(g.handle,bind,port,ssl=server_context(path),ssl_handshake_timeout=AUTH_TIMEOUT,limit=65536,backlog=32)
    print(f'Private CXP gateway listening on {bind}:{s.sockets[0].getsockname()[1]}',flush=True)
    try:
        await asyncio.Future()
    finally:
        s.close();await g.shutdown()
        try:await asyncio.wait_for(s.wait_closed(),AUTH_TIMEOUT+1)
        except asyncio.TimeoutError:
            if hasattr(s,'abort_clients'):s.abort_clients()


async def tunnel(role,host,port,pin,token,local_port,lanes):
    if role=='publish':
        print(f'Publishing loopback broker port {local_port} through {host}:{port}',flush=True)
        jobs=[asyncio.create_task(publish_lane(host,port,pin,token,local_port)) for _ in range(lanes)]
        try:await asyncio.gather(*jobs)
        finally:
            for j in jobs:j.cancel()
            await asyncio.gather(*jobs,return_exceptions=True)
    else:
        a=Access(host,port,pin,token);s=await asyncio.start_server(a.handle,'127.0.0.1',local_port,backlog=16)
        print(f'CXP access listener: https://127.0.0.1:{s.sockets[0].getsockname()[1]} (use original broker pin)',flush=True)
        try:
            await a.fatal.wait();raise a.error
        finally:
            s.close();await a.shutdown()
            try:await asyncio.wait_for(s.wait_closed(),AUTH_TIMEOUT+1)
            except asyncio.TimeoutError:
                if hasattr(s,'abort_clients'):s.abort_clients()
