"""Opt-in integration of evidence, formats, graphics and durable episode artifacts."""
import copy
import json
import pathlib
from newsroom.common import digest,write_json,scoped,file_sha
from plan_v3_features import FLAGS,DEFAULT_FLAGS,validate_flags
from editorial_registry import profile,channel_key,select

def active(config):return any(config.get(flag) is True for flag in FLAGS)

def brand_voice(config,profile_kind):
    from editorial_registry import channel_key
    key=channel_key(config.get('editorial_channel','klippingsa'))
    if key=='klippingsa' and not config.get('channel_voice_profiles',{}).get(key,{}).get(profile_kind):return None
    destination=config.get('youtube_channel_id')
    if destination and channel_key(destination)!=key:raise ValueError('CHANNEL_BRAND_DESTINATION_MISMATCH')
    voice=config.get('channel_voice_profiles',{}).get(key,{}).get(profile_kind)
    if not isinstance(voice,dict) or not voice.get('voice') or not voice.get('tts_order'):raise ValueError('CHANNEL_SPECIFIC_VOICE_PROFILE_REQUIRED')
    if not isinstance(voice['tts_order'],list) or not voice['tts_order']:raise ValueError('LOCAL_VERIFIED_VOICE_ENGINE_REQUIRED')
    for engine in voice['tts_order']:
        if engine in {'chatterbox','piper'}:continue
        if (engine=='kokoro' and voice.get('local_per_run_fallback') is True and
                voice.get('owner_approved') is True and voice.get('license_permission_verified') is True and
                voice.get('engines',{}).get('kokoro',{}).get('execution')=='local_cpu' and
                voice.get('engines',{}).get('kokoro',{}).get('owner_approved_channel')==key):continue
        raise ValueError('LOCAL_VERIFIED_VOICE_ENGINE_REQUIRED')
    return voice

def load_dossier(root,plan):
    topic=plan.get('research_topic_id') or plan.get('dossier_id')
    from newsroom.common import safe_id
    path=pathlib.Path(root)/'dossiers'/(safe_id(topic)+'.json')
    from sources.dossier import validate_dossier
    return validate_dossier(json.loads(path.read_text(encoding='utf-8-sig')))

