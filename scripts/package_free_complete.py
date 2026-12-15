"""Build a review-only development delta and an evidence-backed release report."""
from __future__ import annotations
import datetime
import difflib
import hashlib
import html
import json
import os
import pathlib
import re
import sys
import zipfile
from campaign_safeguards import ROOT,REPORT,PRODUCTION,inventory,sha,save_json
from verify_free_complete import suites,syntax_check

ROWS = [
 ('A.free_research','VERIFIED_OFFLINE','sources/core.py; sources/adapters.py','tests/test_free_adapters.py','Zero paid/X/Gemini dossier requests; free entitlement required for future API client.'),
 ('A.legacy_account_billing','BLOCKED','gemini_request_scheduler.py','test_channel_resource_safety.py','Actual legacy account billing/free entitlement unverified; no live calls authorized.'),
 ('B.baseline_and_legacy','VERIFIED_OFFLINE','scripts/campaign_safeguards.py; bot.py','tests/test_free_research.py','Actual checkout AST, hashes/backups; frozen three legacy search signatures and bodies.'),
 ('C.aggregator_adapters','VERIFIED_OFFLINE','sources/core.py; sources/adapters.py; config/search.json','tests/test_free_research.py','RSS/Atom/GDELT/trend parsers; deadlines, killable workers, retries, circuit, cache, pacing.'),
 ('C.current_feed_permissions','BLOCKED','config/search.json','offline fixtures only','No live validity, robots or platform permission check; configure/discover feeds before enabling.'),
 ('C.social_intake','VERIFIED_OFFLINE','sources/adapters.py; sources/core.py','tests/test_free_adapters.py','Public URL intake; optional metadata download=False; social leads unverified; Instagram/X disabled.'),
 ('D.scan_heat_covered','VERIFIED_OFFLINE','sources/core.py; sources/integration.py; bot.py','tests/test_research_upload_integration.py','Idempotent topics, bounded heat, families, captured-evidence/private-receipt coverage and resume.'),
 ('D.shared_youtube_quota','VERIFIED_OFFLINE','channel_policy.py; upload.py; sources/adapters.py','test_channel_resource_safety.py','Shared project ledger, 30/day search cap, mostPopular/playlist cache, identity/insert/thumbnail reservations.'),
 ('E.dossiers_public_http','VERIFIED_OFFLINE','sources/dossier.py; sources/http_safe.py','tests/test_research_dossier_assets.py','Degraded sourced dossiers; strict claims, quotes, contradiction/risk/denials; SSRF/robots/cache/purge.'),
 ('E.live_grounded_dossier','BLOCKED','sources/dossier.py','zero model requests','No free/account proof; deterministic output remains degraded and documentary-ineligible.'),
 ('F.beat_assets','VERIFIED_OFFLINE','sources/assets.py; edit_compiler.py','tests/test_research_dossier_assets.py','Identity/context/license checks, immutable manifests, originals/crops/simple-alpha/source cards and actual consumer handoff.'),
 ('F.real_source_rights','BLOCKED','assets/overlays/<topic_id>/','synthetic examples only','No real subject, licensed-asset or source capture approved by this campaign.'),
 ('F.optional_ddg_screenshots','NOT_STARTED','optional provider disabled','none','No DDG scraping/screenshots/video captures; terms and source rights require review.'),
 ('G.five_tier_dispatch','VERIFIED_OFFLINE','bot.py; bot_editorial_pro.py; edit_compiler.py','test_plan_v3_editorial_integration.py','Preserved five tier IDs and concurrency; compatibility adapter bug fixed; native producer dispatch and timings tested.'),
 ('G.additional_recipe_acceptance','NOT_STARTED','existing editorial formats retained','existing tier tests only','Podcast Receipts 65% spine/0.8 transcript, full coming-soon montage certification and Feature Story Bible delivery are not certified or newly delivered.'),
 ('G.real_video_editorial_qa','BLOCKED','existing renderer and QA gates','synthetic FFmpeg suites','No real source video/TTS/long documentary rendered or reviewed; existing decode/audio gates retained.'),
 ('H.scheduler_and_prebuild','VERIFIED_OFFLINE','gemini_request_scheduler.py; worker_core.py; autonomous_plan_bridge.py','test_gemini_request_scheduler.py; test_plan_v3_editorial_integration.py','Zero budget before queue, all5xx/network handling; strict850/8/3/source refs/title and installed worker path.'),
 ('H.account_specific_routes','BLOCKED','existing local route order retained','offline fake transports','No live routes/grounding verified; 503/504 do not establish quota exhaustion.'),
 ('I.channel_private_routing','VERIFIED_OFFLINE','channel_policy.py; upload.py; bot.py','test_channel_resource_safety.py','Exact intended/authenticated identity; Private-only; pending channel refusal; explicit shared project metadata.'),
 ('I.channel_connection','BLOCKED','owner IDs recorded','mock identities only','Paper Trail owner-provided active; actual OAuth identity unverified; Cold Joburg pending connection/approval.'),
 ('J.resource_policy_durable_state','VERIFIED_OFFLINE','weekly_supervisor.py; weekly_supervisor_core.py; resource_guard.py','weekly supervisor tests; test_channel_resource_safety.py','Exact ownership/PID/instance, idle/save state, closure proof, truthful notices, cutoff/timezone; no force/relaunch.'),
 ('J.windows_collector_activation','BLOCKED','resource_guard.collect_resource_evidence','mock evidence only','Verified Windows unsaved-window/ownership collector absent; real stop defers; config disabled and task not activated.'),
 ('K.cli_and_doctor','VERIFIED_OFFLINE','bot.py; sources/cli.py; upload.token_status','tests/test_free_adapters.py','Explicit search/scan/dossier/add-url; default doctor local with no refresh/update/TTS/provider calls.'),
 ('L.batch_regression','VERIFIED_OFFLINE','scripts/verify_free_complete.py; scripts/offline_guard','test_ledger.json','Sequential allowlist with network/process guards; exact counts and all failed attempts retained.'),
 ('M.production_deployment','BLOCKED','DEPLOYMENT_PROPOSAL.md; deployment_preflight.json','production source/config/doc hashes','Review-only delta package; production bases differ and must be ported/reviewed after separate explicit approval.'),
]

