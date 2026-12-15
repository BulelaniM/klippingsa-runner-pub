"""Reviewed guarded source deployment and explicit, conflict-checked runtime migration.

Requires actual per-channel Private receipts and the consolidated test ledger.
Never copies the development ZIP, main config, or resets production state.
"""
import argparse
import datetime as dt
import json
import pathlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from guarded_deploy import apply,replace,sha,rollback

ROOT=pathlib.Path(__file__).resolve().parents[1]
PROD=pathlib.Path(r'C:\Users\Bulel\sa_viral_bot')
REPORT=ROOT/'reports/autonomous_production_20261027'


def encoded(value):return json.dumps(value,indent=2,ensure_ascii=True).encode()


def snapshot_db(source,destination):
    destination.parent.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect(source) as original,sqlite3.connect(destination) as copy:original.backup(copy)


def runtime_files():
    names=set()
    folders=['work/research','work/cloud_production','work/autonomous','work/real_campaign',
        'work/source_documents','work/original_graphics','work/local_capacity','dossiers','reports/real_campaign']
    for name in folders:
        names.update(str(p.relative_to(ROOT)).replace('\\','/') for p in (ROOT/name).rglob('*')
            if p.is_file() and '__pycache__' not in p.parts and p.suffix not in {'.tmp','.log','-wal','-shm'}
            and not p.name.endswith(('-wal','-shm')))
    # These are protected local configuration files, provisioned outside the
    # source transaction. No plaintext values enter manifests or the ZIP.
    names.update('config/'+name for name in ('provider_credentials.local.json','quota_accounts.local.json',
        'runpod_runtime_credential.local.clixml','runpod_proof_ssh.local.key','runpod_proof_ssh.local.key.pub'))
    names.update(str(p.relative_to(ROOT)).replace('\\','/') for p in (ROOT/'config/oauth').rglob('*') if p.is_file())
    names.update(['client_secret.json','voices/chatterbox/ref_chatterbox_12s.wav'])
    proof_names=['existing_chatterbox_runtime_doctor.json','existing_chatterbox_remote_runtime.json',
        'chatterbox_reference_permission.json','chatterbox_model_license.json','channel_identities.json']
    names.update('reports/autonomous_production_20261027/'+n for n in proof_names)
    names.update(str(p.relative_to(ROOT)).replace('\\','/') for p in (REPORT/'chatterbox_gpu_auditions').glob('*') if p.is_file())
    receipts=json.loads((ROOT/'reports/real_campaign/receipts.json').read_text())
    for value in receipts['channels'].values():
        media=ROOT/value['media_path'];prefix=media.stem.removesuffix('_source_story')
        names.update(str(p.relative_to(ROOT)).replace('\\','/') for p in media.parent.glob(prefix+'*') if p.is_file())
    # Graphic reproduction requires the exact immutable ledger inputs.
    for p in (ROOT/'work/original_graphics').glob('*.creation.json'):
        record=json.loads(p.read_text());names.add(record['ledger_path'].replace('\\','/'))
    return sorted(names)


