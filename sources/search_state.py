"""Transactional router accounting in the existing shared quota SQLite file.

Reservations are charged before dispatch, never refunded on uncertain failures.
Unreadable/corrupt counters stop admission; no automatic database reset.
"""
import contextlib
import datetime as dt
import hashlib
import json
import pathlib
import sqlite3
import uuid
from shared_quota import Deferred
from newsroom.common import guard_write

def cache_key(provider,query):
    return hashlib.sha256(json.dumps([provider,query],sort_keys=True).encode()).hexdigest()

def count(value):
    if type(value) is not int or value<0:raise Deferred('ROUTER_COUNTER_UNREADABLE')
    return value

class RouterState:
    def __init__(self,root):
        self.path=guard_write(pathlib.Path(root)/'work/research/shared_quota.sqlite3')
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.db() as c:
            c.executescript('''
            CREATE TABLE IF NOT EXISTS story_router_cache(key TEXT PRIMARY KEY,expires REAL,payload TEXT);
            CREATE TABLE IF NOT EXISTS story_router_providers(provider TEXT PRIMARY KEY,failures INTEGER NOT NULL,
                open_until REAL NOT NULL,next_at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS story_router_flights(key TEXT PRIMARY KEY,until_at REAL NOT NULL,token TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS story_router_spend(id TEXT PRIMARY KEY,at REAL NOT NULL,month TEXT NOT NULL,
                day TEXT NOT NULL,story TEXT NOT NULL,reason TEXT NOT NULL,query_hash TEXT NOT NULL,state TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS story_router_counters(scope TEXT NOT NULL,bucket TEXT NOT NULL,
                used INTEGER NOT NULL,PRIMARY KEY(scope,bucket));
            CREATE TABLE IF NOT EXISTS story_editorial_scores(topic_id TEXT PRIMARY KEY,at REAL NOT NULL,payload TEXT NOT NULL);
            ''')

    @contextlib.contextmanager
    def db(self):
        c=None
        try:
            c=sqlite3.connect(self.path,timeout=2);c.row_factory=sqlite3.Row
            with c:yield c
        except (sqlite3.Error,ValueError,TypeError):
            raise Deferred('ROUTER_STATE_UNREADABLE') from None
        finally:
            if c:c.close()

    def cached(self,key,now):
        with self.db() as c:
            row=c.execute('SELECT payload FROM story_router_cache WHERE key=? AND expires>?',(key,now)).fetchone()
            return json.loads(row[0]) if row else None

    def cache(self,key,value,expires):
        with self.db() as c:c.execute('INSERT OR REPLACE INTO story_router_cache VALUES(?,?,?)',(key,expires,json.dumps(value)))

    def begin(self,provider,key,cfg,now,*,paid=None):
        """Claim a query and all three budget dimensions in one write transaction."""
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            if c.execute('SELECT 1 FROM story_router_cache WHERE key=? AND expires>?',(key,now)).fetchone():
                raise Deferred('ROUTER_CACHE_RACE_RETRY')
            flight=c.execute('SELECT until_at FROM story_router_flights WHERE key=?',(key,)).fetchone()
            if flight and flight[0]>now:raise Deferred('ROUTER_QUERY_IN_FLIGHT',flight[0])
            p=c.execute('SELECT * FROM story_router_providers WHERE provider=?',(provider,)).fetchone()
            if p:
                count(p['failures'])
                if p['open_until']>now:raise Deferred('ROUTER_CIRCUIT_OPEN',p['open_until'])
                if p['next_at']>now:raise Deferred('ROUTER_RATE_LIMITED',p['next_at'])
            token=uuid.uuid4().hex
            if paid:
                story,reason=paid
                date=dt.datetime.fromtimestamp(now,dt.timezone.utc).strftime('%Y-%m-%d')
                limits=[('month',date[:7],cfg['SERPAPI_MONTHLY_CAP']),('day',date,cfg['SERPAPI_DAILY_CAP']),
                        ('story',story,cfg['SERPAPI_PER_STORY_CAP'])]
                # Audit rows backstop deleted/malformed counters as well as restart recovery.
                for scope,bucket,cap in limits:
                    row=c.execute('SELECT used FROM story_router_counters WHERE scope=? AND bucket=?',(scope,bucket)).fetchone()
                    used=count(row[0]) if row else 0
                    column={'month':'month','day':'day','story':'story'}[scope]
                    actual=c.execute('SELECT COUNT(*) FROM story_router_spend WHERE '+column+'=?',(bucket,)).fetchone()[0]
                    if used!=actual:raise Deferred('ROUTER_COUNTER_AUDIT_MISMATCH')
                    if used+1>cap:raise Deferred('SERPAPI_'+scope.upper()+'_CAP')
                for scope,bucket,cap in limits:
                    c.execute('INSERT INTO story_router_counters VALUES(?,?,1) ON CONFLICT(scope,bucket) DO UPDATE SET used=used+1',(scope,bucket))
                c.execute('INSERT INTO story_router_spend VALUES(?,?,?,?,?,?,?,?)',
                    (token,now,date[:7],date,story,reason,key,'RESERVED'))
            interval=cfg['PROVIDER_INTERVAL_SECONDS'].get(provider,2)
            c.execute('INSERT INTO story_router_providers VALUES(?,0,0,?) ON CONFLICT(provider) DO UPDATE SET next_at=excluded.next_at',(provider,now+interval))
            c.execute('INSERT OR REPLACE INTO story_router_flights VALUES(?,?,?)',(key,now+cfg['SEARCH_TIMEOUT_SECONDS']+5,token))
            return token

    def finish(self,provider,key,token,cfg,now,result,success):
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT token FROM story_router_flights WHERE key=?',(key,)).fetchone()
            if not row or row[0]!=token:raise Deferred('ROUTER_FLIGHT_LOST')
            failures=0 if success else count(c.execute('SELECT failures FROM story_router_providers WHERE provider=?',(provider,)).fetchone()[0])+1
            until=now+cfg['CIRCUIT_COOLDOWN_SECONDS'] if failures>=cfg['CIRCUIT_FAILURES'] else 0
            c.execute('UPDATE story_router_providers SET failures=?,open_until=? WHERE provider=?',(failures,until,provider))
            ttl=cfg['CACHE_TTL_SECONDS'] if success else cfg['FAILURE_TTL_SECONDS']
            c.execute('INSERT OR REPLACE INTO story_router_cache VALUES(?,?,?)',(key,now+ttl,json.dumps(result)))
            c.execute('DELETE FROM story_router_flights WHERE key=? AND token=?',(key,token))
            c.execute('UPDATE story_router_spend SET state=? WHERE id=?',('COMPLETE' if success else 'UNCERTAIN',token))

    def save_score(self,topic,value,now):
        with self.db() as c:c.execute('INSERT OR REPLACE INTO story_editorial_scores VALUES(?,?,?)',(topic,now,json.dumps(value)))

    def report(self):
        with self.db() as c:
            return {'spend':[dict(r) for r in c.execute('SELECT * FROM story_router_spend ORDER BY at')],
                    'providers':[dict(r) for r in c.execute('SELECT * FROM story_router_providers')],
                    'counters':[dict(r) for r in c.execute('SELECT * FROM story_router_counters')]}
