"""Bind selected story evidence to existing graphics, voice and resource gates."""
import json
import pathlib
import time
from newsroom.common import scoped,write_json,file_sha,digest
from .opportunities import validate_beats

def assert_selected(dossier):
    if dossier.get('story_research_version')!=2:return
    if dossier.get('story_selection',{}).get('outcome')!='SELECTED':raise ValueError('STORY_NOT_SELECTED')
    if not dossier.get('selected_opportunity'):raise ValueError('SELECTED_OPPORTUNITY_REQUIRED')


def assert_narration_evidence(dossier):
    """Hold unresolved named allegations before script or visual provider work."""
    if dossier.get('story_research_version') != 2 or dossier.get('target_channel') not in {'the_paper_trail', 'cold_joburg'}:
        return
    claims = dossier.get('research_claims') or dossier.get('claims', [])
    for claim in claims:
        if claim.get('truth_status') not in {'ALLEGED', 'DISPUTED'} or not claim.get('named_person_risk'):
            continue
        reply = claim.get('right_of_reply') or {}
        if not (claim.get('responses') or
                (reply.get('status') == 'response_recorded' and str(reply.get('response') or '').strip())):
            raise ValueError('NAMED_ALLEGATION_RIGHT_OF_REPLY_PENDING')


def retire_stale_handoff(controller,episode,dossier,*,force=False):
    """Retire pending obsolete work, preserving paid results and all history."""
    from cloud_production.queue import Queue
    from shared_quota import Deferred
    key='native_handoff:'+episode['id']
    with controller.ledger.db() as c:row=c.execute('SELECT value FROM controller_state WHERE key=?',(key,)).fetchone()
    if not row:return
    old=json.loads(row[0]);plan=json.loads(scoped(controller.root,old['base']['plan_path']).read_text())
    output=plan['outputs'][0]
    same=([i['narration'] for i in output['items'] if i.get('k')=='voiceover']==[b['text'] for b in dossier['beats']]
          and output.get('title')==dossier.get('title') and output.get('thumbnail_text')==dossier.get('thumbnail_text'))
    if same and not force:return
    queue=Queue(controller.root);ids=old.get('gpu_jobs',[])+[old.get('render_job'),old.get('delivery_job')]
    with queue.db() as c:jobs=[dict(c.execute('SELECT * FROM jobs WHERE id=?',(i,)).fetchone()) for i in ids if i]
    if any(j['status']=='running' or (j['remote_intent'] and j['status']!='completed') for j in jobs):
        raise Deferred('EDITORIAL_REPAIR_WAIT_ACTIVE_JOB_RECONCILIATION',time.time()+60)
    if any(j['queue'] in {'render_qa','delivery'} and j['status']=='completed' for j in jobs):
        raise ValueError('COMPLETED_OUTPUT_REQUIRES_SEPARATE_REVIEW_EPISODE')
    archive=scoped(controller.root,'work/autonomous/'+episode['id']+'/retired_native_'+digest(old)[:20]+'.json');write_json(archive,old)
    for job in jobs:
        if job['status']!='completed':queue.cancel(job['id'])
    with controller.ledger.db() as c:c.execute('DELETE FROM controller_state WHERE key=?',(key,))