def prepare():
    tests=json.loads((REPORT/'test_ledger.json').read_text())
    if tests['failed_suites'] or tests['syntax']['errors'] or not (tests['production_unchanged'] or tests.get('reviewed_runtime_drift_accepted')):
        raise ValueError('CONSOLIDATED_VERIFICATION_REQUIRED')
    from production_controller import Controller
    controller=Controller(ROOT);controller.maintain_identities(time.time())
    cfg=controller.cfg;enabled=[k for k,v in cfg['channels'].items() if v.get('enabled')]
    receipts=json.loads((ROOT/'reports/real_campaign/receipts.json').read_text())
    if receipts.get('status')!='VERIFIED_LIVE' or receipts.get('synthetic') is not False:raise ValueError('REAL_PRIVATE_PROOFS_REQUIRED')
    for channel in enabled:
        if controller.channel_gates(channel):raise ValueError('CHANNEL_GATES_HELD:'+channel)
        value=receipts['channels'][channel]
        if value['privacy']!='private' or sha(ROOT/value['media_path'])!=value['media_sha256'] or sha(ROOT/value['full_qa_path'])!=value['full_qa_sha256']:
            raise ValueError('REAL_PROOF_CHANGED')
    from cloud_production.runpod_v2 import RunpodV2
    financial=RunpodV2(root=ROOT).financial_snapshot()
    from cloud_production.queue import Queue
    queue=Queue(ROOT);queue.observe(financial)
    if queue.budget(60)['status']!='ADMISSIBLE':raise ValueError('FRESH_RUNPOD_BUDGET_HELD')
    # Build only after all current source edits and live proofs are available.
    from scripts.prepare_autonomous_release import main as stage
    stage()
    manifest=json.loads((REPORT/'deployment_manifest.json').read_text());candidate=pathlib.Path(manifest['candidate_root'])
    cfg['enabled']=True
    replace(candidate/'config/autonomous_production.json',encoded(cfg))
    for row in manifest['files']:
        if row['path']=='config/autonomous_production.json':row['candidate_sha256']=sha(candidate/row['path'])
    with tempfile.TemporaryDirectory(prefix='rc_',dir=REPORT) as temporary:
        sandbox=pathlib.Path(temporary).resolve();sandbox.relative_to(REPORT.resolve());replica=sandbox/'replica';replica.mkdir()
        for row in manifest['files']:
            if row['expected_production_sha256']:
                target=replica/row['path'];target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(PROD/row['path'],target)
        apply(replica,candidate,manifest['files'],sandbox/'journal',quiesced=True);rollback(sandbox/'journal')
        if any(sha(replica/r['path'])!=r['expected_production_sha256'] for r in manifest['files']):raise ValueError('FINAL_CONFIGURATION_ROLLBACK_FAILED')
    manifest['rollback_rehearsal']['final_enabled_configuration_tested']=True
    replace(REPORT/'deployment_manifest.json',encoded(manifest))
    stamp=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    runtime=REPORT/('runtime_migration_'+stamp);runtime.mkdir()
    copies=[]
    source_rows={x['path'] for x in manifest['files']}
    for name in runtime_files():
        if name in source_rows:continue
        src=(ROOT/name).resolve();src.relative_to(ROOT)
        dst=(PROD/name).resolve();dst.relative_to(PROD)
        if not src.is_file():raise ValueError('MISSING_RUNTIME_DEPENDENCY:'+name)
        if dst.exists() and sha(src)!=sha(dst):raise ValueError('RUNTIME_CONFLICT_REQUIRES_MERGE:'+name)
        if dst.exists():continue
        staged=runtime/name;staged.parent.mkdir(parents=True,exist_ok=True)
        if src.suffix in {'.db','.sqlite3'}:snapshot_db(src,staged)
        else:shutil.copy2(src,staged)
        copies.append({'path':name,'sha256':sha(staged),'expected':None})
    # Keep the complete shared ledger and audit history. Only local artifact
    # locations change; no reservation, charge, quota or upload row is removed.
    migrated=runtime/'work/cloud_production/queue.db'
    with sqlite3.connect(migrated) as c:
        for identity,artifact in c.execute('SELECT id,artifact FROM jobs WHERE artifact IS NOT NULL').fetchall():
            p=pathlib.Path(artifact)
            if p.is_absolute():
                try:relative=p.resolve().relative_to(ROOT)
                except ValueError:raise ValueError('UNEXPECTED_QUEUE_ARTIFACT_ROOT')
                c.execute('UPDATE jobs SET artifact=? WHERE id=?',(str(PROD/relative),identity))
    for row in copies:
        if row['path']=='work/cloud_production/queue.db':row['sha256']=sha(migrated)
    # Preserve all unrelated production state and append only verified upload
    # receipts. Back up the full preimage before this explicit runtime merge.
    state=PROD/'state.json';old=json.loads(state.read_text(encoding='utf-8-sig'));merged=json.loads(json.dumps(old))
    known={x.get('key'):x for x in merged.get('uploads',[])}
    development=json.loads((ROOT/'state.json').read_text(encoding='utf-8-sig'))
    accepted={x['video_id'] for x in receipts['channels'].values()}
    for row in development.get('uploads',[]):
        if row.get('id') not in accepted:continue
        if row.get('key') in known and known[row['key']]!=row:raise ValueError('UPLOAD_RECEIPT_CONFLICT')
        if row.get('key') not in known:merged.setdefault('uploads',[]).append(row)
    replace(runtime/'merged_state.json',encoded(merged))
    plan={'status':'PREPARED_NOT_APPLIED','at':stamp,'source_manifest_sha256':sha(REPORT/'deployment_manifest.json'),
        'runtime_directory':str(runtime),'files':copies,'production_state_preimage_sha256':sha(state),
        'merged_state_sha256':sha(runtime/'merged_state.json'),'enabled_channels':enabled,'financial_snapshot':financial}
    replace(REPORT/'runtime_migration_plan.json',encoded(plan))
    return plan,manifest


