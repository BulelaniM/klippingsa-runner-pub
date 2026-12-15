"""Compile an unpublished recap from distinct, verified source-audio packages."""
from datetime import date
import os
from pathlib import Path
import subprocess
from uuid import uuid4

from cut_scorer import complete_sentence_spans
from klippingsa_daily_slots import remaining_timeout, write_checkpoint
from newsroom.common import file_sha


def plan_recap(packages):
    """Select complete source sentences and order the stories by source date."""
    choices = []
    seen = set()
    for path, video_sha, source, clip, _ in packages:
        url = source.get('original_url')
        if not url or url in seen:
            continue
        source_date = date.fromisoformat(source['published_at'][:10])
        start, end = clip['source_start'], clip['source_end']
        transcript = [dict(word, text=word.get('text') or word.get('word')) for word in clip.get('cut_words', [])]
        spans = complete_sentence_spans(transcript, start, end, min_seconds=8, max_seconds=12,
                                        preroll=0, postroll=.08)
        eligible = [span for span in spans if not span['estimated'] and start <= span['start'] < span['end'] <= end]
        if not eligible:
            continue
        chosen = min(eligible, key=lambda span: abs(span['duration'] - 10))
        seen.add(url)
        choices.append({'path': str(path), 'sha256': video_sha, 'source_url': url, 'date': source_date.isoformat(),
                        'publisher': clip['evidence_attribution'], 'spoken_quote': chosen['text'],
                        'topic': source.get('public_title') or source.get('title') or ' '.join(chosen['text'].split()[:6]),
                        'start': round(chosen['start'] - start, 4), 'end': round(chosen['end'] - start, 4)})
    choices = sorted(choices, key=lambda row: (row['date'], row['source_url']))[-4:]
    if len(choices) < 3:
        return []
    duration = sum(row['end'] - row['start'] + 1.5 for row in choices)
    return choices if 30 <= duration <= 55 else []


def render_recap(storage, receipt_paths, *, ffmpeg='ffmpeg', deadline=None):
    """Revalidate candidate proof on disk before composing a real FFmpeg draft."""
    from PIL import Image, ImageDraw

    from klippingsa_short_release import _release_artifacts
    from klippingsa_source_dialogue import _font
    from klippingsa_story_first import master_rendered

    packages = [_release_artifacts(storage, receipt, soft_style=True) for receipt in receipt_paths]
    plan = plan_recap(packages)
    if not plan:
        return {'status': 'RECAP_INSUFFICIENT_VERIFIED_PACKAGES', 'tier': 'T3_RECAP'}
    run = storage.output('renders/recap') / uuid4().hex[:12]
    run.mkdir(parents=True)
    write_checkpoint(run / 'best_so_far.json', {'status': 'VERIFIED_PLAN', 'tier': 'T3_RECAP', 'segments': plan})
    env = {**os.environ, 'SA_BOT_NO_UPLOAD': '1', 'SA_BOT_NO_PUBLISH': '1', 'PYTHONDONTWRITEBYTECODE': '1'}
    common = [ffmpeg, '-nostdin', '-v', 'error', '-n', '-filter_threads', '1', '-filter_complex_threads', '1']
    encoding = ['-r', '30', '-c:v', 'libx264', '-preset', 'veryfast', '-threads', '1', '-pix_fmt', 'yuv420p',
                '-c:a', 'pcm_s16le', '-ac', '2', '-ar', '48000']

    def run_ffmpeg(argv):
        subprocess.run([*common, *argv], check=True, capture_output=True, env=env,
                       timeout=remaining_timeout(deadline, 180))

    shots = []
    for i, item in enumerate(plan, 1):
        source = storage.input(item['path'])
        if file_sha(source) != item['sha256']:
            raise ValueError('Recap input changed after verification')
        image = Image.new('RGB', (1080, 1920), '#142344')
        draw = ImageDraw.Draw(image)
        draw.rectangle((80, 740, 88, 1120), fill='#FFD047')
        draw.text((120, 770), 'TODAY IN SA', font=_font(72), fill='#FFD047')
        draw.text((120, 900), item['publisher'][:33], font=_font(52), fill='white')
        draw.text((120, 990), item['topic'][:33], font=_font(44), fill='white')
        draw.text((120, 1065), item['date'], font=_font(38), fill='white')
        frame, card, shot = (run / f'{i:02d}{suffix}' for suffix in ('.png', '_card.mkv', '_clip.mkv'))
        image.save(frame)
        run_ffmpeg(['-loop', '1', '-framerate', '30', '-i', str(frame), '-f', 'lavfi', '-i',
                    'sine=frequency=110:sample_rate=48000:duration=1.5', '-af',
                    'volume=0.15,afade=t=in:st=0:d=0.15,afade=t=out:st=1.2:d=0.3', '-t', '1.5', *encoding, str(card)])
        run_ffmpeg(['-ss', str(item['start']), '-i', str(source), '-t', str(item['end'] - item['start']),
                    '-vf', 'scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,setsar=1',
                    *encoding, str(shot)])
        shots.extend((card, shot))
    concat = run / 'recap.ffconcat'
    concat.write_text('ffconcat version 1.0\n' + ''.join(f"file '{path.name}'\n" for path in shots), encoding='utf-8')
    output = run / 'short.mp4'
    run_ffmpeg(['-f', 'concat', '-safe', '1', '-i', str(concat), '-c:v', 'copy', '-c:a', 'aac', str(output)])
    mastered = master_rendered(storage.data_root, {'kind': 'short', 'path': str(output)}, ffmpeg=ffmpeg, deadline=deadline)
    if mastered['status'] != 'PASS':
        raise RuntimeError('Recap audio mastering did not pass')
    result = {'channel': 'klippingsa', 'status': 'REVIEW_REQUIRED', 'tier': 'T3_RECAP', 'segments': plan,
              'rendered': [mastered], 'upload_enabled': False, 'publish_enabled': False}
    write_checkpoint(run / 'receipt.json', result)
    return {**result, 'receipt_path': str(run / 'receipt.json')}
