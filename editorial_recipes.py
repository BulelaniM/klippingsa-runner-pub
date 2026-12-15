"""Acceptance adapters for existing formats; existing tier numbers are untouched."""
import difflib
import importlib.util
import pathlib
from newsroom.common import immutable,digest

def validate(root,spec,ledger,caption_map):
    recipe=spec.get('editorial_recipe');items=spec.get('items',[]);issues=[]
    clips=[i for i in items if i.get('k')=='clip'];duration=sum(max(0,float(i.get('e',0))-float(i.get('s',0))) if i.get('k')=='clip' else float(i.get('duration_s',0)) for i in items)
    if recipe not in {'podcast_receipts','narrated_doc','short_clip','short_teaser','feature_doc'}:raise ValueError('EXISTING_RECIPE_REQUIRED')
    if spec.get('tier') not in {1,2,3,4,5}:issues.append('EXISTING_TIER_REQUIRED')
    longest=run=0;last=None
    for clip in items:
        if clip.get('k')!='clip':
            run=0;last=None;continue
        if last and last.get('vid')==clip.get('vid') and abs(float(last['e'])-float(clip['s']))<=.15:run+=float(clip['e'])-float(clip['s'])
        else:run=float(clip['e'])-float(clip['s'])
        longest=max(longest,run);last=clip
        caption_rows=[row for row in caption_map.get(clip.get('vid'),[]) if float(row[0])<float(clip['e']) and float(row[1])>float(clip['s'])]
        text=' '.join(str(row[2]) for row in caption_rows)
        if caption_rows and (float(clip['s'])>float(caption_rows[0][0])+.08 or float(clip['e'])<float(caption_rows[-1][1])-.08):issues.append('SOURCE_CAPTION_OR_SENTENCE_CUT_MID_THOUGHT')
        selected=str(clip.get('transcript_excerpt') or clip.get('text') or '')
        if not text or not selected or difflib.SequenceMatcher(None,text.casefold(),selected.casefold()).ratio()<.8:issues.append('TRANSCRIPT_MATCH_BELOW_0_8_OR_UNAVAILABLE')
    if recipe=='podcast_receipts':
        if any(i.get('k')=='voiceover' or i.get('narration') for i in items):issues.append('PODCAST_NARRATOR_FORBIDDEN')
        if not 240<=duration<=720:issues.append('PODCAST_RUNTIME_OUTSIDE_EXISTING_CONTRACT')
        if not duration or longest/duration<.65:issues.append('CONTINUOUS_PODCAST_SPINE_BELOW_65_PERCENT')
        if any(not all(i.get(k) for k in ('speaker','source_date','source_url')) for i in clips):issues.append('WHO_WHEN_WHERE_RECEIPT_REQUIRED')
        path=pathlib.Path(root)/'work/experiments/plan_v3_editing_director/package/tools/story_flow_contract.py'
        module_spec=importlib.util.spec_from_file_location('_existing_story_recipe_contract',path);module=importlib.util.module_from_spec(module_spec);module_spec.loader.exec_module(module)
        assembly={'items':[{'kind':'clip' if i.get('k')=='clip' else 'card','dur':float(i['e'])-float(i['s']) if i.get('k')=='clip' else float(i.get('duration_s',0)),
                            'src':i.get('vid'),'speaker':i.get('speaker'),'text':i.get('text','')} for i in items]}
        report=module.validate_assembly(assembly,format_type='long',spine_source_min_pct=65)
        issues.extend(report['errors'])
    elif recipe=='short_clip':
        low,high=(20,45) if spec.get('editorial_format')=='original_audio_highlight' else (28,55)
        if not low<=duration<=high or len({i.get('vid') for i in clips})!=1 or longest<duration-.15 or any(i.get('k')!='clip' for i in items):issues.append(f'S1_UNINTERRUPTED_{low}_{high}_SECOND_SOURCE_REQUIRED')
    elif recipe=='short_teaser':
        if not 30<=duration<=45 or not spec.get('own_long_form_id') or not spec.get('shared_dossier_sha256')==ledger['dossier_sha256']:issues.append('S2_OWN_LONG_FORM_AND_RESEARCH_REUSE_REQUIRED')
    elif recipe=='feature_doc':
        if not 900<=duration<=2400:issues.append('FEATURE_15_40_MIN_OR_SEPARATE_SERIES_EPISODE_REQUIRED')
    if recipe in {'narrated_doc','feature_doc'}:
        path=pathlib.Path(root)/'work/experiments/plan_v3_editing_director/channel_director_autonomous_pipeline_v1_3/autonomous_plan_bridge.py'
        module_spec=importlib.util.spec_from_file_location('_existing_documentary_recipe_contract',path);module=importlib.util.module_from_spec(module_spec);module_spec.loader.exec_module(module)
        candidate={**spec,'id':'documentary','tier':5}
        _,errors=module._extract_documentary({},[candidate])
        issues.extend(errors)
    return {'status':'HOLD' if issues else 'VERIFIED_OFFLINE','issues':sorted(set(issues)),'duration_s':duration,
            'continuous_spine_s':longest,'media_qa_still_required':True,'recipe':recipe,'tier':spec.get('tier')}

def story_bible(directory,ledger,*,series_id,episode_ids=()):
    value={'schema_version':1,'series_id':series_id,'episode_ids':list(episode_ids),'dossier_id':ledger['dossier_id'],
           'claims':ledger['claims'],'beats':ledger['beats'],'source_hash':ledger['dossier_sha256'],
           'unresolved_questions':[cid for cid,c in ledger['claims'].items() if c['status']!='confirmed'],
           'corrections':ledger.get('corrections',[]),'resolution_invented':False}
    return immutable(directory,'story_bible',value)
