"""Bounded real source-brief proof through the existing queue and renderer.

Separate stages allow GPU stop/readback before local rendering or upload.
"""
import argparse
import json
import pathlib
import sys
import time
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from newsroom.common import scoped,file_sha,digest,write_json


def prepare(root,topic,*,handoff=True):
    from cloud_production.session import model_profile
    from production_controller import Controller
    from rights_guardian import require_permitted
    from visual_qa import check_graphic
    from channel_voice import readiness
    from plan_v3_extensions import prepare as compile_evidence
    from plan_v3_features import DEFAULT_FLAGS
    root=pathlib.Path(root);path=scoped(root,'dossiers/'+topic+'.json');d=json.loads(path.read_text());channel=d['target_channel']
    if d.get('production_format')!='original_source_graphics' or d.get('third_party_media_used') is not False:raise ValueError('SOURCE_BRIEF_REQUIRED')
    profile,_,_=model_profile(root)
    cfg_path=root/'config/autonomous_production.json';cfg=json.loads(cfg_path.read_text())
    if handoff:
        for ch in ('the_paper_trail','cold_joburg'):cfg['channels'][ch]['voice_profile']['engines']['chatterbox']['model_profile_sha256']=digest(profile)
        cfg['channels'][channel]['enabled']=True
    # Global recurring activation stays disabled during this explicit canary.
    if handoff:write_json(cfg_path,cfg)
    elif cfg['channels'][channel]['voice_profile']['engines']['chatterbox']['model_profile_sha256']!=digest(profile):raise ValueError('RELEASE_MODEL_PROFILE_CHANGED')
    directory=scoped(root,'work/real_campaign/'+topic);directory.mkdir(parents=True,exist_ok=True)
    gates={}
    def gate(name,body):
        p=directory/(name+'.json');write_json(p,body);gates[name]={'status':body['status'],'path':str(p.relative_to(root)),'sha256':file_sha(p)}
    for source in d['source_manifest']:
        if file_sha(scoped(root,source['document_path']))!=source['document_sha256'] or file_sha(scoped(root,source['raw_path']))!=source['raw_sha256']:raise ValueError('SOURCE_CAPTURE_CHANGED')
    if not d['claims'] or any(c.get('state')!='reported' or c.get('editorial_review',{}).get('supported') is not True for c in d['claims']):raise ValueError('INDEPENDENT_SCRIPT_REVIEWS_REQUIRED')
    gate('evidence',{'status':'PASS','dossier_id':topic,'source_statements_only':True,'source_manifest':d['source_manifest'],
        'claims':d['claims'],'underlying_assertions_independently_confirmed':False})
    decisions=[require_permitted(a,topic,root=root) for a in d['media_assets']]
    gate('rights',{'status':'PASS','dossier_id':topic,'original_graphics_only':True,'decisions':decisions})
    graphics=[check_graphic(scoped(root,a['path']),a['graphic_metadata']) for a in d['media_assets']]
    if any(g['issues'] for g in graphics):raise ValueError('ACTUAL_GRAPHIC_QA_HELD')
    gate('quality',{'status':'PASS','source_script_word_count':d['script_word_count'],'editorial_form':d['editorial_form'],
        'counts_toward_longform_target':d['counts_toward_longform_target'],'graphic_checks':graphics,'render_qa_pending':True})
    approval=json.loads((root/'config/channel_voice_approval.json').read_text())['channels'][channel]
    if file_sha(scoped(root,approval['audition_path']))!=approval['audition_sha256']:raise ValueError('APPROVED_AUDITION_CHANGED')
    voice=cfg['channels'][channel]['voice_profile'];ready=readiness(root,voice)
    if ready['status']!='PREREQUISITES_VERIFIED_ONLY':raise ValueError('EXISTING_VOICE_PREREQUISITES_HELD')
    gate('voice',{'status':'PASS','owner_approval':approval,'prerequisites':ready,'model_profile_sha256':digest(profile)})
    from local_render_capacity import current_gate
    capacity_gate=current_gate(root,d['media_assets'][0]['path'])
    resource=root/capacity_gate['path'];capacity=json.loads(resource.read_text())
    if capacity['status']!='VERIFIED_LIVE' or capacity['expires_at']<=time.time():raise ValueError('MEASURED_LOCAL_CAPACITY_REQUIRED')
    gates['local_resource_safety']={'status':'VERIFIED_LIVE','path':str(resource.relative_to(root)),'sha256':file_sha(resource)}
    d['production_gates']=gates;write_json(path,d)
    if not handoff:return d
    c=Controller(root);c.maintain_identities(time.time());episode=c.put(channel,topic,time.time())
    with c.ledger.db() as db:row=dict(db.execute('SELECT * FROM episodes WHERE id=?',(episode,)).fetchone())
    result=c.progress(row)
    write_json(directory/'preparation.json',result)
    return result


