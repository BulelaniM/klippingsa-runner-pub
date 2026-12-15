#!/usr/bin/env python3
"""Guarded foreground DEV quality-run monitor for the existing original bot.

This calls the original production_controller.local-story path through the
previously verified native runner. No bot.py run/watch, uploads, publishing,
production root, RunPod lifecycle, or paid model calls. Fail closed.
"""
from __future__ import annotations
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import traceback

EXPECTED_DEV = r'C:\Users\Bulel\sa_viral_bot_dev_planv2_gate_20261014_172223'
BRANCH = 'qwen-runpod-dev'
BASE_COMMIT = 'c550561'
ALLOWED_DIRTY = {'sources/native_local_production.py'}
SAFETY_ENV = {
    'SA_BOT_DEV_QUALITY_UPGRADE': '1',
    'SA_VIRAL_BOT_DISABLE_UPLOADS': '1',
    'SA_VIRAL_BOT_NO_PUBLISH': '1',
    'SA_VIRAL_BOT_DISABLE_PAID_GEMINI': '1',
    'SA_VIRAL_BOT_LOCAL_PRODUCTION': '1',
    'PYTHONDONTWRITEBYTECODE': '1',
}
SECRET = re.compile(r'(?i)(AIza[0-9a-z_-]{20,}|sk-[a-z0-9_-]{20,}|Bearer\s+\S+|gh[pousr]_[a-z0-9_]{20,})')


def clean(text, maximum=400):
    return SECRET.sub('[REDACTED]', str(text)).replace('\r', ' ').replace('\n', ' ')[:maximum]


def git(root, *args):
    p = subprocess.run(['git', '-C', str(root), *args], capture_output=True,
                       text=True, timeout=20, errors='replace')
    if p.returncode:
        raise RuntimeError('GIT_CHECK_FAILED:' + ' '.join(args))
    return p.stdout.strip()


def validate(root):
    root = Path(root).resolve()
    expected = Path(EXPECTED_DEV).resolve()
    if os.name != 'nt' or os.path.normcase(str(root)) != os.path.normcase(str(expected)):
        raise RuntimeError('EXACT_WINDOWS_DEV_ROOT_REQUIRED')
    if root.is_symlink() or not (root / 'bot.py').is_file() or not (root / 'documentary_quality.py').is_file():
        raise RuntimeError('DEV_PROJECT_SOURCE_MISSING')
    if Path(git(root, 'rev-parse', '--show-toplevel')).resolve() != root:
        raise RuntimeError('WRONG_GIT_ROOT')
    if git(root, 'branch', '--show-current') != BRANCH:
        raise RuntimeError('WRONG_BRANCH')
    git(root, 'merge-base', '--is-ancestor', BASE_COMMIT, 'HEAD')
    dirty = set(git(root, 'diff', '--name-only').splitlines()) - {''}
    staged = git(root, 'diff', '--cached', '--name-only').splitlines()
    if staged or (dirty - ALLOWED_DIRTY):
        raise RuntimeError('UNEXPECTED_SOURCE_CHANGES:' + clean(','.join(sorted(dirty - ALLOWED_DIRTY))))
    for rel in ('tools/dev_e2e_native_runner.py','tools/dev_media_evidence.py'):
        if not (root / rel).is_file():
            raise RuntimeError('INTEGRATION_COMPONENT_MISSING:' + rel)
    return root, sorted(dirty)


