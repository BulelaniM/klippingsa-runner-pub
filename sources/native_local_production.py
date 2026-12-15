"""Bounded local output mode of the EXISTING controller/queue/renderer.

No uploader, Pod lifecycle client, synthetic stories, or second compositor.
"""
import contextlib
import copy
import json
import os
import re
import pathlib
import socket
import time
import traceback
import uuid
from newsroom.common import write_json, scoped, file_sha


def companion_short(documentary,root=None):
    """Build a fact-first re-cut from complete, already-reviewed source sentences."""
    beats=[b for b in documentary['items'] if b.get('k')=='voiceover']
    if not beats:raise ValueError('SOURCE_REVIEWED_SHORT_BEATS_REQUIRED')
    from sources.story_identity import sentences
    from cut_scorer import sentence_completeness, score_join
    first=sentences(beats[0].get('narration',''))
    second=sentences(beats[1].get('narration','')) if len(beats)>1 else []
    # The first sentence in the first beat is a rhetorical question. Lead with
    # its complete factual ruling sentence, then close on the next beat's
    # complete question as an open loop. Both are verbatim source-reviewed text.
    factual=next((s for s in first if re.search(r'\b(?:secured|judgment|order|ruled|found|R\s?\d)',s,re.I)),None)
    loop=next((s for s in second if s.rstrip().endswith('?')),None)
    end_beat = beats[1] if len(beats) > 1 else beats[0]
    words_per_second = 1.9
    if factual and not loop:
        # A documentary need not contain a rhetorical question. A documented
        # unresolved consequence can close the cut without inventing one.
        words_per_second = 2.2
        for beat in reversed(beats[1:]):
            for sentence in sentences(beat.get('narration', '')):
                seconds = len((factual + ' ' + sentence).split()) / words_per_second
                if (25 <= seconds <= 35 and sentence_completeness(sentence)[0] and
                        re.search(r'\b(?:pending|further consideration|probe|investigation|remains|awaiting)\b', sentence, re.I)):
                    loop, end_beat = sentence, beat
                    break
            if loop:
                break
    if not factual or not loop:raise ValueError('SOURCE_REVIEWED_FACT_FIRST_SENTENCE_AND_OPEN_LOOP_REQUIRED')
    if not sentence_completeness(factual)[0] or not sentence_completeness(loop)[0]:
        raise ValueError('SHORT_SENTENCE_BOUNDARY_VALIDATION_FAILED')
    narration=factual+' '+loop
    # Keep the duration bounded using the existing cut scorer's sentence and
    # join criteria. The compositor measures the realized duration at render.
    estimated_seconds=len(narration.split())/words_per_second
    if not 25<=estimated_seconds<=35:raise ValueError('FACT_FIRST_SHORT_OUTSIDE_25_TO_35_SECOND_ESTIMATE')
    scored=score_join({'k':'narration','narration':factual,'s':0,'e':1},
                      {'k':'narration','narration':loop,'s':1,'e':2})
    if scored.get('factors',{}).get('sentence_completeness',0)<80:
        raise ValueError('CUT_SCORER_REJECTED_SHORT_SENTENCE_BOUNDARIES')
    selected=[copy.deepcopy(beats[0])]
    selected[0]['narration']=narration
    for key in ('claim_ids', 'research_refs'):
        selected[0][key] = list(dict.fromkeys([*beats[0].get(key, []), *end_beat.get(key, [])]))
    selected[0]['source_beat_ids']=list(dict.fromkeys(
        [beats[0].get('beat_id'), end_beat.get('beat_id')]))
    selected[0]['short_cut_receipt']={'basis':'WHOLE_SOURCE_REVIEWED_SENTENCES','sentences':[factual,loop],
        'estimated_duration_seconds':round(estimated_seconds,2),'cut_score':scored,
        'open_loop':True,'fact_first':True}
    visuals=[]
    dossier_path=(scoped(root,'dossiers/'+str(documentary.get('dossier_id'))+'.json')
                  if root is not None and documentary.get('dossier_id') else None)
    workspace_dossier=bool(dossier_path and dossier_path.is_file())
    if workspace_dossier:
        # Build a Short-specific graphic for the exact re-cut and select only
        # already licensed contextual photos. Reusing the full-beat card here
        # would display claims that the Short does not narrate.
        from rights_guardian import require_permitted
        from sources.evidence_cards import create as create_evidence_card
        dossier=json.loads(dossier_path.read_text(encoding='utf-8'))
        photos=[a for a in dossier.get('media_assets',[]) if a.get('asset_type')=='source_image'
                and a.get('visual_basis') in {'licensed_historical_context', 'licensed_model_context_not_specific_seized_vehicle'}
                and a.get('rights_evidence',{}).get('basis')=='license'
                and a.get('rights_evidence',{}).get('verified') is True]
        photos=list({a['sha256']:a for a in photos}.values())
        if len(photos)<3:raise ValueError('SHORT_REQUIRES_THREE_DISTINCT_LICENSED_CONTEXT_PHOTOS')
        for asset in photos[:3]:
            require_permitted(asset,documentary['dossier_id'],root=root)
            asset_path=scoped(root,asset.get('path') or asset.get('local_path'))
            if file_sha(asset_path)!=asset['sha256']:
                raise ValueError('SHORT_CONTEXT_PHOTO_HASH_MISMATCH')
            visuals.append({'asset_path':str(asset_path),'asset_sha256':asset['sha256'],
                'media_type':'photo','visual_role':'illustrative_stock','s':0,
                'e':asset.get('duration_seconds',10),'duration_seconds':asset.get('duration_seconds'),
                'editorial_template':'photo_lower_third','original_asset':copy.deepcopy(asset)})
        source_ids=list(dict.fromkeys(selected[0].get('research_refs',[])))
        source_beat = next((b for b in dossier.get('beats', []) if b['beat_id'] == selected[0]['beat_id']), {})
        card_beat={'beat_id':selected[0]['beat_id'],'claim_ids':selected[0]['claim_ids'],
                   'source_ids':source_ids,'text':narration,
                   'headline':source_beat.get('headline') or dossier.get('thumbnail_text') or 'Documented finding'}
        card=create_evidence_card(root,dossier,card_beat)
        require_permitted(card,documentary['dossier_id'],root=root)
        card_row={'asset_path':str(scoped(root,card['path'])),'asset_sha256':card['sha256'],
            'media_type':'photo','visual_role':'source_evidence','s':0,'e':10,
            'duration_seconds':10,'editorial_template':'number_callout','original_asset':card}
        by_id={a['id']:a for a in dossier.get('media_assets',[])}
        diagrams=[]
        for beat_id in selected[0]['source_beat_ids']:
            for asset_id in dossier.get('original_graphic_map',{}).get(beat_id,[]):
                asset=by_id.get(asset_id,{})
                if (asset.get('asset_type')=='procedural_graphic' and
                        asset.get('graphic_metadata',{}).get('explanatory_diagram')):
                    require_permitted(asset,documentary['dossier_id'],root=root)
                    diagrams.append(asset)
                    break
        if len(diagrams)<2:raise ValueError('SHORT_REQUIRES_TWO_SOURCE_BEAT_EXPLANATORY_DIAGRAMS')
        diagram_rows=[]
        for asset in diagrams[:2]:
            diagram_path=scoped(root,asset['path'])
            diagram_rows.append({'asset_path':str(diagram_path),'asset_sha256':asset['sha256'],
                'media_type':'photo','visual_role':'source_evidence','s':0,'e':10,
                'duration_seconds':10,'editorial_template':'diagram','original_asset':copy.deepcopy(asset)})
        # Interleave cards and reviewed diagrams with each licensed photo.
        # With the renderer's 2.5-second Short cadence, the photograph changes
        # every five seconds and no identical photo appears consecutively.
        visuals=[visuals[0],card_row,visuals[1],diagram_rows[0],visuals[2],diagram_rows[1]]
    else:
        # Callers without a workspace cannot mint a new claims-bound card;
        # retain only the original visual rows and let downstream gates decide.
        visuals=[copy.deepcopy(v) for v in beats[0].get('visuals',[])]
    selected[0]['visuals']=visuals
    if workspace_dossier and len(visuals)<6:
        raise ValueError('SHORT_REQUIRES_THREE_PHOTOS_CARD_AND_TWO_REVIEWED_DIAGRAMS')
    result={**copy.deepcopy(documentary),'id':'companion_short','tier':1,'profile':'short',
            'label':'Source-led companion Short','items':copy.deepcopy(selected),
            'counts_toward_longform_target':False,'companion_of':documentary['id'],
            'short_selection_basis':'CUT_SCORER_VERIFIED_FACT_FIRST_COMPLETE_SENTENCES_OPEN_LOOP',
            'caption_word_highlight_color':'white'}
    for item in result['items']:
        item['caption_word_highlight_color']='white';item['caption_bottom_margin_short']=500
    if root is not None:
        # Re-render source-reviewed explanatory graphics on the compositor's
        # native 9:16 canvas; scaling a 16:9 diagram to portrait crops evidence
        # text and places subtitles over its source footer.
        from portrait_graphics import create
        for item in result['items']:
            for visual in item.get('visuals',[]):
                asset=visual.get('original_asset',{})
                if asset.get('asset_type')!='procedural_graphic' or not asset.get('rights_evidence',{}).get('creation_path'):
                    continue
                receipt=json.loads(scoped(root,asset['rights_evidence']['creation_path']).read_text(encoding='utf-8'))
                portrait=create(root,asset)
                visual.update(asset_path=str(scoped(root,portrait['path'])),asset_sha256=portrait['sha256'],original_asset=portrait)
    return result


