"""Original evidence graphics in the existing native voiceover EDL contract."""
from .editorial_exception_bridge_v825 import require_permitted_or_editorial_exception as _v825_guard
import json
import html
import re
import pathlib
from collections import Counter
from .editorial_visual_selection import select_for_beat,check_story_usage
from newsroom.common import write_json,file_sha,scoped,digest


def assets(root,dossier):
    from evidence_ledger import build
    from original_graphics import create
    root=pathlib.Path(root).resolve();directory=scoped(root,'work/document_plans/'+dossier['topic_id']);directory.mkdir(parents=True,exist_ok=True)
    ledger=build(dossier);path=directory/'source_claim_ledger.json';write_json(path,ledger)
    rows=[];mapping={}
    for i,beat in enumerate(dossier['beats']):
        bid=beat['beat_id'];mapping[bid]=[]
        dated=any(s.get('published_at') for s in dossier['sources'] if s['source_id'] in beat['source_ids'])
        for j,type_ in enumerate(('paper','provenance','timeline' if dated else 'chapter')):
            asset=create(root,path,{'beat_id':bid,'type':type_},dossier['target_channel'],seed=7+i*3+j)
            rows.append(asset);mapping[bid].append(asset['id'])
    dossier['media_assets']=rows;dossier['original_graphic_map']=mapping
    write_json(root/'dossiers'/(dossier['topic_id']+'.json'),dossier)
    return dossier


def _visual_row(root,asset,template=None):
    return {'asset_path':str(scoped(root,asset.get('path') or asset.get('local_path'))),
        'asset_sha256':asset['sha256'],'media_type':'video' if asset.get('kind')=='video' else 'photo',
        'visual_role':'illustrative_stock' if asset.get('visual_role')=='illustrative_stock' or
            asset.get('visual_basis') in {'related_article_context','licensed_model_context_not_specific_seized_vehicle','licensed_historical_context'}
            else 'source_evidence','duration_seconds':asset.get('duration_seconds'),'s':0,
        'e':asset.get('duration_seconds',10),'editorial_template':template or
            ('photo_lower_third' if asset.get('asset_type')=='source_image' else
             'number_callout' if asset.get('graphic_metadata',{}).get('evidence_card_type')=='rand_statistic' else
             'document_excerpt' if asset.get('asset_type')=='evidence_card' else 'diagram'),
        'original_asset':asset}



def reject_recycled_documentary_photos(dossier):
    """Hold a documentary if the same tiny photo pool is assigned to every beat.

    A high photo-duration ratio can be achieved by replaying a few attractive
    context photos. That is not evidence of a case-specific visual treatment.
    This is deliberately a narrow fail-closed check: it does not pretend to
    measure documentary quality, and distinct visual assets must still be
    source/rights reviewed through the existing pipeline.
    """
    beats=dossier.get('beats',[])
    if not dossier.get('narrative_version') or len(beats)<4:return
    by_id={a['id']:a for a in dossier.get('media_assets',[]) if a.get('id')}
    mapping=dossier.get('original_graphic_map',{})
    per_beat=[]
    for beat in beats:
        assets=[by_id[i] for i in mapping.get(beat['beat_id'],[]) if i in by_id]
        # Only beat-specific substantive visuals exempt their *own* beat.
        # A token diagram in the opening cannot justify seven photo-loop beats.
        if any(a.get('kind')=='video' or
               (a.get('asset_type')=='procedural_graphic' and
                a.get('graphic_metadata',{}).get('explanatory_diagram'))
               for a in assets):
            per_beat.append(None)
            continue
        per_beat.append(frozenset((a.get('sha256') or a['id']) for a in assets
                          if a.get('asset_type')=='source_image' and a.get('kind')!='video'))
    # The exact three-photo pool must not be repeated as the primary visual
    # treatment in a majority of documentary chapters. The future full
    # editorial review remains separate from this narrow pre-render guard.
    photo_sets=[group for group in per_beat if group and len(group)<=3]
    if photo_sets and max(photo_sets.count(group) for group in set(photo_sets))>len(beats)//2:
        raise ValueError('DOCUMENTARY_REPEATED_CONTEXT_MEDIA_HOLD')


