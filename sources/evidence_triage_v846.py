"""V8.46 research-only source triage; no claims, media, PDF downloads or queue writes.

Operate on the existing V8.45 JSON receipt. Reading official HTML requires a separate
operator opt-in and SafeFetcher. Mere titles, links and page metadata never verify claims.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime, timezone
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import time
from urllib.parse import urljoin, urlsplit

from .research_review_v843 import _public_url
from .search_router import sanitized_failure_kind

FAMILIES = {
    'AGSA': {'agsa.co.za','www.agsa.co.za','agsareports.co.za','www.agsareports.co.za'},
    'SIU': {'siu.org.za','www.siu.org.za'},
}
STOPWORDS = frozenset('a an and are as at be by for from in into is of on or report reports south africa the to with audit audits investigation investigations public'.split())
_DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}(?:[Tt ][0-9:.+Zz-]+)?$')
_YEAR_RE = re.compile(r'(?<!\d)(?:19\d{2}|20\d{2})(?:[-_/](?:\d{2}|19\d{2}|20\d{2}))?(?!\d)')


def official_family(url: str) -> str | None:
    validated = _public_url(url)
    if not validated:
        return None
    part = urlsplit(validated)
    if part.scheme != 'https' or part.username or part.password:
        return None
    for family, hosts in FAMILIES.items():
        if (part.hostname or '').lower() in hosts:
            return family
    return None


def classify_lead(lead: dict, query: str) -> dict:
    """Static audit only; review priority is NOT credibility or factual confidence."""
    raw = lead.get('canonical_url') or lead.get('url')
    url = _public_url(raw)
    if not url:
        return {'status':'INVALID_URL','review_priority':0,'url':None}
    part = urlsplit(url)
    family = official_family(url)
    path = part.path.casefold()
    title = ' '.join(str(lead.get('title') or '').split())[:250]
    tokens = {x for x in re.findall(r'[a-z]{4,}',query.casefold()) if x not in STOPWORDS}
    corpus = (title + ' ' + path.replace('-', ' ').replace('_', ' ')).casefold()
    matching = sorted(x for x in tokens if re.search(r'\b'+re.escape(x)+r'\b',corpus))
    pdf = path.endswith('.pdf')
    is_index = bool(family and (path.rstrip('/') in {'','/reports','/reports/mfma-reports',
        '/investigation-reports','/investigations','/reports-and-investigations'}))
    if family and pdf:
        category = 'OFFICIAL_PDF_LINK_UNOPENED'
    elif family and is_index:
        category = 'OFFICIAL_INDEX_NAVIGATION'
    elif family:
        category = 'OFFICIAL_HTML_CANDIDATE_UNOPENED'
    elif (part.hostname or '').lower() in {'www.youtube.com','youtube.com','youtu.be'}:
        category = 'VIDEO_REFERENCE_UNVERIFIED'
    else:
        category = 'SECONDARY_OR_UNKNOWN_UNREAD'
    year_hints = _YEAR_RE.findall(title + ' ' + path)
    score = min(len(matching),5)*2
    if category=='OFFICIAL_PDF_LINK_UNOPENED':score+=6
    elif category=='OFFICIAL_HTML_CANDIDATE_UNOPENED':score+=4
    elif category=='SECONDARY_OR_UNKNOWN_UNREAD':score+=2
    if is_index:score=0
    return {'status':'TRIAGED_METADATA_ONLY','url':url,'host':part.hostname,
        'title':title,'source_id':str(lead.get('source_id') or '')[:80],
        'provider':str(lead.get('provider') or '')[:60],
        'source_family':family or 'OTHER','category':category,
        'matched_query_terms':matching,'review_priority':score,
        'year_hints_not_publication_dates':year_hints[:4],
        'reported_publication_date':lead.get('reported_publication_date')
            if isinstance(lead.get('reported_publication_date'),str) else None,
        'publication_date_verified':False,
        'claims_verified':False,'rights_cleared':False}


class _PageMetadata(HTMLParser):
    def __init__(self,origin:str,family:str):
        super().__init__(convert_charrefs=True)
        self.origin=origin;self.family=family
        self.in_title=False;self.title_chunks=[];self.og_title=None
        self.dates=[];self.pdf_links=[]
    def handle_starttag(self,tag,attrs):
        a={str(k).lower():str(v or '') for k,v in attrs}
        if tag=='title':self.in_title=True
        if tag=='meta':
            name=(a.get('name') or a.get('property') or a.get('itemprop') or '').lower()
            value=a.get('content','').strip()
            if name in {'og:title','twitter:title'} and value and not self.og_title:
                self.og_title=value[:220]
            if name in {'article:published_time','datepublished','dc.date','dc.date.issued','publishdate'}:
                self._add_date(value)
        if tag=='time':self._add_date(a.get('datetime',''))
        if tag=='a':
            href=a.get('href','')
            candidate=urljoin(self.origin,href)
            validated=_public_url(candidate)
            if validated and official_family(validated)==self.family and urlsplit(validated).path.lower().endswith('.pdf'):
                if validated not in self.pdf_links and len(self.pdf_links)<8:
                    self.pdf_links.append(validated)
    def handle_endtag(self,tag):
        if tag=='title':self.in_title=False
    def handle_data(self,data):
        if self.in_title and sum(map(len,self.title_chunks))<240:
            self.title_chunks.append(data)
    def _add_date(self,value):
        if not isinstance(value,str) or not _DATE_RE.fullmatch(value[:40]):return
        try:
            d=date.fromisoformat(value[:10])
            if not (date(1990,1,1)<=d<=date.today()):return
        except ValueError:return
        if value[:10] not in self.dates and len(self.dates)<5:
            self.dates.append(value[:10])


def parse_official_html_metadata(body:bytes,url:str) -> dict:
    family=official_family(url)
    if family is None:raise ValueError('OFFICIAL_HOST_REQUIRED')
    if not isinstance(body,bytes) or len(body)>450_000:raise ValueError('HTML_BODY_LIMIT')
    parser=_PageMetadata(url,family)
    parser.feed(body.decode('utf-8','replace'))
    title=' '.join(parser.title_chunks).strip()[:220] or parser.og_title
    return {'page_title_metadata':title,'page_dates_unverified':parser.dates,
            'linked_official_pdf_urls_unopened':parser.pdf_links,
            'html_content_claim_verification':'NOT_PERFORMED'}


def triage(report:dict,*,max_html:int=8,fetch_html=None) -> dict:
    if not isinstance(report,dict) or not isinstance(report.get('leads'),list):
        raise ValueError('V845_LEADS_REPORT_REQUIRED')
    if type(max_html) is not int or not 0<=max_html<=12:
        raise ValueError('HTML_READ_LIMIT_INVALID')
    if fetch_html is not None and not callable(fetch_html):
        raise ValueError('FETCH_CALLBACK_REQUIRED')
    if len(report['leads'])>100:raise ValueError('REPORT_LEAD_LIMIT_EXCEEDED')
    query=str(report.get('query') or '')[:280]
    rows=[];seen=set();invalid=0
    for lead in report['leads']:
        if not isinstance(lead,dict):invalid+=1;continue
        row=classify_lead(lead,query)
        if not row['url'] or row['url'] in seen:invalid+=1;continue
        seen.add(row['url']);rows.append(row)
    # Page selection is bounded and deterministic. Inspect likely content pages before navigation.
    targets=sorted((r for r in rows if r['category']=='OFFICIAL_HTML_CANDIDATE_UNOPENED'),
                   key=lambda x:(-x['review_priority'],x['url']))
    attempts=0
    for row in targets[:max_html if fetch_html else 0]:
        attempts+=1
        try:
            body=fetch_html(row['url'])
            row['html_lookup']='FETCHED_HTML_METADATA_ONLY'
            row['html_metadata']=parse_official_html_metadata(body,row['url'])
        except Exception as exc:
            row['html_lookup']='SKIPPED_OR_FAILED'
            row['html_lookup_failure_kind']=sanitized_failure_kind(exc)
    for row in rows:
        if 'html_lookup' not in row:
            row['html_lookup']='NOT_REQUESTED_OR_OUTSIDE_BUDGET'
    categories=dict(sorted(Counter(x['category'] for x in rows).items()))
    families=dict(sorted(Counter(x['source_family'] for x in rows).items()))
    html_fetched=sum(x['html_lookup']=='FETCHED_HTML_METADATA_ONLY' for x in rows)
    pdf_links=sum(len(x.get('html_metadata',{}).get('linked_official_pdf_urls_unopened',[])) for x in rows)
    dates=sum(len(x.get('html_metadata',{}).get('page_dates_unverified',[])) for x in rows)
    provider_status=report.get('provider_status',[])
    deferred=[p.get('provider') for p in provider_status if isinstance(p,dict) and p.get('status')=='ROUTER_CIRCUIT_OPEN'] if isinstance(provider_status,list) else []
    return {'version':'V8.46','status':'RESEARCH_TRIAGE_COMPLETE_RELEASE_HOLD',
        'source_report_version':str(report.get('version') or 'UNKNOWN'),
        'input_lead_count':len(report['leads']),'unique_valid_leads':len(rows),
        'duplicate_or_invalid_input_rows':invalid,
        'categories':categories,'source_families':families,
        'html_pages_attempted':attempts,'html_pages_metadata_read':html_fetched,
        'linked_official_pdf_candidates_not_downloaded':pdf_links,
        'page_date_metadata_values_unverified':dates,
        'circuit_open_providers_deferred_not_tested':deferred,
        'rows':rows,
        'primary_documents_downloaded_or_read':0,
        'claim_corrobations':0,'claims_independently_verified':False,
        'media_rights_cleared':False,'editorial_approved':False,
        'publication':'FORBIDDEN','real_queue_writes':0,
        'release_gate':{'status':'HOLD','reason':'PRIMARY_DOCUMENTS_UNREAD_CLAIMS_UNCORROBORATED'},
        'notes':['Page dates are metadata hints, not verified publication dates.',
                 'Year hints in title/URL are not publication dates.',
                 'PDF URLs are unopened candidates; no PDF contents have been read.',
                 'Cross-domain/provider independence is not proof of source independence.',
                 'Circuit-open results indicate deferred attempts, not fresh provider outages.',
                 'No automatic claim approval, rights clearance or publication.']}


def main(argv:list[str]|None=None)->int:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--input',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--allow-bounded-official-html',action='store_true')
    parser.add_argument('--max-page-reads',type=int,default=8)
    a=parser.parse_args(argv)
    root=a.root.resolve(); src=a.input.resolve();out=a.output.resolve()
    if not (root/'bot.py').is_file() or not (root/'sources/official_index_v845.py').is_file():
        parser.error('original V8.45 DEV root is required')
    if src==out or root in src.parents or root in out.parents or root in (src,out):
        parser.error('input and output must be different and outside DEV root')
    if not src.is_file() or src.stat().st_size>2_000_000:
        parser.error('bounded existing V8.45 research file required')
    if not 0<=a.max_page_reads<=12:
        parser.error('max-page-reads must be 0..12')
    previous=json.loads(src.read_text(encoding='utf-8-sig'))
    fetch=None
    if a.allow_bounded_official_html:
        import os
        from .http_safe import SafeFetcher
        from .windows_tls import WindowsTLS
        fetcher=SafeFetcher(root/'work/research/http',transport=WindowsTLS(root) if os.name=='nt' else None)
        def fetch(url):
            if not official_family(url):
                raise ValueError('OFFICIAL_HOST_REQUIRED')
            return fetcher.fetch_bytes(url,max_bytes=450_000,deadline=time.monotonic()+12,
                allowed_types=('text/html','application/xhtml+xml'))[0]
    result=triage(previous,max_html=a.max_page_reads,fetch_html=fetch)
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    print('V846_STATUS='+result['status'])
    print('LEADS='+str(result['unique_valid_leads']))
    print('HTML_METADATA_READ='+str(result['html_pages_metadata_read']))
    print('OFFICIAL_PDF_CANDIDATES_UNOPENED='+str(result['linked_official_pdf_candidates_not_downloaded']))
    print('RELEASE=HOLD;QUEUE_WRITES=0;PUBLICATION=FORBIDDEN')
    print('REPORT='+str(out))
    return 0

if __name__=='__main__':
    raise SystemExit(main())
