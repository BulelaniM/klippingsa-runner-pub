"""Clone a disabled KlippingSA profile from real, verified owner-voice results.

Data adaptation only: no generation, private reference reads, render or upload.
"""
import argparse
import copy
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from klippingsa_story_paths import Storage
from klippingsa_owner_voice import MODEL, transcript_check, validate_receipt

CHUNKS = {'context': 'CALL-CONTEXT-NARRATION', 'bridge': 'LATER-RESPONSE-BRIDGE'}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(storage, value):
    path = storage.input(value)
    obj = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(obj, dict):
        raise ValueError('Expected a JSON object')
    return path, obj


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as handle:
        json.dump(obj, handle, ensure_ascii=False, indent=2)


def duration(path):
    result = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
        '-of', 'json', str(path)], capture_output=True, text=True, encoding='utf-8', check=True, timeout=30)
    seconds = float(json.loads(result.stdout)['format']['duration'])
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError('Invalid actual media duration')
    return seconds


def actual_words(chunk, seconds):
    rows = chunk.get('words')
    if rows is None:
        return []
    if not isinstance(rows, list):
        raise ValueError('Generated word timings must be a list')
    result, prior = [], -1.0
    for row in rows:
        start, end = float(row['start']), float(row['end'])
        word = str(row.get('word', row.get('text', ''))).strip()
        if (not word or not math.isfinite(start + end) or not 0 <= start < end <= seconds + .05
                or start < prior):
            raise ValueError('Invalid generated-audio word timing')
        result.append({**row, 'word': word, 'text': word, 'start': start, 'end': end, 'estimated': False})
        prior = start
    if result and transcript_check(chunk['text'], ' '.join(w['word'] for w in result))['status'] != 'PASS':
        raise ValueError('Word timing text does not match generated narration')
    return result


def phrase_start(words):
    tokens = []
    for word in words:
        text = re.sub(r'[^a-z0-9]', '', word['word'].casefold())
        tokens.append('eleventh' if text == '11th' else text)
    for i in range(len(tokens) - 2):
        if tokens[i:i+3] == ['eleventh', 'of', 'november']:
            return words[i]['start']
    return None


def context_camera(segment, seconds):
    layout = segment['visual_layout']
    plan = layout.setdefault('source_crop_plan', {})
    start = float(segment['source_start'])
    split = 15.92 - start
    shots = []
    if split > 0:
        shots.append({'start': 0, 'end': min(seconds, split), 'crop_pixels': [0, 480, 1056, 594]})
    if seconds > max(0, split):
        shots.append({'start': max(0, split), 'end': seconds, 'crop_pixels': [0, 0, 1056, 594]})
    plan.update(enabled=True, source_sha256=segment['source_sha256'] if segment.get('source_sha256')
        else layout['source_sha256'], source_dimensions=[1080, 1920],
        reviewed_source_start=start, reviewed_source_end=start+seconds, shots=shots,
        reviewer='Reused sampled-reviewed ROIs; coverage recalculated at source picture change15.92s; full motion pending',
        geometry_scope='No new full-motion or audiovisual approval')