def plan(controller,episode,dossier,prepared):
    from rights_guardian import require_permitted
    root=controller.root;channel=episode['channel']
    if dossier.get('target_channel')!=channel:raise ValueError('DISTINCT_DOCUMENT_STORY_CHANNEL_REQUIRED')
    media=dossier['media_assets'];by_id={a['id']:a for a in media}
    # Reuse only image bytes already admitted under a verified license. These
    # are context photographs and retain their on-screen "not case evidence" label.
    context_photos=[a for a in media if a.get('asset_type')=='source_image' and
        a.get('visual_basis')=='licensed_historical_context' and
        a.get('rights_evidence',{}).get('basis')=='license' and
        a.get('rights_evidence',{}).get('verified') is True]
    reject_recycled_documentary_photos(dossier)
    for asset in media:_v825_guard(require_permitted,asset,dossier,root=root)
    items=[]
    shot_usage=Counter()
    last_media_hash=None
    # V8 is opt-in and fail-closed. Disabled dossiers retain the V7 behavior.
    v8_policy = None
    if dossier.get('narrative_version') and dossier.get('editorial_v8_native_enabled') is True:
        from .editorial_v8_bridge import V8StoryPolicy
        v8_policy = V8StoryPolicy(dossier)
    for beat_index,beat in enumerate(dossier['beats']):
        visuals=[]
        beat_assets=[by_id[i] for i in dossier['original_graphic_map'][beat['beat_id']] if i in by_id]
        for asset in beat_assets:visuals.append(_visual_row(root,asset))
        diagrams=[]
        if dossier.get('narrative_version'):
            if v8_policy is not None:
                visuals,last_media_hash=v8_policy.select(beat,visuals,beat_index)
            else:
                visuals,last_media_hash=select_for_beat(
                    beat,visuals,shot_usage,last_media_hash,narrative=True)
            # The primary selector may choose only one visual template. Restore
            # the beat's exact licensed photo, evidence card and two distinct
            # diagrams, then alternate them with distinct licensed context
            # photographs. This keeps source rights and claim linkage intact
            # while preventing an 18-second still-card hold.
            source_photo=next((a for a in beat_assets if a.get('asset_type')=='source_image'),None)
            evidence=next((a for a in beat_assets if a.get('asset_type')=='evidence_card'),None)
            diagrams=[a for a in beat_assets if a.get('asset_type')=='procedural_graphic' and
                      a.get('graphic_metadata',{}).get('explanatory_diagram')]
            photos=[source_photo] if source_photo else []
            for offset in range(min(3,len(context_photos))):
                candidate=context_photos[(beat_index+offset)%len(context_photos)]
                if candidate not in photos:photos.append(candidate)
            photos=photos[:3]
            card=evidence
            diagram_visuals=[]
            for asset in diagrams[:3]:
                # The selector may already have considered these exact assets.
                # Keep them in the authored sequence regardless: `visuals`
                # below is rebuilt from the deterministic photo/card/diagram
                # schedule, so omitting a selected hash would silently remove
                # every diagram from the final cut.
                diagram_visuals.append(_visual_row(root,asset,'diagram'))
            photo_visuals=[_visual_row(root,a,'photo_lower_third') for a in photos]
            card_visual=_visual_row(root,card,'number_callout' if card and
                card.get('graphic_metadata',{}).get('evidence_card_type')=='rand_statistic' else 'document_excerpt') if card else None
            ordered=[]
            for j in range(max(len(photo_visuals),len(diagram_visuals))):
                if j<len(photo_visuals):ordered.append(photo_visuals[j])
                if j==0 and card_visual:ordered.append(card_visual)
                if j<len(diagram_visuals):ordered.append(diagram_visuals[j])
            # The previous beat normally ends on a photograph. Begin this
            # beat with its source card when available so the cut does not
            # repeat a photo template (or the same licensed photograph).
            if (items and ordered and card_visual and items[-1].get('visuals')
                    and items[-1]['visuals'][-1].get('editorial_template') == ordered[0].get('editorial_template')):
                ordered.remove(card_visual)
                ordered.insert(0,card_visual)
            # Retain only the newly selected supporting diagrams/cards plus
            # licensed photographs; each asset still passes the existing
            # source, channel, hash and rights gates in render_voiceover.
            visuals=ordered
            diagrams=[v for v in visuals if v['original_asset'].get('graphic_metadata',{}).get('explanatory_diagram')]
        beat_has_real_media=any(v['original_asset'].get('kind')=='video' or
            v['original_asset'].get('asset_type')=='source_image' for v in visuals)
        # Source-graphic title cards generated in assets() are deliberately
        # excluded from the documentary's primary narrative picture track.
        # They can be used as incidental overlays elsewhere, not an eight-card
        # dark-screen loop.
        items.append({'k':'voiceover','chapter':beat['headline'],'narration':beat['text'],'visuals':visuals,
            'minimum_real_visual_ratio':(.15 if dossier.get('narrative_version') and diagrams and beat_has_real_media
                else 0 if dossier.get('narrative_version') and diagrams else .70 if dossier.get('narrative_version') else 0),
            'minimum_substantive_visual_ratio':(.70 if dossier.get('narrative_version') and diagrams else 0),
            'source_format':'original_source_graphics','dossier_id':dossier['topic_id'],'beat_id':beat['beat_id'],
            'claim_ids':beat['claim_ids'],'research_refs':beat['source_ids'],'estimated_seconds':round(len(beat['text'].split())/2.15,1)})
    if v8_policy is not None:
        v8_receipt=v8_policy.finalize()
    else:
        check_story_usage(dossier,shot_usage,has_diagrams=all(any(v['original_asset'].get('graphic_metadata',{}).get('explanatory_diagram') for v in item['visuals']) for item in items) if items else False)
    sources='\n'.join(s['outlet']+': '+s['url'] for s in dossier['sources'])
    references=list(dict.fromkeys(html.unescape(re.sub(r'<[^>]+>','',a.get('attribution') or 'Visual source'))+(' / '+a['license_name'] if a.get('license_name') else '')+': '+a['source_page'] for a in media if a.get('source_page')))
    disclosures=sorted({a.get('caption') or a.get('context_label') for a in media
        if a.get('visual_role')=='illustrative_stock' and (a.get('caption') or a.get('context_label'))})
    if disclosures:
        sources+='\nIllustrative contextual imagery (not case evidence):\n'+'\n'.join(disclosures)+'\n'
    if references:sources+='\n\nVisual references (context footage / source photographs):\n'+'\n'.join(references)
    description=(dossier['title']+'.\n\nSource-led original explanation. Statements and forecasts are attributed to their publishers; '
        'they are not independent confirmation of future outcomes. Source visuals, original evidence graphics and channel narration.\n\nSources:\n'+sources)
    output={'id':'source_story','tier':3,'label':'Source-led brief' if dossier.get('editorial_form')=='brief' else 'Source-led documentary','profile':'long','items':items,
        'title':dossier['title'],'description':description[:4800],'tags':['South Africa',channel.replace('_',' ')],
        'voiceover':True,'counts_toward_longform_target':dossier.get('counts_toward_longform_target',True),
        'dossier_id':dossier['topic_id'],'research_urls':[s['url'] for s in dossier['sources']]}
    if dossier.get('narrative_version'):
        with_diagrams=all(any(a.get('graphic_metadata',{}).get('explanatory_diagram')
            for a in [by_id[i] for i in dossier['original_graphic_map'][b['beat_id']] if i in by_id]) for b in dossier['beats'])
        output.update(thumbnail_text=dossier['thumbnail_text'],require_real_thumbnail=True,
            minimum_real_visual_ratio=.15 if with_diagrams else .70,
            minimum_substantive_visual_ratio=.70 if with_diagrams else 0)
    if v8_policy is not None:
        # These are admission demands, not a claim of measured on-screen ratios.
        # Downstream native QA must still measure compiled video frames.
        output['minimum_real_visual_ratio']=.70
        output['minimum_substantive_visual_ratio']=.70
        output['v8_native_storyboard_review']=v8_receipt
        for item in items:
            item['minimum_real_visual_ratio']=.55 if any(
                v['original_asset'].get('graphic_metadata',{}).get('explanatory_diagram')
                for v in item['visuals']) else .70
            item['minimum_substantive_visual_ratio']=.70
    from outro_narration import production_copy
    items.append({'k':'card','template':'end_card',**production_copy(channel),
        'source_format':'channel_outro','owner_channel_production_text':True})
    if dossier.get('narrative_version') and not any(
            v['original_asset'].get('kind')=='video' or v['original_asset'].get('asset_type')=='source_image'
            for item in items for v in item.get('visuals',[])):
        from .editorial_visual_selection import VisualSelectionHold
        raise VisualSelectionHold('REAL_STORY_VISUALS_REQUIRED_NO_CARD_ONLY_RENDER')
    result={'topic':dossier['title'],'script':{'description':description},'outputs':[output],'sources':[],
        'research_topic_id':dossier['topic_id'],'dossier_id':dossier['topic_id'],'newsroom_manifest':prepared,
        'editorial_format':'original_source_graphics','output_tier':3,'third_party_media_used':dossier.get('third_party_media_used',False)}
    if getattr(controller,'local_only',False):
        from .native_local_production import companion_short
        result['outputs'].append(companion_short(output,root=root))
    path=scoped(root,'work/autonomous/'+episode['id']+'/native_plan_'+digest(result)[:20]+'.json');write_json(path,result)
    return path,result,media
