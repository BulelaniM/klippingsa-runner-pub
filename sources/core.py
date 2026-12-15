"""Free research contracts, durable ledgers and bounded source aggregation.

Providers run in killable child processes: deadline expiry closes every worker,
including a provider stuck in DNS or socket I/O. Legacy YouTube search is unchanged.
"""
from __future__ import annotations
import datetime as dt
import difflib
import hashlib
import ipaddress
import json
import math
import multiprocessing as mp
import pathlib
import re
import sqlite3
import time
import urllib.parse

UTC = dt.timezone.utc
DEFAULT_CONFIG = {
    'shared_quota_enabled': False,
    'use_multi_source': False, 'article_fetch_enabled': False,
    'social_metadata_enabled': False, 'asset_download_enabled': False,
    'wikimedia_enabled': False, 'max_image_entities': 12, 'workers': 4, 'source_timeout_s': 10,
    'retries': 2, 'cache_ttl_s': 1800, 'circuit_errors': 3,
    'circuit_ttl_s': 1800, 'max_items': 50, 'max_articles': 8,
    'image_limit': 8, 'max_image_bytes': 10000000, 'rights_checks': True,
    'sources': {'google_news': True, 'google_top': True, 'gdelt': False,
                'rss': False, 'trends': False, 'social': False,
                'youtube': False, 'instagram': False, 'x': False},
    'feeds': [], 'feed_pages': [], 'query': 'South Africa',
    'credible_news_domains': ['news24.com','iol.co.za','timeslive.co.za',
                              'dailymaverick.co.za','ewn.co.za','sabcnews.com'],
    'authoritative_primary_domains': ['gov.za'],
    'paid_request_budget': 0, 'gemini_request_budget': 0, 'x_daily_reads': 0,
    'youtube_search_daily_cap': 30, 'youtube_daily_units': 10000,
    'serpapi_daily_request_cap': 0,
    'delays': {'google_news': 1, 'google_top': 1, 'gdelt': 5,
               'rss': 2, 'trends': 2, 'social': 2},
    'heat_weights': {'diversity': .30, 'growth': .20, 'trends': .10,
                     'za': .20, 'recency': .20},
}
DEFAULT_CONFIG['sources']['serpapi']=False
DEFAULT_CONFIG['delays']['serpapi']=2

def utcnow():
    return dt.datetime.now(UTC).isoformat(timespec='seconds').replace('+00:00', 'Z')

def stamp(value):
    if value is None or value == '':
        return None
    try:
        from email.utils import parsedate_to_datetime
        try:
            parsed = dt.datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        except ValueError:
            parsed = parsedate_to_datetime(str(value))
        return parsed.replace(tzinfo=parsed.tzinfo or UTC).astimezone(UTC).isoformat(timespec='seconds').replace('+00:00', 'Z')
    except (ValueError, TypeError, OverflowError):
        return None

def epoch(value):
    value = stamp(value)
    return dt.datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp() if value else None

def canonical_url(url):
    p = urllib.parse.urlsplit(str(url).strip())
    if p.scheme.lower() not in {'http', 'https'} or not p.hostname or p.username or p.password:
        raise ValueError('public HTTP(S) URL required; credentials are forbidden')
    if any(c in str(url) for c in ('\r', '\n', '\x00')):
        raise ValueError('invalid URL control character')
    # Credentials and access tokens never enter persisted lead URLs.
    pairs = urllib.parse.parse_qsl(p.query, keep_blank_values=True)
    if any(re.search(r'(token|secret|password|api.?key|authorization|signature)', k, re.I) for k, _ in pairs):
        raise ValueError('URL containing credentials is forbidden')
    query = [(k, v) for k, v in pairs if not k.lower().startswith('utm_') and k.lower() not in {'fbclid','gclid','mc_cid','mc_eid'}]
    host = p.hostname.lower().encode('idna').decode('ascii')
    if ':' in host:
        host = '[' + host + ']'
    port = p.port
    netloc = host + (f':{port}' if port and (p.scheme.lower(), port) not in {('https',443),('http',80)} else '')
    return urllib.parse.urlunsplit((p.scheme.lower(), netloc, p.path or '/', urllib.parse.urlencode(sorted(query)), ''))

