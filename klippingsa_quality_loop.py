"""Bounded actual-media KlippingSA review with one admitted repair at most.

The multimodal callback receives real MP4 and extracted WAV paths/hashes. It
must bind observations to both, not rate a script. Missing owner identity or
unknown rubric scores hold release. This module never provisions compute.
"""
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
from time import monotonic
import uuid

from klippingsa_daily_slots import remaining_timeout

CHANNEL = 'klippingsa'
MODEL = 'Qwen/Qwen3-TTS-12Hz-1.7B-Base'
WEIGHTS = dict(zip('ABCDEFG', (20, 20, 15, 15, 15, 10, 5)))
RUBRIC_LABELS = dict(zip('ABCDEFG', (
    'Story coherence and context', 'Hook, pacing and entertainment',
    'Voice identity and narration', 'Footage relevance and factual integrity',
    'Visual editing and transitions', 'Sound and music', 'Branding and outro')))
REVIEWER_OUTAGES = frozenset({
    'FREE_MULTIMODAL_PROVIDER_PAYMENT_REQUIRED',
    'FREE_MULTIMODAL_PROVIDER_UNAVAILABLE',
    'FREE_MULTIMODAL_CREDENTIAL_UNAVAILABLE',
    'FLASH_GE3_MODEL_UNAVAILABLE',
})
TRANSCRIPT_RISK_HOLD = 'TRANSCRIPT_FALLBACK_RISK_NOT_CLEARED'
HARD_CHECKS = (
    "speaker_and_footage_attribution", "source_audio_and_caption_fidelity",
    "allegation_attribution", "context_accuracy", "privacy",
)


def receipt_flow(receipt, *, soft_style=False):
    checks = receipt.get("post_render_flow_and_style")
    if not isinstance(checks, list) or not checks:
        return False, []
    if receipt.get("status") == "PASS" and all(row.get("status") == "PASS" for row in checks):
        return True, []
    held = [row for row in checks if row.get("status") != "PASS"]
    if soft_style and receipt.get("status") == "HOLD" and held and all(
        row.get("status") == "HOLD" and row.get("issues") and
        all(issue.get("code") == "STYLE_DISTANCE_OUT_OF_RANGE" for issue in row["issues"]) for row in held
    ):
        return True, [issue for row in held for issue in row["issues"]]
    return False, []


def _sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _save(path, obj):
    _save_text(path, json.dumps(obj, ensure_ascii=False, indent=2))


def _save_text(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name('.' + uuid.uuid4().hex + '.tmp')
    try:
        temporary.write_text(content, encoding='utf-8', newline='\n')
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _record_quality_ticket(storage, result, review_path):
    path = storage.output('tickets/quality_backlog.jsonl')
    path.parent.mkdir(parents=True, exist_ok=True)
    ticket_id = result['receipt_sha256']
    ticket = {'ticket_id': ticket_id, 'channel': CHANNEL, 'created_at': datetime.now(timezone.utc).isoformat(),
              'receipt_path': result['receipt_path'], 'receipt_sha256': ticket_id, 'review_path': str(review_path),
              'improvements': result['improvements']}
    # Hold a separate file open so the JSONL itself can be atomically replaced.
    with path.with_suffix('.lock').open('a+b') as lock:
        if os.name == 'nt':
            import msvcrt

            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX)
        prior = path.read_text(encoding='utf-8') if path.exists() else ''
        rows = (json.loads(line) for line in prior.split('\n') if line.strip())
        if not any(isinstance(row, dict) and row.get('ticket_id') == ticket_id for row in rows):
            new_line = json.dumps(ticket, ensure_ascii=False) + '\n'
            _save_text(path, (prior.rstrip('\n') + '\n' if prior else '') + new_line)
    return {'path': str(path), 'ticket_id': ticket_id}


def _cmd(args, timeout=240):
    env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1', 'GIT_OPTIONAL_LOCKS': '0',
           'SA_BOT_NO_UPLOAD': '1', 'SA_BOT_NO_PUBLISH': '1'}
    return subprocess.run(args, capture_output=True, text=True, encoding='utf-8',
                          errors='replace', timeout=timeout, env=env)


