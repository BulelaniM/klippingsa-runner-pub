"""Ground-truth control video ingestion. Sources are analyzed, never republished.

Use only footage the operator is permitted to download for local private analysis.
Metadata/parity is evidence derived from actual MP4 files, never URL guesses.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
import re
import shutil
import statistics
import subprocess
import sys
from pathlib import Path
from typing import Any

CHANNELS = ('klippingsa', 'cold_joburg', 'paper_trail')
VIDEO_EXT = {'.mp4', '.mkv', '.mov', '.webm'}
FRAME_SIZE = (400, 225)


def run(cmd: list[str], timeout: int = 240, *, allow_failure: bool = False) -> subprocess.CompletedProcess:
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       timeout=timeout, text=True, errors='replace')
    if p.returncode and not allow_failure:
        raise RuntimeError(f'COMMAND_FAILED_{p.returncode}: {cmd[0]}: {p.stderr[-600:]}')
    return p


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def probe(video: Path) -> dict[str, Any]:
    p = run(['ffprobe', '-v', 'error', '-show_entries',
             'format=duration,size:stream=codec_type,codec_name,width,height,r_frame_rate',
             '-of', 'json', str(video)], timeout=30)
    v = json.loads(p.stdout)
    if not any(s.get('codec_type') == 'video' for s in v.get('streams', [])):
        raise ValueError('VIDEO_STREAM_MISSING')
    dur = float(v.get('format', {}).get('duration', 0))
    if not math.isfinite(dur) or dur <= 0:
        raise ValueError('BAD_DURATION')
    return v


def download_one(url: str, folder: Path, video_id: str) -> Path:
    """yt-dlp downloads a bounded 1080p copy; never fetches cookies or playlists."""
    try:
        import yt_dlp
    except ImportError as err:
        raise RuntimeError('YT_DLP_PYTHON_MODULE_NOT_INSTALLED') from err
    folder.mkdir(parents=True, exist_ok=True)
    existing = sorted(p for p in folder.glob(video_id + '.*') if p.suffix.lower() in VIDEO_EXT)
    if existing:
        return existing[0]
    args = [sys.executable, '-m', 'yt_dlp', '--no-playlist', '--no-overwrites', '--retries', '2',
            '--fragment-retries', '2', '--socket-timeout', '20', '--max-filesize', '550M',
            '--match-filters', 'duration <= 3600',
            '-f', 'bv*[height<=1080]+ba/b[height<=1080]/b',
            '--merge-output-format', 'mp4', '--remux-video', 'mp4',
            '-o', str(folder / (video_id + '.%(ext)s')), url]
    run(args, timeout=600)
    candidates = sorted(p for p in folder.glob(video_id + '.*') if p.suffix.lower() in VIDEO_EXT)
    if not candidates:
        raise RuntimeError('DOWNLOAD_DID_NOT_PRODUCE_VIDEO')
    return candidates[0]


def _frame(video: Path, second: float):
    from PIL import Image
    import io
    p = subprocess.run(['ffmpeg', '-nostdin', '-hide_banner', '-v', 'error',
                        '-ss', str(max(0, second)), '-i', str(video), '-frames:v', '1',
                        '-vf', f'scale={FRAME_SIZE[0]}:{FRAME_SIZE[1]}:force_original_aspect_ratio=decrease:flags=lanczos,'
                               f'pad={FRAME_SIZE[0]}:{FRAME_SIZE[1]}:(ow-iw)/2:(oh-ih)/2',
                        '-f', 'image2pipe', '-vcodec', 'png', '-'],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=45)
    if p.returncode:
        raise RuntimeError('FRAME_DECODE_FAILED:' + p.stderr.decode(errors='replace')[-180:])
    return Image.open(io.BytesIO(p.stdout)).convert('RGB')


def frame_features(image) -> dict[str, float]:
    from PIL import ImageFilter, ImageStat
    gray = image.convert('L')
    stats = ImageStat.Stat(gray)
    edges = gray.filter(ImageFilter.FIND_EDGES)
    bottom = gray.crop((0, int(gray.height * .7), gray.width, gray.height))
    edge_bottom = bottom.filter(ImageFilter.FIND_EDGES)
    return {'luma_mean': round(stats.mean[0] / 255, 4),
            'luma_std': round(stats.stddev[0] / 255, 4),
            'edge_strength': round(ImageStat.Stat(edges).mean[0] / 255, 4),
            'bottom_edge_density': round(ImageStat.Stat(edge_bottom).mean[0] / 255, 4)}


def scenes(video: Path, duration: float) -> dict[str, Any]:
    """FFmpeg scdet; scores are sourced only from analyzed first 240s."""
    covered = min(duration, 240)
    p = run(['ffmpeg', '-nostdin', '-hide_banner', '-v', 'info', '-t', str(covered),
             '-i', str(video), '-an', '-vf',
             'fps=6,scale=640:-2,scdet=t=10,metadata=print:key=lavfi.scd.time',
             '-f', 'null', '-'], timeout=230, allow_failure=True)
    match = [float(v) for v in re.findall(r'lavfi\.scd\.time=([0-9.]+)', p.stderr)]
    marks = sorted(set(round(x, 2) for x in match if 0 < x < covered))
    cuts = [0., *marks, covered]
    lengths = [b - a for a, b in zip(cuts, cuts[1:]) if b - a > .02]
    return {'analysis_seconds': round(covered, 2), 'scene_boundaries': marks[:150],
            'median_shot_seconds': round(statistics.median(lengths), 3) if lengths else None,
            'cuts_per_minute': round(len(marks) / max(covered, 1) * 60, 3),
            'scdet_exit': p.returncode}


def loudness(video: Path, duration: float) -> dict[str, Any]:
    covered = min(duration, 240)
    p = run(['ffmpeg', '-nostdin', '-hide_banner', '-v', 'info', '-t', str(covered),
             '-i', str(video), '-vn', '-sn', '-filter_complex', 'ebur128=peak=true',
             '-f', 'null', '-'], timeout=230, allow_failure=True)
    summary = p.stderr.rsplit('Integrated loudness:', 1)[-1]
    m = re.search(r'\bI:\s*(-?[0-9.]+)\s*LUFS', summary)
    pk = re.search(r'Peak:\s*(-?[0-9.]+)\s*dBFS', p.stderr)
    return {'analysis_seconds': round(covered, 2),
            'integrated_lufs': float(m.group(1)) if m else None,
            'true_peak_dbtp': float(pk.group(1)) if pk else None,
            'ebur128_exit': p.returncode}


def signalstats(video: Path, duration: float) -> dict[str, Any]:
    covered = min(duration, 240)
    p = run(['ffmpeg', '-nostdin', '-hide_banner', '-v', 'info', '-t', str(covered),
             '-i', str(video), '-an', '-vf',
             'fps=1/5,scale=320:-2,signalstats,metadata=print:key=lavfi.signalstats.YAVG',
             '-f', 'null', '-'], timeout=220, allow_failure=True)
    values = [float(x) for x in re.findall(r'lavfi\.signalstats\.YAVG=([0-9.]+)', p.stderr)]
    return {'mean_y_luma': round(statistics.mean(values), 3) if values else None,
            'samples': len(values), 'signalstats_exit': p.returncode}


def analyze(video: Path, *, frame_count: int = 9) -> tuple[dict[str, Any], list[Any]]:
    video = video.resolve(strict=True)
    if video.suffix.lower() not in VIDEO_EXT:
        raise ValueError('UNSUPPORTED_VIDEO_FORMAT')
    metadata = probe(video)
    duration = float(metadata['format']['duration'])
    samples = [duration * (i + 1) / (frame_count + 1) for i in range(frame_count)]
    frames = []
    features = []
    for second in samples:
        frame = _frame(video, second)
        frames.append(frame)
        features.append(frame_features(frame))
    metric = {name: round(statistics.median(f[name] for f in features), 4)
              for name in features[0]} if features else {}
    row = {'path': str(video), 'sha256': sha256(video),
           'bytes': video.stat().st_size, 'duration_seconds': round(duration, 3),
           'streams': metadata.get('streams', []), 'scene': scenes(video, duration),
           'loudness': loudness(video, duration), 'signalstats': signalstats(video, duration),
           'visual': metric, 'frame_sample_seconds': [round(x, 2) for x in samples],
           'transcription': 'UNVERIFIED_NOT_RUN',
           'copyright': 'ANALYSIS_ONLY_NO_REPUBLISHING_RIGHTS_ASSUMED'}
    return row, frames


def contact_sheet(rows: list[tuple[dict, list]], path: Path, channel: str) -> None:
    from PIL import Image, ImageDraw, ImageFont
    canvas = Image.new('RGB', (1920, 1080), '#101723')
    d = ImageDraw.Draw(canvas)
    font = ImageFont.truetype('C:/Windows/Fonts/arial.ttf', 26) if Path('C:/Windows/Fonts/arial.ttf').is_file() else ImageFont.load_default()
    # Evenly distribute 9 cells across *all* available reference controls.
    cells = []
    for row, frames in rows:
        for i, fr in enumerate(frames):
            cells.append((row, i, fr))
    ordered = []
    for i in range(9):
        refidx = i % len(rows)
        items = [(r, fi, im) for r, fi, im in cells if r['sha256'] == rows[refidx][0]['sha256']]
        ordered.append(items[(i // len(rows)) % len(items)])
    for n, (row, ix, fr) in enumerate(ordered):
        col, line = n % 3, n // 3
        x, y = 30 + col * 630, 24 + line * 353
        fr = fr.resize((600, 300), Image.Resampling.LANCZOS)
        canvas.paste(fr, (x, y))
        d.rectangle((x, y, x + 600, y + 300), outline='#A3B8CD', width=2)
        d.text((x + 10, y + 305), f'{channel}  |  {Path(row["path"]).stem[:22]}  |  t={row["frame_sample_seconds"][ix]:.0f}s',
               fill='#F0F4FF', font=font)
    path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(path, quality=90)


def manifest_validate(data: dict) -> None:
    for ch in CHANNELS:
        refs = data.get(ch, [])
        if not isinstance(refs, list) or not 1 <= len(refs) <= 3:
            raise ValueError('CHANNEL_CONTROL_COUNT_INVALID:' + ch)
        for item in refs:
            if not isinstance(item, dict) or not item.get('id'):
                raise ValueError('CONTROL_METADATA_INVALID:' + ch)
            link = item.get('url', '')
            local = item.get('local', '')
            if link and not re.match(r'^https://(?:www\.)?(?:youtube\.com/watch\?v=|youtu\.be/)', link):
                raise ValueError('CONTROL_URL_NOT_YOUTUBE:' + link)
            if not link and not local:
                raise ValueError('CONTROL_SOURCE_MISSING:' + ch)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument('--manifest', type=Path, required=True)
    p.add_argument('--dev-root', type=Path, required=True)
    p.add_argument('--download', action='store_true', help='Fetch user-supplied URLs with yt-dlp; no publication')
    p.add_argument('--channel', choices=CHANNELS)
    p.add_argument('--self-test', action='store_true')
    a = p.parse_args()
    data = json.loads(a.manifest.read_text(encoding='utf-8-sig'))
    manifest_validate(data)
    if a.self_test:
        print('CONTROL_MANIFEST_SELFTEST=PASS'); return 0
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        raise RuntimeError('FFMPEG_FFPROBE_MISSING')
    root = a.dev_root.resolve(strict=True)
    # All writes are under DEV. Nothing is accessed from production.
    controls_root = root / 'inputs' / 'control_videos'
    styles_root = root / 'styles'
    results = {}
    overall_hold = False
    for ch in ([a.channel] if a.channel else CHANNELS):
        analyzed = []
        failures = []
        for item in data[ch]:
            try:
                folder = controls_root / ch
                local = item.get('local')
                if local:
                    video = Path(local).expanduser().resolve(strict=True)
                else:
                    candidates = [f for f in folder.glob(item['id'] + '.*') if f.suffix.lower() in VIDEO_EXT] if folder.is_dir() else []
                    if candidates:
                        video = sorted(candidates)[0]
                    elif a.download:
                        video = download_one(item['url'], folder, item['id'])
                    else:
                        raise RuntimeError('NOT_DOWNLOADED')
                metrics, frames = analyze(video)
                metrics['source_id'] = item['id']
                metrics['original_url'] = item.get('url')
                analyzed.append((metrics, frames))
            except Exception as exc:
                failures.append({'source_id': item['id'], 'reason': f'{type(exc).__name__}:{str(exc)[:240]}'})
        out = styles_root / ch
        out.mkdir(parents=True, exist_ok=True)
        status = 'CONTROL_MEASURED' if analyzed else 'HOLD_NO_REAL_CONTROL_VIDEO'
        if len(analyzed) < len(data[ch]):
            status = 'HOLD_PARTIAL_REFERENCES' if analyzed else status
        if ch == 'cold_joburg' and len(data[ch]) < 2:
            status = 'HOLD_SECOND_TRUE_CRIME_REFERENCE_NOT_PROVIDED'
        payload = {'channel': ch, 'status': status,
                   'source': 'OBSERVED_LOCAL_MP4_MEASUREMENTS_NOT_STYLE_GUESSES',
                   'references': [x[0] for x in analyzed], 'failures': failures,
                   'coverage': len(analyzed), 'expected': len(data[ch]),
                   'downloaded_from_url': bool(a.download),
                   'release': 'HOLD_INDEPENDENT_REVIEW_AND_OWNER_APPROVAL'}
        dest = out / 'control_fingerprint.json'
        dest.write_text(json.dumps(payload, indent=2) + '\n', encoding='utf-8')
        if analyzed:
            contact_sheet(analyzed, out / 'control_contact_sheet.jpg', ch)
        results[ch] = {'status': status, 'analyzed': len(analyzed), 'missing': len(failures)}
        print(f'CONTROL_{ch.upper()}={status} analyzed={len(analyzed)} missing={len(failures)}')
        overall_hold |= status != 'CONTROL_MEASURED'
    receipt = root / '.autonomy' / 'teacher_sprint' / 'control_ingestion_receipt.json'
    receipt.parent.mkdir(parents=True, exist_ok=True)
    receipt.write_text(json.dumps(results, indent=2) + '\n', encoding='utf-8')
    print('CONTROL_INGEST_REPORT=' + str(receipt))
    print('CONTROL_INGEST=' + ('HOLD' if overall_hold else 'PASS'))
    return 3 if overall_hold else 0

if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as error:
        print('CONTROL_INGEST=FAIL:' + str(error)[:300])
        sys.exit(2)
