"""Pillow/FFmpeg broadcast compositor: real multilayer 1080p rendering.

Render modes are explicitly opted into by DEV EDL. No uploading or publishing.
No source frames are synthesized; audio soundbites require provenance and rights.
Source watermark attribution is not deliberately removed. Gambling QR rectangles
must be reviewed and explicitly declared by the operator.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import wave
from fractions import Fraction
from pathlib import Path
from typing import Any

SIZE = (1920, 1080)
SUPPORTED = {'klippingsa', 'paper_trail', 'cold_joburg'}
REFERENCE_PRONUNCIATION = ((r'\bSfiso\b|\bS.fiso\b', 'Sfee-so'),
                           (r'\bL[- ]Tido\b', 'El-Tee-doh'),
                           (r'\bNota\s+Baloyi\b', 'Noh-tah Bah-loh-yee'),
                           (r'\bSAMRO\b', 'Sam-roh'),
                           (r'\bZimasa\b', 'Zee-mah-sah'))
FILLER = ('did not happen in a vacuum', 'calm conversational baseline',
          'volatile conversational pacing', 'hyper-aggressive podcast decorum')


def prepare_narration(text: str) -> tuple[str, str]:
    display = ' '.join(str(text).split())
    speech = display
    for term, replace in REFERENCE_PRONUNCIATION:
        speech = re.sub(term, replace, speech, flags=re.IGNORECASE)
    return display, speech


def check_script(text: str, word_budget: int = 260) -> list[str]:
    problems = []
    if len(text.split()) > word_budget:
        problems.append('SCRIPT_WORD_BUDGET_EXCEEDED')
    problems += ['FILLER:' + x for x in FILLER if x in text.casefold()]
    return problems


def sha(path: Path) -> str:
    s = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            s.update(chunk)
    return s.hexdigest()


def probe(path: Path) -> dict:
    p = subprocess.run(['ffprobe', '-v', 'error', '-show_entries',
                        'format=duration:stream=codec_type,width,height', '-of', 'json', str(path)],
                       capture_output=True, text=True, timeout=30)
    if p.returncode:
        raise RuntimeError('FFPROBE_FAILED:' + p.stderr[-250:])
    return json.loads(p.stdout)


def _probe_av_timing(path: Path) -> dict[str, dict[str, float]]:
    """Read required stream start/duration data without importing optional QC modules."""
    p = subprocess.run(
        ['ffprobe', '-v', 'error', '-show_entries',
         'stream=codec_type,start_time,duration,nb_frames', '-of', 'json', str(path)],
        capture_output=True, text=True, timeout=30,
    )
    if p.returncode:
        raise RuntimeError('AV_SYNC_FFPROBE_FAILED:' + p.stderr[-250:])
    try:
        streams = json.loads(p.stdout).get('streams', [])
        result: dict[str, dict[str, float]] = {}
        for stream in streams:
            kind = stream.get('codec_type')
            if kind not in ('video', 'audio') or kind in result:
                continue
            start = float(stream.get('start_time', 0.0))
            duration = float(stream['duration'])
            if not math.isfinite(start) or not math.isfinite(duration) or duration <= 0:
                raise ValueError('invalid stream timing')
            timing = {'start': start, 'duration': duration, 'end': start + duration}
            if kind == 'video' and stream.get('nb_frames') not in (None, 'N/A'):
                timing['frames'] = int(stream['nb_frames'])
            result[kind] = timing
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise RuntimeError('AV_SYNC_STREAM_TIMING_UNAVAILABLE') from exc
    if 'video' not in result or 'audio' not in result:
        raise RuntimeError('AV_SYNC_REQUIRED_STREAM_MISSING')
    return result


def _count_decoded_video_frames(path: Path) -> int:
    p = subprocess.run(
        ['ffprobe', '-v', 'error', '-count_frames', '-select_streams', 'v:0',
         '-show_entries', 'stream=nb_read_frames', '-of', 'json', str(path)],
        capture_output=True, text=True, timeout=900,
    )
    if p.returncode:
        raise RuntimeError('VIDEO_FRAME_COUNT_PROBE_FAILED:' + p.stderr[-300:])
    try:
        count = int(json.loads(p.stdout)['streams'][0]['nb_read_frames'])
    except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise RuntimeError('VIDEO_FRAME_COUNT_UNAVAILABLE') from exc
    if count <= 0:
        raise RuntimeError('VIDEO_FRAME_COUNT_INVALID')
    return count


def _av_sync_diagnostics(path: Path) -> dict[str, Any]:
    """Compact stream and edge-packet timings for a failed sync assertion."""
    result: dict[str, Any] = {}
    try:
        probe = subprocess.run(
            ['ffprobe', '-v', 'error', '-count_frames', '-show_entries',
             'stream=codec_type,time_base,start_pts,duration_ts,start_time,duration,nb_frames,nb_read_frames,avg_frame_rate,extradata_size',
             '-of', 'json', str(path)],
            capture_output=True, text=True, timeout=120,
        )
        if probe.returncode == 0:
            result['streams'] = json.loads(probe.stdout).get('streams', [])
        for edge, args in (
            ('first_video_packet', ['-select_streams', 'v:0', '-read_intervals', '%+0.1']),
            ('last_video_packet', ['-select_streams', 'v:0', '-sseof', '-0.1', '-read_intervals', '%+0.1']),
        ):
            packet = subprocess.run(
                ['ffprobe', '-v', 'error', *args, '-show_packets',
                 '-show_entries', 'packet=pts_time,dts_time,duration_time', '-of', 'json', str(path)],
                capture_output=True, text=True, timeout=120,
            )
            if packet.returncode == 0:
                packets = json.loads(packet.stdout).get('packets', [])
                result[edge] = packets[:1] if edge.startswith('first') else packets[-1:]
    except Exception as exc:
        result['diagnostic_error'] = type(exc).__name__
    return result


def _repair_av_sync(path: Path, *, fps: int = 30) -> dict[str, Any]:
    """Preserve all audio, pad the shorter stream, and require a measured sync pass."""
    path = Path(path).resolve(strict=True)
    before = _probe_av_timing(path)
    delta = abs(before['video']['end'] - before['audio']['end'])
    starts_aligned = abs(before['video']['start'] - before['audio']['start']) <= 0.02
    if delta <= 0.05 and starts_aligned:
        return {'status': 'PASS', 'repaired': False, 'delta_s': delta,
                'video_duration_s': before['video']['duration'],
                'audio_duration_s': before['audio']['duration']}

    # AAC stream duration on a stream-copied concat can include cumulative edit
    # list / packet timestamp gaps. Count decoded samples instead of trusting
    # that duration, and give audio its own input so video frame limits cannot
    # terminate the audio mux early.
    pcm_path = path.with_name(path.stem + '_avsync_pcm.wav')
    extract = subprocess.run(
        ['ffmpeg', '-nostdin', '-hide_banner', '-v', 'error', '-y', '-i', str(path),
         '-map', '0:a:0', '-vn', '-af', 'asetpts=N/SR/TB', '-ac', '2', '-ar', '48000',
         '-c:a', 'pcm_s16le', str(pcm_path)],
        capture_output=True, text=True, timeout=900,
    )
    if extract.returncode or not pcm_path.is_file():
        pcm_path.unlink(missing_ok=True)
        raise RuntimeError('AV_SYNC_AUDIO_DECODE_FAILED:' + extract.stderr[-500:])
    try:
        with wave.open(str(pcm_path), 'rb') as pcm:
            audio_samples = pcm.getnframes()
            sample_rate = pcm.getframerate()
    except (OSError, wave.Error) as exc:
        pcm_path.unlink(missing_ok=True)
        raise RuntimeError('AV_SYNC_AUDIO_SAMPLE_COUNT_FAILED') from exc
    if sample_rate != 48000 or audio_samples <= 0:
        pcm_path.unlink(missing_ok=True)
        raise RuntimeError('AV_SYNC_AUDIO_SAMPLE_COUNT_INVALID')

    frame_probe = subprocess.run(
        ['ffprobe', '-v', 'error', '-count_frames', '-select_streams', 'v:0',
         '-show_entries', 'stream=nb_read_frames,avg_frame_rate,r_frame_rate',
         '-of', 'json', str(path)],
        capture_output=True, text=True, timeout=900,
    )
    if frame_probe.returncode:
        pcm_path.unlink(missing_ok=True)
        raise RuntimeError('AV_SYNC_VIDEO_FRAME_PROBE_FAILED:' + frame_probe.stderr[-500:])
    try:
        video_stream = json.loads(frame_probe.stdout)['streams'][0]
        video_frames = int(video_stream['nb_read_frames'])
        if video_frames <= 0:
            raise ValueError('invalid video frame count')
    except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
        pcm_path.unlink(missing_ok=True)
        raise RuntimeError('AV_SYNC_VIDEO_FRAME_COUNT_INVALID') from exc

    audio_duration = audio_samples / sample_rate
    # All broadcast parts are CFR at `fps`; stream-copy concat can leave large
    # PTS gaps, so recover elapsed video time from the decoded frame count.
    video_duration = video_frames / fps
    frame_count = max(video_frames, math.ceil(audio_duration * fps - 1e-7))
    target_duration = frame_count / fps
    target_samples = frame_count * (48000 // fps)
    pad_frames = max(0, frame_count - video_frames) + 2
    video_filter = (
        f'format=yuv420p,setparams=range=tv:colorspace=bt709:color_trc=bt709:color_primaries=bt709,'
        f'setpts=N/({fps}*TB),tpad=stop_mode=clone:stop={pad_frames},'
        f'trim=end_frame={frame_count},setpts=N/({fps}*TB)'
    )
    audio_filter = f'apad,atrim=end_sample={target_samples},asetpts=N/SR/TB'
    temp = path.with_name(path.stem + '_avsync_tmp' + path.suffix)
    temp.unlink(missing_ok=True)
    cmd = [
        'ffmpeg', '-nostdin', '-hide_banner', '-v', 'error', '-y',
        '-reinit_filter', '0', '-i', str(path),
        '-i', str(pcm_path), '-map', '0:v:0', '-map', '1:a:0',
        '-vf', video_filter, '-af', audio_filter, '-t', f'{target_duration:.6f}',
        '-r', str(fps), '-fps_mode', 'cfr',
        '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-pix_fmt', 'yuv420p',
        '-color_range', 'tv', '-colorspace', 'bt709', '-color_trc', 'bt709', '-color_primaries', 'bt709',
        '-c:a', 'aac', '-b:a', '192k', '-ar', '48000', '-movflags', '+faststart', str(temp),
    ]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    pcm_path.unlink(missing_ok=True)
    if p.returncode or not temp.is_file() or temp.stat().st_size <= 8192:
        temp.unlink(missing_ok=True)
        raise RuntimeError('AV_SYNC_REPAIR_FAILED:' + p.stderr[-500:])
    try:
        after = _probe_av_timing(temp)
        after_delta = abs(after['video']['end'] - after['audio']['end'])
        audio_shortfall = audio_duration - after['audio']['duration']
        if (after_delta > 0.05 or abs(after['video']['start'] - after['audio']['start']) > 0.02
                or audio_shortfall > 0.01):
            diagnostics = json.dumps({
                'before': before, 'decoded_audio_s': round(audio_duration, 4),
                'video_frames': video_frames, 'target_frames': frame_count,
                'after': after, 'diagnostics': _av_sync_diagnostics(temp),
            }, separators=(',', ':'))[:1400]
            raise RuntimeError(
                f'AV_SYNC_CHECKSUM_FAILED: before_video={before["video"]["duration"]:.4f}s '
                f'before_audio_header={before["audio"]["duration"]:.4f}s '
                f'decoded_audio={audio_duration:.4f}s video_frames={video_frames} '
                f'target_frames={frame_count} target={target_duration:.4f}s '
                f'after_video={after["video"]["duration"]:.4f}s '
                f'after_audio={after["audio"]["duration"]:.4f}s '
                f'delta={after_delta:.4f}s audio_shortfall={audio_shortfall:.4f}s '
                f'diagnostics={diagnostics}'
            )
        temp.replace(path)
    except Exception:
        temp.unlink(missing_ok=True)
        raise
    return {'status': 'PASS', 'repaired': True, 'delta_s': after_delta,
            'video_duration_s': after['video']['duration'],
            'audio_duration_s': after['audio']['duration'],
            'decoded_audio_duration_s': audio_duration}


def _font(size: int, bold: bool = True):
    from PIL import ImageFont
    names = (['C:/Windows/Fonts/arialbd.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf']
             if bold else ['C:/Windows/Fonts/arial.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'])
    for name in names:
        if Path(name).is_file():
            return ImageFont.truetype(name, size)
    return ImageFont.load_default()


def _wrap(draw, text: str, font, width: int) -> list[str]:
    words = str(text).split()
    if not words:
        return []
    lines = []
    current = words[0]
    for word in words[1:]:
        next_ = current + ' ' + word
        if draw.textbbox((0, 0), next_, font=font)[2] <= width:
            current = next_
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines[:6]


def make_overlay(path: Path, *, channel: str, mode: str, title: str,
                 source_label: str = '', source_date: str = '', quote: str = '',
                 location: str = '', aspect_ratio: str = '16:9') -> None:
    """Generates lower-third overlay pixels, keeping full-screen center 100% transparent."""
    from PIL import Image, ImageDraw
    if channel not in SUPPORTED:
        raise ValueError('CHANNEL_UNSUPPORTED')
    if mode not in {'evidence', 'speaker', 'chapter'}:
        mode = 'chapter' if mode in {'closing', 'location'} else 'evidence'

    canvas_size = (1080, 1920) if aspect_ratio == '9:16' else SIZE
    img = Image.new('RGBA', canvas_size, (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    if aspect_ratio == '9:16':
        # 9:16 Shorts bottom pill (y=1620..1760, keeping center face y=200..1500 100% transparent)
        d.rounded_rectangle((48, 1620, 1032, 1760), radius=16, fill=(13, 22, 34, 235))
        d.rectangle((48, 1620, 64, 1760), fill=(246, 199, 44, 255))
        s_lbl = source_label[:35] or "VIRAL CLIP"
        d.text((80, 1636), f"SOURCE: {s_lbl}", font=_font(22, True), fill=(246, 200, 59, 255))
        q_or_t = (quote or title)[:45]
        d.text((80, 1680), q_or_t, font=_font(26, True), fill=(245, 248, 252, 255))
    elif channel == 'cold_joburg':
        # Minimalist bottom-left crime-log stamp ((60, 895, 920, 995))
        d.rounded_rectangle((60, 895, 920, 995), radius=10, fill=(10, 14, 20, 235))
        d.rectangle((60, 895, 72, 995), fill=(210, 45, 45, 255))
        src_tag = f" // {source_label[:32]}" if source_label else ""
        header_text = f"JOHANNESBURG CASE FILE{src_tag}"
        d.text((88, 908), header_text[:48], font=_font(22, True), fill=(246, 200, 59, 255))
        loc_str = location[:25] if location else "GAUTENG"
        title_disp = (title[:42] + f" | {loc_str}") if title else loc_str
        d.text((88, 946), title_disp[:55], font=_font(26, True), fill=(240, 243, 250, 255))
    elif channel == 'paper_trail' or mode == 'evidence':
        # Clean bottom-left forensic citation bar ((60, 875, 1240, 995))
        d.rounded_rectangle((60, 875, 1240, 995), radius=10, fill=(14, 23, 36, 238))
        d.rectangle((60, 875, 72, 995), fill=(250, 215, 50, 255))
        s_lbl = source_label[:38] or "PRIMARY RECORD"
        s_dt = f"  |  {source_date[:16]}" if source_date else ""
        d.text((90, 888), f"SOURCE RECORD: {s_lbl}{s_dt}", font=_font(22, True), fill=(220, 230, 242, 255))
        q_or_t = (quote or title)[:75]
        d.text((90, 932), q_or_t, font=_font(26, False), fill=(250, 215, 50, 255))
    else:
        # klippingsa (or speaker mode on klippingsa):
        # Sleek, compact bottom-left pill ((48, 895, 860, 995))
        d.rounded_rectangle((48, 895, 860, 995), radius=12, fill=(13, 22, 34, 235))
        d.rectangle((48, 895, 60, 995), fill=(246, 199, 44, 255))
        d.text((76, 908), title[:42], font=_font(30, True), fill=(245, 248, 252, 255))
        s_lbl = source_label[:42] or "ORIGINAL BROADCAST"
        d.text((76, 952), f"SOURCE: {s_lbl}", font=_font(20, False), fill=(180, 200, 220, 255))

    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)


def make_document_evidence_plate(path: Path, *, channel: str, title: str,
                                 source_label: str = '', source_date: str = '',
                                 quote: str = '', aspect_ratio: str = '16:9') -> None:
    """Renders crisp full-screen investigative document / evidence board plate."""
    from PIL import Image, ImageDraw
    canvas_size = (1080, 1920) if aspect_ratio == '9:16' else SIZE
    w, h = canvas_size

    img = Image.new('RGB', canvas_size, (16, 20, 26))
    d = ImageDraw.Draw(img)

    border_margin = 80 if aspect_ratio == '16:9' else 40
    d.rectangle(
        (border_margin, border_margin, w - border_margin, h - border_margin),
        outline=(38, 48, 62),
        width=2
    )

    masthead_fill = (210, 45, 45) if channel == 'cold_joburg' else ((246, 199, 44) if channel == 'klippingsa' else (45, 120, 210))
    d.rectangle((border_margin, border_margin, w - border_margin, border_margin + 50), fill=(24, 30, 40))
    d.rectangle((border_margin, border_margin, border_margin + 12, border_margin + 50), fill=masthead_fill)

    tag_text = "EDITORIAL NOTES // SOURCE VIDEO CONTEXT"
    d.text((border_margin + 30, border_margin + 12), tag_text, font=_font(20, True), fill=(240, 244, 250))

    s_lbl = (source_label or "SOURCE NOT IDENTIFIED").upper()[:35]
    s_dt = source_date[:8] if source_date else "UNVERIFIED"
    src_info = f"SOURCE: {s_lbl}   |   SOURCE DATE: {s_dt}"
    d.text((border_margin + 30, border_margin + 75), src_info, font=_font(18, True), fill=masthead_fill)

    d.text((border_margin + 30, border_margin + 115), title[:65].upper(), font=_font(28, True), fill=(255, 255, 255))

    doc_left = border_margin + 30
    doc_top = border_margin + 180
    doc_right = w - border_margin - 30
    doc_bottom = h - 240 if aspect_ratio == '16:9' else h - 350

    d.rectangle((doc_left, doc_top, doc_right, doc_bottom), fill=(22, 28, 36), outline=(48, 60, 78), width=1)
    watermark_text = "EDITORIAL SUMMARY // CHECK ORIGINAL SOURCE"
    d.text((doc_left + 25, doc_top + 20), watermark_text, font=_font(16, True), fill=(90, 110, 135))

    clean_q = quote.strip(' "\'')
    if not clean_q or len(clean_q) < 5:
        clean_q = f"Source notes for {title}. No source excerpt supplied; verification required."

    words = clean_q.split()
    lines = []
    curr = []
    max_w_chars = 60 if aspect_ratio == '16:9' else 32
    for wd in words:
        if sum(len(c) for c in curr) + len(curr) + len(wd) <= max_w_chars:
            curr.append(wd)
        else:
            lines.append(" ".join(curr))
            curr = [wd]
    if curr:
        lines.append(" ".join(curr))

    text_y = doc_top + 70
    line_font = _font(26 if aspect_ratio == '16:9' else 22, False)

    for i, ln in enumerate(lines[:6]):
        if i < 2:
            d.rectangle((doc_left + 20, text_y - 4, doc_right - 40, text_y + 36), fill=(40, 50, 65))
        d.text((doc_left + 25, text_y), f"\" {ln} \"", font=line_font, fill=(235, 240, 248))
        text_y += 50

    stamp_w, stamp_h = (320, 70)
    stamp_x = doc_right - stamp_w - 20
    stamp_y = doc_bottom - stamp_h - 20
    d.rectangle((stamp_x, stamp_y, stamp_x + stamp_w, stamp_y + stamp_h), outline=masthead_fill, width=2)
    d.text((stamp_x + 15, stamp_y + 12), "EDITORIAL SOURCE NOTES", font=_font(18, True), fill=masthead_fill)
    d.text((stamp_x + 15, stamp_y + 38), "VERIFY AGAINST ORIGINAL", font=_font(14, True), fill=(180, 195, 215))

    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)


def get_source_sha(source_path: Path | str) -> str:
    p = Path(source_path).resolve()
    if p.is_file():
        h = hashlib.sha256()
        with open(p, 'rb') as f:
            while chunk := f.read(65536):
                h.update(chunk)
        return h.hexdigest()
    return hashlib.sha256(str(p).casefold().encode('utf-8')).hexdigest()


def verify_edl(edl: dict) -> dict[str, Any]:
    """No repeated source windows, no unverified soundbites, no fake narrator gaps."""
    clips = edl.get('clips')
    if not isinstance(clips, list) or not clips:
        return {'status': 'HOLD', 'errors': ['EMPTY_EDL']}
    errors = []
    windows = []
    sha_cache: dict[Path, str] = {}
    for i, clip in enumerate(clips):
        try:
            p_src = Path(clip['source']).resolve()
            if p_src not in sha_cache:
                sha_cache[p_src] = get_source_sha(p_src)
            source = sha_cache[p_src]
            a, b = float(clip['source_start']), float(clip['source_end'])
            if not (0 <= a < b <= 60 * 60 * 6):
                raise ValueError('INVALID_SOURCE_WINDOW')
            for ss, lo, hi in windows:
                if ss == source and a < hi - .04 and b > lo + .04:
                    errors.append(f'REPEATED_SOURCE_INTERVAL_{i}')
                    break
            windows.append((source, a, b))
            mode = clip.get('audio_mode', 'NARRATION')
            if mode == 'SOUNDBITE':
                private_dev_excerpt = (edl.get('scope') == 'PRIVATE_DEV'
                                       and bool(clip.get('source_url'))
                                       and bool(clip.get('dev_excerpt_rationale')))
                if (clip.get('narrator_speaking', True) or not clip.get('verified_transcript')
                        or not (clip.get('rights_cleared') or private_dev_excerpt)):
                    errors.append(f'UNVERIFIED_OR_OVERLAPPED_SOUNDBITE_{i}')
            elif mode != 'NARRATION':
                errors.append(f'AUDIO_MODE_INVALID_{i}')
            if clip.get('narrator_speaking') and clip.get('show_clip_subtitles'):
                errors.append(f'CAPTION_COLLISION_{i}')
            if clip.get('qr_detected') and not clip.get('qr_mask_verified'):
                errors.append(f'UNVERIFIED_QR_MASK_{i}')
            if clip.get('qr_mask_verified') and not clip.get('qr_box_xywh'):
                errors.append(f'QR_BOX_MISSING_{i}')
            if clip.get('burned_caption_collision') and not clip.get('caption_layout_verified'):
                errors.append(f'BURNED_IN_CAPTION_UNRESOLVED_{i}')
            if mode == 'NARRATION' and not clip.get('narration_wav'):
                errors.append(f'NARRATION_AUDIO_REQUIRED_{i}')
        except (KeyError, ValueError, TypeError) as exc:
            errors.append(f'INVALID_CLIP_{i}:{type(exc).__name__}')
    return {'status': 'PASS' if not errors else 'HOLD', 'errors': errors,
            'source_intervals': len(windows), 'clip_count': len(clips)}


def _generate_segment(clip: dict, dest: Path, graphics: Path, channel: str,
                      fps: int = 30, encoder: str = 'libx264',
                      aspect_ratio: str = '16:9') -> None:
    """Actual FFmpeg multilayer render; use only verified local media and approved WAV."""
    source = Path(clip['source']).resolve(strict=True)
    if source.suffix.lower() not in ('.mp4', '.mov', '.mkv', '.webm'):
        raise ValueError('BAD_INPUT_MEDIA')
    info = probe(source)
    dur = float(clip['source_end']) - float(clip['source_start'])
    if dur < .4:
        raise ValueError('SEGMENT_TOO_SHORT')
    segment_frames = max(1, math.ceil(dur * fps - 1e-7))
    segment_duration = segment_frames / fps
    source_dur = float(info['format']['duration'])
    if float(clip['source_end']) > source_dur + .03:
        raise ValueError('SOURCE_INTERVAL_OUTSIDE_VIDEO')
    has_audio = any(s.get('codec_type') == 'audio' for s in info['streams'])
    mode = clip.get('audio_mode', 'NARRATION')
    narration_path = None
    if mode == 'NARRATION':
        narration_path = Path(clip['narration_wav']).resolve(strict=True)
        narration_duration = float(probe(narration_path)['format']['duration'])
        if narration_duration > segment_duration + 0.005:
            raise ValueError('NARRATION_AUDIO_EXCEEDS_CFR_SEGMENT_WINDOW')
    if mode == 'SOUNDBITE' and not has_audio:
        raise ValueError('SOUNDBITE_SOURCE_HAS_NO_AUDIO')
    if not has_audio and mode == 'NARRATION':
        raise ValueError('SOURCE_AUDIO_MISSING_FOR_DUCKING')
    style = str(clip.get('overlay_mode', 'speaker'))
    visual_type = clip.get('visual_type', 'VIDEO_BROLL')
    is_doc = visual_type == 'DOCUMENT_EVIDENCE'
    raw_document_asset = clip.get('document_asset') if is_doc else None
    is_actual_document = bool(raw_document_asset)
    ov = graphics / (dest.stem + '.png')
    if is_actual_document:
        from PIL import Image
        canvas_size = (1080, 1920) if aspect_ratio == '9:16' else SIZE
        Image.new('RGBA', canvas_size, (0, 0, 0, 0)).save(ov)
    else:
        make_overlay(ov, channel=channel, mode=style, title=clip.get('title', ''),
                     source_label=clip.get('source_label', ''), source_date=clip.get('source_date', ''),
                     quote=clip.get('quote', ''), location=clip.get('location', ''),
                     aspect_ratio=aspect_ratio)
    # Inspect video stream dimensions
    vstream = next((s for s in info['streams'] if s.get('codec_type') == 'video'), {})
    width = int(vstream.get('width', 1920) or 1920)
    height = int(vstream.get('height', 1080) or 1080)

    start = float(clip['source_start'])
    if is_doc:
        dossier_png = graphics / (dest.stem + '_dossier.png')
        if is_actual_document:
            document_path = Path(str(raw_document_asset))
            if not document_path.is_absolute():
                document_path = Path.cwd() / document_path
            document_path = document_path.resolve(strict=True)
            expected_sha = str(clip.get('document_asset_sha256') or '').lower()
            if expected_sha and get_source_sha(document_path) != expected_sha:
                raise ValueError('DOCUMENT_EVIDENCE_ASSET_HASH_MISMATCH')
            if document_path.suffix.lower() not in {'.png', '.jpg', '.jpeg'}:
                raise ValueError('DOCUMENT_EVIDENCE_ASSET_EXTENSION_REJECTED')
            from PIL import Image
            canvas_size = (1080, 1920) if aspect_ratio == '9:16' else SIZE
            with Image.open(document_path) as source_image:
                page = source_image.convert('RGB')
                page.thumbnail(canvas_size, Image.Resampling.LANCZOS)
                canvas = Image.new('RGB', canvas_size, (16, 20, 26))
                canvas.paste(page, ((canvas_size[0] - page.width) // 2,
                                    (canvas_size[1] - page.height) // 2))
                canvas.save(dossier_png)
        elif clip.get('editorial_notes') is True:
            make_document_evidence_plate(
                dossier_png,
                channel=channel,
                title=clip.get('title', ''),
                source_label=clip.get('source_label', ''),
                source_date=clip.get('source_date', ''),
                quote=clip.get('quote', ''),
                aspect_ratio=aspect_ratio,
            )
        else:
            raise ValueError('DOCUMENT_EVIDENCE_ASSET_REQUIRED')
        cmd = ['ffmpeg', '-nostdin', '-hide_banner', '-y', '-loglevel', 'error',
               '-loop', '1', '-framerate', str(fps), '-t', f'{segment_duration:.6f}', '-i', str(dossier_png),
               '-loop', '1', '-framerate', str(fps), '-i', str(ov),
               '-ss', f'{start:.3f}', '-t', f'{segment_duration:.6f}', '-i', str(source)]
        audio_bed_stream = '2:a'
        audio_tts_stream = '3:a'
        if mode == 'NARRATION':
            cmd += ['-i', str(narration_path)]
    else:
        cmd = ['ffmpeg', '-nostdin', '-hide_banner', '-y', '-loglevel', 'error',
               '-ss', f'{start:.3f}', '-t', f'{segment_duration:.6f}', '-i', str(source),
               '-loop', '1', '-framerate', str(fps), '-i', str(ov)]
        audio_bed_stream = '0:a'
        audio_tts_stream = '2:a'
        if mode == 'NARRATION':
            cmd += ['-i', str(narration_path)]

    bmask = clip.get('qr_box_xywh') if clip.get('qr_mask_verified') else None

    # Full-screen framing: 9:16 portrait Shorts or 16:9 landscape documentary
    if is_actual_document:
        filters = ['[0:v]setsar=1[framed]']
    elif aspect_ratio == '9:16':
        focus_x = float(clip.get('portrait_focus_x', 0.5))
        if not 0.0 <= focus_x <= 1.0:
            focus_x = 0.5
        crop_x = f"max(0,min(iw-1080,iw*{focus_x:.5f}-540))"
        filters = [
            '[0:v]split=2[bgin][fgin]',
            '[bgin]scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,'
            'crop=1080:1920,boxblur=25:2,eq=brightness=-0.15:saturation=0.60[bg]',
            '[fgin]scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,'
            f"crop=1080:1920:x='{crop_x}':y='(ih-1920)/2',"
            'setsar=1,unsharp=5:5:0.6:3:3:0.0[fg]',
            '[bg][fg]overlay=(W-w)/2:(H-h)/2:shortest=1[framed]',
        ]
    elif width >= height:
        filters = [
            '[0:v]scale=1920:1080:force_original_aspect_ratio=increase:flags=lanczos,crop=1920:1080,setsar=1[framed]'
        ]
    else:
        filters = [
            '[0:v]split=2[bgin][fgin]',
            '[bgin]scale=1920:1080:force_original_aspect_ratio=increase:flags=lanczos,'
            'crop=1920:1080,boxblur=20:2,eq=brightness=-0.13:saturation=0.55[bg]',
            '[fgin]scale=1920:1080:force_original_aspect_ratio=decrease:flags=lanczos,'
            'setsar=1,unsharp=5:5:0.55:3:3:0.0[fg]',
            '[bg][fg]overlay=(W-w)/2:(H-h)/2:shortest=1[framed]',
        ]

    # Anti-jitter gentle zoom: float-math zoompan <= 2.5%/sec (one gentle move per shot)
    if not is_actual_document and (style in ('evidence', 'document', 'chapter') or clip.get('apply_zoom')):
        s_dim = '1080x1920' if aspect_ratio == '9:16' else '1920x1080'
        # zoompan emits one output frame per input frame at its configured fps.
        # Normalize the input first so 24fps sources do not play 20% faster.
        filters.append(f'[framed]fps={fps},setpts=PTS-STARTPTS[zoom_input]')
        filters.append(f"[zoom_input]zoompan=z='min(zoom+0.0006,1.03)':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={s_dim}:fps={fps}[zoomed]")
        framed_current = '[zoomed]'
    else:
        framed_current = '[framed]'

    # Per-channel visual grading
    nparams = clip.get('neural_params') if isinstance(clip.get('neural_params'), dict) else {}
    if channel == 'klippingsa':
        base_c, base_s, base_b = 1.06, 1.08, 0.0
        grade_tail = ',unsharp=5:5:0.55:3:3:0.0'
    elif channel == 'cold_joburg':
        base_c, base_s, base_b = 1.18, 0.68, -0.04
        grade_tail = (',unsharp=5:5:0.8:3:3:0.4,vignette=PI/4,'
                      'drawbox=x=0:y=0:w=1920:h=65:color=black:t=fill,'
                      'drawbox=x=0:y=1015:w=1920:h=65:color=black:t=fill')
    elif channel == 'paper_trail':
        base_c, base_s, base_b = 1.08, 0.92, 0.0
        grade_tail = ',unsharp=5:5:0.6:3:3:0.2'
    else:
        base_c, base_s, base_b = 1.0, 1.0, 0.0
        grade_tail = ''

    if nparams:
        fg_c = max(0.75, min(1.45, float(nparams.get('fg_contrast', base_c))))
        fg_s = max(0.45, min(1.40, float(nparams.get('fg_saturation', base_s))))
        fg_b = max(-0.20, min(0.20, float(nparams.get('fg_brightness', base_b))))
    else:
        fg_c, fg_s, fg_b = base_c, base_s, base_b

    if is_actual_document:
        filters.append(f'{framed_current}format=yuv420p[graded]')
    else:
        filters.append(f'{framed_current}eq=contrast={fg_c:.3f}:saturation={fg_s:.3f}:brightness={fg_b:.3f}{grade_tail}[graded]')
    current = '[graded]'

    # QR delogo mask if verified
    if bmask:
        if not all(isinstance(x, int) and x >= 0 for x in bmask) or len(bmask) != 4:
            raise ValueError('MASK_RECT_INVALID')
        x, y, w, h = bmask
        if w < 2 or h < 2 or x+w > 1920 or y+h > 1080:
            raise ValueError('MASK_RECT_OUTSIDE_FRAME')
        filters.append(current + f'delogo=x={x}:y={y}:w={w}:h={h}:show=0[masked]')
        current = '[masked]'

    # Lower-third timing & safe-zone captions: only overlay when show_lower_third is True
    show_lt = bool(clip.get('show_lower_third', True))
    lt_dur = '4.0' if channel == 'paper_trail' else '3.5'
    if is_actual_document:
        filters.append(f'{current}null[captioned]')
    elif show_lt:
        filters.append(f'{current}[1:v]overlay=0:0:enable=\'between(t,0,{lt_dur})\':shortest=1[captioned]')
    else:
        # Safe-zone bottom captions when lower third is off (y=840 for 16:9, y=1620 for 9:16 Shorts)
        clean_txt = re.sub(r'[\'"]', '', str(clip.get('quote') or clip.get('title') or ''))[:60]
        if clean_txt:
            y_pos = 1620 if aspect_ratio == '9:16' else 840
            f_sz = 26 if aspect_ratio == '9:16' else 28
            filters.append(f'{current}drawtext=text=\'{clean_txt}\':fontcolor=white:fontsize={f_sz}:x=(w-text_w)/2:y={y_pos}:box=1:boxcolor=black@0.65:boxborderw=8[captioned]')
        else:
            filters.append(f'{current}null[captioned]')
    filters.append(
        f'[captioned]fps={fps},tpad=stop_mode=clone:stop_duration={1.0 / fps:.6f},'
        f'trim=end_frame={segment_frames},setpts=PTS-STARTPTS,format=yuv420p,'
        f'setparams=range=tv:colorspace=bt709:color_trc=bt709:color_primaries=bt709[vout]'
    )

    bed_gain = max(0.0, min(0.25, float(clip.get('source_audio_gain', nparams.get('bed_audio_gain', 0.08)))))
    if mode == 'NARRATION':
        # 20ms edit fades on all audio stems (zero pops at cut points) + ducking
        filters += [f'[{audio_bed_stream}]volume={bed_gain:.3f},afade=t=in:st=0:d=0.02,afade=t=out:st={max(0.0, segment_duration-0.025):.3f}:d=0.02,aresample=48000,apad=whole_dur={segment_duration:.6f},atrim=0:{segment_duration:.6f},asetpts=PTS-STARTPTS[bed]',
                    f'[{audio_tts_stream}]aresample=48000,afade=t=in:st=0:d=0.02,afade=t=out:st={max(0.0, segment_duration-0.025):.3f}:d=0.02,apad=whole_dur={segment_duration:.6f},atrim=0:{segment_duration:.6f},asetpts=PTS-STARTPTS[tts]',
                    '[bed][tts]amix=inputs=2:duration=longest:dropout_transition=0:weights=\'0.15 1.0\','
                    f'loudnorm=I=-14.0:TP=-1.5:LRA=7.0,aresample=48000,apad=whole_dur={segment_duration:.6f},atrim=0:{segment_duration:.6f},asetpts=PTS-STARTPTS[aout]']
    else:
        filters += [f'[{audio_bed_stream}]volume=1,afade=t=in:st=0:d=0.02,afade=t=out:st={max(0.0, segment_duration-0.025):.3f}:d=0.02,aresample=48000,apad=whole_dur={segment_duration:.6f},atrim=0:{segment_duration:.6f},asetpts=PTS-STARTPTS[aout]']
    cmd += ['-filter_complex', ';'.join(filters), '-map', '[vout]', '-map', '[aout]',
            '-t', f'{segment_duration:.6f}', '-fps_mode', 'cfr', '-r', str(fps), '-c:v', encoder, '-crf', '20', '-preset', 'veryfast',
            '-pix_fmt', 'yuv420p', '-color_range', 'tv', '-colorspace', 'bt709', '-color_trc', 'bt709', '-color_primaries', 'bt709',
            '-c:a', 'aac', '-b:a', '192k', '-ar', '48000', '-movflags', '+faststart', str(dest)]
    if encoder == 'h264_nvenc':
        # NVENC does not support libx264's -crf parameter.
        i = cmd.index('-crf')
        cmd[i:i+4] = ['-cq', '20']
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600)
    if p.returncode:
        dest.unlink(missing_ok=True)
        raise RuntimeError('FFMPEG_SEGMENT_FAILED:' + p.stderr.decode(errors='replace')[-1100:])


def render_edl(edl: dict, output: Path, *, channel: str, asset_dir: Path,
               encoder: str = 'libx264', resume: bool = True,
               aspect_ratio: str = '16:9') -> dict:
    if channel not in SUPPORTED:
        raise ValueError('BAD_CHANNEL')
    if encoder not in {'libx264', 'h264_nvenc'}:
        raise ValueError('ENCODER_NOT_ALLOWED')
    validation = verify_edl(edl)
    if validation['status'] != 'PASS':
        raise ValueError('EDL_REJECTED:' + ','.join(validation['errors']))
    if os.environ.get('SA_BOT_MODAL_RENDER') == '1':
        from tools.modal_render import render_edl_modal
        return render_edl_modal(
            edl, output, channel=channel, asset_dir=asset_dir,
            root=Path(__file__).resolve().parents[1],
            encoder=encoder, aspect_ratio=aspect_ratio,
        )
    clips = edl['clips']
    if not 1 <= len(clips) <= 240:
        raise ValueError('EDL_SEGMENT_LIMIT')
    output = output.resolve()
    asset_dir = asset_dir.resolve()
    asset_dir.mkdir(parents=True, exist_ok=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    parts = []
    edl_nparams = edl.get('neural_params') if isinstance(edl.get('neural_params'), dict) else None
    for i, clip in enumerate(clips):
        seg_clip = dict(clip)
        if edl_nparams and 'neural_params' not in seg_clip:
            seg_clip['neural_params'] = edl_nparams
        dest = asset_dir / f'part_{i:03d}.mp4'
        sig_file = asset_dir / f'part_{i:03d}.sig'
        seg_sig = hashlib.sha256((json.dumps(seg_clip, sort_keys=True) + "_r10_segment_cfr_sync").encode('utf-8')).hexdigest()

        reusable = (resume and dest.is_file() and dest.stat().st_size > 8192 and sig_file.is_file()
                    and sig_file.read_text(encoding='utf-8').strip() == seg_sig)
        if not reusable:
            try:
                _generate_segment(seg_clip, dest, asset_dir, channel, encoder=encoder, aspect_ratio=aspect_ratio)
            except Exception:
                if encoder == 'h264_nvenc':
                    _generate_segment(seg_clip, dest, asset_dir, channel, encoder='libx264', aspect_ratio=aspect_ratio)
                else:
                    raise
            sig_file.write_text(seg_sig, encoding='utf-8')
        # Catch timing defects at the segment that caused them; a final whole-
        # episode pad must never hide a sped-up or truncated source clip.
        timing = _probe_av_timing(dest)
        segment_delta = abs(timing['video']['end'] - timing['audio']['end'])
        planned_duration = math.ceil((float(seg_clip['source_end']) - float(seg_clip['source_start'])) * 30 - 1e-7) / 30
        if (segment_delta > 0.05
                or abs(timing['video']['duration'] - planned_duration) > 0.05
                or abs(timing['audio']['duration'] - planned_duration) > 0.05):
            raise RuntimeError(
                f'SEGMENT_AV_SYNC_FAILED: clip {i}, delta {segment_delta:.4f}s, '
                f"video={timing['video']['duration']:.4f}s, audio={timing['audio']['duration']:.4f}s, "
                f'planned={planned_duration:.4f}s'
            )
        parts.append(dest)
    listpath = asset_dir / 'concat.txt'
    listpath.write_text(''.join("file '" + str(p).replace('\\', '/').replace("'", "'\\''") + "'\n" for p in parts), encoding='utf-8')
    concat = asset_dir / 'assembled.mp4'
    p = subprocess.run(['ffmpeg', '-nostdin', '-hide_banner', '-v', 'error', '-y',
                        '-f', 'concat', '-safe', '0', '-i', str(listpath), '-c', 'copy', str(concat)],
                       capture_output=True, timeout=180)
    if p.returncode:
        raise RuntimeError('CONCAT_FAILED:' + p.stderr.decode(errors='replace')[-500:])
    # Use stream endpoints, not container duration: the audio can contain
    # narration beyond the shorter video endpoint. Preserve that audio and pad
    # the last video frame before the end hold/fade is added.
    _repair_av_sync(concat)
    concat_timing = _probe_av_timing(concat)
    duration = max(concat_timing['video']['duration'], concat_timing['audio']['duration'])
    # Audio and video end together. One-second hold and a 0.75s audio fade.
    vf = f'tpad=stop_mode=clone:stop_duration=1,fade=t=out:st={max(0, duration + .25):.3f}:d=0.75'
    af = f'apad=pad_dur=1,afade=t=out:st={max(0,duration + .25):.3f}:d=0.75,atrim=0:{duration + 1:.3f}'
    cmd = ['ffmpeg', '-nostdin', '-hide_banner', '-v', 'error', '-y', '-reinit_filter', '0', '-i', str(concat),
           '-vf', vf, '-af', af, '-t', f'{duration + 1:.3f}',
           '-c:v', encoder, '-pix_fmt', 'yuv420p',
           '-color_range', 'tv', '-colorspace', 'bt709', '-color_trc', 'bt709', '-color_primaries', 'bt709',
           '-c:a', 'aac', '-b:a', '192k', '-ar', '48000', '-shortest', str(output)]
    if encoder == 'libx264':
        cmd[-1:-1] = ['-crf', '20', '-preset', 'veryfast']
    else:
        cmd[-1:-1] = ['-cq', '20']
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=900)
    if p.returncode:
        output.unlink(missing_ok=True)
        raise RuntimeError('FINALIZE_FAILED:' + p.stderr.decode(errors='replace')[-900:])
    # Apply broadcast audio master to target LUFS/TP
    from tools.audio_master import master_video_audio
    master_tmp = output.with_name(output.stem + '_mastered_tmp' + output.suffix)
    m_rec = master_video_audio(output, master_tmp, channel=channel)
    if m_rec.get('status') != 'PASS' or not master_tmp.is_file() or master_tmp.stat().st_size <= 8192:
        master_tmp.unlink(missing_ok=True)
        raise RuntimeError('AUDIO_MASTER_REJECTED:' + ','.join(m_rec.get('errors', ['UNKNOWN'])))
    master_tmp.replace(output)

    # Mandatory local validation: no optional qc_gate import may skip this.
    sync_receipt = _repair_av_sync(output)

    # Decode whole output; never claim success from FFprobe only.
    p = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-i', str(output),
                        '-map', '0:v:0', '-map', '0:a:0', '-f', 'null', '-'],
                       capture_output=True, timeout=900)
    if p.returncode:
        raise RuntimeError('FULL_DECODE_FAILED')
    receipt = {'status': 'PASS_MEDIA_ONLY_REVIEW_REQUIRED', 'path': str(output),
               'sha256': sha(output), 'seconds': round(float(probe(output)['format']['duration']), 3),
               'av_sync': sync_receipt,
               'segments': len(clips), 'distinct_windows': len(clips),
               'channel': channel, 'codec': encoder, 'uploader_called': False,
               'copyright': 'PRIVATE_DEV_EXCERPTS_RECORDED_RELEASE_RIGHTS_UNVERIFIED', 'release': 'HOLD_OWNER_APPROVAL'}
    output.with_suffix('.broadcast.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
    return receipt


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--edl', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--channel', choices=sorted(SUPPORTED), required=True)
    parser.add_argument('--asset-dir', type=Path, required=True)
    parser.add_argument('--encoder', choices=['libx264', 'h264_nvenc'], default='libx264')
    a = parser.parse_args()
    data = json.loads(a.edl.read_text(encoding='utf-8-sig'))
    receipt = render_edl(data, a.output, channel=a.channel, asset_dir=a.asset_dir, encoder=a.encoder)
    print('BROADCAST_RENDER=' + receipt['status'])
    print('BROADCAST_OUTPUT=' + receipt['path'])
    print('BROADCAST_SHA256=' + receipt['sha256'])

if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print('BROADCAST_RENDER=FAIL:' + str(exc)[:600])
        sys.exit(2)
