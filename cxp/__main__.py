import re, argparse, datetime, getpass, hashlib, ipaddress, json, os, secrets, ssl, threading, time, tempfile, sys
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from . import __version__
from .broker import Market,Server,TERMINAL
from .client import Client,provider
from .protocol import *
from .federation import relay, check_identity
from . import cooperative as coop
ROOT=Path(__file__).resolve().parent.parent
DEFAULT=Path.home()/'.cxp-pre0'
def write_secret(path,data):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'wb') as f:f.write(data)
def initialize(d):
    d.mkdir(mode=0o700,parents=True,exist_ok=True)
    if any((d/n).exists() for n in ('credentials.json','key.pem','cert.pem')): raise ValueError('Already initialized; use info or a new state directory')
    key=ec.generate_private_key(ec.SECP256R1()); name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'CXP private lab broker')]); now=datetime.datetime.now(datetime.timezone.utc)
    cert=x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number()).not_valid_before(now-datetime.timedelta(minutes=5)).not_valid_after(now+datetime.timedelta(days=365)).add_extension(x509.BasicConstraints(ca=False,path_length=None),critical=True).sign(key,hashes.SHA256())
    write_secret(d/'key.pem',key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption())); write_secret(d/'cert.pem',cert.public_bytes(serialization.Encoding.PEM))
    write_secret(d/'credentials.json',encode({p:{'role':r,'token':secrets.token_urlsafe(32)} for p,r in [('consumer','consumer'),('provider-a','provider'),('provider-b','provider')]}))
def pin(d):return hashlib.sha256(ssl.PEM_cert_to_DER_cert((d/'cert.pem').read_text())).hexdigest()
def creds(d):
    from .broker import validate_credentials
    value=decode((d/'credentials.json').read_bytes()); validate_credentials(value); return value
def show_info(d):
    print('Certificate SHA256:',pin(d));print('Private credentials (do not share publicly):')
    for p,c in creds(d).items(): print(f"  {p}: {c['token']}")
def server(d,host,port):
    from .gateway import private_bind
    if ':' in private_bind(host):raise ValueError('Reference broker supports private IPv4 listeners only')
    cs=creds(d); file=d/'cooperative.json'
    policy=coop.validate(json.loads(file.read_text()),cs) if file.exists() else None
    market=Market(str(d/'market.sqlite'),cooperative=policy)
    try: return Server((host,port),market,cs,str(d/'cert.pem'),str(d/'key.pem'))
    except Exception: market.close(); raise

def coop_init(d,starter=8):
    if not 1<=starter<=1000: raise ValueError('Starter units must be 1..1000')
    if d.exists() and any(d.iterdir()): raise ValueError('Use a new empty state directory for cooperative mode')
    initialize(d)
    cs=creds(d); cs['consumer-b']={'role':'consumer','token':secrets.token_urlsafe(32)}
    (d/'credentials.json').write_bytes(encode(cs))
    policy={'accounts':{'consumer':'member-a','provider-a':'member-a','consumer-b':'member-b','provider-b':'member-b'},'starter_units':starter}
    write_secret(d/'cooperative.json',encode(coop.validate(policy,cs)))

