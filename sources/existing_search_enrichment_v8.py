"""V8.1 additive research enrichment for the EXISTING SA Viral Bot search engine.

No HTTP client, browser, search provider, downloader, media renderer, or rights
approval is created here. The caller supplies its EXISTING search callable.
This opt-in module produces *untrusted research leads*, never render assets.
It must not be wired to the real acquisition engine without verified interface
contracts and the existing rights-guardian/asset-provenance path.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass
import ipaddress
import re
from typing import Any, Callable, Mapping
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_TRACKING = frozenset({'fbclid', 'gclid', 'msclkid', 'mc_cid', 'mc_eid', 'igshid', 'ref_src'})
_WORD = re.compile(r"[^\w\s.\-']+", re.UNICODE)


def _clean(value: Any, limit: int = 160) -> str:
    s = str(value or '') if isinstance(value, (str, int, float)) else ''
    s = _WORD.sub(' ', s)
    return ' '.join(s.split())[:limit].strip()


def _entities(obj: Mapping) -> list[str]:
    vals = []
    for k in ('case_entities', 'named_entities', 'entities', 'people', 'organisations', 'organizations'):
        for e in (obj.get(k) or []) if isinstance(obj.get(k), (list, tuple)) else []:
            v = _clean(e.get('name') if isinstance(e, Mapping) else e, 70)
            if len(v) > 2 and v.lower() not in {x.lower() for x in vals}:
                vals.append(v)
    return vals[:5]


def safe_public_url(raw: Any) -> str | None:
    if not isinstance(raw, str) or len(raw) > 3000 or '\\' in raw or any(ord(c)<32 for c in raw):
        return None
    try:
        p = urlsplit(raw.strip())
        if p.scheme.lower() not in ('https','http') or not p.hostname or p.username or p.password:
            return None
        host = p.hostname.lower().rstrip('.')
        if host in ('localhost', 'localhost.localdomain') or host.endswith(('.local', '.internal')):
            return None
        try:
            addr=ipaddress.ip_address(host)
            if not addr.is_global:
                return None
        except ValueError:
            pass
        if '.' not in host:
            return None
        port = p.port
        netloc = host if port is None else f'{host}:{port}'
        query = urlencode(sorted((k,v) for k,v in parse_qsl(p.query,keep_blank_values=True)
            if k.lower() not in _TRACKING and not k.lower().startswith('utm_')))
        return urlunsplit((p.scheme.lower(),netloc,p.path or '/',query,''))
    except (ValueError, AttributeError):
        return None


def _case_seed(dossier: Mapping, beat: Mapping) -> str:
    beat_entities = _entities(beat)
    core = beat_entities or _entities(dossier)
    if core:
        return ' '.join(core[:2])
    title = _clean(dossier.get('title') or dossier.get('topic') or '', 95)
    headline = _clean(beat.get('headline'), 60)
    return title or headline



# V8.11: archive-aware query and relevance planning inside the EXISTING engine.
# No provider/API changes; source discoveries remain review-only.
def research_mode(dossier: Mapping) -> str:
    explicit=str(dossier.get('research_mode') or '').strip().lower()
    if explicit in {'deep_dive','archival','archive','historical','historical_deep_dive'}:
        return 'historical_deep_dive'
    if explicit in {'recent','discovery','breaking','recent_discovery'}:
        return 'recent_discovery'
    channel=str(dossier.get('target_channel') or '').strip().lower().replace('_',' ')
    if channel in {'paper trail','cold joburg'} and dossier.get('narrative_version'):
        return 'historical_deep_dive'
    return 'recent_discovery'


_CASE_STOP = frozenset({'latest','news','south','africa','story','report','source','court',
    'official','document','review','investigation','investigating','case','original',
    'photograph','photo','video','reporting','statement','record','update','archive',
    'earlier','history','preservation','order','claim','claims','context','fraud'})


def _case_match(dossier: Mapping, beat: Mapping, row: Mapping, url: str) -> bool:
    """Conservative relevance screen, NEVER fact, identity or rights verification."""
    from urllib.parse import unquote
    p=urlsplit(url)
    blob=' '.join((str(row.get('title') or ''),str(row.get('snippet') or ''),
                   unquote(p.path.replace('-', ' ')).replace('_',' '))).casefold()
    words=set(re.findall(r'[a-z0-9]+',blob))
    groups=[]
    for entity in _entities(dossier)+_entities(beat):
        tokens=[x for x in re.findall(r'[a-z0-9]+',entity.casefold()) if x not in _CASE_STOP and len(x)>2]
        if len(tokens)>=2:groups.append(set(tokens))
    if any(g.issubset(words) for g in groups):return True
    # An article may omit the named individual but discuss a well-defined
    # institution/case event; require >=2 distinctive headline/title anchors.
    seed=' '.join((str(dossier.get('story_identity_title') or dossier.get('title') or ''),
                   str(beat.get('headline') or ''))).casefold()
    anchors={w for w in re.findall(r'[a-z0-9]+',seed) if len(w)>3 and w not in _CASE_STOP}
    return len(anchors & words)>=2


def build_queries(dossier: Mapping, *, per_beat: int = 4) -> list[dict]:
    """Construct bounded, source-oriented queries from existing reviewed beats.

    Each query is a research lead only. Its source/claim ids are references back
    to the dossier; they are NOT evidence that results independently verify them.
    """
    if not isinstance(dossier, Mapping):
        raise TypeError('dossier must be a mapping')
    per_beat = max(1,min(int(per_beat),5))
    result=[]
    beats=dossier.get('beats') or []
    if not isinstance(beats,list):
        return []
    for i, beat in enumerate(beats[:40]):
        if not isinstance(beat,Mapping) or not beat.get('beat_id'):
            continue
        seed = _case_seed(dossier,beat)
        headline = _clean(beat.get('headline'),70)
        if len(seed)<4:
            continue
        seeds=[f'{seed} official statement document', f'{seed} original photograph video source',
               f'{seed} {headline} court record' if headline else f'{seed} source documents',
               f'{seed} {headline} reported footage' if headline else f'{seed} reporting footage',
               f'{seed} primary source evidence']
        if research_mode(dossier)=='historical_deep_dive':
            # Historical relevance is NOT limited to the last 30 days.
            # Balanced, bounded terms seek an origin, primary record and
            # case footage without changing the existing provider quotas.
            seeds=[f'{seed} case origins historical reporting archive',
                   f'{seed} {headline} original photograph video source' if headline else f'{seed} archival photographs footage',
                   f'{seed} original judgement court record earlier investigation',
                   f'{seed} response correction right of reply updated developments',
                   f'{seed} investigative chronology source documents']
        seen=set()
        for q in seeds:
            q=_clean(q,180)
            key=q.casefold()
            if key in seen:
                continue
            seen.add(key)
            result.append({'beat_id':str(beat['beat_id'])[:90], 'beat_index':i+1,
                'query':q,'related_dossier_source_ids':[str(s)[:100] for s in (beat.get('source_ids') or [])[:12]],
                'related_dossier_claim_ids':[str(s)[:100] for s in (beat.get('claim_ids') or [])[:12]],
                'lead_only':True})
            if len(seen)>=per_beat:
                break
    return result


@dataclass(frozen=True)
class DiscoveryReport:
    status: str
    enabled: bool
    queries_planned: int
    queries_attempted: int
    callback_errors: int
    results_seen: int
    distinct_public_urls: int
    leads: list[dict]
    warnings: list[str]
    production_ready: bool = False
    rights_approved: bool = False
    native_render_verified: bool = False


def enrich_with_existing_search(
    dossier: Mapping,
    existing_search: Callable[[str,int],list[Mapping]] | None,
    *, enabled: bool = False, max_queries: int = 20,
    results_per_query: int = 4, per_beat: int = 4,
) -> dict:
    """Call the user's EXISTING search adapter; generate safely labelled leads.

    Expected callback signature: (query, limit) -> sequence of mappings.
    This is a candidate seam, NOT a claim that the user's live engine already
    exposes this exact signature. No direct network/media operations occur here.
    """
    if not enabled:
        return asdict(DiscoveryReport('DISABLED_EXISTING_BEHAVIOR_UNCHANGED',False,0,0,0,0,0,[],[]))
    if not callable(existing_search):
        return asdict(DiscoveryReport('HOLD_EXISTING_SEARCH_CALLBACK_UNAVAILABLE',True,0,0,0,0,0,[],
                        ['Use verified original visual_acquisition search callable; do not create parallel provider.']))
    max_queries=max(0,min(int(max_queries),100))
    results_per_query=max(1,min(int(results_per_query),12))
    planned=build_queries(dossier,per_beat=per_beat)
    mode=research_mode(dossier)
    beats={str(b.get('beat_id')):b for b in dossier.get('beats',[]) if isinstance(b,Mapping)}
    leads=[]; seen=set(); attempted=0; errors=0; observed=0; warnings=[]
    relevance_rejected=0
    for q in planned[:max_queries]:
        attempted+=1
        try:
            rows=existing_search(q['query'], results_per_query)
            if not isinstance(rows,(list,tuple)):
                raise ValueError('EXISTING_CALLBACK_MUST_RETURN_LIST_OR_TUPLE')
        except Exception as exc:
            errors+=1
            warnings.append('SEARCH_ERROR beat='+q['beat_id']+' type='+type(exc).__name__)
            continue
        for row in rows[:results_per_query]:
            observed+=1
            if not isinstance(row, Mapping):
                continue
            url=safe_public_url(row.get('url') or row.get('source_page'))
            if not url or url in seen:
                continue
            if mode=='historical_deep_dive' and not _case_match(dossier,beats.get(q['beat_id'],{}),row,url):
                relevance_rejected+=1
                continue
            seen.add(url)
            leads.append({
                'url':url, 'title':_clean(row.get('title'),180),
                'outlet':_clean(row.get('outlet') or row.get('source'),100),
                'beat_id':q['beat_id'], 'query':q['query'],
                'related_dossier_source_ids':q['related_dossier_source_ids'],
                'related_dossier_claim_ids':q['related_dossier_claim_ids'],
                'discovery_status':'LEAD_UNVERIFIED',
                'rights_status':'PENDING_EXISTING_RIGHTS_GUARDIAN',
                'case_identity_verified':False,
                'media_sha256':None,
                'published_at':row.get('published_at') if isinstance(row.get('published_at'),str) else None,
                'event_date':row.get('event_date') if isinstance(row.get('event_date'),str) else None,
                'relevance_screen':'METADATA_MATCH_REVIEW_REQUIRED' if mode=='historical_deep_dive' else 'NOT_SCREENED',
                'eligible_for_render':False,
                'permission_to_download_or_publish':False,
            })
    if attempted==0:
        status='HOLD_NO_QUERIES_OR_BUDGET'
    elif errors and not leads:
        status='HOLD_SEARCH_ERRORS_NO_LEADS'
    elif leads:
        status='RESEARCH_LEADS_FOUND_AWAITING_EXISTING_ACQUISITION_AND_RIGHTS_REVIEW'
    else:
        status='HOLD_NO_VALID_PUBLIC_LEADS'
    if errors:
        warnings.append('CALLBACK_FAILURES_MUST_BE_INVESTIGATED')
    if relevance_rejected:
        warnings.append('LOW_RELEVANCE_HITS_EXCLUDED_FROM_FOLLOWUP')
    report=asdict(DiscoveryReport(status,True,len(planned),attempted,errors,observed,len(leads),leads,warnings))
    report['research_mode']=mode
    report['metadata_relevance_rejected']=relevance_rejected
    report['historical_source_date_gate_verified']=False  # original core 30-day bound not yet changed
    return report