def prepare(root,dossier,*,verified_cache=None,voice_profile=None):
    assert_selected(dossier);root=pathlib.Path(root);channel=dossier['target_channel']
    assert_narration_evidence(dossier)
    graphic=dossier.get('production_format')=='original_source_graphics'
    for source in dossier.get('source_captures',{}).values():
        if file_sha(scoped(root,source['path']))!=source['sha256']:raise ValueError('SOURCE_CAPTURE_CHANGED')
    if graphic:
        from .document_story import verify_narrative,write_narrative
        if dossier.get('narrative_revision')!=2 or dossier.get('narrative_quality_version')!=2:
            if any(not s.get('research_text') for s in dossier['sources'] if s.get('verified_article_body')):
                from .story_pipeline import StoryPipeline
                research=StoryPipeline(root)
                for source in dossier['sources']:
                    if source.get('verified_article_body') and not source.get('research_text'):
                        article,proof=research._capture(source)
                        if article.get('status')=='ok':source['research_text']=article.get('analysis_text',article['excerpt']);dossier.setdefault('source_captures',{})[source['url']]=proof
            dossier=write_narrative(root,dossier)
            write_json(root/'dossiers'/(dossier['topic_id']+'.json'),dossier)
        verify_narrative(root,dossier)
        from .visual_acquisition import acquire,enabled
        if enabled(root):dossier=acquire(root,dossier)
        elif not dossier.get('media_assets'):
            from .document_plan import assets
            dossier=assets(root,dossier)
        from .document_visuals import enabled as diagram_enabled,prepare as prepare_diagrams
        if diagram_enabled(root):
            # Review-bound generation does not mutate paid narration or change
            # a source-only claim into new facts. Cached review required by default.
            reviews=prepare_diagrams(root,dossier)
            byid={a['id']:a for a in dossier['media_assets']}
            for beat in dossier['beats']:
                for asset in reviews[beat['beat_id']]:
                    byid[asset['id']]=asset
                    ids=dossier['original_graphic_map'].setdefault(beat['beat_id'],[])
                    if asset['id'] not in ids:ids.append(asset['id'])
            dossier['media_assets']=list(byid.values())
            dossier['visual_bridge_revision']=digest(['reviewed_diagram_bridge_v1',
                dossier.get('visual_acquisition_manifest'),
                {k:[a['sha256'] for a in v] for k,v in sorted(reviews.items())}])
            write_json(root/'dossiers'/(dossier['topic_id']+'.json'),dossier)
    if graphic:
        for beat in dossier['beats']:beat['evidence_asset_ids']=dossier['original_graphic_map'][beat['beat_id']]
    else:
        from cloud_production.plan_handoff import checked_media
        checked_media(root,dossier)
    check=validate_beats(dossier,dossier['beats'],dossier['media_assets'])
    if check['status']!='PASS':raise ValueError('BEAT_EVIDENCE_GATE_HELD')
    from .claim_assessment import channel_eligible
    if not channel_eligible(dossier['claims'],channel)[0]:raise ValueError('CHANNEL_CLAIM_THRESHOLD_HELD')
    from rights_guardian import require_permitted
    decisions=[require_permitted(a,dossier['topic_id'],root=root) for a in dossier['media_assets']]
    from visual_qa import check_graphic
    graphics=[check_graphic(scoped(root,a['path']),a['graphic_metadata']) for a in dossier['media_assets'] if a.get('graphic_metadata')] if graphic else []
    if any(g['issues'] for g in graphics):raise ValueError('GRAPHIC_QA_HELD')
    cfg=json.loads((root/'config/autonomous_production.json').read_text())
    from channel_voice import readiness
    ready=readiness(root,voice_profile or cfg['channels'][channel]['voice_profile'],verified_cache=verified_cache) if graphic else {'status':'PREREQUISITES_VERIFIED_ONLY','source_audio_only':True}
    if ready['status']!='PREREQUISITES_VERIFIED_ONLY':raise ValueError('EXISTING_CHATTERBOX_PROFILE_HELD')
    from local_render_capacity import current_gate
    capacity_gate=current_gate(root,dossier['media_assets'][0]['path'])
    resource=scoped(root,capacity_gate['path']);capacity=json.loads(resource.read_text())
    if capacity.get('status')!='VERIFIED_LIVE' or capacity.get('expires_at',0)<=time.time():raise ValueError('LOCAL_CAPACITY_HELD')
    # New visual admission must not overwrite proofs pinned by already
    # completed narration jobs. Their audio remains reusable after re-planning.
    version=digest([dossier['media_assets'],dossier['claims'],dossier['beats'],check,ready])[:16]
    directory=root/'work/story_research/gates'/dossier['topic_id']/version;gates={}
    for name,body in {'evidence':{'claims':dossier['claims'],'beat_ledger':check},'rights':{'policy_compliance':decisions,'permission_not_inferred':True},
        'quality':{'graphic_checks':graphics,'full_render_qa_still_required':True},'voice':{'existing_profile':ready}}.items():
        path=directory/(name+'.json');write_json(path,{'status':'PASS',**body})
        gates[name]={'status':'PASS','path':str(path.relative_to(root)),'sha256':file_sha(path)}
    gates['local_resource_safety']={'status':'VERIFIED_LIVE','path':str(resource.relative_to(root)),'sha256':file_sha(resource)}
    dossier['production_gates']=gates;dossier['compiled_visual_bridge_version']=1 if dossier.get('visual_bridge_version') else 0
    dossier['compiled_visual_bridge_revision']=dossier.get('visual_bridge_revision')
    write_json(root/'dossiers'/(dossier['topic_id']+'.json'),dossier)
    return dossier

