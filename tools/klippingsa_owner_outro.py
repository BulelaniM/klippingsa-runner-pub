"""Build a disabled-by-default KlippingSA outro preview using owner-supplied music.

No voice synthesis, generated music, network activity or publishing. Original
input media is read-only. Every generated media/report file stays on D:.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from klippingsa_story_paths import Storage


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run(args, timeout=180):
    result = subprocess.run(args, capture_output=True, text=True, encoding='utf-8',
                            errors='replace', timeout=timeout, env=os.environ.copy())
    if result.returncode:
        raise RuntimeError(result.stderr[-1600:])
    return result


def font(size, bold=True):
    return ImageFont.truetype('C:/Windows/Fonts/' + ('arialbd.ttf' if bold else 'arial.ttf'), size)


def centered(draw, value, y, size, color, bold=True):
    f = font(size, bold)
    box = draw.textbbox((0, 0), value, font=f)
    draw.text(((1920 - (box[2] - box[0])) // 2, y), value, font=f, fill=color)


def artwork(path):
    im = Image.new('RGB', (1920, 1080), '#101017')
    d = ImageDraw.Draw(im)
    for y in range(20, 1080, 32):
        for x in range(18, 1920, 32):
            d.ellipse((x, y, x+3, y+3), fill='#20212b')
    d.polygon([(0, 0), (1080, 0), (0, 76)], fill='#ff438f')
    d.polygon([(1420, 0), (1920, 0), (1920, 110)], fill='#ffe044')
    d.polygon([(0, 1040), (460, 1080), (0, 1080)], fill='#ffe044')
    d.polygon([(1510, 1080), (1920, 1000), (1920, 1080)], fill='#ff438f')
    centered(d, 'KLIPPINGSA', 95, 158, 'white')
    centered(d, 'THE CLIPS. THE CHAT.', 278, 48, '#ff79ac')
    # Deliberately empty platform end-screen regions; no fake video previews.
    zones = [[130, 405, 680, 382], [1110, 405, 680, 382]]
    for x, y, w, h in zones:
        d.rounded_rectangle((x, y, x+w, y+h), radius=22, fill='#101017',
                            outline='#4b4c5d', width=3)
    # Small brand accent between the safe spaces, away from all text.
    d.polygon([(976, 455), (906, 575), (953, 575), (923, 690),
               (1020, 545), (972, 545)], fill='#ffe044')
    d.rounded_rectangle((170, 852, 760, 992), radius=32, fill='#ff438f')
    d.rounded_rectangle((850, 852, 1750, 992), radius=32, fill='#ffe044')
    d.text((465, 914), 'LIKE', anchor='mm', font=font(82), fill='#101017')
    d.text((1300, 914), 'SUBSCRIBE', anchor='mm', font=font(82), fill='#101017')
    im.save(path)
    return zones


def loudness(path):
    result = run(['ffmpeg', '-nostdin', '-hide_banner', '-i', str(path), '-vn',
        '-af', 'loudnorm=I=-14:TP=-2:LRA=7:print_format=json', '-f', 'null', '-'])
    matches = re.findall(r'\{\s*"input_i".*?\}', result.stderr, re.S)
    if not matches:
        raise RuntimeError('Loudness measurement unavailable')
    return json.loads(matches[-1])


def build(music=None, duration=9.0, music_start=0.0, duck_db=0, narration=None):
    if not 8 <= duration <= 10 or music_start < 0:
        raise ValueError('Outro must be 8–10 seconds; music start must be non-negative')
    storage = Storage()
    if narration is not None and not 6 <= duck_db <= 12:
        raise ValueError('Narration-relative ducking must be 6–12 dB')
    if duck_db and narration is None:
        raise ValueError('Provide a narration sample to measure the outro level')
    narration_lufs = float(loudness(storage.input(narration))['input_i']) if narration else None
    target_lufs = round(narration_lufs - duck_db, 2) if narration else -14
    if not -40 <= target_lufs <= -10:
        raise ValueError('Narration sample level cannot support the requested outro target')
    base = storage.output('assets/owner_phase/outro')
    os.environ.update({'PYTHONDONTWRITEBYTECODE': '1', 'GIT_OPTIONAL_LOCKS': '0',
        'SA_BOT_NO_UPLOAD': '1', 'SA_BOT_NO_PUBLISH': '1',
        'TEMP': str(storage.output('temp')), 'TMP': str(storage.output('temp'))})
    folder = base / ('build_' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '_' + uuid.uuid4().hex[:8])
    folder.mkdir(parents=True, exist_ok=False)
    candidates = ([Path(music)] if music else [
        Path('C:/Users/Bulel/Documents/Sound Recordings Heavy_Handed.mp4'),
        Path('C:/Users/Bulel/Documents/Sound Recordings/Heavy_Handed.mp4')])
    selected = next((p for p in candidates if p.is_file()), None)
    visual = folder / 'klippingsa_owner_outro_visual.png'
    zones = artwork(visual)
    manifest = {'channel': 'klippingsa', 'status': 'VISUAL_PREVIEW_ONLY_MUSIC_NOT_FOUND',
        'profile': {'enabled': False, 'integration_flag': 'owner_outro.enabled',
                    'build_requires_explicit_cli_flag': '--build'},
        'duration_seconds': duration, 'canvas': [1920, 1080], 'fps': 30,
        'asset_role': 'CHANNEL_OUTRO_NOT_SOURCE_EVIDENCE',
        'visual_path': str(visual), 'visual_sha256': sha(visual),
        'end_screen_safe_regions_xywh': zones,
        'text': ['KLIPPINGSA', 'THE CLIPS. THE CHAT.', 'LIKE', 'SUBSCRIBE'],
        'music_lookup': [{'path': str(p), 'found': p.is_file()} for p in candidates],
        'publish_enabled': False, 'upload_enabled': False,
        'voice_synthesis_performed': False, 'new_music_generation_performed': False,
        'full_audiovisual_approval': 'PENDING'}
    if selected is None:
        manifest['issue'] = 'Supplied Heavy_Handed track not found at explicit checked locations; music not used.'
    else:
        original_sha = sha(selected)
        probe = json.loads(run(['ffprobe', '-v', 'error', '-show_format', '-show_streams',
                              '-of', 'json', str(selected)]).stdout)
        if music_start + duration > float(probe['format']['duration']):
            raise ValueError('Requested music window exceeds supplied track')
        faded = folder / 'provided_music_faded.wav'
        fades = f'afade=t=in:st=0:d=0.3,afade=t=out:st={duration-.4}:d=0.4'
        run(['ffmpeg', '-nostdin', '-n', '-hide_banner', '-loglevel', 'error',
             '-ss', str(music_start), '-i', str(selected), '-t', str(duration), '-vn',
             '-af', fades, '-ar', '48000', '-ac', '2', '-c:a', 'pcm_s24le', str(faded)])
        measured = loudness(faded)
        master = folder / 'provided_music_master.wav'
        norm = (f'loudnorm=I={target_lufs}:TP=-2:LRA=7:'
                f'measured_I={measured["input_i"]}:measured_TP={measured["input_tp"]}:'
                f'measured_LRA={measured["input_lra"]}:measured_thresh={measured["input_thresh"]}:'
                f'offset={measured["target_offset"]}:linear=true:print_format=json')
        run(['ffmpeg', '-nostdin', '-n', '-hide_banner', '-loglevel', 'error', '-i', str(faded),
             '-af', norm, '-ar', '48000', '-ac', '2', '-c:a', 'pcm_s24le', str(master)])
        output = folder / 'klippingsa_owner_outro_1080p.mp4'
        video_fade = f'fade=t=in:st=0:d=0.25,fade=t=out:st={duration-.3}:d=0.3'
        run(['ffmpeg', '-nostdin', '-n', '-hide_banner', '-loglevel', 'error',
             '-loop', '1', '-framerate', '30', '-i', str(visual), '-i', str(master),
             '-t', str(duration), '-vf', video_fade, '-c:v', 'libx264', '-preset', 'fast',
             '-crf', '18', '-pix_fmt', 'yuv420p', '-threads', '2', '-c:a', 'aac', '-b:a', '192k',
             '-ar', '48000', '-color_range', 'tv', '-colorspace', 'bt709', '-color_primaries', 'bt709',
             '-color_trc', 'bt709', '-movflags', '+faststart', str(output)])
        final_measurement = loudness(output)
        if narration_lufs is not None and narration_lufs - float(final_measurement['input_i']) < 6:
            raise ValueError('Encoded outro is less than 6 LU below measured narration')
        peak = float(final_measurement['input_tp'])
        if peak > -1.5:
            raise ValueError(f'Encoded true peak {peak} exceeds -1.5 dBTP; candidate retained for review')
        decode = run(['ffmpeg', '-nostdin', '-v', 'error', '-i', str(output), '-f', 'null', '-'])
        output_probe = json.loads(run(['ffprobe', '-v', 'error', '-show_format', '-show_streams',
                                      '-of', 'json', str(output)]).stdout)
        frames = []
        for at in [.1, .5, 4.5, duration-.5]:
            path = folder / f'review_{at:g}.jpg'
            run(['ffmpeg', '-nostdin', '-n', '-hide_banner', '-loglevel', 'error', '-ss', str(at),
                 '-i', str(output), '-frames:v', '1', str(path)])
            frames.append({'time_seconds': at, 'path': str(path), 'sha256': sha(path)})
        if sha(selected) != original_sha:
            raise ValueError('Original supplied track changed during build')
        manifest.update({'status': 'TECHNICAL_PASS_VISUAL_REVIEW_PENDING', 'path': str(output),
            'sha256': sha(output), 'music': {'status': 'OWNER_SUPPLIED_TRACK_USED_NO_GENERATION',
                'original_path': str(selected), 'original_sha256': original_sha,
                'original_preserved_hash_verified': True, 'source_seconds': [music_start, music_start+duration],
                'fade_in_seconds': .3, 'fade_out_seconds': .4, 'master_path': str(master),
                'master_sha256': sha(master)},
            'video_fade_in_seconds': .25, 'video_fade_out_seconds': .3,
            'encoded_audio_measurement': final_measurement,
            'integrated_lufs': float(final_measurement['input_i']), 'true_peak_dbtp': peak,
            'narration_reference_lufs': narration_lufs, 'outro_target_lufs': target_lufs,
            'narration_minus_outro_lu': (narration_lufs - float(final_measurement['input_i'])
                                         if narration_lufs is not None else None),
            'true_peak_limit_dbtp': -1.5, 'full_decode_returncode': decode.returncode,
            'probe': output_probe, 'review_frames': frames})
    if manifest.get('path'):
        manifest['profile'].update({'channel': 'klippingsa', 'path': manifest['path'],
            'sha256': manifest['sha256'], 'duration_seconds': duration,
            'asset_role': 'CHANNEL_OUTRO_NOT_SOURCE_FOOTAGE',
            'music_status': 'OWNER_SUPPLIED_HEAVY_HANDED_TRACK',
            'voice_synthesis_performed': False})
    (folder / 'owner_outro_profile.disabled.json').write_text(
        json.dumps(manifest['profile'], ensure_ascii=False, indent=2), encoding='utf-8')
    path = folder / 'manifest.json'
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    (base / 'latest_manifest.json').write_text(json.dumps({'manifest_path': str(path),
        'manifest_sha256': sha(path), 'enabled': False}, indent=2), encoding='utf-8')
    print(json.dumps({'status': manifest['status'], 'manifest': str(path),
                      'video': manifest.get('path'), 'true_peak_dbtp': manifest.get('true_peak_dbtp')}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', action='store_true')
    parser.add_argument('--music')
    parser.add_argument('--duration', type=float, default=9)
    parser.add_argument('--music-start', type=float, default=0)
    parser.add_argument('--duck-db', type=float, default=0)
    parser.add_argument('--narration')
    args = parser.parse_args()
    if args.build:
        build(args.music, args.duration, args.music_start, args.duck_db, args.narration)
    else:
        print(json.dumps({'status': 'DISABLED', 'enabled': False, 'required_flag': '--build'}))
