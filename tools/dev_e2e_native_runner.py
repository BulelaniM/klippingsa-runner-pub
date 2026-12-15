#!/usr/bin/env python3
"""One bounded native DEV-only episode: existing backlog -> documentary + Short -> local media proof.
No bot.py run/watch, uploads, publishing, account management, Gemini, or new story discovery.
"""
from __future__ import annotations
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import traceback

DEV_NAME = 'sa_viral_bot_dev_planv2_gate_20261014_172223'
ALLOWED_DIRTY = {'sources/native_local_production.py'}
REQUIRED_FILES = ('bot.py', 'production_controller.py', 'sources/native_local_production.py',
                  'documentary_quality.py', 'tools/quality_loop/render_judge.py')
FLAG_CHECK = ('SA_VIRAL_BOT_DISABLE_UPLOADS', 'SA_VIRAL_BOT_NO_PUBLISH',
              'SA_VIRAL_BOT_DISABLE_PAID_GEMINI')

def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for part in iter(lambda: f.read(1024*1024), b''):
            h.update(part)
    return h.hexdigest()

def run_process(args, cwd, timeout=30, env=None, outfile=None, errfile=None):
    kwargs = dict(cwd=str(cwd), env=env, timeout=timeout)
    if outfile is None:
        p = subprocess.run(args, capture_output=True, text=True, errors='replace', **kwargs)
        return p.returncode, p.stdout, p.stderr
    # On Windows a process tree is terminated on timeout to avoid an abandoned FFmpeg child.
    with open(outfile, 'w', encoding='utf-8', errors='replace') as out, \
         open(errfile, 'w', encoding='utf-8', errors='replace') as err:
        proc = subprocess.Popen(args, cwd=str(cwd), env=env, stdout=out, stderr=err)
        try:
            return proc.wait(timeout=timeout), '', ''
        except subprocess.TimeoutExpired:
            if os.name == 'nt':
                subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
            else:
                proc.kill()
            try: proc.wait(timeout=10)
            except subprocess.TimeoutExpired: pass
            return 124, '', 'PROCESS_TIMEOUT'

def git(root, *args):
    code, out, err = run_process(['git','-C', str(root), *args], root, timeout=35)
    if code: raise RuntimeError('GIT_ERROR_' + '_'.join(args[:2]) + ': ' + err[-200:])
    return out.strip()

def validate_path(root):
    if root.name != DEV_NAME or not root.is_dir():
        raise RuntimeError('WRONG_DEV_ROOT')
    if os.name == 'nt':
        expected = Path(r'C:\Users\Bulel\sa_viral_bot_dev_planv2_gate_20261014_172223').resolve()
        if os.path.normcase(str(root)) != os.path.normcase(str(expected)):
            raise RuntimeError('DEV_ROOT_IDENTITY_MISMATCH')
    if git(root, 'rev-parse', '--show-toplevel').lower().replace('\\','/') != str(root).lower().replace('\\','/'):
        raise RuntimeError('GIT_ROOT_MISMATCH')
    if git(root, 'branch', '--show-current') != 'qwen-runpod-dev':
        raise RuntimeError('WRONG_BRANCH')
    code, _, _ = run_process(['git','-C',str(root),'merge-base','--is-ancestor','497e24e','HEAD'], root, timeout=15)
    if code: raise RuntimeError('QUALITY_UPGRADE_COMMIT_NOT_ANCESTOR')
    staged = git(root, 'diff', '--cached', '--name-only')
    if staged: raise RuntimeError('STAGED_CHANGES_HOLD')
    dirty = git(root, 'diff', '--name-only')
    changed = set(dirty.splitlines()) if dirty else set()
    if changed - ALLOWED_DIRTY:
        raise RuntimeError('UNREVIEWED_TRACKED_CHANGES=' + ','.join(sorted(changed - ALLOWED_DIRTY)))
    for rel in REQUIRED_FILES:
        file = root / rel
        if not file.is_file() or file.is_symlink(): raise RuntimeError('MISSING_OR_LINKED_SOURCE=' + rel)
    controller = (root/'production_controller.py').read_text(encoding='utf-8-sig')
    native = (root/'sources/native_local_production.py').read_text(encoding='utf-8-sig')
    if "'local-story'" not in controller or 'from sources.native_local_production import run' not in controller:
        raise RuntimeError('SAFE_LOCAL_STORY_ENTRYPOINT_MISSING')
    if 'LOCAL_RENDER_PAIR_QC_COMPLETE' not in native or any(k not in native for k in FLAG_CHECK):
        raise RuntimeError('NATIVE_LOCAL_POLICY_CONTRACT_CHANGED')
    return sorted(changed)