@contextlib.contextmanager
def local_policy():
    values={'SA_VIRAL_BOT_DISABLE_UPLOADS':'1','SA_VIRAL_BOT_NO_PUBLISH':'1',
            'SA_VIRAL_BOT_DISABLE_PAID_GEMINI':'1','SA_VIRAL_BOT_USE_OLLAMA_ONLY':'0',
            'SA_VIRAL_BOT_LOCAL_PRODUCTION':'1',
            'SA_BOT_DEV_QUALITY_UPGRADE':'1'}
    before={k:os.environ.get(k) for k in values}
    os.environ.update(values)
    original_dns=socket.getaddrinfo
    def dns(host,*args,**kwargs):
        name=(host.decode() if isinstance(host,bytes) else str(host)).lower().rstrip('.')
        if name=='googleapis.com' or name.endswith('.googleapis.com'):
            from .independent_review import HOST, enabled, network_allowed
            if name != HOST or not enabled() or not network_allowed.get():
                raise PermissionError('GOOGLE_API_NETWORK_DISABLED_FOR_LOCAL_PRODUCTION')
        return original_dns(host,*args,**kwargs)
    socket.getaddrinfo=dns
    try:yield
    finally:
        socket.getaddrinfo=original_dns
        for key,value in before.items():
            if value is None:os.environ.pop(key,None)
            else:os.environ[key]=value


