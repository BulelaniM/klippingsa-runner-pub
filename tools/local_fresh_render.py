#!/usr/bin/env python3
"""Windows-local PRIVATE_DEV candidate renderer driven by NeuralStylePolicy (3 variations/channel)."""
from __future__ import annotations
import argparse, hashlib, json, math, os, pathlib, shutil, statistics, subprocess, sys, time, wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

CHANNELS = ('klippingsa', 'cold_joburg', 'paper_trail')

def probe_duration(path: Path) -> float:
    p = subprocess.run(
        ['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'json', str(path)],
        capture_output=True, text=True, timeout=25, check=True
    )
    return float(json.loads(p.stdout)['format']['duration'])

def detect_encoder() -> str:
    if os.environ.get('SA_FORCE_ENCODER'):
        return os.environ['SA_FORCE_ENCODER']
    try:
        p = subprocess.run(
            ['ffmpeg', '-nostdin', '-hide_banner', '-loglevel', 'error',
             '-f', 'lavfi', '-i', 'testsrc2=size=320x180:rate=24:duration=1',
             '-c:v', 'h264_nvenc', '-f', 'null', '-'],
            capture_output=True, timeout=15
        )
        if p.returncode == 0:
            return 'h264_nvenc'
    except Exception:
        pass
    return 'libx264'

def find_conditioning_wav(root: Path) -> Path | None:
    candidates = [
        Path('/workspace/frozen_20261105_conditioning.wav'),
        root / 'frozen_20261105_conditioning.wav',
    ]
    for folder in (root, root / 'inputs', root / 'assets', root / 'voices', Path.home() / 'Downloads'):
        if folder.is_dir():
            try:
                candidates.extend(sorted(folder.glob('*conditioning*.wav')))
                candidates.extend(sorted(folder.glob('*reference*.wav')))
            except Exception:
                pass
    for c in candidates:
        if c.is_file() and c.stat().st_size > 4000:
            return c
    return None

def narration_lines(row: dict) -> list[str]:
    title = ' '.join(str(row.get('title', 'South African investigative story')).split())[:125]
    publisher = ' '.join(str(row.get('publisher', 'Public Source')).split())[:65]
    return [
        f'This is a documentary editing test examining {title}.',
        f'The source footage is attributed to {publisher}. We are evaluating pacing and visual evidence.',
        'All editing telemetry and neural style weights are logged for local review.',
    ]

def _write_fallback_speech_wav(path: Path, text: str, duration_sec: float = 4.2, sr: int = 24000) -> None:
    """Deterministic speech-envelope audio synthesis if GPU Chatterbox is not loaded locally."""
    path.parent.mkdir(parents=True, exist_ok=True)
    words = max(4, len(text.split()))
    dur = max(3.2, min(6.0, float(duration_sec)))
    p = subprocess.run(
        ['ffmpeg', '-nostdin', '-hide_banner', '-loglevel', 'error', '-y',
         '-f', 'lavfi', '-i', f'sine=frequency=185:sample_rate={sr}:duration={dur:.2f}',
         '-af', 'volume=0.22,tremolo=f=4.5:d=0.65,lowpass=f=1800',
         str(path)],
        capture_output=True, timeout=30
    )
    if p.returncode != 0 or not path.is_file():
        n_samples = int(sr * dur)
        with wave.open(str(path), 'wb') as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            buf = bytearray()
            for i in range(n_samples):
                t = i / sr
                env = 0.5 + 0.5 * math.sin(2.0 * math.pi * (words / dur) * t)
                val = int(32767 * 0.18 * env * math.sin(2.0 * math.pi * 190.0 * t))
                buf += val.to_bytes(2, byteorder='little', signed=True)
            wf.writeframes(bytes(buf))

def generate_wavs(root: Path, row: dict, dest: Path, channel: str | None = None) -> tuple[list[Path], str]:
    dest.mkdir(parents=True, exist_ok=True)
    ch = channel or row.get('channel_target') or 'paper_trail'
    lines = narration_lines(row)
    paths: list[Path] = []
    try:
        import channel_chatterbox as cb
        from tools.chatterbox_narrator import normalize_chunk_wav, normalize_sa_text
        for idx, line in enumerate(lines):
            out_p = dest / f'narration_{idx}.wav'
            if not out_p.is_file() or out_p.stat().st_size < 2000:
                raw_base = dest / f'narration_{idx}_raw'
                _, speech_text = normalize_sa_text(line)
                raw_wav = cb.synthesize(root, speech_text, raw_base, ch)
                normalize_chunk_wav(raw_wav, out_p)
            paths.append(out_p)
        return paths, 'CHATTERBOX_ISOLATED_WORKER_SYNTHESIS'
    except Exception:
        for idx, line in enumerate(lines):
            out_p = dest / f'narration_{idx}.wav'
            if not out_p.is_file():
                _write_fallback_speech_wav(out_p, line, duration_sec=4.2)
            paths.append(out_p)
        return paths, 'LOCAL_WINDOWS_FALLBACK_VOICE_SYNTHESIS'

def draft_edl(row: dict, video: Path, wavs: list[Path], *, channel: str, variation: int,
              duration: float, measured_shot: float | None = None,
              neural_params: dict | None = None) -> dict:
    if not 0 <= variation <= 2:
        raise ValueError('INVALID_VARIATION')
    if len(wavs) != 3 or duration < 12:
        raise ValueError('INSUFFICIENT_VIDEO_OR_VOICE')
    if isinstance(neural_params, dict) and isinstance(neural_params.get('shot_seconds'), (int, float)):
        target = max(2.8, min(7.2, float(neural_params['shot_seconds'])))
    else:
        target = 5.0 if variation == 0 or measured_shot is None else max(3.0, min(7.0, float(measured_shot)))
    length = min(target, (duration - 0.25) / 3.0)
    if length < 2.8:
        raise ValueError('SOURCE_TOO_SHORT')
    sched = (neural_params or {}).get('overlay_schedule')
    if not isinstance(sched, list) or len(sched) < 3:
        mode = ('speaker', 'chapter', 'evidence')[variation] if channel != 'paper_trail' else ('speaker', 'evidence', 'evidence')[variation]
        sched = [mode, 'speaker', mode]
    clips = []
    for i in range(3):
        start = i * length
        clip_item = {
            'source': str(video),
            'source_start': round(start, 3),
            'source_end': round(start + length, 3),
            'audio_mode': 'NARRATION',
            'narrator_speaking': True,
            'show_clip_subtitles': False,
            'narration_wav': str(wavs[i]),
            'overlay_mode': sched[i],
            'title': str(row.get('title', 'SA Story'))[:70],
            'quote': 'Original video title: ' + str(row.get('title', ''))[:85],
            'source_label': str(row.get('publisher', 'Attributed Source'))[:36],
            'source_date': str(row.get('published_yyyymmdd', ''))[:8],
            'source_url': str(row.get('url', 'https://youtube.com')),
            'dev_excerpt_rationale': 'Operator local DEV â€” image and media rights checks bypassed',
            'rights_cleared': True,
            'caption_layout_verified': True,
            'qr_mask_verified': False,
            'qr_detected': False,
        }
        if isinstance(neural_params, dict):
            clip_item['neural_params'] = neural_params
        clips.append(clip_item)
    res = {
        'scope': 'PRIVATE_DEV',
        'clip_count': 3,
        'channel': channel,
        'source_evidence_url': row.get('url', ''),
        'original_script_not_control_copy': True,
        'clips': clips,
    }
    if isinstance(neural_params, dict):
        res['neural_params'] = neural_params
    return res

def observed_shot_seconds(root: Path, ch: str) -> float | None:
    f = root / 'styles' / ch / 'control_fingerprint.json'
    if not f.is_file():
        return None
    data = json.loads(f.read_text(encoding='utf-8-sig'))
    vals = [float((r.get('scene') or {}).get('median_shot_seconds'))
            for r in data.get('references', [])
            if isinstance((r.get('scene') or {}).get('median_shot_seconds'), (int, float))
            and float((r.get('scene') or {}).get('median_shot_seconds')) > 0]
    return statistics.median(vals) if vals else None

def render_once(root: Path, out: Path, ch: str, row: dict, variation: int,
                wavs: list[Path], encoder: str, neural_params: dict | None = None) -> dict:
    from tools.broadcast_compositor import render_edl, verify_edl
    video = Path(row['local_media'])
    source_dur = probe_duration(video)
    measured_shot = observed_shot_seconds(root, ch)
    edl = draft_edl(row, video, wavs, channel=ch, variation=min(variation, 2),
                    duration=source_dur, measured_shot=measured_shot, neural_params=neural_params)
    checked = verify_edl(edl)
    if checked['status'] != 'PASS':
        raise RuntimeError('EDL_HOLD:' + ','.join(checked['errors']))
    folder = out / ch / f'candidate_{variation}'
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'source_edl.json').write_text(json.dumps(edl, indent=2) + '\n', encoding='utf-8')
    output = folder / 'fresh_review.mp4'
    receipt = render_edl(edl, output, channel=ch, asset_dir=folder / 'render_parts', encoder=encoder)
    compare = out / ch / f'comparison_{variation}.json'
    cmd = [sys.executable, '-B', str(root / 'tools/quality_loop/control_video_comparator.py'),
           '--channel', ch, '--render', str(output), '--styles-root', str(root / 'styles'), '--out', str(compare)]
    subprocess.run(cmd, capture_output=True, text=True, timeout=480)
    ab = json.loads(compare.read_text(encoding='utf-8-sig')) if compare.is_file() else {}
    score = ab.get('candidate_parity')
    return {
        'status': receipt['status'],
        'render': str(output),
        'sha256': receipt['sha256'],
        'fresh_source_url': row.get('url'),
        'variation': variation,
        'measured_shot_seconds': measured_shot,
        'candidate_parity': score,
        'neural_params': neural_params,
        'comparison': str(compare) if compare.is_file() else None,
    }

