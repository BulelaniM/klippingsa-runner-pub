# SA_BOT_OWNER_VISIBLE_AI_STUDIO_BILLING_ADMISSION_20261102
"""Shared quota integration for opt-in production provider calls.

Live policy updates never expose response bodies, API keys or account emails.
Unknown Groq audio/day caps and Gemini paid allowances remain closed.
"""
import hashlib
import json
import pathlib
import time
from shared_quota import Ledger, Deferred, identity, serpapi_policy


def manager(root):
    from newsroom.common import guard_write
    return Ledger(guard_write(pathlib.Path(root)/'work/research/shared_quota.sqlite3'))


def settings(root):
    path=pathlib.Path(root)/'config/quota_accounts.local.json'
    return json.loads(path.read_text()) if path.exists() else {}


def serp_context(root,account):
    ledger=manager(root);cfg=settings(root)
    account_id=cfg.get('serpapi_account','owner-serpapi-primary')
    # Renewal date partitions subscriptions; key rotation never adds capacity.
    scope=identity('serpapi',account_id,task=account['plan_renewal_date'])
    ledger.configure(scope,serpapi_policy(account))
    return ledger,scope


def groq_context(root,model):
    cfg=settings(root);account=cfg.get('groq_organization')
    policy=cfg.get('groq_models',{}).get(model)
    if not account or not policy: raise Deferred('GROQ_ORGANIZATION_MODEL_LIMITS_UNVERIFIED')
    required={'requests_minute','requests_day','tokens_minute','tokens_day'}
    if not required<=set(policy.get('limits',{})): raise Deferred('GROQ_COMBINED_LIMITS_REQUIRED')
    ledger=manager(root);scope=identity('groq',account,model)
    ledger.configure(scope,policy)
    return ledger,scope


def fingerprint(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=True).encode()).hexdigest()


def groq_usage(payload,max_output):
    # UTF-8 byte bound deliberately over-reserves tokenization uncertainty.
    tokens=len(str(payload).encode('utf-8'))+int(max_output)+256
    return {'requests_minute':1,'requests_day':1,'tokens_minute':tokens,'tokens_day':tokens}


class GeminiAdmission:
    """Optional outer admission around the preserved Gemini HTTP scheduler.

    Only independently confirmed free projects may enter. No financial allowance
    is borrowed from Runpod, and unknown grounded-search pricing stays closed.
    """
    def __init__(self,root,project,model,request_type,content):
        cfg=settings(root);p=cfg.get('gemini_projects',{}).get(project,{}).get(model)
        if not p or request_type in {'grounded_search','google_search'}:
            raise Deferred('GEMINI_FREE_PROJECT_MODEL_ENTITLEMENT_UNVERIFIED')
        if not {'requests_minute','requests_day','tokens_minute'}<=set(p.get('limits',{})):
            raise Deferred('GEMINI_COMBINED_LIMITS_UNVERIFIED')
        self.ledger=manager(root);self.scope=identity('gemini',project,model)
        self.ledger.configure(self.scope,p)
        self.finance=None
        # SA_GEMINI_PREHTTP_ADMISSION_DIAGNOSTICS_20261103
        # A repeated model request must not allocate another monetary reserve.
        # This is only a preflight check: reserve() below remains authoritative
        # across processes. Existing COMPLETE/UNCERTAIN reservations are untouched.
        self.usage={'requests_minute':1,'requests_day':1,'tokens_minute':len(content)+8192}
        _request_fingerprint=fingerprint([request_type,hashlib.sha256(content).hexdigest()])
        with self.ledger.db() as _preflight_db:
            _previous=_preflight_db.execute(
                'SELECT state FROM attempts WHERE scope=? AND fingerprint=?',
                (self.scope,_request_fingerprint)).fetchone()
        if _previous is not None:
            # SA_GEMINI_COMPLETE_REPLAY_ONCE_PER_UTC_DAY_20261103
            # Caller has already checked the exact-result cache.
            # Permit one newly metered replay for a COMPLETE response.
            # Never replay unresolved outcomes.
            _prior_state=_previous['state']
            if _prior_state!='COMPLETE':
                raise Deferred(
                    'GEMINI_PRIOR_ATTEMPT_UNRECONCILED:'
                    +str(_prior_state)
                )
            _replay_day=time.strftime('%Y%m%d',time.gmtime())
            _request_fingerprint += ':complete_replay:' + _replay_day
            with self.ledger.db() as _replay_db:
                _replay=_replay_db.execute(
                    'SELECT state FROM attempts WHERE scope=? AND fingerprint=?',
                    (self.scope,_request_fingerprint)
                ).fetchone()
            if _replay is not None:
                raise Deferred(
                    'GEMINI_COMPLETE_REPLAY_LIMIT:'
                    +str(_replay['state'])
                )
        if p.get('free_only') is not True:
            self.finance=GeminiFinance(root,project,model,content)
        # Ledger's transactional reserve still enforces idempotency and caps.
        self.attempt=self.ledger.reserve(self.scope,_request_fingerprint,self.usage)
        if not self.attempt['execute']:raise Deferred('GEMINI_ATTEMPT_REQUIRES_RECONCILIATION')

    def finish(self,response):
        if response.status_code==200:
            try:
                data=response.json();tokens=data['usageMetadata']['totalTokenCount']
                self.ledger.complete(self.attempt['id'],{**self.usage,'tokens_minute':tokens})
            except (ValueError,KeyError,TypeError):self.ledger.complete(self.attempt['id'])
            if self.finance:self.finance.finish(response)
        else:
            self.ledger.uncertain(self.attempt['id'])
            self.ledger.failure(self.scope,response.status_code,response.headers.get('retry-after'))
            if self.finance:self.finance.uncertain()

    def uncertain(self):
        self.ledger.uncertain(self.attempt['id'])
        if self.finance:self.finance.uncertain()