def approved_local_kokoro_profile(root,channel):
    """Build a per-run PT fallback from existing owner approval and local cache.

    This never edits the saved Chatterbox-primary channel profile. The fallback
    is usable only for its already-approved channel and pinned local artifacts.
    """
    if channel!='the_paper_trail':return None
    root=pathlib.Path(root)
    prepared=root/'config/channel_voice_profiles.prepared.json'
    license_path=root/'reports/autonomous_production_20261027/voice_auditions/kokoro_license.json'
    runtime_pin=root/'reports/native_production_integration/kokoro_runtime_pin.json'
    if not prepared.is_file() or not license_path.is_file() or not runtime_pin.is_file():return None
    value=json.loads(prepared.read_text(encoding='utf-8'))
    fallback=value.get('fallback_audition',{})
    license_record=json.loads(license_path.read_text(encoding='utf-8'))
    pin=json.loads(runtime_pin.read_text(encoding='utf-8'))
    if (fallback.get('approved_for')!=channel or fallback.get('voice')!='Kokoro af_heart' or
            license_record.get('owner_approved_channel')!=channel or license_record.get('voice_id')!='af_heart' or
            license_record.get('license')!='Apache-2.0' or license_record.get('commercial_use_compatible') is not True):
        return None
    cache=(pathlib.Path.home()/'.cache'/'huggingface').resolve()
    repo=cache/'hub/models--hexgrad--Kokoro-82M'
    ref=repo/'refs/main'
    if not ref.is_file():return None
    revision=ref.read_text(encoding='utf-8').strip()
    if not re.fullmatch(r'[0-9a-f]{40}',revision):return None
    snapshot=repo/'snapshots'/revision
    files={'model_path':snapshot/'kokoro-v1_0.pth','config_path':snapshot/'config.json','voice_path':snapshot/'voices/af_heart.pt'}
    hashes={key:file_sha(path) for key,path in files.items() if path.is_file()}
    if (set(hashes)!=set(files) or hashes['model_path']!=license_record.get('model_sha256') or
            pin.get('snapshot_revision')!=revision or pin.get('voice_id')!='af_heart' or
            pin.get('model_sha256')!=hashes['model_path'] or pin.get('config_sha256')!=hashes['config_path'] or
            pin.get('voice_sha256')!=hashes['voice_path'] or pin.get('license_record_sha256')!=file_sha(license_path) or
            pin.get('test_audio_sha256')!=file_sha(root/pin.get('test_audio_path',''))):return None
    return {'voice':'Kokoro af_heart','tts_order':['kokoro'],'owner_approved':True,
        'license_permission_verified':True,'quality_basis':'OWNER_APPROVED_PAPER_TRAIL_FALLBACK_BOUNDED_SYNTHESIS_PASSED',
        'local_per_run_fallback':True,'primary_preserved':'chatterbox',
        'engines':{'kokoro':{'execution':'local_cpu','repo_id':'hexgrad/Kokoro-82M','lang_code':'a',
            'voice_id':'af_heart','owner_approved_channel':channel,'model_cache':str(cache),
            'snapshot_path':str(snapshot),'snapshot_revision':revision,
            'license_record':str(license_path.relative_to(root)),'license_record_sha256':file_sha(license_path),
            'model_path_sha256':hashes['model_path'],'config_path_sha256':hashes['config_path'],
            'voice_path_sha256':hashes['voice_path'],'speed':1.0,'sample_rate':24000,
            'sentence_pause_seconds':0.22}}}


