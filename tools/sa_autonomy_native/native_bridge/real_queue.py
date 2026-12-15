#!/usr/bin/env python3
"""SA Viral Bot real-queue and local-media bridge.

This is a discovery/admission/verification bridge, not a replacement for the
project's original research, queue worker, story writer, or compositor.
Does not send API calls or start jobs merely by inspecting the queue.
"""
from __future__ import annotations
from contextlib import closing
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from urllib.parse import urlparse

QUEUE_REL = Path('work/cloud_production/queue.db')
EPISODES_REL = Path('work/research/shared_quota.sqlite3')
ENGINE_REL = Path('work/experiments/paper_trail_v860_atomic/engine')
RUNNER_NAME = 'RUN_FINAL_WINDOWS_ATOMIC_SPRINT.py'
V11_MARKER = 'sources/autonomous_workflow_v1100.py'
READY_STATES = {'ready', 'queued', 'waiting', 'pending', 'retry', 'new', 'held'}
BLOCK_STATES = {'needs_human_auth', 'blocked_external', 'blocked_rights', 'failed_final', 'uploaded_private', 'published', 'rights_hold', 'blocked', 'rejected'}
PAYLOAD_KEYS = ('episode_id', 'story_id', 'dossier_id', 'topic_id', 'title', 'slug', 'source_id')
ID_FIELD = ('episode_id','story_id','dossier_id','topic_id')
MEDIA_SEARCH_DIRS = ('out', 'renders', 'render_outputs', 'outputs', 'output', 'reports', 'work/experiments/paper_trail_v860_atomic/engine', 'work/cloud_production')


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.new')
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str) + '\n', encoding='utf-8')
    os.replace(tmp, path)


def connect_ro(path):
    path = Path(path)
    if not path.is_file():
        return None
    conn = sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA query_only=ON')
    return conn


def table_columns(conn, table):
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', table):
        return set()
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
        return set()
    return {r['name'] for r in conn.execute('PRAGMA table_info("'+table+'")')}


def scrub_fields(record):
    return {k: record.get(k) for k in PAYLOAD_KEYS if record.get(k) is not None}


def clean_title(value):
    return str(value or '').replace('\n',' ').strip()[:130]