def prepare(root,dossier,channel,editorial_format,output_tier,flags,*,documents=(),incident_metadata=None,existing_plan=None):
    flags=validate_flags({k:v for k,v in flags.items() if k in FLAGS})
    if not any(flags.values()):return existing_plan if existing_plan is not None else {'status':'disabled'}
    key=channel_key(channel);branding=profile(root,key)
    if not flags['ENABLE_CLAIM_LEDGER']:raise ValueError('EXPLICIT_CLAIM_LEDGER_OPT_IN_REQUIRED')
    from evidence_ledger import build,deterministic_script,validate_script
    directory=pathlib.Path(root)/'work/newsroom'/digest([dossier['topic_id'],key,editorial_format])[:20]
    directory.mkdir(parents=True,exist_ok=True)
    ledger=build(dossier,directory);script=deterministic_script(ledger);review=validate_script(script,ledger)
    if dossier.get('narrative_version'):
        from sources.document_story import verify_narrative
        verify_narrative(root,dossier)
        script=[{k:b[k] for k in ('beat_id','claim_ids','source_ids','text')} for b in dossier['beats']]
        review={'status':'VERIFIED_OFFLINE','mode':'SOURCE_REVIEWED_NARRATIVE','issues':[],
            'adversarial_model_performed':True,'independent_fact_check':False,'proof':dossier['narrative_proof']}
    selection={'channel_id':key,'editorial_format':editorial_format,'output_tier':output_tier,'dossier_id':dossier['topic_id'],
               'claim_ids':list(ledger['claims']),'confidence':1,'strategy_fit_verified':False,
               'source_rights_status':'LINK_ONLY','branding_profile':key,'cut_recipe_id':'existing_recipe','review_flags':[]}
    # New genres require explicit strategy-fit approval in the dossier. A CCTV
    # keyword or available clip cannot silently change the channel's mission.
    selection['strategy_fit_verified']=editorial_format in dossier.get('approved_editorial_formats',[])
    selection=select(selection,flags)
    format_data=None
    if editorial_format=='incident_reconstruction' and flags['ENABLE_INCIDENT_RECONSTRUCTION']:
        if not flags['ENABLE_INCIDENT_LOCATOR']:raise ValueError('INCIDENT_LOCATOR_OPT_IN_REQUIRED')
        from incident_locator import locate
        from incident_reconstruction import build as build_incident
        leads=locate(dossier,incident_metadata)
        if not leads:raise ValueError('INCIDENT_EVIDENCE_REQUIRED')
        format_data=build_incident(leads[0],ledger)
    elif editorial_format in {'legal_case_explainer','statute_explainer'} and flags['ENABLE_LEGAL_EXPLAINER' if editorial_format=='legal_case_explainer' else 'ENABLE_STATUTE_EXPLAINER']:
        from legal_explainer import build as build_legal
        format_data=build_legal(dossier,ledger,documents,dossier.get('speculative_analysis',[]),format=editorial_format)
    manifest={'schema_version':1,'job_id':directory.name,'dossier_id':dossier['topic_id'],'channel_id':key,'branding_profile':branding,
              'selection':selection,'ledger':ledger,'script':script,'evidence_gate':review,'format_data':format_data,
              'flags':flags,'rendered':False,'uploaded':False,'directory':str(directory),
              'status':'HOLD' if review['status']=='HOLD' or (format_data and format_data.get('status')=='HOLD') else 'VERIFIED_OFFLINE',
              'verified_live':False,'claim_statuses_preserved':True,'provider_calls':0}
    write_json(directory/'dossier_input.json',dossier);write_json(directory/'script.json',script);write_json(directory/'evidence_gate.json',review)
    if flags['ENABLE_DURABLE_JOBS']:
        from jobs_state import JobsState
        jobs=JobsState(root);jobs.create(directory.name,key,editorial_format)
        for stage,file,status in [('DISCOVERED','dossier_input.json','VERIFIED_OFFLINE'),('DOSSIER_READY','dossier_input.json','DEGRADED' if dossier.get('degraded') else 'VERIFIED_OFFLINE'),
                                  ('SCRIPT_DRAFTED','script.json','VERIFIED_OFFLINE'),('REDTEAM_APPROVED','evidence_gate.json',review['status'])]:
            inputs={'dossier':digest(dossier),'channel':key,'format':editorial_format,'stage':stage}
            if not jobs.valid(directory.name,stage,inputs):jobs.finish(directory.name,stage,inputs,directory/file,status=status)
        manifest['resume_stage']='REDTEAM_APPROVED; deterministic evidence gate only; awaiting actual audio'
    if flags['ENABLE_THUMBNAIL_ENGINE']:
        from thumbnail_generator import generate
        if dossier.get('narrative_version'):
            from thumbnail_generator import generate_story
            manifest['thumbnail_candidates']=generate_story(root,ledger,directory/'thumbnails',channel=key,headline=dossier['thumbnail_text'],assets=dossier['media_assets'])
            manifest['short_cover_candidates']=[]
        else:
            manifest['thumbnail_candidates']=generate(ledger,directory/'thumbnails',channel=key,enabled=True)
            manifest['short_cover_candidates']=generate(ledger,directory/'covers',channel=key,kind='short',enabled=True)
    assets=dossier.get('media_assets',[])
    if flags['ENABLE_RIGHTS_GUARDIAN']:
        from rights_guardian import classify
        manifest['rights_decisions']=[classify(a,context=dossier['topic_id'],root=root) for a in assets]
    if flags['ENABLE_INCIDENT_LOCATOR'] and 'incident_leads' not in manifest:
        from incident_locator import locate
        manifest['incident_leads']=locate(dossier,incident_metadata)
    if flags['ENABLE_SA_ASSET_VAULT']:
        from sa_asset_vault import AssetVault
        vault=AssetVault(root);registered=[];refused=[]
        for asset in assets:
            try:vault.register(asset,asset.get('aliases',[]));registered.append(asset['asset_id'])
            except (ValueError,OSError,KeyError):refused.append(asset.get('asset_id'))
        manifest['vault']={'registered':registered,'refused':refused,'wrong_identity_reuse_allowed':False}
    if flags['ENABLE_ANALYTICS_FEEDBACK']:
        from analytics_learner import recommend
        manifest['observed_analytics']=recommend(root,key)
    if flags['ENABLE_CROSS_CHANNEL_DOSSIER_REUSE']:
        from editorial_registry import reuse_angles
        manifest['distinct_channel_angles']=reuse_angles(dossier,dossier.get('cross_channel_requests',[]),flags)
    if flags['ENABLE_STORAGE_JANITOR']:
        from storage_janitor import candidates
        manifest['storage_dry_run']=candidates(root,dossier.get('completed_job',{}))
    if flags['ENABLE_TACTILE_COMPOSITOR']:
        from tactile_compositor import render
        previews=[]
        for kind in ('long','short'):
            for bid in list(ledger['beats'])[:4]:
                path=directory/f'evidence_{bid}_{kind}.png'
                try:meta=render({'beat_id':bid,'type':'paper'},ledger,path,channel=key,kind=kind);previews.append({'path':str(path),'metadata':meta})
                except ValueError:previews.append({'beat_id':bid,'kind':kind,'status':'NEEDS_REVIEW_TEXT_LAYOUT'})
            if flags['ENABLE_EVIDENCE_BOARDS']:
                for index,effect in enumerate(dossier.get('visual_effects',[])[:8]):
                    path=directory/f'board_{index}_{kind}.png'
                    try:meta=render(effect,ledger,path,channel=key,kind=kind);previews.append({'path':str(path),'metadata':meta})
                    except ValueError:previews.append({'status':'NEEDS_REVIEW_BOARD_EVIDENCE'})
        manifest['evidence_previews']=previews
        if flags['ENABLE_VISUAL_QA']:
            from visual_qa import check_graphic
            manifest['visual_qa']=[check_graphic(row['path'],row['metadata']) for row in previews if row.get('path')]
    if flags['ENABLE_SAFETY_BLUR'] or flags['ENABLE_TACTICAL_HUD']:
        from newsroom.media_tools import prepare_frames
        manifest['sensitive_frame_previews']=prepare_frames(root,assets,ledger,key,flags,directory)
    if flags['ENABLE_REVIEW_CONTACT_SHEET']:
        from review_contact_sheet import render
        manifest['review_path']=render(root,[{'job_id':directory.name,'title':dossier.get('title'),'claims_linked':len(ledger['claims']),
            'claims_total':len(dossier['claims']),'channel_readiness':branding['readiness'],'rights_status':'LINK_ONLY',
            'warnings':['Offline evidence only; media rights and real audio/render pending.'],
            'thumbnails':manifest.get('thumbnail_candidates',[])}],directory/'daily_review.html')
    write_json(directory/'episode_manifest.json',manifest)
    return manifest