def _events(log, event, duration):
    result = []
    if event == 'black':
        for a, b, length in re.findall(r'black_start:([\d.]+) black_end:([\d.]+) black_duration:([\d.]+)', log):
            if float(length) >= .5:
                result.append((float(a), float(b)))
    else:
        starts = [float(x) for x in re.findall(event + r'_start[:=]\s*([\d.]+)', log)]
        ends = [float(x) for x in re.findall(event + r'_end[:=]\s*([\d.]+)', log)]
        for i, start in enumerate(starts):
            end = next((v for v in ends if v >= start), duration)
            if end - start >= (2 if event == 'freeze' else 1.2):
                result.append((start, end))
    return result


def _verified_brand_ranges(media, storage):
    segments = media.get('segment_renders') or []
    durations = media.get('concat_duration_directives_seconds') or []
    if len(segments) != len(durations):
        return []
    elapsed = 0.0
    ranges = []
    for segment, duration in zip(segments, durations, strict=True):
        if not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration <= 0:
            return []
        if segment.get('segment_id') in {'KLIPPINGSA-BUMPER', 'KLIPPINGSA-OUTRO'}:
            try:
                original = storage.input(segment['path'])
                if original.name in {'long_bumper.mkv', 'long_outro.mkv'} and _sha(original) == segment['sha256']:
                    ranges.append((elapsed, elapsed + duration))
            except (KeyError, OSError, ValueError):
                pass
        elapsed += duration
    return ranges


