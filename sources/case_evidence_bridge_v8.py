"""V8.3 opt-in enrichment of the EXISTING visual acquisition engine.

Uses only sources.search_router.SearchRouter (the project's current provider,
cache, and quota policy). Search results remain *untrusted leads*: nothing
from this helper enters d['media_assets'] or receives source/claim confirmation.
The existing capture, rights guardian, and V8 storyboard gates remain decisive.
"""
from __future__ import annotations
import json
import time
import hashlib
from pathlib import Path
from typing import Mapping

from .existing_search_enrichment_v8 import enrich_with_existing_search

FLAG='case_evidence_search_v8_enabled'
MAX_QUERIES=12
MAX_RESULTS=3


def enabled(root, dossier=None):
    """An exact-true opt-in, scoped to the original visual config or dossier.

    No default enabling, and no production scheduler or provider changes.
    """
    if isinstance(dossier, Mapping) and dossier.get(FLAG) is True:
        return True
    path=Path(root)/'config'/'visual_acquisition.json'
    if not path.is_file():
        return False
    try:
        config=json.loads(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeError, ValueError, TypeError):
        return False
    return isinstance(config, dict) and config.get(FLAG) is True


def _round_robin(leads, max_total=8):
    """Prevent first chapter monopolizing the source-followup budget."""
    buckets={}
    for lead in leads:
        beat=str(lead.get('beat_id') or '')
        buckets.setdefault(beat, []).append(lead)
    selected=[]
    while buckets and len(selected)<max_total:
        for beat in list(buckets):
            selected.append(buckets[beat].pop(0))
            if not buckets[beat]: del buckets[beat]
            if len(selected)>=max_total: break
    return selected


def discover_leads(root,dossier,events,*,search_adapter=None,write_report=None):
    """Call existing SearchRouter with its unchanged (query, purpose, priority).

    Results are metadata only, and intentionally NEVER returned as render assets.
    An existing acquisition stage may later inspect, capture, verify and license
    those sources. This function does not download media, grant rights, or
    change a dossier's verified claims/source ids.
    """
    if not enabled(root,dossier):
        return {'status':'DISABLED_EXISTING_BEHAVIOR_UNCHANGED','leads':[],
                'production_ready':False,'rights_approved':False}
    if search_adapter is None:
        from .search_router import SearchRouter
        search_adapter=SearchRouter(root)
    def existing_search(query,limit):
        # No new engine or direct HTTP client. The existing router owns
        # provider choice, quotas, backoff, cache and failure semantics.
        rows=search_adapter.search(query,'visual_reference','B')
        if not isinstance(rows,(list,tuple)):
            raise ValueError('EXISTING_ROUTER_RETURNED_NON_SEQUENCE')
        normalized=[]
        for row in rows[:limit]:
            if not isinstance(row, Mapping): continue
            normalized.append({**row,'url':row.get('canonical_url') or row.get('url')})
        return normalized
    report=enrich_with_existing_search(dossier,existing_search,
            enabled=True,max_queries=MAX_QUERIES,results_per_query=MAX_RESULTS,per_beat=2)
    report['selected_followup_leads']=_round_robin(report['leads'],8)
    report['status_label']='RESEARCH_ONLY_NOT_LICENSED_OR_CASE_VERIFIED'
    report['production_ready']=False
    report['rights_approved']=False
    report['native_render_verified']=False
    report['followup_required']='EXISTING_ARTICLE_CAPTURE_CASE_IDENTITY_RIGHTS_REVIEW'
    if write_report is not None:
        write_report(report)
    events.append({'stage':'v8_case_evidence_discovery','status':report['status'],
        'queries_attempted':report.get('queries_attempted',0),
        'leads':report.get('distinct_public_urls',0),
        'router_errors':report.get('callback_errors',0),
        'render_assets_promoted':0})
    return report


def record_leads(root,dossier,events,*,article_image_fetch=None):
    """Read-safe use from visual_acquisition.acquire's existing retry path.

    A search exception is accounted as an event. On an exception the existing
    asset and rights pipeline must not be weakened to fabricate completion.
    """
    try:
        root=Path(root)
        from newsroom.common import scoped,write_json
        directory=scoped(root,'work/visual_acquisition/'+dossier['topic_id'])
        directory.mkdir(parents=True,exist_ok=True)
        def save(r):
            write_json(directory/'v8_case_evidence_search_leads.json',r)
        report=discover_leads(root,dossier,events,write_report=save)
        # The original article_images() owns HTML/image fetching, SafeFetcher,
        # robots policies and byte limits. This review pool is NOT inserted
        # into the dossier's eligible 'source_assets' or render input list.
        pending=[]
        if article_image_fetch is not None and report.get('selected_followup_leads'):
            leads=report['selected_followup_leads'][:8]
            for lead in leads:
                if not isinstance(lead,dict): continue
                pending.append({'source_id':'V8_UNVERIFIED_LEAD_'+hashlib.sha256((str(lead['url'])+'|'+str(lead.get('beat_id'))).encode()).hexdigest()[:20],
                    'url':lead['url'],'outlet':lead.get('outlet') or 'Discovered source',
                    'v8_beat_id':lead.get('beat_id'),
                    'status':'UNVERIFIED_SEARCH_LEAD'})
            if pending:
                candidates=article_image_fetch({**dossier,'sources':pending,'claims':[]},time.time()+35)
                receipts=[]
                seen=set()
                for asset in candidates if isinstance(candidates,list) else []:
                    if not isinstance(asset,dict):continue
                    sha=asset.get('sha256')
                    if not sha or sha in seen:continue
                    seen.add(sha)
                    receipts.append({'id':asset.get('id'),'path':asset.get('path'),
                        'sha256':sha,'source_page':asset.get('source_page'),
                        'case_identity_verified':False,'rights_approved':False,
                        'eligible_for_render':False,'status':'REVIEW_CANDIDATE_ONLY'})
                write_json(directory/'v8_case_evidence_review_candidates.json',{
                    'status':'HOLD_REVIEW_AND_LICENSE_REQUIRED',
                    'candidate_count':len(receipts),'candidates':receipts,
                    'notes':'Source discovery and local inspection are not rights approval or claim verification.'})
                events.append({'stage':'v8_case_evidence_candidates','status':'CAPTURED_FOR_REVIEW_ONLY',
                    'candidate_count':len(receipts),'render_assets_promoted':0})
        return report
    except Exception as exc:
        events.append({'stage':'v8_case_evidence_discovery','status':'HOLD_SEARCH_ERROR',
            'reason':type(exc).__name__,'render_assets_promoted':0})
        return {'status':'HOLD_SEARCH_ERROR','leads':[],'production_ready':False,
            'rights_approved':False}
