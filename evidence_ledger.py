"""Immutable joins between actual dossier claims, sources, beats and visuals."""
import copy
import re
from newsroom.common import digest,immutable,public_link

DISPLAY={'confirmed':'CONFIRMED_FACT','reported':'REPORTED_CLAIM','alleged':'ATTRIBUTED_ALLEGATION','unverified':'UNVERIFIED_RUMOUR'}
PLACEHOLDERS={'individual','consequence','organization','narrator','unidentified speaker','wait, what?'}

def amounts(text):
    return [{'original_text':m.group(0),'currency':'ZAR' if m.group(1).upper() in {'R','ZAR'} else 'USD' if m.group(1).upper() in {'$','USD','US$'} else m.group(1).upper(),
             'converted':False} for m in re.finditer(r'(?<!\w)(US\$|USD|ZAR|R|\$|EUR|GBP)\s*\d[\d,.]*(?:\s*(?:million|billion|m|bn))?',text,re.I)]

def build(dossier,directory=None):
    from sources.dossier import validate_dossier
    validate_dossier(dossier)
    sources={s['source_id']:s for s in dossier.get('sources',[])}
    claims={};beats={}
    for row in dossier.get('claims',[]):
        cid=row.get('claim_id'); refs=row.get('source_ids',[]);status=row.get('state')
        if not cid or cid in claims or status not in DISPLAY or not refs or not set(refs)<=set(sources):raise ValueError('CLAIM_REFERENCE_INVALID')
        if any(not public_link(sources[r].get('url')) for r in refs):raise ValueError('SOURCE_URL_INVALID')
        claims[cid]={'claim_id':cid,'text':row['text'],'status':status,'display_label':DISPLAY[status],
                     'primary_attribution_entity':row.get('named_accuser') or row.get('attribution'),
                     'source_ids':refs,'sources':[{'source_id':r,'url':sources[r]['url'],
                         'published_at':sources[r].get('published_at'),'independence_group':sources[r].get('corroboration_family'),
                         'body_excerpt':sources[r].get('article_excerpt',''),
                         'body_verified':sources[r].get('verified_article_body') is True,
                         'document_anchor':row.get('document_anchor')} for r in refs],
                     'amounts':amounts(row['text']),'right_of_reply':copy.deepcopy(row.get('right_of_reply')),
                     'relationships':[copy.deepcopy(r) for r in row.get('relationships',[]) if r.get('source_ids')
                         and set(r['source_ids'])<=set(refs) and r.get('source_text')==row['text']],
                     'scope':'source_statement' if row.get('confirmation_basis') else 'underlying_claim'}
    for row in dossier.get('beats',[]):
        bid=row.get('story_beat_id') or row.get('beat_id');ids=row.get('claim_ids',[])
        if not bid or bid in beats or not ids or not set(ids)<=set(claims):raise ValueError('BEAT_CLAIM_REFERENCE_INVALID')
        beats[bid]={'beat_id':bid,'claim_ids':list(ids),'source_ids':sorted({s for cid in ids for s in claims[cid]['source_ids']})}
    ledger={'schema_version':1,'dossier_id':dossier['topic_id'],'dossier_sha256':digest(dossier),
            'claims':claims,'beats':beats,'entities':copy.deepcopy(dossier.get('entities',[])),
            'corrections':copy.deepcopy(dossier.get('corrections',[])),
            'risk_flags':copy.deepcopy(dossier.get('risk_flags',[])),
            'factual_verification':'preserves_dossier_status_not_independent_verification'}
    if directory:ledger['artifact']=immutable(directory,'evidence_ledger',ledger)
    return ledger