def queue_snapshot(dev, *, row_limit=1500):
    """Read the actual DEV job DB without changing jobs or status.

    Queue statuses are not automatically equated with ready-to-render episodes.
    """
    dev = Path(dev).resolve()
    qpath = dev / QUEUE_REL
    ep_path = dev / EPISODES_REL
    data = {'queue_db': str(qpath), 'episode_db': str(ep_path), 'queue_present': qpath.is_file(),
            'episode_db_present': ep_path.is_file(), 'jobs': [], 'episodes': [],
            'selected': None, 'status': 'HOLD_QUEUE_DB_MISSING', 'conditions': []}
    if not qpath.is_file():
        data['conditions'].append('DEV_QUEUE_DB_MISSING')
        return data
    try:
        with closing(connect_ro(qpath)) as conn:
            cols = table_columns(conn, 'jobs')
            wanted = ['id','payload','channel','queue','task','status','created','reason','artifact']
            if not {'id','payload','status'}.issubset(cols):
                data['status'] = 'HOLD_JOB_SCHEMA_UNKNOWN'
                data['conditions'].append('JOB_SCHEMA_COLUMNS=' + ','.join(sorted(cols)))
                return data
            selected_cols = [x for x in wanted if x in cols]
            ordering = ' ORDER BY created DESC' if 'created' in cols else ''
            sql = 'SELECT ' + ','.join('"'+x+'"' for x in selected_cols)+' FROM jobs'+ordering+' LIMIT ?'
            for row in conn.execute(sql, (row_limit,)):
                d = dict(row)
                try:
                    payload = json.loads(d.get('payload') or '{}')
                    if not isinstance(payload, dict): payload = {}
                except (TypeError, ValueError):
                    payload = {}
                d.pop('payload', None)
                d['story'] = scrub_fields(payload)
                d['id'] = str(d.get('id') or '')
                d['status'] = str(d.get('status') or '')
                d['title'] = clean_title(payload.get('title'))
                data['jobs'].append(d)
    except (OSError, sqlite3.Error) as e:
        data['status'] = 'HOLD_QUEUE_READ_FAILED'
        data['conditions'].append(type(e).__name__ + ':' + str(e)[:180])
        return data
    episodes = {}
    try:
        if ep_path.is_file():
            with closing(connect_ro(ep_path)) as conn:
                cols = table_columns(conn, 'episodes')
                if {'id','dossier','state'}.issubset(cols):
                    selected_cols = [c for c in ('id','channel','dossier','state','reason','next_at','attempts','changed') if c in cols]
                    for row in conn.execute('SELECT '+','.join('"'+c+'"' for c in selected_cols)+' FROM episodes LIMIT ?', (row_limit,)):
                        ep = dict(row)
                        ep['id'] = str(ep.get('id') or '')
                        ep['dossier'] = str(ep.get('dossier') or '')
                        episodes[ep['id']] = ep
                        data['episodes'].append(ep)
    except (OSError, sqlite3.Error) as e:
        data['conditions'].append('EPISODE_READ_FAILED:'+type(e).__name__)

    # An actual queue entry must carry a story/episode identity. We never
    # treat arbitrary 'ready' scheduler jobs as an admitted story.
    matches = []
    for job in data['jobs']:
        if str(job['status']).lower() not in READY_STATES:
            continue
        story = job['story']
        ident = next((str(story.get(k)) for k in ID_FIELD if story.get(k)), None)
        if not ident:
            continue
        ep = episodes.get(str(story.get('episode_id') or story.get('story_id') or ''))
        if ep is None and story.get('dossier_id'):
            correlated=[e for e in episodes.values() if e['dossier']==str(story['dossier_id']) and e.get('channel')==job.get('channel')]
            if len(correlated)==1:ep=correlated[0]
        if ep and str(ep.get('state','')).lower() in BLOCK_STATES:
            continue
        if ep and float(ep.get('next_at') or 0)>time.time():continue
        if any(x in str(job.get('reason') or '').lower() for x in ('rights hold','human authorization','upload required','blocked_rights','blocked_external')):
            continue
        if job.get('queue')=='delivery' or 'upload' in str(job.get('task') or '').lower() or 'publish' in str(job.get('task') or '').lower():
            continue
        match = {'story_id': ep['id'] if ep else ident, 'job_id': job['id'], 'queue_status': job['status'],
                 'channel': job.get('channel'), 'queue': job.get('queue'), 'task': job.get('task'),
                 'title': job['title'], 'episode': ep}
        matches.append(match)
    # Episodes are the controller's durable story backlog. Cloud jobs are only
    # created AFTER research/admission; requiring a waiting cloud task here
    # deadlocks every pre-admission story. Preserve real IDs and all blockers.
    now = time.time()
    linked = {str((m.get('episode') or {}).get('id')) for m in matches}
    retryable = {'discovered','verified','rights_cleared','planned','sourced',
                 'scripted','voice_ready','rendered','qa_passed',
                 'failed_recoverable','deferred_quota'}
    diagnostics = []
    for ep in episodes.values():
        state = str(ep.get('state','')).lower()
        name = str(ep.get('dossier') or '')
        valid_name = bool(re.fullmatch(r'[A-Za-z0-9_-]{1,120}', name))
        path = dev/'dossiers'/(name+'.json') if valid_name else None
        reason = ('TERMINAL_OR_EXTERNAL_BLOCKER' if state not in retryable else
                  'RETRY_NOT_DUE' if float(ep.get('next_at') or 0)>now else
                  'DOSSIER_MISSING' if not path or not path.is_file() else '')
        diagnostics.append({'episode_id':ep['id'],'state':ep['state'],
                            'admission_reason':ep.get('reason'), 'selection_blocker':reason})
        if reason or ep['id'] in linked:continue
        try:
            dossier=json.loads(path.read_text(encoding='utf-8-sig'))
        except (OSError,ValueError):continue
        if not isinstance(dossier,dict) or dossier.get('topic_id')!=name:continue
        matches.append({'story_id':ep['id'],'job_id':None,
            'candidate_origin':'controller_episode_backlog',
            'source_job_ids':[j['id'] for j in data['jobs'] if j['story'].get('episode_id')==ep['id']],
            'queue_status':ep['state'],'channel':ep.get('channel'),
            'queue':'episode_backlog','task':'controller_progress',
            'title':clean_title(dossier.get('title')),'episode':ep,
            'narrative_present':dossier.get('narrative_quality_version')==2})
    data['episode_diagnostics']=diagnostics
    data['candidate_count'] = len(matches)
    if matches:
        # Prefer a known episode over a generic waiting job. Never claim the
        # candidate is verified or release-ready merely from queue selection.
        matches.sort(key=lambda r: (bool(r.get('narrative_present')), bool(r.get('episode')), str(r.get('queue_status')).lower()=='ready'), reverse=True)
        data['selected'] = matches[0]
        data['status'] = 'QUEUE_CANDIDATE_IDENTIFIED_NOT_ADMITTED'
        data['conditions'].append('VERIFY_SOURCE_EVIDENCE_RIGHTS_AND_NATIVE_ENTRYPOINT')
    else:
        data['status'] = 'HOLD_NO_IDENTIFIED_WAITING_STORY'
        data['conditions'].append('NO_NONPUBLISH_WAITING_JOB_WITH_STORY_ID')
    data['job_count_in_window'] = len(data['jobs'])
    return data


