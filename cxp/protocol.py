import base64, hashlib, json, uuid, re
MAX_BODY=131072
PREFIX='/cxp/draft0'
PROFILE='wasm-i32-v1'
class Problem(Exception):
    def __init__(self,status,code): self.status=status; self.code=code; super().__init__(f'{status} {code}')
def bad(): raise Problem(400,'invalid_request')
def uid(): return str(uuid.uuid4())
def isid(x):
    try: return isinstance(x,str) and str(uuid.UUID(x))==x and uuid.UUID(x).version==4
    except (ValueError,TypeError,AttributeError): return False
def obj(x,keys):
    if type(x) is not dict or set(x)!=set(keys.split()): bad()
def integer(x,lo,hi):
    if type(x) is not int or not lo<=x<=hi: bad()
def mem(x):
    integer(x,65536,16777216)
    if x%65536: bad()
def decode(raw):
    def pairs(p):
        d={}
        for k,v in p:
            if k in d: bad()
            d[k]=v
        return d
    try: return json.loads(raw.decode('utf-8'),object_pairs_hook=pairs,parse_constant=lambda _:bad())
    except (ValueError,UnicodeError,RecursionError): bad()
def encode(v): return json.dumps(v,separators=(',',':'),ensure_ascii=True,allow_nan=False).encode()
def task(x):
    obj(x,'profile module_b64 module_sha256 args limits max_attempts queue_ttl_ms')
    if x['profile']!=PROFILE: raise Problem(422,'unsupported_profile')
    try:
        raw=base64.b64decode(x['module_b64'],validate=True)
        if base64.b64encode(raw).decode()!=x['module_b64']: bad()
    except (ValueError,TypeError): bad()
    if not raw or len(raw)>65536 or hashlib.sha256(raw).hexdigest()!=x['module_sha256']: bad()
    if type(x['args']) is not list or len(x['args'])>8: bad()
    for a in x['args']: integer(a,-2**31,2**31-1)
    obj(x['limits'],'wall_ms memory_bytes'); integer(x['limits']['wall_ms'],1,10000); mem(x['limits']['memory_bytes'])
    integer(x['max_attempts'],1,3); integer(x['queue_ttl_ms'],1000,3600000)
def offer(x):
    obj(x,'profiles slots memory_bytes_per_slot max_wall_ms')
    if x['profiles']!=[PROFILE]: raise Problem(422,'unsupported_profile')
    integer(x['slots'],0,64); mem(x['memory_bytes_per_slot']); integer(x['max_wall_ms'],1,10000)
def completion(x):
    if type(x) is not dict: bad()
    if x.get('outcome')=='ok':
        obj(x,'outcome value'); integer(x['value'],-2**31,2**31-1)
    elif x.get('outcome')=='error':
        obj(x,'outcome code')
        if x['code'] not in ('invalid_module','trap','limit','provider_failure'): bad()
    else: bad()