def _technical(media, storage, out, *, deadline=None):
    path = storage.input(media['path'])
    actual = _sha(path)
    if actual != media.get('sha256'):
        raise ValueError('RENDER_HASH_MISMATCH')
    kind = media.get('kind')
    if kind not in ('long', 'short'):
        raise ValueError('Unknown rendered format')
    findings = []
    def run(command):
        return _cmd(command, timeout=remaining_timeout(deadline, 240))

    probe_result = run(['ffprobe', '-v', 'error', '-show_format', '-show_streams', '-of', 'json', str(path)])
    if probe_result.returncode:
        raise ValueError('Actual render probe failed')
    probe = json.loads(probe_result.stdout)
    duration = float(probe['format']['duration'])
    video = next(s for s in probe['streams'] if s['codec_type'] == 'video')
    if not any(s['codec_type'] == 'audio' for s in probe['streams']):
        raise ValueError('Actual render has no audio')
    allowed = {(1920, 1080), (1280, 720)} if kind == 'long' else {(1080, 1920)}
    if (video['width'], video['height']) not in allowed:
        findings.append({'id': kind + ':format', 'code': 'DELIVERY_DIMENSIONS', 'severity': 'major',
                         'start': 0, 'end': duration})
    decode = run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-threads', '1', '-i', str(path), '-f', 'null', '-'])
    if decode.returncode:
        findings.append({'id': kind + ':decode', 'code': 'FULL_DECODE_FAILED', 'severity': 'critical',
                         'start': 0, 'end': duration})
    audio = out / (kind + '_actual_audio.wav')
    extraction = run(['ffmpeg', '-nostdin', '-n', '-v', 'error', '-i', str(path), '-vn',
                       '-ar', '48000', '-ac', '2', '-c:a', 'pcm_s16le', str(audio)])
    if extraction.returncode:
        raise ValueError('Actual audio extraction failed')
    dip_measurements = None
    if 'expected_output_audio_dips' in media:
        from klippingsa_audio_dips import check_rendered_dips

        dip_measurements = check_rendered_dips(audio, media['expected_output_audio_dips'])
        for i, row in enumerate(dip_measurements):
            if row['status'] == 'HOLD':
                findings.append({**row, 'id': f'{kind}:audio_dip:{i}', 'code': 'PROFANITY_DIP_NOT_SILENCED',
                                 'severity': 'major'})
    measure = run(['ffmpeg', '-nostdin', '-hide_banner', '-threads', '1', '-i', str(path), '-vn',
        '-af', 'loudnorm=I=-14:TP=-1.5:LRA=7:print_format=json', '-f', 'null', '-'])
    blocks = re.findall(r'\{\s*"input_i".*?\}', measure.stderr, re.S)
    if measure.returncode or not blocks:
        raise ValueError('Actual loudness measurement unavailable')
    loud = json.loads(blocks[-1])
    integrated, peak = float(loud['input_i']), float(loud['input_tp'])
    finite = math.isfinite(integrated) and math.isfinite(peak)
    if not finite or abs(integrated + 14) > 1 or peak > -1.5:
        findings.append({'id': kind + ':loudness', 'code': 'AUDIO_LEVEL_OUT_OF_SPEC', 'severity': 'major',
                         'start': 0, 'end': duration,
                         'integrated_lufs': integrated if math.isfinite(integrated) else None,
                         'true_peak_dbtp': peak if math.isfinite(peak) else None})
    detect = run(['ffmpeg', '-nostdin', '-hide_banner', '-threads', '1', '-filter_threads', '1',
        '-i', str(path), '-vf', 'blackdetect=d=0.5:pix_th=0.10,freezedetect=n=-60dB:d=2',
        '-af', 'silencedetect=noise=-45dB:d=1.2', '-f', 'null', '-'])
    (out / (kind + '_ffmpeg_checks.log')).write_text(detect.stderr, encoding='utf-8')
    if detect.returncode:
        findings.append({'id': kind + ':detector', 'code': 'DETECTOR_FAILED', 'severity': 'major',
                         'start': 0, 'end': duration})
    brand_ranges = _verified_brand_ranges(media, storage)
    authored_intervals = []
    for event in ('black', 'freeze', 'silence'):
        for i, (start, end) in enumerate(_events(detect.stderr, event, duration)):
            if event in ('freeze', 'silence') and any(a - .06 <= start and end <= b + .06 for a, b in brand_ranges):
                authored_intervals.append({'event': event, 'start': start, 'end': end, 'basis': 'VERIFIED_BRAND_MEDIA'})
                continue
            findings.append({'id': f'{kind}:{event}:{i}', 'code': event.upper() + '_INTERVAL',
                'severity': 'major', 'start': start, 'end': end,
                'needs_context': event in ('freeze', 'silence')})
    return {'kind': kind, 'video_path': str(path), 'video_sha256': actual,
        'audio_path': str(audio), 'audio_sha256': _sha(audio), 'duration_seconds': duration,
        'decode_returncode': decode.returncode,
        'integrated_lufs': integrated if math.isfinite(integrated) else None,
        'true_peak_dbtp': peak if math.isfinite(peak) else None,
        'findings': findings, 'authored_brand_intervals': authored_intervals,
        'audio_dip_measurements': dip_measurements, 'probe': probe}


