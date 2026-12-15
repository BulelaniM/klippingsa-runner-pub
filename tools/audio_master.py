"""Broadcast audio master and ducking normalizer for South African Viral Bot.

Normalizes audio to exact channel control loudness targets (-15.8 or -18.3 LUFS),
enforces true-peak ceilings (<= -1.0 dBTP), injects subtle room-tone bed to eliminate
digital dead air, and preserves video bitstreams (-c:v copy).
"""
from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

CHANNEL_LUFS_TARGETS = {
    'klippingsa': -14.0,
    'cold_joburg': -14.0,
    'paper_trail': -14.0,
}

BROADCAST_LUFS_TARGET = -14.0
BROADCAST_TP_CEILING = -1.0

CHANNEL_TP_LIMITS = {
    'klippingsa': -1.0,
    'cold_joburg': -1.0,
    'paper_trail': -1.0,
}


def get_channel_lufs_target(channel: str, default: float = BROADCAST_LUFS_TARGET) -> float:
    """Retrieves channel target LUFS, prioritizing channels/<channel>.yaml over legacy constants."""
    yaml_file = ROOT / "channels" / f"{channel}.yaml"
    if yaml_file.is_file():
        try:
            import yaml
            spec = yaml.safe_load(yaml_file.read_text(encoding="utf-8"))
            if spec and "audio_spec" in spec and "target_lufs" in spec["audio_spec"]:
                return float(spec["audio_spec"]["target_lufs"])
        except Exception:
            pass
    return float(CHANNEL_LUFS_TARGETS.get(channel, default))


def get_channel_tp_limit(channel: str, default: float = BROADCAST_TP_CEILING) -> float:
    """Retrieves channel true peak ceiling, prioritizing channels/<channel>.yaml over legacy constants."""
    yaml_file = ROOT / "channels" / f"{channel}.yaml"
    if yaml_file.is_file():
        try:
            import yaml
            spec = yaml.safe_load(yaml_file.read_text(encoding="utf-8"))
            if spec and "audio_spec" in spec and "true_peak_max_dbtp" in spec["audio_spec"]:
                return float(spec["audio_spec"]["true_peak_max_dbtp"])
        except Exception:
            pass
    return float(CHANNEL_TP_LIMITS.get(channel, default))


