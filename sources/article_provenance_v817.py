"""V8.17 read-only article metadata evidence probe.

This is a non-installed diagnostic companion to the original SearchRouter. It does
not infer publication time from sitemap modification dates, URLs, or headlines.
"""
from __future__ import annotations
import datetime as dt
from html.parser import HTMLParser
import ipaddress
import json
import re
import urllib.parse
import urllib.request
import urllib.error

ALLOW_HOSTS = frozenset({'www.enca.com','enca.com'})
MAX_HTML_BYTES=262144


def iso_date(value, today=None):
    if not isinstance(value,str) or len(value)>120:return None
    raw=value.strip()
    if not re.match(r'^\d{4}-\d{2}-\d{2}(?:[Tt ]\d\d:\d\d(?::\d\d)?(?:\.\d+)?(?:Z|[+-]\d\d:?\d\d)?)?$',raw):return None
    try:
        stamp=dt.datetime.fromisoformat(raw.replace('Z','+00:00'))
        current=today or dt.date.today()
        if not (1800 <= stamp.year <= current.year+1) or stamp.date()>current+dt.timedelta(days=1):return None
        return stamp.date().isoformat()
    except ValueError:return None


def candidate_url(url):
    if not isinstance(url,str) or len(url)>2048 or any(ord(x)<32 for x in url):return None
    try:
        parts=urllib.parse.urlsplit(url)
        if parts.scheme!='https' or parts.username or parts.password or not parts.hostname:return None
        if parts.hostname.lower().rstrip('.') not in ALLOW_HOSTS:return None
        if parts.port not in (None,443):return None
        if not parts.path or parts.path=='/':return None
        return urllib.parse.urlunsplit(('https',parts.hostname.lower().rstrip('.'),parts.path,'',''))
    except (UnicodeError,ValueError):return None

class MetadataParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta=[];self.jsonld=[];self._script=False;self._scriptbuf=[];self.time=[];self._title=False;self.title=[];self.canonical=[]
    def handle_starttag(self,tag,attrs):
        d={str(k).lower():v for k,v in attrs if k}
        if tag=='meta':self.meta.append(d)
        if tag=='link' and 'canonical' in str(d.get('rel','')).lower().split():self.canonical.append(d.get('href'))
        if tag=='script' and 'ld+json' in str(d.get('type','')).lower():self._script=True;self._scriptbuf=[]
        if tag=='time' and d.get('datetime'):self.time.append(d['datetime'])
        if tag=='title':self._title=True
    def handle_endtag(self,tag):
        if tag=='script' and self._script:
            self.jsonld.append(''.join(self._scriptbuf)[:65000]);self._script=False
        if tag=='title':self._title=False
    def handle_data(self,data):
        if self._script:self._scriptbuf.append(data)
        if self._title:self.title.append(data)


def walk_articles(obj,limit=30):
    # Limit traversal and focus on article-schema objects, not breadcrumbs or site defaults.
    todo=[obj];count=0
    while todo and count<limit:
        val=todo.pop();count+=1
        if isinstance(val,list):todo.extend(reversed(val[:15]));continue
        if not isinstance(val,dict):continue
        kind=val.get('@type','')
        types=[kind] if isinstance(kind,str) else kind if isinstance(kind,list) else []
        if any(isinstance(t,str) and t.lower().split('/')[-1] in {'newsarticle','article','reportagearticle','blogposting','report'} for t in types):yield val
        for key in ('@graph','mainEntity','mainEntityOfPage','itemListElement'):
            child=val.get(key)
            if isinstance(child,(list,dict)):todo.append(child)


