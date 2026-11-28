"""Optional broker-local reciprocal policy. One unit per accepted successful task.
Not a measure of real compute, financial asset, or a distributed ledger.
All mutations are part of Market's task transaction; no separate credit commit.
"""
import re
from .protocol import Problem

EXT='cooperative-v1'
NAME=re.compile(r'[A-Za-z0-9_-]{1,64}')

def validate(policy, credentials=None):
    if type(policy) is not dict or set(policy)!= {'accounts','starter_units'}:
        raise ValueError('Invalid cooperative policy fields')
    mapping=policy['accounts']; starter=policy['starter_units']
    if type(mapping) is not dict or not 1<=len(mapping)<=256 or type(starter) is not int or not 1<=starter<=1000:
        raise ValueError('Invalid cooperative account mapping or starter units')
    if any(not isinstance(p,str) or not NAME.fullmatch(p) or not isinstance(a,str) or not NAME.fullmatch(a) for p,a in mapping.items()):
        raise ValueError('Invalid cooperative principal or account name')
    if credentials is not None:
        if set(mapping)!=set(credentials) or any(c['role'] not in ('consumer','provider') for c in credentials.values()):
            raise ValueError('Cooperative broker requires all credentials mapped, consumer/provider only')
        if len({c['token'] for c in credentials.values()})!=len(credentials):
            raise ValueError('Duplicate credential tokens')
    return {'accounts':dict(mapping),'starter_units':starter}

def initialize(policy):
    return {'policy':policy,'virtual_time':0,'settlements':0,'accounts':{
        a:{'balance':policy['starter_units'],'earned':0,'spent':0,'dispatches':0,'finish':0}
        for a in sorted(set(policy['accounts'].values()))},'receipts':[]}

def account(s,p):
    try: return s['cooperative']['policy']['accounts'][p]
    except KeyError: raise Problem(403,'forbidden')

def reservations(s):
    counts={a:0 for a in s['cooperative']['accounts']}
    for l in s['leases'].values():
        counts[account(s,s['tasks'][l['task_id']]['owner'])]+=1
    return counts

def choose(s,p,candidates):
    c=s['cooperative']; records=c['accounts']; worker=account(s,p); reserved=reservations(s)
    eligible={}
    # Input order is submission order. Only the oldest compatible task per account competes.
    for t in candidates:
        a=account(s,t['owner'])
        if a!=worker and records[a]['balance']>reserved[a]: eligible.setdefault(a,t)
    if not eligible: return None
    a=min(eligible,key=lambda a:max(c['virtual_time'],records[a]['finish']))
    rec=records[a]; score=max(c['virtual_time'],rec['finish']); c['virtual_time']=score
    weight=1+min(7,rec['balance']//4)
    rec['finish']=score+(1024+weight-1)//weight; rec['dispatches']+=1
    return eligible[a]

def settle(s,t,p,now):
    c=s['cooperative']; a=account(s,t['owner']); b=account(s,p)
    if a==b or c['accounts'][a]['balance']<1 or t.get('cooperative_settled'):
        raise RuntimeError('Cooperative settlement invariant violated')
    c['accounts'][a]['balance']-=1; c['accounts'][a]['spent']+=1
    c['accounts'][b]['balance']+=1; c['accounts'][b]['earned']+=1
    c['settlements']+=1; t['cooperative_settled']=True
    c['receipts'].append({'sequence':c['settlements'],'task_id':t['task_id'],'consumer_account':a,'provider_account':b,'units':1,'at_unix_ms':int(now*1000)})
    c['receipts']=c['receipts'][-256:]

def view(s,p):
    c=s['cooperative']; a=account(s,p); r=c['accounts'][a]; reserved=reservations(s)[a]
    return {'extension':EXT,'account':a,'balance':r['balance'],'reserved':reserved,'available':r['balance']-reserved,
            'earned':r['earned'],'spent':r['spent'],'dispatches':r['dispatches'],'weight':1+min(7,r['balance']//4),
            'recent_receipts':[x for x in c['receipts'] if a in (x['consumer_account'],x['provider_account'])]}
