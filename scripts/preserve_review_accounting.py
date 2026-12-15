"""Preserve isolated review spend without deploying code or activating episodes."""
import json,pathlib,sqlite3,time,shutil,sys
DEV=pathlib.Path(__file__).resolve().parents[1]
STAGE=DEV/'work/visual_bridge_runtime'
PROD=pathlib.Path('C:/Users/Bulel/sa_viral_bot')
def run():
    sys.path.insert(0,str(PROD))
    from dashboard_backend import authorize
    authorize(PROD)
    controls=json.loads((PROD/'work/autonomous/operator_controls.json').read_text())
    if controls.get('paused') is not True:raise RuntimeError('PRODUCTION_MUST_REMAIN_PAUSED')
    journal=DEV/'reports/documentary_restoration_20261029'/('accounting_'+str(int(time.time())))
    journal.mkdir(parents=True)
    result={'status':'ACCOUNTING_ONLY_PRESERVED','at':time.time(),'source_deployed':False,'episodes_activated':0,'counts':{}}
    for relative in ('work/research/shared_quota.sqlite3','work/research/youtube_quota.sqlite3','work/cloud_production/queue.db'):
        with sqlite3.connect(PROD/relative) as src,sqlite3.connect(journal/pathlib.Path(relative).name) as dst:src.backup(dst)
    with sqlite3.connect(STAGE/'work/research/shared_quota.sqlite3') as s,sqlite3.connect(PROD/'work/research/shared_quota.sqlite3') as d:
        d.execute('BEGIN IMMEDIATE')
        for name in ('policies','attempts'):
            existing={row[0]:row for row in d.execute('SELECT * FROM '+name)};added=0
            for row in s.execute('SELECT * FROM '+name):
                if row[0] in existing:
                    if name=='attempts' and row!=existing[row[0]]:raise RuntimeError('QUOTA_ATTEMPT_CONFLICT')
                    continue
                d.execute('INSERT INTO '+name+' VALUES('+','.join('?' for _ in row)+')',row);added+=1
            result['counts'][name]=added
    with sqlite3.connect(STAGE/'work/cloud_production/queue.db') as s,sqlite3.connect(PROD/'work/cloud_production/queue.db') as d:
        d.execute('BEGIN IMMEDIATE');added=0
        for row in s.execute('SELECT * FROM reservations'):
            old=d.execute('SELECT * FROM reservations WHERE job=?',(row[0],)).fetchone()
            if old:
                if tuple(row)!=tuple(old):raise RuntimeError('GPU_RESERVATION_CONFLICT')
                continue
            d.execute('INSERT INTO reservations VALUES(?,?,?,?,?)',row);added+=1
        result['counts']['reservations']=added
        for key,value in s.execute("SELECT key,value FROM metadata WHERE key LIKE 'gpu_job_cost_parent:%'"):
            old=d.execute('SELECT value FROM metadata WHERE key=?',(key,)).fetchone()
            if old and old[0]!=value:raise RuntimeError('GPU_PARENT_ACCOUNTING_CONFLICT')
            if not old:d.execute('INSERT INTO metadata VALUES(?,?)',(key,value))
    for source in (STAGE/'work/cloud_production/sessions').glob('*.json'):
        target=PROD/'work/cloud_production/sessions'/source.name
        if target.exists():
            if source.read_bytes()!=target.read_bytes():raise RuntimeError('SESSION_RECORD_CONFLICT')
        else:target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,target)
    sys.path.insert(0,str(PROD))
    from cloud_production.queue import Queue
    readback=json.loads((STAGE/'reports/single_story_review/final_runpod_readback.json').read_text())
    if any(p['status'] not in ('EXITED','STOPPED') for p in readback['resources']):raise RuntimeError('RUNPOD_STILL_RUNNING')
    Queue(PROD).observe(readback['financial'])
    result['runpod_financial']=readback['financial'];result['journal']=str(journal)
    (journal/'result.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result))
if __name__=='__main__':run()
