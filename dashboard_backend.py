"""Local dashboard backend. No web server, model loading or provider calls."""
import datetime as dt
import hashlib
import json
import os
import pathlib
import sqlite3
import subprocess
from operator_controls import read,save,CHANNELS
from notification_copy import NAMES,REASONS

TASKS=('sa_viral_bot','sa_viral_bot_monitor')

def operating_status(controls,health,tasks,waiting=0,scheduler_error=False):
    main=next((t for t in tasks if t['name']=='sa_viral_bot'),None)
    if controls['paused'] or (main and main['state']=='Disabled'):
        return {'label':'Stopped','color':'#ff7078','message':'New production work is stopped. Any operation already underway may finish safely.'}
    if scheduler_error or not main:
        return {'label':'Check scheduler','color':'#ffbd69','message':'Windows scheduler status is unavailable. The dashboard cannot confirm the bot is enabled.'}
    if health.get('status')=='PIPELINE_STALLED_WARNING':
        why=', '.join(health.get('pipeline_blockers',[])[:3]) or 'Check Stories and notifications for the exact blocker.'
        return {'label':'Pipeline stalled','color':'#ffbd69','message':'No production progress. '+why}
    if health.get('status')=='CONTROLLER_FAILED' or (main['state']!='Running' and main.get('result',0) not in {0,267009}):
        return {'label':'Needs attention','color':'#ffbd69','message':'The latest run reported a fault. Check Notifications and Stories & holds.'}
    if waiting:
        return {'label':'Running · holds','color':'#ffbd69','message':'The bot is enabled, but '+str(waiting)+' stories are waiting for sources, checks or provider allowance. Other eligible work can continue.'}
    return {'label':'Running','color':'#65d6ad','message':'Production is working through its queues.' if main['state']=='Running' else 'The bot is enabled and waiting for its next scheduled run.'}

def load(root,name,default=None):
    try:return json.loads((pathlib.Path(root)/name).read_text(encoding='utf-8-sig'))
    except (OSError,ValueError):return {} if default is None else default

def rows(root,name,sql):
    path=pathlib.Path(root)/name
    if not path.exists():return []
    try:
        with sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=1) as c:
            c.row_factory=sqlite3.Row;return [dict(r) for r in c.execute(sql)]
    except sqlite3.Error:return []

def tasks():
    command="@('sa_viral_bot','sa_viral_bot_monitor') | ForEach-Object { $t=Get-ScheduledTask -TaskName $_; $i=Get-ScheduledTaskInfo -TaskName $_; [pscustomobject]@{name=$_.ToString();state=$t.State.ToString();last=$i.LastRunTime.ToString('s');next=$i.NextRunTime.ToString('s');result=$i.LastTaskResult} } | ConvertTo-Json -Compress"
    result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',"$ErrorActionPreference='Stop'; "+command],capture_output=True,text=True,timeout=20,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode:raise RuntimeError('Windows scheduler could not be read.')
    return json.loads(result.stdout)

def snapshot(root):
    root=pathlib.Path(root);cfg=load(root,'config/autonomous_production.json');controls=read(root)
    jobs=rows(root,'work/research/shared_quota.sqlite3','SELECT id,channel,dossier,state,reason,changed FROM episodes ORDER BY changed DESC LIMIT 150')
    for job in jobs:
        dossier=load(root,'dossiers/'+job['dossier']+'.json')
        job['title']=dossier.get('title') or 'Story awaiting source details'
    counts=rows(root,'work/research/shared_quota.sqlite3','SELECT state,count(*) count FROM episodes GROUP BY state')
    notices=rows(root,'work/autonomous/notifications.sqlite3','SELECT title,body,state FROM outbox ORDER BY rowid DESC LIMIT 30')
    publications=[]
    for file in (root/'work/autonomous/publication').glob('*.json'):
        value=load(root,str(file.relative_to(root)))
        if value.get('status')=='VERIFIED_PUBLIC':publications.append(value)
    known={v['video_id'] for v in publications}
    for file in (root/'work/autonomous/completed_deliveries').glob('*.json'):
        value=load(root,str(file.relative_to(root)))
        if value.get('status')=='VERIFIED_PRIVATE' and value.get('video_id') not in known:
            publications.append(value);known.add(value['video_id'])
    observed=rows(root,'work/cloud_production/queue.db','SELECT payload FROM observations WHERE id=1')
    stories=rows(root,'work/research/shared_quota.sqlite3','SELECT id,title,stage,reason,body FROM story_runs ORDER BY updated DESC LIMIT 100')
    for story in stories:
        body=json.loads(story['body'])
        story['review_dossiers']={topic:load(root,'dossiers/'+topic+'.json') for topic in body.get('dossiers',[])[:10]}
    research_budget=rows(root,'work/research/shared_quota.sqlite3','SELECT scope,bucket,used FROM story_router_counters')
    failovers=rows(root,'work/cloud_production/queue.db',"SELECT key,value FROM metadata WHERE key LIKE 'narration_failover:%'")
    return {'controls':controls,'channels':cfg.get('channels',{}),'health':load(root,'work/autonomous/controller_health.json'),
            'stories':stories,'research_budget':research_budget,'failovers':[{'job':r['key'].split(':',1)[1],**json.loads(r['value'])} for r in failovers],
            'runtime':load(root,'reports/autonomous_production_20261027/runtime_status.json'),'jobs':jobs,'counts':counts,
            'notices':notices,'videos':publications,'financial':json.loads(observed[0]['payload']) if observed else {}}