def build_render_claims(items,root,output_path):
    """Write a hard-gated narration/visual claim ledger before video encoding."""
    import json
    from pathlib import Path
    root=Path(root).resolve(); output_path=Path(output_path)
    dossier_ids={str(i.get('dossier_id')) for i in items if i.get('dossier_id')}
    if not dossier_ids:return None
    if len(dossier_ids)!=1:raise ValueError('RENDER_CLAIM_LEDGER_MULTIPLE_DOSSIERS')
    dossier_id=next(iter(dossier_ids)); dossier_path=root/'dossiers'/(dossier_id+'.json')
    if not dossier_path.is_file():raise ValueError('RENDER_CLAIM_LEDGER_DOSSIER_MISSING')
    dossier=json.loads(dossier_path.read_text(encoding='utf-8')); ledger=build(dossier)
    claims=ledger['claims']; beats=ledger['beats']; source_rows={s['source_id']:s for s in dossier.get('sources',[])}
    rows=[]; covered=set()
    norm=lambda value:re.sub(r'\s+',' ',str(value or '')).strip().casefold()
    for index,item in enumerate(items):
        text=str(item.get('narration') or item.get('text') or '').strip()
        if not text:continue
        ids=list(item.get('claim_ids') or [])
        if not item.get('dossier_id') and not item.get('beat_id') and not ids:
            # Channel branding/outro copy is not a story claim.
            continue
        beat_ids=item.get('source_beat_ids') or ([item.get('beat_id')] if item.get('beat_id') else [])
        if not ids or not set(ids)<=set(claims):raise ValueError('RENDER_CLAIM_LEDGER_NARRATION_UNMAPPED')
        mapped={cid for bid in beat_ids if bid in beats for cid in beats[bid]['claim_ids']}
        if beat_ids and (len(mapped)==0 or not set(ids)<=mapped):
            raise ValueError('RENDER_CLAIM_LEDGER_BEAT_MAPPING_INVALID')
        # Require every narrated sentence to be copied from one of its reviewed
        # claim records. New paraphrases need a fresh evidence review upstream.
        remaining=norm(text)
        for cid in ids:
            remaining=remaining.replace(norm(claims[cid]['text']),'')
            for sentence in __import__('sources.story_identity',fromlist=['sentences']).sentences(claims[cid]['text']):
                remaining=remaining.replace(norm(sentence),'')
        if remaining.strip(' .?!;:,\"\'’”'):
            raise ValueError('RENDER_CLAIM_LEDGER_UNSUPPORTED_NARRATION_TEXT')
        for cid in ids:
            claim=claims[cid]; covered.add(cid)
            for source in claim['sources']:
                source_row=source_rows[source['source_id']]
                excerpt=next((x.get('text') for x in claim.get('supporting_excerpts',[])
                              if x.get('source_id')==source['source_id'] and x.get('text')),
                             source_row.get('article_excerpt') or '')
                if not source.get('url') or not excerpt:
                    raise ValueError('RENDER_CLAIM_LEDGER_SOURCE_ANCHOR_MISSING')
                rows.append({'output_item_index':index,'claim_id':cid,'claim':claim['text'],
                    'source_url':source['url'],'paragraph_or_page':excerpt,
                    'source_id':source['source_id'],'claim_status':claim['status']})
    visual_rows=[]
    for index,item in enumerate(items):
        overlay=str(item.get('overlay_text') or '').strip()
        if overlay and item.get('dossier_id') and not item.get('owner_channel_production_text'):
            ids=list(item.get('claim_ids') or [])
            if not ids or not set(ids)<=set(claims):
                raise ValueError('RENDER_CLAIM_LEDGER_OVERLAY_UNMAPPED')
            for cid in ids:
                claim=claims[cid]
                for source in claim['sources']:
                    source_row=source_rows[source['source_id']]
                    excerpt=source_row.get('article_excerpt') or ''
                    if not source.get('url') or not excerpt or norm(overlay) not in norm(claim['text']+' '+excerpt):
                        raise ValueError('RENDER_CLAIM_LEDGER_OVERLAY_TEXT_UNSUPPORTED')
                    visual_rows.append({'output_item_index':index,'asset_id':'overlay_text_'+str(index),
                        'claim_id':cid,'claim':claim['text'],'source_url':source['url'],
                        'paragraph_or_page':excerpt,'source_id':source['source_id'],
                        'on_screen_text_tokens':[overlay],'mapping_basis':'EXACT_OVERLAY_SOURCE_TEXT'})
        for visual in item.get('visuals',[]):
            asset=visual.get('original_asset') or {}
            if asset.get('asset_type') not in {'evidence_card','procedural_graphic'}:
                continue
            metadata=asset.get('graphic_metadata') or {}
            ids=list(asset.get('claim_ids') or metadata.get('claim_ids') or item.get('claim_ids') or [])
            if not ids or not set(ids)<=set(item.get('claim_ids') or []) or not set(ids)<=set(claims):
                raise ValueError('RENDER_CLAIM_LEDGER_VISUAL_UNMAPPED')
            tokens=metadata.get('text_tokens') or []
            if not tokens or not all(isinstance(token,str) and token.strip() for token in tokens):
                raise ValueError('RENDER_CLAIM_LEDGER_VISUAL_TEXT_UNKNOWN')
            for cid in ids:
                claim=claims[cid]
                anchored_text=norm(claim['text']+' '+' '.join(
                    source_rows[s['source_id']].get('article_excerpt') or '' for s in claim['sources']))
                for token in tokens:
                    for number in re.findall(r'(?<!\w)(?:R\s?\d[\d,.]*|\d{4})(?!\w)',token,re.I):
                        if norm(number) not in anchored_text:
                            raise ValueError('RENDER_CLAIM_LEDGER_VISUAL_NUMBER_UNSUPPORTED')
                for source in claim['sources']:
                    source_row=source_rows[source['source_id']]
                    excerpt=source_row.get('article_excerpt') or ''
                    if not source.get('url') or not excerpt:
                        raise ValueError('RENDER_CLAIM_LEDGER_VISUAL_SOURCE_ANCHOR_MISSING')
                    visual_rows.append({'output_item_index':index,'asset_id':asset.get('asset_id') or asset.get('id'),
                        'claim_id':cid,'claim':claim['text'],'source_url':source['url'],
                        'paragraph_or_page':excerpt,'source_id':source['source_id'],
                        'on_screen_text_tokens':tokens,'mapping_basis':'EXPLICIT_GRAPHIC_CLAIM_IDS'})
    if not rows or not covered:raise ValueError('RENDER_CLAIM_LEDGER_EMPTY')
    payload={'schema_version':1,'dossier_id':dossier_id,'status':'PASS_PRE_ENCODE',
             'claims':rows,'visual_claims':visual_rows,'claim_ids':sorted(covered),
             'mapping_basis':'EXACT_SOURCE_REVIEWED_CLAIM_TEXT_OR_SENTENCE',
             'unmapped_narration_items':[],'unmapped_generated_graphics':[],
             'unmapped_factual_overlays':[]}
    output_path.parent.mkdir(parents=True,exist_ok=True)
    output_path.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return payload

