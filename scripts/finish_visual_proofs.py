"""Verify real proof files/uploads and import their receipts without re-upload.

Run validate before guarded source rollout, import after it. Production must
remain paused during import. Provider spend/quotas are retained, never reset.
"""
import argparse
import hashlib
import json
import os
import pathlib
import shutil
import sqlite3
import sys
import time

DEV=pathlib.Path(__file__).resolve().parents[1]
PROD=pathlib.Path(r'C:\Users\Bulel\sa_viral_bot')
STAGE=DEV/'work/visual_bridge_runtime'
REPORT=DEV/'reports/visual_bridge_20261029'

def sha(path):return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()

def validate():
    sys.path.insert(0,str(STAGE));os.environ['SA_BOT_ROOT']=str(STAGE)
    from production_controller import Controller
    from cloud_production.plan_handoff import advance
    from cloud_production.queue import Queue
    from cloud_production.runpod_v2 import RunpodV2
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from channel_policy import YouTubeQuotaLedger,verify_destination
    c=Controller(STAGE);q=Queue(STAGE)
    with c.ledger.db() as db:second=db.execute("SELECT value FROM controller_state WHERE key='visual_proof_second_episode'").fetchone()[0]
    results=[]
    for episode in ['d3c2ca141d8fdfb7a7312fc49b2b9e47',second]:
        with c.ledger.db() as db:
            row=dict(db.execute('SELECT * FROM episodes WHERE id=?',(episode,)).fetchone())
            state=json.loads(db.execute('SELECT value FROM controller_state WHERE key=?',('native_handoff:'+episode,)).fetchone()[0])
        d=json.loads((STAGE/'dossiers'/(row['dossier']+'.json')).read_text())
        native=json.loads((STAGE/state['base']['plan_path']).read_text())
        # Complete the existing state machine from actual queue receipts. This
        # never manufactures a render or upload or skips a media check.
        result={'state':'UPLOADED_PRIVATE'} if row['state']=='UPLOADED_PRIVATE' else advance(c,row,d,native.get('newsroom_manifest',{}))
        if result.get('state')!='UPLOADED_PRIVATE':raise RuntimeError('PROOF_UPLOAD_NOT_COMPLETE:'+episode)
        with q.db() as db:
            render=db.execute('SELECT * FROM jobs WHERE id=?',(state['render_job'],)).fetchone()
            delivery=db.execute('SELECT * FROM jobs WHERE id=?',(state['delivery_job'],)).fetchone()
        if render['status']!='completed' or delivery['status']!='completed':raise RuntimeError('REAL_COMPLETION_REQUIRED')
        qa_path=pathlib.Path(render['artifact']).with_suffix('.full_qa.json');qa=json.loads(qa_path.read_text())
        for output in qa['outputs']:
            if sha(STAGE/output['path'])!=output['sha256'] or output['qa'].get('full_decode_checked') is not True or output['qa'].get('critical_failures')!=[]:
                raise RuntimeError('VERIFIED_REAL_MEDIA_REQUIRED')
        receipts=json.loads(pathlib.Path(delivery['artifact']).read_text())
        identity=json.loads((STAGE/'config/oauth'/row['channel']/'identity.json').read_text());expected=c.cfg['channels'][row['channel']]['youtube_channel_id']
        quota=YouTubeQuotaLedger(STAGE/'work/research/youtube_quota.sqlite3',identity['project_id'])
        service=build('youtube','v3',credentials=Credentials.from_authorized_user_file(str(STAGE/'config/oauth'/row['channel']/'token.local.json')),cache_discovery=False)
        verify_destination(service,expected,quota_ledger=quota)
        acquired=json.loads((STAGE/d['visual_acquisition_manifest']).read_text())
        used={v['original_asset']['id'] for o in native['outputs'] for i in o['items'] for v in i.get('visuals',[]) if v.get('original_asset')}
        source_media=[a for a in acquired['source_assets'] if a['id'] in used]
        if not source_media:raise RuntimeError('REAL_PHOTOGRAPH_OR_FOOTAGE_PROOF_REQUIRED')
        for receipt in receipts:
            video=receipt['id'];quota.reserve('videos.list',channel_id=expected)
            live=service.videos().list(part='snippet,status',id=video).execute()['items'][0]
            if live['snippet']['channelId']!=expected or live['status']['privacyStatus']!='private':raise RuntimeError('LIVE_PRIVATE_DESTINATION_MISMATCH')
            # Credit all actual footage, including geographic context. This
            # uses the same acquired asset records as the render, never a new
            # supplied source, and never changes video visibility.
            credits='\n\nVisual references (context footage / source photographs):\n'+'\n'.join(dict.fromkeys(a['attribution']+': '+a['source_page'] for a in source_media))
            if any(a['source_page'] not in live['snippet']['description'] for a in source_media):
                snippet={k:live['snippet'][k] for k in ['title','description','tags','categoryId'] if k in live['snippet']}
                snippet['description']=snippet['description'][:max(0,4900-len(credits))]+credits
                quota.reserve('videos.update',channel_id=expected)
                service.videos().update(part='snippet',body={'id':video,'snippet':snippet}).execute()
            quota.reserve('videos.list',channel_id=expected)
            after=service.videos().list(part='snippet,status',id=video).execute()['items'][0]
            if after['status']['privacyStatus']!='private' or any(a['source_page'] not in after['snippet']['description'] for a in source_media):raise RuntimeError('CREDIT_OR_PRIVACY_READBACK_FAILED')
        results.append({'episode':episode,'dossier':row['dossier'],'channel':row['channel'],'row':row,
            'outputs':qa['outputs'],'qa_path':str(qa_path),'qa_sha256':sha(qa_path),'render_job':render['id'],
            'delivery_job':delivery['id'],'receipts':receipts,'source_media':source_media,
            'discovery_scope':'existing_369_word_story' if episode.startswith('d3c2') else 'live_discovered_and_researched_unattended',
            'manifest':d['visual_acquisition_manifest']})
    client=RunpodV2(root=STAGE)
    if any(p['status'] not in {'EXITED','STOPPED'} for p in client.resource_inventory()):raise RuntimeError('STOP_REAL_PROOF_GPU_BEFORE_IMPORT')
    REPORT.mkdir(parents=True,exist_ok=True)
    proof={'status':'VERIFIED_LIVE','proofs':results,'financial':client.financial_snapshot(),'at':time.time(),'uploads_private':True}
    (REPORT/'end_to_end.json').write_text(json.dumps(proof,indent=2))
    print(json.dumps({'status':'VERIFIED_LIVE','outputs':[{'episode':p['episode'],'files':[str(STAGE/o['path']) for o in p['outputs']],'videos':[x['id'] for x in p['receipts']]} for p in results]}))

