"""Local, read-only media evidence for a DEV review video. No publishing or model calls."""
from __future__ import annotations
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path


def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def checked(command, timeout=120, binary=False):
    p = subprocess.run(command, capture_output=True, timeout=timeout,
                       text=not binary, errors=None if binary else 'replace')
    if p.returncode:
        err = p.stderr.decode('utf-8', 'replace') if binary else p.stderr
        raise RuntimeError('MEDIA_TOOL_FAILURE:' + str(p.returncode) + ':' + err[-400:])
    return p


def hamming(a, b):
    return (a ^ b).bit_count()


def dhash(frame):
    assert len(frame) == 72
    value = 0
    for y in range(8):
        for x in range(8):
            value = (value << 1) | int(frame[y * 9 + x] > frame[y * 9 + x + 1])
    return value


def loop_candidates(hashes, sequence=4, min_gap=10, tolerance=5, max_results=80):
    """Candidate repeat windows, not final semantic or copyright judgments."""
    hits = []
    for left in range(max(0, len(hashes) - sequence + 1)):
        for right in range(left + min_gap, len(hashes) - sequence + 1):
            if max(hamming(hashes[left+i], hashes[right+i]) for i in range(sequence)) <= tolerance:
                hits.append({'first_second': left, 'again_second': right})
                if len(hits) >= max_results:
                    return hits
    return hits


def within_root(path, root):
    return Path(path).resolve().is_relative_to(Path(root).resolve())