def normalize_item(item, source=None, query=''):
    url = canonical_url(item.get('canonical_url') or item['url'])
    kind = item.get('kind', 'news')
    if kind not in {'news','social','video','trend'}:
        raise ValueError('invalid Item.kind')
    title = str(item.get('title') or '').strip()[:500]
    if not title:
        raise ValueError('Item title required')
    row = {k: str(item.get(k) or '')[:2000] for k in ('snippet','author','outlet')}
    row.update(source=source or str(item.get('source') or 'unknown'), kind=kind,
               url=url, canonical_url=url, title=title,
               published_at=stamp(item.get('published_at')), fetched_at=stamp(item.get('fetched_at')) or utcnow(),
               engagement=item.get('engagement') if isinstance(item.get('engagement'), dict) else {},
               query=str(query or item.get('query') or ''))
    for k in ('corroboration_family','entities','primary_source','primary_scope','named_accuser',
              'right_of_reply','independent_family','wire_service','syndication',
              'attributed_to','contradictions','risk_flags','claims','quotes','rights_status',
              'clip_identifiers','transcript_phrase','earliest_news_date','new_development','camera_context_proof','media_assets','duration'):
        if k in item:
            row[k] = item[k]
    return row

def title_tokens(item):
    return set(re.findall(r'\b[\w]+\b', item['title'].lower())) - {'the','a','an','to','of','in','on','and','for','says','said'}

def same_story(a, b, threshold=.90):
    from .story_identity import same_event
    if not same_event(a,b):return False
    if a['canonical_url'] == b['canonical_url']:
        return True
    ea, eb = epoch(a.get('published_at')), epoch(b.get('published_at'))
    if not ea or not eb or abs(ea-eb) > 36*3600:
        return False
    ta, tb = title_tokens(a), title_tokens(b)
    # Different numbers, named entities or topic anchors must not collapse.
    na, nb = set(re.findall(r'\d+',a['title'])), set(re.findall(r'\d+',b['title']))
    def entity_keys(row):
        return {str(x.get('entity_id') or x.get('name') or '') if isinstance(x,dict) else str(x)
                for x in row.get('entities') or []}
    entities_a, entities_b = entity_keys(a), entity_keys(b)
    if na != nb or (entities_a and entities_b and entities_a != entities_b):
        return False
    if len(ta & tb) < 3 or len(ta & tb)/max(1,len(ta | tb)) < .75:
        return False
    return difflib.SequenceMatcher(None,a['title'].lower(),b['title'].lower()).ratio() >= threshold

def family(item):
    for key in ('corroboration_family','independent_family','wire_service'):
        if item.get(key):
            return str(item[key]).lower()
    text = (item.get('snippet','') + ' ' + item.get('author','')).lower()
    for wire in ('reuters','associated press','afp','african news agency'):
        if re.search(r'\b' + re.escape(wire) + r'\b', text):
            return 'wire:' + wire
    return urllib.parse.urlsplit(item['canonical_url']).hostname.removeprefix('www.')

