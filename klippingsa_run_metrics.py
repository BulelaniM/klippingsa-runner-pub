"""Extract measured review and release fields for KlippingSA's daily receipt."""
import json


def review_metrics(storage, attempts, publication):
    checks = {}
    reviewers = {}
    risks = {}
    revisions = {}
    hard_gates = {}
    queued = False
    for attempt in attempts:
        review = attempt.get('short_review') or attempt.get('source_dialogue_batch') or {}
        key = str(attempt.get('title', ''))
        queued |= bool(review.get('owner_approval_queue'))
        if not review.get('checkpoint_path'):
            continue
        try:
            checkpoint = json.loads(storage.input(review['checkpoint_path']).read_text(encoding='utf-8'))
            if checkpoint.get('channel') != 'klippingsa' or not checkpoint.get('passes'):
                continue
            result = checkpoint['passes'][-1]
        except (OSError, ValueError):
            continue
        revisions[key] = int(checkpoint.get('repair_attempted') is True)
        checks[key], reviewers[key], risks[key] = [], [], []
        hard_gates[key] = {'status': result.get('status'), 'findings': result.get('findings', []), 'checks': []}
        for row in result.get('media', []):
            checks[key].append({field: row[field] for field in ('kind', 'project_id', 'video_sha256',
                'decode_returncode', 'integrated_lufs', 'true_peak_dbtp', 'findings', 'audio_dip_measurements') if field in row})
            review_result = row.get('multimodal_review') or {}
            av = review_result.get('response') or {}
            transcript = review_result.get('transcript_fallback') or {}
            if av.get('model'):
                reviewers[key].append({'model': av['model'], 'basis': av.get('basis'), 'status': review_result.get('status')})
            if transcript.get('provider'):
                reviewers[key].append({'provider': transcript['provider'], 'basis': transcript.get('basis'),
                                       'status': transcript.get('status')})
            if transcript.get('status') in {'LOW_RISK', 'HOLD', 'UNCERTAIN'}:
                risks[key].append(transcript['status'])
            if isinstance(av.get('hard_gate_checks'), dict):
                hard_gates[key]['checks'].append(av['hard_gate_checks'])
    status = (publication or {}).get('status')
    mode = ('scheduled_private' if status == 'SCHEDULED_PRIVATE' else 'verified_public' if status == 'VERIFIED_PUBLIC'
            else 'owner_approval_queue' if queued else 'unpublished')
    return {'deterministic_checks': checks, 'reviewer_provider_used': reviewers, 'risk_level': risks,
            'revision_count': sum(revisions.values()), 'hard_gate_results': hard_gates, 'publish_mode': mode}