def audit_video(path, output_dir, ffmpeg=None, ffprobe=None):
    source = Path(path).resolve()
    output = Path(output_dir).resolve()
    if not source.is_file():
        raise RuntimeError('VIDEO_MISSING')
    ffmpeg = ffmpeg or shutil.which('ffmpeg')
    ffprobe = ffprobe or shutil.which('ffprobe')
    if not ffmpeg or not ffprobe:
        raise RuntimeError('FFMPEG_OR_FFPROBE_MISSING')
    output.mkdir(parents=True, exist_ok=True)
    probe = json.loads(checked([str(ffprobe), '-v', 'error', '-show_entries',
                                'format=duration,size:stream=codec_type,width,height,codec_name',
                                '-of', 'json', str(source)], 30).stdout)
    streams = probe.get('streams', [])
    if not any(x.get('codec_type') == 'video' for x in streams) or not any(x.get('codec_type') == 'audio' for x in streams):
        raise RuntimeError('AUDIO_OR_VIDEO_MISSING')
    duration = float(probe['format'].get('duration') or 0)
    if duration < 10:
        raise RuntimeError('RENDER_TOO_SHORT')
    # Decode every frame and both streams. Never copy a file before verifying it.
    checked([str(ffmpeg), '-hide_banner', '-nostdin', '-v', 'error', '-xerror', '-i', str(source),
             '-f', 'null', '-'], max(120, int(duration * 2 + 30)))
    result = {'path': str(source), 'sha256': digest(source), 'duration_seconds': round(duration, 3),
              'full_decode': 'PASS', 'streams': streams, 'status': 'HOLD_INDEPENDENT_REVIEW'}
    faults = []
    review_flags = []
    # Objective integrated loudness and true-peak evidence.
    try:
        p = checked([str(ffmpeg), '-hide_banner', '-nostdin', '-i', str(source), '-vn',
                     '-af', 'loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json', '-f', 'null', '-'],
                    max(90, int(duration * 2 + 30)))
        matches = re.findall(r'\{[^{}]*"input_i"[^{}]*\}', p.stderr, flags=re.S)
        doc = json.loads(matches[-1]) if matches else {}
        def number(name):
            try:
                return float(doc[name])
            except (ValueError, TypeError, KeyError):
                return None
        lufs, peak = number('input_i'), number('input_tp')
        result['loudness'] = {'integrated_lufs': lufs, 'true_peak_dbtp': peak}
        if lufs is None or not -15.0 <= lufs <= -13.0:
            faults.append('LOUDNESS_OUTSIDE_-14_PLUS_MINUS_1')
        if peak is None or peak > -1.5:
            faults.append('TRUE_PEAK_NOT_VERIFIED_OR_TOO_HIGH')
    except Exception as e:
        result['loudness'] = {'error': str(e)[:250]}
        faults.append('LOUDNESS_MEASUREMENT_FAILED')
    # Black frames and exact-visual repeat candidates. A stationary photograph alone
    # is not considered an editorial defect; candidate intervals require review.
    try:
        p = checked([str(ffmpeg), '-hide_banner', '-nostdin', '-i', str(source),
                     '-vf', 'blackdetect=d=0.12:pix_th=0.06', '-an', '-f', 'null', '-'],
                    max(90, int(duration * 2 + 30)))
        result['black_segments'] = [dict(start=float(a), end=float(b)) for a,b in
                                    re.findall(r'black_start:(\d+(?:\.\d+)?)\s+black_end:(\d+(?:\.\d+)?)', p.stderr)][:80]
        if result['black_segments']:
            faults.append('BLACK_SEGMENTS_FOR_REVIEW')
    except Exception as e:
        result['black_segments'] = []
        faults.append('BLACK_DETECTION_FAILED:' + str(e)[:100])
    try:
        p = checked([str(ffmpeg), '-hide_banner', '-nostdin', '-v', 'error', '-i', str(source),
                     '-vf', 'fps=1,scale=9:8:flags=bilinear,format=gray',
                     '-an', '-f', 'rawvideo', '-pix_fmt', 'gray', '-'],
                    max(90, int(duration * 2 + 30)), binary=True)
        frame_data = p.stdout
        hashes = [dhash(frame_data[k:k+72]) for k in range(0, len(frame_data) - 71, 72)]
        result['visual_repeat_candidates'] = loop_candidates(hashes)
        result['visual_repeat_count_is_capped'] = len(result['visual_repeat_candidates']) >= 80
        if result['visual_repeat_candidates']:
            # Four-second perceptual matches can also identify static photos.
            # Keep the exact timestamps for review; never call them proven loops.
            review_flags.append('REPETITIVE_VISUAL_CANDIDATES_REVIEW_REQUIRED')
    except Exception as e:
        result['visual_repeat_candidates'] = []
        faults.append('REPETITION_CHECK_FAILED:' + str(e)[:100])
    try:
        contact = output / 'contact_sheet.jpg'
        checked([str(ffmpeg), '-hide_banner', '-nostdin', '-v', 'error', '-y', '-i', str(source),
                 '-vf', 'fps=1/9,scale=320:180:force_original_aspect_ratio=decrease,'
                        'pad=320:180:(ow-iw)/2:(oh-ih)/2:color=black,tile=4x4',
                 '-frames:v', '1', str(contact)], max(90, int(duration + 30)))
        result['contact_sheet'] = str(contact)
    except Exception as e:
        result['contact_sheet_error'] = str(e)[:250]
        faults.append('CONTACT_SHEET_FAILED')
    # These are evidence gaps, NOT observed failures.  Do not count them as
    # repaired or failing defects until render-bound receipts or judges exist.
    result['unverified'] = [
        'CAPTION_COLLISION_UNVERIFIED', 'RAW_SOUNDBITES_UNVERIFIED',
        'SA_NAME_PRONUNCIATION_UNVERIFIED', 'GAMBLING_QR_UNVERIFIED',
        'NATIVE_RENDER_MOTION_PROOF_UNVERIFIED', 'INDEPENDENT_JUDGE_UNVERIFIED',
        'OWNER_APPROVAL_PENDING',
    ]
    result['review_flags'] = review_flags
    result['faults'] = faults  # objective failures only (backwards-compatible key)
    result['objective_faults'] = list(faults)
    result['status'] = 'HOLD_INDEPENDENT_REVIEW'  # never auto-promote based on this audit
    report = output / 'media_evidence.json'
    report.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
    return result
