"""Credential-scanned current-source delta, review page, diffs and rollback."""
import ast
import difflib
import html
import json
import pathlib
import sys
import zipfile
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from scripts.cloud_campaign import ROOT,PRODUCTION,inventory
from newsroom.common import file_sha,write_json
from cloud_production.offload import secret_values
from plan_v3_features import DEFAULT_FLAGS

REPORT=ROOT/'reports/social_evidence_20261027'


def main():
    baseline=json.loads((REPORT/'baseline.json').read_text())
    ledger=json.loads((REPORT/'test_ledger.json').read_text())
    current=inventory(ROOT)
    errors=[];syntax_files=0
    for name in current:
        if name.endswith('.py'):
            syntax_files+=1
            try:ast.parse((ROOT/name).read_text(encoding='utf-8-sig'))
            except SyntaxError as exc:errors.append({'path':name,'line':exc.lineno})
    if errors or ledger['failed_suites']:raise ValueError('VERIFICATION_NOT_PASSED')
    ledger['syntax']={'files':syntax_files,'errors':errors};write_json(REPORT/'test_ledger.json',ledger)
    selected=['bot.py','bot_editorial_pro.py','plan_v3_features.py','rights_guardian.py','media_ingestion.py','stock_media.py',
        'entity_assets.py','plan_v3_extensions.py','newsroom/cli.py','source_acquisition.py','social_evidence.py',
        'social_post_cards.py','social_media_transitions.py','social_redaction.py','social_integration.py',
        'config/source_acquisition.json','tests/test_social_evidence.py','tests/test_cloud_production.py',
        'scripts/social_campaign.py','scripts/build_social_proofs.py','scripts/package_social_release.py']
    selected += [p.relative_to(ROOT).as_posix() for p in (ROOT/'cloud_production').glob('*.py')]
    changes=[];diffs=REPORT/'diffs';diffs.mkdir(exist_ok=True)
    for name in selected:
        before=baseline['development'].get(name);after=file_sha(ROOT/name)
        if before==after:continue
        backup=REPORT/'preimages'/str(before)
        if before and (not backup.is_file() or file_sha(backup)!=before):raise ValueError('PREIMAGE_MISSING_OR_CHANGED:'+name)
        old=backup.read_text(encoding='utf-8-sig').splitlines(True) if before else []
        new=(ROOT/name).read_text(encoding='utf-8-sig').splitlines(True)
        diff_name=name.replace('/','__')+'.diff'
        (diffs/diff_name).write_text(''.join(difflib.unified_diff(old,new,fromfile='before/'+name,tofile='after/'+name)),encoding='utf-8')
        changes.append({'path':name,'before_sha256':before,'after_sha256':after,'preimage':'preimages/'+before if before else None,'diff':'diffs/'+diff_name})
    write_json(REPORT/'modification_ledger.json',changes)
    prod=inventory(PRODUCTION)
    drift=[{'path':p,'before_sha256':baseline['production'].get(p),'after_sha256':prod.get(p)} for p in sorted(set(prod)|set(baseline['production'])) if baseline['production'].get(p)!=prod.get(p)]
    write_json(REPORT/'production_preservation.json',{'agent_production_writes':0,'full_inventory_unchanged':not drift,
        'observed_drift':drift,'bot_sha256':file_sha(PRODUCTION/'bot.py'),'deployment_authorized':False})
    write_json(REPORT/'safe_configuration.json',{'social_flags':{k:v for k,v in DEFAULT_FLAGS.items() if 'SOCIAL' in k},
        'source_acquisition':json.loads((ROOT/'config/source_acquisition.json').read_text()),
        'cloud_flags':json.loads((ROOT/'config/cloud_production.json').read_text()),'x_provider_live_calls':0,'uploads':0})
    matrix=[
      ('manual_X_intake','VERIFIED_OFFLINE','social_evidence.py; newsroom/cli.py; cloud_production/stages.py','tests/test_social_evidence.py','Known URLs always have link-only intake; no paid API assumed.'),
      ('claim_integrity','VERIFIED_OFFLINE','social_evidence.py; social_integration.py','tests/test_social_evidence.py','Engagement never confirms; all X reposts share one research family; real corroboration remains subject to existing dossier gates.'),
      ('per_asset_rights','VERIFIED_OFFLINE','rights_guardian.py:social_asset_decision','tests/test_social_evidence.py','Text/card/thumbnail/image/video/audio independently evaluated; case-specific legal review is not automated clearance.'),
      ('native_templates','VERIFIED_SYNTHETIC','social_post_cards.py','synthetic_proofs/proof_ledger.json','Six templates, two native dimensions, full context or pagination HOLD; no genuine platform screenshot is claimed.'),
      ('cursor_excerpt_sequence','VERIFIED_SYNTHETIC','social_media_transitions.py; social_integration.py; bot.py; bot_editorial_pro.py','synthetic_proofs; tests/test_social_evidence.py','Real FFmpeg previews with preview narrator. Existing bot audio-first dispatch is mocked in its isolated integration test; real channel narration remains unproven.'),
      ('privacy','VERIFIED_OFFLINE_WITH_HOLDS','social_redaction.py; social_post_cards.py','tests/test_social_evidence.py','Opaque covers have pixel checks; reviewed text PII is replaced before drawing. Moving sensitive subjects, insufficient detail and uncertain regions HOLD; no automatic tracking claimed.'),
      ('source_quality','VERIFIED_OFFLINE','source_acquisition.py; bot.py; bot_editorial_pro.py; media_ingestion.py; stock_media.py; entity_assets.py','tests/test_social_evidence.py; synthetic_proofs/proof_ledger.json','720 default, justified 1080, aspect-aware lower fallback, bandwidth/disk admission, source hashes; generic unreviewed entity-video extraction held when enabled.'),
      ('source_transfer_bytes','VERIFIED_FIXTURE_ONLY','source_acquisition.py','tests/test_social_evidence.py','Exact known-size offline transfers and atomic budgets tested. Live yt-dlp format metadata/max-filesize are admission controls, not a guarantee against traffic/provider estimation errors.'),
      ('cloud_transfer_cost','VERIFIED_OFFLINE','cloud_production/offload.py; budget.py; queue.py','tests/test_cloud_production.py; tests/test_social_evidence.py','Narration sends no source videos/documents. Other input transfers need an explicit cost bound included in the same lifetime ledger.'),
      ('live_X_entitlement','BLOCKED_EXTERNAL','social_evidence.py:SocialStore.fetch','No live account request','Owner X plan/token/endpoint entitlement, permitted capture route and current real post verification are unavailable. Daily access cap defaults to zero.'),
      ('real_episode_and_captions','BLOCKED_EXTERNAL','Existing channel_voice, evidence and private upload gates','No real upload','Real source licenses, channel voices/OAuth and word timing still needed. Synthetic demos do not certify autonomous documentary production.'),
      ('production_paid_activation','BLOCKED_EXTERNAL','Default-disabled configuration','runpod_readonly_refresh.json','Read-only refresh only; existing Pod EXITED; fresh account balance and standing storage liability still held.')]
    write_json(REPORT/'requirements_matrix.json',[dict(requirement=a,status=b,files=c,evidence=d,limits=e) for a,b,c,d,e in matrix])
    proofs=json.loads((REPORT/'synthetic_proofs/proof_ledger.json').read_text())
    skips='\n'.join('- `'+s['suite']+' :: '+c['name']+'`: '+c.get('reason','') for s in ledger['latest'] for c in s['cases'] if c['status']=='skipped')
    measured='\n'.join('- '+str(p['dimensions'])+': '+str(p['total_seconds'])+'s output; '+str(p['local_processing_seconds'])+'s local processing; '+str(p['mastered_audio']['measured']) for p in proofs['proofs'])
    (REPORT/'FINAL_SOCIAL_EVIDENCE_REPORT.md').write_text(f'''# Social evidence and 720p/1080p development addendum

The additive implementation is installed in development and remains OFF. No external media was requested, no upload occurred, no paid job or production change was made.

## Changed and exercised

Typed source-attributed post evidence, canonical IDs, UTC/SAST times, claim links, lineages, independent-source distinctions, local TTL/cache/history, quota/cooldown admission and edit/deletion withdrawal. Known owner URLs enter the existing research queue with link-only fallback. No search snippet is treated as an authentic complete post. The existing X client was inspected; live X access remains unavailable to this campaign. The optional fetch adapter only accepts verified zero-incremental-cost entitlement and a bounded injected client; it makes no plan assumptions.

Six reconstructed-card templates retain complete captured context or HOLD for pagination, with exact quote highlighting across wrapped lines, source citation and native 1920x1080 / 1080x1920 layouts. Approved poster frames have their own hash/permission. Local cursor/ripple clips use separately approved video/audio, documented context-preserving boundaries and an audio-first timeline. Existing voiceover dispatch, caption helper and pre-upload current-evidence checks are extended behind flags. Original source watermarks/timestamps remain inside the visible frame beneath the attribution band.

Text PII requires reviewed redaction and is replaced before drawing. Static supplied masks have opaque pixel readback. Unknown privacy, low detail, uncertain masks and moving subjects needing redaction HOLD; automatic detection/tracking and universal privacy coverage are not claimed. Source changes mark cached outputs withdrawn, and current-evidence checks run before narration and either existing Private upload path. Already-uploaded real videos are not modified by this code.

Source acquisition uses a separate default-disabled profile: 720p preferred, 1080p only with detail justification, orientation-aware format selection, original audio, immutable source/derived hashes and no input upscaling. It covers main bot and permitted URL routes plus explicitly described stock formats. Unreviewed generic video-frame discovery is withheld when enabled. Native graphics and final render canvases stay independent. Metadata-only inspection precedes media transfer after permission checks. Known-size byte/disk/job/day reservations are process-shared and atomic; failed transfers remain held rather than repeatedly switching quality or destroying originals.

## Verification and measured media

Campaign totals: **{ledger['totals']}**, {len(ledger['latest'])} suites, {syntax_files} Python files parsed. The completed 58-suite cloud-first campaign was retained, then affected suites and new social cases were rerun with the same offline guards. Latest suite attempts and exits are in `test_ledger.json`; historical cloud logs remain in the included cloud-first checkpoint ZIP. Tests cover native cards, claim/rights/privacy separation, 480/720/1080/4K/portrait manifests, exact known-byte blocking, concurrent bandwidth reservations, cache and revocation, provider failure/429, full narration retention and existing audio-first dispatch.

Measured synthetic proofs:
{measured}

Both native MP4s fully decode and pass existing two-pass mastering (-14 LUFS +/-1, true peak <=-1.5 dBTP). The narration WAV is retained in full plus a 0.4s tail. The source is a generated 720p test pattern with audio; the fixture acquisition copies its exact bytes and SHA, preserving codecs/timing. These are invented labeled posts, not verified real tweets. The narrator is installed **Microsoft Hazel Desktop**, a preview voice, not a production channel voice. No cloud performance or full real-episode throughput was measured. Production word alignment/pronunciation remains external; generated captions from the existing helper are not certified forced alignment.

Skipped cases:
{skips}

## Read-only Runpod refresh

The newly exposed MCP tools read the existing Pod `8kr3mwd6ltpzze`: **EXITED**, configured `cost=0.5`, RTX3090 x1, 50GB disk, no mounted volumes. Serverless endpoints and network volumes are empty. Aggregated billing returned total **$0.09524009039159864** for the Oct26–27 query (GPU $0.09466138668358326, disk $0.0005787037080153823); the server rounded the range to daily buckets. See exact timestamp/window in `runpod_readonly_refresh.json`. This is a separate API read from the earlier rounded browser totals. The last browser balance was $29.90 at 00:12:38 UTC; no fresh balance API is exposed. Actual standing storage rate remains unverified, so financial admission stays HOLD. The one-time $27 cap and $3 floor still apply; transfer cost bounds enter that same budget. No lifecycle action was issued.

## Remaining blockers and activation

Live X entitlement and real post capture/ownership are BLOCKED_EXTERNAL; so are source licenses, actual channel voice/model readiness, live channel identity, real full-episode QA and fresh billing/storage readback. No subscription or scraping workaround was added. Sensitive moving media is held until an independently adequate privacy process exists. These outputs establish local implementation and synthetic proof, not autonomous production readiness.

All six social flags are false by default. Source acquisition is separately off. Optional activation instructions, staging preconditions and rollback are in `ACTIVATION_AND_ROLLBACK.md`. Production preservation is recorded separately; agent production writes are zero.
''',encoding='utf-8')
    (REPORT/'ACTIVATION_AND_ROLLBACK.md').write_text('''# Guarded review and rollback

This ZIP is a development delta over the completed cloud-first checkout, not a production overlay or standalone application. It includes current cloud module source plus the frozen prior cloud-first checkpoint ZIP. Verify SHA256_MANIFEST and each modification_ledger preimage before staging. Production requires a separate reviewed port, refreshed runtime-state/backups and explicit authorization.

Local manual input: `python bot.py newsroom social-import https://x.com/USER/status/ID --enable ENABLE_X_SOCIAL_EVIDENCE`. Add --metadata root-relative.json, --channel and --kind long|short as appropriate. Add ENABLE_SOCIAL_POST_VISUALS only to render a local card. Without metadata this is link-only. The command never calls X. Normal dossier preparation may supply beat social_posts; canonical claim IDs must exist. Existing source/evidence, voice, final QA, OAuth and Private-only upload guards remain mandatory.

Six social flags are individually off in plan_v3_features defaults. Use the existing validated config/plan_v3_features.json only after review; no paid route is implied. Metadata fixtures use capture_method=synthetic_fixture and fixture=true; real captures must state the actual authorized method and uncertainties. Per-asset permissions cannot be inherited from the public post. Never enable a paid X route on an assumed free plan.

Source policy: config/source_acquisition.json has enabled=false and an empty approved_sources map. When enabled, approved URL records need the existing verified rights contract, source/permission hashes, metadata_route_allowed and optional detail_reason for 1080p. Stock video additionally needs a real format_manifest. Larger source formats are not silently selected. Current limits and HOLDs are explicit; no automatic deletion/quarantine of original media was added. yt-dlp size metadata may be imperfect and must be validated in a bounded permitted live trial before treating real transfer estimates as trustworthy.

For any cloud media task, obtain verified transfer/storage liability and pass transfer_cost_upper_bound_usd. Narration sends only text and model/voice identity, not original source media. The earlier cloud paid-activation record/flags remain required. Do not reset/delete either lifetime budget or bandwidth ledgers to bypass limits. No Pod starts/stops/termination are implemented by this addendum.

Rollback: disable social flags and acquisition first; stop any separately authorized trigger at a safe checkpoint. Reconcile uncertain cloud work, preserve output/source/provenance and ledgers. Check each changed file against after_sha256. Restore existing files from their hash-verified preimages; archive new files rather than deleting owner data. This returns to the cloud-first development baseline. A rollback of that earlier campaign uses its own preimages and must not be applied to mismatched production. MuMu/ESB and public publication remain owner-controlled.
''',encoding='utf-8')
    cards=''.join('<figure><img src="synthetic_proofs/'+html.escape(pathlib.Path(c['path']).name)+'"><figcaption>'+html.escape(c['template']+' '+str(c['dimensions']))+'</figcaption></figure>' for c in proofs['cards'])
    (REPORT/'REVIEW.html').write_text('''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Social evidence development preview</title>
<style>body{background:#101825;color:#eef1f7;font:18px system-ui;max-width:1250px;margin:40px auto;padding:20px}video{width:100%;max-height:80vh;background:black}section{padding:24px;background:#1c293b;border-radius:16px;margin:25px 0}figure{display:inline-block;width:30%;vertical-align:top;margin:1%}img{max-width:100%;max-height:450px}a{color:#91dacf}.flow{padding:20px;color:#edc35b}</style>
<h1>Posts, permissions, context.</h1><p>Invented test posts and locally generated media. Preview narrator: Microsoft Hazel Desktop; not the production voice.</p>
<section><h2>Landscape demonstration</h2><video controls preload="metadata" src="synthetic_proofs/SOCIAL_EVIDENCE_LONG_DEMO.mp4"></video></section>
<section><h2>Native portrait demonstration</h2><video controls preload="metadata" src="synthetic_proofs/SOCIAL_EVIDENCE_SHORT_DEMO.mp4"></video></section>
<section><h2>How the gates connect</h2><div class="flow">Known URL → attributed capture → claim + rights + privacy gates → native card → approved excerpt → existing final QA → authorized Private upload</div><p>Missing permission becomes a safe link/card or HOLD. Popularity does not confirm facts. Cloud work also needs the shared lifetime budget and separate paid activation.</p></section>
<section><h2>Storyboard</h2><img src="synthetic_proofs/storyboard.png" style="max-height:none;width:100%"></section><section><h2>Native templates</h2>'''+cards+'''</section><p><a href="FINAL_SOCIAL_EVIDENCE_REPORT.md">Full report</a> · <a href="ACTIVATION_AND_ROLLBACK.md">Activation and rollback</a></p></html>''',encoding='utf-8')
    write_json(REPORT/'production_preconditions.json',{'apply_authorized':False,'requires_exact_cloud_first_development_baseline':True,
        'production_source_hashes':{p:file_sha(PRODUCTION/p) if (PRODUCTION/p).is_file() else None for p in selected},
        'runtime_and_billing_must_be_refreshed':True})
    files=[ROOT/p for p in selected]
    files += [p for p in REPORT.rglob('*') if p.is_file() and p.name!='SHA256_MANIFEST.json' and p.suffix not in {'.db','.lock','.tmp'}]
    prior=ROOT/'SA_VIRAL_BOT_CLOUD_FIRST_DEV_20261027.zip';files.append(prior)
    secrets=secret_values(ROOT)
    for p in files:
        if any(value in p.read_bytes() for value in secrets):raise ValueError('SECRET_SCAN_REFUSED:'+p.name)
    with zipfile.ZipFile(prior) as z:
        for name in z.namelist():
            if any(value in z.read(name) for value in secrets):raise ValueError('PRIOR_ARCHIVE_SECRET_REFUSED')
    write_json(REPORT/'SHA256_MANIFEST.json',{p.relative_to(ROOT).as_posix():file_sha(p) for p in files})
    files.append(REPORT/'SHA256_MANIFEST.json')
    archive=ROOT/'SA_VIRAL_BOT_SOCIAL_EVIDENCE_720P_1080P_DEV_20261027.zip'
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
        for p in files:z.write(p,p.relative_to(ROOT).as_posix())
    with zipfile.ZipFile(archive) as z:
        if z.testzip():raise ValueError('ARCHIVE_CRC_FAILED')
    print(json.dumps({'archive':str(archive),'sha256':file_sha(archive),'files':len(files),'changed_source_files':len(changes),'totals':ledger['totals'],'production_unchanged':not drift}))


if __name__=='__main__':main()