def load_config(root, overrides=None):
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    path = pathlib.Path(root) / 'config' / 'search.json'
    values = json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else {}
    if not isinstance(values,dict) or (overrides is not None and not isinstance(overrides,dict)):
        raise ValueError('search config must be an object')
    if overrides:
        values.update(overrides)
    unknown = set(values)-set(cfg)
    if unknown:
        raise ValueError('unknown search config keys: ' + ', '.join(sorted(unknown)))
    for k,v in values.items():
        if isinstance(cfg[k],dict):
            if not isinstance(v,dict) or set(v)-set(cfg[k]):
                raise ValueError('invalid search config map: '+k)
            cfg[k].update(v)
        else:
            cfg[k]=v
    for k in ('shared_quota_enabled','use_multi_source','article_fetch_enabled','social_metadata_enabled','asset_download_enabled','wikimedia_enabled','rights_checks'):
        if type(cfg[k]) is not bool:
            raise ValueError('boolean required: '+k)
    if not all(type(v) is bool for v in cfg['sources'].values()):
        raise ValueError('source flags must be booleans')
    for k in ('workers','source_timeout_s','retries','cache_ttl_s','circuit_errors','circuit_ttl_s','max_items','max_articles','image_limit','max_image_entities','max_image_bytes','paid_request_budget','gemini_request_budget','x_daily_reads','youtube_search_daily_cap','youtube_daily_units','serpapi_daily_request_cap'):
        if type(cfg[k]) is not int or cfg[k] < 0:
            raise ValueError('nonnegative integer required: '+k)
    if cfg['serpapi_daily_request_cap']>20:raise ValueError('SerpApi daily cap exceeded')
    if not 1 <= cfg['workers'] <= 8 or not 1 <= cfg['source_timeout_s'] <= 10 or cfg['retries'] > 2:
        raise ValueError('worker, timeout or retry cap exceeded')
    if cfg['paid_request_budget'] or cfg['gemini_request_budget'] or cfg['x_daily_reads'] or cfg['sources']['x'] or cfg['sources']['instagram']:
        raise ValueError('unverified/billable providers require separate reviewed implementation; budgets remain zero')
    if (not cfg['rights_checks'] or not 1 <= cfg['max_articles'] <= 8 or cfg['youtube_search_daily_cap'] > 30
            or not 1 <= cfg['max_image_bytes'] <= 10_000_000 or not 1 <= cfg['max_items'] <= 100
            or not 1 <= cfg['image_limit'] <= 30 or not 1 <= cfg['max_image_entities'] <= 30):
        raise ValueError('safety cap exceeded')
    if not isinstance(cfg['feeds'],list) or not isinstance(cfg['feed_pages'],list):
        raise ValueError('feeds/feed_pages must be lists')
    for url in cfg['feeds'] + cfg['feed_pages']:
        canonical_url(url)
    for key in ('credible_news_domains','authoritative_primary_domains'):
        if not isinstance(cfg[key],list):
            raise ValueError('domain allowlist must be a list: '+key)
        for domain in cfg[key]:
            if (not isinstance(domain,str) or len(domain)>253
                    or not re.fullmatch(r'(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?',domain)
                    or domain.lower().endswith(('.localhost','.local','.internal'))):
                raise ValueError('plain public DNS domain required: '+key)
            try:
                ipaddress.ip_address(domain)
            except ValueError:
                pass
            else:
                raise ValueError('DNS domain required, not IP literal: '+key)
        cfg[key]=sorted(set(domain.lower() for domain in cfg[key]))
    if any(type(v) not in (float,int) or not math.isfinite(v) or v < 0 for v in cfg['delays'].values()) or cfg['delays']['gdelt'] < 5:
        raise ValueError('invalid pacing; GDELT minimum is 5 seconds')
    if any(type(v) not in (float,int) or not math.isfinite(v) or v < 0 for v in cfg['heat_weights'].values()) or sum(cfg['heat_weights'].values()) <= 0:
        raise ValueError('invalid heat weights')
    return cfg

class _ClosingConnection(sqlite3.Connection):
    def __exit__(self,*args):
        try:
            return super().__exit__(*args)
        finally:
            self.close()