def existing_worker(root,queue):
    """Attach only; the original signed transport owns execution and budgets.

    Never call Session.start/close: those methods can bootstrap packages and
    change Pod lifecycle. An already running worker and scoped token are needed.
    """
    path=pathlib.Path(root)/'config/cloud_worker_connection.local.json'
    if not path.is_file():return None
    if len(os.environ.get('SA_BOT_CLOUD_WORKER_TOKEN',''))<32:
        raise ValueError('EXISTING_WORKER_SCOPED_TOKEN_REQUIRED')
    value=json.loads(path.read_text(encoding='utf-8-sig'))
    if value.get('pod_id')!=queue.cfg['pod_id']:
        raise ValueError('EXISTING_WORKER_POD_BINDING_MISMATCH')
    from cloud_production.offload import Client
    transport=Client(queue,value['endpoint'])
    from cloud_production.runpod_v2 import RunpodV2
    # Read-only current balance/storage observation; the original Queue.claim
    # and Client enforce cumulative ceilings, reserve and activation expiry.
    client=RunpodV2(root=root)
    if client.pod_id!=value['pod_id']:raise ValueError('EXISTING_WORKER_POD_BINDING_MISMATCH')
    queue.observe(client.financial_snapshot())
    return transport


def run(root,*,episode_id=None,report=None):
    from production_controller import Controller
    from operator_controls import read
    from tools.sa_autonomy_native.native_bridge.real_queue import queue_snapshot
    from cloud_production.queue import Queue
    root=pathlib.Path(root).resolve()
    if root.name!='sa_viral_bot_dev_planv2_gate_20261014_172223':
        raise ValueError('LOCAL_SPRINT_REQUIRES_DEVELOPMENT_ROOT')
    report=pathlib.Path(report).resolve() if report else root/'reports/native_production_integration'
    report.mkdir(parents=True,exist_ok=True)
    receipt={'status':'HOLD','started_epoch':time.time(),'production':'HOLD_NOT_DEPLOYED',
             'uploads':0,'paid_gemini_calls':0,'pod_lifecycle_actions':0,'steps':[]}
    controller=None;owner='local_story_'+uuid.uuid4().hex;fence=None
    from .independent_review import enabled as gemini_review_enabled, attempt_count
    review_before = attempt_count(root) if gemini_review_enabled() else None
    with local_policy():
      try:
        snap=queue_snapshot(root);write_json(report/'queue_inspection.json',snap)
        candidate=snap.get('selected')
        if episode_id:
            # Explicit selection must still exist in the real durable backlog.
            ep=next((e for e in snap['episodes'] if e['id']==episode_id),None)
            blocked=next((e['selection_blocker'] for e in snap.get('episode_diagnostics',[]) if e['episode_id']==episode_id),None)
            if not ep or blocked:raise ValueError('REQUESTED_EPISODE_NOT_DUE_OR_BLOCKED:'+str(blocked))
            candidate={'story_id':ep['id'],'episode':ep,'candidate_origin':'controller_episode_backlog'}
        if not candidate or not candidate.get('episode'):raise ValueError('NO_EXISTING_CONTROLLER_EPISODE')
        ep=candidate['episode'];receipt['candidate']=candidate
        paused=read(root)['paused']
        receipt['scheduler_paused']=paused
        receipt['scheduled_activation']=False
        # An explicitly requested one-episode local file proof is not a
        # scheduler activation and cannot deliver media. Keep pause for every
        # unattended/discovery run while allowing this bounded local proof.
        if paused and not episode_id:raise ValueError('OPERATOR_PAUSED')
        controller=Controller(root);controller.local_only=True
        frozen = os.environ.get('SA_BOT_DEV_FROZEN_CHATTERBOX') == '1' and ep['channel'] in {'the_paper_trail', 'cold_joburg'}
        local_voice=None if frozen else approved_local_kokoro_profile(root,ep['channel'])
        if frozen:
            voice = controller.cfg['channels'][ep['channel']]['voice_profile']
            if voice.get('tts_order') != ['chatterbox']:
                raise ValueError('FROZEN_CHATTERBOX_PROFILE_REQUIRED')
            voice['engines']['chatterbox']['execution'] = 'local_cpu_frozen'
            receipt['narration_backend'] = {'status': 'FROZEN_LOCAL_CHATTERBOX_SELECTED', 'execution': 'CPU_OFFLINE'}
        elif local_voice:
            controller.cfg['channels'][ep['channel']]['voice_profile']=local_voice
            receipt['narration_backend']={'status':'PINNED_LOCAL_FALLBACK_SELECTED','voice':local_voice['voice'],
                'channel':ep['channel'],'primary_preserved':'Chatterbox','execution':'CPU_OFFLINE',
                'license_record_sha256':local_voice['engines']['kokoro']['license_record_sha256'],
                'snapshot_revision':local_voice['engines']['kokoro']['snapshot_revision']}
        else:receipt['narration_backend']={'status':'NO_OWNER_APPROVED_LOCAL_FALLBACK','primary':'Chatterbox'}
        fence=controller.ledger.lease('production-controller',owner,seconds=3600)
        if fence is None:raise ValueError('CONTROLLER_ALREADY_RUNNING')
        if frozen:
            from newsroom.common import digest
            with controller.ledger.db() as c:
                prior=c.execute('SELECT value FROM controller_state WHERE key=?',
                                ('native_handoff:'+ep['id'],)).fetchone()
            if prior and (json.loads(prior[0]).get('local_voice') or {}).get('voice_profile_sha256') != digest(voice):
                raise ValueError('FROZEN_CHATTERBOX_REQUIRES_FRESH_HANDOFF')
        # Existing admission, evidence, visual acquisition, script and EDL path.
        for number in range(4):
            with controller.ledger.db() as c:
                ep=dict(c.execute('SELECT * FROM episodes WHERE id=?',(ep['id'],)).fetchone())
            event=controller.progress(ep);receipt['steps'].append(event)
            write_json(report/'local_execution.json',receipt)
            state=event.get('state')
            if state=='QA_PASSED':
                with controller.ledger.db() as c:
                    handoff=json.loads(c.execute('SELECT value FROM controller_state WHERE key=?',('native_handoff:'+ep['id'],)).fetchone()[0])
                with Queue(root).db() as c:row=c.execute('SELECT artifact FROM jobs WHERE id=?',(handoff['render_job'],)).fetchone()
                qa=json.loads(scoped(root,row[0]).with_suffix('.full_qa.json').read_text())
                from tools.sa_autonomy_native.native_bridge.real_queue import probe_media
                formats=[];documentary=None
                for output in qa['outputs']:
                    media=scoped(root,output['path'])
                    if file_sha(media)!=output['sha256']:raise ValueError('LOCAL_MEDIA_CHANGED_AFTER_QC')
                    form=probe_media(media).get('form')
                    formats.append(form)
                    if form=='DOC_16_9':documentary=(media,output)
                    from tools.sa_autonomy_native.auto_operator import objective_media_qc
                    quality=objective_media_qc(media)
                    output['independent_ffmpeg_qc']=quality
                    if not quality.get('passed'):
                        raise ValueError('INDEPENDENT_FFMPEG_MEDIA_QC_HELD')
                if sorted(formats)!=['DOC_16_9','SHORT_9_16']:
                    raise ValueError('GENUINE_DOCUMENTARY_AND_SHORT_PAIR_REQUIRED')
                if documentary is None:
                    raise ValueError('DOCUMENTARY_OUTPUT_MISSING')
                # Step 4B bridge: publish the verified documentary where the
                # installed selector/evaluator can see it, byte-identical.
                import shutil
                doc_media,doc_output=documentary
                dest=root/'work'/'native_production'/f'final_documentary_{doc_output["sha256"][:16]}.mp4'
                dest.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(doc_media,dest)
                if file_sha(dest)!=doc_output['sha256']:
                    raise ValueError('STEP4B_BRIDGE_COPY_MISMATCH')
                receipt.update(status='LOCAL_RENDER_PAIR_QC_COMPLETE',outputs=qa['outputs'],step4b_documentary=str(dest))
                break
            if not event.get('render_job'):
                raise ValueError('EPISODE_ADMISSION_HELD:'+','.join(event.get('blockers',[])))
            queue=Queue(root);queue.cfg['enabled']=True
            # Cache first, otherwise attach to an already configured worker.
            # Neither route is allowed to start/stop/bootstrap a Pod.
            from cloud_production.narration_cache import adopt_completed,completed_job
            pending=[];transport=None;transport_checked=False
            for job in event.get('gpu_jobs',[]):
                with queue.db() as c:
                    row=c.execute('SELECT * FROM jobs WHERE id=?',(job,)).fetchone()
                    if queue._valid_completed(c,row):continue
                payload=json.loads(row['payload'])
                origin=completed_job(root,payload['narration'],payload['channel'],payload['voice_profile_sha256'],payload['model_profile_sha256'])
                if not origin and not transport_checked:
                    transport=existing_worker(root,queue);transport_checked=True
                lease=queue.claim('gpu',owner,job_ids={job},local_channel=ep['channel'])
                if lease['status']!='CLAIMED':pending.append({'job':job,'reason':lease['status']});continue
                artifact=adopt_completed(root,lease,queue)
                if artifact:queue.finish(lease,artifact['artifact'])
                elif transport is not None:
                    try:
                        result=transport(lease,queue)
                        queue.finish(lease,result['artifact'],actual_cost_usd=result.get('actual_cost_usd'))
                    except Exception:
                        # Preserve uncertain remote intent; never retry a POST
                        # after a timeout without signed reconciliation.
                        queue.defer(lease,'EXISTING_WORKER_ATTEMPT_REQUIRES_REVIEW',count_attempt=False)
                        raise
                else:
                    queue.defer(lease,'EXISTING_CHATTERBOX_WORKER_REQUIRED_NO_LIFECYCLE',count_attempt=False)
                    pending.append({'job':job,'reason':'NO_SIGNED_NARRATION_CACHE_OR_VERIFIED_CURRENT_WORKER'})
            if pending:
                receipt['narration_blockers']=pending
                raise ValueError('EXISTING_CHATTERBOX_WORKER_REQUIRED_NO_LIFECYCLE')
            from cloud_production.production_handlers import handlers
            # Only render_qa is selected, never run a whole scheduling tick.
            released=queue.release_local_render_retry(event['render_job'],ep['id'])
            if released:
                receipt['steps'].append({'state':'LOCAL_RETRY_RELEASED_AFTER_ENGINE_FIX','render_job':event['render_job']})
            lease=queue.claim('render_qa',owner,job_ids={event['render_job']},local_channel=ep['channel'])
            if lease['status']!='CLAIMED':raise ValueError('LOCAL_RENDER_ADMISSION:'+lease['status'])
            try:
                result=handlers(controller)['render_qa'](lease,queue)
                queue.finish(lease,result['artifact'])
            except BaseException:
                queue.defer(lease,'LOCAL_RENDER_FAILED_SEE_NATIVE_RECEIPT',count_attempt=True)
                raise
        else:raise ValueError('LOCAL_STORY_PROGRESS_LIMIT')
      except Exception as exc:
        receipt.update(status='PIPELINE_STALLED_WARNING',blocker=str(exc),exception_type=type(exc).__name__)
        if getattr(exc, 'retry_at', None) is not None:
            receipt['retry_at'] = exc.retry_at
        (report/'failure_trace.txt').write_text(traceback.format_exc(),encoding='utf-8')
        # Persist truthful failure without inventing admission or a new story.
        if controller and fence is not None and receipt.get('candidate'):
            identity=receipt['candidate']['episode']['id']
            with controller.ledger.db() as c:current=c.execute('SELECT state FROM episodes WHERE id=?',(identity,)).fetchone()[0]
            if current not in {'BLOCKED_RIGHTS','BLOCKED_EXTERNAL','NEEDS_HUMAN_AUTH','FAILED_FINAL'}:
                controller.transition(identity,'FAILED_RECOVERABLE',{'reason':str(exc)[:500]})
      finally:
        if os.environ.get('SA_BOT_DEV_FROZEN_CHATTERBOX') == '1':
            from channel_chatterbox import close_canary_worker
            close_canary_worker()
        if controller and fence is not None:controller.ledger.release('production-controller',owner,fence)
        if review_before is not None:
            receipt['gemini_review_attempts'] = max(0, attempt_count(root) - review_before)
            receipt['paid_gemini_calls'] = None  # Invoice charges are not established by the request ledger.
        receipt['finished_epoch']=time.time()
        write_json(report/'local_execution.json',receipt)
    return receipt
