"""Cumulative guarded development package for the latest ZIP master."""
import html
import importlib.metadata
import json
import pathlib
import re
import shutil
import sys
import zipfile
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
from scripts.unified_update_support import ROOT,REPORT,PRIOR
from scripts.campaign_safeguards import inventory,sha,save_json,PRODUCTION
import package_free_complete as base


ADDITIONS=[
 ('V3.evidence','VERIFIED_OFFLINE','evidence_ledger.py; editorial_recipes.py','tests/test_unified_foundation.py; tests/test_unified_operations.py','Immutable evidence/qualifiers/currency/critic/corrections; deterministic contract validation, not independent fact verification.'),
 ('V3.capability_router','VERIFIED_OFFLINE','llm_router.py; bot.py; bot_editorial_pro.py','tests/test_unified_foundation.py','Shares existing scheduler and parent budget; zero defaults; future free-entitlement proof required; no live account verified.'),
 ('V3.native_visuals','VERIFIED_OFFLINE','tactile_compositor.py; edit_compiler.py','tests/test_unified_visual_audio.py','Native 1920x1080/1080x1920; exact source timing only; original graphics labelled; financial edges source-backed.'),
 ('V3.portrait_layout','VERIFIED_OFFLINE','shorts_layout.py; bot.py; bot_editorial_pro.py','tests/test_unified_visual_audio.py','Conditional distinct panels and supplied verified active-speaker regions; synthetic FFmpeg decode passed. Automatic tracking not certified.'),
 ('V3.audio','VERIFIED_OFFLINE','audio_mastering.py','tests/test_unified_visual_audio.py','Synthetic two-pass encoded mix met -14 LUFS +/-1 and <=-1.5 dBTP. Real narration/source alignment still unverified.'),
 ('V3.channel_identity','VERIFIED_OFFLINE','editorial_registry.py; channel_voice.py; style_profile.py','tests/test_unified_operations.py','Original profiles preserved; new modes additive; pinned local voices tested with mocks, no real TTS.'),
 ('V3.incident','VERIFIED_OFFLINE','incident_locator.py; incident_reconstruction.py; tactical_hud.py; safety_blur.py','three unified suites','Source lead/provenance/uncertainty and supplied region contracts; unknown rights link-only; no real incident/face detection verified.'),
 ('V3.legal','VERIFIED_OFFLINE','legal_explainer.py','tests/test_unified_foundation.py; tests/test_unified_operations.py','Verified synthetic body hashes/quotes/versions and conditional outcomes. No current real law, case or legal conclusion certified.'),
 ('V3.vault_rights','VERIFIED_OFFLINE','sa_asset_vault.py; rights_guardian.py','tests/test_unified_operations.py','Identity/hash/context/license/expiry/revocation and quotas; transformations never confer permission; no real assets cleared.'),
 ('V3.private_delivery','VERIFIED_OFFLINE','jobs_state.py; upload.py; youtube_packager.py; thumbnail_generator.py','tests/test_unified_operations.py','Stable content/channel/private intent, uncertain effect blocks retry; measured chapters only; native covers; no live upload or Shorts setter.'),
 ('V3.operations','VERIFIED_OFFLINE','storage_janitor.py; analytics_learner.py; review_contact_sheet.py; newsroom/cli.py','tests/test_unified_operations.py','72h minimum temporary-file quarantine/restore, disk/lease/receipt/master checks; no purge; imported observations only.'),
 ('V3.recipes','VERIFIED_OFFLINE','editorial_recipes.py','tests/test_unified_operations.py','Existing format gates and Feature Story Bible; five tier IDs preserved. Podcast montage generation remains incomplete.'),
 ('V3.pc_resource_control','BLOCKED','resource_guard.py; weekly_supervisor.py','existing mocked supervisor/resource suites','Policy and safe defer implemented; independently verified live Windows saved-state collector/allowlist absent; no shutdown/task activation.'),
]


