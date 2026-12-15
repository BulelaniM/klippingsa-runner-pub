"""News-first incident leads, without download or implied ownership."""
from newsroom.common import digest,public_link,utc

HINTS=('caught on camera','cctv','dashcam','public cctv release','clip shared by','court records')

def discover(engine,query,*,enabled=False,hours=48,limit=20,deadline_s=15):
    if not enabled:return {'items':[],'status':'disabled','provider_calls':0}
    return engine.search_all(query+' (CCTV OR dashcam OR "caught on camera" OR "court records")',hours,limit,deadline_s)

def locate(dossier,metadata=None):
    metadata=metadata or {};result=[]
    for claim in dossier.get('claims',[]):
        text=claim['text'].lower()
        if not any(word in text for word in HINTS):continue
        source=next((s for s in dossier['sources'] if s['source_id'] in claim['source_ids']),None)
        if not source:continue
        meta=metadata.get(claim['claim_id'],{})
        known_primary={s['url'] for s in dossier['sources'] if s.get('primary_source_verified') is True}
        authoritative=[s for s in meta.get('origin_candidates',[]) if s.get('authoritative') is True and s.get('url') in known_primary and public_link(s.get('url')) and s.get('published_at')]
        earliest=min(authoritative,key=lambda s:s['published_at']) if authoritative else None
        flags=list(meta.get('safety_flags',[]))
        verified_time=meta.get('incident_time_verified') if meta.get('time_evidence_claim_id') in [c['claim_id'] for c in dossier['claims'] if c['state']=='confirmed'] else None
        if verified_time and not any(c['claim_id']==meta.get('time_evidence_claim_id') and str(verified_time) in c['text'] for c in dossier['claims']):verified_time=None
        if meta.get('incident_time_claimed') and verified_time and meta['incident_time_claimed']!=verified_time:flags.append('WRONG_DATE_OR_RESURFACED_FOOTAGE')
        location=meta.get('location_verified') if meta.get('location_evidence_claim_id') in [c['claim_id'] for c in dossier['claims'] if c['state']=='confirmed'] else None
        if location and not any(c['claim_id']==meta.get('location_evidence_claim_id') and str(location).casefold() in c['text'].casefold() for c in dossier['claims']):location=None
        result.append({'incident_id':digest([dossier['topic_id'],claim['claim_id']])[:20],
            'dossier_id':dossier['topic_id'],'incident_claim_ids':[claim['claim_id']],
            'source_page_url':earliest['url'] if earliest else source['url'],
            'media_url':meta.get('media_url') if public_link(meta.get('media_url')) else None,
            'original_uploader':earliest.get('uploader') if earliest else meta.get('uploader'),
            'claimed_owner':meta.get('claimed_owner'),'owner_verification':'unverified',
            'incident_time_claimed':meta.get('incident_time_claimed'),'incident_time_verified':verified_time,
            'location_claimed':meta.get('location_claimed'),'location_verified':location,
            'location_confidence':1 if location else 0,'incident_category':meta.get('incident_category','public_interest_lead'),
            'safety_flags':flags,'rights_status':'unknown','allowed_use':'LINK_ONLY',
            'evidence_refs':claim['source_ids'],'metadata_retrieved_at':utc(),
            'earliest_identifiable_source_is_not_copyright_owner':True})
    return result