def select_episode(root):
    script = ("import json,sys;from pathlib import Path;"
              "from tools.sa_autonomy_native.native_bridge.real_queue import queue_snapshot;"
              "r=queue_snapshot(Path(sys.argv[1]));s=r.get('selected') or {};"
              "e=s.get('episode') or {};"
              "print(json.dumps({'selected_episode_id':e.get('id'),"
              "'eligible':bool(e.get('id')),'episode_count':len(r.get('episodes') or []),"
              "'blocker_count':len(r.get('episode_diagnostics') or [])}))")
    code, out, err = run_process([sys.executable,'-B','-c',script,str(root)], root, timeout=50)
    if code:
        raise RuntimeError('READ_ONLY_QUEUE_SNAPSHOT_FAILED:' + err[-380:])
    try:
        result = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError) as exc:
        raise RuntimeError('QUEUE_SNAPSHOT_INVALID') from exc
    return result

def verify_media(path, root, ffprobe, ffmpeg, seconds=240):
    full = (root / path).resolve() if not Path(path).is_absolute() else Path(path).resolve()
    if not full.is_relative_to(root) or not full.is_file():
        raise RuntimeError('MEDIA_PATH_OUTSIDE_DEV_OR_MISSING')
    pcode, out, err = run_process([str(ffprobe),'-v','error','-show_entries',
                                  'format=duration:stream=codec_type,width,height',
                                  '-of','json',str(full)], root,timeout=30)
    if pcode: raise RuntimeError('FFPROBE_FAILED:' + err[-200:])
    info = json.loads(out)
    streams = info.get('streams',[])
    duration = float(info['format'].get('duration') or 0)
    if not any(s.get('codec_type')=='video' for s in streams) or not any(s.get('codec_type')=='audio' for s in streams):
        raise RuntimeError('AUDIO_OR_VIDEO_STREAM_MISSING')
    if duration < 10: raise RuntimeError('MEDIA_TOO_SHORT')
    dcode, _, _ = run_process([str(ffmpeg),'-hide_banner','-v','error','-xerror','-i',str(full),
                                 '-f','null','-'], root,timeout=seconds,
                                outfile=full.parent/(full.stem+'.decode.stdout.log'),
                                errfile=full.parent/(full.stem+'.decode.stderr.log'))
    if dcode: raise RuntimeError('FULL_DECODE_FAILED_EXIT='+str(dcode))
    return {'path':str(full),'duration_seconds':round(duration,3),'sha256':sha256(full),
            'full_decode':'PASS','streams':[s.get('codec_type') for s in streams]}

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--dev-root', required=True)
    p.add_argument('--max-minutes', type=int, default=20)
    args=p.parse_args()
    if not 1 <= args.max_minutes <= 30: raise SystemExit('INVALID_MAX_MINUTES')
    root=Path(args.dev_root).resolve()
    # No file or folder creation before the exact DEV identity, branch and source checks.
    try:
        checked_dirty=validate_path(root)
    except Exception as exc:
        print('NATIVE_PREFLIGHT=FAIL',flush=True)
        print('STOP_REASON='+str(exc)[:500],flush=True)
        return 3
    session = root/'.autonomy'/('native_e2e_'+datetime.datetime.now().strftime('%Y%m%d_%H%M%S'))
    session.mkdir(parents=True,exist_ok=True)
    report={'status':'HOLD','full_bot_py_run':False,'native_controller_executed':False,
            'uploads':0,'publishing':False,'paid_gemini':False,'pod_lifecycle':False,
            'session':str(session), 'remaining_gates':[]}
    exit_code=3
    try:
        report['git_head']=git(root,'rev-parse','--short','HEAD')
        report['preexisting_dirty_files']=checked_dirty
        source_hashes={r:sha256(root/r) for r in REQUIRED_FILES}
        report['protected_source_hashes']=source_hashes
        print('NATIVE_PREFLIGHT=PASS branch=qwen-runpod-dev quality_commit=497e24e', flush=True)
        ffprobe=shutil.which('ffprobe') or str(root/'ffprobe.exe')
        ffmpeg=shutil.which('ffmpeg') or str(root/'ffmpeg.exe')
        if not (shutil.which('ffprobe') or Path(ffprobe).is_file()):
            raise RuntimeError('FFPROBE_NOT_FOUND')
        if not (shutil.which('ffmpeg') or Path(ffmpeg).is_file()):
            raise RuntimeError('FFMPEG_NOT_FOUND')
        selected=select_episode(root)
        report['queue_snapshot_summary']=selected
        if not selected['eligible']:
            raise RuntimeError('BLOCKED_NO_ELIGIBLE_EXISTING_EPISODE')
        episode=selected['selected_episode_id']
        print('SELECTED_EXISTING_EPISODE='+str(episode),flush=True)
        env=os.environ.copy()
        # Do not accidentally force an older local-CPU Chatterbox override.
        env.pop('SA_BOT_DEV_FROZEN_CHATTERBOX', None)
        # Defense-in-depth: deny paid AI provider hostnames within the launched Python interpreter.
        # This is not a kernel/network sandbox; no production/publishing claim relies on it.
        guard_dir = session / 'runtime_guard'
        guard_dir.mkdir(parents=True, exist_ok=True)
        (guard_dir / 'sitecustomize.py').write_text(
            'import socket\n'
            '_base_dns = socket.getaddrinfo\n'
            'def _guarded_dns(host, *args, **kwargs):\n'
            '    name = (host.decode() if isinstance(host, bytes) else str(host)).lower().rstrip(".")\n'
            '    forbidden = ("googleapis.com", "openai.com", "anthropic.com")\n'
            '    if any(name == d or name.endswith("." + d) for d in forbidden):\n'
            '        raise PermissionError("DEV_NO_PAID_AI_PROVIDER_NETWORK")\n'
            '    return _base_dns(host, *args, **kwargs)\n'
            'socket.getaddrinfo = _guarded_dns\n',
            encoding='utf-8')
        env['PYTHONPATH'] = str(guard_dir) + os.pathsep + env.get('PYTHONPATH','')
        env.update({'SA_BOT_DEV_QUALITY_UPGRADE':'1','SA_VIRAL_BOT_DISABLE_UPLOADS':'1',
                    'SA_VIRAL_BOT_NO_PUBLISH':'1','SA_VIRAL_BOT_DISABLE_PAID_GEMINI':'1',
                    'SA_VIRAL_BOT_LOCAL_PRODUCTION':'1','PYTHONDONTWRITEBYTECODE':'1'})
        # Native local-story has its own explicit no-upload policy. No queue tick or bot.py run.
        command=[sys.executable,'-B','production_controller.py','local-story','--root',str(root),
                 '--episode',str(episode),'--report',str(session/'native')]
        print('NATIVE_DEV_CONTROLLER=STARTED',flush=True)
        code,_,_=run_process(command,root,timeout=args.max_minutes*60,env=env,
                             outfile=session/'controller.stdout.log',errfile=session/'controller.stderr.log')
        report['native_controller_executed']=True
        report['controller_exit_code']=code
        receipt_file=session/'native'/'local_execution.json'
        native={}
        if receipt_file.is_file():
            native=json.loads(receipt_file.read_text(encoding='utf-8-sig'))
            report['native_status']=native.get('status')
            report['native_blocker']=native.get('blocker')
            report['native_receipt']=str(receipt_file)
            report['native_steps_count']=len(native.get('steps',[]))
            report['native_gpu_backend']=native.get('narration_backend')
            report['reported_uploads']=native.get('uploads')
            if native.get('uploads') != 0 or native.get('pod_lifecycle_actions') != 0:
                raise RuntimeError('UNAUTHORIZED_SIDE_EFFECT_REPORTED')
        if code==124: raise RuntimeError('NATIVE_PROCESS_TIMEOUT')
        if code!=0 or native.get('status') != 'LOCAL_RENDER_PAIR_QC_COMPLETE':
            raise RuntimeError('NATIVE_LOCAL_STORY_BLOCKED:'+str(native.get('blocker') or code)[:250])
        outputs=[]
        for output in native.get('outputs',[]):
            if not output.get('path'): raise RuntimeError('NATIVE_OUTPUT_PATH_MISSING')
            info=verify_media(output['path'],root,ffprobe,ffmpeg,seconds=240)
            if info['sha256'] != output.get('sha256'):
                raise RuntimeError('RENDER_HASH_MISMATCH')
            outputs.append(info)
        if len(outputs)!=2: raise RuntimeError('DOC_AND_SHORT_PAIR_MISSING')
        report['media']=outputs
        report['documentary_selection']=native.get('step4b_documentary')
        report['status']='NATIVE_RENDER_PAIR_VERIFIED_QA_HOLD'
        report['remaining_gates']=['Independent visual judge','Render-bound motion and captions',
                                   'Owner final approval','RunPod GPU TTS/FFmpeg execution not independently confirmed']
        exit_code=0
        print('NATIVE_E2E_RENDER=PASS',flush=True)
        for idx, media in enumerate(outputs):
            print('NATIVE_MEDIA_'+str(idx)+'='+media['path'],flush=True)
    except Exception as exc:
        report['status']='BLOCKED' if 'BLOCKED' in str(exc) or 'HOLD' in str(exc) or 'TIMEOUT' in str(exc) else 'FAIL'
        report['stop_reason']=str(exc)[:500]
        print('NATIVE_E2E_STATUS='+report['status'],flush=True)
        print('STOP_REASON='+str(exc)[:500],flush=True)
    finally:
        try:
            report['git_head_after']=git(root,'rev-parse','--short','HEAD')
            report['git_dirty_after']=git(root,'diff','--name-only').splitlines()
            if report.get('git_head') and report['git_head_after']!=report['git_head']:
                report['status']='FAIL';report['stop_reason']='GIT_HEAD_CHANGED_DURING_RUN';exit_code=5
            protected=report.get('protected_source_hashes') or {}
            for rel, h in protected.items():
                if sha256(root/rel)!=h:
                    report['status']='FAIL';report['stop_reason']='SOURCE_MODIFIED_DURING_RUN:'+rel;exit_code=5;break
        except Exception as exc:
            report['verification_error']=str(exc)[:200];report['status']='FAIL';exit_code=5
        report_file=session/'native_e2e_report.json'
        report_file.write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
        print('NATIVE_E2E_REPORT='+str(report_file),flush=True)
        print('NATIVE_E2E_STATUS='+report['status'],flush=True)
        print('UPLOAD_ATTEMPTED='+str(report['uploads']),flush=True)
        print('FULL_BOT_PY_RUN=NO (existing native local-story controller)',flush=True)
        print('RELEASE_APPROVAL=HOLD',flush=True)
        print('STOP_RUNPOD_IF_IDLE=YES',flush=True)
    return exit_code

if __name__=='__main__':
    raise SystemExit(main())
