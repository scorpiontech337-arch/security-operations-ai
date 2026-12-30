"""V4-only provider coordination. No changes to the underlying gateway/engine."""
from contextvars import ContextVar
from threading import Lock
from time import monotonic, sleep
from app.llm.gateway import _TransientError

_STATS=ContextVar("v4_provider_stats",default=None)

def start_stats():
    return _STATS.set({"calls":0,"retries":0,"transient_errors":0})

def finish_stats(token):
    counts=dict(_STATS.get() or {})
    _STATS.reset(token)
    return counts

class ResilientGateway:
    """Share a bounded retry/cooldown across all V4 nodes and V3's public
    gateway dependency. Never retry authentication/configuration/validation.
    One in-flight provider request per chatbot process reduces burst pressure.
    """
    def __init__(self,gateway,*,delays=(4.0,12.0),min_interval=1.0,clock=monotonic,wait=sleep):
        self.gateway=gateway
        self.delays=tuple(delays)
        self.min_interval=min_interval
        self.clock=clock
        self.wait=wait
        self.lock=Lock()
        self.next_request=0.0

    def chat(self,**kwargs):
        stats=_STATS.get()
        for attempt in range(len(self.delays)+1):
            with self.lock:
                delay=self.next_request-self.clock()
                if delay>0:self.wait(delay)
                if stats is not None:
                    stats["calls"]+=1
                    stats["retries"]+=int(attempt>0)
                try:
                    return self.gateway.chat(**kwargs)
                except _TransientError:
                    if stats is not None:stats["transient_errors"]+=1
                    if attempt==len(self.delays):raise
                    self.next_request=max(self.next_request,self.clock()+self.delays[attempt])
                finally:
                    self.next_request=max(self.next_request,self.clock()+self.min_interval)
        raise AssertionError("unreachable")
