"""Local, attributed social evidence. Popularity never confirms a claim."""
import datetime as dt
import contextlib
import json
import sqlite3
import time
from zoneinfo import ZoneInfo
from newsroom.common import digest, file_sha, scoped, utc
from social_receipts import extract_post_id

STATES={'OFFICIAL_STATEMENT','FIRSTHAND_CLAIM','WITNESS_OR_BYSTANDER_ACCOUNT','PUBLIC_REACTION',
        'ALLEGATION','REPORTED_BY_PUBLISHER','UNVERIFIED_SOCIAL_CLAIM','MEDIA_ORIGIN_CANDIDATE','CORROBORATED_EVENT'}
TTL={'post':86400,'metrics':300,'availability':900}


def evidence(url,metadata=None):
    from sources.core import canonical_url
    if '://' in str(url):canonical_url(url)
    post_id=extract_post_id(url);m=metadata or {}
    state=m.get('claim_state','UNVERIFIED_SOCIAL_CLAIM')
    if state not in STATES:raise ValueError('SOCIAL_CLAIM_STATE_INVALID')
    if state=='OFFICIAL_STATEMENT' and m.get('official_provenance_verified') is not True:raise ValueError('OFFICIAL_PROVENANCE_REQUIRED')
    supports=m.get('independent_support',[])
    families={s.get('independent_family') for s in supports if s.get('credible') is True and s.get('verified') is True
              and s.get('evidence_ref') and s.get('independent_family') and s.get('source_kind')!='social_repost'}
    if state=='CORROBORATED_EVENT' and len(families)<2:raise ValueError('INDEPENDENT_CORROBORATION_REQUIRED')
    for related in m.get('lineage',[]):
        if related.get('relation') not in {'reply_to','quotes','reposts','earliest_observed','media_origin_candidate'} or not related.get('post_id'):
            raise ValueError('SOCIAL_LINEAGE_INVALID')
    for context_url in m.get('context_urls',[]):canonical_url(context_url)
    posted=m.get('posted_at');display=None
    if posted:
        value=dt.datetime.fromisoformat(posted.replace('Z','+00:00'))
        if value.tzinfo is None:raise ValueError('POST_TIMEZONE_REQUIRED')
        posted=value.astimezone(dt.timezone.utc).isoformat();display=value.astimezone(ZoneInfo('Africa/Johannesburg')).isoformat()
    method=m.get('capture_method','link_only')
    if method not in {'link_only','owner_supplied','authorized_api','permitted_capture','synthetic_fixture'}:raise ValueError('CAPTURE_METHOD_UNSUPPORTED')
    text=m.get('text')
    if text is not None and (not isinstance(text,str) or len(text)>25000):raise ValueError('EXACT_TEXT_INVALID')
    if method=='link_only':text=None
    if method=='synthetic_fixture' and m.get('fixture') is not True:raise ValueError('EXPLICIT_SYNTHETIC_LABEL_REQUIRED')
    availability=m.get('availability','unknown')
    if availability not in {'available','unknown','edited','deleted','unavailable'}:raise ValueError('POST_AVAILABILITY_INVALID')
    result={'schema_version':1,'post_id':post_id,'source_url':'https://x.com/i/status/'+post_id,
        'captured_at':m.get('captured_at') or utc(),'posted_at':posted,'posted_at_sast':display,
        'author':{'handle':m.get('handle'),'display_name':m.get('display_name'),'verified':m.get('verified') is True},
        'text':text,'context_truncated':m.get('context_truncated',True),'context_urls':m.get('context_urls',[]),
        'capture_method':method,'availability':availability,'claim_state':state,'claim_ids':m.get('claim_ids',[]),
        'independent_support':supports,'contradictions':m.get('contradictions',[]),'uncertainties':m.get('uncertainties',[]),
        'assets':m.get('assets',{}),'privacy':m.get('privacy',{'status':'NEEDS_REVIEW'}),
        'lineage':m.get('lineage',[]),'community_notes':m.get('community_notes','unknown'),
        'engagement_snapshot':{'observed_at':m.get('metrics_observed_at'),'values':m.get('metrics')},
        'fixture':m.get('fixture') is True,'limitations':'Evidence of attributed words; not proof those words are true. Earliest observed is not proven origin.',
        'correction_triggers':['edit','deletion','rights_revocation','contradictory_evidence','privacy_change']}
    if availability in {'deleted','unavailable'}:result['text']=None
    result['sha256']=digest(result);return result


