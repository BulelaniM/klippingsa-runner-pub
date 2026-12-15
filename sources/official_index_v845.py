"""Bounded, metadata-only official report index discovery for DEV research review.

Only the two approved AGSA/SIU index endpoints are requested. Returned links
are research pointers, not read documents, verified allegations or cleared media.
The caller MUST supply a robots-respecting, SSRF-safe transport and opt in.
"""
from __future__ import annotations
from html.parser import HTMLParser
from urllib.parse import urljoin,urlsplit
from .search_router import sanitized_failure_kind
import re

INDEXES=(
    ('AGSA','https://www.agsa.co.za/reports/mfma-reports'),
    ('SIU','https://www.siu.org.za/investigation-reports/'),
)

class AnchorParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links=[];self.current=None;self.depth=0
    def handle_starttag(self,tag,attrs):
        if tag=='a':
            a=dict(attrs)
            if self.current is None:
                self.current={'href':a.get('href',''),'parts':[],
                              'label':a.get('aria-label') or a.get('title') or ''}
                self.depth=1
            else:
                self.depth+=1
        elif self.current and tag=='img':
            label=dict(attrs).get('alt')
            if label:self.current['parts'].append(label)
    def handle_endtag(self,tag):
        if tag=='a' and self.current is not None:
            self.depth-=1
            if self.depth==0:
                self.links.append(self.current)
                self.current=None
    def handle_data(self,value):
        if self.current is not None and value.strip():self.current['parts'].append(value.strip())


def _allowed_link(parent,url):
    p=urlsplit(url)
    host=(p.hostname or '').lower()
    if p.scheme!='https' or p.username or p.password or p.port not in (None,443):return False
    if parent=='AGSA':
        return host in {'www.agsa.co.za','agsa.co.za','www.agsareports.co.za','agsareports.co.za'}
    return host in {'siu.org.za','www.siu.org.za'}


def parse_index_html(body,parent,index_url,limit=10):
    if not isinstance(body,bytes) or len(body)>550_000:raise ValueError('INDEX_BODY_INVALID')
    parser=AnchorParser();parser.feed(body.decode('utf-8','replace'))
    out=[];seen=set()
    for row in parser.links:
        url=urljoin(index_url,row['href'])
        if not _allowed_link(parent,url) or url in seen or url.rstrip('/')==index_url.rstrip('/'):
            continue
        path=urlsplit(url).path.lower()
        if parent=='AGSA':
            relevant=any(s in path for s in ('report','audit','mfma','pfma','municipal'))
        else:
            relevant=any(s in path for s in ('investigat','report','proclamation','tembisa','lotter'))
        if not relevant:continue
        title=' '.join((' '.join(row['parts']) or row['label']).split())
        if not title or title.casefold() in {'read more','view','download','click here'}:
            title=re.sub(r'[-_]+',' ',path.strip('/').rsplit('/',1)[-1]).strip()
        if len(title)<6:continue
        seen.add(url)
        out.append({'url':url,'title':title[:250],'source':'official_index_v845',
                    'kind':'official_index_pointer','discovery_index_url':index_url,
                    'snippet':'Official archive index metadata; report not downloaded or fact-checked.'})
        if len(out)>=limit:break
    return out


def discover_official_indexes(query,fetch):
    """Fixed two-index budget, no cross-domain crawl, partial failures reported."""
    if not isinstance(query,str) or not 8<=len(query)<=280:
        raise ValueError('RESEARCH_QUERY_INVALID')
    rows=[];statuses=[]
    for family,url in INDEXES:
        try:
            raw=fetch(url)
            found=parse_index_html(raw,family,url)
            rows.extend(found)
            statuses.append({'provider':'official_index_'+family.lower(),
                             'status':'OK' if found else 'EMPTY','count':len(found)})
        except Exception as exc:
            statuses.append({'provider':'official_index_'+family.lower(),
                             'status':'PROVIDER_FAILED','count':0,
                             'failure_kind':sanitized_failure_kind(exc)})
    return rows,statuses
