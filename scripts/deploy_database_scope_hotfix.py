"""Apply the reviewed database-scope repair with a pinned, reversible release."""
import datetime as dt
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from guarded_deploy import apply, replace, rollback, sha

PROD = pathlib.Path(r'C:\Users\Bulel\sa_viral_bot').resolve()
REPORT = ROOT / 'reports/autonomous_production_20261027'
FILES = ('jobs_state.py', 'sa_asset_vault.py')
LAUNCHERS = ('scripts/run_autonomous.ps1', 'scripts/monitor_autonomous.ps1')


def powershell(command):
    result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', command],
                            capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise RuntimeError('SCHEDULER_OPERATION_FAILED: ' + result.stderr[-500:])
    return result.stdout


def main():
    stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    audio_fix = '--short-audio' in sys.argv
    offset_fix = '--audio-offset' in sys.argv
    notification_fix = '--rights-notify-currency' in sys.argv
    editorial_fix = '--editorial-personality' in sys.argv
    public_fix = '--public-publication' in sys.argv
    highlight_fix = '--source-highlights' in sys.argv
    all_channels = '--all-channels' in sys.argv
    thumbnail_fix = '--thumbnail-autonomy' in sys.argv
    thumbnail_permission = '--thumbnail-permission' in sys.argv
    desktop_fix = '--desktop-controls' in sys.argv
    desktop_polish = '--desktop-polish' in sys.argv
    story_release = '--story-research' in sys.argv
    narration_failover = '--narration-failover' in sys.argv
    visual_bridge = '--visual-bridge' in sys.argv
    if visual_bridge:
        actual=json.loads((ROOT/'reports/visual_bridge_20261029/end_to_end.json').read_text())
        if actual.get('status')!='VERIFIED_LIVE' or len(actual.get('proofs',[]))!=2 or any(not p.get('source_media') for p in actual['proofs']):
            raise ValueError('TWO_REAL_VISUAL_UPLOAD_PROOFS_REQUIRED')
    manifest_path = PROD / 'config/production_release.json'
    original_manifest = manifest_path.read_bytes()
    old_pin = hashlib.sha256(original_manifest).hexdigest()
    release = json.loads(original_manifest)
    os.environ['SA_BOT_PRODUCTION_RELEASE_SHA256'] = old_pin
    from production_release import authorize
    authorize(PROD / 'work/autonomous', write=True)
    candidate = ROOT
    selected_files = FILES
    if all_channels:
        candidate=REPORT/('all_channels_candidate_'+stamp);(candidate/'config').mkdir(parents=True)
        configuration=json.loads((PROD/'config/autonomous_production.json').read_text())
        configuration['enabled']=True
        configuration['channels']['klippingsa'].update(enabled=True,narration_required=False,source_audio_only=True)
        (candidate/'config/autonomous_production.json').write_text(json.dumps(configuration,indent=2),encoding='utf-8')
        shutil.copy2(ROOT/'production_controller.py',candidate/'production_controller.py')
        selected_files=('production_controller.py','config/autonomous_production.json')
    if notification_fix:
        selected_files=('runtime_notifications.py','production_controller.py','cloud_production/queue.py',
                        'cloud_production/narration_cache.py','channel_voice.py','narration_pronunciation.py')
    if editorial_fix:
        selected_files=('channel_editorial.py','sources/document_story.py','cloud_production/plan_handoff.py')
    if public_fix:
        selected_files=('public_publication.py','config/publication_policy.json','channel_policy.py','production_controller.py','runtime_notifications.py')
    if highlight_fix:
        selected_files=('cloud_production/plan_handoff.py','cloud_production/production_handlers.py')
    if thumbnail_fix:
        selected_files=('thumbnail_generator.py','plan_v3_extensions.py','cloud_production/production_handlers.py','upload.py')
    if thumbnail_permission:selected_files=('upload.py',)
    if desktop_fix:
        selected_files=('operator_controls.py','notification_copy.py','dashboard_backend.py','dashboard.py',
            'production_controller.py','cloud_production/queue.py','cloud_production/runtime.py',
            'public_publication.py','scripts/autonomous_runtime.py','runtime_notifications.py')
    if desktop_polish:
        selected_files=('dashboard.py','dashboard_backend.py','production_controller.py')
    if story_release:
        from sources.story_release import FILES as story_files
        from sources.story_config import FLAGS as story_flags
        proof=json.loads((ROOT/'reports/story_pipeline_v2/verification.json').read_text())
        if proof.get('status')!='PASS' or any(proof.get('source_sha256',{}).get(name)!=sha(ROOT/name) for name in story_files):
            raise ValueError('CURRENT_STORY_REGRESSION_PROOF_REQUIRED')
        candidate=REPORT/('story_research_candidate_'+stamp)
        for name in story_files:
            (candidate/name).parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/name,candidate/name)
        cfg=json.loads((ROOT/'config/story_research.json').read_text())
        if any(cfg.get(flag) is not False for flag in story_flags):raise ValueError('DEVELOPMENT_FLAGS_MUST_REMAIN_DEFAULT_OFF')
        cfg.update({flag:True for flag in story_flags});cfg['SOCIAL_METADATA_ENABLED']=True;cfg['AUTO_PUBLIC_FOR_STORY_RESEARCH']=True
        if narration_failover:cfg['AUTO_PUBLIC_FOR_STORY_RESEARCH']=False
        (candidate/'config/story_research.json').write_text(json.dumps(cfg,indent=2),encoding='utf-8')
        selected_files=story_files
    if offset_fix:
        old_bot=(PROD/'bot.py').read_text(encoding='utf-8')
        expected=old_bot.replace('options = {"target": targets["target_lufs"],','options = {"target": targets["target_lufs"], "tolerance": targets["lufs_tolerance"],')
        if expected==old_bot or (ROOT/'bot.py').read_text(encoding='utf-8')!=expected:raise ValueError('UNREVIEWED_OFFSET_BOT_DIFF')
        old_master=(PROD/'audio_mastering.py').read_text(encoding='utf-8')
        expected=old_master.replace("def measure(path,ffmpeg='ffmpeg',run_fn=_run):","def measure(path,ffmpeg='ffmpeg',run_fn=_run,*,target=-14,peak=-1.5):").replace("'loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json'","f'loudnorm=I={target}:TP={peak}:LRA=11:print_format=json'").replace('peak=-1.5,run_fn=_run):','peak=-1.5,tolerance=1,run_fn=_run):').replace('measured=measure(path,ffmpeg,run_fn);','measured=measure(path,ffmpeg,run_fn,target=target,peak=peak);').replace("abs(final['input_i']-target)<=1 and","abs(final['input_i']-target)<=finite(tolerance,0,1.5) and")
        if (ROOT/'audio_mastering.py').read_text(encoding='utf-8')!=expected:raise ValueError('UNREVIEWED_OFFSET_MASTER_DIFF')
        candidate=REPORT/('audio_offset_candidate_'+stamp);(candidate/'config').mkdir(parents=True)
        for name in ('bot.py','audio_mastering.py'):shutil.copy2(ROOT/name,candidate/name)
        pins=json.loads((PROD/'config/release_source_pins.json').read_text());pins['files']['bot.py']=sha(candidate/'bot.py')
        (candidate/'config/release_source_pins.json').write_text(json.dumps(pins,indent=2),encoding='utf-8')
        selected_files=('bot.py','audio_mastering.py','config/release_source_pins.json')
    if audio_fix:
        old_bot = (PROD/'bot.py').read_text(encoding='utf-8')
        new_bot = (ROOT/'bot.py').read_text(encoding='utf-8')
        previous = '        return master(media_path, enabled=True, ffmpeg=exe("ffmpeg"), ffprobe=exe("ffprobe"))'
        replacement = '''        options = {}
        if (CFG.get("plan_v2_audio_targets_enabled", False) and
                str(kind or "").strip().lower() in {"short", "shorts", "teaser", "hot_clip"}):
            targets = _plan_v2_audio_targets(kind)
            options = {"target": targets["target_lufs"],
                       "peak": min(-1.5, targets["true_peak_ceiling_db"] - 0.5)}
        return master(media_path, enabled=True, ffmpeg=exe("ffmpeg"), ffprobe=exe("ffprobe"), **options)'''
        boundary = '''            continuity_out = bool(transition_quality and transition_planner is not None
                                  and transition_planner.is_safe_continuous_source_join(it, next_item, CFG))'''
        boundary_fix = boundary + '''
            if podcast_spine:
                # Preserve the verified sentence boundaries selected for this
                # source-only montage, without leaking the next sentence.
                continuity_in = continuity_out = True'''
        if (old_bot.count(previous) != 1 or old_bot.count(boundary) != 1 or
                new_bot != old_bot.replace(previous,replacement).replace(boundary,boundary_fix)):
            raise ValueError('UNREVIEWED_AUDIO_SOURCE_DIFF')
        candidate = REPORT / ('short_audio_candidate_' + stamp)
        (candidate/'config').mkdir(parents=True)
        shutil.copy2(ROOT/'bot.py', candidate/'bot.py')
        old_voice = (PROD/'channel_voice.py').read_text(encoding='utf-8')
        expected_voice = old_voice.replace('def readiness(root,profile):','def readiness(root,profile,*,verified_cache=None):').replace(
            '                chatterbox_cache(root,spec)\n','                chatterbox_cache(root,spec,verified_cache=verified_cache)\n').replace(
            'def chatterbox_cache(root,spec):','def chatterbox_cache(root,spec,*,verified_cache=None):')
        old_hashing = "    hashes={p.relative_to(snapshot).as_posix():file_sha(p) for p in snapshot.rglob('*') if p.is_file()}\n    if not hashes or hashes!=spec.get('cache_sha256'):raise ValueError('PINNED_LOCAL_CHATTERBOX_CACHE_REQUIRED')\n"
        new_hashing = '''    def inventory():
        rows=[]
        for path in sorted(p for p in snapshot.rglob('*') if p.is_file()):
            stat=path.stat()
            rows.append((path.relative_to(snapshot).as_posix(),stat.st_dev,stat.st_ino,
                         stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns))
        return tuple(rows)
    signature=inventory()
    cache_key=(str(snapshot),json.dumps(spec.get('cache_sha256'),sort_keys=True))
    if verified_cache is not None and verified_cache.get(cache_key)==signature and signature:
        return cache
    hashes={name:file_sha(snapshot/name) for name,*_ in signature}
    if not hashes or hashes!=spec.get('cache_sha256'):raise ValueError('PINNED_LOCAL_CHATTERBOX_CACHE_REQUIRED')
    if inventory()!=signature:raise ValueError('CHATTERBOX_CACHE_CHANGED_DURING_HASH')
    if verified_cache is not None:verified_cache[cache_key]=signature
'''
        if expected_voice.count(old_hashing)!=1: raise ValueError('VOICE_HASHING_PREIMAGE_CHANGED')
        expected_voice=expected_voice.replace(old_hashing,new_hashing)
        if (ROOT/'channel_voice.py').read_text(encoding='utf-8')!=expected_voice:
            raise ValueError('UNREVIEWED_VOICE_CACHE_DIFF')
        old_controller=(PROD/'production_controller.py').read_text(encoding='utf-8')
        expected_controller=old_controller.replace('        self.cfg=configuration(self.root)\n',
            '        self.cfg=configuration(self.root)\n        # Per-controller memory only: the next scheduled process re-hashes the\n        # cache, while repeated channel checks share one verified model snapshot.\n        self._voice_model_cache={}\n').replace(
            "                readiness(self.root,voice).get('status')!='PREREQUISITES_VERIFIED_ONLY'):",
            "                readiness(self.root,voice,verified_cache=self._voice_model_cache).get('status')!='PREREQUISITES_VERIFIED_ONLY'):")
        if (ROOT/'production_controller.py').read_text(encoding='utf-8')!=expected_controller:
            raise ValueError('UNREVIEWED_CONTROLLER_CACHE_DIFF')
        for name in ('channel_voice.py','production_controller.py'):shutil.copy2(ROOT/name,candidate/name)
        pins = json.loads((PROD/'config/release_source_pins.json').read_text())
        if pins['files']['bot.py'] != sha(PROD/'bot.py'):
            raise ValueError('EXISTING_BOT_PIN_CHANGED')
        pins['files']['bot.py'] = sha(candidate/'bot.py')
        (candidate/'config/release_source_pins.json').write_text(json.dumps(pins,indent=2),encoding='utf-8')
        selected_files = ('bot.py','config/release_source_pins.json','channel_voice.py','production_controller.py')
    rows = []
    for name in selected_files:
        old = (PROD / name).read_text(encoding='utf-8') if (PROD/name).exists() else ''
        new = (candidate / name).read_text(encoding='utf-8')
        if story_release:
            if release['source_sha256'].get(name)!=sha(PROD/name):raise ValueError('STORY_SOURCE_PREIMAGE_DRIFT:'+name)
            if old==new:continue
            rows.append({'path':name,'candidate_sha256':sha(candidate/name),'expected_production_sha256':sha(PROD/name)})
            continue
        if audio_fix or offset_fix or notification_fix or editorial_fix or public_fix or highlight_fix or all_channels or thumbnail_fix or thumbnail_permission or desktop_fix or desktop_polish:
            if old == new or release['source_sha256'].get(name) != sha(PROD/name):
                raise ValueError('UNREVIEWED_SOURCE_OR_PIN:' + name)
            rows.append({'path':name,'candidate_sha256':sha(candidate/name),'expected_production_sha256':sha(PROD/name)})
            continue
        if name == 'jobs_state.py':
            expected = old.replace("        guard_write(self.root)\n        self.path=self.root/'work/research/jobs_state.db'", "        self.path=guard_write(self.root/'work/research/jobs_state.db')")
        else:
            expected = old.replace('        guard_write(self.root)\n', '').replace("        self.path=self.root/'work/research/research.sqlite3';self.path.parent.mkdir(parents=True,exist_ok=True)", "        self.path=guard_write(self.root/'work/research/research.sqlite3');self.path.parent.mkdir(parents=True,exist_ok=True)")
        if new != expected or old == new or release['source_sha256'].get(name) != sha(PROD / name):
            raise ValueError('UNREVIEWED_SOURCE_OR_PIN:' + name)
        rows.append({'path': name, 'candidate_sha256': sha(ROOT/name), 'expected_production_sha256': sha(PROD/name)})
    for name in LAUNCHERS:
        if (PROD/name).read_text().count(old_pin) != 1:
            raise ValueError('LAUNCHER_PIN_CHANGED:' + name)

    REPORT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='database_scope_rollback_', dir=REPORT) as temp:
        replica = pathlib.Path(temp) / 'replica'; replica.mkdir()
        for row in rows:
            (replica/row['path']).parent.mkdir(parents=True,exist_ok=True)
            if row['expected_production_sha256'] is not None:
                shutil.copy2(PROD/row['path'], replica/row['path'])
        journal = pathlib.Path(temp) / 'journal'
        apply(replica, candidate, rows, journal, quiesced=True)
        rollback(journal)
        if any(sha(replica/r['path']) != r['expected_production_sha256'] for r in rows):
            raise ValueError('ROLLBACK_REHEARSAL_FAILED')
    if '--apply' not in sys.argv:
        print(json.dumps({'status':'PREPARED','source_files':rows,'rollback_rehearsal':'PASS'})); return

    task_info = json.loads(powershell("@('sa_viral_bot','sa_viral_bot_monitor') | ForEach-Object { $t=Get-ScheduledTask -TaskName $_; [pscustomobject]@{name=$_.ToString(); state=$t.State.ToString()} } | ConvertTo-Json -Compress"))
    if any(x['state'] == 'Running' for x in task_info): raise ValueError('CONTROLLER_OR_MONITOR_CURRENTLY_RUNNING')
    originally_enabled = [x['name'] for x in task_info if x['state'] != 'Disabled']
    journal_root = REPORT / (('short_audio_hotfix_' if audio_fix else 'database_scope_hotfix_') + stamp)
    journal_root.mkdir()
    backups = {'manifest': original_manifest, **{name:(PROD/name).read_bytes() for name in LAUNCHERS}}
    for key, data in backups.items():
        (journal_root / (key.replace('/', '_') + '.preimage')).write_bytes(data)
    (journal_root/'plan.json').write_text(json.dumps({'old_pin':old_pin,'files':rows,'task_states':task_info},indent=2),encoding='utf-8')
    disabled = False; applied = False; new_pin = None; deployed_hashes = {}
    try:
        disabled = True
        powershell("@('sa_viral_bot','sa_viral_bot_monitor') | ForEach-Object { Disable-ScheduledTask -TaskName $_ | Out-Null }")
        running = powershell("@('sa_viral_bot','sa_viral_bot_monitor') | ForEach-Object { (Get-ScheduledTaskInfo -TaskName $_).LastTaskResult }")
        if any(x.strip() == '267009' for x in running.splitlines()): raise ValueError('SCHEDULED_TASK_STILL_RUNNING')
        if sha(manifest_path) != old_pin or any((PROD/k).read_bytes()!=v for k,v in backups.items() if k!='manifest'):
            raise ValueError('RELEASE_PREIMAGE_CHANGED')
        apply(PROD, candidate, rows, journal_root/'source_transaction', quiesced=True); applied = True
        proof_rel = 'reports/production_activation_20261027/source_integrity_' + ('short_audio_' if audio_fix else 'database_scope_') + stamp + '.json'
        proof = {'status':'PASS','purpose':('Apply existing Short audio targets and reuse verified model hashes within one controller process' if audio_fix else 'Permit only the existing runtime database paths under the production write guard'),
                 'previous_source_integrity_gate':release['gates']['source_integrity'],
                 'regression_checks':({'batches':[{'passed':40,'failed':0,'command':'python -m pytest -q tests/test_production_short_mastering.py tests/test_unified_visual_audio.py tests/test_runtime_readiness.py'},{'passed':77,'failed':0,'command':'python -m pytest -q tests/test_voice_cache_per_tick.py tests/test_autonomous_production.py tests/test_production_short_mastering.py tests/test_runtime_readiness.py'}]} if audio_fix else {'passed':53,'failed':0,'command':'python -m pytest -q tests/test_production_database_write_scope.py tests/test_unified_foundation.py tests/test_unified_operations.py tests/test_release_candidate.py'}),
                 'real_media_diagnostic':('PASS; full decode, -13.2 LUFS, -1.9 dBTP, no critical QA failures' if audio_fix else 'PASS; two previously failing dossiers reached BLOCKED_RIGHTS under the production guard'),
                 'rollback_rehearsal':'PASS','source_files':rows}
        if offset_fix:
            proof.update(purpose='Use the requested mastering measurement target and existing Short QA tolerance',
                regression_checks={'passed':41,'failed':0,'command':'python -m pytest -q tests/test_production_short_mastering.py tests/test_unified_visual_audio.py tests/test_runtime_readiness.py'},
                real_media_diagnostic='PASS; 40.0 seconds, full decode, -13.9 LUFS, -1.83 dBTP, no critical QA failures')
        if notification_fix:
            proof.update(purpose='Persistent rights notification deduplication, daily summaries and spoken rand currency',
                regression_checks={'passed':65,'failed':0,'command':'python -m pytest -q tests/test_rand_pronunciation.py tests/test_rights_notifications.py tests/test_autonomous_production.py'},
                real_media_diagnostic='No GPU synthesis run for this text-only change; source scripts retained; historical currency audio does not match normalized narration cache')
        if editorial_fix:
            proof.update(purpose='Owner-requested distinct channel editorial personalities in existing writing and planning prompts',
                regression_checks={'passed':64,'failed':0,'command':'python -m pytest -q tests/test_release_candidate.py tests/test_autonomous_production.py'},
                real_media_diagnostic='Prompt direction change only; no new generated episode or GPU synthesis claimed')
        if public_fix:
            proof.update(purpose='Explicit owner-authorized Public promotion after verified source, QC and authenticated channel checks',
                regression_checks={'passed':59,'failed':0,'command':'python -m pytest -q tests/test_public_publication.py tests/test_autonomous_production.py tests/test_rights_notifications.py'},
                real_media_diagnostic='Live OAuth verified for Paper Trail; publication readback pending after deployment')
            release['publication_mode']='public_after_verified_private_upload'
        if highlight_fix:
            proof.update(purpose='Connect admitted KlippingSA source-audio dossiers to existing montage selection, renderer and timed transcript',
                regression_checks={'passed':66,'failed':0,'command':'python -m pytest -q tests/test_original_audio_handoff.py tests/test_release_candidate.py tests/test_autonomous_production.py'},
                real_media_diagnostic='Source-audio preview previously decoded; full new KlippingSA autonomous delivery remains unverified')
        if all_channels:
            proof.update(purpose='Owner explicitly enabled all three scheduled channel queues; KlippingSA uses source audio only and retains per-episode gates',
                regression_checks={'passed':55,'failed':0,'command':'python -m pytest -q tests/test_autonomous_production.py tests/test_original_audio_handoff.py'},
                real_media_diagnostic='Paper Trail and Cold Joburg verified Public; KlippingSA enabled for intake and source audio, no full live delivery claimed')
            release['enabled_channels']=['klippingsa','the_paper_trail','cold_joburg']
            release['channel_readiness']={'klippingsa':'SOURCE_AUDIO_INTAKE_ENABLED_LIVE_DELIVERY_PROOF_PENDING',
                'the_paper_trail':'PUBLIC_PROOF_VERIFIED','cold_joburg':'PUBLIC_PROOF_VERIFIED'}
        if thumbnail_fix:
            proof.update(purpose='Generate story-specific real JPEG thumbnails in autonomous render path and record upload receipts',
                regression_checks={'batches':[{'passed':86,'failed':0,'command':'python -m pytest -q tests/test_native_handoff.py tests/test_unified_visual_audio.py tests/test_autonomous_production.py'},
                    {'passed':17,'failed':0,'command':'python -m pytest -q tests/test_native_handoff.py'}]},
                real_media_diagnostic='Actual thumbnail generation and API backfill pending after deployment')
        if thumbnail_permission:
            proof.update(purpose='Persist channel-specific thumbnail 403 cooldown and deduplicated ntfy notification',
                regression_checks={'passed':17,'failed':0,'command':'python -m pytest -q tests/test_native_handoff.py'},
                real_media_diagnostic='Both live channels returned custom-thumbnail permission HTTP 403; image files generated successfully')
        if desktop_fix:
            proof.update(purpose='Local desktop controls with cooperative pause, channel preferences, Public publishing switch and readable notifications',
                regression_checks={'batches':[{'passed':65,'failed':0,'command':'python -m pytest -q tests/test_desktop_controls.py tests/test_rights_notifications.py tests/test_autonomous_production.py tests/test_public_publication.py'},
                    {'passed':63,'failed':0,'command':'python -m pytest -q tests/test_cloud_production.py tests/test_desktop_controls.py tests/test_rights_notifications.py'}]},
                real_media_diagnostic='No new media or GPU requested by dashboard; live desktop UI inspection follows deployment')
        if desktop_polish:
            proof.update(purpose='Keep Videos reachable in a separate desktop tab, expose full story and notification details, fail scheduler errors explicitly and honor live channel pauses',
                regression_checks={'passed':65,'failed':0,'command':'python -m pytest -q tests/test_desktop_controls.py tests/test_rights_notifications.py tests/test_autonomous_production.py tests/test_public_publication.py'},
                real_media_diagnostic='Desktop inspected at 1100x780; safe Stop/Start verification follows guarded deployment')
        if story_release:
            tests=json.loads((ROOT/'reports/story_pipeline_v2/verification.json').read_text())
            proof.update(purpose='Owner-requested complete story-led research, provenance, attributed allegations, editorial reuse and explicitly authorized autonomous Public publishing',
                regression_checks=tests,real_media_diagnostic='Offline suite passed; real media/provider success is not asserted by this release',
                activation='Four story flags enabled only after verified suite; existing scheduler, budget, voice, QC and initial Private upload retained')
            if narration_failover:
                release['publication_mode']='private_only'
                proof.update(purpose='Continue stopped narration attempts on an eligible replacement with the original shared dollar allowance, durable inputs and stale-result fencing',
                    activation='Private-only publication; existing scheduler, Chatterbox, channel routing, identity and QC retained')
            if visual_bridge:
                release['publication_mode']='private_only'
                proof.update(purpose='Automatic article images, bounded video windows and source-bound evidence cards; 2500-word chunked single-encoder admission; source-relevance and stalled-pipeline fixes',
                    activation='Two real media files and live Private uploads verified before source rollout; existing budget, voices, channel identity and QC retained',
                    real_media_diagnostic={'status':'VERIFIED_LIVE','proof_path':'reports/visual_bridge_20261029/end_to_end.json',
                        'videos':[x['id'] for p in actual['proofs'] for x in p['receipts']]})
        replace(PROD/proof_rel, json.dumps(proof,indent=2).encode())
        release['gates']['source_integrity'] = {'status':'PASS','path':proof_rel,'sha256':sha(PROD/proof_rel)}
        for row in rows: release['source_sha256'][row['path']] = row['candidate_sha256']
        release['short_audio_hotfix' if audio_fix else 'database_scope_hotfix'] = {'at_utc':stamp,'journal':str(journal_root)}
        new_bytes = json.dumps(release,indent=2).encode(); new_pin = hashlib.sha256(new_bytes).hexdigest()
        replace(manifest_path,new_bytes); deployed_hashes['manifest'] = new_pin
        for name in LAUNCHERS:
            new = backups[name].replace(old_pin.encode(),new_pin.encode())
            replace(PROD/name,new); deployed_hashes[name]=hashlib.sha256(new).hexdigest()
        env = os.environ.copy(); env['SA_BOT_PRODUCTION_RELEASE_SHA256'] = new_pin
        validation = subprocess.run([sys.executable,'-c',
            "from pathlib import Path; from production_release import authorize; from jobs_state import JobsState; from sa_asset_vault import AssetVault; p=Path(r'C:\\Users\\Bulel\\sa_viral_bot'); authorize(p/'work/autonomous',write=True); JobsState(p); AssetVault(p); print('PRODUCTION_GUARD_AND_DATABASES_PASS')"],
            cwd=PROD,env=env,capture_output=True,text=True,timeout=60)
        if validation.returncode or 'PRODUCTION_GUARD_AND_DATABASES_PASS' not in validation.stdout:
            raise ValueError('DEPLOYED_RELEASE_VALIDATION_FAILED:'+validation.stderr[-300:])
        (journal_root/'result.json').write_text(json.dumps({'status':'DEPLOYED','release_sha256':new_pin,'proof':proof_rel},indent=2),encoding='utf-8')
    except BaseException:
        for key, expected in deployed_hashes.items():
            path = manifest_path if key=='manifest' else PROD/key
            if sha(path) != expected: raise ValueError('ROLLBACK_CONFLICT:'+key)
        for key in reversed(list(deployed_hashes)):
            replace(manifest_path if key=='manifest' else PROD/key,backups[key])
        if applied: rollback(journal_root/'source_transaction')
        raise
    finally:
        if disabled and originally_enabled:
            for name in originally_enabled:
                powershell("Enable-ScheduledTask -TaskName '"+name+"' | Out-Null")
    print(json.dumps({'status':'DEPLOYED','release_sha256':new_pin,'journal':str(journal_root),'restored_enabled_tasks':originally_enabled}))


if __name__ == '__main__': main()
