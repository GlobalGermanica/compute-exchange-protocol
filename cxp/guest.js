// Trusted-lab subset: core i32, no imports, memory, tables, globals or host calls.
const fs = require('node:fs');
const fail = code => { process.stdout.write(JSON.stringify({outcome:'error',code})); };
function check(buf, nargs) {
  const r = (b) => ({b,p:0,byte(){if(this.p>=this.b.length)throw Error();return this.b[this.p++];}, leb(){let n=0;for(let i=0;i<5;i++){let x=this.byte();n+=(x&127)*2**(7*i);if(!(x&128)){if(n>0xffffffff)throw Error();return n;}}throw Error();}, skipLeb(){for(let i=0;i<5;i++)if(!(this.byte()&128))return;throw Error();},take(n){if(n>this.b.length-this.p)throw Error();let a=this.b.subarray(this.p,this.p+n);this.p+=n;return a;},end(){if(this.p!==this.b.length)throw Error();}});
  let a=r(buf); if(a.take(8).toString('hex')!=='0061736d01000000')throw Error();
  let types=[],funcs=[],index=-1,seen=new Set();
  while(a.p<buf.length){let id=a.byte(),s=r(a.take(a.leb()));if(id===0)continue;if(![1,3,7,10].includes(id)||seen.has(id))throw Error();seen.add(id);
    if(id===1){let n=s.leb();if(n>512)throw Error();for(let i=0;i<n;i++){if(s.byte()!==0x60)throw Error();let k=s.leb();if(k>64)throw Error();for(let j=0;j<k;j++)if(s.byte()!==0x7f)throw Error();let m=s.leb();if(m>1)throw Error();if(m&&s.byte()!==0x7f)throw Error();types.push([k,m]);}}
    if(id===3){let n=s.leb();if(n>512)throw Error();for(let i=0;i<n;i++)funcs.push(s.leb());}
    if(id===7){if(s.leb()!==1||s.take(s.leb()).toString()!=='run'||s.byte()!==0)throw Error();index=s.leb();}
    if(id===10){let n=s.leb();if(n!==funcs.length)throw Error();for(let i=0;i<n;i++){let c=r(s.take(s.leb())),g=c.leb(),total=0;if(g>1024)throw Error();for(let j=0;j<g;j++){total+=c.leb();if(total>4096||c.byte()!==0x7f)throw Error();}while(c.p<c.b.length){let op=c.byte();if([2,3,4].includes(op)){if(![0x40,0x7f].includes(c.byte()))throw Error();}else if([0x0c,0x0d,0x10,0x20,0x21,0x22].includes(op)){c.leb();}else if(op===0x0e){let k=c.leb();if(k>4096)throw Error();for(let j=0;j<=k;j++)c.leb();}else if(op===0x41){c.skipLeb();}else if(!([0,1,5,0x0b,0x0f,0x1a,0x1b].includes(op)||(op>=0x45&&op<=0x4f)||(op>=0x67&&op<=0x78)))throw Error();}}}
    s.end();
  }
  let t=types[funcs[index]];if(!t||t[0]!==nargs||t[1]!==1||!seen.has(10))throw Error();
}
try {
 const task=JSON.parse(fs.readFileSync(0,'utf8')); const buf=Buffer.from(task.module_b64,'base64');
 const cpuStart=process.cpuUsage(); const wallStart=process.hrtime.bigint();
 let mod; try {check(buf,task.args.length);mod=new WebAssembly.Module(buf);} catch(e){fail('invalid_module');process.exit(0);}
 try { const instance=new WebAssembly.Instance(mod,{}); const value=instance.exports.run(...task.args);process.stdout.write(JSON.stringify({outcome:'ok',value:value|0})); const cpu=process.cpuUsage(cpuStart); process.stderr.write('CXP_METRICS '+JSON.stringify({guest_cpu_us:cpu.user+cpu.system,guest_wall_us:Number((process.hrtime.bigint()-wallStart)/1000n)})+'\n'); }
 catch(e){fail(e instanceof WebAssembly.RuntimeError?'trap':'provider_failure');}
} catch(e){fail('provider_failure');}