def secret_values():
    values=set()
    def walk(node,key=''):
        if isinstance(node,dict):
            for k,v in node.items(): walk(v,str(k))
        elif isinstance(node,list):
            for value in node: walk(value,key)
        elif isinstance(node,str) and len(node)>=12 and re.search(r'key|token|secret|password',key,re.I):
            values.add(node)
    for key,value in os.environ.items(): walk(value,key)
    for name in ('config.json','token.json','client_secret.json'):
        path=ROOT/name
        if path.exists():
            try: walk(json.loads(path.read_text(encoding='utf-8-sig')))
            except (ValueError,OSError): pass
    return values

def main():
    baseline=json.loads((REPORT/'baseline.json').read_text())
    ledger=json.loads((REPORT/'test_ledger.json').read_text())
    verified={x['suite'] for x in ledger['latest']}
    missing=set(suites())-verified
    if missing or ledger['failed_suites']:
        raise SystemExit('Finish allowlisted suites before packaging: '+str(sorted(missing|set(ledger['failed_suites']))))
    syntax=syntax_check()
    if syntax['errors']:
        raise SystemExit('AST errors must be resolved before packaging')
    prod=inventory(PRODUCTION)
    if prod!=baseline['production']:
        raise SystemExit('Protected production hash mismatch; inspect without writing production')
    current=inventory(ROOT)
    before=baseline['development']
    changes=[]
    source=[]
    excluded={'config.json','state.json','config.json.pre-transition-test-20261013-073855','config.json.pre-transition-test-20261013-081853'}
    for relative,digest in current.items():
        if before.get(relative)==digest and relative!='scripts/campaign_safeguards.py':
            continue
        row={'path':relative,'before_sha256':before.get(relative),'after_sha256':digest,
             'change':'modified' if relative in before else 'new',
             'backup':str((REPORT/'backups'/relative).relative_to(ROOT)).replace('\\','/') if relative in before and (REPORT/'backups'/relative).exists() else None,
             'production_expected_sha256':prod.get(relative)}
        changes.append(row)
        p=pathlib.PurePosixPath(relative)
        if relative in excluded or any(x in {'logs','out','raw','transcript','runs','cache','research'} for x in p.parts[:-1]):
            continue
        if p.suffix in {'.py','.md','.json','.txt','.ps1'}:
            source.append(relative)
    values=secret_values()
    for relative in source:
        content=(ROOT/relative).read_text(encoding='utf-8-sig')
        if any(value in content for value in values):
            raise SystemExit('Secret value detected in package candidate: '+relative+'; preserve source and inspect privately')
        if re.search(r'AIza[0-9A-Za-z_-]{30,}',content):
            raise SystemExit('Potential API value detected; package candidate requires private review: '+relative)
    diffs=REPORT/'diffs';diffs.mkdir(exist_ok=True)
    for relative in source:
        old=REPORT/'backups'/relative
        if relative in before and not old.exists() and relative!='scripts/campaign_safeguards.py':
            raise SystemExit('Missing before-edit backup for modified source: '+relative)
        original=old.read_text(encoding='utf-8-sig').splitlines(keepends=True) if relative in before and old.exists() else []
        updated=(ROOT/relative).read_text(encoding='utf-8-sig').splitlines(keepends=True)
        patch=''.join(difflib.unified_diff(original,updated,fromfile='before/'+relative,tofile='after/'+relative))
        if any(value in patch for value in values):
            raise SystemExit('Secret value in source diff; package withheld: '+relative)
        target=diffs/(relative.replace('/','__')+'.diff')
        target.write_text(patch,encoding='utf-8')
    save_json(REPORT/'modification_ledger.json',changes)
    save_json(REPORT/'after_hashes.json',current)
    save_json(REPORT/'production_after.json',prod)
    save_json(REPORT/'deployment_preflight.json',{'status':'REVIEW_ONLY_NOT_DEPLOYED',
        'production_root':str(PRODUCTION),'production_bot_sha256':prod.get('bot.py'),
        'production_observed_files':len(prod),'files':[{k:r[k] for k in ('path','production_expected_sha256','after_sha256')} for r in changes if r['path'] in source],
        'instruction':'Port reviewed deltas onto the production base; never extract this archive over production.'})
    matrix=[dict(zip(('requirement','status','source_files','verification','limits'),row)) for row in ROWS]
    save_json(REPORT/'requirements_matrix.json',matrix)
    counts=ledger['totals']
    skipped=[c for s in ledger['latest'] for c in s['cases'] if c['status']=='skipped']
    package=REPORT/'SA_VIRAL_BOT_FREE_DEV_REVIEW_20261026.zip'
    proposal=f'''# Production deployment proposal — review only

No production edit or execution is authorized by this package. Baseline and after
hashes match for {len(prod)} observed production source/config/document files.
Production bot.py SHA256: `{prod.get('bot.py')}`.

1. Review modification_ledger.json and diffs/ against the actual production base.
   The included source is the working DEVELOPMENT delta. Production and dev base
   files differ; port narrow changes in a separate checkout. Do not extract over production.
2. After separate explicit deployment approval, disable job triggers and take
   atomic file backups plus SQLite backup snapshots and a complete hash manifest.
   Preserve credentials, current config/state and all source media.
3. Add reviewed sources/ modules, channel_policy.py and config/search.json with
   use_multi_source, downloads and story assets OFF. New DB tables are idempotent.
4. Port reviewed bot/compat/compiler/library/scheduler/upload/worker/supervisor
   deltas individually. Supply verified channel and Cloud project metadata only
   after account review. Keep Cold Joburg pending and supervisor/worker disabled.
5. Run the guarded offline campaign, local doctor and exact hash review. Real
   Gemini, source, audio/video and OAuth checks need separately bounded explicit
   authorization and proof of a truly no-cost account/project.
6. Roll back on failed health/identity/rights/decode/audio checks: stop the owned
   development/production worker cleanly, restore backed-up files atomically,
   restore the DB snapshot and rerun local checks with jobs disabled. Retain evidence.

Scheduler activation is a separate proposal: establish exact ESB/MuMu executable,
owner/session/PID creation/child-instance allowlists and app-specific saved-state
evidence; implement/verify the missing Windows collector; test safe defer, closure,
cutoff and durable truthful notices. Request explicit activation permission only
after those review artifacts exist. Do not auto-relaunch apps or force-stop them.
The window is Wednesday12:00 to Thursday06:00 Africa/Johannesburg. A read-only
task query is saved separately; no task was registered, enabled or changed.
'''
    (REPORT/'DEPLOYMENT_PROPOSAL.md').write_text(proposal,encoding='utf-8')
    body=f'''# Plan V3 development completion report — 26 October 2026

Development implementation and offline evidence only. Live operation is not certified.

Latest recorded results: **{counts['passed']} passed, {counts['failed']} failed,
{counts['error']} errors, {counts['skipped']} skipped** across {len(ledger['latest'])}
isolated suites. Latest suite exit codes are all0. AST parsing passed for
{syntax['files']} current source files. All prior failed startup/fixture attempts
remain in test_ledger.json; totals use the latest run of each suite.

The first harness attempt failed before collection because Popen was replaced by
a function; it was corrected to a subclass. A synthetic renderer fixture expected
an obsolete exact version, other fixtures inherited unrelated local flags or old
motion/fallback policy, and three sidecars needed isolated src import paths.
These were repaired with original acceptance gates retained. The campaign also
found real compatibility dispatch, worker-path, model-report, zero-budget,
identity/private-upload, coverage and source-card readability defects and fixed them.

## Source and functionality

Free keyless adapters and metadata-only social intake normalize Item contracts;
killable bounded provider workers, bounded DB waits, durable cache/circuit/pacing
and budgets fail softly. New search/scan/dossier/add-url commands use existing
CLI dispatch. The actual legacy search signature and AST body hashes remain
unchanged. The feature-off run path preserves those contracts and five-tier
concurrent production. Default doctor is local and token status cannot refresh.
Actual guarded CLI help and local doctor both exited0; their captured output is
in cli_help.log and cli_doctor.log. No provider reachability was requested.

The named 22 October master handoff/spec files were not found in accessible
checkout/user-file searches. Existing source, relevant local design/README/tests
and recent reports informed changes; historical line numbers/hashes were not
treated as current implementation evidence.

Dossiers retain conservative claim states, quotes, timelines, contradictions,
denials, rights/risk/source records and versioned degraded status. Safe public
HTTP checks DNS/IP, redirects, robots, paywalls, pacing and body/excerpt/cache caps.
Per-beat assets preserve originals, attribution, licenses, identity and hashes;
simple alpha/crops stay conservative. The existing compiler consumes verified
story assets using actual rendered-part timing. Composed source cards pass
directly to overlays with readable credits; no technical entity ID is displayed.

The compatibility overlay dispatch now consumes adapted events and safely rolls
back. The autonomous bridge points at the installed worker; strict documentary
850-word/eight-beat/three-URL/ref/title and applicable four-source gates remain.
Gemini zero budgets reject before queue acquisition, and all5xx/network failures
remain separate from quota. No model IDs were removed based on old assumptions.

Uploads require Private, explicit intended channel, shared project metadata,
exact authenticated identity and quota reservation before API/media operations.
Paper Trail is owner-provided active; Cold Joburg remains pending. A successful
saved Private-request receipt checkpoints captured evidence to covered topics
without treating pending visibility readback as verified or allowing duplicates.
Resource policy checks precise ownership/PID/instances, idle/save evidence and
fresh closure proof; the absent Windows collector defers real stopping safely.

Source inventory, backups and hashes: modification_ledger.json, baseline.json,
after_hashes.json and diffs/. Full requirement statuses and limitations:
requirements_matrix.json. Setup/commands/rollback: README_FREE_RESEARCH.md.

## Verification and reproducibility

Single safe command from the development root:

```powershell
python scripts/verify_free_complete.py
```

The runner blocks external network/DNS and live controller/provider/bot commands.
Scheduler stress runs alone. Synthetic FFmpeg suites test decode, audio,
concurrency, word/sentence endings, motion/overlay dispatch and existing five-tier
behavior. The research end-to-end fixture passes real SQLite, dossier, asset and
existing eligible-tier/compiler interfaces, while explicitly remaining unrendered
and ineligible to upload without decode proof. No real TTS/transcription, API,
token exchange, upload, shutdown/relaunch or task activation occurred.

Per-suite exit codes, exact cases, durations, skips and log paths are in
test_ledger.json. Logs and JUnit XML are in logs/. Synthetic image/manifest examples
are in synthetic_example/. No scheduler peak-concurrency number is claimed beyond
the actual assertions recorded by its tests. The live test_search.py probe is
excluded by design and is not counted as a passing test.

Skipped cases:
'''
    body+='\n'.join('- '+r['name']+': '+r['reason'] for r in skipped)+'\n'
    body+='''
## Explicit remaining work and blockers

- Live Gemini account entitlement, billing tier, route availability and grounding
  were not checked. Dossiers make zero Gemini calls and remain degraded.
- Current real feed availability, robots/platform permission, real subject identity
  and source rights are unverified. DDG/screenshots/video capture remain absent.
- Podcast65% spine/0.8 match, full coming-soon montage acceptance and Feature Story
  Bible extensions are not newly delivered/certified. Existing tiers remain intact.
- No real source video, narration or long documentary has passed live editorial
  quality review. Offline fixtures cannot establish that result.
- OAuth identity/scopes and Cloud project need review; Cold Joburg still needs
  approval/connection. No real upload was performed.
- Real PC control is blocked by a missing independently verified Windows resource
  evidence collector/allowlist. Supervisor/worker config stays disabled; no task
  was registered/activated. Exact read-only task result is in scheduled_task_readonly.json.
- Production deployment requires separate reviewed authorization and base-specific
  porting. No full development file is approved for blind production replacement.

## Production proof and package
'''
    body+=f'''Production hash maps before/after are identical for {len(prod)} observed
source/config/document files. Protected bot.py SHA256 remains
`{prod.get('bot.py')}` and matches the historical owner-provided value.
No production write or execution was performed.

Review package: `{package.name}`. It contains changed/new development source,
before copies for changed existing source, unified diffs, safe default config,
tests, manifests, synthetic examples and this report. Secret-valued runtime
config, tokens, credentials, real media and runtime state are excluded. Source
and diffs were scanned against configured secret values without rewriting them.

Next safe action: review `DEPLOYMENT_PROPOSAL.md` and the diff/hash ledger. Keep
the reviewed feature defaults off while the live/rights/channel/PC blockers are resolved.
'''
    (REPORT/'FINAL_PLAN_V3_COMPLETION_REPORT.md').write_text(body,encoding='utf-8')
    (REPORT/'FINAL_PLAN_V3_COMPLETION_REPORT.html').write_text('<!doctype html><meta charset="utf-8"><title>Plan V3 completion report</title><style>body{max-width:1000px;margin:40px auto;font:16px/1.6 system-ui;color:#17212b}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style><pre>'+html.escape(body)+'</pre>',encoding='utf-8')
    evidence=['FINAL_PLAN_V3_COMPLETION_REPORT.md','FINAL_PLAN_V3_COMPLETION_REPORT.html','requirements_matrix.json','modification_ledger.json','baseline.json','after_hashes.json','production_after.json','deployment_preflight.json','DEPLOYMENT_PROPOSAL.md','test_ledger.json','dependencies.json','safe_flags.json','scheduled_task_readonly.json','legacy_search_contract.json','editorial_notes.md','channel_scheduler_notes.md','dossier_assets_notes.md','cli_help.log','cli_doctor.log']
    with zipfile.ZipFile(package,'w',zipfile.ZIP_DEFLATED) as archive:
        for relative in source:
            archive.write(ROOT/relative,'development/'+relative)
            old=REPORT/'backups'/relative
            if relative in before and old.exists(): archive.write(old,'before/'+relative)
        for path in diffs.glob('*.diff'): archive.write(path,'diffs/'+path.name)
        for relative in evidence:
            path=REPORT/relative
            if path.exists(): archive.write(path,'evidence/'+relative)
        for path in (REPORT/'logs').glob('*'):
            if path.suffix in {'.log','.xml'}: archive.write(path,'evidence/logs/'+path.name)
        for path in (REPORT/'synthetic_example').rglob('*'):
            if path.is_file() and path.suffix in {'.png','.json','.md'}:
                archive.write(path,'synthetic_example/'+str(path.relative_to(REPORT/'synthetic_example')).replace('\\','/'))
    with zipfile.ZipFile(package) as archive:
        if archive.testzip(): raise SystemExit('Archive CRC verification failed')
    save_json(REPORT/'package_manifest.json',{'path':str(package),'sha256':sha(package),'bytes':package.stat().st_size,
        'source_files':source,'secret_scan':'passed; no source rewriting','production_unchanged':True,'latest_test_totals':counts})
    save_json(REPORT/'checkpoint.json',{'phase':'packaged','status':'DEVELOPMENT_OFFLINE_CAMPAIGN_COMPLETE_WITH_EXPLICIT_BLOCKERS',
              'totals':counts,'production_unchanged':True,'deployment_authorized':False,'package_sha256':sha(package)})
    print(json.dumps({'report':str(REPORT/'FINAL_PLAN_V3_COMPLETION_REPORT.md'),'package':str(package),
                      'sha256':sha(package),'counts':counts,'modified_and_new_files':len(source),'production_unchanged':True}))

if __name__=='__main__': main()