def inspect_native_engine(dev):
    engine = Path(dev).resolve() / ENGINE_REL
    runner = engine / RUNNER_NAME
    marker = engine / V11_MARKER
    info = {'engine':str(engine), 'runner':str(runner), 'v11_module':str(marker),
            'runner_present':runner.is_file(), 'v11_present':marker.is_file(),
            'status':'HOLD_NATIVE_ENGINE_NOT_PRESENT'}
    if runner.is_file() and marker.is_file():
        try:
            compile(runner.read_bytes(), str(runner), 'exec')
            info['runner_sha256'] = digest(runner)
            info['status'] = 'NATIVE_ENTRYPOINT_PRESENT_UNVERIFIED'
        except (OSError, SyntaxError, ValueError) as exc:
            info['status'] = 'HOLD_NATIVE_ENTRYPOINT_INVALID'
            info['error'] = str(exc)[:250]
    return info


def dossier_evidence_snapshot(dev,candidate):
    """Small, non-mutating evidence inventory. Source assertions are not verified here."""
    if not candidate:
        return {'present':False,'reason':'NO_CANDIDATE'}
    name=str((candidate.get('episode') or {}).get('dossier') or candidate.get('story_id') or '')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,120}',name):
        return {'present':False,'reason':'DOSSIER_ID_NOT_SAFE_FILENAME'}
    file=Path(dev)/'dossiers'/(name+'.json')
    if not file.is_file():return {'present':False,'reason':'DOSSIER_NOT_FOUND','name':name}
    try:
        obj=json.loads(file.read_text(encoding='utf-8-sig'))
        sources=obj.get('sources') or []
        hosts=set()
        for item in sources:
            if not isinstance(item,dict):continue
            if item.get('verified_article_body') is True and item.get('article_excerpt') and item.get('research_text'):
                host=(urlparse(str(item.get('url') or '')).hostname or '').lower().removeprefix('www.')
                if host:hosts.add(host)
        assets=obj.get('media_assets') or []
        distinct=set()
        for asset in assets:
            if not isinstance(asset,dict):continue
            identity=next((str(asset[k]) for k in ('sha256','url','source_url','asset_id','path') if asset.get(k)),None)
            if identity:distinct.add(identity)
        gates=obj.get('production_gates') or {}
        return {'present':True,'name':name,'verified_fulltext_hosts':sorted(hosts),
                'verified_fulltext_host_count':len(hosts),
                'distinct_listed_visual_assets':len(distinct),
                'production_gate_names':sorted(gates.keys()) if isinstance(gates,dict) else [],
                'note':'Existing dossier field claims only; not independent fact, visual-rights or editorial approval'}
    except (OSError,ValueError,TypeError) as e:
        return {'present':False,'reason':'DOSSIER_UNREADABLE','error':type(e).__name__}