def cooperative_demo():
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp); coop_init(d); s=server(d,'127.0.0.1',0)
        th=threading.Thread(target=s.serve_forever,daemon=True); th.start()
        cs=creds(d); url=f'https://127.0.0.1:{s.server_port}'
        def client(name):return Client(url,pin(d),cs[name]['token'])
        a,b,wa,wb=map(client,('consumer','consumer-b','provider-a','provider-b'))
        def show():
            for c in (a,b):
                x=c.call('GET','/cooperative/account');print(f"{x['account']}: balance={x['balance']} earned={x['earned']} spent={x['spent']}")
        try:
            print('Initial balances:');show()
            t=a.call('POST','/tasks',vector(19,23));provider(wb,once=True);result=wait(a,t['task_id'],5)
            if result['state']!='SUCCEEDED' or result['result']['value']!=42:raise RuntimeError(str(result))
            print('A consumed B compute:');show()
            if [c.call('GET','/cooperative/account')['balance'] for c in (a,b)]!=[7,9]:raise RuntimeError('Settlement failed')
            t=b.call('POST','/tasks',vector(8,9));provider(wa,once=True);result=wait(b,t['task_id'],5)
            if result['state']!='SUCCEEDED' or result['result']['value']!=17:raise RuntimeError(str(result))
            print('B consumed A compute:');show()
            if [c.call('GET','/cooperative/account')['balance'] for c in (a,b)]!=[8,8]:raise RuntimeError('Settlement failed')
            print('PASS: reciprocal exchange; all 16 units conserved')
        finally:s.shutdown();s.server_close();th.join();s.market.close()
def config(d,role):
    x=json.loads((d/(role+'.json')).read_text());return Client(**x)
def vector(a=17,b=25):
    x=json.loads((ROOT/'vectors.json').read_text())['task'];x['args']=[a,b];return x
def wait(c,i,timeout):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        t=c.call('GET','/tasks/'+i)
        if t['state'] in TERMINAL: return t
        time.sleep(.5)
    raise TimeoutError('Still pending; use status with the task ID')
def demo():
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp); initialize(d); s=server(d,'127.0.0.1',0); th=threading.Thread(target=s.serve_forever,daemon=True);th.start(); p=pin(d); url=f'https://127.0.0.1:{s.server_port}'; cs=creds(d); c=Client(url,p,cs['consumer']['token']); w=Client(url,p,cs['provider-a']['token']);
        try:
            for v in json.loads((ROOT/'vectors.json').read_text())['cases']:
                t=c.call('POST','/tasks',vector(*v['args'])); provider(w,once=True); result=wait(c,t['task_id'],5)
                if result['state']!='SUCCEEDED' or result['result']['value']!=v['value']:raise RuntimeError(f'Demo failed: {result}')
                print(f"{v['args']} -> {result['result']['value']} (HTTPS, leased Wasm task)")
            print('PASS: all three Draft 0 vectors')
        finally:s.shutdown();s.server_close();th.join();s.market.close()
def grant(d,name,role):
    # Operator must stop the broker before changing credentials.
    if (d/'cooperative.json').exists(): raise ValueError('Federation is not supported with cooperative policy')
    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}',name): raise ValueError('Invalid principal name')
    cs=creds(d)
    if name in cs: raise ValueError('Principal already exists')
    cs[name]={'role':role,'token':secrets.token_urlsafe(32)}
    tmp=d/('credentials-'+uid()+'.tmp')
    try:
        write_secret(tmp,encode(cs));os.replace(tmp,d/'credentials.json')
    finally:
        if tmp.exists():tmp.unlink()
    print(f'{name} ({role}): {cs[name]["token"]}')
    print('Keep private. Restart broker to load credential.')