def analyze_html(html,source_url):
    """Local-only metadata candidate extraction; does not verify any article assertions."""
    parser=MetadataParser()
    if not isinstance(html,(bytes,str)):raise ValueError('HTML_REQUIRED')
    raw=html.decode('utf-8','replace') if isinstance(html,bytes) else html
    parser.feed(raw[:MAX_HTML_BYTES])
    asserted=[];updated=[];other=[]
    pub_names={'article:published_time','article:published','pubdate','publishdate','datepublished','dc.date.issued','parsely-pub-date','sailthru.date'}
    edit_names={'article:modified_time','last-modified','datemodified','dc.date.modified'}
    for x in parser.meta[:300]:
        name=str(x.get('property') or x.get('name') or x.get('itemprop') or '').strip().lower()
        value=x.get('content')
        if name in pub_names:asserted.append(('meta:'+name,value))
        elif name in edit_names:updated.append(('meta:'+name,value))
    for s in parser.jsonld[:6]:
        try:
            obj=json.loads(s)
            for a in walk_articles(obj):
                if isinstance(a.get('datePublished'),str):asserted.append(('jsonld:datePublished',a['datePublished']))
                if isinstance(a.get('dateModified'),str):updated.append(('jsonld:dateModified',a['dateModified']))
        except (json.JSONDecodeError,UnicodeError):continue
    # <time datetime> is ambiguous unless page clearly marks it as published; never assume.
    for value in parser.time[:5]:other.append(('time:datetime_UNCLASSIFIED',value))
    published=[{'field':key,'date':iso_date(value)} for key,value in asserted if iso_date(value)]
    modified=[{'field':key,'date':iso_date(value)} for key,value in updated if iso_date(value)]
    unique=sorted({x['date'] for x in published})
    status='MISSING' if not unique else 'CONFLICT' if len(unique)>1 else 'PUBLISHER_ASSERTED_ONLY'
    canonical=[]
    for u in parser.canonical[:3]:
        if isinstance(u,str):
            resolved=urllib.parse.urljoin(source_url,u)
            safe=candidate_url(resolved)
            if safe:canonical.append(safe)
    safe_title=' '.join(''.join(parser.title).split())[:200]
    title_lower=safe_title.lower()
    identity='MORGAN_MENTIONED_IN_TITLE' if 'morgan maumela' in title_lower else 'HANGWANI_MENTIONED_IN_TITLE' if 'hangwani maumela' in title_lower else 'SURNAME_OR_UNCONFIRMED'
    return {
      'url':source_url,'html_title':safe_title,'publisher_asserted_published_dates':published[:8],
      'publisher_asserted_modified_dates':modified[:8],
      'unclassified_time_count':len(other),'publication_date_status':status,
      'candidate_published_date':unique[0] if len(unique)==1 else None,
      'canonical_url_candidates':canonical,'identity_from_html_title':identity,
      'claims_verified':False,'independent_corroboration':False,'usage_rights_verified':False,'media_approved':False,
    }

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        raise urllib.error.HTTPError(req.full_url,code,'REDIRECT_BLOCKED',headers,fp)


def fetch_metadata(url, timeout=8, opener=None):
    safe=candidate_url(url)
    if not safe:raise ValueError('SOURCE_URL_NOT_ALLOWLISTED_HTTPS')
    client=opener or urllib.request.build_opener(NoRedirect)
    request=urllib.request.Request(safe,headers={'User-Agent':'SA-Viral-Bot-Metadata-Audit/1.0 (read-only)','Accept':'text/html'})
    with client.open(request,timeout=timeout) as response:
        final=candidate_url(response.geturl())
        if final!=safe:raise ValueError('UNSAFE_REDIRECT_OR_CANONICAL')
        ctype=response.headers.get('Content-Type','').lower()
        if not ('text/html' in ctype or 'application/xhtml+xml' in ctype):raise ValueError('NOT_HTML_CONTENT_TYPE')
        if response.headers.get('Content-Length'):
            try:
                if int(response.headers['Content-Length'])>MAX_HTML_BYTES:raise ValueError('CONTENT_TOO_LARGE')
            except ValueError as ex:
                if str(ex)=='CONTENT_TOO_LARGE':raise
        data=response.read(MAX_HTML_BYTES+1)
        if len(data)>MAX_HTML_BYTES:raise ValueError('CONTENT_TOO_LARGE')
    return analyze_html(data,safe)