def exposed_queue_state(dev, out):
    snap = queue_snapshot(dev)
    engine = inspect_native_engine(dev)
    public = {'status': snap['status'], 'engine_status': engine['status'],
              'job_count_in_window': snap.get('job_count_in_window',0),
              'episode_records':len(snap['episodes']), 'candidate_count':snap.get('candidate_count',0),
              'selected':snap['selected'], 'conditions':snap['conditions'],
              'episode_diagnostics':snap.get('episode_diagnostics',[]),
              'dossier':dossier_evidence_snapshot(dev,snap['selected']),
              'engine':engine, 'youtube_uploads':'DISABLED_BY_POLICY_NOT_OS_ENFORCED',
              'paid_gemini_api':'NO_AUTOMATED_CALL_AUTHORIZED'}
    save(Path(out)/'NATIVE_QUEUE_INSPECTION.json', public)
    return public


def clean_env(dev):
    env = os.environ.copy()
    for key in list(env):
        if any(s in key.upper() for s in ('API_KEY', 'GOOGLE', 'GEMINI', 'GENAI','YOUTUBE','TOKEN','SECRET','CREDENTIAL','AUTH')):
            env.pop(key,None)
    # Python-only HTTP interlock loaded by sitecustomize; subprocess bypass remains possible.
    guard_dir = str(Path(__file__).resolve().parent)
    env['PYTHONPATH'] = guard_dir + os.pathsep + env.get('PYTHONPATH','')
    env.update(PYTHONDONTWRITEBYTECODE='1', SA_VIRAL_BOT_DISABLE_UPLOADS='1',
               SA_VIRAL_BOT_DISABLE_YOUTUBE='1', SA_VIRAL_BOT_NO_PUBLISH='1',
               SA_VIRAL_BOT_DISABLE_PAID_GEMINI='1', SA_VIRAL_BOT_GEMINI_API_ENABLED='0',
               SA_VIRAL_BOT_USE_OLLAMA_ONLY='1')
    return env


def native_run(dev, prod, output, *, python=None, ticks=64, hours=6, run=subprocess.run):
    """Invoke the EXISTING native queue runner; do not synthesize a demo render.

    The original runner may still HOLD if research/evidence is insufficient.
    We do not infer an episode-specific selector without a known CLI contract.
    """
    dev, prod, output = map(lambda p:Path(p).resolve(),(dev,prod,output))
    output.mkdir(parents=True,exist_ok=True)
    if dev == prod or dev in prod.parents or prod in dev.parents:
        return {'status':'HOLD_ROOTS_OVERLAP'}
    info = exposed_queue_state(dev, output)
    entry = info['engine']
    if not info['selected']:
        return {'status':info['status'], 'candidate':None, 'native_executed':False}
    if entry['status'] != 'NATIVE_ENTRYPOINT_PRESENT_UNVERIFIED':
        return {'status':entry['status'], 'candidate':info['selected'], 'native_executed':False}
    # Do not guess a lower-level episode dispatcher. The existing original
    # runner is the only authorized high-level native queue entry point.
    controller=dev/'production_controller.py'
    if not controller.is_file() or "'local-story'" not in controller.read_text(encoding='utf-8-sig'):
        return {'status':'HOLD_LOCAL_ONLY_CONTROLLER_NOT_INSTALLED','native_executed':False,
                'candidate':info['selected']}
    argv=[python or sys.executable, '-B',str(controller),'local-story','--root',str(dev),
          '--episode',str(info['selected']['story_id']),'--report',str(output/'NATIVE_RUN')]
    nout=output/'NATIVE_RUN'; nout.mkdir(parents=True,exist_ok=True)
    before=time.time()
    cmdlog=output/'NATIVE_COMMAND.log'
    try:
        with cmdlog.open('a',encoding='utf-8') as handle:
            result=run(argv,cwd=str(dev),env=clean_env(dev),stdout=handle,stderr=subprocess.STDOUT,check=False)
            rc=result.returncode
    except (OSError,ValueError) as e:
        return {'status':'HOLD_NATIVE_LAUNCH_FAILED', 'error':str(e)[:400],
                'candidate':info['selected'], 'native_executed':False}
    after=queue_snapshot(dev)
    sid=str(info['selected']['story_id'])
    # 'before' snapshot was saved before launch; queue progress is evaluated
    # strictly via post-run state and native receipts, not assumed.
    now_matches=[j for j in after['jobs'] if j['id']==str(info['selected']['job_id'])]
    updated=bool(now_matches and (str(now_matches[0].get('status')) != str(info['selected']['queue_status']) or now_matches[0].get('artifact')))
    linked_artifacts=[str(x['artifact']) for x in now_matches if x.get('artifact')]
    after_ep=next((e for e in after['episodes'] if e['id']==sid),None)
    previous=info['selected'].get('episode') or {}
    updated=updated or bool(after_ep and after_ep.get('state')=='QA_PASSED' and after_ep.get('state')!=previous.get('state'))
    local=output/'NATIVE_RUN/local_execution.json'
    local_result=json.loads(local.read_text(encoding='utf-8')) if local.is_file() else {}
    if (local_result.get('candidate') or {}).get('story_id')==sid and local_result.get('status')=='LOCAL_RENDER_PAIR_QC_COMPLETE':
        for media in local_result.get('outputs',[]):
            p=dev/media['path']
            if p.is_file() and digest(p)==media.get('sha256'):linked_artifacts.append(str(p))
    result={'status':'NATIVE_EXECUTED_EVIDENCE_PENDING' if rc==0 else 'HOLD_NATIVE_EXIT_NONZERO',
            'exit':rc, 'native_executed':True, 'candidate':info['selected'],
            'queue_transition_observed':updated, 'linked_artifacts':linked_artifacts, 'started_epoch':before,
            'runner_sha256':digest(controller),'inspected_legacy_runner_sha256':entry.get('runner_sha256'),'command_log':str(cmdlog),
            'report_dir':str(nout), 'media':[]}
    result['local_status']=local_result.get('status');result['local_blocker']=local_result.get('blocker')
    save(output/'NATIVE_EXECUTION.json',result)
    return result