def _review_av(media, reviewer, *, soft_polish=False, deadline=None):
    unknown = {key: {'score': None, 'maximum': weight, 'label': RUBRIC_LABELS[key]} for key, weight in WEIGHTS.items()}
    if reviewer is None:
        return {'status': 'HOLD', 'reason': 'ACTUAL_MULTIMODAL_REVIEW_UNAVAILABLE', 'rubric': unknown}
    payload = {key: media[key] for key in ('kind', 'video_path', 'video_sha256', 'audio_path',
                                         'audio_sha256', 'duration_seconds', 'findings')}
    if media.get('thumbnail_path'):
        payload['thumbnail_path'] = media['thumbnail_path']
    if media.get('editorial_brief'):
        payload['editorial_brief'] = media['editorial_brief']
    payload.update(channel=CHANNEL, required_review_basis='actual_audio_video',
                   rubric_maxima=WEIGHTS, rubric_labels=RUBRIC_LABELS, unknown_scores_must_be_none=True)
    if soft_polish:
        payload["required_hard_checks"] = HARD_CHECKS
    if deadline is not None:
        remaining_timeout(deadline, 120)
        payload["review_deadline"] = deadline
    response = reviewer(payload)
    remaining_timeout(deadline, 120)
    if isinstance(response, dict) and response.get('status') == 'HOLD':
        reason = response.get('reason')
        if 'transcript_fallback' in response and (reason in REVIEWER_OUTAGES or reason == TRANSCRIPT_RISK_HOLD):
            return {**response, 'rubric': unknown}
        statuses = {item.get('status') for item in response.get('attempts', []) if isinstance(item, dict)}
        if 'HTTP_402' in statuses:
            return {'status': 'HOLD', 'reason': 'FREE_MULTIMODAL_PROVIDER_PAYMENT_REQUIRED', 'rubric': unknown}
        if reason in REVIEWER_OUTAGES:
            return {'status': 'HOLD', 'reason': reason, 'rubric': unknown, 'attempts': response.get('attempts', [])}
    if (not isinstance(response, dict) or response.get('video_sha256') != media['video_sha256']
            or response.get('audio_sha256') != media['audio_sha256']
            or response.get('video_observed') is not True or response.get('audio_observed') is not True
            or response.get('basis') != 'actual_audio_video' or not response.get('model')):
        return {'status': 'HOLD', 'reason': 'REVIEW_NOT_BOUND_TO_ACTUAL_AUDIO_VIDEO', 'rubric': unknown}
    observations = response.get('observations')
    if not isinstance(observations, list) or not observations:
        return {'status': 'HOLD', 'reason': 'TIMESTAMPED_OBSERVATIONS_REQUIRED', 'rubric': unknown}
    for observation in observations:
        try:
            a, b = float(observation['start']), float(observation['end'])
            if not math.isfinite(a+b) or not 0 <= a < b <= media['duration_seconds'] + .05 or not observation.get('text'):
                raise ValueError()
        except (KeyError, TypeError, ValueError):
            return {'status': 'HOLD', 'reason': 'INVALID_OBSERVATION_TIMESTAMP', 'rubric': unknown}
    rubric, total = {}, 0
    for key, maximum in WEIGHTS.items():
        value = (response.get('scores') or {}).get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= maximum:
            value = None
        rubric[key] = {'score': value, 'maximum': maximum,
                       'label': RUBRIC_LABELS[key]}
        if value is not None:
            total += value
    complete = all(row['score'] is not None for row in rubric.values())
    quality_passed = (complete and total >= 85 and all(row['score'] >= row['maximum'] * .7 for row in rubric.values())
        and response.get('status') == 'PASS' and not response.get('hard_gate_failures')
        and not any(o.get('severity') in ('critical', 'major') for o in observations))
    hard_checks = response.get("hard_gate_checks")
    independent_hard_pass = (soft_polish and response.get("hard_gate_failures") == []
                             and isinstance(hard_checks, dict)
                             and all(hard_checks.get(check) == "PASS" for check in HARD_CHECKS)
                             and not any(o.get("severity") == "critical" for o in observations))
    harsh_gate = os.environ.get('SA_BOT_KLIPPINGSA_HARSH_AV_GATE') == '1'
    try:
        harsh_min = max(60, min(95, int(float(os.environ.get('SA_BOT_KLIPPINGSA_HARSH_AV_MIN_SCORE') or 80))))
    except (TypeError, ValueError):
        harsh_min = 80
    status_ok = (response.get('status') == 'PASS') or (
        harsh_min < 80
        and complete
        and response.get('status') == 'HOLD'
        and all(row['score'] >= row['maximum'] * .65 for row in rubric.values())
    )
    harsh_quality_ok = (complete and total >= harsh_min and status_ok
                        and not any(o.get('severity') in ('critical', 'major') for o in observations))
    passed = ((independent_hard_pass and harsh_quality_ok) if (soft_polish and harsh_gate)
              else (independent_hard_pass if soft_polish else quality_passed))
    return {'status': 'PASS' if passed else 'HOLD', 'rubric': rubric, 'total': total if complete else None,
            'observations': observations, 'response': response,
            'model_used': response.get('model_used') or response.get('model'),
            'benchmark_used': response.get('benchmark_used'),
            'polish_notes_only': bool(independent_hard_pass and not quality_passed),
            'context_resolutions': response.get('context_resolutions', [])}


