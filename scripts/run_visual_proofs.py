"""Resume real proof jobs in an isolated runtime using the normal controller."""
import argparse
import json
import os
import pathlib
import sys
import time

def main():
    p=argparse.ArgumentParser();p.add_argument('step',choices=['prepare-first','dispatch','advance','discover','auto','status']);p.add_argument('--root',required=True);a=p.parse_args()
    root=pathlib.Path(a.root).resolve();os.environ['SA_BOT_ROOT']=str(root);sys.path.insert(0,str(root))
    from production_controller import Controller
    from cloud_production.queue import Queue
    from cloud_production.runtime import Controller as Dispatcher
    from cloud_production.production_handlers import handlers
    from newsroom.common import write_json
    c=Controller(root);q=Queue(root)
    if a.step=='prepare-first':
        with c.ledger.db() as db:row=dict(db.execute("SELECT * FROM episodes WHERE id='d3c2ca141d8fdfb7a7312fc49b2b9e47'").fetchone())
        result=c.progress(row)
    elif a.step=='dispatch':result=Dispatcher(root,{'batch_size':4},handlers=handlers(c)).tick()
    elif a.step=='advance':
        with c.ledger.db() as db:
            rows=[dict(x) for x in db.execute("SELECT * FROM episodes WHERE id='d3c2ca141d8fdfb7a7312fc49b2b9e47' OR id IN (SELECT value FROM controller_state WHERE key='visual_proof_second_episode')")]
        result={'episodes':[c.progress(row) for row in rows]}
    elif a.step in {'discover','auto'}:
        # Real configured feeds/search and research. No caller-supplied source,
        # script, picture or generated fixture is injected here.
        import sqlite3
        production=pathlib.Path(r'C:\Users\Bulel\sa_viral_bot/work/research/shared_quota.sqlite3')
        with sqlite3.connect(production.resolve().as_uri()+'?mode=ro',uri=True) as baseline:
            original_episodes={row[0] for row in baseline.execute('SELECT id FROM episodes')}
        found=c.discover();selected=None
        for topic in found.get('dossiers',[]):
            d=json.loads((root/'dossiers'/(topic+'.json')).read_text())
            if d.get('target_channel')!='the_paper_trail':continue
            episode=c.put('the_paper_trail',topic,time.time())
            if a.step=='auto' and episode in original_episodes:continue
            with c.ledger.db() as db:row=dict(db.execute('SELECT * FROM episodes WHERE id=?',(episode,)).fetchone())
            if row['state']=='UPLOADED_PRIVATE' or episode=='d3c2ca141d8fdfb7a7312fc49b2b9e47':continue
            with c.ledger.db() as db:db.execute("INSERT OR REPLACE INTO controller_state VALUES('visual_proof_second_episode',?)",(episode,))
            selected=c.progress(row);break
        if not selected and a.step=='auto':
            from sources.story_production import legacy_research
            with c.ledger.db() as db:backlog=[dict(x) for x in db.execute("SELECT * FROM episodes WHERE channel='the_paper_trail' AND state='BLOCKED_EXTERNAL' ORDER BY changed LIMIT 18")]
            # Prefer public article leads over a social page that may require
            # login. Selection is programmatic; no URL or script is supplied.
            backlog.sort(key=lambda row:'facebook.com' in json.dumps(json.loads((root/'dossiers'/(row['dossier']+'.json')).read_text()).get('sources',[])))
            for old in backlog[:6]:
                d=json.loads((root/'dossiers'/(old['dossier']+'.json')).read_text())
                if d.get('story_research_version')==2:continue
                migrated=legacy_research(c,old,d)
                for topic in migrated.get('routed_dossiers',[]):
                    d=json.loads((root/'dossiers'/(topic+'.json')).read_text())
                    if d.get('target_channel')!='the_paper_trail':continue
                    episode=c.put('the_paper_trail',topic,time.time())
                    if episode in original_episodes:continue
                    with c.ledger.db() as db:
                        db.execute("INSERT OR REPLACE INTO controller_state VALUES('visual_proof_second_episode',?)",(episode,))
                        row=dict(db.execute('SELECT * FROM episodes WHERE id=?',(episode,)).fetchone())
                    selected=c.progress(row);break
                if selected:break
        result={'discovery':found,'selected':selected}
        if a.step=='auto':
            write_json(root/'reports/visual_proof/automatic_discovery.json',result)
            if not selected:raise RuntimeError('NO_RESEARCH_ELIGIBLE_FRESH_OR_BACKLOG_CANDIDATE')
            with c.ledger.db() as db:episode=db.execute("SELECT value FROM controller_state WHERE key='visual_proof_second_episode'").fetchone()[0]
            events=[]
            for attempt in range(24):
                from operator_controls import read as controls
                if controls(root)['paused']:raise RuntimeError('PROOF_PAUSED_BY_OPERATOR')
                with c.ledger.db() as db:row=dict(db.execute('SELECT * FROM episodes WHERE id=?',(episode,)).fetchone())
                before=c.progress(row);events.append(before)
                print(json.dumps({'auto_iteration':attempt,'episode':episode,'state':before.get('state')}),flush=True)
                if before.get('state')=='UPLOADED_PRIVATE':break
                stage=Dispatcher(root,{'batch_size':4},handlers=handlers(c)).tick();events.append(stage)
                print(json.dumps({'dispatcher':stage}),flush=True)
                write_json(root/'reports/visual_proof/automatic_progress.json',{'episode':episode,'events':events})
                errors=[e for e in stage.get('events',[]) if e.get('status')=='HOLD_STAGE_ERROR']
                if errors:
                    if all(e.get('reason') in {'RUNPOD_CAPACITY_UNAVAILABLE','RUNPOD_CAPACITY_COOLDOWN','NO_AUTHORIZED_REPLACEMENT_CAPACITY'} for e in errors):
                        time.sleep(60);continue
                    raise RuntimeError('AUTOMATIC_PROOF_STAGE_FAILED_SEE_LOG')
                time.sleep(2)
            else:raise RuntimeError('AUTOMATIC_PROOF_BOUND_EXHAUSTED')
            result={'episode':episode,'state':'UPLOADED_PRIVATE','events':events}
    else:
        with q.db() as db:jobs=[dict(x) for x in db.execute("SELECT id,queue,status,reason FROM jobs WHERE status IN ('queued','running','needs_reconciliation')")]
        result={'jobs':jobs}
    path=root/'reports/visual_proof'/(a.step+'_'+str(int(time.time()))+'.json');write_json(path,result)
    print(json.dumps({'step':a.step,'result':result,'log':str(path)}),flush=True)

if __name__=='__main__':main()