class GeminiFinance:
    """Separate one-time Gemini USD reservation, shared across its models.

    No top-up, upgrade or recurring allowance. Stale credit/price evidence
    prevents admission; an uncertain response retains its full money reserve.
    """
    def __init__(self,root,project,model,content):
        from decimal import Decimal,ROUND_CEILING
        cfg=settings(root);a=cfg.get('gemini_allowance',{})
        if a.get('owner_authorized') is not True or a.get('project')!=project:
            raise Deferred('GEMINI_SEPARATE_USD_ALLOWANCE_REQUIRED')
        if time.time()>a.get('valid_until',0):raise Deferred('GEMINI_CREDIT_READBACK_STALE')
        prices=a.get('model_prices',{}).get(model,{})
        if prices.get('verified') is not True or time.time()>prices.get('valid_until',0):
            raise Deferred('GEMINI_MODEL_PRICE_UNVERIFIED')
        try:
            body=json.loads(content);generation=body['generationConfig'];maximum=int(generation['maxOutputTokens'])
            if not 1<=maximum<=65536:raise ValueError('output cap')
            if body.get('cachedContent') or body.get('tools'):raise ValueError('additional price dimensions')
            if any(k in content.decode('utf-8') for k in ('"fileData"','"inlineData"','"file_data"','"inline_data"')):
                raise ValueError('unverified multimodal price dimensions')
        except (KeyError,TypeError,ValueError):raise Deferred('GEMINI_EXPLICIT_BOUNDED_TEXT_REQUEST_REQUIRED') from None
        self.input_bound=len(content)+256
        self.output_bound=maximum+int(prices.get('thinking_reserve_tokens',32768))
        self.input_price=Decimal(str(prices['input_per_million_usd']))
        self.output_price=Decimal(str(prices['output_per_million_usd']))
        self.reserve_usd=((Decimal(self.input_bound)*self.input_price+Decimal(self.output_bound)*self.output_price)/Decimal(1000000)).quantize(Decimal('.000001'),rounding=ROUND_CEILING)
        if self.reserve_usd>Decimal(str(a.get('per_request_ceiling_usd',0))):raise Deferred('GEMINI_REQUEST_COST_CEILING')
        # Operator-viewed AI Studio prepaid credit is distinct from an API readback.
        # Short lived, conservatively reserved, and never labelled provider-verified.
        attested=a.get('origin')=='OWNER_AI_STUDIO_UI_ATTESTED'
        if attested:
            proof=a.get('owner_ui_attestation') or {}
            if (proof.get('kind') not in {'owner_visible_screenshot','owner_visible_page_manual_entry'}
                or proof.get('billing_account_last6')!='333245'
                or float(proof.get('valid_until') or 0)<time.time()
                or not proof.get('owner_confirmed_project_link')):
                raise Deferred('GEMINI_OWNER_UI_ATTESTATION_EXPIRED_OR_UNBOUND')
        balance_field=('owner_attested_remaining_credit_usd' if attested
                       else 'verified_remaining_credit_usd')
        cap=min(Decimal(str(a['owner_cumulative_cap_usd'])),
                Decimal(str(a[balance_field]))-Decimal(str(a.get('pending_and_safety_reserve_usd',0))))
        if cap<=0:raise Deferred('GEMINI_CREDIT_BUFFER_EXHAUSTED')
        self.ledger=manager(root);self.scope=identity('gemini_finance',a['account_group'])
        self.ledger.configure(self.scope,{'evidence':('CONFIGURED_CONSERVATIVE' if attested else 'PROVIDER_VERIFIED'),'free_only':False,'paid_approved':True,
            'owner_allowance_verified':True,'origin':a['origin'],'valid_until':a['valid_until'],'limits':{
            'usd_lifetime':{'kind':'period','start':0,'end':a['credit_expires_at'],'cap':float(cap)},
            'usd_day':{'kind':'day','timezone':'America/Los_Angeles','cap':a.get('daily_ceiling_usd',0)}}})
        import uuid
        self.attempt=self.ledger.reserve(self.scope,uuid.uuid4().hex,
            {'usd_lifetime':float(self.reserve_usd),'usd_day':float(self.reserve_usd)},priority='IN_PROGRESS_FINISH')

    def finish(self,response):
        from decimal import Decimal,ROUND_CEILING
        try:
            usage=response.json()['usageMetadata']
            inputs=int(usage['promptTokenCount']);outputs=int(usage['candidatesTokenCount'])+int(usage.get('thoughtsTokenCount',0))
            cost=((Decimal(inputs)*self.input_price+Decimal(outputs)*self.output_price)/Decimal(1000000)).quantize(Decimal('.000001'),rounding=ROUND_CEILING)
            self.ledger.complete(self.attempt['id'],{'usd_lifetime':float(cost),'usd_day':float(cost)})
        except (KeyError,ValueError,TypeError):self.uncertain()

    def uncertain(self):self.ledger.uncertain(self.attempt['id'])


def gemini_admission(project,model,request_type,content):
    import os
    root=os.environ.get('SA_BOT_SHARED_QUOTA_ROOT')
    return GeminiAdmission(root,project,model,request_type,content) if root else None
