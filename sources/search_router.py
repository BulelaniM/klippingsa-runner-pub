# SA_NATIVE_RESEARCH_RETRY_FIX_20261102
"""Opt-in free-first research routing. Results are leads, never verified claims.

SearchRouter(root).search(query, purpose, stage) -> normalized item list.
For Stage D, purpose is an explicit context object (see module CLI --help).
No LLMs, scraped search HTML, downloads, OAuth changes or production dispatch.
"""
import argparse
import base64
import datetime as dt
import json
import pathlib
import re
import subprocess
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET
from shared_quota import Deferred
from .core import normalize_item,load_config,canonical_url
from .adapters import parse_feed,parse_gdelt
from .story_config import load
from .search_state import RouterState,cache_key

ORDER=('official','publisher_sitemap','google_news','gdelt','youtube','social','serpapi')
OFFICIAL={'gov.za','sars.gov.za','treasury.gov.za','saps.gov.za','npa.gov.za',
          'statssa.gov.za','siu.org.za','agsa.co.za','agsareports.co.za','parliament.gov.za','judiciary.org.za','saflii.org'}

def official(url):
    host=(urllib.parse.urlsplit(url).hostname or '').lower()
    return any(host==domain or host.endswith('.'+domain) for domain in OFFICIAL)

def sanitized_failure_kind(exc):
    """Stable, non-secret provider failure category for in-memory diagnostics.

    Never place exception messages, addresses, credentials, or query text in
    provider reports. A later cached failure cannot reveal its previous cause.
    """
    if isinstance(exc, (TimeoutError, subprocess.TimeoutExpired)) or 'failed_28' in str(exc).lower():
        return 'TIMEOUT'
    if isinstance(exc, json.JSONDecodeError):
        return 'JSON_PARSE_ERROR'
    if isinstance(exc, ET.ParseError):
        return 'XML_PARSE_ERROR'
    if isinstance(exc, (ConnectionError, BrokenPipeError)):
        return 'CONNECTION_ERROR'
    message = str(exc).strip().lower()
    if re.fullmatch(r'http_[1-5][0-9]{2}', message):
        return message.upper()
    if message == 'cached_fetch_unavailable':
        return 'FETCH_NEGATIVE_CACHE'
    if message in {'deadline_exceeded','deadline_before_polite_request'}:
        return 'DEADLINE_BUDGET'
    if message in {'dns_unavailable','nonpublic_dns_address'}:
        return 'DNS_OR_SSRF_REFUSAL'
    if message.startswith('robots_'):
        return 'ROBOTS_POLICY_OR_UNAVAILABLE'
    if message == 'unsupported_content_type':
        return 'CONTENT_TYPE_REFUSED'
    if 'certificate' in message or 'ssl' in message or 'tls' in message:
        return 'TLS_ERROR'
    if 'robot' in message or 'forbidden' in message or 'disallowed' in message:
        return 'POLICY_DENIED'
    if 'dns' in message or 'name resolution' in message:
        return 'DNS_ERROR'
    if 'quota' in message or 'rate limit' in message:
        return 'QUOTA_OR_RATE_LIMIT'
    return 'PROVIDER_EXCEPTION'


def deep_context(purpose,stage):
    if stage!='D' or not isinstance(purpose,dict):return None
    if (purpose.get('channel') not in {'the_paper_trail','cold_joburg'} or
        any(purpose.get(k) is not True for k in ('critical_primary_gap','zero_cost_exhausted'))):return None
    story=purpose.get('story_id');reason=purpose.get('reason')
    if not isinstance(story,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,120}',story):return None
    if not isinstance(reason,str) or not re.fullmatch(r'[A-Z][A-Z0-9_]{0,99}',reason):return None
    return story,reason