def federation_demo():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp); a=root/'a';b=root/'b';initialize(a);initialize(b)
        # Provision distinct roles without logging tokens in the demo.
        for d,name,role in ((a,'relay-to-b','relay'),(b,'import-from-a','federation')):
            cs=creds(d);cs[name]={'role':role,'token':secrets.token_urlsafe(32)};(d/'credentials.json').write_bytes(encode(cs))
        sa=server(a,'127.0.0.1',0);sb=server(b,'127.0.0.1',0)
        threads=[threading.Thread(target=s.serve_forever,daemon=True) for s in (sa,sb)]
        for th in threads:th.start()
        def client(d,s,name):return Client(f'https://127.0.0.1:{s.server_port}',pin(d),creds(d)[name]['token'])
        c=client(a,sa,'consumer');src=client(a,sa,'relay-to-b');dst=client(b,sb,'import-from-a');w=client(b,sb,'provider-a')
        stop=threading.Event();workers=[]
        try:
            t=c.call('POST','/tasks',vector(19,23));print('Consumer -> Broker A:',t['task_id'])
            workers=[threading.Thread(target=provider,args=(w,stop),daemon=True),threading.Thread(target=relay,args=(src,dst,stop),daemon=True)]
            for th in workers:th.start()
            result=wait(c,t['task_id'],25)
            if result['state']!='SUCCEEDED' or result['result']!={'outcome':'ok','value':42}:raise RuntimeError(str(result))
            print('Broker A result:',result['result']);print('A usage:',src.call('GET','/federation/usage'));print('B usage:',dst.call('GET','/federation/usage'))
            print('PASS: Consumer A -> Broker A -> Broker B -> Provider B -> result 42')
        finally:
            stop.set()
            for th in workers:th.join(12)
            for s in (sa,sb):s.shutdown();s.server_close();s.market.close()
            for th in threads:th.join()

