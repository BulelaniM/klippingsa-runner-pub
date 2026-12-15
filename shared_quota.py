"""Durable multidimensional admission. Importing this module makes no requests.

Identities are operator supplied account/project IDs, never API-key hashes.
Uncertain requests keep their complete reservation until explicitly reconciled.
"""
from __future__ import annotations
import contextlib
import datetime as dt
import hashlib
import json
import math
import pathlib
import sqlite3
import time
from zoneinfo import ZoneInfo

PRIORITIES = ('CRITICAL_BREAKING', 'IN_PROGRESS_FINISH', 'WEEKLY_LONGFORM',
              'ROUTINE_DISCOVERY', 'OPTIONAL_ENRICHMENT', 'TESTING')
EVIDENCE = {'PROVIDER_VERIFIED', 'RESPONSE_HEADER', 'CONFIGURED_CONSERVATIVE', 'ESTIMATE', 'UNKNOWN'}


class Deferred(RuntimeError):
    def __init__(self, reason, retry_at=None):
        super().__init__(reason); self.retry_at = retry_at


def number(value):
    if isinstance(value, bool) or not math.isfinite(float(value)) or float(value) < 0:
        raise ValueError('INVALID_QUOTA_AMOUNT')
    return float(value)


def identity(provider, account, model='*', task='*'):
    if not provider or not account: raise ValueError('SHARED_ACCOUNT_ID_REQUIRED')
    return hashlib.sha256(json.dumps([provider, account, model, task]).encode()).hexdigest()


def day_window(now, timezone):
    instant = dt.datetime.fromtimestamp(now, dt.timezone.utc).astimezone(ZoneInfo(timezone))
    start = dt.datetime.combine(instant.date(), dt.time(), instant.tzinfo)
    end = dt.datetime.combine(instant.date()+dt.timedelta(days=1), dt.time(), instant.tzinfo)
    return start.timestamp(), end.timestamp()