class ResearchStore:
    def __init__(self, root, config=None):
        self.root=pathlib.Path(root)
        self.config=load_config(self.root,config)
        self.db=self.root/'work'/'research'/'research.sqlite3'
        self.db.parent.mkdir(parents=True,exist_ok=True)
        with self.connect() as c:
            c.executescript('''
            CREATE TABLE IF NOT EXISTS cache(key TEXT PRIMARY KEY, expires REAL, payload TEXT);
            CREATE TABLE IF NOT EXISTS providers(source TEXT PRIMARY KEY, errors INTEGER DEFAULT 0, open_until REAL DEFAULT 0, next_at REAL DEFAULT 0, status TEXT);
            CREATE TABLE IF NOT EXISTS budgets(scope TEXT, day TEXT, operation TEXT, used INTEGER, PRIMARY KEY(scope,day,operation));
            CREATE TABLE IF NOT EXISTS operation_ledger(id INTEGER PRIMARY KEY, at TEXT, operation TEXT, scope TEXT, detail TEXT);
            CREATE TABLE IF NOT EXISTS topics(topic_id TEXT PRIMARY KEY, title TEXT, heat REAL, updated_at TEXT, reasons_json TEXT);
            CREATE TABLE IF NOT EXISTS topic_items(topic_id TEXT, canonical_url TEXT, item_json TEXT, PRIMARY KEY(topic_id,canonical_url));
            CREATE TABLE IF NOT EXISTS heat_history(topic_id TEXT, bucket INTEGER, score REAL, snapshot_json TEXT, PRIMARY KEY(topic_id,bucket));
            CREATE TABLE IF NOT EXISTS covered_topics(topic_id TEXT PRIMARY KEY, uploaded_at TEXT, source_families_json TEXT, claims_json TEXT);
            CREATE TABLE IF NOT EXISTS hashtags(hashtag TEXT PRIMARY KEY, last_at REAL);
            ''')

    def connect(self,timeout=5):
        c=sqlite3.connect(self.db,timeout=max(0,float(timeout)),factory=_ClosingConnection)
        c.row_factory=sqlite3.Row
        return c

    def cache_get(self,key,*,timeout=5):
        with self.connect(timeout) as c:
            row=c.execute('SELECT payload FROM cache WHERE key=? AND expires>?',(key,time.time())).fetchone()
        return json.loads(row[0]) if row else None

    def cache_put(self,key,payload,ttl=None,*,timeout=5):
        with self.connect(timeout) as c:
            c.execute('INSERT OR REPLACE INTO cache VALUES(?,?,?)',(key,time.time()+(ttl or self.config['cache_ttl_s']),json.dumps(payload)))

    def consume(self,scope,operation,cap,amount=1,day=None):
        if amount <= 0:
            raise ValueError('positive budget amount required')
        day=day or utcnow()[:10]
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT used FROM budgets WHERE scope=? AND day=? AND operation=?',(scope,day,operation)).fetchone()
            used=row[0] if row else 0
            if used+amount>cap:
                return False
            c.execute('INSERT OR REPLACE INTO budgets VALUES(?,?,?,?)',(scope,day,operation,used+amount))
            c.execute('INSERT INTO operation_ledger(at,operation,scope,detail) VALUES(?,?,?,?)',(utcnow(),operation,scope,json.dumps({'amount':amount,'used':used+amount})))
            return True

    def reserve_source(self,source,deadline,*,wait=True,timeout=5):
        now=time.time()
        with self.connect(timeout) as c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT * FROM providers WHERE source=?',(source,)).fetchone()
            if row and row['open_until']>now:
                return 'circuit_open'
            next_at=max(now,row['next_at'] if row else now)
            if next_at-now >= deadline-time.monotonic():
                return 'rate_limited'
            if not wait and next_at>now:
                return 'rate_limited'
            delay=self.config['delays'].get(source,2)
            c.execute('INSERT INTO providers(source,next_at) VALUES(?,?) ON CONFLICT(source) DO UPDATE SET next_at=excluded.next_at',(source,next_at+delay))
        if next_at>now:
            time.sleep(next_at-now)
        return None

    def provider_result(self,source,status,*,timeout=5):
        with self.connect(timeout) as c:
            c.execute('INSERT OR IGNORE INTO providers(source) VALUES(?)',(source,))
            if status=='error':
                row=c.execute('SELECT errors FROM providers WHERE source=?',(source,)).fetchone()
                errors=row[0]+1
                until=time.time()+self.config['circuit_ttl_s'] if errors>=self.config['circuit_errors'] else 0
                c.execute('UPDATE providers SET errors=?,open_until=?,status=? WHERE source=?',(errors,until,status,source))
            elif status in {'ok','empty'}:
                c.execute('UPDATE providers SET errors=0,open_until=0,status=? WHERE source=?',(status,source))

    def items_for_topic(self,topic_id):
        with self.connect() as c:
            return [json.loads(r[0]) for r in c.execute('SELECT item_json FROM topic_items WHERE topic_id=? ORDER BY canonical_url',(topic_id,))]

    def topic(self,topic_id):
        with self.connect() as c:
            row=c.execute('SELECT * FROM topics WHERE topic_id=?',(topic_id,)).fetchone()
            return dict(row) if row else None

    def top_topics(self,n=10):
        with self.connect() as c:
            return [dict(r) for r in c.execute('SELECT * FROM topics ORDER BY heat DESC,topic_id LIMIT ?',(n,))]

    def allow_hashtag(self,hashtag,now=None):
        now=now or time.time()
        hashtag=str(hashtag).lower().strip().removeprefix('#')
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            c.execute('DELETE FROM hashtags WHERE last_at<?',(now-7*86400,))
            exists=c.execute('SELECT 1 FROM hashtags WHERE hashtag=?',(hashtag,)).fetchone()
            if not exists and c.execute('SELECT COUNT(*) FROM hashtags').fetchone()[0]>=30:
                return False
            c.execute('INSERT OR REPLACE INTO hashtags VALUES(?,?)',(hashtag,now))
            return True