def voice(root,topic):
    from cloud_production.session import Session
    root=pathlib.Path(root);proof=scoped(root,'work/real_campaign/'+topic+'/preparation.json');ready=json.loads(proof.read_text())
    target=set(ready['gpu_jobs']);session=Session(root)
    with session.queue.db() as c:
        rows=c.execute('SELECT id,status FROM jobs').fetchall()
        done={row['id'] for row in rows if row['status']=='completed'}
        if target<=done:return {'status':'ALREADY_COMPLETED','jobs':sorted(target)}
        # This explicit canary cannot consume or reorder unrelated GPU jobs.
        others=[row['id'] for row in c.execute("SELECT id FROM jobs WHERE queue='gpu' AND status IN ('queued','running','needs_reconciliation')") if row['id'] not in target]
        if others:raise ValueError('OTHER_GPU_BACKLOG_REQUIRES_RECONCILIATION')
    try:
        session.start();session.queue.observe(session.client.financial_snapshot())
        worker='real_canary_'+session.id
        if not session.queue.gpu_session(worker,time.time()):raise ValueError('SHARED_GPU_SESSION_HELD')
        try:
            for _ in range(len(target-done)):
                lease=session.queue.claim('gpu',worker)
                if lease['status']!='CLAIMED':raise ValueError('ACTUAL_GPU_ADMISSION_'+lease['status'])
                if lease['id'] not in target:raise ValueError('CANARY_JOB_SCOPE_MISMATCH')
                try:
                    result=session.transport(lease,session.queue);session.queue.finish(lease,result['artifact'],actual_cost_usd=result.get('actual_cost_usd'))
                    print(json.dumps({'status':'NARRATION_RETURNED','job_id':lease['id']}),flush=True)
                except Exception:
                    session.queue.cancel(lease['id']);raise
        finally:session.queue.end_gpu_session(worker)
        return {'status':'VERIFIED_LIVE','jobs':sorted(target)}
    finally:session.close()


def finish_stage(root,topic,stage):
    from production_controller import Controller
    from cloud_production.queue import Queue
    from cloud_production.production_handlers import handlers
    root=pathlib.Path(root);c=Controller(root);q=Queue(root)
    d=json.loads(scoped(root,'dossiers/'+topic+'.json').read_text());channel=d['target_channel']
    c.maintain_identities(time.time());episode=c.put(channel,topic,time.time())
    with c.ledger.db() as db:row=dict(db.execute('SELECT * FROM episodes WHERE id=?',(episode,)).fetchone())
    before=c.progress(row)
    name='render_qa' if stage=='render' else 'delivery'
    lease=q.claim(name,'bounded_real_canary')
    if lease['status']!='CLAIMED':return {'status':lease['status'],'episode':before}
    if lease['payload']['episode_id']!=episode:
        q.defer(lease,'CANARY_SCOPE_MISMATCH',count_attempt=False);raise ValueError('OTHER_EPISODE_NOT_IN_CANARY_SCOPE')
    try:
        result=handlers(c)[name](lease,q);q.finish(lease,result['artifact'])
    except Exception as exc:
        q.defer(lease,type(exc).__name__);raise
    with c.ledger.db() as db:row=dict(db.execute('SELECT * FROM episodes WHERE id=?',(episode,)).fetchone())
    after=c.progress(row)
    write_json(scoped(root,'work/real_campaign/'+topic+'/'+stage+'.json'),after)
    return after


