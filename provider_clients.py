"""Optional bounded free-account clients. No network or credential reads at import."""
import datetime as dt
import hashlib
import json
import os
import pathlib
import sqlite3
import time
from collections.abc import Mapping
from contextlib import closing

ROOT=pathlib.Path(__file__).resolve().parent


class ProviderFailure(RuntimeError):
    """Secret-free public error; response bodies and request URLs are not logged."""


def key(root,provider):
    value=os.environ.get(provider.upper()+'_API_KEY')
    if not value:
        path=pathlib.Path(root)/'config/provider_credentials.local.json'
        try:value=json.loads(path.read_text(encoding='utf-8')).get(provider+'_api_key')
        except (OSError,ValueError):value=None
    if not value:raise ProviderFailure('PROVIDER_KEY_NOT_CONFIGURED')
    return value


class ProviderGate:
    """Process-shared daily budget, single flight and cooldown; never retries HTTP."""
    def __init__(self,root,provider,credential,cap):
        from newsroom.common import guard_write
        self.path=guard_write(pathlib.Path(root)/'work/research/provider_limits.db')
        self.path.parent.mkdir(parents=True,exist_ok=True)
        self.scope=provider+':'+hashlib.sha256(credential.encode()).hexdigest()[:20]
        self.cap=cap
        with closing(sqlite3.connect(self.path)) as c, c:
            c.execute('CREATE TABLE IF NOT EXISTS free_provider_limits(scope TEXT PRIMARY KEY,day TEXT,used INTEGER,next_at REAL,lease_until REAL)')

    def reserve(self):
        if type(self.cap) is not int or not 1<=self.cap<=20:raise ProviderFailure('ZERO_OR_INVALID_PROVIDER_BUDGET')
        day=dt.datetime.now(dt.timezone.utc).date().isoformat();now=time.time()
        with closing(sqlite3.connect(self.path,timeout=2)) as c, c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT day,used,next_at,lease_until FROM free_provider_limits WHERE scope=?',(self.scope,)).fetchone()
            used=row[1] if row and row[0]==day else 0
            if used>=self.cap:raise ProviderFailure('PROVIDER_DAILY_BUDGET_EXHAUSTED')
            if row and max(row[2],row[3])>now:raise ProviderFailure('PROVIDER_PACING_OR_COOLDOWN')
            c.execute('INSERT OR REPLACE INTO free_provider_limits VALUES(?,?,?,?,?)',(self.scope,day,used+1,now+2,now+35))

    def finish(self,cooldown=0):
        with closing(sqlite3.connect(self.path,timeout=2)) as c, c:
            c.execute('UPDATE free_provider_limits SET lease_until=0,next_at=MAX(next_at,?) WHERE scope=?',(time.time()+cooldown,self.scope))


def request_json(method,url,*,api_key,params=None,payload=None,timeout=15,session=None,header_sink=None):
    """Only fixed provider origins; no redirects and no automatic retries."""
    allowed={'https://api.groq.com/openai/v1/chat/completions','https://api.groq.com/openai/v1/models',
             'https://serpapi.com/account.json','https://serpapi.com/search.json'}
    if url not in allowed:raise ProviderFailure('PROVIDER_ENDPOINT_REFUSED')
    if session is None:
        import requests
        session=requests
    kwargs={'timeout':min(20,max(.1,timeout)),'allow_redirects':False}
    if url.startswith('https://api.groq.com/'):
        kwargs['headers']={'Authorization':'Bearer '+api_key}
    else:params={**(params or {}),'api_key':api_key}
    if params:kwargs['params']=params
    if payload is not None:kwargs['json']=payload
    try:
        response=session.request(method,url,**kwargs)
    except Exception as exc:
        raise ProviderFailure('PROVIDER_TRANSPORT_'+type(exc).__name__) from None
    safe_headers={k.lower():str(v) for k,v in response.headers.items() if k.lower().startswith('x-ratelimit-') or k.lower()=='retry-after'} if isinstance(getattr(response,'headers',None),Mapping) else {}
    if header_sink:header_sink(safe_headers)
    if response.status_code!=200:
        code=response.status_code
        error=ProviderFailure('PROVIDER_HTTP_'+str(code))
        try:
            reason=response.json().get('error',{})
            identifier=str(reason.get('code') or reason.get('type') or '')
            import re
            error.provider_code=identifier if re.fullmatch(r'[A-Za-z0-9_.-]{1,100}',identifier) else 'UNCLASSIFIED'
            message=str(reason.get('message','')).replace(api_key,'[REDACTED]')
            message=re.sub(r'https?://\S+|AIza[\w-]{20,}|gsk_[\w]{20,}','[REDACTED]',message)
            error.provider_message=message[:400]
        except (ValueError,AttributeError):pass
        error.retry_after=safe_headers.get('retry-after')
        error.cooldown=60 if code==429 else 15 if code in {503,504} else 5
        raise error
    if len(response.content)>2_000_000:raise ProviderFailure('PROVIDER_BODY_LIMIT')
    try:return response.json()
    except ValueError:raise ProviderFailure('PROVIDER_JSON_INVALID') from None