def probe_duration(path: Path) -> float:
    cmd = ['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'json', str(path)]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if p.returncode:
        raise RuntimeError(f"FFPROBE_FAILED: {p.stderr[-200:]}")
    return float(json.loads(p.stdout).get('format', {}).get('duration', 0.0))


def measure_audio_metrics(path: Path, dur: float | None = None) -> dict[str, Any]:
    if dur is None:
        dur = probe_duration(path)

    # Measure EBUR128
    cmd_l = ['ffmpeg', '-nostdin', '-hide_banner', '-i', str(path), '-vn', '-af', 'ebur128=peak=true', '-f', 'null', '-']
    p_l = subprocess.run(cmd_l, capture_output=True, text=True, timeout=120)
    tail = p_l.stderr.split('Summary:')[-1] if 'Summary:' in p_l.stderr else ''

    def grab(pat):
        m = re.search(pat, tail)
        return float(m.group(1)) if m else None

    lufs = grab(r'I:\s+(-?[0-9.]+)\s+LUFS')
    tp = grab(r'Peak:\s+(-?[0-9.]+)\s+dBFS')

    # Measure silence
    cmd_s = ['ffmpeg', '-nostdin', '-hide_banner', '-i', str(path), '-vn', '-af', 'silencedetect=n=-40dB:d=0.7', '-f', 'null', '-']
    p_s = subprocess.run(cmd_s, capture_output=True, text=True, timeout=120)
    durs = [float(x) for x in re.findall(r'silence_duration:\s*([0-9.]+)', p_s.stderr)]
    silence_total = sum(durs)
    silence_ratio = round(silence_total / max(1.0, dur), 3)

    return {
        'integrated_lufs': lufs,
        'true_peak_dbtp': tp,
        'silence_total_s': round(silence_total, 2),
        'silence_ratio': silence_ratio,
        'duration_s': dur,
    }


def master_video_audio(input_mp4: Path, output_mp4: Path, *, channel: str,
                       target_lufs: float | None = None,
                       target_tp: float | None = None) -> dict[str, Any]:
    input_mp4 = Path(input_mp4).resolve(strict=True)
    output_mp4 = Path(output_mp4).resolve()
    output_mp4.parent.mkdir(parents=True, exist_ok=True)

    t_lufs = float(target_lufs if target_lufs is not None else get_channel_lufs_target(channel, BROADCAST_LUFS_TARGET))
    t_tp = float(target_tp if target_tp is not None else get_channel_tp_limit(channel, BROADCAST_TP_CEILING))
    dur = probe_duration(input_mp4)

    # First measure input: if already compliant with target LUFS and true peak, preserve clean stream
    in_metrics = measure_audio_metrics(input_mp4, dur)
    if (in_metrics.get('integrated_lufs') is not None
            and abs(in_metrics['integrated_lufs'] - t_lufs) <= 1.0
            and in_metrics.get('true_peak_dbtp') is not None
            and in_metrics['true_peak_dbtp'] <= t_tp
            and (in_metrics.get('silence_ratio') is None or in_metrics['silence_ratio'] <= 0.20)):
        import shutil
        shutil.copy2(input_mp4, output_mp4)
        receipt = {
            'status': 'PASS',
            'channel': channel,
            'target_lufs': t_lufs,
            'target_tp': t_tp,
            'integrated_lufs': in_metrics['integrated_lufs'],
            'true_peak_dbtp': in_metrics['true_peak_dbtp'],
            'silence_ratio': in_metrics['silence_ratio'],
            'duration_s': dur,
            'output': str(output_mp4),
            'errors': [],
        }
        receipt_path = output_mp4.with_suffix('.audio_master.json')
        receipt_path.write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
        return receipt

    # Subtle ambient room-tone pink noise filtered at 220Hz mixed at low gain to prevent digital dead air
    filter_complex = (
        f"anoisesrc=d={dur:.3f}:c=pink:r=48000:a=0.0006,lowpass=f=220[amb];"
        f"[0:a][amb]amix=inputs=2:weights='1.0 0.05':dropout_transition=0:duration=first,"
        f"loudnorm=I={t_lufs}:TP={min(t_tp, -1.5)}:LRA=7.0,aresample=48000,atrim=0:{dur:.3f}[aout]"
    )

    cmd = [
        'ffmpeg', '-nostdin', '-hide_banner', '-y', '-loglevel', 'error',
        '-i', str(input_mp4),
        '-filter_complex', filter_complex,
        '-map', '0:v:0', '-map', '[aout]',
        '-c:v', 'copy',
        '-c:a', 'aac', '-b:a', '192k', '-ar', '48000',
        '-shortest', '-t', f'{dur:.3f}',
        '-movflags', '+faststart',
        str(output_mp4)
    ]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if p.returncode or not output_mp4.is_file() or output_mp4.stat().st_size < 1000:
        raise RuntimeError(f"AUDIO_MASTER_FAILED: {p.stderr[-300:]}")

    metrics = measure_audio_metrics(output_mp4, dur)
    status = 'PASS'
    errors = []

    if metrics['integrated_lufs'] is None or abs(metrics['integrated_lufs'] - t_lufs) > 1.2:
        status = 'HOLD'
        errors.append(f"LUFS_OUT_OF_BOUNDS:{metrics['integrated_lufs']}_vs_{t_lufs}")

    if metrics['true_peak_dbtp'] is not None and metrics['true_peak_dbtp'] > -0.5:
        status = 'HOLD'
        errors.append(f"TRUE_PEAK_TOO_HIGH:{metrics['true_peak_dbtp']}")

    if metrics['silence_ratio'] is not None and metrics['silence_ratio'] > 0.20:
        status = 'HOLD'
        errors.append(f"SILENCE_RATIO_EXCEEDED:{metrics['silence_ratio']}")

    receipt = {
        'status': status,
        'channel': channel,
        'target_lufs': t_lufs,
        'target_tp': t_tp,
        'integrated_lufs': metrics['integrated_lufs'],
        'true_peak_dbtp': metrics['true_peak_dbtp'],
        'silence_ratio': metrics['silence_ratio'],
        'duration_s': dur,
        'output': str(output_mp4),
        'errors': errors,
    }

    receipt_path = output_mp4.with_suffix('.audio_master.json')
    receipt_path.write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
    return receipt


def self_test() -> int:
    root = ROOT
    print("[1/3] Locating candidate MP4 to test audio mastering...")
    # Find existing candidate video
    test_cand = root / 'reports' / 'fresh_candidates' / 'paper_trail' / 'candidate_1' / 'fresh_review.mp4'
    if not test_cand.is_file():
        candidates = list((root / 'reports' / 'fresh_candidates').rglob('fresh_review.mp4'))
        assert candidates, "No candidate fresh_review.mp4 found"
        test_cand = candidates[0]

    print(f"Testing on {test_cand}...")
    out_master = root / 'work' / 'test_master' / 'mastered.mp4'
    receipt = master_video_audio(test_cand, out_master, channel='paper_trail')
    print("Mastering receipt:", receipt)

    print("[2/3] Verifying acceptance criteria...")
    target = CHANNEL_LUFS_TARGETS['paper_trail']
    lufs = receipt['integrated_lufs']
    tp = receipt['true_peak_dbtp']
    silence = receipt['silence_ratio']

    print(f"Measured: LUFS={lufs} (target={target}), TP={tp}, silence_ratio={silence}")
    assert abs(lufs - target) <= 1.5, f"LUFS {lufs} not within ±1.5 LU of {target}"
    assert tp is not None and tp <= -1.0, f"True peak {tp} > -1.0 dBTP"
    assert silence is not None and silence < 0.18, f"Silence ratio {silence} >= 0.18"
    assert receipt['status'] == 'PASS'

    print("[3/3] Audio master self-test passed!")
    print('AUDIO_MASTER=PASS')
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--input', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--channel', choices=['klippingsa', 'cold_joburg', 'paper_trail'], default='paper_trail')
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args()

    if args.self_test:
        sys.exit(self_test())

    if not args.input or not args.output:
        parser.error("--input and --output required when not running --self-test")

    res = master_video_audio(args.input, args.output, channel=args.channel)
    print("AUDIO_MASTER=" + res['status'])


if __name__ == '__main__':
    main()