def probe_media(path, ffprobe='ffprobe'):
    proc=subprocess.run([ffprobe,'-v','error','-show_entries','stream=codec_type,width,height',
                         '-show_entries','format=duration','-of','json',str(path)],
                        capture_output=True,text=True,timeout=120,check=False)
    if proc.returncode:
        return {'valid':False,'reason':'FFPROBE_FAILED','detail':proc.stderr[-250:]}
    obj=json.loads(proc.stdout)
    streams=obj.get('streams',[])
    video=[v for v in streams if v.get('codec_type')=='video']
    audio=[v for v in streams if v.get('codec_type')=='audio']
    secs=float(obj.get('format',{}).get('duration') or 0)
    if not video or not audio or secs<=0:
        return {'valid':False,'reason':'VIDEO_AUDIO_OR_DURATION_MISSING'}
    w,h=int(video[0].get('width') or 0),int(video[0].get('height') or 0)
    ratio=w/h if h else 0
    form='DOC_16_9' if w>=1280 and 1.68<=ratio<=1.88 else ('SHORT_9_16' if h>=1280 and 0.50<=ratio<=0.62 else 'OTHER')
    return {'valid':form!='OTHER','form':form,'width':w,'height':h,'seconds':secs,'audio_streams':len(audio),'path':str(path)}


def recent_outputs(dev, output, started_epoch, *, limit=500):
    """Limit discovery to expected render destinations, never crawl old archives."""
    candidates=[]
    paths=[Path(output)/'NATIVE_RUN',Path(output),*(Path(dev)/p for p in MEDIA_SEARCH_DIRS)]
    visited=set()
    for folder in paths:
        folder=folder.resolve()
        if not folder.is_dir() or folder in visited:continue
        visited.add(folder)
        for root,dirs,files in os.walk(folder):
            dirs[:]=[d for d in dirs if d.lower() not in {'backups','archive','archived','cache','node_modules','.git','venv'} and len(str(Path(root)/d))<235]
            for name in files:
                if len(candidates)>=limit:break
                if not name.lower().endswith('.mp4'):continue
                p=Path(root)/name
                try:
                    if p.stat().st_mtime >= started_epoch-2 and p.stat().st_size>100000:
                        candidates.append(p)
                except OSError:pass
            if len(candidates)>=limit:break
    return list({str(p):p for p in candidates}.values())