def groq_transport(config,*,model,task,payload,budget,system=None,schema=None,session=None):
    if task not in {'text','json'}:raise ProviderFailure('GROQ_GROUNDING_OR_CAPABILITY_UNSUPPORTED')
    root=pathlib.Path(config.get('provider_root',ROOT))
    credential=key(root,'groq')
    central=None;reservation=None;cache_key=None
    if config.get('shared_quota_enabled'):
        from quota_runtime import groq_context,groq_usage,fingerprint
        from shared_quota import Deferred
        try:
            central,scope=groq_context(root,model)
            cache_key=fingerprint([scope,task,payload,system,str(schema),'oss_supported_parameters_v2',config.get('groq_reasoning_effort'),config.get('groq_max_completion_tokens',512)])
            cached=central.cached(cache_key)
            if cached is None:
                with central.db() as c:
                    row=c.execute('SELECT body FROM cache WHERE key=?',(cache_key,)).fetchone()
                    if row:
                        try:
                            cached=json.loads(row[0])
                            central.cache(cache_key,cached,ttl=86400)
                        except Exception:cached=None
            if cached is not None:return cached
            reservation=central.reserve(scope,cache_key,groq_usage(str(system)+str(payload),config.get('groq_max_completion_tokens',512)))
            if not reservation['execute']:raise Deferred('EXISTING_ATTEMPT_REQUIRES_RECONCILIATION')
        except Deferred as exc:
            if str(exc).startswith('QUOTA_EXHAUSTED:tokens_minute') and getattr(exc, 'retry_at', None) and 0 < exc.retry_at - time.time() <= 20:
                time.sleep(exc.retry_at - time.time() + 0.5)
                reservation=central.reserve(scope,cache_key,groq_usage(str(system)+str(payload),config.get('groq_max_completion_tokens',512)))
            else:
                error=ProviderFailure(str(exc));error.retry_at=exc.retry_at
                raise error from None
    gate=None if central else ProviderGate(root,'groq',credential,config.get('groq_daily_request_cap',0))
    if gate:gate.reserve()
    cooldown=0
    try:
        messages=[]
        if system:messages.append({'role':'system','content':str(system)})
        messages.append({'role':'user','content':str(payload)})
        body={'model':model,'messages':messages,'max_completion_tokens':min(4096,max(128,int(config.get('groq_max_completion_tokens',512))))}
        effort=config.get('groq_reasoning_effort')
        if effort:
            if effort not in {'low','medium','high'} or not model.startswith('openai/gpt-oss-'):raise ProviderFailure('GROQ_REASONING_SETTING_INVALID')
            body['reasoning_effort']=effort
            # GPT-OSS rejects reasoning_format; keep effort and schema only.
            if task=='json' and not model.startswith('openai/gpt-oss-'):body['reasoning_format']='hidden'
        if task=='json':
            shape=schema.model_json_schema() if hasattr(schema,'model_json_schema') else schema if isinstance(schema,dict) else None
            if shape:
                body['response_format']={'type':'json_schema','json_schema':{'name':'bot_response','strict':True,'schema':shape}}
            else:
                body['response_format']={'type':'json_object'}
                messages.insert(0,{'role':'system','content':'Return only a valid JSON object.'})
        data=request_json('POST','https://api.groq.com/openai/v1/chat/completions',api_key=credential,
                          payload=body,timeout=min(20,budget.remaining_s),session=session,
                          header_sink=(lambda h:central.cache('groq_headers:'+scope,h,ttl=3600)) if central else None)
        choice=data.get('choices',[{}])[0]
        if choice.get('finish_reason')!='stop':raise ProviderFailure('GROQ_INCOMPLETE_RESPONSE')
        content=choice.get('message',{}).get('content')
        if not isinstance(content,str) or not content.strip():raise ProviderFailure('GROQ_EMPTY_RESPONSE')
        if task=='json':
            try:
                value=json.loads(content)
                if hasattr(schema,'model_validate'):schema.model_validate(value)
                elif isinstance(schema,dict):
                    import jsonschema
                    jsonschema.validate(value,schema)
            except Exception:raise ProviderFailure('GROQ_SCHEMA_VALIDATION_FAILED') from None
        if central:
            tokens=data.get('usage',{}).get('total_tokens')
            actual=None if tokens is None else {'requests_minute':1,'requests_day':1,'tokens_minute':tokens,'tokens_day':tokens}
            central.complete(reservation['id'],actual)
            central.cache(cache_key,content)
        return content
    except ProviderFailure as exc:
        if central and reservation:
            central.cache('groq_last_error:'+scope,{'status':str(exc),'provider_code':getattr(exc,'provider_code',None),
                'provider_message':getattr(exc,'provider_message',None)},ttl=3600)
            central.uncertain(reservation['id'])
            code=int(str(exc).rsplit('_',1)[-1]) if str(exc).rsplit('_',1)[-1].isdigit() else 500
            central.failure(scope,code,getattr(exc,'retry_after',None) or getattr(exc,'cooldown',None))
        cooldown=getattr(exc,'cooldown',5)
        raise
    finally:
        if gate:gate.finish(cooldown)