def _owner(receipt):
    if receipt.get("source_dialogue_profile") is True:
        return {"status": "PASS", "code": "SOURCE_DIALOGUE_NO_OWNER_NARRATION"}
    if (receipt.get('independent_source_audio') is True
            and [item.get('kind') for item in receipt.get('rendered', [])] == ['short']):
        return {'status': 'PASS', 'code': 'OWNER_IDENTITY_NOT_REQUIRED_FOR_SOURCE_AUDIO'}
    proof = receipt.get('owner_voice_verification') or {}
    valid = (proof.get('status') == 'PASS' and proof.get('channel') == CHANNEL
        and proof.get('model') == MODEL and proof.get('identity_verified') is True
        and re.fullmatch(r'[0-9a-fA-F]{64}', str(proof.get('reference_sha256', '')))
        and proof.get('assessment_method') in ('owner_listening', 'model_audio_identity'))
    return {'status': 'PASS' if valid else 'HOLD', 'code': 'OWNER_IDENTITY_VERIFICATION',
            'reason': 'Actual identity assessment required; model provenance/transcript PASS is insufficient',
            'proof': proof}


def _admit(admission, request):
    value = admission(request) if callable(admission) else admission
    if (not isinstance(value, dict) or value.get('status') != 'ADMIT_INCLUDED_CREDITS'
            or value.get('channel') != CHANNEL or value.get('paid_usage_authorized') is not False
            or value.get('retries') != 0 or value.get('maximum_containers') != 1
            or isinstance(value.get('seconds_limit'), bool)
            or not isinstance(value.get('seconds_limit'), (int, float))
            or not 0 < value['seconds_limit'] <= 900):
        raise ValueError('FRESH_BOUNDED_FREE_RESOURCE_ADMISSION_REQUIRED')
    return value