class Ledger:
    def __init__(self, path):
        self.path = pathlib.Path(path); self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as c:
            c.executescript('''
            CREATE TABLE IF NOT EXISTS policies(scope TEXT PRIMARY KEY, body TEXT);
            CREATE TABLE IF NOT EXISTS attempts(id TEXT PRIMARY KEY, scope TEXT, fingerprint TEXT,
              at REAL, priority TEXT, usage TEXT, state TEXT, result TEXT, UNIQUE(scope,fingerprint));
            CREATE TABLE IF NOT EXISTS circuits(scope TEXT PRIMARY KEY, until_at REAL, disabled INTEGER, failures INTEGER);
            CREATE TABLE IF NOT EXISTS cache(key TEXT PRIMARY KEY, expires REAL, body TEXT);
            CREATE TABLE IF NOT EXISTS leases(name TEXT PRIMARY KEY, owner TEXT, until_at REAL, fence INTEGER);
            ''')

    @contextlib.contextmanager
    def db(self):
        c=sqlite3.connect(self.path, timeout=10); c.row_factory=sqlite3.Row
        try:
            with c: yield c
        finally: c.close()

    def configure(self, scope, policy):
        policy=json.loads(json.dumps(policy))
        if policy.get('evidence') not in EVIDENCE: raise ValueError('QUOTA_EVIDENCE_REQUIRED')
        for dimension, rule in policy.get('limits', {}).items():
            number(rule['cap']); number(rule.get('reserve', 0)); number(rule.get('baseline', 0))
            if rule.get('kind') not in {'rolling', 'day', 'period'}: raise ValueError('RESET_KIND_REQUIRED')
            if rule['kind']=='rolling' and number(rule['seconds'])<=0: raise ValueError('WINDOW_REQUIRED')
            if rule['kind']=='day': day_window(time.time(),rule['timezone'])
            if rule['kind']=='period' and not float(rule['start'])<float(rule['end']): raise ValueError('PERIOD_REQUIRED')
        with self.db() as c: c.execute('INSERT OR REPLACE INTO policies VALUES(?,?)',(scope,json.dumps(policy)))

    def _window(self, rule, now):
        if rule['kind']=='rolling': return now-float(rule['seconds']), now+float(rule['seconds'])
        if rule['kind']=='day': return day_window(now,rule['timezone'])
        if not float(rule['start'])<=now<float(rule['end']): raise Deferred('PROVIDER_PERIOD_REFRESH_REQUIRED')
        return float(rule['start']),float(rule['end'])

    def reserve(self, scope, fingerprint, usage, priority='ROUTINE_DISCOVERY', now=None):
        now=time.time() if now is None else now
        if priority not in PRIORITIES: raise ValueError('PRIORITY_INVALID')
        usage={k:number(v) for k,v in usage.items()}
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            old=c.execute('SELECT * FROM attempts WHERE scope=? AND fingerprint=?',(scope,fingerprint)).fetchone()
            if old: return {'execute':False, **dict(old)}
            row=c.execute('SELECT body FROM policies WHERE scope=?',(scope,)).fetchone()
            if not row: raise Deferred('LIMITS_UNKNOWN')
            p=json.loads(row[0])
            paid_approved=(p.get('paid_approved') is True and p.get('owner_allowance_verified') is True)
            if p.get('evidence') in {'UNKNOWN','ESTIMATE'} or (p.get('free_only') is not True and not paid_approved):
                raise Deferred('FREE_ENTITLEMENT_UNVERIFIED')
            if now>p.get('valid_until',0): raise Deferred('LIMIT_EVIDENCE_EXPIRED')
            circuit=c.execute('SELECT * FROM circuits WHERE scope=?',(scope,)).fetchone()
            if circuit and (circuit['disabled'] or circuit['until_at']>now):
                raise Deferred('CREDENTIALS_DISABLED' if circuit['disabled'] else 'PROVIDER_COOLDOWN',circuit['until_at'])
            for dim, amount in usage.items():
                rule=p.get('limits',{}).get(dim)
                if rule is None: raise Deferred('DIMENSION_UNVERIFIED:'+dim)
                start,end=self._window(rule,now)
                used=number(rule.get('baseline',0)) + sum(json.loads(r[0]).get(dim,0) for r in
                    c.execute('SELECT usage FROM attempts WHERE scope=? AND at>=? AND at<=?',(scope,start,now)))
                reserve=0 if priority in PRIORITIES[:2] else number(rule.get('reserve',0))
                if used+amount>number(rule['cap'])-reserve: raise Deferred('QUOTA_EXHAUSTED:'+dim,end)
                if rule.get('pace') and priority not in PRIORITIES[:3]:
                    days=max(1,math.ceil((end-now)/86400))
                    discretionary=max(0,rule['cap']-used-reserve)
                    day_start,_=day_window(now,'UTC')
                    today=sum(json.loads(r[0]).get(dim,0) for r in c.execute(
                        'SELECT usage FROM attempts WHERE scope=? AND at>=?',(scope,day_start)))
                    if today+amount>max(1,math.ceil(discretionary/days)):
                        raise Deferred('ADAPTIVE_PACING',day_start+86400)
            token=hashlib.sha256((scope+'\0'+fingerprint).encode()).hexdigest()
            c.execute('INSERT INTO attempts VALUES(?,?,?,?,?,?,?,?)',
                      (token,scope,fingerprint,now,priority,json.dumps(usage),'RESERVED',None))
            return {'execute':True,'id':token}

    def complete(self, attempt, actual=None, result=None):
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT usage,state FROM attempts WHERE id=?',(attempt,)).fetchone()
            if not row: raise ValueError('ATTEMPT_UNKNOWN')
            if row['state']=='COMPLETE': return
            reserved=json.loads(row['usage'])
            if actual is not None:
                if set(actual)!=set(reserved): raise ValueError('ACTUAL_DIMENSIONS_MISMATCH')
                reserved={k:number(v) for k,v in actual.items()}
            c.execute('UPDATE attempts SET usage=?,state=?,result=? WHERE id=?',
                      (json.dumps(reserved),'COMPLETE',json.dumps(result),attempt))

    def uncertain(self, attempt):
        with self.db() as c: c.execute("UPDATE attempts SET state='UNCERTAIN' WHERE id=? AND state='RESERVED'",(attempt,))

    def failure(self, scope, status, retry_after=None, now=None):
        now=time.time() if now is None else now
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT failures FROM circuits WHERE scope=?',(scope,)).fetchone()
            failures=(row[0] if row else 0)+1
            delay=min(3600,2**min(failures,10)*5)
            if retry_after is not None:
                try: delay=max(delay,number(retry_after))
                except ValueError:
                    from email.utils import parsedate_to_datetime
                    try: delay=max(delay,parsedate_to_datetime(str(retry_after)).timestamp()-now)
                    except (ValueError,TypeError): pass
            # Stable bounded jitter survives process restarts.
            delay+=int(hashlib.sha256((scope+str(failures)).encode()).hexdigest()[:4],16)%7
            c.execute('INSERT OR REPLACE INTO circuits VALUES(?,?,?,?)',
                      (scope,now+delay,int(status in {401,403}),failures))
            return now+delay

    def cached(self, key, now=None):
        with self.db() as c:
            r=c.execute('SELECT body FROM cache WHERE key=? AND expires>?',(key,time.time() if now is None else now)).fetchone()
            return json.loads(r[0]) if r else None

    def cache(self, key, value, ttl=1800, now=None):
        with self.db() as c: c.execute('INSERT OR REPLACE INTO cache VALUES(?,?,?)',
                                      (key,(time.time() if now is None else now)+ttl,json.dumps(value)))

    def lease(self, name, owner, seconds=300, now=None):
        now=time.time() if now is None else now
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            r=c.execute('SELECT * FROM leases WHERE name=?',(name,)).fetchone()
            if r and r['until_at']>now: return None
            fence=(r['fence'] if r else 0)+1
            c.execute('INSERT OR REPLACE INTO leases VALUES(?,?,?,?)',(name,owner,now+seconds,fence))
            return fence

    def release(self, name, owner, fence):
        with self.db() as c: c.execute('UPDATE leases SET until_at=0 WHERE name=? AND owner=? AND fence=?',(name,owner,fence))

    def report(self):
        with self.db() as c:
            return {'policies':[{ 'scope':r['scope'], **json.loads(r['body'])} for r in c.execute('SELECT * FROM policies')],
                    'attempts':[dict(r) for r in c.execute('SELECT scope,at,priority,usage,state FROM attempts')],
                    'circuits':[dict(r) for r in c.execute('SELECT * FROM circuits')]}


def serpapi_policy(account, now=None):
    now=time.time() if now is None else now
    if account.get('plan_name')!='Free Plan' or account.get('plan_monthly_price')!=0:
        raise Deferred('SERPAPI_FREE_PLAN_UNVERIFIED')
    cap=number(account['searches_per_month']); remaining=min(cap,number(account['plan_searches_left']))
    end=dt.datetime.fromisoformat(account['plan_renewal_date']).replace(tzinfo=dt.timezone.utc).timestamp()
    # Renewal API gives a date only: refresh before that date; never invent its time.
    if end<=now: raise Deferred('SERPAPI_RENEWAL_REFRESH_REQUIRED')
    return {'evidence':'PROVIDER_VERIFIED','origin':'https://serpapi.com/account.json','fetched_at':now,
            'free_only':True,'valid_until':min(end,now+3600),'limits':{
                'requests_month':{'kind':'period','start':0,'end':end,'cap':cap,'baseline':cap-remaining,
                                  'reserve':min(40,remaining),'pace':True},
                'requests_hour':{'kind':'rolling','seconds':3600,'cap':min(50,number(account['account_rate_limit_per_hour'])),
                                 'baseline':number(account.get('last_hour_searches',0))}}}
