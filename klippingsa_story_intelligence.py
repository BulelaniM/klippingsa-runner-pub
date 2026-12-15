"""Evidence-first KlippingSA story planning. Offline by default; no publishing."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from tools.klippingsa_social_cache import SocialCache, canonical_post

CHANNEL = 'klippingsa'


def _sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _channel(value):
    if value != CHANNEL:
        raise ValueError('Explicit KlippingSA channel required')


def _metadata(source, storage, allow_network):
    url = source.get('original_url') or source.get('source_url')
    if not url:
        return {'status': 'UNAVAILABLE', 'reason': 'No source URL recorded'}
    try:
        canonical = canonical_post(url)
    except ValueError:
        return {'status': 'UNAVAILABLE', 'url': url, 'reason': 'Unsupported/non-public URL adapter'}
    result = {'canonical_url': canonical, 'network_request_performed': False}
    cached = SocialCache(storage).lookup(canonical)
    metadata_path = source.get('metadata_path') or (cached or {}).get('metadata_path')
    obj = None
    if metadata_path:
        path = storage.input(metadata_path)
        expected = source.get('metadata_sha256') or (cached or {}).get('metadata_sha256')
        if not path.is_file() or not expected or _sha(path) != expected:
            return {**result, 'status': 'UNAVAILABLE', 'reason': 'Metadata hash not verified'}
        obj = json.loads(path.read_text(encoding='utf-8'))
        result.update(metadata_path=str(path), metadata_sha256=expected)
    if obj is None and allow_network:
        # Public metadata only: no cookies, credentials, login or media download.
        try:
            import yt_dlp
            with yt_dlp.YoutubeDL({'quiet': True, 'no_warnings': True, 'cachedir': False,
                'skip_download': True, 'noplaylist': True, 'playlistend': 1,
                'socket_timeout': 10, 'retries': 0, 'extractor_retries': 0}) as client:
                obj = client.extract_info(canonical, download=False)
            result['network_request_performed'] = True
        except Exception as exc:
            return {**result, 'status': 'UNAVAILABLE', 'network_request_performed': True,
                    'reason': type(exc).__name__}
    if not isinstance(obj, dict):
        return {**result, 'status': 'UNAVAILABLE', 'reason': 'No cached metadata; network disabled'}
    # Do not persist signed download URLs, browser information or authentication data.
    result.update(status='METADATA_OBSERVED_NOT_CONTENT_AUTHENTICATED',
        title=obj.get('title'), publisher=obj.get('uploader') or obj.get('channel'),
        owner=obj.get('uploader_id') or obj.get('channel_id'), duration=obj.get('duration'),
        upload_date=obj.get('upload_date'), timestamp=obj.get('timestamp'),
        cache_hit=bool(cached))
    return result


def build_story_intelligence(manifest, *, channel, storage, allow_network=False):
    _channel(channel)
    if not isinstance(allow_network, bool):
        raise ValueError('Network opt-in must be an explicit boolean')
    if not isinstance(manifest, dict):
        manifest = json.loads(storage.input(manifest).read_text(encoding='utf-8'))
    _channel(manifest.get('channel'))
    digest = hashlib.sha256(json.dumps(manifest, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    sources, issues, chronology, evidence, connected = [], [], [], [], []
    source_rows = manifest.get('sources') or ([manifest['source']] if manifest.get('source') else [])
    if len(source_rows) > 8 and allow_network:
        raise ValueError('At most eight public metadata probes per story')
    for source in source_rows:
        sid = source.get('source_id')
        record = {'source_id': sid, 'url': source.get('original_url'),
                  'content_truth': 'NOT_ESTABLISHED', 'speaker_identity': 'NOT_INFERRED',
                  'recorded_duration_seconds': source.get('duration_seconds'),
                  'recorded_owner': source.get('owner')}
        try:
            path = storage.input(source.get('path'))
            actual = _sha(path)
            if actual != str(source.get('sha256', '')).lower():
                raise ValueError('Source media hash mismatch')
            record.update(path=str(path), sha256=actual, local_media_status='HASH_VERIFIED')
            transcript = source.get('transcript') or {}
            if transcript:
                tp = storage.input(transcript.get('path'))
                if (_sha(tp) != transcript.get('sha256') or transcript.get('source_sha256') != actual):
                    raise ValueError('Transcript binding mismatch')
                record['transcript'] = {**transcript, 'basis': 'SOURCE_BOUND_TEXT_NOT_TRUTH_OR_IDENTITY_PROOF'}
            record['metadata'] = _metadata(source, storage, allow_network)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            record['local_media_status'] = 'UNAVAILABLE_OR_UNVERIFIED'
            record['reason'] = str(exc)[:180]
            issues.append({'code': 'SOURCE_UNVERIFIED', 'source_id': sid, 'message': str(exc)[:180]})
        meta = record.get('metadata', {})
        date = None
        if meta.get('timestamp') is not None:
            date = datetime.fromtimestamp(float(meta['timestamp']), timezone.utc).isoformat()
        elif meta.get('upload_date'):
            date = datetime.strptime(str(meta['upload_date']), '%Y%m%d').date().isoformat()
        elif source.get('posted_at') or source.get('published_at'):
            date = str(source.get('posted_at') or source.get('published_at'))
        if date:
            chronology.append({'date': date, 'kind': 'PUBLICATION_NOT_EVENT_DATE', 'source_id': sid,
                               'basis': meta.get('metadata_sha256') or 'Explicit public metadata probe'})
        sources.append(record)
    known_ids = {row['source_id'] for row in sources}
    for project in manifest.get('projects', []):
        if project.get('channel') not in (None, CHANNEL):
            raise ValueError('Cross-channel project contamination')
        for segment in project.get('segments', []):
            if segment.get('source_id') not in known_ids:
                issues.append({'code': 'UNKNOWN_SOURCE', 'clip_id': segment.get('id')})
            evidence.append({'clip_id': segment.get('id'), 'project': project.get('kind'),
                'role': segment.get('beat_type'), 'source_id': segment.get('source_id'),
                'source_seconds': [segment.get('source_start'), segment.get('source_end')],
                'quote': segment.get('evidence_quote'), 'script': segment.get('text'),
                'quote_basis': segment.get('quote_verification_basis', 'NOT_RECORDED'),
                'audio_listening_verified': segment.get('quote_audio_verified') is True,
                'truth_status': 'ATTRIBUTED_SOURCE_STATEMENT_NOT_INDEPENDENT_FACT'})
            video = (segment.get('visual_layout') or {}).get('supporting_video')
            if isinstance(video, dict) and video.get('enabled'):
                vp = storage.input(video.get('path'))
                if _sha(vp) != video.get('sha256'):
                    raise ValueError('Connected media hash mismatch')
                connected.append({'clip_id': segment.get('id'), 'source_url': video.get('source_url'),
                    'path': str(vp), 'sha256': video['sha256'], 'muted': video.get('muted'),
                    'source_seconds': [video.get('source_start'), video.get('source_end')],
                    'meaning': 'Supporting source context, not proof of underlying allegations'})
    participants = []
    for person in manifest.get('participants', []):
        ids = person.get('source_ids', [])
        verified = (person.get('identity_verified') is True and person.get('verification_basis')
                    and ids and all(s in known_ids for s in ids))
        participants.append({'declared_name': person.get('name'), 'role': person.get('role'),
            'source_ids': ids, 'identity_status': 'EXPLICIT_SOURCE_RECORD' if verified else 'UNVERIFIED_DECLARATION',
            'verification_basis': person.get('verification_basis'), 'face_identity_inferred': False})
    if not participants:
        participants = [{'role': 'Source speakers / offscreen caller / visible reaction participants',
                         'identity_status': 'NOT_INDEPENDENTLY_IDENTIFIED', 'face_identity_inferred': False}]
    found_reply = any(row['clip_id'] == 'CALL-EXTENDED-REPLY' for row in evidence)
    chronology.sort(key=lambda row: row['date'])
    plan = {'schema': 'klippingsa.story_intelligence.v1', 'channel': CHANNEL,
        'status': 'HOLD' if issues else 'PLANNED_EDITORIAL_REVIEW_REQUIRED', 'manifest_sha256': digest,
        'participants': participants, 'sources': sources, 'evidence': evidence, 'chronology': chronology,
        'latest_known': {'basis': 'LATEST_RECORDED_PUBLICATION_ONLY_NOT_LIVE_WORLD_STATE',
                         'record': chronology[-1] if chronology else None},
        'connected_media': connected,
        'receipt_requests': (manifest.get('supporting_receipts') or {}).get('requests', [])
            if isinstance(manifest.get('supporting_receipts'), dict) else [],
        'editorial_policy': {'wit_fraction': .35, 'identity_policy': 'SEPARATE_FROM_EDITORIAL_TONE',
            'wit_targets': 'Situation and transitions; never invent intent, facts, ridicule or guilt',
            'narrator': 'Mandatory owner identity admission is a separate fail-closed gate'},
        'planned_story': {'first': [e for e in evidence if e['role'] == 'hook'],
            'middle': [e for e in evidence if e['role'] in ('context', 'receipt', 'escalation')],
            'response': [e for e in evidence if 'REPLY' in str(e['clip_id']) or 'DENIAL' in str(e['clip_id'])],
            'open_question': 'Longer excerpt includes an attributed reply; full original program context remains unverified.'
                if found_reply else 'Check whether a relevant reply exists beyond the selected excerpt.'},
        'issues': issues, 'network_enabled': allow_network, 'publish_enabled': False, 'upload_enabled': False}
    # Bind the complete plan, including normalized metadata, so a corrected
    # chronology cannot overwrite an earlier hash-bound research receipt.
    plan_digest = hashlib.sha256(json.dumps(plan, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()
    target = storage.output('research/story_intelligence') / (plan_digest[:20] + '.json')
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding='utf-8')
    return {**plan, 'report_path': str(target), 'report_sha256': _sha(target)}