def _provider_worker(conn,source,query,hours,limit,root,config,deadline,fixture):
    try:
        if fixture is not None:
            time.sleep(fixture.get('delay',0))
            if fixture.get('error'):
                raise RuntimeError('fixture provider failure')
            rows=fixture.get('items',[])
        else:
            from .adapters import fetch_source
            rows=fetch_source(source,query,hours,limit,ResearchStore(root,config),deadline)
        conn.send({'items':rows,'status':'ok' if rows else 'empty'})
    except Exception as e:
        # Exception messages may include URLs/auth. Log type only, never provider secrets.
        conn.send({'items':[],'status':'error','error_type':type(e).__name__})
    finally:
        conn.close()


def _stop_provider_process(process):
    """Verify termination in every path before a provider leaves the active set."""
    if process.is_alive():
        process.terminate()
    process.join(timeout=.05)
    if process.is_alive():
        process.kill()
        process.join(timeout=.2)
    if process.is_alive():
        # Never return success with a known running caller. This exceptional OS
        # failure is distinct from an ordinary provider timeout.
        raise RuntimeError('RESEARCH_WORKER_TERMINATION_UNPROVEN')

class ResearchEngine:
    def __init__(self,store,fixtures=None):
        self.store=store
        self.fixtures=fixtures

    def search_all(self,query,hours=48,limit=20,deadline_s=15,*,research_mode='recent'):
        if (not isinstance(query,str) or not query.strip()
                or type(hours) is not int or not 1<=hours<=(24*365*250 if research_mode=='historical_deep_dive' else 24*30)
                or research_mode not in ('recent','historical_deep_dive')
                or (research_mode=='historical_deep_dive' and hours<=24*30)
                or type(limit) is not int or not 1<=limit<=self.store.config['max_items']
                or type(deadline_s) not in (float,int) or not math.isfinite(deadline_s) or not 0<deadline_s<=60):
            raise ValueError('invalid query, hours, limit or deadline')
        started=time.monotonic()
        deadline=started+deadline_s
        providers=list(self.fixtures) if self.fixtures is not None else [s for s,on in self.store.config['sources'].items() if on]
        statuses={s:{'status':'disabled','reason_code':'config_disabled'} for s,on in self.store.config['sources'].items() if not on}
        pending=[]
        items=[]
        def db_timeout():
            return min(.02,max(0,deadline-time.monotonic()))
        def persist_provider(source,status):
            try:
                self.store.provider_result(source,status,timeout=db_timeout())
            except sqlite3.Error:
                statuses[source]['persistence']='database_busy'
        for source in providers:
            intake=self.store.root/'inputs'/'social_urls.txt'
            intake_hash=hashlib.sha256(intake.read_bytes()).hexdigest() if source=='social' and intake.is_file() else None
            # V8.13: separate historical cache identity without changing the legacy recent key.
            cache_identity=[source,query,hours,limit,self.store.config['feeds'],
                self.store.config['feed_pages'],intake_hash]
            if research_mode=='historical_deep_dive':cache_identity.append('historical_deep_dive')
            key=hashlib.sha256(json.dumps(cache_identity,sort_keys=True).encode()).hexdigest()
            try:
                cached=self.store.cache_get(key,timeout=db_timeout())
            except sqlite3.Error:
                statuses[source]={'status':'database_busy','count':0,'reason_code':'cache_or_ledger_busy'}
                continue
            if cached is not None:
                fresh=([row for row in cached if not epoch(row.get('published_at')) or epoch(row['published_at'])<=time.time()+300]
                       if research_mode=='historical_deep_dive' else
                       [row for row in cached if not epoch(row.get('published_at'))
                       or time.time()-hours*3600<=epoch(row['published_at'])<=time.time()+300])
                items.extend(fresh)
                statuses[source]={'status':'ok' if fresh else 'empty','cache':True,'latency_s':0,'count':len(fresh)}
                continue
            pending.append((source,key))
        active=[]
        context=mp.get_context('spawn')
        try:
            while (pending or active) and time.monotonic()<deadline:
                while pending and len(active)<self.store.config['workers'] and time.monotonic()<deadline:
                    source,key=pending.pop(0)
                    # Never hold up already running/finished providers while this
                    # source's polite interval elapses in the parent dispatch loop.
                    try:
                        reason=self.store.reserve_source(source,deadline,wait=False,timeout=db_timeout())
                    except sqlite3.Error:
                        statuses[source]={'status':'database_busy','count':0,'reason_code':'cache_or_ledger_busy'}
                        continue
                    if reason:
                        statuses[source]={'status':reason,'count':0,'reason_code':reason}
                        continue
                    recv,send=context.Pipe(duplex=False)
                    process=context.Process(target=_provider_worker,args=(send,source,query,hours,limit,str(self.store.root),self.store.config,deadline,(self.fixtures or {}).get(source)),daemon=True)
                    try:
                        process.start()
                    except Exception as exc:
                        recv.close()
                        send.close()
                        if process.pid is not None:
                            _stop_provider_process(process)
                        statuses[source]={'status':'error','count':0,'reason_code':'worker_start_'+type(exc).__name__}
                        persist_provider(source,'error')
                        continue
                    send.close()
                    active.append((source,key,process,recv,time.monotonic()))
                for task in list(active):
                    source,key,process,recv,at=task
                    if recv.poll():
                        try:
                            result=recv.recv()
                        except EOFError:
                            result={'status':'error','items':[],'error_type':'WorkerExited'}
                        rows=[]
                        rejected=0
                        for raw in result['items'][:self.store.config['max_items']]:
                            try:
                                row=normalize_item(raw,source,query)
                                published=epoch(row['published_at'])
                                if published and ((research_mode=='recent' and not time.time()-hours*3600<=published<=time.time()+300)
                                        or (research_mode=='historical_deep_dive' and published>time.time()+300)):
                                    continue
                                rows.append(row)
                            except (ValueError,TypeError,KeyError):
                                rejected+=1
                        items.extend(rows)
                        status=result['status']
                        statuses[source]={'status':status,'cache':False,'latency_s':round(time.monotonic()-at,3),'count':len(rows),'rejected':rejected, 'reason_code': result.get('error_type',status)}
                        persist_provider(source,status)
                        if status in {'ok','empty'}:
                            try:
                                self.store.cache_put(key,rows,timeout=db_timeout())
                            except sqlite3.Error:
                                statuses[source]['persistence']='database_busy'
                        _stop_provider_process(process)
                        recv.close()
                        active.remove(task)
                    elif time.monotonic()-at>=self.store.config['source_timeout_s'] or not process.is_alive():
                        _stop_provider_process(process)
                        recv.close()
                        statuses[source]={'status':'error','count':0,'reason_code':'source_timeout','latency_s':round(time.monotonic()-at,3)}
                        persist_provider(source,'error')
                        active.remove(task)
                if active:
                    time.sleep(min(.01,max(0,deadline-time.monotonic())))
        finally:
            # Kill first, then join. Never leave background callers after returning.
            for source,key,process,recv,at in active:
                if process.is_alive():
                    process.terminate()
                recv.close()
                statuses[source]={'status':'error','count':0,'reason_code':'global_deadline','latency_s':round(time.monotonic()-at,3)}
                persist_provider(source,'error')
            for task in active:
                _stop_provider_process(task[2])
            for source,key in pending:
                statuses[source]={'status':'deadline','count':0,'reason_code':'not_started'}
        unique=[]
        for item in sorted(items,key=lambda r:r['published_at'] or '',reverse=True):
            duplicate=next((x for x in unique if same_story(x,item)),None)
            if duplicate:
                # Retain every URL as evidence, while tagging syndicated headlines as
                # one family. Canonical duplicates are removed, distinct outlets remain.
                if duplicate['canonical_url']==item['canonical_url']:
                    continue
                item['corroboration_family']=duplicate.get('corroboration_family') or 'syndicated:'+hashlib.sha256(duplicate['title'].lower().encode()).hexdigest()[:16]
                duplicate['corroboration_family']=item['corroboration_family']
            unique.append(item)
        result={'items':unique[:limit],'providers':statuses,'query':query,'fetched_at':utcnow(),
                'elapsed_s':round(time.monotonic()-started,3),'counts':{'received':len(items),'unique':len(unique),'returned':min(limit,len(unique))}}
        log_path=self.store.root/'logs'/'search_log.jsonl'
        log_path.parent.mkdir(parents=True,exist_ok=True)
        # Do not log raw query, body, credential-bearing URLs or provider error text.
        with log_path.open('a',encoding='utf-8') as stream:
            stream.write(json.dumps({k:v for k,v in result.items() if k not in {'items','query'}})+'\n')
        return result