def enrich_plan(root,plan,config,caption_map=None):
    if not active(config):return plan
    if not config.get('ENABLE_CLAIM_LEDGER'):return plan
    dossier=load_dossier(root,plan)
    prepared=prepare(root,dossier,config.get('editorial_channel','klippingsa'),plan.get('editorial_format','existing'),
                     int(plan.get('output_tier',3)),{k:config.get(k,False) for k in FLAGS},
                     documents=plan.get('legal_documents',dossier.get('legal_documents',())),
                     incident_metadata=plan.get('incident_metadata'),existing_plan=plan)
    if prepared['status']=='HOLD':raise ValueError('SOURCE_FORMAT_EVIDENCE_HOLD')
    result=copy.deepcopy(plan);result['newsroom_manifest']=prepared
    beats=prepared['ledger']['beats']
    for index,output in enumerate(result.get('outputs',[])):
        if output.get('tier') not in {1,2,3,4,5}:raise ValueError('EXISTING_FIVE_TIERS_REQUIRED')
        if config.get('ENABLE_RECIPE_GATES') is True and output.get('generate_montage') is True:
            from newsroom.format_producers import podcast_montage
            output=podcast_montage(output,result.get('sources',[]),caption_map or {},context=dossier['topic_id'])
            result['outputs'][index]=output
        if output.get('generate_source_format') is True:
            from newsroom.format_producers import documentary_format
            fmt=prepared['selection']['editorial_format']
            flag={'incident_reconstruction':'ENABLE_INCIDENT_RECONSTRUCTION',
                  'legal_case_explainer':'ENABLE_LEGAL_EXPLAINER','statute_explainer':'ENABLE_STATUTE_EXPLAINER'}.get(fmt)
            if flag and config.get(flag) is True:
                output=documentary_format(root,output,prepared)
                result['outputs'][index]=output
        if config.get('ENABLE_RECIPE_GATES') and output.get('editorial_recipe'):
            from editorial_recipes import validate,story_bible
            output['recipe_acceptance']=validate(root,output,prepared['ledger'],caption_map or {})
            if output['recipe_acceptance']['status']=='HOLD':raise ValueError('EXISTING_RECIPE_CONTRACT_HOLD')
            if output['editorial_recipe']=='feature_doc':output['story_bible']=story_bible(prepared['directory'],prepared['ledger'],series_id=plan.get('series_id',prepared['job_id']),episode_ids=[output['id']])
        if config.get('ENABLE_X_SOCIAL_EVIDENCE'):
            from social_integration import attach
            output['items']=[attach(root,item,prepared['ledger'],prepared['channel_id'],output.get('profile','long'),config,
                             pathlib.Path(prepared['directory'])/'social_cards') for item in output.get('items',[])]
        for item in output.get('items',[]):
            if config.get('ENABLE_RIGHTS_GUARDIAN') and item.get('k')=='clip':
                from rights_guardian import require_permitted
                source=next((s for s in result.get('sources',[]) if s.get('id')==item.get('vid')), {})
                require_permitted(source,dossier['topic_id'])
            bid=item.get('story_beat_id')
            if not bid and item.get('claim_ids'):
                matches=[b for b,v in beats.items() if set(item['claim_ids'])<=set(v['claim_ids'])]
                if len(matches)==1:bid=matches[0];item['story_beat_id']=bid
            if bid in beats:
                item['evidence_ledger']=prepared['ledger']
                item['tactile_effects']=[] if dossier.get('narrative_version') else [{'type':'paper','beat_id':bid}]
                if config.get('ENABLE_EVIDENCE_BOARDS'):
                    item['tactile_effects'] += [e for e in dossier.get('visual_effects',[]) if e.get('beat_id')==bid]
    return result