def serpapi_search(store,query,hours,limit,deadline,*,session=None):
    """One free search after fresh account readback; results confer no reuse rights."""
    from sources.core import normalize_item
    if store.config.get('serpapi_daily_request_cap',0)<=0:raise ProviderFailure('ZERO_SERPAPI_BUDGET')
    credential=key(store.root,'serpapi')
    central=None;reservation=None
    if store.config.get('shared_quota_enabled'):
        from quota_runtime import serp_context,fingerprint,manager
        from shared_quota import Deferred
        cache_key=fingerprint(['serpapi',query,hours,limit])
        central=manager(store.root)
        cached=central.cached(cache_key)
        if cached is not None:return cached
    remaining=lambda:max(.1,deadline-time.monotonic())
    account=request_json('GET','https://serpapi.com/account.json',api_key=credential,timeout=remaining(),session=session)
    if account.get('plan_name')!='Free Plan' or account.get('plan_monthly_price')!=0 or account.get('total_searches_left',0)<1:
        raise ProviderFailure('SERPAPI_FREE_PLAN_OR_CREDITS_UNVERIFIED')
    if time.monotonic()>=deadline:raise ProviderFailure('SERPAPI_DEADLINE')
    if central:
        try:
            central,scope=serp_context(store.root,account)
            reservation=central.reserve(scope,cache_key+':'+str(int(time.time()//1800)),{'requests_month':1,'requests_hour':1})
            if not reservation['execute']:raise Deferred('SERPAPI_ATTEMPT_UNCERTAIN_OR_CACHED_EXPIRED')
        except (Deferred,KeyError,ValueError):raise ProviderFailure('SERPAPI_SHARED_QUOTA_HOLD') from None
    gate=None if central else ProviderGate(store.root,'serpapi',credential,store.config['serpapi_daily_request_cap'])
    if gate:gate.reserve()
    cooldown=0
    try:
        data=request_json('GET','https://serpapi.com/search.json',api_key=credential,timeout=remaining(),session=session,
                          params={'engine':'google','q':query,'gl':'za','hl':'en','num':min(10,limit),'tbs':'qdr:h'+str(hours)})
        if data.get('error'):raise ProviderFailure('SERPAPI_SEARCH_FAILED')
        rows=[]
        for row in data.get('organic_results',[])[:limit]:
            try:
                item=normalize_item({'url':row['link'],'title':row['title'],'snippet':row.get('snippet',''),
                    'published_at':row.get('date'),'outlet':row.get('source',''),'rights_status':'LINK_ONLY'},'serpapi',query)
                rows.append(item)
            except (KeyError,ValueError):continue
        if central:central.complete(reservation['id']);central.cache(cache_key,rows)
        return rows
    except ProviderFailure as exc:
        if central and reservation:
            central.uncertain(reservation['id'])
            central.failure(scope,int(str(exc).rsplit('_',1)[-1]) if str(exc).rsplit('_',1)[-1].isdigit() else 500,getattr(exc,'cooldown',None))
        cooldown=getattr(exc,'cooldown',5);raise
    finally:
        if gate:gate.finish(cooldown)
