'use strict';
// Standalone JavaScript Draft 0 consumer/provider. No Python modules or npm dependencies.
const fs=require('node:fs'); const os=require('node:os');const path=require('node:path');
const https=require('node:https');const tls=require('node:tls');const crypto=require('node:crypto');
const {spawn}=require('node:child_process');const {performance}=require('node:perf_hooks');
const PREFIX='/cxp/draft0', PROFILE='wasm-i32-v1', MAX=131072;
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const uuid=()=>crypto.randomUUID();
class HttpError extends Error{constructor(status,code){super(`${status} ${code}`);this.status=status;}}
class PinnedAgent extends https.Agent{
  constructor(pin){super({keepAlive:false,maxSockets:1});this.pin=pin;}
  createConnection(opts,callback){
    // Do not hand a socket to HTTP until the TLS handshake and fingerprint check finish.
    const socket=tls.connect({host:opts.host,port:opts.port,minVersion:'TLSv1.3',maxVersion:'TLSv1.3',rejectUnauthorized:false});
    let done=false;const finish=(err,s)=>{if(done)return;done=true;clearTimeout(timer);socket.removeListener('error',onerror);callback(err,s);};
    const onerror=e=>finish(e);socket.once('error',onerror);
    const timer=setTimeout(()=>{finish(Error('TLS handshake timeout'));socket.destroy();},4000);
    socket.once('secureConnect',()=>{const raw=socket.getPeerCertificate().raw;const actual=raw&&crypto.createHash('sha256').update(raw).digest('hex');if(!actual||!crypto.timingSafeEqual(Buffer.from(actual),Buffer.from(this.pin))){finish(Error('Certificate pin mismatch; no credentials sent'));socket.destroy();return;}finish(null,socket);});
    // Returning undefined is intentional: the agent waits for the callback.
  }
}
class CXP{
  constructor(config){this.url=new URL(config.url);if(this.url.protocol!=='https:'||this.url.username||this.url.password||this.url.pathname!=='/'||this.url.search||this.url.hash)throw Error('Use https://HOST:PORT only');if(!/^[a-f0-9]{64}$/.test(config.pin)||typeof config.token!=='string'||!config.token||/[\r\n]/.test(config.token))throw Error('Invalid credentials');this.pin=config.pin;this.token=config.token;}
  call(method,route,body,key){return new Promise((resolve,reject)=>{
    const agent=new PinnedAgent(this.pin);const raw=body===undefined?null:Buffer.from(JSON.stringify(body));
    const headers={Authorization:'Bearer '+this.token,Accept:'application/json',Connection:'close'};
    if(raw){headers['Content-Type']='application/json';headers['Content-Length']=raw.length;if(route!=='/providers/pull')headers['Idempotency-Key']=key||uuid();}
    const req=https.request(new URL(PREFIX+route,this.url),{method,headers,agent},res=>{let chunks=[],size=0;res.on('data',b=>{size+=b.length;if(size>MAX){req.destroy(Error('Oversize response'));return;}chunks.push(b);});res.on('error',reject);res.on('end',()=>{try{const data=size?JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(Buffer.concat(chunks))):null;if(res.statusCode>=400)throw new HttpError(res.statusCode,data?.code||'unknown');if(![200,201,204].includes(res.statusCode))throw Error('Unexpected response; redirects not followed');resolve(data);}catch(e){reject(e);}});});
    const timer=setTimeout(()=>req.destroy(Error('Request deadline')),5000);req.on('error',reject);req.on('close',()=>{clearTimeout(timer);agent.destroy();});req.end(raw||undefined);
  });}
}
function offer(slots){return {profiles:[PROFILE],slots,memory_bytes_per_slot:16777216,max_wall_ms:10000};}
function execute(task,deadline){return new Promise(resolve=>{
  const error=code=>({outcome:'error',code});const budget=Math.floor(Math.min(task?.limits?.wall_ms||0,deadline-performance.now()-100));if(budget<=0)return resolve(error('limit'));
  const guest=path.join(__dirname,'guest.cjs');const argv=['--permission',`--allow-fs-read=${guest}`,'--disable-wasm-trap-handler','--max-old-space-size=64',guest];
  const linux=process.platform==='linux'&&fs.existsSync('/usr/bin/prlimit');const cmd=linux?'/usr/bin/prlimit':process.execPath;const args=linux?['--as=2147483648','--cpu=11','--fsize=0','--nofile=64','--core=0','--',process.execPath,...argv]:argv;
  const cwd=fs.mkdtempSync(path.join(os.tmpdir(),'cxp-js-'));const env={};for(const k of ['SystemRoot','WINDIR','TEMP','TMP'])if(process.env[k])env[k]=process.env[k];
  let child;try{child=spawn(cmd,args,{cwd,env,stdio:['pipe','pipe','ignore'],windowsHide:true});}catch{fs.rmSync(cwd,{recursive:true,force:true});return resolve(error('provider_failure'));}
  let limit=false, output=[],size=0,failed=false;
  const timer=setTimeout(()=>{limit=true;child.kill('SIGKILL');},budget);
  child.on('error',()=>{failed=true;});child.stdin.on('error',()=>{});
  child.stdout.on('data',b=>{size+=b.length;if(size>4096){limit=true;child.kill('SIGKILL');}else output.push(b);});
  child.on('close',(code,signal)=>{clearTimeout(timer);fs.rmSync(cwd,{recursive:true,force:true});if(limit||signal==='SIGXCPU')return resolve(error('limit'));if(failed||code!==0)return resolve(error('provider_failure'));try{const r=JSON.parse(Buffer.concat(output));if((r.outcome==='ok'&&Number.isInteger(r.value)&&r.value>=-2147483648&&r.value<=2147483647)||(r.outcome==='error'&&['invalid_module','trap','limit','provider_failure'].includes(r.code)))return resolve(r);}catch{}resolve(error('provider_failure'));});
  child.stdin.end(JSON.stringify(task));
});}
async function provider(c,once){let stop=false,last=-Infinity;const stopFn=()=>{stop=true;};process.on('SIGINT',stopFn);process.on('SIGTERM',stopFn);
  try{while(!stop){try{if(performance.now()-last>=8000){await c.call('POST','/providers/offer',offer(1));last=performance.now();}const sent=performance.now();const lease=await c.call('POST','/providers/pull',{pull_id:uuid()});if(!lease){await sleep(1000+Math.random()*200);continue;}const deadline=sent+lease.lease_ttl_ms;
      if(!stop&&deadline-performance.now()>200){const result=await execute(lease.task,deadline);if(!stop&&performance.now()<deadline){await c.call('POST',`/leases/${lease.lease_id}/complete`,result);console.log(JSON.stringify({task_id:lease.task_id,result}));}else if(performance.now()<deadline)await c.call('POST',`/leases/${lease.lease_id}/release`,{});}
      else if(performance.now()<deadline)await c.call('POST',`/leases/${lease.lease_id}/release`,{});
      if(once)return;
    }catch(e){if([401,403].includes(e.status)||e.message.includes('pin mismatch'))throw e;console.error(e.message);await sleep(e.status===429?60000:2000);}}
  }finally{try{await c.call('POST','/providers/offer',offer(0));}catch{}process.removeListener('SIGINT',stopFn);process.removeListener('SIGTERM',stopFn);}}
