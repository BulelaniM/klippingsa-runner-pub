"""Read production, back up source preimages, stage reviewed files. Never activate."""
import ast
import datetime as dt
import json
import pathlib
import shutil
import sys
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from newsroom.common import file_sha,write_json
from scripts.cloud_campaign import inventory,PRODUCTION,ROOT


def main():
    report=ROOT/'reports/production_rollout_20261027';report.mkdir(parents=True,exist_ok=True)
    stage=report/'candidate';stage.mkdir(exist_ok=True)
    paths=set()
    for folder in ('plan_v3_release_candidate_20261026','cloud_first_20261027','social_evidence_20261027'):
        p=ROOT/'reports'/folder/('production_port_comparison.json' if folder.startswith('plan_v3') else 'modification_ledger.json')
        paths.update(row['path'] for row in json.loads(p.read_text()))
    paths.update(['production_release.py','newsroom/common.py','audio_mastering.py','tests/test_production_release.py'])
    # Pin the worker and brand dependencies omitted from earlier delta layers.
    for sub in ('channel_director_v2_prevoice_phase5','channel_director_v2_p0_contract_gate/profiles'):
        base=ROOT/'work/experiments/plan_v3_editing_director'/sub
        paths.update(p.relative_to(ROOT).as_posix() for p in base.rglob('*') if p.suffix in {'.py','.json'} and '__pycache__' not in p.parts)
    rows=[];backup=report/'production_source_backups';backup.mkdir(exist_ok=True)
    for name in sorted(paths):
        p=ROOT/name
        if not p.is_file():raise ValueError('CANDIDATE_SOURCE_MISSING:'+name)
        target=stage/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,target)
        if p.suffix=='.py':ast.parse(target.read_text(encoding='utf-8-sig'))
        prior=PRODUCTION/name;old=file_sha(prior) if prior.is_file() else None
        if old and not (backup/old).exists():shutil.copy2(prior,backup/old)
        rows.append({'path':name,'candidate_sha256':file_sha(target),'expected_production_sha256':old,
                     'backup':str((backup/old).relative_to(report)) if old else None})
    prod_cfg=json.loads((PRODUCTION/'config.json').read_text(encoding='utf-8-sig'))
    token=json.loads((PRODUCTION/'token.json').read_text(encoding='utf-8-sig')) if (PRODUCTION/'token.json').is_file() else {}
    gates={'source_integrity':'STAGED_HASHES_AND_AST_CHECKED',
       'oauth_identity':'HOLD_UPLOAD_ONLY_SCOPE' if 'https://www.googleapis.com/auth/youtube.readonly' not in token.get('scopes',[]) else 'HOLD_LIVE_IDENTITY_NOT_READ',
       'approved_source':'HOLD_NO_APPROVED_SOURCE_DOSSIER_OR_INTAKE',
       'channel_voices':'HOLD_NO_PINNED_PER_CHANNEL_VOICE_PROFILES',
       'full_media_qa':'HOLD_SYNTHETIC_ONLY_REAL_EPISODE_UNPROVEN',
       'billing_if_cloud':'HOLD_FRESH_BALANCE_AND_STORAGE_READBACK_REQUIRED'}
    write_json(report/'deployment_manifest.json',{'status':'STAGED_NOT_APPLIED','owner_go_live_requested':True,
        'recorded_at':dt.datetime.now(dt.timezone.utc).isoformat(),'production_root':str(PRODUCTION),
        'candidate_root':str(stage),'files':rows,'launch_gates':gates,
        'production_upload_enabled':bool(prod_cfg.get('upload')),'configured_youtube_destination_present':bool(prod_cfg.get('youtube_channel_id')),
        'production_writes':0,'cloud_starts':0,'uploads':0})
    write_json(report/'production_inventory.json',inventory(PRODUCTION))
    (report/'LAUNCH_STATUS.md').write_text('''# Production rollout: staged, launch blocked

The owner authorized go-live. Source files and production preimages are prepared in this directory, with exact before/after hashes in deployment_manifest.json. No files were applied to production; no task, upload or paid Pod was started.

The development-only runtime guard now has a production-capable path in production_release.py. It remains closed unless a launcher pins an owner-authorized VALIDATED_READY manifest, required proof files pass with matching hashes, and source hashes match. Writes are restricted to runtime directories. This does not bypass voice, rights, OAuth or billing gates. Existing production is untouched and upload=false.

Remaining actual launch inputs:
- Reconnect the three YouTube destinations with channel-read permission. The current stored token has only youtube.upload; destination IDs and shared quota project are not configured. Do not request uploads to an inferred account.
- Supply the approved channel-specific voice/model/reference files and their permissions. No pinned profiles are configured.
- Supply the first permissioned source plus transcript and rights record, or an approved original production dossier. No ready source intake/dossiers were found.
- Refresh current Runpod balance/storage liability and prove a bounded real worker/media job before paid activation. The existing Pod is EXITED; no duplicate resource is needed.

After these gates pass: revalidate the source manifest and unchanged production preimages, perform a transactional source port with rollback, write the validated activation manifest, verify one real episode and Private upload against live OAuth identity, then activate only the measured awake-host trigger. Public publication remains manual. Do not overlay older ZIPs or discard existing cookies, credentials, queues or output data.
''',encoding='utf-8')
    print(json.dumps({'status':'STAGED_NOT_APPLIED','files':len(rows),'launch_gates':gates,'report':str(report/'LAUNCH_STATUS.md')}))


if __name__=='__main__':main()
