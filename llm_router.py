"""Capability selection above the shared Gemini scheduler; no provider discovery."""
import concurrent.futures
import contextlib
import threading
import time
import contextvars
from gemini_request_scheduler import GeminiRequestBudget,request_budget_scope,current_request_budget

_ROUTE=contextvars.ContextVar('verified_capability_route',default=None)
def current_route():return _ROUTE.get()
_TASK=contextvars.ContextVar('capability_task',default=None)
def current_task():return _TASK.get()
@contextlib.contextmanager
def task_scope(task):
    token=_TASK.set(task)
    try:yield
    finally:_TASK.reset(token)

class ResourcePermits:
    def __init__(self,**limits):
        self.semaphores={k:threading.BoundedSemaphore(v) for k,v in limits.items() if type(v) is int and v>0}
        self.active={k:0 for k in self.semaphores};self.peaks=dict(self.active);self.lock=threading.Lock()
    @contextlib.contextmanager
    def acquire(self,kind,timeout=10):
        semaphore=self.semaphores[kind]
        if not semaphore.acquire(timeout=timeout):raise TimeoutError('RESOURCE_PERMIT_TIMEOUT')
        with self.lock:self.active[kind]+=1;self.peaks[kind]=max(self.peaks[kind],self.active[kind])
        try:yield
        finally:
            with self.lock:self.active[kind]-=1
            semaphore.release()

class CapabilityRouter:
    def __init__(self,catalog,transports,*,enabled=False,budget=0,permits=None):
        self.catalog=catalog;self.transports=transports;self.enabled=enabled
        self.budget=budget if isinstance(budget,GeminiRequestBudget) else GeminiRequestBudget(max_requests=budget,max_elapsed_s=30)
        self.permits=permits or ResourcePermits(**{name:1 for name in transports})
    def request(self,task,payload,*,context_tokens=0):
        if not self.enabled or self.budget.remaining_operations<=0:return {'status':'DEGRADED','reason':'ROUTER_DISABLED_OR_ZERO_BUDGET','provider_calls':0}
        candidates=[r for r in self.catalog if r.get('configured') is True and r.get('verified_free') is True
                    and task in r.get('capabilities',[]) and r.get('context_tokens',0)>=context_tokens
                    and r.get('cooldown_until',0)<=time.time() and r.get('account_verified') is True
                    and r.get('provider') in self.transports]
        if not candidates:return {'status':'DEGRADED','reason':'NO_VERIFIED_FREE_CAPABILITY','provider_calls':0}
        route=candidates[0]
        try:
            with self.permits.acquire(route['provider']),request_budget_scope(self.budget):
                # Gemini transport is the established scheduled ask/client. Its
                # HTTP boundary consumes this shared budget, never a second lane.
                if route['provider']!='gemini':self.budget.consume()
                token=_ROUTE.set(route)
                try:result=self.transports[route['provider']](model=route['model'],task=task,payload=payload,budget=self.budget)
                finally:_ROUTE.reset(token)
            return {'status':'VERIFIED_OFFLINE' if route.get('synthetic') else 'PROVIDER_RETURNED_UNVERIFIED',
                    'result':result,'provider':route['provider'],'model':route['model']}
        except Exception as exc:
            return {'status':'DEGRADED','reason':type(exc).__name__,'fact_verified':False}

def route_bot_request(config,scheduled_callback,*,task,payload,system=None,schema=None):
    import datetime as dt
    catalog=[]
    for row in config.get('capability_catalog',[]):
        proof=row.get('free_eligibility_evidence') or {}
        try:expires=dt.datetime.fromisoformat(proof['expires_at'].replace('Z','+00:00'))
        except (KeyError,TypeError,ValueError):continue
        if (proof.get('billing_enabled') is not False or proof.get('project_id')!=row.get('project_id')
                or not proof.get('verification_record') or expires.tzinfo is None or expires<=dt.datetime.now(dt.timezone.utc)):continue
        catalog.append(row)
    budget=current_request_budget(default_max_requests=max(0,int(config.get('capability_request_budget',0))),default_elapsed_s=30)
    if int(config.get('capability_request_budget',0))<=0:raise RuntimeError('CAPABILITY_ROUTER_ZERO_BUDGET')
    if budget.max_requests>int(config.get('capability_request_budget',0)):raise RuntimeError('CAPABILITY_ROUTER_PARENT_BUDGET_EXCEEDS_CONFIGURED_CAP')
    transports={'gemini':lambda **kwargs:scheduled_callback()}
    if config.get('groq_enabled') is True:
        from provider_clients import groq_transport
        transports['groq']=lambda **kwargs:groq_transport(config,system=system,schema=schema,**kwargs)
    router=CapabilityRouter(catalog,transports,enabled=True,
                            budget=budget)
    result=router.request(task,payload,context_tokens=max(1,len(str(payload))//3))
    if 'result' not in result:raise RuntimeError('CAPABILITY_ROUTER_DEGRADED_'+result.get('reason','UNKNOWN'))
    return result['result']
