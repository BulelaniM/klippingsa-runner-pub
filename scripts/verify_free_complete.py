"""Single safe command: sequential offline regressions, evidence and hashes.

Run from dev root: python scripts/verify_free_complete.py
Never executes the heavy bot cycle, live providers, upload, or Windows controller.
"""
from __future__ import annotations
import argparse
import ast
import datetime
import json
import os
import pathlib
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
try:from scripts.campaign_safeguards import ROOT,REPORT,PRODUCTION,inventory,save_json,baseline
except ModuleNotFoundError:from campaign_safeguards import ROOT,REPORT,PRODUCTION,inventory,save_json,baseline

PLAN=ROOT/'work/experiments/plan_v3_editing_director'
SIDE_SUITE_DIRS=[
    PLAN/'channel_director_v2_weekly_supervisor_v1_0/tests',
    PLAN/'channel_director_v2_weekly_supervisor_v1_0/production_worker_v1_1/tests',
    PLAN/'channel_director_v2_p0_contract_gate/tests',
    PLAN/'channel_director_v2_edl_phase1/tests',
    PLAN/'channel_director_v2_visual_phase2/tests',
    PLAN/'channel_director_v2_pipeline_bridge/tests',
    PLAN/'channel_director_v2_prevoice_phase5/tests',
    PLAN/'channel_director_v2_story_flow_phase4/tests',
    PLAN/'channel_director_v2_weekly_queue_phase6_v1_1/tests',
    PLAN/'package/tests',
    PLAN/'adapter_to_consumer_e2e_v4/tests',
    PLAN/'producer_contract_cli_v1/tests',
    PLAN/'timebase_consumer_contract_v1',
]

def sanitize(text):
    text=re.sub(r'AIza[0-9A-Za-z_-]{20,}', '[REDACTED_GOOGLE_KEY]',text)
    text=re.sub(r'(?i)(Bearer\s+)[\w.\-]+',r'\1[REDACTED]',text)
    text=re.sub(r'(?i)([?&](?:key|api_key|token|access_token|secret)=)[^\s&\"\']+',r'\1[REDACTED]',text)
    # Remove actual configured secret VALUES only from diagnostics, never source.
    for key,value in os.environ.items():
        if any(x in key.upper() for x in ('API_KEY','TOKEN','SECRET','PASSWORD')) and len(value)>=8:
            text=text.replace(value,'[REDACTED]')
    return text

def suites():
    root=sorted(p for p in ROOT.glob('test_*.py') if p.name!='test_search.py')
    # Scheduler stress always isolated and serial, before all other modules.
    root.sort(key=lambda p:(p.name!='test_gemini_request_scheduler.py',p.name))
    paths=root+sorted((ROOT/'tests').glob('test_*.py'))
    paths += [p for p in SIDE_SUITE_DIRS if p.exists()]
    paths += [PLAN/'tools/test_plan_v3_visual_overlay_adapter_v1.py',PLAN/'tools/test_plan_v3_visual_event_contract_v1.py']
    return [str(p.relative_to(ROOT)).replace('\\','/') for p in paths if p.exists()]

def parse_xml(path):
    if not path.exists():
        return []
    rows=[]
    for node in ET.parse(path).iter('testcase'):
        state='passed';reason=''
        for tag in ('failure','error','skipped'):
            child=node.find(tag)
            if child is not None:
                state={'failure':'failed','error':'error','skipped':'skipped'}[tag]
                reason=sanitize(child.get('message',''))[:1000]
                break
        rows.append({'name':node.get('classname','')+'::'+node.get('name',''),
                     'status':state,'duration_s':float(node.get('time','0')),'reason':reason})
    return rows

