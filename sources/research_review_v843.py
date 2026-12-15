"""V8.44 DEV-only, explicitly opted-in, multi-provider research lead review.

No media harvesting, claim promotion, real queue writes, scheduling, publishing,
news text acquisition or automated rights decisions. Network access is OFF
unless --allow-one-live-query is provided by the operator.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import ipaddress
import json
import pathlib
import re
from collections import Counter
from urllib.parse import urlsplit

from .core import canonical_url
from .search_router import SearchRouter, official, sanitized_failure_kind
from .official_index_v845 import discover_official_indexes


def _public_url(value: object) -> str | None:
    if not isinstance(value,str) or len(value)>2000 or any(ord(c)<32 for c in value):
        return None
    try:
        url=canonical_url(value)
        p=urlsplit(url)
        host=(p.hostname or '').strip('.').lower()
        if p.scheme not in {'http','https'} or not host or '.' not in host:
            return None
        if p.port not in (None,80,443):
            return None
        if any(host.endswith(s) for s in ('.local','.localhost','.internal','.onion')):
            return None
        if host in {'localhost','localhost.localdomain'}:
            return None
        try:
            if not ipaddress.ip_address(host).is_global:
                return None
        except ValueError:
            if not re.fullmatch(r'[a-z0-9.-]+',host) or '..' in host:
                return None
        return url
    except (ValueError,TypeError,OverflowError):
        return None


def build_review(rows: object, provider_report: object, *, mode: str, query: str) -> dict:
    """Accept metadata as leads ONLY; no implicit claim or rights clearance."""
    if mode not in {'OFFLINE_EXISTING_LEADS','LIVE_OPT_IN_PROVIDER_QUERY'}:
        raise ValueError('RESEARCH_MODE_INVALID')
    if not isinstance(rows,list) or not isinstance(provider_report,list):
        raise ValueError('RESEARCH_RESULTS_REQUIRE_LIST')
    clean=[];seen=set();rejected=0
    for row in rows[:120]:
        if not isinstance(row,dict):
            rejected+=1;continue
        url=_public_url(row.get('canonical_url') or row.get('url'))
        if not url or url in seen:
            rejected+=1;continue
        seen.add(url)
        host=urlsplit(url).hostname
        source=str(row.get('source') or 'previous_capture')[:45]
        title=' '.join(str(row.get('title') or '').split())[:250]
        kind=str(row.get('kind') or ('video' if host in {'www.youtube.com','youtube.com'} else 'unknown'))[:30]
        clean.append({'source_id':f'V843_LEAD_{len(clean)+1:03d}',
                      'canonical_url':url,'host':host,'title':title,
                      'provider':source,'kind':kind,
                      'reported_publication_date':row.get('published_at') if isinstance(row.get('published_at'),str) else None,
                      'date_provenance':'PROVIDER_REPORTED_UNVERIFIED' if row.get('published_at') else 'NOT_SUPPLIED',
                      'discovery_index_url':row.get('discovery_index_url') if row.get('source')=='official_index_v845' else None,
                      'source_role':'PRIMARY_INDEX_POINTER_ONLY' if row.get('source')=='official_index_v845' else 'SECONDARY_OR_UNKNOWN_LEAD',
                      'evidence_status':'SEARCH_LEAD_NOT_READ_OR_VERIFIED',
                      'media_rights':'NOT_CLEARED',
                      'claim_corroboration':'NOT_PERFORMED',
                      'official_domain_hint':official(url)})
        if len(clean)>=40:break
    statuses=[]
    for row in provider_report[:30]:
        if not isinstance(row,dict):continue
        statuses.append({k:row[k] for k in ('provider','status','result_status','count','failure_kind')
                         if k in row and isinstance(row[k],(str,int))})
    hosts=dict(sorted(Counter(i['host'] for i in clean).items()))
    providers=dict(sorted(Counter(i['provider'] for i in clean).items()))
    expected=('official','publisher_sitemap','google_news','gdelt')
    observed={p.get('provider') for p in statuses}
    dated=sum(bool(i['reported_publication_date']) for i in clean)
    index_pointers=sum(i['source_role']=='PRIMARY_INDEX_POINTER_ONLY' for i in clean)
    content_leads=len(clean)-index_pointers
    content_hosts={i['host'] for i in clean if i['source_role']!='PRIMARY_INDEX_POINTER_ONLY'}
    quality={'content_lead_count':content_leads,
             'official_index_pointers':index_pointers,
             'publication_dates_reported':dated,
             'publication_dates_missing':len(clean)-dated,
             'distinct_content_hosts':len(content_hosts),
             'single_publisher_content_warning':content_leads>1 and len(content_hosts)==1,
             'primary_documents_read':0,
             'independent_claim_corrobations':0,
             'readiness':'HOLD_NEEDS_PRIMARY_DOCUMENTS_AND_INDEPENDENT_CORROBORATION'}
    return {'version':'V8.45','research_quality':quality,'expected_free_providers':list(expected),
            'providers_without_status':[p for p in expected if p not in observed],
            'provider_coverage_complete':all(p in observed for p in expected),
            'status':'RESEARCH_LEADS_UNAPPROVED' if clean else 'HOLD_NO_PUBLIC_RESEARCH_LEADS',
            'research_mode':mode,'query':query,'leads':clean,'lead_count':len(clean),
            'duplicate_or_invalid_rows':rejected,'hosts_observed':hosts,'provider_sources_observed':providers,
            'provider_status':statuses,'primary_document_retrieval':'NOT_PERFORMED',
            'claims_independently_corroborated':False,'claim_verification':'NOT_PERFORMED',
            'source_family_independence':'NOT_ESTABLISHED_BY_HOST_COUNT',
            'identity_verified':False,'rights_cleared':False,'right_of_reply_documented':False,
            'editorial_approved':False,'publication':'FORBIDDEN',
            'real_queue_writes':0,'mp4':'NOT_REQUESTED',
            'release_gate':{'status':'HOLD','reason':'PUBLICATION_GATE_HOLD_claims_independently_corroborated'},
            'notes':['Metadata and URL validity do not prove a claim.',
                     'Different domains can syndicate the same original report.',
                     'Archived publisher sitemap pages are not a full historical search.',
                     'Cached negative provider results may lack their original failure category.',
                     'Each free provider is separately budgeted; a DEADLINE status does not prove a provider outage.',
                     'The historical flag does not widen the original GDELT 48-hour request.']}


def main(argv: list[str] | None=None) -> int:
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root',required=True,type=pathlib.Path)
    ap.add_argument('--output',required=True,type=pathlib.Path)
    ap.add_argument('--query',default='South Africa Auditor General public procurement accountability special audit report investigation')
    ap.add_argument('--channel',choices=('the_paper_trail','cold_joburg'),default='the_paper_trail')
    ap.add_argument('--archive-pages',type=int,default=6)
    ap.add_argument('--historical',action='store_true')
    ap.add_argument('--existing-leads',type=pathlib.Path)
    ap.add_argument('--allow-one-live-query',action='store_true')
    ap.add_argument('--include-official-indexes',action='store_true',help='opt-in two bounded official archive index lookups in addition to the original router; no article scraping')
    args=ap.parse_args(argv)
    root=args.root.resolve();output=args.output.resolve()
    if not root.is_dir() or not (root/'sources/search_router.py').is_file():
        ap.error('valid original DEV source root required')
    if output==root or root in output.parents:
        ap.error('report output must be outside the original DEV root')
    if not 3<=args.archive_pages<=16:
        ap.error('archive pages must be 3..16')
    if args.include_official_indexes and not args.allow_one_live_query:
        ap.error('official index network acquisition requires explicit live authorization')
    if args.allow_one_live_query and args.existing_leads:
        ap.error('choose either one live research query or offline existing leads')
    if not 8<=len(args.query.strip())<=280 or any(ord(c)<32 for c in args.query):
        ap.error('bounded printable research query required')
    if args.allow_one_live_query:
        purpose={'channel':args.channel,'publisher_context':True}
        if args.historical:
            purpose.update({'research_mode':'historical_deep_dive','archive_pages':args.archive_pages})
        router=SearchRouter(root,overrides={'ENABLE_STORY_LED_RESEARCH':True})
        rows=router.research_leads(args.query,purpose,stage='B',max_results=32)
        provider_status=list(router.last_report)
        index_status=[]
        if args.include_official_indexes:
            import os
            import time
            from .http_safe import SafeFetcher
            from .windows_tls import WindowsTLS
            # SafeFetcher enforces public DNS, pinned TLS, robots, maximum bytes, pacing and redirects.
            fetcher=SafeFetcher(root/'work/research/http',transport=WindowsTLS(root) if os.name=='nt' else None)
            def fetch_index(url):
                return fetcher.fetch_bytes(url,max_bytes=550_000,deadline=time.monotonic()+12,
                    allowed_types=('text/html','application/xhtml+xml'))[0]
            index_rows,index_status=discover_official_indexes(args.query,fetch_index)
            rows.extend(index_rows)
        report=build_review(rows,provider_status+index_status,mode='LIVE_OPT_IN_PROVIDER_QUERY',query=args.query)
        report['official_index_enrichment']='ATTEMPTED_METADATA_ONLY' if args.include_official_indexes else 'NOT_REQUESTED'
    else:
        rows=[];previous=[]
        if args.existing_leads:
            file=args.existing_leads.resolve()
            obj=json.loads(file.read_text(encoding='utf-8-sig'))
            if not isinstance(obj,dict) or not isinstance(obj.get('leads'),list):
                raise ValueError('EXISTING_LEADS_INVALID')
            rows=obj['leads']
            previous=obj.get('provider_status',[])
        report=build_review(rows,previous if isinstance(previous,list) else [],mode='OFFLINE_EXISTING_LEADS',query=args.query)
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    print('V845_STATUS='+report['status'])
    print('LEADS='+str(report['lead_count']))
    print('RELEASE=HOLD;QUEUE_WRITES=0;PUBLICATION=FORBIDDEN')
    print('REPORT='+str(output))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
