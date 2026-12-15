"""Channel-specific opportunities and deterministic beat-to-evidence contracts."""
import re
from newsroom.common import digest
from .claim_assessment import channel_eligible,wording

MODES={'NATIVE_EVIDENCE_GRAPHIC','STILL_FRAME_KEN_BURNS','TACTICAL_FREEZE_ANALYZE','DIRECT_EXCERPT'}

def opportunity_map(dossier):
    opportunities=[];seen=set();assets=dossier.get('media_assets',[])
    groups=dossier.get('claim_groups') or [[c['claim_id'] for c in dossier['claims']]]
    claims={c['claim_id']:c for c in dossier['claims']}
    for ids in groups:
        if not ids or not set(ids)<=set(claims):continue
        rows=[claims[c] for c in ids]
        ordered=sorted(('klippingsa','the_paper_trail','cold_joburg'),key=lambda ch:-dossier.get('editorial_value_score',{}).get('channel_fit',{}).get(ch,{}).get('score',0))
        for channel in ordered:
            fit=dossier.get('editorial_value_score',{}).get('channel_fit',{}).get(channel,{}).get('score',0)
            eligible,_=channel_eligible(rows,channel)
            if not eligible or fit<40:continue
            matched=[a for a in assets if set(a.get('claim_ids',ids)) & set(ids)]
            # Other YouTubers are source material for KlippingSA. Elsewhere,
            # explicit reference necessity is required; prefer native evidence graphics.
            usable=[a for a in matched if channel=='klippingsa' or not a.get('other_youtuber') or a.get('reference_needed') is True]
            clips=[a for a in usable if a.get('kind')=='video' and a.get('path')]
            mode='DIRECT_EXCERPT' if channel=='klippingsa' and clips else 'NATIVE_EVIDENCE_GRAPHIC'
            if channel=='klippingsa' and not clips:continue
            angle=('What the speaker actually said' if channel=='klippingsa' else 'Follow the documented money' if channel=='the_paper_trail' else 'What the evidence establishes')
            windows=[]
            for asset in clips:
                for cid in ids:
                    span=asset.get('claim_windows',{}).get(cid) or claims[cid].get('source_span')
                    if span and 0<=float(span[0])<float(span[1]):
                        windows.append({'media_id':asset.get('id') or asset.get('asset_id'),'start':float(span[0]),'end':float(span[1])})
            if channel=='klippingsa' and len(groups)>1 and not windows:continue
            signature=digest(['clips',windows or [a.get('sha256') or a.get('id') for a in clips]]) if clips and mode=='DIRECT_EXCERPT' else digest([sorted(claims[c]['text'].casefold() for c in ids),angle])
            if signature in seen:continue
            seen.add(signature)
            opportunities.append({'opportunity_id':'O'+signature[:18],'target_channel':channel,'output_tier':1 if channel=='klippingsa' else 3,
                'aspect_ratio':'9:16' if channel=='klippingsa' else '16:9','editorial_angle':angle,
                'core_viewer_question':angle+'?', 'required_claim_ids':ids,
                'candidate_media_ids':[a.get('id') or a.get('asset_id') for a in usable],
                'source_windows':windows,
                'rights_treatment_mode':mode,'dedup_signature':signature,'needs_human_review':mode=='DIRECT_EXCERPT' or any(c['named_person_risk'] for c in rows)})
            break  # A claim group is routed once; do not duplicate it into every channel.
    return opportunities

def beat_ledger(dossier,opportunity):
    claims={c['claim_id']:c for c in dossier['claims']};beats=[]
    for i,cid in enumerate(opportunity['required_claim_ids']):
        c=claims[cid]
        beats.append({'beat_id':'B'+str(i+1).zfill(3),'claim_ids':[cid],'text':wording(c),
            'evidence_asset_ids':['native:'+cid] if opportunity['rights_treatment_mode']=='NATIVE_EVIDENCE_GRAPHIC' else opportunity['candidate_media_ids'],
            'source_ids':c['supporting_evidence_ids'],'wording_mode':c['wording_mode']})
    return beats

def validate_beats(dossier,beats,assets):
    claims={c['claim_id']:c for c in dossier['claims']};known={a.get('id') or a.get('asset_id'):a for a in assets};issues=[]
    if not beats:issues.append('NO_EVIDENCE_BEATS')
    for beat in beats:
        ids=beat.get('claim_ids',[]);evidence=beat.get('evidence_asset_ids',[])
        if not ids or not set(ids)<=set(claims):issues.append('ORPHAN_CLAIM');continue
        if not evidence or not set(evidence)<=set(known):issues.append('MISSING_BEAT_EVIDENCE')
        for identity in evidence:
            asset=known.get(identity,{})
            if asset.get('placeholder') or asset.get('debug') or asset.get('status')=='PLANNED':issues.append('PLACEHOLDER_OR_DEBUG_ASSET')
            if not asset.get('sha256') or not asset.get('path'):issues.append('MATERIALIZED_EVIDENCE_REQUIRED')
        if dossier.get('narrative_version'):
            if beat.get('wording_mode')!='REVIEWED_ORIGINAL_NARRATIVE':issues.append('NARRATIVE_REVIEW_REQUIRED')
        elif beat.get('text')!=' '.join(wording(claims[c]) for c in ids):issues.append('WORDING_OR_RESPONSE_MISMATCH')
        if re.search(r'\b(?:lorem ipsum|debug|placeholder|todo)\b',beat.get('text',''),re.I):issues.append('PLACEHOLDER_OR_DEBUG_TEXT')
    return {'status':'HOLD' if issues else 'PASS','issues':sorted(set(issues))}