def build_owner_profile(generation_manifest, *, channel, storage, output_profile='profiles/owner_voice_v1'):
    if channel != 'klippingsa':
        raise ValueError('Explicit KlippingSA channel required')
    generation_path, generated = read(storage, generation_manifest)
    # Accept the successful checkpoint wrapper only by following its explicit result path.
    if generated.get('result_manifest'):
        if generated.get('status') != 'PASS':
            raise ValueError('Owner generation checkpoint is not successful')
        generation_path, generated = read(storage, generated['result_manifest'])
    if (generated.get('channel') != channel or generated.get('model') != MODEL
            or generated.get('status') != 'PASS' or generated.get('paid_api_calls') is not False
            or not re.fullmatch(r'[0-9a-fA-F]{64}', str(generated.get('reference_sha256', '')))):
        raise ValueError('Successful exact Base-model owner generation is required')
    rows = generated.get('chunks')
    if not isinstance(rows, list) or len(rows) != 2 or {v.get('id') for v in rows} != set(CHUNKS):
        raise ValueError('Exactly the context and bridge generation chunks are required')
    base_manifest_path, manifest = read(storage, 'profiles/entertainment_v3/story_manifest.json')
    base_config_path, config = read(storage, 'profiles/entertainment_v3/config.json')
    if manifest.get('channel') != channel or config.get('channel') != channel:
        raise ValueError('Base profile channel mismatch')
    manifest, config = copy.deepcopy(manifest), copy.deepcopy(config)
    call_metadata = storage.input('research/new_source_metadata.json')
    if call_metadata.is_file():
        for source in manifest.get('sources', []):
            if source.get('source_id') == 'RjawHS6bJ7I':
                source.update(metadata_path=str(call_metadata), metadata_sha256=sha(call_metadata))
    response_metadata = storage.input('research/owner_phase_U2dDsitP-bo_metadata.json')
    if response_metadata.is_file():
        for source in manifest.get('sources', []):
            if str(source.get('source_id', '')).startswith('U2dDsitP-bo_'):
                source.update(metadata_path=str(response_metadata), metadata_sha256=sha(response_metadata))
    original_shorts = copy.deepcopy([p for p in manifest['projects'] if p['kind'] == 'short'])
    long = next(p for p in manifest['projects'] if p['kind'] == 'long')
    _, pointer = read(storage, 'assets/owner_phase/outro/latest_manifest.json')
    outro_path, outro = read(storage, pointer['manifest_path'])
    outro_media = storage.input(outro['path'])
    if (sha(outro_path) != pointer.get('manifest_sha256') or sha(outro_media) != outro.get('sha256')
            or outro.get('music', {}).get('status') != 'OWNER_SUPPLIED_TRACK_USED_NO_GENERATION'
            or float(outro.get('true_peak_dbtp', 0)) > -1.5 or not 8 <= duration(outro_media) <= 10):
        raise ValueError('Verified supplied-music outro is required')
    profile = storage.output(output_profile)
    if any((profile / name).exists() for name in ('config.json', 'story_manifest.json')):
        raise FileExistsError('Owner profile already exists; use an explicit new output profile rather than overwrite it')
    prepared, issues = [], []
    policy = {'required': True, 'channel': channel, 'model': MODEL,
              'reference_sha256': generated['reference_sha256']}
    for chunk in rows:
        if (not chunk.get('text') or chunk.get('text_sha256') != hashlib.sha256(chunk['text'].encode('utf-8')).hexdigest()
                or chunk.get('transcript_check', {}).get('status') != 'PASS'
                or transcript_check(chunk['text'], chunk.get('observed_text', ''))['status'] != 'PASS'):
            raise ValueError('Generated chunk exact text / observed ASR must pass: ' + chunk['id'])
        audio = storage.input(generation_path.parent / chunk['file'])
        if sha(audio) != chunk.get('wav_sha256'):
            raise ValueError('Generated WAV hash mismatch')
        seconds = duration(audio)
        words = actual_words(chunk, seconds)
        segment = next(v for v in long['segments'] if v['id'] == CHUNKS[chunk['id']])
        render_seconds = min(float(segment['source_end'])-float(segment['source_start']), seconds+.20)
        if seconds > render_seconds + .02:
            issues.append(chunk['id'] + ': narration exceeds available source window; do not truncate speech')
        receipt = {'channel': channel, 'status': 'PASS', 'model': MODEL,
            'model_revision': generated.get('model_revision'), 'reference_sha256': generated['reference_sha256'],
            'wav_sha256': chunk['wav_sha256'], 'text_sha256': chunk['text_sha256'],
            'transcript_check': chunk['transcript_check'], 'observed_text': chunk['observed_text'],
            'duration_seconds': seconds, 'paid_api_calls': False, 'identity_verified': False,
            'generation_manifest_path': str(generation_path), 'generation_manifest_sha256': sha(generation_path),
            'generated_chunk_id': chunk['id'], 'words': words,
            'identity_note': 'Generation/ASR provenance is not perceptual owner identity approval'}
        receipt_path = profile / 'receipts' / (chunk['id'] + '.qwen.receipt.json')
        segment.update(narration_path=str(audio), narration_sha256=chunk['wav_sha256'],
            narration_text=chunk['text'], narration_text_sha256=chunk['text_sha256'],
            narration_engine='Qwen3TTS', narration_voice='OWNER_REFERENCE_NOT_PRESET', text=chunk['text'],
            narration_receipt_path=str(receipt_path), narration_receipt_sha256='',
            audio_mode='narration_broll_source_muted', narration_word_timings=words,
            narration_word_timing_basis='ACTUAL_GENERATED_AUDIO_ASR_WORDS_NOT_LISTENING_VERIFIED' if words else 'UNAVAILABLE',
            owner_voice={'channel': channel, 'model': MODEL, 'reference_sha256': generated['reference_sha256'],
                'transcript_status': 'PASS', 'identity_verified': False},
            voice_provenance={'model': MODEL, 'model_revision': generated.get('model_revision'),
                'generation_manifest_sha256': sha(generation_path), 'identity_verified': False},
            editorial_note='Owner-reference Qwen3 Base candidate; ASR/text bound, perceptual identity and full audiovisual review pending.')
        if chunk['id'] == 'context':
            context_camera(segment, render_seconds)
        else:
            segment['visual_layout'].pop('source_crop_plan', None)  # Existing native full-frame bridge.
            supporting = segment['visual_layout'].get('supporting_video')
            if supporting:
                social_metadata = storage.input('research/x_ltido_principal_2120445885377380788.json')
                if social_metadata.is_file():
                    supporting.update(metadata_path=str(social_metadata), metadata_sha256=sha(social_metadata))
                onset = phrase_start(words)
                supporting.update(muted=True, source_start=0, source_end=4)
                supporting.pop('output_start', None)
                if onset is None or onset + 4 > render_seconds + .001:
                    supporting.update(enabled=False, alignment_status='ACTUAL_PHRASE_TIMING_UNAVAILABLE')
                    issues.append('bridge: four-second teaser alignment requires actual eleventh-of-November word timing')
                else:
                    supporting.update(enabled=True, output_start=onset,
                        alignment_status='ACTUAL_GENERATED_WORD_ONSET',
                        alignment_phrase='eleventh of November', narration_word_start=onset)
        for section in manifest.get('script', {}).get('sections', []):
            if segment['id'] in section.get('evidence_ids', []):
                section['text'] = chunk['text']
        prepared.append((segment, receipt_path, receipt))
    timeline, cursor = {}, 0.0
    for segment in long['segments']:
        timeline[segment['id']] = cursor
        if segment.get('narration_path'):
            seconds = min(float(segment['source_end'])-float(segment['source_start']),
                          duration(storage.input(segment['narration_path']))+.20)
        else:
            seconds = float(segment['source_end'])-float(segment['source_start'])
        cursor += seconds
    finish = copy.deepcopy(long.get('long_finish') or {})
    finish.update(enabled=True, channel=channel, path=str(outro_media), sha256=outro['sha256'],
        asset_role='CHANNEL_OUTRO_NOT_SOURCE_FOOTAGE', music_status='OWNER_SUPPLIED_HEAVY_HANDED_TRACK',
        vocals_status='SUPPLIED_MUSIC_ONLY_NO_NEW_VOICE_GENERATION', duration_seconds=duration(outro_media),
        chapter_transition_at=[round(timeline[key], 6) for key in (
            'CALL-CONTEXT-NARRATION', 'LATER-RESPONSE-CONTEXT', 'LATER-RESPONSE-CLAIM')] + [round(cursor, 6)])
    long['long_finish'] = finish
    assert [p for p in manifest['projects'] if p['kind'] == 'short'] == original_shorts
    manifest.update(revision='owner_voice_v1', draft_status='OWNER_IDENTITY_AND_FULL_AV_REVIEW_PENDING')
    manifest['owner_voice_verification'] = {'channel': channel, 'model': MODEL,
        'reference_sha256': generated['reference_sha256'], 'identity_verified': False, 'status': 'PENDING'}
    config.update(enabled=False, channel=channel, publish_enabled=False, upload_enabled=False,
        paid_api_calls=False, research_manifest=str(profile/'story_manifest.json'),
        output_root=str(storage.output('renders/owner_voice_v1')), owner_voice_policy=policy)
    config['voice'] = {**config.get('voice', {}), 'long': 'qwen3tts_owner_base', 'long_fallbacks': [],
        'short': 'original_source_audio', 'cloned_voice_enabled': True, 'legacy_cached_voice_enabled': False,
        'allow_network_tts': False}
    profile.mkdir(parents=True, exist_ok=True)
    for segment, path, receipt in prepared:
        save(path, receipt)
        segment['narration_receipt_sha256'] = sha(path)
        validate_receipt(segment, storage, policy)
    save(profile/'story_manifest.json', manifest)
    save(profile/'config.json', config)
    report = {'channel': channel, 'status': 'HOLD' if issues else 'PROFILE_DRAFT_READY',
        'profile_enabled': False, 'config_path': str(profile/'config.json'),
        'manifest_path': str(profile/'story_manifest.json'), 'issues': issues,
        'generation_manifest_path': str(generation_path), 'generation_manifest_sha256': sha(generation_path),
        'base_manifest_sha256': sha(base_manifest_path), 'base_config_sha256': sha(base_config_path),
        'timeline_starts_seconds': timeline, 'story_seconds': cursor,
        'outro_manifest_path': str(outro_path), 'outro_manifest_sha256': sha(outro_path),
        'short_project_unchanged': True, 'source_cuts_unchanged': True,
        'identity_verified': False, 'full_audiovisual_approval': 'PENDING',
        'publish_enabled': False, 'upload_enabled': False}
    save(profile/'owner_profile_build.json', report)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--generation-manifest', required=True)
    parser.add_argument('--channel', required=True)
    parser.add_argument('--output-profile', default='profiles/owner_voice_v1')
    args = parser.parse_args()
    try:
        result = build_owner_profile(args.generation_manifest, channel=args.channel,
            storage=Storage(), output_profile=args.output_profile)
    except Exception as exc:
        result = {'status': 'HOLD', 'error': type(exc).__name__ + ': ' + str(exc)[:240],
                  'publish_enabled': False, 'upload_enabled': False}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result['status'] == 'PROFILE_DRAFT_READY' else 2)