def authorize(root):
    root=pathlib.Path(root)
    os.environ['SA_BOT_PRODUCTION_RELEASE_SHA256']=hashlib.sha256((root/'config/production_release.json').read_bytes()).hexdigest()
    from production_release import authorize as guard
    guard(root/'work/autonomous',write=True)

def action(root,operation):
    if operation not in {'start','stop','run_now'}:raise ValueError('Unknown dashboard command.')
    authorize(root);value=read(root)
    if operation=='stop':
        value['paused']=True;save(root,value)
        command="Disable-ScheduledTask -TaskName 'sa_viral_bot' | Out-Null"
    else:
        if operation=='start':value['paused']=False;save(root,value)
        elif value['paused']:raise ValueError('Start the bot before choosing Run now.')
        command="@('sa_viral_bot','sa_viral_bot_monitor') | ForEach-Object { Enable-ScheduledTask -TaskName $_ | Out-Null }; Start-ScheduledTask -TaskName 'sa_viral_bot'"
    result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',"$ErrorActionPreference='Stop'; "+command],capture_output=True,text=True,timeout=20,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode:raise RuntimeError('Windows could not change the scheduler. Your requested stop remains saved.' if operation=='stop' else 'Windows could not start the scheduler.')
    if operation=='stop':
        from runtime_notifications import Notifier
        notifier=Notifier(root);notifier.observe('controller','OPERATOR_PAUSED');notifier.deadman(enabled=False);notifier.flush()
    return 'Stopping safely: current work may finish first.' if operation=='stop' else 'Scheduler enabled. The controller will run when its single-instance lock is available.'

def settings(root,auto_publish,channels):
    authorize(root);value=read(root);value.update(auto_publish=bool(auto_publish),channels={k:bool(channels[k]) for k in CHANNELS});save(root,value)
    return 'Settings saved. They apply before the next operation; work already underway may finish.'

def approve_story(root,identity,expected_body,expected_dossiers):
    from newsroom.common import safe_id,digest,write_json
    authorize(root);identity=safe_id(identity)
    records=rows(root,'work/research/shared_quota.sqlite3','SELECT id,body FROM story_runs')
    record=next((r for r in records if r['id']==identity),None)
    if not record or record['body']!=expected_body:raise ValueError('Story changed since inspection. Review its latest version first.')
    story=json.loads(record['body'])
    if not story or story.get('outcome')!='SELECTED':raise ValueError('Only a selected, inspected story can be approved.')
    for topic in story.get('dossiers',[]):
        dossier=load(root,'dossiers/'+safe_id(topic)+'.json')
        if expected_dossiers.get(topic)!=digest(dossier):raise ValueError('The script or evidence changed. Inspect it again before approval.')
    for topic in story.get('dossiers',[]):
        dossier=load(root,'dossiers/'+safe_id(topic)+'.json')
        write_json(pathlib.Path(root)/'work/story_research/public_reviews'/(topic+'.json'),
            {'human_approved':True,'dossier_sha256':digest(dossier),'reviewed_at':dt.datetime.now(dt.timezone.utc).isoformat()})
    return 'Public review recorded. Existing identity, source evidence and rendered QC checks still apply.'

def research_inspector(record,budget):
    body=json.loads(record['body']);dossier=body.get('dossier',{});graph=dossier.get('provenance_graph',{})
    lines=[record['title'],'Stage: '+record['stage'],'Reason: '+str(record.get('reason') or body.get('reason') or 'Research in progress').replace('_',' ').capitalize(),
        '',f"Detected source roots: {graph.get('independent_root_count','Not assessed')} (upper bound, not proof)",
        'Graph confidence: '+graph.get('confidence','Not assessed')]
    nodes={n['id']:n for n in graph.get('nodes',[])}
    for group in graph.get('root_groups',[]):
        lines.append('  Root: '+', '.join(nodes.get(n,{}).get('outlet') or n for n in group))
    lines+=['','Claim ledger']
    for claim in dossier.get('claims',[]):
        lines.extend([claim['claim_id']+': '+claim['text'],
            '  Occurrence: '+claim.get('occurrence_status','Not assessed').replace('_',' ').lower(),
            '  Underlying claim: '+claim.get('truth_status','Not assessed').replace('_',' ').lower(),
            '  Sources: '+', '.join(claim.get('canonical_urls',[]))])
        for response in claim.get('responses',[]):lines.append('  Response: '+str(response.get('text') or response.get('response','')))
    for topic,child in record.get('review_dossiers',{}).items():
        lines+=['','Exact script for '+NAMES.get(child.get('target_channel'),child.get('target_channel','channel'))+': '+child.get('title',topic)]
        for beat in child.get('beats',[]):lines.append(beat['beat_id']+': '+beat['text'])
    lines+=['','Output opportunities']
    for opportunity in dossier.get('story_opportunity_map',[]):
        lines.append(NAMES.get(opportunity['target_channel'],opportunity['target_channel'])+' · Tier '+str(opportunity['output_tier'])+' · '+opportunity['editorial_angle'])
    lines+=['','Persisted research allowance used (attempts, including uncertain requests)']
    for row in budget:lines.append(str(row['scope'])+' '+str(row['bucket'])+': '+str(row['used']))
    return '\n'.join(lines)