def deterministic_script(ledger):
    return [{'beat_id':bid,'claim_ids':beat['claim_ids'],'source_ids':beat['source_ids'],
             'text':' '.join('['+ledger['claims'][cid]['display_label']+'] '+ledger['claims'][cid]['text'] for cid in beat['claim_ids'])}
            for bid,beat in ledger['beats'].items()]

def validate_script(script,ledger):
    issues=[]
    if not script or not ledger['claims']:issues.append('EMPTY_EVIDENCE_SCRIPT')
    seen=[]
    for row in script:
        bid=row.get('beat_id'); ids=row.get('claim_ids',[])
        if bid not in ledger['beats'] or not ids or not set(ids)<=set(ledger['beats'].get(bid,{}).get('claim_ids',[])):
            issues.append('ORPHAN_CLAIM_OR_BEAT');continue
        expected_sources={s for cid in ids for s in ledger['claims'][cid]['source_ids']}
        seen.extend(ids)
        if set(row.get('source_ids',[]))!=expected_sources:issues.append('CITATION_MISMATCH')
        text=str(row.get('text',''))
        expected=' '.join('['+ledger['claims'][cid]['display_label']+'] '+ledger['claims'][cid]['text'] for cid in ids)
        # Exact deterministic baseline. Model rewrites cannot invent facts or
        # silently weaken qualifiers; reviewed paraphrases require new evidence.
        if text!=expected:issues.append('UNVERIFIED_REWRITE_OR_ATTRIBUTION_OR_CURRENCY')
    if set(seen)!=set(ledger['claims']):issues.append('INCOMPLETE_CLAIM_COVERAGE')
    return {'status':'HOLD' if issues else 'VERIFIED_OFFLINE','issues':sorted(set(issues)),
            'adversarial_model_performed':False,'independent_fact_check':False}

def validate_visual(row,ledger):
    bid=row.get('beat_id') or row.get('story_beat_id');cid=row.get('claim_id')
    if bid not in ledger['beats'] or (cid and cid not in ledger['beats'][bid]['claim_ids']):raise ValueError('ORPHAN_VISUAL')
    if not row.get('asset_id') or not row.get('sha256') or not public_link(row.get('source_page')):raise ValueError('VISUAL_PROVENANCE_REQUIRED')
    if not row.get('uncertainty_label'):raise ValueError('VISUAL_UNCERTAINTY_REQUIRED')
    if cid and ledger['claims'][cid]['status'] in {'reported','alleged','unverified'} and row['uncertainty_label']=='CONFIRMED_FACT':raise ValueError('FALSE_CERTAINTY')
    if row.get('entity_id'):
        entity=next((e for e in ledger['entities'] if e['entity_id']==row['entity_id']),None)
        if not entity or row.get('entity_type')!=entity.get('type'):raise ValueError('SEMANTIC_ENTITY_MISMATCH')
    return row

def correction_impact(previous,current,video_references=()):
    if previous['dossier_id']!=current['dossier_id']:raise ValueError('CORRECTION_DOSSIER_MISMATCH')
    old=previous['claims'];new=current['claims']
    changed={cid for cid in set(old)|set(new) if digest(old.get(cid))!=digest(new.get(cid))}
    affected=[v['video_id'] for v in video_references if set(v.get('claim_ids',[]))&changed]
    return {'dossier_id':current['dossier_id'],'changed_claim_ids':sorted(changed),'affected_video_ids':affected,
            'action':'MANUAL_METADATA_AND_NARRATION_REVIEW' if changed else 'NO_CLAIM_CHANGE',
            'external_metadata_modified':False,'corrections':current.get('corrections',[])}
