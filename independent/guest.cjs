'use strict';
// Independently written baseline subset validator. No host capabilities are imported.
const fs = require('node:fs');
const crypto = require('node:crypto');
const fail = code => ({outcome:'error',code});
function reader(bytes) {
  let pos=0;
  return {
    get left(){return bytes.length-pos;},
    octet(){if(pos===bytes.length)throw Error('EOF'); return bytes[pos++];},
    u32(){let value=0; for(let i=0;i<5;i++){const x=this.octet();value+=(x&127)*128**i;if(!(x&128)){if(value>0xffffffff)throw Error('u32');return value;}}throw Error('leb');},
    signed(){for(let i=0;i<5;i++)if(!(this.octet()&128))return;throw Error('sleb');},
    bytes(n){if(n>this.left)throw Error('length');const b=bytes.subarray(pos,pos+n);pos+=n;return b;},
    count(max){const n=this.u32();if(n>max)throw Error('count');return n;},
    done(){if(this.left)throw Error('trailing');}
  };
}
function validate(raw,nargs){
  const r=reader(raw);if(r.bytes(8).toString('hex')!=='0061736d01000000')throw Error('magic');
  const types=[], funcs=[];let entry=-1,previous=0,hasCode=false;
  while(r.left){const id=r.octet(), s=reader(r.bytes(r.u32())); if(id===0)continue;
    if(id<=previous||![1,3,7,10].includes(id))throw Error('section');previous=id;
    if(id===1){const n=s.count(512);for(let i=0;i<n;i++){if(s.octet()!==96)throw Error('type');const a=s.count(64);for(let j=0;j<a;j++)if(s.octet()!==127)throw Error('param');const b=s.count(1);if(b&&s.octet()!==127)throw Error('return');types.push({a,b});}}
    if(id===3){const n=s.count(512);for(let i=0;i<n;i++)funcs.push(s.u32());}
    if(id===7){if(s.u32()!==1||!s.bytes(s.u32()).equals(Buffer.from('run'))||s.octet()!==0)throw Error('export');entry=s.u32();}
    if(id===10){hasCode=true;const n=s.count(512);if(n!==funcs.length)throw Error('code');for(let i=0;i<n;i++){const body=reader(s.bytes(s.u32()));const groups=body.count(1024);let locals=0;for(let j=0;j<groups;j++){locals+=body.u32();if(locals>4096||body.octet()!==127)throw Error('locals');}
      while(body.left){const op=body.octet();if(op===0x41)body.signed();else if([0x02,0x03,0x04].includes(op)){if(![0x40,0x7f].includes(body.octet()))throw Error('block');}else if([0x0c,0x0d,0x10,0x20,0x21,0x22].includes(op))body.u32();else if(op===0x0e){const k=body.count(4096);for(let j=0;j<=k;j++)body.u32();}else if(!([0,1,5,11,15,26,27].includes(op)||(op>=0x45&&op<=0x4f)||(op>=0x67&&op<=0x78)))throw Error('opcode');}
    }}s.done();
  }
  const sig=types[funcs[entry]];if(!hasCode||!sig||sig.a!==nargs||sig.b!==1)throw Error('signature');
}
function run(){
  let t,mod;
  try{t=JSON.parse(fs.readFileSync(0,'utf8'));if(t.profile!=='wasm-i32-v1'||!Array.isArray(t.args)||t.args.length>8||!t.args.every(x=>Number.isInteger(x)&&x>=-2147483648&&x<=2147483647))throw Error('args');
    const raw=Buffer.from(t.module_b64,'base64');if(!raw.length||raw.length>65536||raw.toString('base64')!==t.module_b64||crypto.createHash('sha256').update(raw).digest('hex')!==t.module_sha256)throw Error('digest');
    validate(raw,t.args.length);mod=new WebAssembly.Module(raw);
  }catch{return fail('invalid_module');}
  try{return {outcome:'ok',value:new WebAssembly.Instance(mod,{}).exports.run(...t.args)|0};}catch(e){return fail(e instanceof WebAssembly.RuntimeError?'trap':'provider_failure');}
}
process.stdout.write(JSON.stringify(run()));
