"""Create an isolated real-media proof checkout; never replace production code.

Copies existing runtime data automatically, including quota/reservation history.
Production must be cooperatively paused first. No keys enter reports/packages.
"""
import json
import pathlib
import shutil
import sqlite3
import sys

DEV=pathlib.Path(__file__).resolve().parents[1]
PROD=pathlib.Path(r'C:\Users\Bulel\sa_viral_bot')
STAGE=DEV/'work/visual_bridge_runtime'

def backup_db(source,target):
    target.parent.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect(source.resolve().as_uri()+'?mode=ro',uri=True) as src,sqlite3.connect(target) as dst:src.backup(dst)

def build():
    if not json.loads((PROD/'work/autonomous/operator_controls.json').read_text())['paused']:raise ValueError('PAUSE_PRODUCTION_BEFORE_REAL_PROOF')
    if STAGE.exists():raise ValueError('EXISTING_STAGE_MUST_BE_RESUMED')
    STAGE.mkdir(parents=True)
    for path in DEV.glob('*.py'):shutil.copy2(path,STAGE/path.name)
    (STAGE/'scripts').mkdir()
    for name in ('secure_runpod_ssh_key.ps1','runpod_deadline_watchdog.py'):shutil.copy2(DEV/'scripts'/name,STAGE/'scripts'/name)
    for folder in ('sources','cloud_production','newsroom','config'):
        src=PROD/folder if folder=='config' else DEV/folder
        shutil.copytree(src,STAGE/folder,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    # Current renderer/source policy changes are explicit proof inputs.
    shutil.copy2(DEV/'config/local_render_policy.json',STAGE/'config/local_render_policy.json')
    for name in ('config.json','client_secret.json'):
        if (PROD/name).exists():shutil.copy2(PROD/name,STAGE/name)
    cfg=json.loads((STAGE/'config/autonomous_production.json').read_text())
    voice_paths=set()
    for channel in cfg['channels'].values():
        voice=channel.get('voice_profile',{}).get('engines',{}).get('chatterbox',{})
        voice_paths.update(voice[k] for k in ('reference_audio','runtime_record','remote_runtime_record') if voice.get(k))
    approvals=json.loads((STAGE/'config/channel_voice_approval.json').read_text()).get('channels',{})
    voice_paths.update(a['audition_path'] for a in approvals.values() if a.get('audition_path'))
    for name in voice_paths:
        (STAGE/name).parent.mkdir(parents=True,exist_ok=True);shutil.copy2(PROD/name,STAGE/name)
    for folder in ('dossiers','assets','fonts','branding'):
        if (PROD/folder).exists():shutil.copytree(PROD/folder,STAGE/folder)
    folders=('original_graphics','story_research','autonomous','research','source_documents','document_plans','local_capacity',
        'channel_identities','cloud_production','newsroom','experiments/plan_v3_editing_director/channel_director_v2_prevoice_phase5',
        'experiments/plan_v3_editing_director/channel_director_v2_p0_contract_gate')
    for folder in folders:
        src=PROD/'work'/folder
        if src.exists():shutil.copytree(src,STAGE/'work'/folder,ignore=shutil.ignore_patterns('*.db','*.db-wal','*.db-shm','*.sqlite3','*.sqlite3-wal','*.sqlite3-shm','*.log','__pycache__','*.pyc'),dirs_exist_ok=True)
    for src in (PROD/'work').rglob('*'):
        if src.is_file() and src.suffix in {'.db','.sqlite3'}:
            rel=src.relative_to(PROD)
            if str(rel).startswith('work'+str(pathlib.os.sep)+'experiments'):continue
            backup_db(src,STAGE/rel)
    # Queue payloads contain local absolute paths. Keep original immutable plan
    # bytes and receipts, but rebind local input/result locations in this copy.
    path=STAGE/'work/cloud_production/queue.db'
    with sqlite3.connect(path) as c:
        for row in c.execute('SELECT id,payload,artifact FROM jobs').fetchall():
            payload=json.loads(row[1]);raw=json.dumps(payload).replace(str(PROD).replace('\\','\\\\'),str(STAGE).replace('\\','\\\\'))
            artifact=(row[2] or '').replace(str(PROD),str(STAGE)) or None
            c.execute('UPDATE jobs SET payload=?,artifact=? WHERE id=?',(raw,artifact,row[0]))
        c.execute("UPDATE jobs SET status='held',reason='OUTSIDE_BOUNDED_VISUAL_PROOF' WHERE status IN ('queued','failed','held')")
        c.execute("DELETE FROM metadata WHERE key='gpu_session'")
    controls={'paused':False,'auto_publish':False,'channels':{'klippingsa':False,'the_paper_trail':True,'cold_joburg':False}}
    (STAGE/'work/autonomous/operator_controls.json').write_text(json.dumps(controls,indent=2))
    # Retain actual account counters and historical charges; only expired local
    # controller leases are irrelevant to this paused, isolated proof checkout.
    print(json.dumps({'stage':str(STAGE),'production_code_changed':False}))

if __name__=='__main__':build()