def review_render(receipt_path, *, channel, storage, multimodal_reviewer=None, max_passes=2,
                  repair_callback=None, resource_admission=None, soft_style=False, budget_seconds=None):
    """Review real media; HOLD is the default when any required evidence is missing.

    reviewer(payload) must actually inspect payload.video_path and audio_path and
    return their SHA256s, basis='actual_audio_video', model, video_observed and
    audio_observed booleans, observations[{start,end,text,severity}], scores A–G.
    Optional context_resolutions are finding IDs and can resolve only measured
    freeze/silence intervals, never failed levels/decode/dimensions/legacy gates.

    owner_voice_verification must include an actual identity assessment_method
    ('owner_listening' or 'model_audio_identity'), not merely transcription PASS.
    repair_callback(request) returns a new receipt_path. Its admission must be
    the bounded no-cash ADMIT_INCLUDED_CREDITS record. Reservation is checkpointed
    before the callback; an uncertain renderer outcome is never retried here.
    """
    if channel != CHANNEL:
        raise ValueError('Explicit KlippingSA channel required')
    if isinstance(max_passes, bool) or max_passes not in (1, 2):
        raise ValueError('At most two review passes and one repair are allowed')
    deadline = monotonic() + budget_seconds if budget_seconds is not None else None
    initial = storage.input(receipt_path)
    initial_sha = _sha(initial)
    base = storage.output('reports/quality_loop') / initial_sha[:20]
    base.mkdir(parents=True, exist_ok=True)
    checkpoint = base / 'checkpoint.json'
    state = json.loads(checkpoint.read_text(encoding='utf-8')) if checkpoint.exists() else {
        'channel': CHANNEL, 'initial_receipt_sha256': initial_sha, 'max_passes': max_passes,
        'current_receipt_path': str(initial), 'passes': [], 'repair_attempted': False}
    if state.get('channel') != CHANNEL or state.get('initial_receipt_sha256') != initial_sha:
        raise ValueError('Quality checkpoint binding mismatch')
    limit = min(max_passes, state['max_passes'])
    # Every resumed result revalidates the actual media and extracted audio bytes.
    for prior in state['passes']:
        for media in prior.get('media', []):
            if _sha(storage.input(media['video_path'])) != media['video_sha256'] or _sha(storage.input(media['audio_path'])) != media['audio_sha256']:
                raise ValueError('Previously reviewed media changed; no cached approval is reusable')

    def repair(prior):
        if not repair_callback or state['repair_attempted'] or len(state['passes']) >= limit:
            return False
        remaining_timeout(deadline, 1)
        request = {'channel': CHANNEL, 'receipt_path': state['current_receipt_path'],
                   'review': prior, 'maximum_rerenders': 1, 'paid_usage_authorized': False}
        admitted = _admit(resource_admission, request)
        state['repair_attempted'] = True  # Persist before invoking any external renderer.
        state['repair_admission'] = admitted
        state['repair_state'] = 'RESERVED_NO_AUTOMATIC_RETRY'
        _save(checkpoint, state)
        revised = repair_callback({**request, 'admission': admitted})
        revised = revised.get('receipt_path') if isinstance(revised, dict) else revised
        state['current_receipt_path'] = str(storage.input(revised))
        state['repair_state'] = 'RETURNED'
        _save(checkpoint, state)
        return True

    last = state['passes'][-1] if state['passes'] else None
    if state.get('repair_state') == 'RESERVED_NO_AUTOMATIC_RETRY':
        return {**(last or {}), 'channel': CHANNEL, 'status': 'HOLD', 'release_approved': False,
                'repair_error': 'REPAIR_OUTCOME_UNKNOWN_NO_AUTOMATIC_RETRY',
                'checkpoint_path': str(checkpoint), 'publish_enabled': False, 'upload_enabled': False}
    if last and last['status'] == 'PASS':
        return {**last, 'checkpoint_path': str(checkpoint), 'resumed': True}
    if last and repair_callback:
        try:
            repair(last)
        except Exception as exc:
            return {**last, 'status': 'HOLD', 'repair_error': type(exc).__name__ + ': ' + str(exc)[:200],
                    'checkpoint_path': str(checkpoint)}
    while len(state['passes']) < limit:
        source = storage.input(state['current_receipt_path'])
        receipt = json.loads(source.read_text(encoding='utf-8'))
        findings, media_rows = [], []
        if receipt.get('channel') != CHANNEL:
            findings.append({'code': 'RECEIPT_CHANNEL_NOT_VERIFIED', 'severity': 'major'})
        flow_ok, improvements = receipt_flow(receipt, soft_style=soft_style)
        if not flow_ok:
            findings.append({'code': 'EXISTING_STRICTER_GATE_NOT_PASS', 'severity': 'major'})
        owner = _owner(receipt)
        if owner['status'] != 'PASS':
            findings.append({'code': 'OWNER_IDENTITY_PENDING', 'severity': 'major'})
        folder = base / ('pass_' + str(len(state['passes']) + 1) + '_' + uuid.uuid4().hex[:8])
        folder.mkdir()
        for media in receipt.get('rendered', []):
            try:
                media_folder = folder
                if media.get('project_id') == 'short_2':
                    media_folder = folder / 'short_2'
                    media_folder.mkdir(exist_ok=True)
                actual = _technical(media, storage, media_folder, **({'deadline': deadline} if deadline else {}))
                if media.get('project_id'):
                    actual['project_id'] = media['project_id']
                thumb_rec = receipt.get('thumbnail')
                if media.get('kind') == 'long' and isinstance(thumb_rec, dict) and thumb_rec.get('path'):
                    actual['thumbnail_path'] = thumb_rec['path']
                if media.get('kind') == 'long' and isinstance(receipt.get('editorial_brief'), dict):
                    actual['editorial_brief'] = receipt['editorial_brief']
                media_rows.append(actual)
                if any(not issue.get('needs_context') for issue in actual['findings']):
                    findings.extend(actual['findings'])
                    actual['multimodal_review'] = {
                        'status': 'SKIPPED', 'reason': 'DETERMINISTIC_MEDIA_GATE_FAILED'}
                    continue
                reviewed = _review_av(actual, multimodal_reviewer, soft_polish=soft_style, deadline=deadline)
                actual['multimodal_review'] = reviewed
                if reviewed.get("polish_notes_only"):
                    improvements.append({"code": "AV_POLISH_NOTES", "kind": actual["kind"],
                                         "project_id": actual.get("project_id"),
                                         "video_sha256": actual["video_sha256"],
                                         "observations": reviewed["observations"]})
                resolved = set(reviewed.get('context_resolutions', [])) if reviewed['status'] == 'PASS' else set()
                for issue in actual['findings']:
                    if not (issue.get('needs_context') and issue['id'] in resolved):
                        findings.append(issue)
                if reviewed['status'] != 'PASS':
                    findings.append({'code': reviewed.get('reason', 'MULTIMODAL_RUBRIC_NOT_PASS'), 'severity': 'major', 'kind': actual['kind']})
            except (TimeoutError, subprocess.TimeoutExpired):
                findings.append({'code': 'REVIEW_STAGE_TIMEOUT', 'severity': 'major'})
                break
            except Exception as exc:
                findings.append({'code': 'ACTUAL_MEDIA_CHECK_FAILED', 'severity': 'major',
                                 'message': type(exc).__name__ + ': ' + str(exc)[:180]})
        if not media_rows:
            findings.append({'code': 'NO_ACTUAL_RENDERED_MEDIA', 'severity': 'critical'})
        result = {'channel': CHANNEL, 'status': 'PASS' if not findings else 'HOLD',
            'pass_number': len(state['passes']) + 1, 'receipt_path': str(source),
            'receipt_sha256': _sha(source), 'media': media_rows, 'findings': findings,
            'improvements': improvements,
            'owner_voice_verification': owner, 'rubric_weights': WEIGHTS,
            'release_approved': not findings, 'publish_enabled': False, 'upload_enabled': False,
            'full_review_basis': 'Actual MP4 decode/measurements and hash-bound audiovisual callback required'}
        if receipt.get('channel') == CHANNEL:
            held_media = []
            for actual in media_rows:
                av = actual.get('multimodal_review') or {}
                if av.get('reason') == TRANSCRIPT_RISK_HOLD:
                    fallback = av['transcript_fallback']
                    held_media.append({**{key: actual[key] for key in ('kind', 'video_path', 'video_sha256', 'audio_sha256')},
                                       'transcript_verdict': fallback['status'],
                                       'transcript_sha256': fallback.get('transcript_sha256')})
            if held_media:
                try:
                    queue_path = storage.output(f"queue/owner_approval/{result['receipt_sha256']}.json")
                    if not queue_path.exists():
                        _save(queue_path, {'channel': CHANNEL, 'status': 'PENDING_OWNER_REVIEW',
                            'reason': TRANSCRIPT_RISK_HOLD, 'receipt_path': result['receipt_path'],
                            'receipt_sha256': result['receipt_sha256'], 'media': held_media})
                    result['owner_approval_queue'] = str(queue_path)
                except OSError as exc:
                    result['owner_approval_queue_error'] = type(exc).__name__
        review_path = folder / 'review.json'
        _save(review_path, result)
        if result['release_approved'] and improvements:
            try:
                ticket = _record_quality_ticket(storage, result, review_path)
                result['soft_tickets_logged'] = [ticket]
            except (OSError, ValueError) as exc:
                result['quality_backlog_error'] = type(exc).__name__
            _save(review_path, result)
        state['passes'].append(result)
        _save(checkpoint, state)
        last = result
        if result['status'] == 'PASS':
            break
        try:
            if not repair(result):
                break
        except Exception as exc:
            last = {**result, 'repair_error': type(exc).__name__ + ': ' + str(exc)[:200]}
            break
    return {**last, 'checkpoint_path': str(checkpoint), 'repair_attempted': state['repair_attempted'],
            'passes_used': len(state['passes']), 'maximum_passes': limit}