def record_proof(root,topic):
    from production_controller import configuration
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from channel_policy import YouTubeQuotaLedger
    root=pathlib.Path(root);d=json.loads(scoped(root,'dossiers/'+topic+'.json').read_text());channel=d['target_channel']
    cfg=configuration(root);episode=digest([channel,topic])[:32];stamp='auto_'+episode[:20]
    state=json.loads((root/'state.json').read_text(encoding='utf-8-sig'))
    receipts=[x for x in state.get('uploads',[]) if x.get('key')==stamp+'_source_story' and x.get('privacy_requested')=='private' and x.get('privacy_verification',{}).get('verified') is True]
    if len(receipts)!=1:raise ValueError('ONE_ACTUAL_VERIFIED_PRIVATE_RECEIPT_REQUIRED')
    identity=json.loads((root/'config/oauth'/channel/'identity.json').read_text())
    expected=cfg['channels'][channel]['youtube_channel_id']
    credentials=Credentials.from_authorized_user_file(str(root/'config/oauth'/channel/'token.local.json'))
    quota=YouTubeQuotaLedger(root/'work/research/youtube_quota.sqlite3',identity['project_id']);quota.reserve('videos.list',channel_id=expected)
    video_id=receipts[0]['id'];yt=build('youtube','v3',credentials=credentials,cache_discovery=False)
    video=yt.videos().list(part='snippet,status',id=video_id).execute().get('items',[])
    if len(video)!=1 or video[0]['status']['privacyStatus']!='private' or video[0]['snippet']['channelId']!=expected:raise ValueError('ACTUAL_PRIVATE_DESTINATION_READBACK_FAILED')
    media=scoped(root,'out/'+stamp+'_source_story.mp4');qa=json.loads(media.with_name(media.stem+'_qa.json').read_text())
    if qa.get('full_decode_checked') is not True or qa.get('critical_failures')!=[]:raise ValueError('FULL_DECODE_AND_QA_REQUIRED')
    receipt={'privacy':'private','video_id':video_id,'channel_id':expected,'url':'https://www.youtube.com/watch?v='+video_id,
        'media_path':str(media.relative_to(root)),'media_sha256':file_sha(media),'dossier_id':topic,
        'actual_video_readback':video[0],'full_qa_path':str(media.with_name(media.stem+'_qa.json').relative_to(root)),
        'full_qa_sha256':file_sha(media.with_name(media.stem+'_qa.json')),'counts_toward_longform_target':d.get('counts_toward_longform_target',False),
        'material_type':'attributed source narration and original procedural graphics','synthetic_fixture':False}
    path=root/'reports/real_campaign/receipts.json';previous=json.loads(path.read_text()) if path.is_file() else {'channels':{}}
    previous.update(status='VERIFIED_LIVE',synthetic=False,private_only=True)
    previous['channels'][channel]=receipt;write_json(path,previous)
    return receipt


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('stage',choices=['prepare','voice','render','delivery','record-proof']);p.add_argument('--topic',required=True);p.add_argument('--root',default=str(pathlib.Path(__file__).resolve().parents[1]));a=p.parse_args()
    value=record_proof(pathlib.Path(a.root),a.topic) if a.stage=='record-proof' else (prepare if a.stage=='prepare' else voice)(pathlib.Path(a.root),a.topic) if a.stage in {'prepare','voice'} else finish_stage(pathlib.Path(a.root),a.topic,a.stage)
    print(json.dumps(value),flush=True)