def search_all(query,hours=48,limit=20,deadline_s=15,root=None,*,research_mode='recent'):
    return ResearchEngine(ResearchStore(root or pathlib.Path(__file__).resolve().parents[1])).search_all(query,hours,limit,deadline_s,research_mode=research_mode)

def scan(store,items,now=None):
    now=now or time.time()
    from .story_config import load as story_configuration
    story_cfg=story_configuration(store.root)
    normalized=[normalize_item(i) for i in items]
    groups=[]
    # Repeated scans reuse existing topics but time/entity checks prohibit broad merges.
    with store.connect() as c:
        existing=[(r['topic_id'],store.items_for_topic(r['topic_id'])) for r in c.execute('SELECT topic_id FROM topics')]
    for item in normalized:
        found=next((g for g in groups if any(same_story(item,x,.80) for x in g[1])),None)
        if found:
            found[1].append(item)
        else:
            prior=next((topic_id for topic_id,rows in existing if any(same_story(item,x,.80) for x in rows)),None)
            topic_id=prior or hashlib.sha256((item['canonical_url']+'|'+(item['published_at'] or '')).encode()).hexdigest()[:20]
            groups.append((topic_id,[item]))
    out=[]
    for topic_id,new_items in groups:
        combined={x['canonical_url']:x for x in store.items_for_topic(topic_id)}
        combined.update({x['canonical_url']:x for x in new_items})
        rows=list(combined.values())
        recent=[x for x in rows if epoch(x['published_at']) and now-6*3600<=epoch(x['published_at'])<=now+300]
        previous=[x for x in rows if epoch(x['published_at']) and now-12*3600<=epoch(x['published_at'])<now-6*3600]
        sources=set(family(x) for x in recent)
        old=set(family(x) for x in previous)
        parts={'diversity':min(1,len(sources)/5), 'growth':max(0,min(1,(len(sources)-len(old))/max(1,len(old),3))),
               'trends':min(1,sum(x['kind']=='trend' for x in recent)/3),
               'za':min(1,sum(bool(re.search(r'\b(south africa|south african|za|mzansi|joburg|johannesburg|cape town|durban|pretoria|gauteng)\b',x['title']+' '+x['snippet'],re.I)) for x in rows)/max(1,len(rows))),
               'recency':max([max(0,1-(now-epoch(x['published_at']))/(24*3600)) for x in rows if epoch(x['published_at']) and epoch(x['published_at'])<=now+300] or [0])}
        weights=store.config['heat_weights']
        score=round(max(0,min(100,100*sum(parts[k]*weights[k] for k in weights)/sum(weights.values()))),2)
        claims=sorted(set(x['title'].lower() for x in rows))
        families=set(family(x) for x in rows)
        skip=False
        with store.connect() as c:
            covered=c.execute('SELECT * FROM covered_topics WHERE topic_id=?',(topic_id,)).fetchone()
            if covered:
                new_families=families-set(json.loads(covered['source_families_json']))
                new_claims=set(claims)-set(json.loads(covered['claims_json']))
                skip=not (len(new_families)>=2 and bool(new_claims))
            reasons={'components':parts,'independent_recent_families':len(sources),'previous_families':len(old),'first_scan':not bool(store.topic(topic_id)), 'covered_skip':skip}
            title=rows[0]['title']
            c.execute('INSERT OR REPLACE INTO topics VALUES(?,?,?,?,?)',(topic_id,title,score,utcnow(),json.dumps(reasons)))
            for x in rows:
                c.execute('INSERT OR REPLACE INTO topic_items VALUES(?,?,?)',(topic_id,x['canonical_url'],json.dumps(x)))
            c.execute('INSERT OR REPLACE INTO heat_history VALUES(?,?,?,?)',(topic_id,int(now//3600),score,json.dumps(reasons)))
            c.execute('INSERT INTO operation_ledger(at,operation,scope,detail) VALUES(?,?,?,?)',(utcnow(),'scan',topic_id,json.dumps({'items':len(rows),'covered_skip':skip})))
        candidate={'topic_id':topic_id,'title':title,'heat':score,'skip_covered':skip,'reasons':reasons}
        if story_cfg['ENABLE_STORY_LED_RESEARCH']:
            from .editorial_value import editorial_value_score
            from .search_state import RouterState
            candidate['editorial_value_score']=editorial_value_score(rows,now)
            RouterState(store.root).save_score(topic_id,candidate['editorial_value_score'],now)
        out.append(candidate)
    return sorted(out,key=lambda x:-x['heat'])

def mark_covered(store,topic_id):
    rows=store.items_for_topic(topic_id)
    with store.connect() as c:
        c.execute('INSERT OR REPLACE INTO covered_topics VALUES(?,?,?,?)',(topic_id,utcnow(),json.dumps(sorted(set(family(x) for x in rows))),json.dumps(sorted(set(x['title'].lower() for x in rows)))))

def add_url(store,url):
    from .http_safe import validate_public_url
    canonical=canonical_url(url)
    validate_public_url(canonical)
    path=store.root/'inputs'/'social_urls.txt'
    path.parent.mkdir(parents=True,exist_ok=True)
    old=path.read_text(encoding='utf-8').splitlines() if path.exists() else []
    if canonical not in old:
        with path.open('a',encoding='utf-8') as stream:
            stream.write(canonical+'\n')
    return {'url':canonical,'added':canonical not in old,'metadata_fetched':False,'verification':'lead_only'}
