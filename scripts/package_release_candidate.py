"""Package reviewed development deltas and secret-scanned offline evidence only."""
import collections
import difflib
import html
import json
import pathlib
import re
import sys
import zipfile
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from scripts.release_candidate_campaign import ROOT, REPORT, PRIOR, PRODUCTION
from scripts.campaign_safeguards import inventory, save_json, sha
from plan_v3_features import DEFAULT_FLAGS


def json_read(path):return json.loads(path.read_text(encoding='utf-8-sig'))


def main():
    baseline=json_read(REPORT/'baseline.json')
    current=inventory(ROOT)
    changes=[]
    for relative in sorted(set(current)|set(baseline['development'])):
        before=baseline['development'].get(relative);after=current.get(relative)
        if before!=after:
            changes.append({'path':relative,'before_sha256':before,'after_sha256':after,
                            'backup':'preimages/'+before if before else None})
    save_json(REPORT/'modification_ledger.json',changes)
    diffs=REPORT/'diffs';diffs.mkdir(exist_ok=True)
    for row in changes:
        path=ROOT/row['path'];prior=REPORT/'preimages'/str(row['before_sha256'])
        before=prior.read_text(encoding='utf-8-sig').splitlines(True) if prior.is_file() else []
        after=path.read_text(encoding='utf-8-sig').splitlines(True) if path.is_file() else []
        text=''.join(difflib.unified_diff(before,after,fromfile='before/'+row['path'],tofile='after/'+row['path']))
        (diffs/(row['path'].replace('/','__')+'.diff')).write_text(text,encoding='utf-8')
    prior_delta={row['path']:row for row in json_read(PRIOR/'modification_ledger.json')}
    for row in changes:
        original=prior_delta.get(row['path'],{})
        prior_delta[row['path']]={**original,**row,'original_campaign_before_sha256':original.get('before_sha256')}
    for relative,row in prior_delta.items():
        row['after_sha256']=sha(ROOT/relative) if (ROOT/relative).is_file() else None
    save_json(REPORT/'cumulative_modification_ledger.json',list(prior_delta.values()))
    port=[]
    production_diffs=REPORT/'production_diffs';production_diffs.mkdir(exist_ok=True)
    for relative,row in sorted(prior_delta.items()):
        prod=PRODUCTION/relative
        import hashlib
        diff_name=hashlib.sha256(relative.encode()).hexdigest()[:16]+'_'+pathlib.Path(relative).name+'.diff'
        before=prod.read_text(encoding='utf-8-sig').splitlines(True) if prod.is_file() else []
        after=(ROOT/relative).read_text(encoding='utf-8-sig').splitlines(True) if (ROOT/relative).is_file() else []
        (production_diffs/diff_name).write_text(''.join(difflib.unified_diff(before,after,
             fromfile='production/'+relative,tofile='development/'+relative)),encoding='utf-8')
        port.append({'path':relative,'development_sha256':row.get('after_sha256'),
                     'production_sha256':sha(prod) if prod.is_file() else None,
                     'production_diff':'production_diffs/'+diff_name,
                     'action':'NARROW_REVIEWED_PORT_IN_STAGING' if prod.is_file() else 'REVIEW_NEW_MODULE_IN_STAGING',
                     'apply_authorized':False})
    save_json(REPORT/'production_port_comparison.json',port)
    production=inventory(PRODUCTION)
    production_drift=[{'path':p,'before_sha256':baseline['production'].get(p),'after_sha256':production.get(p)}
                      for p in sorted(set(production)|set(baseline['production'])) if baseline['production'].get(p)!=production.get(p)]
    code_drift=[r for r in production_drift if not r['path'].startswith(('work/cache/','out/','logs/')) and r['path']!='cookies.txt']
    save_json(REPORT/'production_observed_drift.json',{'changed':production_drift,'nonruntime_changes':code_drift,
                  'bot_sha256':sha(PRODUCTION/'bot.py'),'agent_production_writes':0,
                  'full_inventory_unchanged':not production_drift,'nonruntime_inventory_unchanged':not code_drift})
    ledger=json_read(REPORT/'test_ledger.json')
    proofs=json_read(REPORT/'synthetic_proofs/proof_ledger.json')
    live=json_read(REPORT/'provider_live_smoke.json')
    cfg=json_read(ROOT/'config.json')
    safe={'new_flags':{flag:cfg.get(flag,False) for flag in DEFAULT_FLAGS},
          'default_groq_enabled':cfg.get('groq_enabled',False),'default_capability_budget':cfg.get('capability_request_budget',0),
          'default_serpapi_enabled':json_read(ROOT/'config/search.json').get('sources',{}).get('serpapi',False),
          'live_test_override':'config/provider_test_profile.json; explicit owner-authorized test only',
          'secret_file_excluded':'config/provider_credentials.local.json','uploads_performed':0,'controller_activated':False}
    save_json(REPORT/'safe_flags.json',safe)
    unique={}
    for suite in ledger['latest']:
        for case in suite['cases']:unique[(suite['suite'],case['name'])]=case['status']
    counts=dict(collections.Counter(unique.values()))
    skipped_lines=[]
    for suite in ledger['latest']:
        for case in suite['cases']:
            if case['status']=='skipped':
                skipped_lines.append('- `'+suite['suite']+' :: '+case['name']+'`: '+case['reason'])
    skips='\n'.join(skipped_lines) or 'None.'
    save_json(REPORT/'unique_test_summary.json',{'unique_tests':len(unique),'counts':counts,'suite_count':len(ledger['latest']),
              'latest_suite_exits':{s['suite']:s['exit_code'] for s in ledger['latest']},
              'definition':'Unique (suite path, JUnit classname::name) using latest suite attempt only',
              'suite_duration_s':round(sum(s['duration_s'] for s in ledger['latest']),3)})
    rows=json_read(PRIOR/'requirements_matrix.json')
    for row in rows:
        row['prior_campaign_status']=row['status']
        if row['requirement'] in {'V3.incident','V3.legal','V3.recipes'}:
            row['status']='PARTIAL_OR_MOCK_ONLY'
            row['limits']={'V3.incident':'Source-led incident renderer adapter now exercised with neutral graphics and synthetic tone voice mock. No real full documentary, automatic tracking or rights certification.',
                          'V3.legal':'Supplied synthetic document/quote/version validation now reaches the documentary renderer. No current real law/case/holding or real voice certified.',
                          'V3.recipes':'Podcast source selection and actual native source-audio render now implemented. Real speech completeness and autonomous full editorial montage remain unverified.'}[row['requirement']]
        if row['requirement']=='V3.capability_router':
            row['limits']='Shared scheduler/parent budget and zero defaults retained. One owner-authorized free Groq JSON smoke passed; Gemini live entitlement and all-schema/end-to-end operation remain unverified.'
    additions=[
        ('RC.podcast_producer','IMPLEMENTED_AND_VERIFIED_OFFLINE','newsroom/format_producers.py:podcast_montage; plan_v3_extensions.py:enrich_plan; bot.py:render; bot_editorial_pro.py:render',
         'tests/test_release_candidate.py; synthetic_proofs/proof_ledger.json','240/480/720 second source selection; actual native 240s+tail and 40s+tail source audio; no real speech completeness certified.'),
        ('RC.incident_legal_renderer','IMPLEMENTED_AND_VERIFIED_OFFLINE','newsroom/format_producers.py:documentary_format; bot.py:render_voiceover; plan_v3_extensions.py:enrich_plan',
         'tests/test_release_candidate.py; synthetic_proofs/out/incident.mp4; synthetic_proofs/out/legal.mp4','Actual photo/voiceover producer and full renderer exercised with synthetic tone substituted for voice. Not full-length real documentaries.'),
        ('RC.resume_chain','IMPLEMENTED_AND_VERIFIED_OFFLINE','jobs_state.py:valid; JobsState.finish; JobsState.hold',
         'tests/test_release_candidate.py:RestartTests; tests/test_unified_foundation.py','Ancestor artifacts invalidate descendants after restart; other outputs and uncertain upload intents survive.'),
        ('RC.provider_offline','IMPLEMENTED_AND_VERIFIED_OFFLINE','provider_clients.py; llm_router.py; sources/adapters.py; sources/core.py',
         'tests/test_provider_clients.py','Zero defaults; no redirects/retries; free-account readback; process-shared budgets/leases/cooldowns; JSON validation; grounded tasks not sent to Groq.'),
        ('RC.provider_live','VERIFIED_BOUNDED_LIVE','provider_clients.py; llm_router.py',
         'provider_readonly_checks.json; provider_live_smoke.json','Owner confirmed free/billing off. One Groq JSON request <=512 completion tokens, one SerpApi search. Does not certify grounded dossiers or all bot schemas.'),
        ('RC.local_voice','BLOCKED_EXTERNAL','channel_voice.py:readiness','voice_readiness.json','No per-channel pinned local profile configured; no synthesis or foreign voice fallback.'),
        ('RC.real_media','BLOCKED_EXTERNAL','REAL_MEDIA_TRIAL_PLAN.md','approval/input boundary','Permitted real media, source transcripts/word timing, actual voice, account/channel readback and upload permission still required.'),
        ('RC.production','BLOCKED_EXTERNAL','DEPLOYMENT_PROPOSAL.md','production_observed_drift.json','No production writes. Runtime cookies/cache changed during campaign; source baseline unchanged if nonruntime_inventory_unchanged=true. Port held.')]
    rows.extend({'requirement':r,'status':s,'source_files':files,'verification':verification,'limits':limits} for r,s,files,verification,limits in additions)
    save_json(REPORT/'requirements_matrix.json',rows)
    # Review page uses relative URLs so extracted evidence remains navigable.
    sections=[]
    from thumbnail_generator import generate
    thumbs=[];phone_thumbs=[]
    for episode_file in (REPORT/'synthetic_proofs/work/newsroom').glob('*/episode_manifest.json'):
        episode=json_read(episode_file)
        for kind in ('long','short'):
            for row in generate(episode['ledger'],REPORT/'synthetic_proofs/thumbnails'/episode['channel_id']/kind,
                                channel=episode['channel_id'],kind=kind,enabled=True):
                relative=pathlib.Path(row['path']).relative_to(REPORT).as_posix()
                thumbs.append(f'<figure><img width="320" src="{html.escape(relative,quote=True)}" alt="Synthetic {html.escape(episode["channel_id"])} thumbnail"><figcaption>{html.escape(episode["channel_id"])} / {kind} — {html.escape(row["uncertainty_label"])}</figcaption></figure>')
                if kind=='long' and pathlib.Path(row['path']).name=='long_candidate_1.png':
                    phone_thumbs.append((episode['channel_id'],pathlib.Path(row['path'])))
    from PIL import Image,ImageDraw
    contact=Image.new('RGB',(max(1,len(phone_thumbs))*340,240),'#faf8ef');draw=ImageDraw.Draw(contact)
    for index,(channel,picture) in enumerate(sorted(phone_thumbs)):
        with Image.open(picture) as original:contact.paste(original.resize((320,180)),(10+index*340,35))
        draw.text((10+index*340,10),channel,fill='#153c31')
    contact.save(REPORT/'synthetic_proofs/phone_thumbnail_contact_sheet.png')
    sections.append('<section><h2>Channel thumbnail alternatives / covers</h2>'+''.join(thumbs)+'</section>')
    for proof in proofs['render_attempts']:
        frames=''.join(f'<img src="{html.escape(frame,quote=True)}" alt="Synthetic {html.escape(proof["id"])} representative frame" width="320">' for frame in proof.get('frames',[]))
        video=f'<video controls preload="metadata" width="640" src="{html.escape(proof.get("output",""),quote=True)}"></video>' if proof.get('output') else ''
        sections.append(f'<section><h2>{html.escape(proof["id"])}</h2><p>{html.escape(proof["status"])} — tier {proof["tier"]}; {proof.get("duration_s","unmeasured")} seconds; {proof.get("integrated_lufs","?")} LUFS; {proof.get("true_peak_dbtp","?")} dBTP.</p>{frames}{video}</section>')
    (REPORT/'LOCAL_REVIEW.html').write_text('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src \'self\'; media-src \'self\'; style-src \'unsafe-inline\'"><title>Plan V3 local review</title><style>body{font:18px/1.5 system-ui;max-width:1180px;margin:32px auto;padding:20px;background:#faf8ef;color:#183c32}section{border-top:1px solid #b4b4a0;padding:18px 0}img,video{max-width:100%;height:auto;margin:8px}a{color:#176646}</style><h1>Plan V3 release candidate review</h1><p>Development evidence only. Fictional sources and events. Tone mocks are not speech; captions do not prove speech alignment. No uploads or publishing approval is implied.</p><p><a href="FINAL_RELEASE_CANDIDATE_REPORT.md">Acceptance report</a> · <a href="provider_live_smoke.json">Owner-authorized provider test evidence</a></p>'+''.join(sections)+'</html>',encoding='utf-8')
    failed_proofs=[p['id'] for p in proofs['render_attempts'] if p['status']!='PASS']
    report=f'''# Plan V3 release candidate — finalization evidence

26 October 2026, Africa/Johannesburg. **RELEASE CANDIDATE HOLD.** Development implementation and offline verification are complete to the documented scope; real-media/full-voice/channel workflows and production port are still gated. This report replaces earlier optimistic recipe-only descriptions. No production copy, merge, deploy, upload, PC shutdown or task activation was performed.

## IMPLEMENTED_AND_VERIFIED_OFFLINE

- `newsroom/format_producers.py:podcast_montage` now selects a permitted transcript-aligned contiguous source spine, retains the existing tier/ID, requires complete punctuation-ended caption thoughts, preserves source audio and adds no narrator. 240/480/720-second selections, short variants, missing rights, insufficient coverage, changed source bytes and revoked permission are tested. `plan_v3_extensions.enrich_plan` consumes explicit `generate_montage=true` under the existing recipe/claim gates. The renderer permits a one-part opt-in programme, checks the source hash/permission before cache reuse, and bypasses narration/reference-teaser/resnapping templates for that spine. A 4-minute native landscape and native portrait source-audio output were actually encoded and decoded; the existing conservative audio tail remains intact.
- `documentary_format` adapts opt-in Cold Joburg incidents to source-attributed beats, neutral original graphics, time/location uncertainty and a pending/unknown case ending. Paper Trail supplied legal documents now reach `prepare` through `enrich_plan`, then produce exact quotation cards with document kind/anchor/date, source URLs, conditional language and existing voiceover/photo items. The existing renderer generated actual media from these items with a clearly declared tone mock replacing speech. Both primary and compatibility producers have integrity preflights/cache hashing. Missing/hash-changed/cross-channel graphics fail before synthesis. Missing required rendered items block the source-format output.
- `jobs_state.py` fixes full ancestor validation: previously a late stage could remain valid after a distant predecessor artifact changed. Restart, cancellation, output isolation and upload intent/receipt preservation are covered by `RestartTests`. Unknown remote effects still require reconciliation.
- `channel_voice.readiness` inspects local artifact hashes/permissions/runtime prerequisites without synthesizing or downloading. Current per-channel profiles are absent; all local voice statuses are HOLD (`voice_readiness.json`).
- Optional Groq and SerpApi clients have zero default budgets, bounded process-shared daily budgets, single-flight leases, pacing/cooldowns, no automatic HTTP retries/redirects, sanitized errors and schema validation. SerpApi rechecks free plan/available credits before a search and normalizes discovery leads as LINK_ONLY. Groq receives plain text/JSON only; grounded research stays on the existing supported route. Shared Gemini scheduling/budgets were retained.

## VERIFICATION

Latest unique test results: **{counts.get('passed',0)} passed, {counts.get('failed',0)} failed, {counts.get('error',0)} errors, {counts.get('skipped',0)} skipped** across **{len(ledger['latest'])} suites**. Latest failed suite exits: `{ledger['failed_suites']}`. AST: {ledger['syntax']['files']} Python files; {len(ledger['syntax']['errors'])} errors. Definitions, suite exits and durations: `unique_test_summary.json`. All attempts, failed intermediate edits, JUnit/log paths and skips are retained in `test_ledger.json` and `logs/`. The scheduler stress timeout on the first run passed on an isolated rerun; its source was not changed.

The durable-cache expiry fixture formerly required a new Windows SQLite connection to initialize before a 30 ms TTL elapsed. Its failure was a timing-sensitive test assumption; the fixture now controls the clock while still testing cache persistence across reopened stores and actual expiry. No cache lifetime policy was extended to make it pass. Offline `python bot.py doctor` completed with ALL GOOD and no synthesis/provider/YouTube calls (`logs/cli_doctor_release.log`). A phone preview revealed faint evidence-status text; `thumbnail_generator.py` now draws that text with adequate foreground contrast while retaining the channel palettes. Both before/after previews are retained.

Skipped cases:

{skips}

Actual generated media: `synthetic_proofs/proof_ledger.json`; failed final proofs: `{failed_proofs}`. Every PASS proof records native dimensions, actual duration, full decode, SHA256, decoded integrated LUFS/true peak and representative extracted frames. Targets: -14 LUFS ±1 and true peak <= -1.5 dBTP. `LOCAL_REVIEW.html` provides relative thumbnail/frame/video links. Source cards were visually inspected alongside rendered subtitles; full optical/text/speech recognition is not certified. The first proof assertion incorrectly expected no audio safety tail; the final check allows and records the existing conservative tail rather than cutting it off.

## OWNER-AUTHORIZED BOUNDED LIVE PROVIDER TESTS

The owner supplied keys for testing and confirmed both accounts are free with billing disabled. SerpApi account readback independently reported Free Plan, zero monthly price and 250 searches initially available. Groq's models endpoint authenticated and supplied the active model catalog. One Groq JSON completion through `route_bot_request` (512 completion-token maximum) and one SerpApi search passed. Exact results/timing/scope are in `provider_live_smoke.json`. These calls are separate from the no-network regression campaign. No further provider generation/search calls are implied by offline tests. No paid plan/account upgrade was activated. Keys reside only in ignored `config/provider_credentials.local.json` and are excluded from this package.

## PARTIAL_OR_MOCK_ONLY

- Incident/legal adapters produce renderer-consumable outputs, but the 15-second incident and 5-second legal fixture videos are transport/render proofs, not finished full-length documentaries. Voice is a synthetic tone mock; actual word completion, pronunciation, speech alignment and real long-form mixing remain unverified.
- Podcast selection uses supplied transcript timing and punctuation. It does not independently transcribe/verify real speech. Its deliberately restrained single continuous spine does not claim autonomous editorial comprehension or multi-source investigative montage mastery.
- Existing supplied-region safety blur/speaker crops, static observation HUD, deterministic evidence critic, imported analytics and OCR NEEDS_REVIEW statuses retain their stated limits. No automatic forensic tracking, sensitive-region detection or live analytics certification.
- Five original tier dispatch/disabled behavior and native visual/audio hooks were regression tested; actual new retained media proofs exercise tiers 1, 3 and 5. Tier 2/4 dispatch relies on the original offline producer regression, not a newly retained full media proof for each.

## BLOCKED_EXTERNAL / NEXT_OWNER_ACTION

Provide one owned/licensed real input with permission/source metadata and transcript/word timing, then approve the small development trial in `REAL_MEDIA_TRIAL_PLAN.md`. Channel-specific pinned local voice artifacts/permission, current primary legal materials when relevant, authenticated destination identity and any actual private upload remain unverified. A Windows collector capable of proving owner/session/PID creation/window/save/child/closure state is still absent; resource/task activation remains BLOCKED/DEFER. Eligible future private uploads retain their existing flow; no new mandatory in-bot approval gate was added.

## DEPLOYMENT AND PROTECTED PRODUCTION

No production writes were issued by this campaign. Protected production bot SHA256: `{sha(PRODUCTION/'bot.py')}`. Expected baseline: `5eea250287b74c81f11a1550379cd24918526b76d5798710a9d1358152399bab`. All {len(DEFAULT_FLAGS)} new main-config flags remain OFF: `{not any(safe['new_flags'].values())}`. SerpApi/Groq defaults remain disabled/zero. The separate provider test profile is an explicit bounded override.

Full production inventory unchanged: **{not production_drift}**. Non-runtime inventory unchanged: **{not code_drift}**. {len(production_drift)} observed changes are recorded in `production_observed_drift.json`; cookies and generated cache entries changed during a separately running process. The earlier runner's full-inventory safeguard therefore returns a HOLD even when every suite passes. This is not represented as a clean deployment gate. `DEPLOYMENT_PROPOSAL.md` contains the per-file compare, backups, SQLite snapshot, staging/rollback and fresh-baseline gates. No port is authorized by this report.

## HANDOFF

`requirements_matrix.json`, `modification_ledger.json` (this campaign), `cumulative_modification_ledger.json` (earlier delta plus finalization), `diffs/`, `SHA256_MANIFEST.json`, JUnit/logs, generated media/frame proofs, provider evidence, `LOCAL_REVIEW.html`, and the portable archive form the review handoff. The archive contains development deltas, not a standalone full Windows install; replay regressions in the complete checkout. Preimages and credentials remain local and are not included in the review archive.
'''
    (REPORT/'FINAL_RELEASE_CANDIDATE_REPORT.md').write_text(report,encoding='utf-8')
    # Explicit allowlist prevents packaging cookies, local config/credentials,
    # original media, state databases or private preimages.
    entries={}
    archive_readme=REPORT/'ARCHIVE_README.md'
    archive_readme.write_text('# Plan V3 release candidate review\n\nOpen `evidence/LOCAL_REVIEW.html` after extracting this ZIP to review playable synthetic media, channel thumbnails and representative frames. Read `evidence/FINAL_RELEASE_CANDIDATE_REPORT.md` for exact scope, tests and remaining holds.\n\n`development/` contains the cumulative reviewed source delta, not a complete standalone installation. Use the actual complete development checkout for regression replay. Nothing in this archive authorizes production deployment, live uploads or PC control. Credentials/private preimages/original media are excluded. `evidence/SHA256_MANIFEST.json` hashes every packaged item except the manifest itself.\n',encoding='utf-8')
    entries['README.md']=archive_readme
    for relative,row in prior_delta.items():
        if row.get('after_sha256') and (ROOT/relative).is_file():
            if relative in {'config.json'} or 'credentials' in relative.lower():continue
            entries['development/'+relative]=ROOT/relative
    evidence_names=['FINAL_RELEASE_CANDIDATE_REPORT.md','requirements_matrix.json','test_ledger.json','unique_test_summary.json',
        'modification_ledger.json','cumulative_modification_ledger.json','prior_delta_reconciliation.json','production_baseline.json',
        'production_observed_drift.json','production_port_comparison.json','safe_flags.json','voice_readiness.json','provider_readonly_checks.json','provider_live_smoke.json',
        'DEPLOYMENT_PROPOSAL.md','REAL_MEDIA_TRIAL_PLAN.md','LOCAL_REVIEW.html','synthetic_render.log','synthetic_render_final.log','cli_verification.json']
    for name in evidence_names:
        path=REPORT/name
        if path.is_file():entries['evidence/'+name]=path
    for folder in ('logs','diffs','production_diffs'):
        for path in (REPORT/folder).rglob('*'):
            if path.is_file():entries['evidence/'+path.relative_to(REPORT).as_posix()]=path
    for path in (REPORT/'synthetic_proofs').rglob('*'):
        if path.is_file() and path.suffix in {'.json','.png','.mp4','.wav'} and 'cache' not in path.parts and 'run' not in path.parts:
            if path.name=='synthetic_source.mp4':continue
            entries['evidence/'+path.relative_to(REPORT).as_posix()]=path
    # Scan exact configured key values, not just recognizable provider prefixes.
    secrets=[]
    for path in (ROOT/'config.json',ROOT/'config/provider_credentials.local.json'):
        data=json_read(path)
        secrets.extend(v for k,v in data.items() if isinstance(v,str) and len(v)>=12 and any(t in k.lower() for t in ('key','secret','token','password')))
    for name,path in entries.items():
        if path.suffix in {'.json','.py','.md','.diff','.xml','.log','.html','.txt','.ps1'}:
            body=path.read_text(encoding='utf-8',errors='replace')
            if any(value in body for value in secrets):raise RuntimeError('SECRET_VALUE_IN_PACKAGE:'+name)
    manifest={name:sha(path) for name,path in entries.items()}
    save_json(REPORT/'SHA256_MANIFEST.json',manifest)
    entries['evidence/SHA256_MANIFEST.json']=REPORT/'SHA256_MANIFEST.json'
    archive=ROOT/'SA_VIRAL_BOT_PLAN_V3_RELEASE_CANDIDATE_20261026.zip'
    with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED) as z:
        for name,path in sorted(entries.items()):z.write(path,name)
    with zipfile.ZipFile(archive) as z:
        if z.testzip():raise RuntimeError('ZIP_CRC_FAILED')
        for name,expected in manifest.items():
            import hashlib
            if hashlib.sha256(z.read(name)).hexdigest()!=expected:raise RuntimeError('PACKAGED_HASH_MISMATCH')
    save_json(REPORT/'archive_verification.json',{'path':str(archive),'sha256':sha(archive),'entries':len(entries),
              'crc_passed':True,'all_manifest_hashes_matched':True,'secret_value_scan_passed':True})
    print(json.dumps({'archive':str(archive),'test_counts':counts,'proofs_failed':failed_proofs,
                      'production_nonruntime_unchanged':not code_drift,'report':str(REPORT/'FINAL_RELEASE_CANDIDATE_REPORT.md')}))


if __name__=='__main__':main()