def attach_directive(state,items,config):
    if not config.get('ENABLE_TACTILE_COMPOSITOR'):return state
    ledgers=[i['evidence_ledger'] for i in items if isinstance(i.get('evidence_ledger'),dict)]
    if not ledgers:return state
    if any(digest(l)!=digest(ledgers[0]) for l in ledgers):raise ValueError('MIXED_DOSSIER_VISUAL_STATE')
    out=copy.deepcopy(state);out.setdefault('directive',{})['evidence_ledger']=ledgers[0]
    out['directive']['tactile_effects']=[e for i in items for e in i.get('tactile_effects',[])]
    return out

def finalize_output(root,plan,spec,result,marks,config):
    prepared=plan.get('newsroom_manifest')
    if not prepared:return result
    if result.get('qa',{}).get('critical_failures') or not (result.get('qa',{}).get('full_decode_checked') or result.get('qa',{}).get('prior_render_full_decode_verified')):raise ValueError('PACKAGER_DECODE_PROOF_REQUIRED')
    if config.get('ENABLE_DURABLE_JOBS'):
        from jobs_state import JobsState
        jobs=JobsState(root);directory=pathlib.Path(prepared['directory']);artifact=directory/('render_'+str(spec['id'])+'.json')
        output_job=prepared['job_id']+'_'+str(spec['id'])
        jobs.create(output_job,prepared['channel_id'],prepared['selection']['editorial_format'])
        for stage,name in [('DISCOVERED','dossier_input.json'),('DOSSIER_READY','dossier_input.json'),('SCRIPT_DRAFTED','script.json'),('REDTEAM_APPROVED','evidence_gate.json')]:
            inputs={'dossier':prepared['ledger']['dossier_sha256'],'stage':stage}
            if not jobs.valid(output_job,stage,inputs):jobs.finish(output_job,stage,inputs,directory/name)
        media=scoped(root,pathlib.Path(root)/'out'/pathlib.Path(result['qa']['file']).name)
        if not media.is_file():raise ValueError('RENDERED_ARTIFACT_MISSING')
        write_json(artifact,{'qa':result['qa'],'measured_seconds':result['rendered_seconds'],'existing_renderer_proof':True,
                             'output_path':str(media),'output_sha256':file_sha(media)})
        for stage in ('AUDIO_ALIGNED','ASSETS_READY','RENDERED'):
            inputs={'dossier':prepared['ledger']['dossier_sha256'],'output':spec['id'],'stage':stage}
            if not jobs.valid(output_job,stage,inputs):jobs.finish(output_job,stage,inputs,artifact)
    if not config.get('ENABLE_YOUTUBE_PACKAGER'):return result
    from youtube_packager import prepare as package
    rows=[{'start':float(t),'label':str(label),'timing_verified':True} for t,label in marks]
    if not rows or rows[0]['start']!=0:rows.insert(0,{'start':0,'label':'Opening','timing_verified':True})
    metadata=package(prepared['ledger'],rows,duration=result['rendered_seconds'],channel=prepared['channel_id'],rendered_verified=True,
                     thumbnails=prepared.get('thumbnail_candidates',[]))
    result=copy.deepcopy(result);result['youtube_prepared_package']=metadata;result['description']=metadata['description']
    return result

