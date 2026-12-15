"""Curated local web-chat analysis bundle; no runtime deployment or provider calls."""
import collections
import datetime
import hashlib
import json
import pathlib
import re
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
REPORT = ROOT / 'reports/documentary_restoration_20261029'
DEST = pathlib.Path('C:/Users/Bulel/Downloads/SA_VIRAL_BOT_WEB_CHATGPT_HANDOFF_2026-10-29.zip')

PATTERNS = [
    r'gsk_[A-Za-z0-9]{25,}',
    r'AIza[A-Za-z0-9_-]{30,}',
    r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----',
    r'''(?i)["'](?:access_token|refresh_token|client_secret|api_key|password)["']\s*:\s*["'][^"'\r\n]{16,}["']''',
    r'''(?i)\b(?:[A-Z_]*API_KEY|NTFY_TOPIC|NTFY_URL)\s*=\s*["'][^"'\r\n]{16,}["']''',
]


def main():
    files = {}
    excluded = []

    def add(source, name):
        source = pathlib.Path(source)
        if not source.is_file():
            excluded.append({'path': name, 'reason': 'not present'})
            return
        if source.suffix.lower() in {'.py', '.ps1', '.md', '.txt', '.json', '.log'}:
            text = source.read_text(encoding='utf-8-sig', errors='replace')
            if any(re.search(pattern, text) for pattern in PATTERNS):
                excluded.append({'path': name, 'reason': 'credential-pattern screen; inspect/redact locally before sharing'})
                return
        files[name] = source

    add(ROOT / 'WEB_CHATGPT_HANDOFF_2026-10-29.md', 'WEB_CHATGPT_HANDOFF_2026-10-29.md')
    for source in ROOT.glob('*.py'):
        add(source, 'code/' + source.name)
    for folder in ('sources', 'newsroom', 'cloud_production', 'tests'):
        for source in (ROOT / folder).glob('*.py'):
            add(source, 'code/' + source.relative_to(ROOT).as_posix())
    for name in ('review_story_proof.py', 'verify_documentary_restoration.py',
                 'package_documentary_review.py', 'preserve_review_accounting.py',
                 'prepare_autonomous_release.py', 'deploy_autonomous_release.py',
                 'finish_visual_proofs.py', 'autonomous_runtime.py',
                 'install_autonomous_schedule.ps1', 'package_web_chatgpt_handoff.py'):
        add(ROOT / 'scripts' / name, 'code/scripts/' + name)
    for relative in (
        'tools/plan_v3_live_sfx_adapter.py',
        'tools/plan_v3_visual_overlay_adapter_v1.py',
        'timebase_consumer_contract_v1/timeline_consumer_contract.py',
    ):
        name = 'work/experiments/plan_v3_editing_director/' + relative
        add(ROOT / name, 'code/' + name)

    report_names = [
        'AUDIT.md', 'NARRATION.md', 'review_evidence.json', 'review_full_qa.json',
        'review_render_metadata.json', 'review_native_plan.json', 'reviewed_narrative.json',
        'visual_licences.json', 'baseline_verified_regression.json',
        'baseline_verified_regression.log', 'baseline_restored.json', 'source_changes.json',
        'final_financial_status.json', 'youtube_accounting_preserved.json',
        'rejected_privacy_final.json', 'gemini_readback.json', 'gemini_readback_refresh.json',
        'master_diagnostic.json', 'master_repair.json', 'network_guard_selftest.json',
    ]
    for name in report_names:
        add(REPORT / name, 'reports/' + name)
    for source in REPORT.glob('auto_bb69f031ddb7540b4521*.jpg'):
        add(source, 'reports/' + source.name)
    add(REPORT / 'Paper_Trail_Maumela_REVIEW.mp4', 'media/Paper_Trail_Maumela_REVIEW.mp4')
    add(REPORT / 'Paper_Trail_Maumela_thumbnail.jpg', 'media/Paper_Trail_Maumela_thumbnail.jpg')
    for source in (REPORT / 'experimental_visual_extension').glob('*.py'):
        add(source, 'experimental_unintegrated/' + source.name)

    downloads = pathlib.Path('C:/Users/Bulel/Downloads')
    documents = {
        pathlib.Path('C:/Users/Bulel/.codex/attachments/422d93c1-2dc1-445a-9f85-6bfa4c7ace5b/Pasted text.txt'):
            'USER_CRITICAL_REGRESSION_MANDATE.md',
        downloads / '# SA VIRAL BOT — AUTHORITATIVE THRE.txt':
            'AUTHORITATIVE_THREE_CHANNEL_SPECIFICATION.txt',
        downloads / 'CODEX_CLOUD_FIRST_EVENT_DRIVEN_THREE_CHANNEL_MASTER_PROMPT_2026-10-27.md':
            'CLOUD_FIRST_MASTER_PROMPT.md',
        downloads / 'CODEX_FINAL_AUTONOMOUS_THREE_CHANNEL_PRODUCTION_QUOTA_AWARE_2026-10-27.md':
            'AUTONOMOUS_QUOTA_SPECIFICATION.md',
        downloads / 'CODEX_PLAN_V3_X_SOCIAL_EVIDENCE_VIRAL_VISUALS_ADDENDUM_2026-10-27_V2_720P_1080P.md':
            'SOCIAL_EVIDENCE_VISUALS_SPECIFICATION.md',
    }
    for source, name in documents.items():
        add(source, 'documents/' + name)

    cfg = json.loads((pathlib.Path('C:/Users/Bulel/sa_viral_bot') / 'config/autonomous_production.json').read_text(encoding='utf-8-sig'))
    channel_snapshot = {}
    for channel, value in cfg.get('channels', {}).items():
        profile = value.get('voice_profile', {})
        spec = profile.get('engines', {}).get('chatterbox', {})
        channel_snapshot[channel] = {
            'youtube_channel_id': value.get('youtube_channel_id'), 'enabled': value.get('enabled'),
            'tts_order': profile.get('tts_order'), 'voice_owner_approved': profile.get('owner_approved'),
            'reference_audio_path': spec.get('reference_audio'), 'model_cache_path': spec.get('model_cache'),
            'snapshot_path': spec.get('snapshot_path'),
        }

    manifest = {
        'purpose': 'Selective analysis handoff, NOT runnable deployment/production backup',
        'created_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'source_root': str(ROOT), 'files': [], 'excluded': excluded,
        'omitted_categories': ['all raw config files', 'OAuth tokens/client secrets', 'API credentials',
                               'SSH keys', 'CLIXML credential stores', 'SQLite databases/backups',
                               'voice references/model weights', 'whole runtime directories'],
        'screening_limit': 'Common credential-pattern screening is not a guarantee; owner should review before upload.',
    }
    starter = '''# Read this first

This is a selective analysis bundle for web ChatGPT. Read WEB_CHATGPT_HANDOFF_2026-10-29.md first, then the current user mandate, channel specification, audit and review evidence.

The actual Windows PC is not accessible from this archive. Code is under code/, evidence under reports/, specifications under documents/, and the current review MP4/thumbnail under media/. experimental_unintegrated/ is preserved work that is NOT active, tested or rendered end-to-end.

The project is NOT finished or live. Production is paused, no new review upload was made, and documentary visual quality remains outstanding. The retained baseline passed 926 tests plus 90 subtests with one skip. Read the exact hashes and limits of that result.

Do not run provider/deployment/scheduler scripts from this archive or present sandbox execution as a PC result. Do not ask for credentials. Prepare focused patches and bounded local-executor instructions.

No raw account config, OAuth tokens, private keys, database backups, voice references or model weights were intentionally included. See MANIFEST.json for any excluded files and screening limitations. The archive is not a complete runnable checkout.

If video playback is unsupported, inspect the included thumbnail/contact sheets and ask the owner for particular rendered frames or observations. Do not claim to have watched a video you could not inspect.
'''
    with zipfile.ZipFile(DEST, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('START_HERE.md', starter)
        archive.writestr('snapshots/channel_configuration_safe_fields.json', json.dumps(channel_snapshot, indent=2))
        for name, source in sorted(files.items()):
            raw = source.read_bytes()
            archive.writestr(name, raw)
            manifest['files'].append({'path': name, 'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()})
        archive.writestr('MANIFEST.json', json.dumps(manifest, indent=2))
    with zipfile.ZipFile(DEST) as archive:
        if archive.testzip() is not None:
            raise RuntimeError('ZIP_INTEGRITY_FAILED')
    (REPORT / 'web_handoff_package_manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    print(json.dumps({'zip': str(DEST), 'size_mb': round(DEST.stat().st_size / 1048576, 2),
                      'files': len(files), 'excluded': len(excluded),
                      'handoff_words': len((ROOT / 'WEB_CHATGPT_HANDOFF_2026-10-29.md').read_text(encoding='utf-8').split()),
                      'integrity': 'PASS'}))


if __name__ == '__main__':
    main()