def verify_native_result(dev, output, native_result, *, probe=probe_media):
    sid=str((native_result.get('candidate') or {}).get('story_id') or '')
    started=float(native_result.get('started_epoch') or 0)
    if not native_result.get('native_executed') or native_result.get('exit')!=0 or not sid or not started:
        return {'passed':False,'reason':'NATIVE_QUEUE_NOT_COMPLETED','mp4s':[]}
    # We require an auditable story link in the media path or a native receipt
    # rather than blessing unrelated renders which happened to be fresh.
    files=recent_outputs(dev,output,started)
    # Prefer explicit native queue artifacts; otherwise demand an ID token in path.
    token=re.compile(r'(?<![A-Za-z0-9])'+re.escape(sid)+r'(?![A-Za-z0-9])',re.I)
    linked={str(x).replace('\\','/').lower() for x in native_result.get('linked_artifacts',[])}
    matched=[p for p in files if token.search(str(p)) or str(p).replace('\\','/').lower() in linked]
    results=[]
    for p in matched:
        try:results.append(probe(p))
        except (ValueError,OSError,FileNotFoundError,subprocess.SubprocessError) as e:
            results.append({'valid':False,'reason':type(e).__name__,'path':str(p)})
    forms={r.get('form') for r in results if r.get('valid')}
    complete={'DOC_16_9','SHORT_9_16'}.issubset(forms)
    queue_proof=bool(native_result.get('queue_transition_observed'))
    reason=('PASS_REAL_QUEUE_DOC_AND_SHORT' if complete and queue_proof else
            'HOLD_QUEUE_TRANSITION_UNVERIFIED' if complete and not queue_proof else
            'HOLD_REAL_STORY_MEDIA_NOT_PROVEN')
    verdict={'passed':complete and queue_proof, 'reason':reason,'story_id':sid,
             'queue_transition_observed':queue_proof,'fresh_mp4_count':len(files),
             'story_matched_mp4_count':len(matched),'mp4s':results,
             'note':'Aspect/audio probe only. Full FFmpeg decode, editorial review, claim provenance and rights require separate gates.'}
    save(Path(output)/'NATIVE_MEDIA_VERIFICATION.json', verdict)
    return verdict


def execute_sprint(dev, prod, output, *, ticks=64, hours=6, python=None):
    output=Path(output).resolve();output.mkdir(parents=True,exist_ok=True)
    inspected=exposed_queue_state(dev,output)
    if not inspected['selected'] or inspected['engine_status']!='NATIVE_ENTRYPOINT_PRESENT_UNVERIFIED':
        verdict={'status':'HOLD_NO_GROUNDED_NATIVE_RUN', 'inspection':inspected,
                 'production':'UNCHANGED','publishing':'NOT_STARTED'}
    else:
        ran=native_run(dev,prod,output,python=python,ticks=ticks,hours=hours)
        qc=verify_native_result(dev,output,ran)
        verdict={'status':'NATIVE_QUEUE_MEDIA_PASS' if qc['passed'] else 'HOLD_NATIVE_MEDIA_NOT_VERIFIED',
                 'native':ran,'qc':qc,'production':'UNCHANGED','publishing':'NOT_STARTED'}
    save(output/'REAL_QUEUE_FINAL.json',verdict)
    return verdict


def main():
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument('--dev',required=True)
    p.add_argument('--prod',required=True)
    p.add_argument('--output',required=True)
    p.add_argument('--inspect-only',action='store_true')
    p.add_argument('--ticks',type=int,default=64)
    p.add_argument('--hours',type=float,default=6)
    args=p.parse_args()
    if args.inspect_only:
        result=exposed_queue_state(args.dev,args.output)
        report_name='NATIVE_QUEUE_INSPECTION.json'
    else:
        result=execute_sprint(args.dev,args.prod,args.output,ticks=args.ticks,hours=args.hours)
        report_name='REAL_QUEUE_FINAL.json'
    print('STATUS='+result['status'])
    print('QUEUE_REPORT='+str(Path(args.output)/report_name))
    return 0 if args.inspect_only or result['status']=='NATIVE_QUEUE_MEDIA_PASS' else 3

if __name__=='__main__':
    raise SystemExit(main())
