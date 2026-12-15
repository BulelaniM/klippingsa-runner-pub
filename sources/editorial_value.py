"""Versioned deterministic screening hints; never evidence or truth judgments."""
import re
import time
import urllib.parse
from .core import epoch

CHANNEL_TERMS={
    'the_paper_trail':r'\b(tender|procurement|budget|tax|sars|treasury|audit|municipal|company|companies|corruption|rand|billion|million|siu)\b',
    'cold_joburg':r'\b(murder|missing|crime|police|saps|npa|trial|court|witness|investigation|robbery|kidnapp\w*|sentenc\w*)\b',
    'klippingsa':r'\b(podcast|interview|speaker|debate|reaction|said|says|speech|episode|highlights)\b'}
SA=r'\b(south afric\w*|mzansi|johannesburg|joburg|gauteng|cape town|durban|pretoria|limpopo|mpumalanga|saps|sars|eskom|transnet|siu)\b'

def part(value,reason,**extra):return {'score':max(0,min(100,int(value))),'reason':reason,**extra}

def editorial_value_score(items,now=None):
    now=time.time() if now is None else now
    text=' '.join(str(row.get(k) or '') for row in items for k in ('title','snippet'))
    lower=text.lower()
    matches=len(set(re.findall(SA,lower)))
    relevance=part(min(100,40+20*matches) if matches else 0,'SA_TEXT_MATCH' if matches else 'NO_EXPLICIT_SA_CONTEXT')
    official_za=any((urllib.parse.urlsplit(r.get('canonical_url') or r.get('url','')).hostname or '').lower().endswith('.gov.za') for r in items)
    if official_za and relevance['score']<80:relevance=part(80,'SOUTH_AFRICAN_GOVERNMENT_DOMAIN')
    entities=set(re.findall(r'\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3}\b',text))
    amounts=set(re.findall(r'\bR\s?\d[\d,.]*(?:\s*(?:million|billion))?|\b\d[\d,.]*\s+rand\b',text,re.I))
    courts=set(re.findall(r'\b(?:high court|constitutional court|magistrate\w*|case\s+(?:no\.?\s*)?\d[\w/.-]*|commission|tribunal)\b',lower))
    dates=set(re.findall(r'\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}\s+(?:January|February|March|April|May|June|July|August|September|October|November|December)\b',text,re.I))
    density=part(min(100,len(entities)*10+len(amounts)*20+len(courts)*20+len(dates)*15),'TEXT_EVIDENCE_MARKERS_NOT_VERIFICATION',
        counts={'named_entity_markers':len(entities),'rand_amounts':len(amounts),'court_markers':len(courts),'dates':len(dates)})
    # Available media metadata helps feasibility; never assigns rights approval.
    video=any(r.get('kind')=='video' for r in items)
    document=any(re.search(r'\b(court|report|statement|document|budget|audit)\b',str(r.get('title','')),re.I) for r in items)
    visuals=part(70 if document else 60 if video else 35,'DOCUMENT_GRAPHIC_POSSIBLE' if document else 'VIDEO_LEAD_RIGHTS_UNVERIFIED' if video else 'NATIVE_GRAPHIC_RESEARCH_REQUIRED')
    dates_known=[epoch(r.get('published_at')) for r in items];dates_known=[x for x in dates_known if x is not None]
    if any(r.get('archival_status')=='ARCHIVAL_RESURFACED' for r in items):
        fresh=part(10,'ARCHIVAL_RESURFACED')
    elif not dates_known:fresh=part(20,'PUBLISH_DATE_UNKNOWN')
    elif any(x>now+300 for x in dates_known):fresh=part(0,'FUTURE_DATE_UNTRUSTED')
    else:
        # Use oldest known date conservatively; date recency is not event-date verification.
        age=max(0,now-min(dates_known))/86400
        fresh=part(90 if age<=2 else 60 if age<=7 else 30 if age<=30 else 10,'PUBLISH_RECENCY_ONLY_EVENT_DATE_UNVERIFIED')
    tier=2 if document else 3 if video else 4
    cost=part({2:80,3:60,4:40}[tier],'RELATIVE_COST_HEURISTIC_NOT_PROVIDER_PRICE',tier=tier)
    fits={}
    for channel,pattern in CHANNEL_TERMS.items():
        count=len(set(re.findall(pattern,lower)))
        fits[channel]=part(min(100,20+count*20+(20 if channel=='klippingsa' and video else 0)) if count or (channel=='klippingsa' and video) else 10,
            'CHANNEL_TOPIC_MARKERS' if count else 'VIDEO_FORMAT_ONLY' if channel=='klippingsa' and video else 'LOW_CHANNEL_MATCH')
    scores={channel:round(.25*relevance['score']+.25*fit['score']+.20*density['score']+
        .10*visuals['score']+.15*fresh['score']+.05*cost['score'],2) for channel,fit in fits.items()}
    return {'version':1,'sa_relevance':relevance,'channel_fit':fits,'evidence_density':density,
        'visual_feasibility':visuals,'freshness_integrity':fresh,'estimated_cost_tier':cost,
        'per_channel_score':scores,'evidence_policy':'SCREENING_HINT_ONLY_NOT_VERIFICATION'}