def copy_runtime(relative):
    src=STAGE/relative;target=PROD/relative;target.parent.mkdir(parents=True,exist_ok=True)
    if target.exists() and sha(target)!=sha(src):raise RuntimeError('RUNTIME_PREIMAGE_CONFLICT:'+str(relative))
    if not target.exists():shutil.copy2(src,target)

def merge_tables(source,target,tables):
    with sqlite3.connect(source) as s,sqlite3.connect(target) as d:
        for name in tables:
            definition=s.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?",(name,)).fetchone()
            if not definition:continue
            if not d.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(name,)).fetchone():d.execute(definition[0])
            cols=s.execute('PRAGMA table_info('+name+')').fetchall();fields=[c[1] for c in cols];pk=[c for c in cols if c[5]]
            query='SELECT '+','.join(fields)+' FROM '+name
            if len(pk)==1 and pk[0][2].upper()=='INTEGER':
                maximum=d.execute('SELECT coalesce(max('+pk[0][1]+'),0) FROM '+name).fetchone()[0]
                query+=' WHERE '+pk[0][1]+'>'+str(int(maximum))
            elif not pk:
                maximum=d.execute('SELECT coalesce(max(rowid),0) FROM '+name).fetchone()[0];query+=' WHERE rowid>'+str(int(maximum))
            for row in s.execute(query):d.execute('INSERT OR REPLACE INTO '+name+'('+','.join(fields)+') VALUES('+','.join('?' for _ in fields)+')',row)

