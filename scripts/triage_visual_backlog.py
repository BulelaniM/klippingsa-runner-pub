"""Run the automatic legacy research bridge once over the original visual holds.

No GPU work, encoding or upload is performed by this bounded migration.
"""
import json
import pathlib
import sys
import time

ROOT=pathlib.Path(r'C:\Users\Bulel\sa_viral_bot')
sys.path.insert(0,str(ROOT))

def main():
    import dashboard_backend as backend
    from production_controller import Controller
    from sources.story_production import legacy_research
    from newsroom.common import write_json
    backend.authorize(ROOT);controller=Controller(ROOT)
    with controller.ledger.db() as c:
        rows=[dict(r) for r in c.execute("SELECT * FROM episodes WHERE state='BLOCKED_EXTERNAL' AND reason IN ('SOURCE_MEDIA_OR_NATIVE_GRAPHIC_REQUIRED','SOURCE_AUDIO_HIGHLIGHT_REQUIRED') ORDER BY dossier,channel LIMIT 54")]
    events=[];report=ROOT/'reports/visual_bridge_20261029/backlog_triage.json'
    for row in rows:
        dossier=json.loads((ROOT/'dossiers'/(row['dossier']+'.json')).read_text())
        try:event=legacy_research(controller,row,dossier)
        except Exception as exc:
            event={'id':row['id'],'channel':row['channel'],'state':'DEFERRED_QUOTA','blockers':['SOURCE_RESEARCH_'+type(exc).__name__.upper()]}
            controller.transition(row['id'],event['state'],{'reason':event['blockers'][0]})
        events.append(event)
        with controller.ledger.db() as c:c.execute('UPDATE episodes SET next_at=? WHERE id=?',(time.time()+3600,row['id']))
        write_json(report,{'status':'COMPLETE' if len(events)==len(rows) else 'IN_PROGRESS','total':len(rows),'processed':len(events),'events':events})
    print(json.dumps({'status':'COMPLETE','processed':len(events),'report':str(report),
        'rejected_or_routed':sum(e['state']=='FAILED_FINAL' for e in events),'awaiting_research_allowance':sum(e['state']=='DEFERRED_QUOTA' for e in events)}))

if __name__=='__main__':main()