def main():
    p=argparse.ArgumentParser(description='CXP v0.1 — experimental trusted lab prototype');p.add_argument('--version',action='version',version=f'CXP {__version__} (wire draft0)');p.add_argument('--state',type=Path,default=DEFAULT); sub=p.add_subparsers(dest='cmd',required=True)
    storage_info=sub.add_parser('storage-info');storage_info.add_argument('--check',action='store_true')
    sub.add_parser('init');sub.add_parser('info');sub.add_parser('demo');sub.add_parser('federation-demo')
    ci=sub.add_parser('coop-init');ci.add_argument('--starter-units',type=int,default=8)
    sub.add_parser('cooperative-demo')
    for name in ('batch','benchmark'):
        q=sub.add_parser(name);q.add_argument('--workload',choices=['primes','pi-grid'],default='primes');q.add_argument('--size',type=int);q.add_argument('--chunks',type=int,default=8)
        if name=='batch':q.add_argument('--local',action='store_true');q.add_argument('--timeout',type=int,default=120)
        else:q.add_argument('--workers',type=int,choices=[1,2],default=2)
    for name in ('calibrate','allocate'):
        q=sub.add_parser(name);q.add_argument('--workload',choices=['primes','pi-grid'],default='primes');q.add_argument('--chunks',type=int,default=8);q.add_argument('--workers',type=int,choices=[1,2,4,8],default=2);q.add_argument('--timeout',type=int,default=120);q.add_argument('--model',type=Path)
        if name=='calibrate':
            q.add_argument('--small',type=int);q.add_argument('--large',type=int);q.add_argument('--repeats',type=int,choices=[2,3,4,5],default=3)
        else:
            q.add_argument('--size',type=int);q.add_argument('--route',choices=['auto','local','broker'],default='auto')
    sub.add_parser('allocation-demo')
    sub.add_parser('gateway-init');sub.add_parser('gateway-info')
    gw=sub.add_parser('gateway');gw.add_argument('--bind',default='127.0.0.1');gw.add_argument('--port',type=int,default=8443);gw.add_argument('--trusted-lab',action='store_true',required=True)
    tu=sub.add_parser('tunnel');tu.add_argument('--role',choices=['publish','access'],required=True);tu.add_argument('--gateway',required=True);tu.add_argument('--port',type=int,default=8443);tu.add_argument('--pin',required=True);tu.add_argument('--local-port',type=int,default=8400);tu.add_argument('--lanes',type=int,choices=range(1,9),default=4);tu.add_argument('--trusted-lab',action='store_true',required=True);tu.add_argument('--token-stdin',action='store_true',help='Read one gateway role token from redirected standard input (automation only)')
    cb=sub.add_parser('coop-balance');cb.add_argument('--role',choices=['consumer','provider'],default='consumer')
    g=sub.add_parser('grant-federation');g.add_argument('--role',choices=['relay','federation'],required=True);g.add_argument('--name',required=True)
    r=sub.add_parser('relay');r.add_argument('--trusted-lab',action='store_true',required=True);r.add_argument('--once',action='store_true')
    sub.add_parser('federation-usage')
    b=sub.add_parser('broker');b.add_argument('--bind',default='127.0.0.1');b.add_argument('--port',type=int,default=8400);b.add_argument('--trusted-lab',action='store_true',required=True)
    con=sub.add_parser('connect');con.add_argument('--role',choices=['consumer','provider','relay','federation'],required=True);con.add_argument('--url',required=True);con.add_argument('--pin',required=True)
    w=sub.add_parser('provider');w.add_argument('--trusted-lab',action='store_true',required=True);w.add_argument('--once',action='store_true');w.add_argument('--metrics',action='store_true');w.add_argument('--strict-linux',action='store_true',help='Require Linux prlimit and seccomp network denial')
    su=sub.add_parser('submit');su.add_argument('--a',type=int,default=17);su.add_argument('--b',type=int,default=25);su.add_argument('--task-file',type=Path)
    for name in ('status','cancel','wait'):
        a=sub.add_parser(name);a.add_argument('task_id');
        if name=='wait':a.add_argument('--timeout',type=int,default=60)
    args=p.parse_args();d=args.state
    if args.cmd in ('gateway-init','gateway-info','gateway','tunnel'):
        import asyncio
        from . import gateway as gw
        if d==DEFAULT:d=Path.home()/'.cxp-gateway-pre7'
        if args.cmd=='gateway-init':gw.init_state(d);print(json.dumps(gw.info(d),indent=2));print('Keep role tokens private.')
        elif args.cmd=='gateway-info':print(json.dumps(gw.info(d),indent=2))
        elif args.cmd=='gateway':
            if not 1<=args.port<=65535:raise ValueError('Port must be 1..65535')
            ipaddress.ip_address(args.bind)
            asyncio.run(gw.serve_gateway(d,args.bind,args.port))
        else:
            if not 1<=args.port<=65535 or not 1<=args.local_port<=65535:raise ValueError('Ports must be 1..65535')
            if not re.fullmatch('[0-9a-f]{64}',args.pin):raise ValueError('Gateway pin must be 64 lowercase hex characters')
            if args.token_stdin:
                if sys.stdin.isatty():raise ValueError('--token-stdin requires redirected standard input')
                token=sys.stdin.readline(130).rstrip('\r\n')
                if not 32<=len(token)<=128 or not token.isascii():raise ValueError('Invalid gateway token on standard input')
            else:
                token=getpass.getpass('Gateway role token (hidden): ')
            asyncio.run(gw.tunnel(args.role,args.gateway,args.port,args.pin,token,args.local_port,args.lanes))
    elif args.cmd=='storage-info':
        from .storage import inspect
        print(json.dumps(inspect(d/'market.sqlite',args.check),indent=2))
    elif args.cmd=='init':initialize(d);show_info(d)
    elif args.cmd=='info':show_info(d)
    elif args.cmd=='demo':demo()
    elif args.cmd=='federation-demo':federation_demo()
    elif args.cmd=='coop-init':coop_init(d,args.starter_units);show_info(d)
    elif args.cmd=='cooperative-demo':cooperative_demo()
    elif args.cmd in ('batch','benchmark'):
        from . import batch
        if args.size is None:args.size=2000000 if args.workload=='primes' else 10000
        if args.cmd=='benchmark':out=batch.benchmark(args.workload,args.size,args.chunks,args.workers)
        else:
            if not 1<=args.timeout<=300:raise ValueError('Timeout must be 1..300 seconds')
            tasks=batch.plan(args.workload,args.size,args.chunks)
            if args.local:
                values,seconds=batch.local(tasks);out=batch.report(args.workload,args.size,values,seconds)
            else:
                values,seconds,rows=batch.distributed(config(d,'consumer'),tasks,args.timeout);out=batch.report(args.workload,args.size,values,seconds,rows)
        print(json.dumps(out,indent=2))
    elif args.cmd in ('calibrate','allocate','allocation-demo'):
        from . import allocation as al
        if args.cmd=='allocation-demo':out=al.demo()
        else:
            if not 1<=args.timeout<=300:raise ValueError('Timeout must be 1..300 seconds')
            path=args.model or d/('allocation-'+args.workload+'.json')
            if args.cmd=='calibrate':
                defaults=(500000,4000000) if args.workload=='primes' else (2000,20000)
                out=al.calibrate(config(d,'consumer'),args.workload,args.small if args.small is not None else defaults[0],args.large if args.large is not None else defaults[1],args.chunks,args.workers,args.repeats,args.timeout)
                al.write_model(path,out);out=dict(out,model_file=str(path))
            else:
                c=config(d,'consumer') if args.route=='broker' or (args.route=='auto' and (d/'consumer.json').is_file()) else None
                size=args.size if args.size is not None else (2000000 if args.workload=='primes' else 10000)
                out=al.execute(c,al.read_model(path),args.workload,size,args.chunks,args.workers,args.route,args.timeout)
        print(json.dumps(out,indent=2))
    elif args.cmd=='coop-balance':print(json.dumps(config(d,args.role).call('GET','/cooperative/account'),indent=2))
    elif args.cmd=='grant-federation':grant(d,args.name,args.role)
    elif args.cmd=='relay':
        if not relay(config(d,'relay'),config(d,'federation'),once=args.once) and args.once:sys.exit(1)
    elif args.cmd=='federation-usage':
        src=config(d,'relay');dst=config(d,'federation');check_identity(src,dst)
        print(json.dumps({'source':src.call('GET','/federation/usage'),'destination':dst.call('GET','/federation/usage')},indent=2))
    elif args.cmd=='broker':
        s=server(d,args.bind,args.port);print(f'CXP broker listening on {args.bind}:{args.port} (trusted lab only)',flush=True)
        try:s.serve_forever()
        finally:s.server_close();s.market.close()
    elif args.cmd=='connect':
        token=getpass.getpass('Role token (hidden): ');x={'url':args.url,'pin':args.pin,'token':token};c=Client(**x);print(c.call('GET','/capabilities'));
        if args.role in ('relay','federation') and c.call('GET','/federation/identity')['role']!=args.role:raise ValueError('Incorrect federation role')
        d.mkdir(mode=0o700,parents=True,exist_ok=True);target=d/(args.role+'.json')
        if target.exists():raise ValueError(f'Config already exists: {target}; delete it locally to re-pair')
        write_secret(target,encode(x));print('Saved broker configuration.')
    elif args.cmd=='provider':
        print('CXP provider running; trusted lab workloads only',flush=True)
        measure=(lambda i,m:print(json.dumps({'task_id':i,**m}),flush=True)) if args.metrics else None
        provider(config(d,'provider'),once=args.once,show=lambda msg:print(msg,flush=True),measure=measure,strict_linux=args.strict_linux)
    else:
        c=config(d,'consumer')
        if args.cmd=='submit':
            x=json.loads(args.task_file.read_text()) if args.task_file else vector(args.a,args.b);task(x);result=c.call('POST','/tasks',x)
        elif args.cmd=='status':result=c.call('GET','/tasks/'+args.task_id)
        elif args.cmd=='cancel':result=c.call('POST','/tasks/'+args.task_id+'/cancel',{})
        else:result=wait(c,args.task_id,args.timeout)
        print(json.dumps(result,indent=2))
if __name__=='__main__':
    try:main()
    except KeyboardInterrupt:print('\nStopped.')
    except (OSError,ValueError,Problem,RuntimeError) as e:print('ERROR:',e,file=sys.stderr);sys.exit(1)