def syntax_check():
    files=inventory(ROOT)
    errors=[];count=0
    for relative in files:
        if relative.endswith('.py'):
            count+=1
            try:
                ast.parse((ROOT/relative).read_text(encoding='utf-8-sig'),filename=relative)
            except (SyntaxError,UnicodeError) as exc:
                errors.append({'file':relative,'error_type':type(exc).__name__,'line':getattr(exc,'lineno',None)})
    return {'files':count,'errors':errors}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--only',action='append',help='Rerun named suite; all previous attempts retained')
    ns=parser.parse_args()
    if ROOT.resolve()==PRODUCTION.resolve():
        raise SystemExit('Refuse production execution')
    baseline()
    lock=REPORT/'verification.lock'
    if lock.exists():
        raise SystemExit('Another campaign run may be active; inspect verification.lock before removing it')
    lock.write_text(str(os.getpid()))
    try:
        ledger_path=REPORT/'test_ledger.json'
        ledger=json.loads(ledger_path.read_text()) if ledger_path.exists() else {'attempts':[]}
        selected=ns.only or suites()
        if any(p not in suites() for p in selected):
            raise SystemExit('Suite not on offline allowlist')
        env=os.environ.copy()
        for key in list(env):
            if any(x in key.upper() for x in ('API_KEY','BEARER_TOKEN','ACCESS_TOKEN','REFRESH_TOKEN','CLIENT_SECRET')):
                env.pop(key)
        env.update(SA_BOT_OFFLINE_TESTS='1',PYTHONIOENCODING='utf-8',PYTHONUTF8='1',
                   PYTHONPATH=os.pathsep.join([str(ROOT/'scripts/offline_guard'),str(ROOT),str(PLAN/'tools')]),
                   PATH=str(ROOT)+os.pathsep+env.get('PATH',''))
        for index,suite in enumerate(selected):
            suite_path=ROOT/suite
            working_dir=(suite_path.parent if suite_path.is_dir() else ROOT)
            if 'production_worker_v1_1/tests' in suite:
                # This installed worker fixture resolves controller paths from
                # the project cwd. Keep its own imports isolated via PYTHONPATH.
                working_dir=ROOT
            suite_env=dict(env)
            suite_env['PYTHONPATH']=os.pathsep.join([str(ROOT/'scripts/offline_guard'),str(working_dir/'src'),str(working_dir),str(ROOT),str(PLAN/'tools')])
            label=re.sub(r'[^A-Za-z0-9_-]','_',suite)
            token=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
            logs=REPORT/'logs';logs.mkdir(exist_ok=True)
            xml=logs/(label+'_'+token+'.xml')
            log=logs/(label+'_'+token+'.log')
            cmd=[sys.executable,'-m','pytest','-q',str(suite_path),'--disable-warnings','--tb=short','-p','campaign_pytest_guard','--junitxml='+str(xml)]
            started=time.monotonic()
            print(f'[{index+1}/{len(selected)}] {suite}',flush=True)
            try:
                result=subprocess.run(cmd,cwd=working_dir,env=suite_env,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=600)
                code=result.returncode;output=result.stdout+'\n'+result.stderr
            except subprocess.TimeoutExpired as exc:
                code=124;output='Suite timeout; '+str(exc)
            log.write_text(sanitize(output),encoding='utf-8')
            if xml.exists():
                xml.write_text(sanitize(xml.read_text(encoding='utf-8')),encoding='utf-8')
            cases=parse_xml(xml)
            attempt={'suite':suite,'utc':token,'exit_code':code,'duration_s':round(time.monotonic()-started,3),
                     'log':str(log.relative_to(ROOT)).replace('\\','/'),'junit':str(xml.relative_to(ROOT)).replace('\\','/'),
                     'cases':cases,'counts':{s:sum(x['status']==s for x in cases) for s in ('passed','failed','error','skipped')}}
            ledger['attempts'].append(attempt)
            latest={a['suite']:a for a in ledger['attempts']}
            ledger['latest']=list(latest.values())
            ledger['totals']={s:sum(a['counts'][s] for a in latest.values()) for s in ('passed','failed','error','skipped')}
            ledger['failed_suites']=[a['suite'] for a in latest.values() if a['exit_code']!=0]
            save_json(ledger_path,ledger)
            save_json(REPORT/'checkpoint.json',{'phase':'verification','last_suite':suite,'completed_suites':len(latest),'totals':ledger['totals']})
            print(json.dumps({'exit_code':code,'counts':attempt['counts'],'duration_s':attempt['duration_s']}),flush=True)
        ledger['syntax']=syntax_check()
        initial=json.loads((REPORT/'baseline.json').read_text())
        current=inventory(PRODUCTION) if PRODUCTION.exists() else None
        ledger['production_unchanged']=current==initial['production']
        save_json(REPORT/'production_after.json',current)
        reviewer=globals().get('review_runtime_drift')
        ledger['reviewed_runtime_drift_accepted']=bool(not ledger['production_unchanged'] and reviewer and reviewer(initial['production'],current))
        save_json(ledger_path,ledger)
        print(json.dumps({'totals':ledger['totals'],'failed_suites':ledger['failed_suites'],'syntax':ledger['syntax'],'production_unchanged':ledger['production_unchanged'],'reviewed_runtime_drift_accepted':ledger['reviewed_runtime_drift_accepted']}),flush=True)
        return int(bool(ledger['failed_suites'] or ledger['syntax']['errors'] or not (ledger['production_unchanged'] or ledger['reviewed_runtime_drift_accepted'])))
    finally:
        lock.unlink(missing_ok=True)

if __name__=='__main__':
    raise SystemExit(main())