class SearchRouter:
    def __init__(self,root,*,overrides=None,providers=None,clock=time.time,fetcher=None,runner=subprocess.run):
        self.root=pathlib.Path(root).resolve();self.cfg=load(root,overrides);self.clock=clock
        self.providers=providers;self.fetcher=fetcher;self.runner=runner
        self.last_report=[];self.state=None

    def inspect_historical_provenance(self,query,purpose,stage='B',max_articles=2,*,metadata_fetch=None):
        # Explicit investigative review only. No paid Stage D escalation.
        if not isinstance(purpose,dict) or purpose.get('research_mode')!='historical_deep_dive' or stage not in {'B','C'}:
            raise ValueError('PROVENANCE_RESEARCH_MODE_REQUIRED')
        if purpose.get('channel') not in {'the_paper_trail','cold_joburg'} or purpose.get('publisher_context') is not True:
            raise ValueError('PROVENANCE_DOCUMENTARY_CHANNEL_REQUIRED')
        if type(purpose.get('archive_pages')) is not int or not 3<=purpose['archive_pages']<=16:
            raise ValueError('PROVENANCE_ARCHIVE_PAGE_BUDGET_INVALID')
        if type(max_articles) is not int or not 1<=max_articles<=2:
            raise ValueError('PROVENANCE_ARTICLE_BUDGET_INVALID')
        from . import publisher_provenance_v818
        # Existing router handles quotas, cache, refusal and provider errors.
        leads=self.search(query,purpose,stage)
        return publisher_provenance_v818.inspect_results(leads,max_articles=max_articles,metadata_fetch=metadata_fetch)

    def research_leads(self,query,purpose,stage='B',*,max_results=32):
        """Four independently budgeted FREE research-provider attempts.

        In ordinary search(), the first successful provider still ends the
        search.  The opt-in review path instead runs ALL four free providers
        with isolated wall-clock deadlines and retains the underlying router's
        cache, circuit, SSRF, robot, quota and disabled-by-default policies.
        Results are URL leads only, not independently corroborated claims.
        """
        if type(max_results) is not int or not 1<=max_results<=40:
            raise ValueError('RESEARCH_LEAD_LIMIT_INVALID')
        if stage not in {'B','C'}:
            raise ValueError('RESEARCH_STAGE_REQUIRES_B_OR_C')
        if not isinstance(purpose,dict) or purpose.get('channel') not in {'the_paper_trail','cold_joburg'}:
            raise ValueError('RESEARCH_DOCUMENTARY_CHANNEL_REQUIRED')
        if purpose.get('publisher_context') is not True:
            raise ValueError('RESEARCH_PUBLISHER_CONTEXT_REQUIRED')
        if not self.cfg['ENABLE_STORY_LED_RESEARCH']:
            self.last_report=[{'status':'FEATURE_DISABLED'}]
            return []
        order=('official','publisher_sitemap','google_news','gdelt')
        # Twelve seconds per provider caps this explicit DEV-only review path
        # without changing the shared 30-second production search contract.
        per_provider_budget=max(1,min(12,self.cfg['SEARCH_TIMEOUT_SECONDS']))
        buckets=[];report=[]
        for name in order:
            rows=self.search(query,purpose,stage,collect_all=True,
                             allow_providers=frozenset({name}),
                             max_results=max_results,
                             budget_seconds=per_provider_budget)
            buckets.append(rows)
            report.extend(self.last_report)
        # Round-robin keeps early providers from monopolizing a bounded result
        # list, and deduplicates exact canonical URLs across all providers.
        output=[];seen=set()
        for offset in range(max(map(len,buckets),default=0)):
            for bucket in buckets:
                if offset>=len(bucket):continue
                item=bucket[offset]
                url=item['canonical_url']
                if url in seen:continue
                seen.add(url);output.append(item)
                if len(output)>=max_results:
                    self.last_report=report
                    return output
        self.last_report=report
        return output

    def search(self,query,purpose,stage,*,collect_all=False,allow_providers=None,max_results=40,budget_seconds=None):
        if stage not in {'A','B','C','D','E'}:raise ValueError('STORY_STAGE_INVALID')
        if not isinstance(query,str) or not 1<=len(query.strip())<=1000 or any(ord(c)<32 for c in query):
            raise ValueError('STORY_QUERY_INVALID')
        if collect_all and (not isinstance(allow_providers,(frozenset,set)) or
                             not allow_providers or not allow_providers <= set(ORDER) or
                             type(max_results) is not int or not 1<=max_results<=40):
            raise ValueError('RESEARCH_PROVIDER_SCOPE_INVALID')
        if budget_seconds is not None and (type(budget_seconds) is not int or not 1<=budget_seconds<=60 or not collect_all):
            raise ValueError('RESEARCH_PROVIDER_BUDGET_INVALID')
        self.last_report=[];self.active_purpose=purpose
        gathered=[];gathered_urls=set()

        def accumulate(rows):
            for item in rows:
                url=item['canonical_url']
                if url not in gathered_urls:
                    gathered_urls.add(url);gathered.append(item)
                    if len(gathered)>=max_results:break
        archival=isinstance(purpose,dict) and purpose.get('research_mode')=='historical_deep_dive'
        if archival and not (stage in {'B','C','D'} and purpose.get('channel') in {'the_paper_trail','cold_joburg'}
               and purpose.get('publisher_context') is True and type(purpose.get('archive_pages')) is int
               and 3<=purpose['archive_pages']<=16):
            raise ValueError('ARCHIVAL_RESEARCH_PURPOSE_INVALID')
        if not self.cfg['ENABLE_STORY_LED_RESEARCH']:
            self.last_report=[{'status':'FEATURE_DISABLED'}];return []
        self.state=RouterState(self.root)
        deep=deep_context(purpose,stage)
        deadline=time.monotonic()+(budget_seconds if budget_seconds is not None else self.cfg['SEARCH_TIMEOUT_SECONDS'])
        for provider in ORDER:
            if collect_all and provider not in allow_providers:continue
            if provider=='publisher_sitemap' and ((self.providers is not None and not collect_all) or not (purpose=='visual_reference' or isinstance(purpose,dict) and purpose.get('publisher_context'))):continue
            if not collect_all and (purpose=='visual_reference' or isinstance(purpose,dict) and purpose.get('publisher_context')) and provider=='official':continue
            if isinstance(purpose,dict) and purpose.get('media_type')=='video' and provider not in {'youtube','social'}:continue
            if provider=='social' and not self.cfg['SOCIAL_METADATA_ENABLED']:
                self.last_report.append({'provider':provider,'status':'FEATURE_DISABLED'});continue
            paid=deep_context(purpose,stage) if provider=='serpapi' else None
            if provider=='serpapi' and paid is None:
                self.last_report.append({'provider':provider,'status':'STAGE_OR_CONTEXT_REFUSED'});continue
            # Purpose/stage never enter cache identity: identical searches share results.
            # Paid cached results still require an eligible Stage D context.
            cache_query=('archival_sitemap_v814:'+str(purpose['archive_pages'])+':'+query if archival else (('fresh_discovery_v1:'+dt.datetime.fromtimestamp(self.clock(),dt.timezone.utc).date().isoformat()+':'+query) if purpose=='fresh_discovery' else query))
            key=cache_key(provider,cache_query)
            cached=self.state.cached(key,self.clock())
            if cached is not None:
                self.last_report.append({'provider':provider,'status':'CACHE_HIT','result_status':cached['status']})
                if cached.get('items') and (not deep or provider=='serpapi' or any(official(i['canonical_url']) for i in cached['items'])):
                    if not collect_all:return cached['items']
                    accumulate(cached['items'])
                    if len(gathered)>=max_results:return gathered
                continue
            if time.monotonic()>=deadline:
                self.last_report.append({'provider':provider,'status':'DEADLINE'});break
            try:token=self.state.begin(provider,key,self.cfg,self.clock(),paid=paid)
            except Deferred as exc:
                # Database integrity failures must stop the entire router, not fall through.
                if any(s in str(exc) for s in ('UNREADABLE','MISMATCH')):raise
                self.last_report.append({'provider':provider,'status':str(exc)});continue
            failure_kind=None
            try:
                if self.providers is not None:
                    rows=self.providers[provider](query,purpose,stage)
                else:rows=self._provider(provider,query,deadline)
                if not isinstance(rows,list):raise ValueError('ROUTER_RESULT_LIST_REQUIRED')
                items=[];seen=set()
                for row in rows[:self.cfg['RESULT_LIMIT']]:
                    try:item=normalize_item(row,provider,query)
                    except (KeyError,ValueError,TypeError):continue
                    if item['canonical_url'] in seen:continue
                    seen.add(item['canonical_url']);items.append(item)
                result={'items':items,'status':'OK' if items else 'EMPTY'};success=True
            except Deferred:
                # Existing central provider quota policies are an additional gate.
                result={'items':[],'status':'QUOTA_HOLD'};success=False
            except Exception as exc:
                # Report category only, NEVER the raw exception or credential URL.
                failure_kind=sanitized_failure_kind(exc)
                result={'items':[],'status':'PROVIDER_FAILED'};success=False
            self.state.finish(provider,key,token,self.cfg,self.clock(),result,success)
            entry={'provider':provider,'status':result['status'],'count':len(result['items'])}
            if failure_kind:entry['failure_kind']=failure_kind
            self.last_report.append(entry)
            if result['items'] and (not deep or provider=='serpapi' or any(official(i['canonical_url']) for i in result['items'])):
                if not collect_all:return result['items']
                accumulate(result['items'])
                if len(gathered)>=max_results:return gathered
        return gathered if collect_all else []

    def _fetch(self,provider,url,deadline):
        """Persist response bytes, including feeds reused by different queries."""
        key=cache_key('fetch:'+provider,canonical_url(url))
        cached=self.state.cached(key,self.clock())
        if cached is not None:
            if cached.get('unavailable'):raise ValueError('CACHED_FETCH_UNAVAILABLE')
            return base64.b64decode(cached['body'],validate=True)
        if self.fetcher is None:
            from .http_safe import SafeFetcher
            import os
            from .windows_tls import WindowsTLS
            self.fetcher=SafeFetcher(self.root/'work/research/http',transport=WindowsTLS(self.root) if os.name=='nt' else None)
        try:
            body,_,_=self.fetcher.fetch_bytes(url,max_bytes=2_000_000,deadline=deadline,
                allowed_types=('application/rss+xml','application/atom+xml','application/xml','text/xml','application/json','text/plain','text/html','application/xhtml+xml'))
        except Exception:
            self.state.cache(key,{'unavailable':True},self.clock()+self.cfg['FAILURE_TTL_SECONDS']);raise
        if len(body)>2_000_000:raise ValueError('ROUTER_BODY_LIMIT')
        self.state.cache(key,{'body':base64.b64encode(body).decode('ascii')},self.clock()+self.cfg['CACHE_TTL_SECONDS'])
        return body

    def _provider(self,name,query,deadline):
        limit=self.cfg['RESULT_LIMIT'];enc=urllib.parse.urlencode
        if name=='publisher_sitemap':
            from .publisher_discovery import discover
            return discover(query,lambda url:self._fetch(name,url,deadline), archive_pages=(self.active_purpose['archive_pages'] if isinstance(self.active_purpose,dict) and self.active_purpose.get('research_mode')=='historical_deep_dive' else 2))
        if name=='official':
            config=load_config(self.root);rows=[]
            # Reuse already indexed official government/court/police documents.
            path=self.root/'work/research/research.sqlite3'
            if path.exists():
                import sqlite3
                from contextlib import closing
                with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=2)) as c:
                    for (payload,) in c.execute('SELECT item_json FROM topic_items ORDER BY rowid DESC LIMIT 500'):
                        item=json.loads(payload)
                        if official(item.get('canonical_url','')):rows.append(item)
            feeds=list(dict.fromkeys(self.cfg['OFFICIAL_FEEDS']+config['feeds']))
            if getattr(self,'active_purpose',None)=='fresh_discovery':
                # Bounded next-page discovery avoids replaying the same first
                # ten cached headlines forever. Only public configured feeds.
                feeds += [url+('&' if '?' in url else '?')+'paged=2' for url in feeds if '/feed/' in url]
            failures=0
            for url in feeds:
                if not official(url):continue
                try:rows+=parse_feed(self._fetch(name,url,deadline),'official',query)
                except Exception:failures+=1
            # Titles/snippets match the requested subject; official status is not verification.
            tokens=set(re.findall(r'\b[a-z0-9]{3,}\b',query.lower()))-{'south','africa','site','gov','the','and','latest','public','interest','news','official','document','report'}
            matched=[r for r in rows if not tokens or tokens & set(re.findall(r'\b[a-z0-9]{3,}\b',(r['title']+' '+r.get('snippet','')).lower()))]
            # Consult working SAnews GovZA feed & AGSA/SIU archive indexes only when configured feeds have no subject match.
            if not matched:
                for fallback_feed in ('https://www.sanews.gov.za/rss.xml',):
                    if fallback_feed in feeds:continue
                    try:
                        extra=parse_feed(self._fetch(name,fallback_feed,deadline),'official',query)
                        rows+=extra
                        matched=[r for r in rows if not tokens or tokens & set(re.findall(r'\b[a-z0-9]{3,}\b',(r['title']+' '+r.get('snippet','')).lower()))]
                    except Exception:failures+=1
                try:
                    from .official_index_v845 import INDEXES,parse_index_html
                    for fam,idx_url in INDEXES:
                        try:
                            raw_idx=self._fetch(name,idx_url,deadline)
                            for idx_row in parse_index_html(raw_idx,fam,idx_url,limit=8):
                                rows.append(normalize_item({**idx_row,'outlet':f'{fam} Official Index'},'official',query))
                        except Exception:failures+=1
                    matched=[r for r in rows if not tokens or tokens & set(re.findall(r'\b[a-z0-9]{3,}\b',(r['title']+' '+r.get('snippet','')).lower()))]
                except Exception:
                    pass
            if failures and not rows:raise ValueError('OFFICIAL_FEEDS_UNAVAILABLE')
            if getattr(self,'active_purpose',None)=='fresh_discovery':
                import sqlite3
                database=self.root/'work/research/shared_quota.sqlite3'
                with sqlite3.connect(database.resolve().as_uri()+'?mode=ro',uri=True) as c:
                    known={r[0] for r in c.execute("SELECT id FROM story_runs WHERE stage IN ('Selected','Dropped') AND reason NOT IN ('LOW_EDITORIAL_VALUE_OR_DAILY_SCREEN_CAP','DAILY_SCREEN_CAP')")}
                from newsroom.common import digest
                matched=[r for r in matched if digest(['story_v2',r.get('canonical_url') or r['url']])[:24] not in known]
            return sorted(matched,key=lambda r:r.get('published_at') or '',reverse=True)[:limit]
        if name=='google_news':
            clean_q=re.sub(r'\bsite:\S+','',query)
            clean_q=' '.join(re.findall(r'[A-Za-z0-9]+',clean_q)[:8]) or query
            if getattr(self,'active_purpose',None)!='visual_reference':
                try:
                    g_url='https://news.google.com/rss/search?'+enc({'q':query,'hl':'en-ZA','gl':'ZA','ceid':'ZA:en'})
                    rows=parse_feed(self._fetch(name,g_url,deadline),name,query)
                    if rows:return rows[:limit]
                except Exception:
                    pass
            rows=[]
            # Fallback to Bing News RSS (/news/search is allowed by bing.com/robots.txt) + SA public feeds.
            try:
                bing_url='https://www.bing.com/news/search?'+enc({'q':f'{clean_q} South Africa','format':'rss'})
                raw_bing=parse_feed(self._fetch(name,bing_url,deadline),'bing_news_rss',query)
                unwrapped=[]
                for r in raw_bing:
                    u=str(r.get('url') or '')
                    if 'bing.com' in u and 'url=' in u:
                        real_u=urllib.parse.parse_qs(urllib.parse.urlsplit(u).query).get('url',[None])[0]
                        if real_u and str(real_u).startswith(('http://','https://')):
                            r=dict(r,url=real_u,canonical_url=canonical_url(real_u))
                    if 'bing.com' not in str(r.get('url') or ''):
                        unwrapped.append(r)
                rows=unwrapped
                if rows:return rows[:limit]
            except Exception:
                rows=[]
            q_toks=set(re.findall(r'\b[a-z0-9]{3,}\b',clean_q.lower()))-{'south','africa','the','and','for','with','report','investigation'}
            for f_url in ('https://www.dailymaverick.co.za/rss/','https://businesstech.co.za/news/feed/','https://www.moneyweb.co.za/feed/','https://www.sanews.gov.za/rss.xml'):
                if time.monotonic()>=deadline or len(rows)>=limit:break
                try:
                    feed_rows=parse_feed(self._fetch(name,f_url,deadline),'sa_news_rss',query)
                    for fr in feed_rows:
                        r_toks=set(re.findall(r'\b[a-z0-9]{3,}\b',(fr['title']+' '+fr.get('snippet','')).lower()))
                        if not q_toks or len(q_toks & r_toks)>=min(2,len(q_toks)):
                            rows.append(fr)
                except Exception:
                    continue
            return rows[:limit]
        if name=='gdelt':
            # GDELT strictly forbids outer parentheses unless around an OR'd statement.
            stripped_q=re.sub(r'\bsite:\S+','',query)
            q_words=[w for w in re.findall(r'[A-Za-z0-9]{3,}',stripped_q) if w.lower() not in {'and','the','for','with','official','document','south','africa'}]
            gdelt_terms=' '.join(q_words[:5]) or 'corruption tender audit'
            span='14d' if getattr(self,'active_purpose',None)=='fresh_discovery' else '30d'
            url='https://api.gdeltproject.org/api/v2/doc/doc?'+enc({'query':f'{gdelt_terms} (sourcecountry:SF OR "South Africa")',
                'mode':'artlist','format':'json','maxrecords':limit,'timespan':span,'sort':'datedesc'})
            return parse_gdelt(self._fetch(name,url,max(deadline,time.monotonic()+18)),query)[:limit]
        if name=='youtube':
            command=[sys.executable,'-m','yt_dlp','--ignore-config','--dump-json','--skip-download','--flat-playlist',
                '--no-warnings','--socket-timeout','8','--retries','0','--extractor-retries','0','ytsearch10:'+query]
            response=self.runner(command,capture_output=True,text=True,timeout=max(.1,deadline-time.monotonic()),
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if response.returncode or len(response.stdout)>2_000_000:raise ValueError('YOUTUBE_METADATA_UNAVAILABLE')
            rows=[]
            for line in response.stdout.splitlines()[:limit]:
                item=json.loads(line);video=item.get('id','')
                if not re.fullmatch('[A-Za-z0-9_-]{11}',video):continue
                date=item.get('upload_date')
                try:date=dt.datetime.strptime(date,'%Y%m%d').isoformat() if date else None
                except ValueError:date=None
                rows.append({'url':'https://www.youtube.com/watch?v='+video,'title':item.get('title'),
                    'author':item.get('channel') or item.get('uploader',''),'published_at':date,'kind':'video',
                    'duration':item.get('duration'),
                    'snippet':'Metadata-only lead; original footage and event date are unverified.'})
            return rows
        if name=='serpapi':
            # Reuse credential handling, free-plan readback and shared account reservation.
            # Router reservation is additional conservative admission, never a substitute.
            from .core import ResearchStore
            from provider_clients import serpapi_search
            store=ResearchStore(self.root,{'shared_quota_enabled':True,'serpapi_daily_request_cap':self.cfg['SERPAPI_DAILY_CAP']})
            return serpapi_search(store,query,8760 if isinstance(getattr(self,'active_purpose',None),dict) and self.active_purpose.get('publisher_context') else 48,limit,deadline)
        if name=='social':
            from .social_intake import PublicSocialIntake
            return PublicSocialIntake(self.root,self.cfg,clock=self.clock,runner=self.runner).search(query,deadline)
        raise ValueError('ROUTER_PROVIDER_UNKNOWN')

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('query');p.add_argument('--root',type=pathlib.Path,default=pathlib.Path(__file__).resolve().parents[1])
    p.add_argument('--stage',choices=list('ABCDE'),default='A');p.add_argument('--purpose',default='discovery')
    args=p.parse_args()
    try:
        purpose=json.loads(args.purpose) if args.purpose.startswith('{') else args.purpose
        router=SearchRouter(args.root);items=router.search(args.query,purpose,args.stage)
        print(json.dumps({'items':items,'providers':router.last_report},indent=2))
    except (ValueError,Deferred):
        print(json.dumps({'status':'HELD_CONFIG_OR_STATE','items':[]}));return 2
    return 0

if __name__=='__main__':raise SystemExit(main())
