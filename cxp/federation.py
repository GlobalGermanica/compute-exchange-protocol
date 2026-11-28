"""Experimental one-hop federation adapter. No guest code runs here."""
import ssl, time
from .protocol import PROFILE, Problem, uid, offer, completion, isid
from .broker import TERMINAL

EXT='federation-v1'
EMPTY={'profiles':[PROFILE],'slots':0,'memory_bytes_per_slot':65536,'max_wall_ms':1}

def check_identity(source, destination):
    if source.pin==destination.pin:
        raise ValueError('Federation requires distinct broker certificates')
    for c,role in ((source,'relay'),(destination,'federation')):
        i=c.call('GET','/federation/identity')
        if i.get('extension')!=EXT or i.get('role')!=role:
            raise ValueError('Incorrect federation credential or extension')


def capacity(destination):
    data=destination.call('GET','/federation/capacity')
    if data.get('extension')!=EXT or not isinstance(data.get('offers'),list):
        raise ValueError('Invalid federation capacity')
    # Advertise a real combination, not independent maxima from different providers.
    candidates=[]
    for v in data['offers']:
        offer(v)
        if v['slots']>0: candidates.append(dict(v,slots=1))
    return max(candidates,key=lambda v:(v['max_wall_ms'],v['memory_bytes_per_slot'])) if candidates else dict(EMPTY)


def forward(source,destination,lease,started,show=print,stop=None):
    """One source lease maps to at most one destination task (same submission key).

    Never renew the source lease in pre2. A downstream TTL leaves time for HTTP
    and result delivery. No claim of immediate cancellation across networks.
    """
    lid=lease['lease_id']; source_path='/leases/'+lid
    deadline=started+lease['lease_ttl_ms']/1000
    remote_id=None; committed=False; remote_terminal=False
    def active():
        sent=time.monotonic()
        v=source.call('GET','/federation/leases/'+lid)
        return min(deadline,sent+v['lease_ttl_ms']/1000)
    def stopped(): return stop is not None and stop.is_set()
    try:
        if stopped(): return False
        deadline=active()
        # Reserve 4.5s of source budget for downstream submission/return. Best
        # effort only: network stalls may consume the entire safety margin.
        ttl=min(15000,int((deadline-time.monotonic()-4.5)*1000),lease['task']['queue_ttl_ms'])
        if ttl<1000 or ttl<lease['task']['limits']['wall_ms']+250: return False
        req=dict(lease['task'],queue_ttl_ms=ttl,max_attempts=1)
        # Repeat only the identical request/key after an ambiguous transport error.
        for attempt in range(2):
            if stopped() or time.monotonic()+1>=deadline: return False
            try:
                remote=destination.call('POST','/tasks',req,key=lid);break
            except ssl.SSLError: raise
            except OSError:
                if attempt: raise
        remote_id=remote['task_id']
        if not isid(remote_id): raise ValueError('Invalid remote task ID')
        show(f"Forward {lease['task_id']} -> {remote_id}")
        while not stopped() and time.monotonic()+.5<deadline:
            deadline=active()
            remote=destination.call('GET','/tasks/'+remote_id)
            if remote['state'] in TERMINAL:
                remote_terminal=True
                result=remote.get('result')
                if remote['state']=='SUCCEEDED' and result and result.get('outcome')=='ok':
                    completion(result)
                elif remote['state']=='FAILED' and result and result.get('outcome')=='error' and result.get('code') in ('invalid_module','trap','limit'):
                    completion(result)
                else: return False
                if time.monotonic()>=deadline: return False
                source.call('POST',source_path+'/complete',result,key=lid)
                committed=True
                show(f"Completed {lease['task_id']} via {remote_id}: {result}")
                return True
            if stop: stop.wait(.35)
            else: time.sleep(.35)
        return False
    finally:
        if remote_id and not remote_terminal:
            try: destination.call('POST','/tasks/'+remote_id+'/cancel',{},key=lid)
            except (OSError,Problem,ValueError): pass
        if not committed:
            # If completion was committed but its response lost, release is stale
            # and cannot overwrite the terminal result.
            try: source.call('POST',source_path+'/release',{},key=lid)
            except (OSError,Problem,ValueError): pass


def relay(source,destination,stop=None,once=False,show=print):
    check_identity(source,destination)
    advertised=None; refreshed=0
    try:
        while not (stop and stop.is_set()):
            try:
                v=capacity(destination)
                if v!=advertised or time.monotonic()-refreshed>=8:
                    source.call('POST','/providers/offer',v);advertised=v;refreshed=time.monotonic()
                if v['slots']:
                    started=time.monotonic();l=source.call('POST','/providers/pull',{'pull_id':uid()})
                    if l:
                        ok=forward(source,destination,l,started,show,stop)
                        if once: return ok
                if stop: stop.wait(1.1)
                else: time.sleep(1.1)
            except ssl.SSLError: raise
            except (OSError,Problem) as e:
                if isinstance(e,Problem) and e.status in (401,403): raise
                show(f'Federation unavailable: {e}')
                try: source.call('POST','/providers/offer',EMPTY)
                except (OSError,Problem): pass
                advertised=None
                delay=60 if isinstance(e,Problem) and e.status==429 else 2
                if stop: stop.wait(delay)
                else: time.sleep(delay)
    finally:
        try: source.call('POST','/providers/offer',EMPTY)
        except (OSError,Problem): pass
