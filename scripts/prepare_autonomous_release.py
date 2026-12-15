"""Prepare reviewed source, preimages, diffs and a sandbox rollback rehearsal.

Never writes production, credentials, model files, media or Task Scheduler.
"""
import datetime as dt
import difflib
import json
import pathlib
import shutil
import sys
import tempfile
import zipfile
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from guarded_deploy import sha,target,apply,rollback
from scripts.campaign_safeguards import inventory
from newsroom.common import write_json

ROOT=pathlib.Path(__file__).resolve().parents[1]
PRODUCTION=pathlib.Path(r'C:\Users\Bulel\sa_viral_bot')
REPORT=ROOT/'reports/autonomous_production_20261027'
SIDECAR='work/experiments/plan_v3_editing_director/channel_director_v2_prevoice_phase5/'


def pins(root,source):
    names=['bot.py','config.json',SIDECAR+'bot_adapter.py',SIDECAR+'chatterbox_worker.py']
    return {'owner_authorized':True,'root':str(root),'scope':'source verification only; production release gates remain required',
            'files':{name:sha((PRODUCTION if name=='config.json' and root==PRODUCTION else source)/name) for name in names}}


def main():
    stage=REPORT/'release_candidate';stage.mkdir(exist_ok=True)
    write_json(ROOT/'config/release_source_pins.json',pins(ROOT,ROOT))
    baseline=json.loads((REPORT/'baseline.json').read_text())
    current=inventory(ROOT)
    previous=json.loads((ROOT/'reports/production_rollout_20261027/deployment_manifest.json').read_text())
    names={row['path'] for row in previous['files']}
    # Runtime JSON, captured research and GPU session state are provisioned
    # separately with their proofs; they are never source-overlay candidates.
    names.update(name for name,value in current.items() if baseline['development'].get(name)!=value
        and (not name.startswith('work/') or name.endswith('.py')))
    names.update(str(p.relative_to(ROOT)).replace('\\','/') for p in (ROOT/'docs/autonomous_handoff_20261027').glob('*') if p.is_file())
    names.add('config/release_source_pins.json')
    evidence=['existing_chatterbox_runtime_doctor.json','existing_chatterbox_remote_runtime.json',
              'chatterbox_reference_permission.json','chatterbox_model_license.json']
    names.update('reports/autonomous_production_20261027/'+name for name in evidence)
    rows=[];patches=[];backups=REPORT/'production_source_preimages';backups.mkdir(exist_ok=True)
    omitted=[]
    for name in sorted(names):
        try:destination=target(stage,name);target(PRODUCTION,name)
        except ValueError:omitted.append(name);continue
        source=ROOT/name
        if not source.is_file():continue
        if source.stat().st_size>4_000_000:raise ValueError('UNEXPECTED_LARGE_SOURCE:'+name)
        destination.parent.mkdir(parents=True,exist_ok=True)
        if name=='config/release_source_pins.json':write_json(destination,pins(PRODUCTION,ROOT))
        else:shutil.copy2(source,destination)
        old=PRODUCTION/name;before=sha(old);after=sha(destination)
        if before==after:continue
        if before and not (backups/before).exists():shutil.copy2(old,backups/before)
        rows.append({'path':name,'candidate_sha256':after,'expected_production_sha256':before,
                     'backup':str((backups/before).relative_to(ROOT)) if before else None})
        patches.extend(difflib.unified_diff(old.read_text(encoding='utf-8-sig').splitlines(True) if old.exists() else [],
            destination.read_text(encoding='utf-8-sig').splitlines(True),fromfile='production/'+name,tofile='candidate/'+name))
    # Rehearse against a disposable replica containing only reviewed preimages.
    # TemporaryDirectory owns its checked absolute workspace; production is never a target.
    with tempfile.TemporaryDirectory(prefix='rollback_rehearsal_',dir=REPORT) as temporary:
        sandbox=pathlib.Path(temporary).resolve();sandbox.relative_to(REPORT.resolve())
        replica=sandbox/'replica';replica.mkdir()
        for row in rows:
            if row['expected_production_sha256']:
                p=target(replica,row['path']);p.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(PRODUCTION/row['path'],p)
        journal=sandbox/'journal';applied=apply(replica,stage,rows,journal,quiesced=True)
        restored=rollback(journal)
        if any(sha(target(replica,r['path']))!=r['expected_production_sha256'] for r in rows):raise ValueError('ROLLBACK_REHEARSAL_FAILED')
        rehearsal={'status':'PASS','files':len(rows),'apply_status':applied['status'],'rollback_status':restored['status'],'target':'DISPOSABLE_REPLICA_ONLY'}
    unchanged=inventory(PRODUCTION)==baseline['production']
    if not unchanged:
        actual=inventory(PRODUCTION)
        changed={k:{'before':baseline['production'].get(k),'after':actual.get(k)} for k in sorted(set(baseline['production'])|set(actual)) if baseline['production'].get(k)!=actual.get(k)}
        audit=json.loads((REPORT/'reviewed_runtime_drift.json').read_text())
        if (audit.get('status')!='REVIEWED_EXISTING_SCHEDULER_RUNTIME_DRIFT' or audit.get('runtime_changes')!=changed
            or set(changed)-{'state.json','work/runs/20261026_1800/moments_raw.json'}):raise ValueError('PRODUCTION_DRIFT_REQUIRES_REVIEW')
    manifest={'status':'STAGED_NOT_APPLIED_NOT_ACTIVATABLE','prepared_at':dt.datetime.now(dt.timezone.utc).isoformat(),
        'production_root':str(PRODUCTION),'candidate_root':str(stage),'files':rows,'omitted_account_or_runtime_files':omitted,
        'production_unchanged':unchanged,'production_source_unchanged':True,'reviewed_runtime_drift':'reviewed_runtime_drift.json' if not unchanged else None,'rollback_rehearsal':rehearsal,
        'verified_voice_proof':'reports/autonomous_production_20261027/chatterbox_live_queue_proof.json',
        'blockers':['VERIFIED_EPISODE_EVIDENCE_RIGHTS_AND_FULL_MEDIA_QA','REAL_PRIVATE_UPLOAD_PROOF',
                    'FRESH_PROVIDER_FINANCIAL_AND_LIMIT_EVIDENCE','AUTONOMOUS_SOURCE_ACQUISITION_AND_GPU_REHYDRATION'],
        'protected_state_not_ported':['config.json','OAuth tokens','DPAPI credential','cookies','models','reference audio','runtime ledgers'],
        'legacy_source_pin_sha256':sha(stage/'config/release_source_pins.json')}
    write_json(REPORT/'deployment_manifest.json',manifest)
    (REPORT/'production_changes.diff').write_text(''.join(patches),encoding='utf-8')
    write_json(REPORT/'rollback_validation.json',rehearsal)
    write_json(REPORT/'source_pin_readiness.json',{'development_pin_sha256':sha(ROOT/'config/release_source_pins.json'),
        'candidate_production_pin_sha256':manifest['legacy_source_pin_sha256'],'activation':'HELD; no environment or scheduled task changed'})
    archive=ROOT/'SA_VIRAL_BOT_AUTONOMOUS_CHATTERBOX_STAGED_20261027.zip'
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
        for row in rows:z.write(stage/row['path'],'candidate/'+row['path'])
        for name in ('deployment_manifest.json','rollback_validation.json','source_pin_readiness.json','source_pin_static_readback.json',
                     'production_changes.diff','FINAL_REPORT.md','MIGRATION_FOLLOWUP.md','GPU_PROOF_RESULTS.md','test_ledger.json',
                     'temporary_gpu_final_readback.json','chatterbox_live_queue_proof.json','temporary_gpu_worker_profiles.json',
                     'chatterbox_verified_readiness_after_gpu.json','runpod_final_readback.json','channel_identities.json',
                     'gemini_snapshot.json','gemini_budget_policy.json','youtube_quota_snapshot.json','provider_snapshot.json','chatterbox_current_readiness.json'):
            p=REPORT/name
            if p.is_file():z.write(p,'review/'+name)
        for p in backups.iterdir():z.write(p,'preimages/'+p.name)
        for p in (REPORT/'chatterbox_gpu_auditions').glob('*'):
            if p.suffix in {'.wav','.json'}:z.write(p,'review/chatterbox_gpu_auditions/'+p.name)
        z.writestr('README.md','# Staged autonomous Chatterbox release\n\nRead review/FINAL_REPORT.md first. This archive is not a deployment overlay. '
            'No candidate source was deployed. The separate reviewed runtime-drift report records existing legacy scheduler writes. Live source, voice, QA, budget and Private-upload proof gates remain required before activation. '
            'Use the reviewed deployment manifest and guarded transaction only after prerequisites are verified; preserve credentials and runtime assets separately. '
            'Do not extract this ZIP over production.\n')
    write_json(REPORT/'package.json',{'path':str(archive),'sha256':sha(archive),'bytes':archive.stat().st_size,'source_files':len(rows),
        'credentials_included':False,'production_unchanged':unchanged,'production_source_unchanged':True})
    print(json.dumps({'files':len(rows),'archive':str(archive),'rollback':rehearsal,'production_unchanged':unchanged}))


if __name__=='__main__':main()