class SocialStore:
    def __init__(self,root):
        self.root=root;self.path=scoped(root,'work/social_evidence/cache.db');self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.db() as c:c.executescript('''CREATE TABLE IF NOT EXISTS captures(id TEXT,hash TEXT PRIMARY KEY,body TEXT,at REAL);
          CREATE TABLE IF NOT EXISTS current(id TEXT PRIMARY KEY,hash TEXT,expires REAL);
          CREATE TABLE IF NOT EXISTS outputs(path TEXT PRIMARY KEY,post_id TEXT,source_hash TEXT,hash TEXT,status TEXT);
          CREATE TABLE IF NOT EXISTS quota(day TEXT PRIMARY KEY,used INTEGER,next_at REAL);''')
    @contextlib.contextmanager
    def db(self):
        c=sqlite3.connect(self.path)
        try:
            with c:yield c
        finally:c.close()
    def save(self,post,now=None):
        now=time.time() if now is None else now
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            c.execute('INSERT OR IGNORE INTO captures VALUES(?,?,?,?)',(post['post_id'],post['sha256'],json.dumps(post),now))
            c.execute('INSERT OR REPLACE INTO current VALUES(?,?,?)',(post['post_id'],post['sha256'],now+TTL['availability']))
            c.execute("UPDATE outputs SET status='STALE_WITHDRAWN' WHERE post_id=? AND source_hash!=?",(post['post_id'],post['sha256']))
        return post
    def get(self,post_id,now=None,kind='availability'):
        now=time.time() if now is None else now
        if kind not in TTL:raise ValueError('UNKNOWN_SOCIAL_CACHE_TYPE')
        with self.db() as c:
            row=c.execute('SELECT body,at,expires FROM captures JOIN current ON captures.hash=current.hash WHERE current.id=?',(post_id,)).fetchone()
        if not row:return None
        post=json.loads(row[0])
        if kind=='metrics':
            observed=post['engagement_snapshot']['observed_at']
            if not observed:return None
            when=dt.datetime.fromisoformat(observed.replace('Z','+00:00'))
            if when.tzinfo is None or not 0<=now-when.timestamp()<=TTL['metrics']:return None
            return post['engagement_snapshot']
        if now>(row[2] if kind=='availability' else row[1]+TTL[kind]):return None
        return post
    def register(self,post,path):
        path=scoped(self.root,path)
        with self.db() as c:
            current=c.execute('SELECT hash FROM current WHERE id=?',(post['post_id'],)).fetchone()
            if not current or current[0]!=post['sha256']:raise ValueError('CANNOT_REGISTER_WITHDRAWN_CAPTURE')
            c.execute('INSERT OR REPLACE INTO outputs VALUES(?,?,?,?,?)',(str(path),post['post_id'],post['sha256'],file_sha(path),'CURRENT'))
    def valid_output(self,path):
        path=scoped(self.root,path)
        with self.db() as c:
            row=c.execute('SELECT hash,status FROM outputs WHERE path=?',(str(path),)).fetchone()
        return bool(row and row[1]=='CURRENT' and path.is_file() and file_sha(path)==row[0])
    def fetch(self,url,*,enabled=False,entitlement=None,client=None,now=None):
        now=time.time() if now is None else now
        fallback=evidence(url)
        if not enabled:return fallback
        e=entitlement or {}
        if e.get('verified') is not True or e.get('endpoint_authorized') is not True or e.get('incremental_cost_usd')!=0 or e.get('daily_cap',0)<=0 or client is None:return fallback
        day=dt.datetime.fromtimestamp(now,dt.timezone.utc).date().isoformat()
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE');row=c.execute('SELECT used,next_at FROM quota WHERE day=?',(day,)).fetchone()
            if row and (row[0]>=e['daily_cap'] or row[1]>now):return fallback
            c.execute('INSERT OR REPLACE INTO quota VALUES(?,?,?)',(day,(row[0] if row else 0)+1,now+60))
        try:return self.save(evidence(url,client(url)),now)
        except Exception as exc:
            if getattr(exc,'status_code',getattr(exc,'code',None))==429:
                with self.db() as c:c.execute('UPDATE quota SET next_at=? WHERE day=?',(now+max(60,min(86400,getattr(exc,'retry_after',900))),day))
            return fallback


def link_claims(post,ledger):
    if any(cid not in ledger.get('claims',{}) for cid in post['claim_ids']):raise ValueError('UNKNOWN_LEDGER_CLAIM')
    return {'post_id':post['post_id'],'source_sha256':post['sha256'],'claim_ids':post['claim_ids'],
            'evidence_refs':[post['source_url']],'claim_state':post['claim_state'],'confirmation_inferred':False}


def ingest_leads(root,urls,flags,*,entitlement=None,client=None):
    """Known URLs enter existing research; snippets/reposts cannot confirm facts."""
    if not flags.get('ENABLE_X_SOCIAL_DISCOVERY'):return []
    from sources.core import normalize_item
    store=SocialStore(root);items=[]
    for url in list(dict.fromkeys(urls))[:20]:
        post=store.fetch(url,enabled=True,entitlement=entitlement,client=client)
        items.append(normalize_item({'url':post['source_url'],'source':'x','kind':'social',
            'title':'Unverified X lead: '+(post['text'][:160] if post['text'] else post['post_id']+' (link only)'),
            'snippet':post['limitations'],'published_at':post['posted_at'],
            'corroboration_family':'social:x','rights_status':'link_only','claims':[]}))
    return items