def durable_upload_context(root,plan,stamp,output_id):
    from newsroom.common import digest
    prepared=plan.get('newsroom_manifest',{})
    return {'root':str(root),'job_id':prepared['job_id']+'_'+str(output_id) if prepared else 'upload_'+digest([stamp,output_id,plan.get('research_topic_id'),plan.get('topic')])[:24],
            'channel':prepared.get('channel_id'),
            'format':prepared.get('selection',{}).get('editorial_format',plan.get('editorial_format','existing'))}

def prepare_output_thumbnails(root,plan,spec,destination):
    import shutil
    from thumbnail_generator import generate
    prepared=plan.get('newsroom_manifest')
    if not prepared:raise ValueError('THUMBNAIL_LEDGER_REQUIRED')
    destination=pathlib.Path(destination)
    directory=destination.parent/(destination.stem+'_alternatives')
    if spec.get('require_real_thumbnail'):
        from thumbnail_generator import generate_story
        dossier=json.loads((pathlib.Path(root)/'dossiers'/(spec['dossier_id']+'.json')).read_text())
        rows=generate_story(root,prepared['ledger'],directory,channel=prepared['channel_id'],headline=spec['thumbnail_text'],assets=dossier['media_assets'])
    else:rows=generate(prepared['ledger'],directory,channel=prepared['channel_id'],kind=spec.get('profile','long'),enabled=True,
                  headline=spec.get('thumbnail_text') or spec.get('title') or plan.get('topic'))
    if not rows:raise ValueError('ELIGIBLE_THUMBNAIL_REQUIRED')
    from PIL import Image
    with Image.open(rows[0]['path']) as image:image.convert('RGB').save(destination,format='JPEG',quality=93,optimize=True)
    if destination.stat().st_size>2_000_000:raise ValueError('THUMBNAIL_UPLOAD_SIZE_LIMIT')
    return rows

def complete_private_stage(root,plan,video_id):
    import os
    if os.environ.get('SA_BOT_OFFLINE_TESTS')=='1':return {'status':'NOT_ATTEMPTED_OFFLINE','verified_live':False}
    prepared=plan.get('newsroom_manifest')
    if not prepared:return {'status':'NO_EVIDENCE_JOB'}
    state=json.loads((pathlib.Path(root)/'state.json').read_text())
    receipt=next((r for r in state.get('uploads',[]) if r.get('id')==video_id and r.get('privacy_requested')=='private' and r.get('privacy_verification',{}).get('verified') is True),None)
    if not receipt:return {'status':'PENDING_VISIBILITY_RECONCILIATION'}
    output=next((s for s in plan.get('outputs',[]) if receipt.get('key','').endswith('_'+str(s.get('id')))),None)
    if not output:return {'status':'OUTPUT_JOB_UNRESOLVED'}
    artifact=pathlib.Path(prepared['directory'])/('render_'+str(output['id'])+'.json')
    proof=json.loads(artifact.read_text())
    if file_sha(scoped(root,proof['output_path']))!=proof['output_sha256']:raise ValueError('PRIVATE_JOB_RENDER_HASH_CHANGED')
    from jobs_state import JobsState
    jobs=JobsState(root);job_id=prepared['job_id']+'_'+str(output['id'])
    if not jobs.valid(job_id,'RENDERED',{'dossier':prepared['ledger']['dossier_sha256'],'output':output['id'],'stage':'RENDERED'}):
        return {'status':'RENDERED_JOB_PROOF_INVALID'}
    record=pathlib.Path(prepared['directory'])/('private_receipt_'+str(output['id'])+'.json')
    write_json(record,receipt)
    inputs={'render_hash':proof['output_sha256'],'video_id':video_id}
    if jobs.valid(job_id,'UPLOADED_PRIVATE',inputs):return {'status':'UPLOADED_PRIVATE_ALREADY_RECORDED','verified_live':True}
    jobs.finish(job_id,'UPLOADED_PRIVATE',inputs,record,status='VERIFIED_LIVE',
                external_receipt={'privacy':'private','video_id':video_id})
    return {'status':'UPLOADED_PRIVATE','verified_live':True}
