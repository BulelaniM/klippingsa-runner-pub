"""Build a credential-free development delta and its review artifacts."""
import datetime as dt
import difflib
import html
import json
import pathlib
import subprocess
import sys
import time
import zipfile
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from scripts.cloud_campaign import ROOT, REPORT, PRODUCTION, inventory
from newsroom.common import file_sha, write_json
from cloud_production.policy import config, calendar
from cloud_production.budget import evaluate


def benchmark():
    folder=REPORT/'benchmark';folder.mkdir(exist_ok=True)
    result=folder/'local_synthetic_encode.json'
    if result.exists():return
    output=folder/'local_synthetic_encode.mp4';start=time.monotonic()
    command=['ffmpeg','-y','-v','error','-f','lavfi','-i','testsrc2=size=1280x720:rate=25',
             '-f','lavfi','-i','sine=frequency=440:sample_rate=48000','-t','8','-c:v','libx264',
             '-preset','veryfast','-crf','23','-threads','2','-c:a','aac','-b:a','128k','-shortest',str(output)]
    run=subprocess.run(command,capture_output=True,timeout=180)
    elapsed=time.monotonic()-start
    if run.returncode:raise RuntimeError('SYNTHETIC_LOCAL_ENCODE_FAILED')
    decode=subprocess.run(['ffmpeg','-v','error','-xerror','-i',str(output),'-f','null','-'],capture_output=True,timeout=180)
    if decode.returncode:raise RuntimeError('SYNTHETIC_LOCAL_DECODE_FAILED')
    write_json(result,{'status':'MEASURED_LOCAL_SYNTHETIC_ONLY','duration_seconds':8,'encode_seconds':elapsed,
               'sha256':file_sha(output),'decode_exit_code':decode.returncode,'command':command[:-1]+['local_synthetic_encode.mp4'],
               'cloud_seconds':None,'transfer_seconds':None,'gpu_utilization':None,'cloud_cost_usd':0,
               'production_quality_certified':False,'cloud_render_admission':'HOLD_NO_MATCHED_CLOUD_BENCHMARK'})