def main():
    # Reuse the original secret scan, source preconditions, diffs and production
    # inventory gate. Replace its historical narrative with current evidence.
    base.REPORT=REPORT
    base.ROWS=[r for r in base.ROWS if r[0]!='G.additional_recipe_acceptance']+ADDITIONS
    for name in ('dependencies.json','scheduled_task_readonly.json','editorial_notes.md','channel_scheduler_notes.md','dossier_assets_notes.md'):
        if (PRIOR/name).exists():shutil.copy2(PRIOR/name,REPORT/name)
    from plan_v3_features import DEFAULT_FLAGS
    versions={}
    for name in ('Pillow','pytest','google-genai','yt-dlp','httpx','pydantic'):
        try:versions[name]=importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:versions[name]='not installed'
    save_json(REPORT/'dependencies.json',{'python':sys.version,'packages':versions,
        'ffmpeg_and_executable_checks':'current local cli_doctor.log; no download/update performed'})
    save_json(REPORT/'safe_flags.json',{'current_new_defaults':DEFAULT_FLAGS,'provider_request_budget':0,
        'live_operations_authorized':False,'task_query_note':'scheduled_task_readonly.json is the preserved earlier campaign observation; no activation occurred.'})
    base.main()
    deployment=REPORT/'DEPLOYMENT_PROPOSAL.md'
    deployment.write_text(deployment.read_text(encoding='utf-8')+'''

## Latest unified extension delta

Review all development paths in modification_ledger.json, including newsroom/,
plan_v3_features.py, plan_v3_extensions.py, channel_voice.py and the evidence,
graphics, legal/incident, local operations and packaging modules. Install the
27-flag config with every flag false. Do not replace existing channel profiles,
voice artifacts, account config, credentials, media or state. New local tables
are additive; preserve SQLite backups and migrate in the isolated port checkout.
Confirm channel-specific voices and model caches locally before any optional
mode is enabled. Re-run verify_unified_update.py in that checkout. Real media,
account/rights and Windows resource-collector checks remain separate blockers.
''',encoding='utf-8')
    ledger=json.loads((REPORT/'test_ledger.json').read_text());counts=ledger['totals']
    production=json.loads((REPORT/'production_after.json').read_text())
    before=json.loads((REPORT/'continuation_preimage.json').read_text())['development']
    current=inventory(ROOT)
    delta=[{'path':p,'continuation_before_sha256':before.get(p),'after_sha256':h} for p,h in current.items() if before.get(p)!=h]
    save_json(REPORT/'continuation_modification_ledger.json',delta)
    # Record only measured peaks from the synthetic permit fixture.
    foundation=next(s for s in ledger['latest'] if s['suite']=='tests/test_unified_foundation.py')
    observed=re.search(r'OBSERVED_RESOURCE_PEAKS=(\{[^\r\n<]+\})',(ROOT/foundation['junit']).read_text(encoding='utf-8'))
    if not observed:raise RuntimeError('MEASURED_RESOURCE_PEAK_EVIDENCE_MISSING')
    peaks=json.loads(observed.group(1))
    save_json(REPORT/'verification_summary.json',{'totals':counts,'suites':len(ledger['latest']),
        'syntax':ledger['syntax'],'fixture_resource_peaks':peaks,'peaks_scope':'synthetic semaphore fixture, not a live newsroom run',
        'production_unchanged':ledger['production_unchanged'],'live_provider_requests':0,'real_uploads':0})
    report=f'''# Ultimate Unified Plan V3 — development completion evidence

26 October 2026. Latest master and both supplied addenda implemented in the existing development checkout. This report supersedes the earlier free-research campaign narrative; that campaign's source and evidence are retained cumulatively.

Latest per-suite regression results: **{counts['passed']} passed, {counts['failed']} failed, {counts['error']} errors, {counts['skipped']} skipped**, across **{len(ledger['latest'])} isolated suites**. All latest suite exits are zero. AST parsing: **{ledger['syntax']['files']} files, zero errors**. The ledger retains failed earlier attempts and their subsequent fixes. Counts use the latest result for each suite, not a sum of repeated runs. Targeted reruns followed relevant final source changes.

## Implemented development changes

- Immutable source/claim/beat ledger, preserved allegation/reporting qualifiers and currencies, exact-script critic, correction impact and existing documentary/recipe gates. Feature Story Bible is durable. Five tier IDs are unchanged.
- Capability routing with shared scheduler/budget, explicit free-account evidence, bounded resource permits and zero-request defaults. Legacy search contracts and feature-off render signatures are regression checked.
- Native tactile source graphics, financial/contradiction/timeline boards, source-timed word highlights, contextual imagery handoff, conditional portrait panel layouts, supplied speaker/sensitive regions, observation-only HUD and native covers/thumbnail alternatives.
- Two-pass final-mix audio mastering with encoded metrics/decode/duration verification and atomic preservation on failure. Non-Klipping voice dispatch requires explicit pinned local Piper/Chatterbox artifacts; no inherited foreign voice or model download.
- Cold Joburg incident reconstruction is optional and requires explicit strategy fit. The original true-crime/current-affairs profile remains unchanged. Paper Trail court/statute explanations are additive to its investigative strategy, with document body hashes, bounded quotes, source-supported operative text and qualified conditional outcomes.
- Rights guardian, entity/asset vault, per-output hash-checked stages, private upload intent reconciliation, truthful packaging/chapters, read-only review sheet, observed analytics import and reversible 72-hour temporary-file quarantine. No irreversible purge is implemented.
- Narrow hooks in the primary and compatibility bots retain existing concurrent renders, shared Gemini scheduling, original channels and Private-only identity/quota checks. All **27 new flags default false**.

Implementation map and exact limits: `requirements_matrix.json`. Setup/commands and voice artifact schemas: `README_UNIFIED_PLAN_V3.md` in the development source package.

## Actual verification

The campaign blocks external DNS/network and live bot/controller/provider/upload commands. It runs suites sequentially, including isolated scheduler stress and existing sidecar consumers. Tests exercised real local SQLite, Pillow and small synthetic FFmpeg operations. The final-mix fixture measured within **-14 LUFS +/-1** and **at or below -1.5 dBTP**. Synthetic panels decoded at their requested native dimensions. Local voice synthesis and upload tests used mocks; no real TTS or upload was performed.

Actual current `bot.py --help`, `bot.py doctor` and `bot.py newsroom status` exited zero under the offline guard. Their captured logs are included. Doctor reported its local checks passed; it did not update software, refresh a token, download media or synthesize narration.

The live `test_search.py` probe is deliberately excluded from the offline allowlist and is not counted as passing. The task-query artifact is the preserved earlier read-only observation, not evidence of any scheduler activation.

Observed resource-permit fixture peaks: network **{peaks['network']}**, FFmpeg **{peaks['ffmpeg']}**, provider **{peaks['provider']}**, vision **{peaks['vision']}**. These are actual synthetic fixture observations, not estimates of live PC capacity. Provider/vision workload concurrency was not exercised live. Full logs/JUnit and per-case timings are in `logs/` and `test_ledger.json`.

Synthetic incident/legal episodes were prepared with separate original channel palettes and native evidence/cover assets. `synthetic_example/daily_review.html` is the review entry point. Portrait evidence and a landscape cover were visually inspected for text fit and provenance. These are fictional fixtures, not real incident/case verification. The neutral thumbnails are fallbacks without permitted source photographs; phone-size editorial review is still marked required.

Skipped cases:
'''
    for suite in ledger['latest']:
        for case in suite['cases']:
            if case['status']=='skipped':report+='\n- '+case['name']+': '+case['reason']
    report+='''

## Honest limits and remaining external verification

No real source event, legal holding/statute currency, image identity/permission, live feed availability, OAuth identity, current free/billing entitlement or provider route was certified. Candidate transports without an implemented verified free route remain unavailable. The deterministic evidence critic is not an independent factual investigation. Rights exceptions remain review-required and public links do not grant footage rights.

Automatic reliable face/blur detection and source word alignment are not claimed. Supplied high-confidence regions/timings are consumed; unknown inputs use letterbox/static graphics or NEEDS_REVIEW. Podcast montage generation remains incomplete; the recipe acceptance adapter does not generate one. No real long documentary or narration has passed live editorial review. Cross-channel reuse shares research and requires distinct strategy fit; it does not clone videos.

The safe Windows resource policy and mocked supervisor contracts are present. An independently verified real saved-state/ownership collector and app allowlist remain missing, so real app stopping defers. Worker/supervisor/task activation, app shutdowns and production deployment were not performed. Cold Joburg OAuth connection is pending; Paper Trail's owner-provided identity still requires live authenticated readback. KlippingSA's unknown owner ID was not invented.

The current official YouTube chapter rule was checked against https://support.google.com/youtube/answer/9884579?hl=en-GB : first timestamp 00:00, at least three chapters and at least ten seconds each. The packager additionally requires measured rendered-part timing; account availability is not assumed. This documentation lookup was the only non-offline requirement verification; no media/account/provider operation was run.

## Guarded production package and rollback

`SA_VIRAL_BOT_ULTIMATE_UNIFIED_DEV_REVIEW_20261026.zip` contains cumulative changed/new development sources, original backups/diffs, continuation backups/ledger, current defaults, tests, exact evidence and synthetic previews. Runtime secrets, credentials, real media and SQLite runtime state are excluded. Source and diffs pass the original configured-secret-value scan. ZIP CRC and packaged source hashes are checked after assembly.

The archive is **not a production overlay**. Development and production bases differ. `deployment_preflight.json` contains production file preconditions; `DEPLOYMENT_PROPOSAL.md` gives guarded porting, backups, validation and rollback steps. Separate explicit authorization is required before production changes or activation. Keep all flags and triggers disabled during review.
'''
    report+=f"\nProduction inventory unchanged: **{len(production)} observed source/config/document hashes**. Protected `bot.py` SHA-256: `{production['bot.py']}`. No production write or execution occurred.\n"
    (REPORT/'FINAL_PLAN_V3_COMPLETION_REPORT.md').write_text(report,encoding='utf-8')
    (REPORT/'FINAL_PLAN_V3_COMPLETION_REPORT.html').write_text('<!doctype html><meta charset="utf-8"><title>Unified Plan V3 results</title><style>body{max-width:1000px;margin:40px auto;font:16px/1.6 system-ui}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style><pre>'+html.escape(report)+'</pre>',encoding='utf-8')
    manifest=json.loads((REPORT/'package_manifest.json').read_text())
    secret_values=base.secret_values()
    for path in (REPORT/'context').rglob('*'):
        if path.is_file() and path.suffix in {'.md','.txt'}:
            content=path.read_text(encoding='utf-8-sig')
            if any(value in content for value in secret_values):raise RuntimeError('INPUT_CONTEXT_SECRET_SCAN_FAILED')
    original=pathlib.Path(manifest['path']);package=REPORT/'SA_VIRAL_BOT_ULTIMATE_UNIFIED_DEV_REVIEW_20261026.zip'
    replacements=['FINAL_PLAN_V3_COMPLETION_REPORT.md','FINAL_PLAN_V3_COMPLETION_REPORT.html','safe_flags.json','DEPLOYMENT_PROPOSAL.md']
    with zipfile.ZipFile(original) as src,zipfile.ZipFile(package,'w',zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            if info.filename not in {'evidence/'+p for p in replacements}:dst.writestr(info,src.read(info.filename))
        for name in replacements+['verification_summary.json','continuation_preimage.json','continuation_modification_ledger.json','input_manifest.json','cli_newsroom_status.log']:
            dst.write(REPORT/name,'evidence/'+name)
        for path in (REPORT/'context').rglob('*'):
            if path.is_file() and path.suffix in {'.md','.txt'}:dst.write(path,'input_context/'+path.relative_to(REPORT/'context').as_posix())
        for relative in manifest['source_files']:
            path=REPORT/'incremental_backups'/relative
            if path.is_file():dst.write(path,'continuation_before/'+relative)
        for path in (REPORT/'synthetic_example').rglob('*.html'):
            dst.write(path,'synthetic_example/'+path.relative_to(REPORT/'synthetic_example').as_posix())
    with zipfile.ZipFile(package) as archive:
        if archive.testzip():raise RuntimeError('ARCHIVE_CRC_FAILED')
        for relative in manifest['source_files']:
            import hashlib
            if hashlib.sha256(archive.read('development/'+relative)).hexdigest()!=sha(ROOT/relative):raise RuntimeError('PACKAGED_SOURCE_HASH_FAILED:'+relative)
    manifest.update(path=str(package),sha256=sha(package),bytes=package.stat().st_size,crc_verified=True,packaged_source_hashes_verified=True)
    save_json(REPORT/'package_manifest.json',manifest)
    save_json(REPORT/'checkpoint.json',{'phase':'packaged','status':'DEVELOPMENT_COMPLETE_WITH_EXPLICIT_LIVE_LIMITS',
        'totals':counts,'production_unchanged':True,'deployment_authorized':False,'package_sha256':sha(package)})
    # This temporary historical-named archive was generated in this function;
    # retain only the final correctly named review archive.
    original.unlink()
    print(json.dumps({'package':str(package),'sha256':sha(package),'counts':counts,'source_files':len(manifest['source_files'])}))


if __name__=='__main__':main()