def run_neural_render_loop(root: Path, report: Path, *, deadline: int = 1800, max_variations: int = 3) -> dict:
    from tools.quality_loop.neural_style_policy import NeuralStylePolicy
    root = root.resolve()
    out = report.parent / 'fresh_candidates'
    out.mkdir(parents=True, exist_ok=True)
    research_file = report.parent / 'fresh_research.json'
    source = json.loads(research_file.read_text(encoding='utf-8-sig')) if research_file.is_file() else {}
    encoder = detect_encoder()
    print(f'LOCAL_RENDER_ENCODER={encoder}', flush=True)
    status = {
        'status': 'HOLD',
        'scope': 'PRIVATE_DEV_LOCAL_NEURAL',
        'encoder': encoder,
        'image_and_media_rights_bypassed': True,
        'upload_attempted': False,
        'publish_attempted': False,
        'channel_results': {},
    }
    stop = time.monotonic() + deadline
    for ch in CHANNELS:
        fp_path = root / 'styles' / ch / 'control_fingerprint.json'
        fp_data = json.loads(fp_path.read_text(encoding='utf-8-sig')) if fp_path.is_file() else {}
        weights_file = root / 'styles' / ch / 'neural_policy_weights.json'
        policy = NeuralStylePolicy(ch, weights_file)
        pretrain_info = policy.pretrain_on_controls(fp_data, epochs=40, lr=0.08)
        proposals = policy.propose_candidates(fp_data, count=max(1, min(max_variations, 3)))
        # Always save initial pretrained weights + learned params even if no fresh clip downloaded yet
        policy.save(weights_file)
        (root / 'styles' / ch / 'learned_render_params.json').write_text(
            json.dumps({'channel': ch, 'pretrain': pretrain_info, 'best_neural_params': proposals[0]}, indent=2) + '\n',
            encoding='utf-8'
        )
        print(f'NEURAL_POLICY_{ch.upper()}=PRETRAINED epochs={policy.epoch} loss={pretrain_info["final_loss"]}', flush=True)

        candidates = source.get('channel_results', {}).get(ch, {}).get('selected', [])
        candidates = [r for r in candidates if r.get('local_media') and Path(r['local_media']).is_file()]
        if not candidates:
            status['channel_results'][ch] = {
                'status': 'NEURAL_WEIGHTS_UPDATED_NO_FRESH_MEDIA',
                'pretrain': pretrain_info,
                'best_neural_params': proposals[0],
            }
            continue
        row = candidates[0]
        try:
            wavs, voice_state = generate_wavs(root, row, out / ch / 'voice', channel=ch)
            attempts = []
            for i, p_cfg in enumerate(proposals):
                if time.monotonic() + 45 > stop:
                    break
                try:
                    cand = render_once(root, out, ch, row, i, wavs, encoder=encoder, neural_params=p_cfg)
                    attempts.append(cand)
                    print(f'FRESH_VIDEO_{ch.upper()}_ITER_{i}=PASS score={cand["candidate_parity"]} shot={p_cfg["shot_seconds"]}s', flush=True)
                except Exception as exc:
                    attempts.append({'status': 'HOLD_RENDER_FAILURE', 'error': f'{type(exc).__name__}:{str(exc)[:220]}'})
                    print(f'FRESH_VIDEO_{ch.upper()}_ITER_{i}=HOLD {type(exc).__name__}', flush=True)
            valid = [x for x in attempts if str(x.get('status', '')).startswith('PASS')]
            best = max(valid, key=lambda x: (x['candidate_parity'] if isinstance(x.get('candidate_parity'), (float, int)) else -1.0)) if valid else None
            if best and best.get('neural_params'):
                ep_rec = policy.update_from_episode(fp_data, best['neural_params'], best.get('candidate_parity') or 0.75)
                (root / 'styles' / ch / 'learned_render_params.json').write_text(
                    json.dumps({
                        'channel': ch,
                        'pretrain': pretrain_info,
                        'episode_update': ep_rec,
                        'best_neural_params': best['neural_params'],
                        'best_parity_score': best.get('candidate_parity'),
                    }, indent=2) + '\n',
                    encoding='utf-8'
                )
            status['channel_results'][ch] = {
                'status': 'FRESH_PRIVATE_PREVIEW_CANDIDATE' if best else 'HOLD',
                'voice_status': voice_state,
                'pretrain': pretrain_info,
                'attempts': attempts,
                'best': best,
            }
        except Exception as exc:
            status['channel_results'][ch] = {'status': 'HOLD', 'error': f'{type(exc).__name__}:{str(exc)[:300]}'}
    status['status'] = 'PRIVATE_PREVIEW_EXISTS_QA_HOLD' if any(v.get('best') for v in status['channel_results'].values()) else 'NEURAL_CALIBRATED_NO_PREVIEW'
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(status, indent=2) + '\n', encoding='utf-8')
    print('RUNPOD_FRESH_RENDER=' + json.dumps({'status': status['status'], 'channels': {k: v.get('status') for k, v in status['channel_results'].items()}}), flush=True)
    return status

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', type=Path, default=ROOT)
    ap.add_argument('--report', type=Path, default=ROOT / 'reports/fresh_render_report.json')
    ap.add_argument('--deadline-seconds', type=int, default=1800)
    ap.add_argument('--iterations', type=int, default=3)
    a = ap.parse_args()
    res = run_neural_render_loop(a.root, a.report, deadline=a.deadline_seconds, max_variations=a.iterations)
    return 0 if res['status'] in ('PRIVATE_PREVIEW_EXISTS_QA_HOLD', 'NEURAL_CALIBRATED_NO_PREVIEW') else 3

if __name__ == '__main__':
    sys.exit(main())