async function main(){const [cmd,file,...args]=process.argv.slice(2);if(!['capabilities','submit','status','wait','cancel','provider'].includes(cmd)||!file)throw Error('Usage: node independent/cxp.cjs COMMAND CONFIG.json [TASK.json | TASK_ID | --trusted-lab [--once]]');const c=new CXP(JSON.parse(fs.readFileSync(file,'utf8')));let out;
  if(cmd==='provider'){if(!args.includes('--trusted-lab'))throw Error('Explicit --trusted-lab required');if(Number(process.versions.node.split('.')[0])<22)throw Error('Node 22+ required');return provider(c,args.includes('--once'));}
  if(cmd==='capabilities')out=await c.call('GET','/capabilities');
  if(cmd==='submit'){if(!args[0])throw Error('Provide task JSON file');out=await c.call('POST','/tasks',JSON.parse(fs.readFileSync(args[0],'utf8')));}
  if(['status','wait','cancel'].includes(cmd)){if(!/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(args[0]||''))throw Error('Task UUID required');const route='/tasks/'+args[0];if(cmd==='cancel')out=await c.call('POST',route+'/cancel',{});else if(cmd==='status')out=await c.call('GET',route);else{const end=performance.now()+60000;do{out=await c.call('GET',route);if(['SUCCEEDED','FAILED','CANCELLED','EXPIRED'].includes(out.state))break;await sleep(500);}while(performance.now()<end);if(!['SUCCEEDED','FAILED','CANCELLED','EXPIRED'].includes(out.state))throw Error('Still pending; query status with task ID');}}
  console.log(JSON.stringify(out));
}
if(require.main===module)main().catch(e=>{console.error('ERROR:',e.message);process.exitCode=1;});
module.exports={CXP,execute,provider};