def deploy(plan,manifest):
    # Reviewable preimages, all readiness checks and runtime conflicts were
    # resolved before quiescing the single existing controller.
    result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',
        "$t=Get-ScheduledTask -TaskName sa_viral_bot -ErrorAction SilentlyContinue; if($t.State -eq 'Running'){throw 'CONTROLLER_RUNNING'}; if($t){Export-ScheduledTask -TaskName sa_viral_bot | Set-Content -LiteralPath '"+str(REPORT/'legacy_scheduler_before_deploy.xml')+"' -Encoding Unicode; Disable-ScheduledTask -TaskName sa_viral_bot | Out-Null}"],capture_output=True,text=True,timeout=30)
    if result.returncode:raise ValueError('CONTROLLER_QUIESCENCE_FAILED')
    runtime=pathlib.Path(plan['runtime_directory']);journal=REPORT/('production_transaction_'+plan['at'])
    if sha(PROD/'state.json')!=plan['production_state_preimage_sha256']:raise ValueError('PRODUCTION_STATE_CHANGED')
    for row in plan['files']:
        if (PROD/row['path']).exists() or sha(runtime/row['path'])!=row['sha256']:raise ValueError('RUNTIME_PREIMAGE_CHANGED')
    applied=apply(PROD,pathlib.Path(manifest['candidate_root']),manifest['files'],journal,quiesced=True)
    for row in plan['files']:replace(PROD/row['path'],(runtime/row['path']).read_bytes())
    shutil.copy2(PROD/'state.json',journal/'protected_state_preimage.json')
    replace(PROD/'state.json',(runtime/'merged_state.json').read_bytes())
    gates={}
    bodies={
        'source_integrity':{'status':'PASS','tests':json.loads((REPORT/'test_ledger.json').read_text())['totals'],'source_transaction':str(journal),'rollback_rehearsal':manifest['rollback_rehearsal']},
        'oauth_identity':{'status':'VERIFIED_LIVE','channels':{k:json.loads((PROD/'config/oauth'/k/'identity.json').read_text()) for k in plan['enabled_channels']}},
        'approved_source':{'status':'VERIFIED_LIVE','receipts':json.loads((PROD/'reports/real_campaign/receipts.json').read_text())},
        'channel_voices':{'status':'PASS','owner_approval':json.loads((PROD/'config/channel_voice_approval.json').read_text())},
        'full_media_qa':{'status':'VERIFIED_LIVE','outputs':{k:v['full_qa_sha256'] for k,v in json.loads((PROD/'reports/real_campaign/receipts.json').read_text())['channels'].items()}},
        'billing_if_cloud':{'status':'VERIFIED_LIVE','snapshot':plan['financial_snapshot']}}
    for name,body in bodies.items():
        relative='reports/production_activation_20261027/'+name+'.json';replace(PROD/relative,encoded(body))
        gates[name]={'status':body['status'],'path':relative,'sha256':sha(PROD/relative)}
    release={'status':'VALIDATED_READY','owner_authorized':True,'root':str(PROD),'cloud_enabled':True,'private_only':True,
        'enabled_channels':plan['enabled_channels'],'gates':gates,
        'source_sha256':{r['path']:sha(PROD/r['path']) for r in manifest['files'] if not r['path'].startswith('reports/')}}
    replace(PROD/'config/production_release.json',encoded(release))
    plan.update(status='DEPLOYED_AWAITING_ACTIVATION',source_transaction=str(journal),release_sha256=sha(PROD/'config/production_release.json'))
    replace(REPORT/'runtime_migration_plan.json',encoded(plan))
    return {'status':plan['status'],'release_sha256':plan['release_sha256'],'enabled_channels':plan['enabled_channels']}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--apply',action='store_true');args=parser.parse_args()
    plan,manifest=prepare()
    print(json.dumps(deploy(plan,manifest) if args.apply else {'status':plan['status'],'runtime_files':len(plan['files']),'enabled_channels':plan['enabled_channels']}))