def hash_file(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for chunk in iter(lambda:f.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()


def read_json(path):
    path = Path(path)
    if not path.is_file() or path.is_symlink() or path.stat().st_size > 8_000_000:
        raise RuntimeError('REPORT_MISSING_OR_TOO_LARGE')
    doc = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(doc, dict):
        raise RuntimeError('REPORT_SCHEMA_INVALID')
    return doc


def report_path_from_stdout(log, root):
    lines = Path(log).read_text(encoding='utf-8', errors='replace').splitlines()
    paths = [line.partition('=')[2].strip() for line in lines if line.startswith('NATIVE_E2E_REPORT=')]
    if not paths:
        raise RuntimeError('NATIVE_E2E_REPORT_NOT_EMITTED')
    report = Path(paths[-1]).resolve()
    if not report.is_relative_to(root / '.autonomy'):
        raise RuntimeError('UNTRUSTED_NATIVE_REPORT_LOCATION')
    return report


def copy_verified(source, dest, root, expected_hash):
    source, dest = Path(source).resolve(), Path(dest).resolve()
    if not source.is_relative_to(root) or not source.is_file() or source.is_symlink():
        raise RuntimeError('MEDIA_NOT_IN_DEV')
    actual = hash_file(source)
    if actual != expected_hash:
        raise RuntimeError('NATIVE_MEDIA_HASH_CHANGED')
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, dest)
    if hash_file(dest) != expected_hash:
        raise RuntimeError('EXPORT_HASH_MISMATCH')
    return str(dest)


def stop_process_tree(proc):
    if proc.poll() is not None:
        return
    if os.name == 'nt':
        subprocess.run(['taskkill','/PID',str(proc.pid),'/T','/F'], capture_output=True, timeout=25)
    else:
        proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


def previous_review_hashes(root):
    """Read the most recent valid previous DEV review; never touch production."""
    root = Path(root)
    for folder in sorted((root / '.autonomy').glob('dev_mainbot_e2e_*'), reverse=True)[:12]:
        prior = folder / 'final_report.json'
        if not prior.is_file():
            continue
        try:
            payload = read_json(prior)
            hashes = {v['kind']: v['sha256'] for v in payload.get('videos', [])
                      if v.get('kind') in {'DOCUMENTARY', 'SHORT'} and v.get('sha256')}
            if hashes:
                return hashes, str(prior)
        except (ValueError, KeyError, RuntimeError, OSError):
            continue
    return {}, None


def run(root, max_minutes=20, heartbeat_seconds=15, allow_kokoro=False):
    root, original_dirty = validate(root)
    started = dt.datetime.now().strftime('%Y%m%d_%H%M%S')
    session = root / '.autonomy' / ('dev_mainbot_e2e_' + started)
    session.mkdir(parents=True, exist_ok=False)
    dest = Path.home() / 'Downloads' / ('SA_VIRAL_BOT_DEV_REVIEW_' + started)
    dest.mkdir(parents=True, exist_ok=False)
    head = git(root, 'rev-parse', 'HEAD')
    old_hashes, old_report = previous_review_hashes(root)
    before = {k: hash_file(root / k) for k in ('bot.py','documentary_quality.py','edit_compiler.py',
              'production_controller.py','sources/native_local_production.py')}
    record = {'status':'HOLD', 'started':started, 'git_head':head, 'original_dirty':original_dirty,
              'full_bot_py_run': False, 'entrypoint':'bot.py dev-e2e -> original production_controller.py local-story',
              'uploads':0, 'publishing':False, 'paid_gemini':False, 'runpod_managed':False,
              'release_approval':False, 'review_folder':str(dest)}
    event_log = session/'monitor.jsonl'
    def event(label, **details):
        payload={'time':dt.datetime.now(dt.timezone.utc).isoformat(), 'event':label, **details}
        with event_log.open('a', encoding='utf-8') as f:
            f.write(json.dumps(payload, ensure_ascii=False) + '\n')
        print('BOT_DEV_'+label+'=' + clean(details.get('status') or details.get('reason') or 'OK'), flush=True)
    native = root / 'tools/dev_e2e_native_runner.py'
    env = os.environ.copy()
    env.update(SAFETY_ENV)
    stdout = session/'native.stdout.log'
    stderr = session/'native.stderr.log'
    exit_status = 3
    proc = None
    try:
        event('START', status='DEV_ONLY_SAFE_REVIEW')
        cmd = [sys.executable,'-B',str(native),'--dev-root',str(root),'--max-minutes',str(max_minutes)]
        with stdout.open('w', encoding='utf-8') as out, stderr.open('w', encoding='utf-8') as err:
            proc = subprocess.Popen(cmd, cwd=str(root), env=env, stdout=out, stderr=err)
            begin = time.monotonic()
            while proc.poll() is None:
                if time.monotonic() - begin > max_minutes*60 + 45:
                    event('TIMEOUT', reason='RUN_DEADLINE_EXCEEDED')
                    stop_process_tree(proc)
                    raise RuntimeError('NATIVE_RUN_TIMEOUT')
                time.sleep(heartbeat_seconds)
                if proc.poll() is None:
                    last = ''
                    try:
                        lines = stdout.read_text(encoding='utf-8', errors='replace').splitlines()
                        if lines: last = clean(lines[-1], 150)
                    except OSError:
                        pass
                    event('HEARTBEAT', status=f'elapsed_sec={round(time.monotonic()-begin)} last={last}')
            rc = proc.wait()
        record['native_exit'] = rc
        event('NATIVE_PROCESS_EXIT', status=str(rc))
        native_report_path = report_path_from_stdout(stdout,root)
        native_report = read_json(native_report_path)
        record['native_report'] = str(native_report_path)
        record['native_status'] = native_report.get('status')
        record['narration_backend'] = native_report.get('native_gpu_backend')
        if rc or native_report.get('status') != 'NATIVE_RENDER_PAIR_VERIFIED_QA_HOLD':
            record['stop_reason'] = clean(native_report.get('stop_reason', 'NATIVE_RENDER_NOT_VERIFIED'))
            raise RuntimeError('NATIVE_RENDER_HOLD:' + record['stop_reason'])
        videos = native_report.get('media') or []
        if len(videos) != 2:
            raise RuntimeError('RENDER_PAIR_COUNT_NOT_TWO')
        from dev_media_evidence import audit_video
        inspected = []
        for entry in videos:
            path = Path(entry['path'])
            if '_companion_short.mp4' in path.name.lower():
                kind = 'SHORT'
            elif '_source_story.mp4' in path.name.lower():
                kind = 'DOCUMENTARY'
            else:
                raise RuntimeError('UNKNOWN_NATIVE_OUTPUT_TYPE')
            if any(x['kind'] == kind for x in inspected):
                raise RuntimeError('DUPLICATE_NATIVE_OUTPUT_KIND')
            output_file = dest / (kind + '_DEV_REVIEW.mp4')
            exported = copy_verified(path, output_file, root, entry['sha256'])
            event('EXPORTED_' + kind, status=exported)
            item = {'kind':kind,'exported':exported,'sha256':entry['sha256'],
                    'native_duration':entry.get('duration_seconds'),
                    'byte_identical_to_prior_review': (
                        old_hashes.get(kind) == entry['sha256'] if old_hashes.get(kind) else None)}
            try:
                audit = audit_video(output_file, dest / ('QA_' + kind))
                item['audit'] = audit
                print('BOT_DEV_QA_'+kind+'_OBJECTIVE_FAULTS='+str(len(audit['faults'])),flush=True)
                print('BOT_DEV_QA_'+kind+'_REVIEW_FLAGS='+str(len(audit.get('review_flags',[]))),flush=True)
                print('BOT_DEV_QA_'+kind+'_UNVERIFIED='+str(len(audit.get('unverified',[]))),flush=True)
            except Exception as exc:
                item['audit_error'] = clean(exc,250)
                event('QA_CHECK_FAILED', reason=kind+':'+clean(exc,120))
            inspected.append(item)
        record['videos'] = inspected
        record['previous_review_report'] = old_report
        record['byte_identical_to_prior_review'] = (
            all(x['byte_identical_to_prior_review'] is True for x in inspected)
            if old_hashes and inspected else None)
        # Equal hashes prove byte equality, not whether the renderer executed.
        record['new_visual_content_proven'] = (False if record['byte_identical_to_prior_review'] else None)
        backend = native_report.get('native_gpu_backend') or {}
        voice = str(backend.get('voice','')) if isinstance(backend, dict) else ''
        execution = str(backend.get('execution','')) if isinstance(backend, dict) else ''
        approved_chatterbox = ('chatterbox' in voice.lower() and 'gpu' in execution.lower())
        record['approved_runpod_chatterbox_verified'] = approved_chatterbox
        record['ffmpeg_gpu_render_verified'] = False  # local decode does not prove remote encoding
        record['status'] = 'RENDER_PAIR_SAVED_QA_HOLD'
        record['stop_reason'] = ('CHATTERBOX_NOT_PROVEN_FALLBACK='+voice if not approved_chatterbox
                                 else 'INDEPENDENT_QA_AND_OWNER_APPROVAL_REQUIRED')
        if allow_kokoro and not approved_chatterbox:
            record['fallback_explicitly_permitted_for_review_only'] = True
        event('COMPLETED', status=record['status'])
        exit_status = 0
    except KeyboardInterrupt:
        if proc: stop_process_tree(proc)
        record.update(status='STOPPED_BY_USER', stop_reason='KEYBOARD_INTERRUPT')
        event('STOPPED', reason='KEYBOARD_INTERRUPT')
        exit_status = 130
    except Exception as exc:
        if proc: stop_process_tree(proc)
        record.update(status='BLOCKED',stop_reason=clean(exc,400))
        event('ERROR',reason=clean(exc,230))
        exit_status = 3
    finally:
        try:
            unchanged = (git(root,'rev-parse','HEAD') == head and
                         all(hash_file(root/k)==h for k,h in before.items()) and
                         set(git(root,'diff','--name-only').splitlines())-{''} == set(original_dirty))
            record['git_and_original_source_preserved'] = unchanged
            if not unchanged:
                record.update(status='FAIL_SOURCE_DRIFT',stop_reason='GIT_OR_SOURCE_CHANGED_DURING_RUN')
                exit_status = 5
        except Exception as exc:
            record['post_run_git_error'] = clean(exc)
            record['status'] = 'FAIL_POST_RUN_VERIFY'
            exit_status = 5
        for log_name in ('native.stdout.log','native.stderr.log'):
            logpath=session/log_name
            if logpath.is_file():
                try:
                    tails=logpath.read_text(encoding='utf-8',errors='replace').splitlines()[-15:]
                    record[log_name.replace('.','_')+'_tail']=[clean(x,200) for x in tails]
                except OSError:
                    pass
        report = session/'final_report.json'
        report.write_text(json.dumps(record,indent=2,ensure_ascii=False),encoding='utf-8')
        (dest/'final_report.json').write_text(report.read_text(encoding='utf-8'), encoding='utf-8')
        print('BOT_DEV_REPORT='+str(report),flush=True)
        print('BOT_DEV_REVIEW_FOLDER='+str(dest),flush=True)
        print('BOT_DEV_STATUS='+record['status'],flush=True)
        print('BOT_DEV_UPLOAD_ATTEMPTED=0',flush=True)
        print('BOT_DEV_RELEASE=HOLD',flush=True)
        print('BOT_DEV_STOP_RUNPOD_IF_IDLE=YES',flush=True)
    return exit_status


def main(argv=None):
    p=argparse.ArgumentParser(description='One guarded DEV main bot review job, no uploads')
    p.add_argument('--dev-root',required=True)
    p.add_argument('--max-minutes',type=int,default=20)
    p.add_argument('--heartbeat-seconds',type=int,default=15)
    p.add_argument('--allow-kokoro-review',action='store_true')
    ns=p.parse_args(argv)
    if not 1 <= ns.max_minutes <= 30 or not 5 <= ns.heartbeat_seconds <= 120:
        p.error('LIMITS_OUT_OF_RANGE')
    return run(ns.dev_root,ns.max_minutes,ns.heartbeat_seconds,ns.allow_kokoro_review)

if __name__ == '__main__':
    raise SystemExit(main())