def import_results():
    sys.path.insert(0,str(PROD));import dashboard_backend as b
    b.authorize(PROD)
    if not json.loads((PROD/'work/autonomous/operator_controls.json').read_text())['paused']:raise RuntimeError('PAUSE_PRODUCTION_FOR_IMPORT')
    proof=json.loads((REPORT/'end_to_end.json').read_text())
    if proof['status']!='VERIFIED_LIVE':raise RuntimeError('REAL_PROOF_REQUIRED')
    journal=REPORT/('import_'+str(int(time.time())));journal.mkdir()
    for n in ['work/research/shared_quota.sqlite3','work/research/youtube_quota.sqlite3','work/cloud_production/queue.db']:
        with sqlite3.connect(PROD/n) as source,sqlite3.connect(journal/pathlib.Path(n).name) as dest:source.backup(dest)
    # Accounting is imported even though only proven, completed episodes are
    # activated. No paid startup or failed attempt is silently discarded.
    tables=['policies','attempts','circuits','cache','story_router_cache','story_router_providers','story_router_spend',
        'story_router_counters','story_editorial_scores','story_runs','story_events','story_screen_slots','story_opportunity_dedup']
    merge_tables(STAGE/'work/research/shared_quota.sqlite3',PROD/'work/research/shared_quota.sqlite3',tables)
    merge_tables(STAGE/'work/research/youtube_quota.sqlite3',PROD/'work/research/youtube_quota.sqlite3',['youtube_quota','youtube_operations'])
    for f in (STAGE/'work/cloud_production/sessions').glob('*.json'):
        if not (PROD/'work/cloud_production/sessions'/f.name).exists():copy_runtime(f.relative_to(STAGE))
    with sqlite3.connect(STAGE/'work/cloud_production/queue.db') as s,sqlite3.connect(PROD/'work/cloud_production/queue.db') as d:
        for row in s.execute('SELECT * FROM reservations'):
            if not d.execute('SELECT 1 FROM reservations WHERE job=?',(row[0],)).fetchone():d.execute('INSERT INTO reservations VALUES(?,?,?,?,?)',row)
        for key,value in s.execute("SELECT key,value FROM metadata WHERE key LIKE 'gpu_job_cost_parent:%'"):
            if not d.execute('SELECT 1 FROM metadata WHERE key=?',(key,)).fetchone():d.execute('INSERT INTO metadata VALUES(?,?)',(key,value))
        for item in proof['proofs']:
            # Only pre-encode pending work is superseded by the verified upload.
            rows=d.execute("SELECT id,remote_intent,status FROM jobs WHERE json_extract(payload,'$.episode_id')=? AND queue IN ('render_qa','delivery')",(item['episode'],)).fetchall()
            if any(intent and state!='completed' or state=='running' for _,intent,state in rows):raise RuntimeError('PRODUCTION_EPISODE_HAS_UNCERTAIN_SIDE_EFFECT')
            for identity,intent,state in rows:
                if state!='completed':d.execute("UPDATE jobs SET status='cancelled',reason='IMPORTED_VERIFIED_STAGED_UPLOAD' WHERE id=?",(identity,))
    # Preserve canonical per-provider account observations, including the new
    # approved dynamic Pod and its verified model profile.
    for name in ['active_pod.json','active_pod_activation.json','runtime_profile.json']:
        src=STAGE/'work/cloud_production'/name
        if src.exists():shutil.copy2(src,PROD/'work/cloud_production'/name)
    for item in proof['proofs']:
        topic=item['dossier'];dossier=json.loads((STAGE/'dossiers'/(topic+'.json')).read_text())
        for source in dossier.get('source_captures',{}).values():
            dst=PROD/source['path']
            if dst.exists() and sha(dst)==source['sha256']:continue
            src=STAGE/source['path']
            if sha(src)!=source['sha256']:raise RuntimeError('SOURCE_CAPTURE_HISTORY_MISSING')
            if dst.exists():
                relative='work/story_research/captures/imported_'+source['sha256']+'.json'
                (PROD/relative).parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src,PROD/relative);source['path']=relative
            else:copy_runtime(source['path'])
        for asset in dossier['media_assets']:
            copy_runtime(asset['path']);creation=asset.get('rights_evidence',{}).get('creation_path')
            if creation:
                copy_runtime(creation);record=json.loads((STAGE/creation).read_text())
                for key in ['ledger_path','owner_authorization_path']:
                    if record.get(key) and not str(record[key]).startswith('config/'):copy_runtime(record[key])
        folder=STAGE/'work/story_research/gates'/topic
        if folder.exists():
            for f in folder.rglob('*.json'):copy_runtime(f.relative_to(STAGE))
        gate=dossier['production_gates']['local_resource_safety'];copy_runtime(gate['path'])
        for f in (STAGE/'out').glob('auto_'+item['episode'][:20]+'*'):
            if f.is_file():copy_runtime(f.relative_to(STAGE))
        # Completed metadata remains a record of the actual staging run; do
        # not rewrite its hashes to pretend it rendered in another checkout.
        target=PROD/'dossiers'/(topic+'.json')
        if target.exists():shutil.copy2(target,journal/(topic+'.preimage.json'))
        target.write_text(json.dumps(dossier,indent=2),encoding='utf-8')
        row=item['row']
        with sqlite3.connect(PROD/'work/research/shared_quota.sqlite3') as db:
            db.execute('INSERT OR REPLACE INTO episodes VALUES(?,?,?,?,?,?,?,?)',(item['episode'],item['channel'],topic,'UPLOADED_PRIVATE','',time.time(),row['attempts'],time.time()+86400))
            db.execute('INSERT INTO episode_events(episode,at,state,evidence) VALUES(?,?,?,?)',(item['episode'],time.time(),'UPLOADED_PRIVATE',json.dumps({'status':'VERIFIED_LIVE','imported_staged_proof':True,'receipt_ids':[r['id'] for r in item['receipts']],'proof_path':str(REPORT/'end_to_end.json')})))
        output=item['outputs'][0];media=pathlib.Path(output['path']);qa=media.with_name(media.stem+'_qa.json')
        destination=json.loads((PROD/'config/autonomous_production.json').read_text())['channels'][item['channel']]['youtube_channel_id']
        for receipt in item['receipts']:
            completed={'status':'VERIFIED_PRIVATE','video_id':receipt['id'],'channel_id':destination,
                'channel':item['channel'],'url':'https://www.youtube.com/watch?v='+receipt['id'],
                'media_path':str(media),'media_sha256':output['sha256'],'full_qa_path':str(qa),
                'full_qa_sha256':sha(PROD/qa),'dossier_id':topic,'imported_staged_proof':True}
            directory=PROD/'work/autonomous/completed_deliveries';directory.mkdir(parents=True,exist_ok=True)
            (directory/(receipt['id']+'.json')).write_text(json.dumps(completed,indent=2))
    state_path=PROD/'state.json';state=json.loads(state_path.read_text(encoding='utf-8-sig'))
    prior=state.setdefault('uploads',[]);known={v.get('id') for v in prior}
    for item in proof['proofs']:
        for receipt in item['receipts']:
            if receipt['id'] not in known:prior.append(receipt);known.add(receipt['id'])
    shutil.copy2(state_path,journal/'state.preimage.json');state_path.write_text(json.dumps(state,indent=2),encoding='utf-8')
    # Imported paid charges are intentionally retained across source rollback.
    result={'status':'IMPORTED_VERIFIED_STAGED_UPLOADS','episodes':[p['episode'] for p in proof['proofs']],
        'new_uploads_created_by_import':0,'accounting_retained':True,'journal':str(journal)}
    (journal/'result.json').write_text(json.dumps(result,indent=2));print(json.dumps(result))

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('mode',choices=['validate','import']);args=parser.parse_args()
    validate() if args.mode=='validate' else import_results()