def upgrade_visual_plan(controller,episode,dossier,prepared):
    """Replace only a pending render; retain paid narration and old proofs."""
    from cloud_production.queue import Queue
    from .document_plan import plan
    queue=Queue(controller.root);key='native_handoff:'+episode['id']
    with controller.ledger.db() as c:row=c.execute('SELECT value FROM controller_state WHERE key=?',(key,)).fetchone()
    if not row:return
    state=json.loads(row[0])
    plan_revision=file_sha(controller.root/'sources/document_plan.py')
    if (state.get('visual_bridge_revision')==dossier.get('visual_bridge_revision') and
            state.get('visual_plan_revision')==plan_revision):return
    with queue.db() as c:render=c.execute('SELECT * FROM jobs WHERE id=?',(state['render_job'],)).fetchone()
    if not render or render['remote_intent'] or render['status'] in {'running','completed'}:return
    path,native,media=plan(controller,episode,dossier,prepared)
    base={**state['base'],'plan_path':str(path.relative_to(controller.root)),'plan_sha256':file_sha(path),'gates':dossier['production_gates'],
        'inputs':[{'id':a['id'],'path':a['path'],'sha256':a['sha256'],'kind':a['kind'],
            **{k:v for k,v in a.items() if k in {'rights_evidence','source_page','attribution','asset_type','editorial_channel','other_youtuber','reference_needed'}}} for a in media]}
    replacement=queue.enqueue({**base,'queue':'render_qa','run_stamp':state['run_stamp'],
        'depends_on':state['gpu_jobs'],'narration_required':bool(state['gpu_jobs'])})
    queue.cancel(state['render_job']);state.update(base=base,render_job=replacement,visual_bridge_version=1,
        visual_bridge_revision=dossier.get('visual_bridge_revision'),visual_plan_revision=plan_revision)
    with controller.ledger.db() as c:c.execute('INSERT OR REPLACE INTO controller_state VALUES(?,?)',(key,json.dumps(state)))

def legacy_research(controller,episode,dossier):
    """Re-enter old snippet-only backlog through real source research, once."""
    from .story_pipeline import StoryPipeline
    identity=digest(['legacy_research_v1',dossier['topic_id']])[:24]
    items=[{**s,'snippet':s.get('snippet') or s.get('article_excerpt') or s.get('title',''),
        'canonical_url':s['url'],'published_at':s.get('published_at')} for s in dossier.get('sources',[])]
    if not items:raise ValueError('VISUAL_RESOLVER_NO_SOURCE_URLS')
    result=StoryPipeline(controller.root).process(identity,items)
    children=result.get('dossiers',[])
    reason=result.get('reason')
    if reason=='LOW_EDITORIAL_VALUE_OR_DAILY_SCREEN_CAP':
        from .editorial_value import editorial_value_score
        from .story_config import load
        reason='LOW_EDITORIAL_VALUE' if max(editorial_value_score(items)['per_channel_score'].values())<load(controller.root)['MIN_EDITORIAL_SCORE'] else 'DAILY_SCREEN_CAP'
    if result.get('outcome')=='DEFERRED' or reason=='DAILY_SCREEN_CAP':
        controller.transition(episode['id'],'DEFERRED_QUOTA',{'reason':result.get('reason') or 'RESEARCH_PROVIDER_WAIT'})
        return {'id':episode['id'],'channel':episode['channel'],'state':'DEFERRED_QUOTA','blockers':[result.get('reason','RESEARCH_PROVIDER_WAIT')]}
    for topic in children:
        child=json.loads(scoped(controller.root,'dossiers/'+topic+'.json').read_text())
        controller.put(child['target_channel'],topic,time.time())
    reason=('RESEARCH_ROUTED_TO_CHANNEL_STORY' if children else result.get('reason') or 'VISUAL_RESOLVER_RESEARCH_INCOMPLETE')
    # Snippet copies formerly put into all three channel queues are not three
    # independent producible stories. Keep history and route researched work.
    controller.transition(episode['id'],'FAILED_FINAL',{'reason':reason,'researched_dossiers':children})
    return {'id':episode['id'],'channel':episode['channel'],'state':'FAILED_FINAL','blockers':[reason],'routed_dossiers':children}

def render_gate(root,dossier):
    if dossier.get('story_research_version')!=2:return
    assert_selected(dossier)
    if dossier.get('target_channel')!='klippingsa':
        from .document_story import verify_narrative
        verify_narrative(root,dossier)
    for asset in dossier.get('media_assets',[]):
        if file_sha(scoped(root,asset.get('path') or asset['local_path']))!=asset['sha256']:raise ValueError('STORY_EVIDENCE_ASSET_CHANGED')
    result=validate_beats(dossier,dossier['beats'],dossier.get('media_assets',[]))
    if result['status']!='PASS':raise ValueError('STORY_RENDER_LEDGER_HELD')

def public_review(root,dossier):
    if dossier.get('story_research_version')!=2:return True
    from .story_config import load
    if load(root)['AUTO_PUBLIC_FOR_STORY_RESEARCH']:
        from .claim_assessment import channel_eligible
        assert_selected(dossier)
        if not channel_eligible(dossier['claims'],dossier['target_channel'])[0]:return False
        render_gate(root,dossier)
        return True
    from newsroom.common import digest
    path=pathlib.Path(root)/'work/story_research/public_reviews'/(dossier['topic_id']+'.json')
    try:review=json.loads(path.read_text())
    except (OSError,ValueError):return False
    return review.get('human_approved') is True and review.get('dossier_sha256')==digest(dossier)