def main():
    REPORT.mkdir(exist_ok=True,parents=True);benchmark()
    now=dt.datetime.now(dt.timezone.utc);cfg=config(ROOT)
    cal=calendar(cfg,now.timestamp());write_json(REPORT/'channel_calendar.json',cal)
    observed={'recorded_at_utc':'2026-10-27T00:12:38+00:00','source':'Authorized read-only Runpod console browser inspection',
        'source_urls':['https://console.runpod.io/user/billing','https://console.runpod.io/pods?id=8kr3mwd6ltpzze'],
        'account_balance_usd':'29.90','current_account_spend_hourly_usd':'0.000','auto_pay_enabled':False,
        'deposits_total_usd':'30','conservative_incurred_usd':'0.10','billing_explorer_total_usd':'0.096',
        'billing_explorer_gpu_usd':'0.095','billing_explorer_storage_usd':'0.001','billing_delay_hours':1,
        'pod_id':'8kr3mwd6ltpzze','pod_name':'sa-viral-bot-chatterbox-dev','gpu':'RTX 3090 x1','status':'STOPPED',
        'resume_button_quote_hourly_usd':'0.50','container_disk_gb':50,'location':'EU-CZ-1',
        'volume_gb':None,'storage_hourly_usd':None,'remaining_max_before_unverified_liabilities_usd':'26.90',
        'financial_admission':'HOLD_STORAGE_AND_FRESH_API_READBACK_REQUIRED','pod_mutations_performed':0,
        'tools':'Runpod MCP authenticated but not exposed in this session; browser fallback used'}
    write_json(REPORT/'runpod_readonly_observation.json',observed)
    mock={'verified':True,'balance_usd':29.90,'observed_at':now.timestamp(),'pod_hourly_usd':.5,
          'storage_hourly_usd':.001,'volume_gb':50,'billed_spend_usd':.1,'pod_id':cfg['pod_id'],
          'status':'STOPPED','auto_pay_enabled':False}
    write_json(REPORT/'cost_simulation.json',{'status':'MOCK_ONLY','warning':'Storage and runtime below are fictional test inputs, not actual account liabilities.',
               'mock_snapshot':mock,'estimated_task_seconds':300,'result':evaluate(mock,cfg,now.timestamp(),300),
               'actual_paid_actions':0,'weekly_capacity':'NOT_MEASURED','trend_to_private_seconds':None})
    rows=''.join('<tr><td>'+html.escape(r['public_release_target'])+'</td><td>'+html.escape(r['channel'])+'</td><td>'+('Optional planning hold' if r['optional_planning_hold'] else 'Owner manual public target')+'</td></tr>' for r in cal['releases'])
    (REPORT/'weekly_preview.html').write_text('''<!doctype html><html lang="en"><meta charset="utf-8"><title>Three-channel production calendar</title>
<style>body{background:#101825;color:#edf1f9;font:17px system-ui;max-width:1100px;margin:50px auto;padding:20px}h1{font-size:38px}section{background:#1c293b;border-radius:16px;padding:24px;margin:20px 0}td,th{text-align:left;padding:12px;border-bottom:1px solid #526078}strong{color:#8ae6c7}a{color:#99c9ff}</style>
<h1>Three channels. Event-driven production.</h1><p>Development preview • Africa/Johannesburg • targets depend on rights, evidence and quality</p>
<section><h2>KlippingSA</h2><p>Permitted podcast, debate and interview highlights. Aim for one worthwhile Short daily, up to three on exceptional days, plus one or two substantial long-form videos weekly when strong material exists. Trends set the timing.</p></section>
<section><h2>The Paper Trail</h2><p>Two long investigations weekly: money flows, corporations and institutions, with optional evidence-led legal explainers. Tuesday and Friday, 19:00 SAST.</p></section>
<section><h2>Cold Joburg</h2><p>Two long videos weekly: news, true crime and current affairs. Incident reconstruction is an optional format. Thursday and Sunday, 19:00 SAST.</p></section>
<section><h2>Planning week</h2><table><tr><th>SAST date/time</th><th>Channel</th><th>Meaning</th></tr>'''+rows+'''</table><p>Monday: refresh documentary dossiers. Every awake day: poll/catch up and rank safe trends. Sunday: review the next week. Wednesday noon–Thursday 06:00 is only an optional local-heavy fallback.</p></section>
<section><h2>Activation remains off</h2><p><strong>$29.90 last observed balance; $3 protected.</strong> Existing RTX 3090 Pod stopped. Actual storage liability still unverified. No cloud jobs, uploads or process shutdowns performed. Real voices and end-to-end weekly capacity are unproven.</p><p>Automatic uploads remain Private; the owner publishes Public manually. The controller cannot monitor while the PC is asleep.</p></section></html>''',encoding='utf-8')
    ledger=json.loads((REPORT/'test_ledger.json').read_text())
    baseline=json.loads((REPORT/'baseline.json').read_text())
    selected=['bot.py','bot_editorial_pro.py','config/cloud_production.json','config/cloud_worker_profiles.example.json','tests/test_cloud_production.py',
              'scripts/cloud_campaign.py','scripts/package_cloud_first.py']+[p.relative_to(ROOT).as_posix() for p in (ROOT/'cloud_production').glob('*.py')]
    changes=[];diffs=REPORT/'diffs';diffs.mkdir(exist_ok=True)
    for name in selected:
        before=baseline['development'].get(name);after=file_sha(ROOT/name)
        # The campaign helper was created to capture the baseline itself; it is
        # a new release file, not a pre-existing project source modification.
        if name=='scripts/cloud_campaign.py':
            if before!=after:raise ValueError('BASELINE_HELPER_CHANGED')
            before=None
        old=REPORT/'preimages'/str(before)
        if before and not old.is_file():raise ValueError('MISSING_PREIMAGE:'+name)
        text=''.join(difflib.unified_diff(old.read_text(encoding='utf-8-sig').splitlines(True) if before else [],
                    (ROOT/name).read_text(encoding='utf-8-sig').splitlines(True),fromfile='before/'+name,tofile='after/'+name))
        (diffs/(name.replace('/','__')+'.diff')).write_text(text,encoding='utf-8')
        changes.append({'path':name,'before_sha256':before,'after_sha256':after,'backup':'preimages/'+before if before else None})
    write_json(REPORT/'modification_ledger.json',changes)
    write_json(REPORT/'production_preconditions.json',{'deployment_authorized':False,
        'development_delta_requires_prior_plan_v3_checkout':True,
        'refresh_runtime_and_billing_before_deployment':True,
        'files':[{'path':name,'observed_production_sha256':file_sha(PRODUCTION/name) if (PRODUCTION/name).is_file() else None,
                  'development_sha256':file_sha(ROOT/name)} for name in selected]})
    requirements=[
      ('event_queues','IMPLEMENTED_AND_VERIFIED_OFFLINE','Six durable queues, fairness, deadlines and restart fences; no activated daemon.'),
      ('cadence','IMPLEMENTED_AND_VERIFIED_OFFLINE','KSA short and long; documentary targets and manual SAST release calendar.'),
      ('lifetime_budget','IMPLEMENTED_AND_VERIFIED_OFFLINE','Atomic pessimistic reservations, persisted incurred high water; provider billing delay remains external.'),
      ('transport','IMPLEMENTED_AND_VERIFIED_OFFLINE','Signed pinned model/voice protocol; synthetic WAV transfer and restart cache verified.'),
      ('gpu_backends','BLOCKED_EXTERNAL','Backend code present; actual approved models, GPU execution and voice quality are unproven.'),
      ('actual_billing','BLOCKED_EXTERNAL','Browser balance and stopped Pod read; authoritative fresh storage/volume liabilities missing.'),
      ('cloud_render_benchmark','BLOCKED_EXTERNAL','Local synthetic encode measured; no cloud comparison or GPU utilization measurements.'),
      ('real_media_private_pipeline','BLOCKED_EXTERNAL','Needs permissioned source/transcript, real voice and live destination/QA evidence.'),
      ('deployment_activation','BLOCKED_EXTERNAL','Default OFF; no production or paid activation authorized.')]
    write_json(REPORT/'requirements_matrix.json',[{'requirement':key,'status':status,'limits':limits} for key,status,limits in requirements])
    current=inventory(PRODUCTION);drift=[p for p in set(current)|set(baseline['production']) if current.get(p)!=baseline['production'].get(p)]
    write_json(REPORT/'production_preservation.json',{'agent_production_writes':0,'full_inventory_unchanged':not drift,
        'observed_changed_paths':sorted(drift),'bot_sha256':file_sha(PRODUCTION/'bot.py')})
    skips='\n'.join('- `'+s['suite']+' :: '+c['name']+'`: '+c.get('reason','') for s in ledger['latest'] for c in s['cases'] if c['status']=='skipped') or 'None.'
    report=f'''# Cloud-first guarded development release — 2026-10-27

Development implementation is installed and OFF. External production proof remains **BLOCKED_EXTERNAL**.

## Implemented and exercised

Six SQLite queues, input/proof hashes, durable dependency invalidation, restart fences, one GPU lease, compatible batching, trend freshness and fair service, long-form target priority, awake-host catch-up, cumulative Decimal accounting and atomic reservations. Default-off CLI hooks are small additions to both existing bot entry points. Existing research intake and editorial producers, concurrent render/QA and Private upload functions are called through adapters. No existing provider quotas or five-tier behavior were replaced.

The transport signs requests and receipts, restricts TLS to the existing Pod proxy, screens secret files/values, validates input/output hashes and WAV metadata, caches results and holds unknown remote states. The isolated worker only runs approved pinned local processors/models. Optional CUDA backends exist for Chatterbox, ONNX segmentation, Whisper word timing and benchmark-gated NVENC. **These GPU backends have not run on the real Pod.** Whisper transcript reconciliation is not forced alignment.

The new research adapter consumes intake from existing providers; it does not activate a second poller. Trending admission is durable, but selecting permissioned creative edits still uses the existing producers. Scheduling targets do not manufacture episodes or certify evidence.

## Verification

Latest campaign totals: **{ledger['totals']}**, {len(ledger['latest'])} suites. Exact attempts, exit codes, skips and logs: `test_ledger.json` and `logs/`. Syntax: {ledger.get('syntax')}. Production inventory unchanged at verification: {ledger.get('production_unchanged')}. See current `production_preservation.json` for later observed drift.

Skipped cases:
{skips}

`tests/test_cloud_production.py` exercises billing failures, the $27 lifetime cap/$3 floor, stopped storage, running accrual, concurrent claims, fairness, both KSA lengths, missing voices, channel identity mismatch, expired trends, stale inputs, restart uncertainty, cancellation, host sleep, TLS and secret rejection, and signed synthetic narration transfer/cache. Synthetic narration is a generated silence WAV, not a voice-quality claim.

The short CPU FFmpeg encode in `benchmark/` is measured on this PC and fully decoded. Cloud speed, GPU utilization, transfer time, real narration quality, weekly capacity and discovery-to-Private-ready latency are **NOT_MEASURED**. Prior native media proofs remain in `reports/plan_v3_release_candidate_20261026/synthetic_proofs/`; they are not new live cloud proofs.

## Read-only account and financial admission

Observed 2026-10-27 00:12:38 UTC: balance **$29.90**, current account spend $0.000/hr, auto-pay disabled. Existing Pod **8kr3mwd6ltpzze** is stopped, RTX3090 x1, 50GB container disk; resume button quote $0.50/hr. Billing explorer reports $0.096 ($0.095 GPU/$0.001 storage) and warns of an hour delay. Conservative deposit debit is $0.10, leaving at most **$26.90** under the lifetime $27 cap before unverified future liabilities. Volume size and standing storage rate are unknown, so admission remains HOLD. Browser readings are informational; refresh authoritative billing before each paid admission. The software cannot guarantee provider shutdown or instant billing.

`cost_simulation.json` uses explicitly fictional storage/runtime inputs. It is not an allocation of live GPU hours or a weekly throughput promise. Nothing was deployed, started, purchased, uploaded or stopped in this campaign.

## Operational boundaries and blockers

- Approved pinned model files, per-channel authorized reference voices, package versions and voice-quality/pronunciation evidence are absent.
- Actual volume/storage readback and a fresh reliable billing feed are absent. The queue therefore cannot admit paid work safely.
- A matched cloud/local benchmark is absent; cloud rendering remains held.
- Permissioned real sources/transcripts, full real-voice long-form QA, current OAuth channel identity evidence and bounded launch authorization remain required.
- No task scheduler/daemon was activated. Invoke ticks only from an independently approved awake-host trigger. The old weekly supervisor remains disabled and is not a global cloud gate.
- GPU lifecycle calls intentionally remain outside the worker/controller. Stop decisions require transferred hash-verified outputs and independent provider readback; termination is separately authorized. MuMu/ESB are untouched.

## Review and rollback

Read `ACTIVATION_AND_ROLLBACK.md`, `modification_ledger.json`, diffs and preimages. This archive is a development delta, not a production overlay. Refresh production runtime-state drift and Pod billing at deployment. New cloud flags are OFF, existing normal bot commands retain their behavior. No launch or production port is authorized by this package.
'''
    (REPORT/'FINAL_CLOUD_FIRST_REPORT.md').write_text(report,encoding='utf-8')
    (REPORT/'ACTIVATION_AND_ROLLBACK.md').write_text('''# Review, activation and rollback

Safe development inspection: `python bot.py cloud-production status`, `calendar`, or `budget`. No task runs while enabled=false. Enqueue and observe take a root-scoped --file JSON; an observation is not a live billing integration. Tick is one awake-host pass, with no installed background trigger.

Before paid activation, obtain fresh reliable balance/Pod/storage/volume evidence; retain $3 and the cumulative $27 cap. Verify the existing Pod identity. Pin every model/cache/processor/reference file and package version with approval/licensing evidence. Voice profile SHA is the canonical digest of its approved reference record. No download installer is included. Transfer only reviewed worker source/model artifacts; never transfer config.json, provider keys or OAuth files.

Prepare a bounded owner activation record with owner_approved, pod_id, approved_at/expires_at, max_session_usd <= configured ceiling, protected_floor_usd >=3, operations=[existing_pod_jobs], storage_preservation_verified=true; hash-pin that record in activation_record. Enabling flags is a separate owner-controlled action. Use SA_BOT_CLOUD_WORKER_URL for the existing Pod TLS proxy and a new purpose-only SA_BOT_CLOUD_WORKER_TOKEN. These do not authorize Pod lifecycle actions. Start serving only after approval, using `python -m cloud_production.worker --help` to review parameters. Keep cloud rendering OFF until a matched live benchmark passes all quality gates.

Run a small permissioned cohort, measure real voice/media quality and all-in costs, verify Private OAuth destination and receipts, transfer/hash-check outputs, independently verify Pod stopped. Expand only from measured results. No automatic public publication.

Rollback: disable new flags and remove the external tick trigger first. Reconcile remote intent and preserve all untransferred data and SQLite state; never clear a spend ledger to reset the lifetime cap. Verify each current source hash equals modification_ledger.after_sha256. Restore only the two modified bot entry points from their SHA-named preimages after confirming their hashes; archive newly added cloud files separately. Do not overwrite unrelated production/runtime changes. This procedure does not stop/terminate a Pod or touch Windows apps. Production deployment and rollback there require separate authorization and refreshed backups.
''',encoding='utf-8')
    # A minimal source-only worker handoff avoids copying the controller's
    # configuration, account files or source-media archive to the Pod.
    legacy='work/experiments/plan_v3_editing_director/channel_director_v2_prevoice_phase5/chatterbox_worker.py'
    worker_sources=[p for p in selected if p.startswith('cloud_production/')]+[
        'newsroom/__init__.py','newsroom/common.py',legacy,'config/cloud_worker_profiles.example.json']
    from cloud_production.offload import secret_values
    secrets=secret_values(ROOT)
    with zipfile.ZipFile(REPORT/'worker_source_only.zip','w',zipfile.ZIP_DEFLATED) as z:
        for name in worker_sources:
            if any(s in (ROOT/name).read_bytes() for s in secrets):raise ValueError('WORKER_SOURCE_SECRET_REFUSED')
            z.write(ROOT/name,name)
        z.writestr('WORKER_SOURCE_MANIFEST.json',json.dumps({p:file_sha(ROOT/p) for p in worker_sources},indent=2))
    files=[ROOT/p for p in selected]
    files += [p for p in REPORT.rglob('*') if p.is_file() and p.suffix not in {'.db','.lock'} and p.name!='SHA256_MANIFEST.json']
    for p in files:
        if any(s in p.read_bytes() for s in secrets):raise ValueError('SECRET_SCAN_REFUSED_PACKAGE:'+p.name)
    manifest={p.relative_to(ROOT).as_posix():file_sha(p) for p in files}
    write_json(REPORT/'SHA256_MANIFEST.json',manifest);files.append(REPORT/'SHA256_MANIFEST.json')
    archive=ROOT/'SA_VIRAL_BOT_CLOUD_FIRST_DEV_20261027.zip'
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
        for p in files:z.write(p,p.relative_to(ROOT).as_posix())
    with zipfile.ZipFile(archive) as z:
        if z.testzip():raise ValueError('ARCHIVE_CRC_FAILED')
    print(json.dumps({'archive':str(archive),'sha256':file_sha(archive),'files':len(files),'totals':ledger['totals']}))


if __name__=='__main__':main()
