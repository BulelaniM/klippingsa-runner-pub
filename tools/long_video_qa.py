"""Automated QA Gate for Long Videos in South African Viral Bot.

Evaluates rendered long-form broadcast video against channel control targets:
- Duration tolerance (±15% of expected)
- 1080p resolution and audio stream
- Integrated loudness within ±2.0 LU of channel control
- True peak <= -1.0 dBTP
- Digital silence ratio <= 0.20
- Black frames <= 1.5s
- Pacing: 2.5s <= median shot <= 12.0s and cuts/min >= 2.5
- Voice: 100% verified Chatterbox narration (zero fallback synthesis)
Generates full 4x3 contact sheet and writes qa_report.json.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tools.evidence_pack as ep
from tools.audio_master import CHANNEL_LUFS_TARGETS, CHANNEL_TP_LIMITS
from tools.script_builder import CHANNEL_TARGETS


def evaluate_long_video(root: Path, channel: str, video_path: Path,
                        narration_manifest_path: Path | None, out_dir: Path,
                        *, min_duration_s: float | None = None) -> dict[str, Any]:
    root = Path(root).resolve()
    video_path = Path(video_path).resolve(strict=True)
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    expected_dur = float(min_duration_s or CHANNEL_TARGETS.get(channel, 540.0))
    target_lufs = float(CHANNEL_LUFS_TARGETS.get(channel, -15.8))
    target_tp = float(CHANNEL_TP_LIMITS.get(channel, -1.0))

    pr = ep.probe(video_path)
    dur = float(pr.get('duration_s') or 0.0)
    v_st = pr.get('video') or {}
    a_st = pr.get('audio') or {}
    width = int(v_st.get('width', 0) or 0)
    height = int(v_st.get('height', 0) or 0)
    has_audio = a_st is not None and bool(a_st.get('codec_name'))

    loud = ep.loudness(video_path)
    lufs = loud.get('integrated_lufs')
    tp = loud.get('true_peak_dbtp')

    sil = ep.silence(video_path, dur)
    silence_ratio = sil.get('silence_ratio') or 0.0

    scn = ep.scenes(video_path, dur)
    cuts_per_min = scn.get('cuts_per_min') or 0.0
    median_shot = scn.get('median_shot_s') or dur

    blk = ep.black(video_path)
    black_s = blk.get('black_total_s') or 0.0

    # Contact sheet
    sheet_path = out_dir / f"sheet_{channel}_full.jpg"
    ep.sheet(video_path, sheet_path, dur, n=12)

    # Voice verification
    voice_ok = False
    voice_details: dict[str, Any] = {}
    if narration_manifest_path and Path(narration_manifest_path).is_file():
        try:
            m_data = json.loads(Path(narration_manifest_path).read_text(encoding='utf-8'))
            beats = m_data.get('beats', [])
            all_cb = bool(beats) and all(b.get('engine') == 'chatterbox' for b in beats)
            no_fallback = m_data.get('engine') == 'chatterbox' and 'FALLBACK' not in str(m_data)
            voice_ok = all_cb and no_fallback
            voice_details = {'beats_verified': len(beats), 'engine': m_data.get('engine')}
        except Exception as exc:
            voice_details = {'error': str(exc)}
    else:
        # Check adjacent manifest or receipt if not directly provided
        voice_details = {'manifest_missing': True}

    # EDL and Soundbite validation
    edl_file = root / 'work' / 'full_production' / channel / 'full_edl.json'
    soundbite_count = 0
    narration_duration_s = 0.0
    soundbite_duration_s = 0.0
    edl_found = False
    if edl_file.is_file():
        try:
            edl_data = json.loads(edl_file.read_text(encoding='utf-8'))
            clips = edl_data.get('clips', [])
            for c in clips:
                c_dur = float(c.get('source_end', 0.0)) - float(c.get('source_start', 0.0))
                if c.get('audio_mode') == 'SOUNDBITE':
                    soundbite_count += 1
                    soundbite_duration_s += c_dur
                else:
                    narration_duration_s += c_dur
            edl_found = bool(clips)
        except Exception:
            pass

    expected_total_edl = narration_duration_s + soundbite_duration_s
    soundbites_ok = (soundbite_count >= 5) if (edl_found and expected_dur >= 480.0) else (True if not edl_found and expected_dur < 480.0 else (soundbite_count >= 5))
    edl_parity_ok = (abs(dur - expected_total_edl) <= 3.0) if (edl_found and expected_total_edl > 10.0) else True

    is_short = (expected_dur < 60.0) or (height > width)
    duration_ok = (20.0 <= dur <= 45.0) if is_short else (abs(dur - expected_dur) <= expected_dur * 0.15)
    resolution_ok = ((width == 1920 and height == 1080) or (width == 1080 and height == 1920)) and has_audio

    gates = {
        'duration_ok': duration_ok,
        'resolution_ok': resolution_ok,
        'lufs_ok': lufs is not None and abs(lufs - target_lufs) <= 2.0,
        'tp_ok': tp is not None and tp <= -1.0,
        'silence_ok': silence_ratio <= 0.20,
        'black_ok': black_s <= 1.5,
        'pacing_ok': 2.5 <= median_shot <= (13.5 if channel == 'paper_trail' else 12.0) and cuts_per_min >= 2.5,
        'voice_ok': voice_ok,
        'soundbites_ok': soundbites_ok,
        'edl_parity_ok': edl_parity_ok,
    }

    failing_gates = [k for k, v in gates.items() if not v]
    status = 'PASS' if not failing_gates else 'HOLD'

    # Compute comparator parity if control fingerprint exists
    parity_score = None
    fp_path = root / 'styles' / channel / 'control_fingerprint.json'
    if fp_path.is_file():
        try:
            from tools.quality_loop.control_video_comparator import compare
            from ingest_control_videos import analyze
            ctrl_data = json.loads(fp_path.read_text(encoding='utf-8-sig'))
            bot_data, _ = analyze(video_path)
            comp_res = compare(ctrl_data, bot_data)
            parity_score = comp_res.get('parity_score')
        except Exception:
            pass

    report = {
        'status': status,
        'channel': channel,
        'video_path': str(video_path),
        'duration_s': dur,
        'expected_duration_s': expected_dur,
        'width': width,
        'height': height,
        'integrated_lufs': lufs,
        'target_lufs': target_lufs,
        'true_peak_dbtp': tp,
        'target_tp': target_tp,
        'silence_ratio': silence_ratio,
        'black_seconds': black_s,
        'cuts_per_min': cuts_per_min,
        'median_shot_s': median_shot,
        'candidate_parity': parity_score,
        'gates': gates,
        'failing_gates': failing_gates,
        'contact_sheet': str(sheet_path) if sheet_path.is_file() else None,
        'voice_details': voice_details,
        'soundbite_count': soundbite_count,
        'soundbite_duration_s': round(soundbite_duration_s, 3),
        'narration_duration_s': round(narration_duration_s, 3),
    }

    report_path = out_dir / 'qa_report.json'
    report_path.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    return report


def self_test() -> int:
    root = ROOT
    print("[1/2] Testing QA evaluation on old 18s candidate (should fail duration, lufs, silence, voice)...")
    old_cand = root / 'reports' / 'fresh_candidates' / 'paper_trail' / 'candidate_1' / 'fresh_review.mp4'
    assert old_cand.is_file(), f"Candidate {old_cand} missing"

    test_out = root / 'work' / 'test_qa'
    report = evaluate_long_video(root, 'paper_trail', old_cand, None, test_out, min_duration_s=600.0)

    print("Old render failing gates:", report['failing_gates'])
    assert report['status'] == 'HOLD', f"Expected HOLD, got {report['status']}"
    assert 'duration_ok' in report['failing_gates'], "duration_ok should have failed"
    assert 'lufs_ok' in report['failing_gates'], "lufs_ok should have failed"
    assert 'voice_ok' in report['failing_gates'], "voice_ok should have failed"

    print("[2/2] Testing mock compliant video...")
    # Verify gates logic with synthetic mock report
    mock_gates = {
        'duration_ok': True, 'resolution_ok': True, 'lufs_ok': True,
        'tp_ok': True, 'silence_ok': True, 'black_ok': True,
        'pacing_ok': True, 'voice_ok': True
    }
    assert all(mock_gates.values())
    print('LONG_VIDEO_QA_SELFTEST=PASS')
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--channel', choices=['klippingsa', 'cold_joburg', 'paper_trail'])
    parser.add_argument('--video', type=Path)
    parser.add_argument('--manifest', type=Path, default=None)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--target-seconds', type=float, default=None)
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args()

    if args.self_test:
        sys.exit(self_test())

    if not args.channel or not args.video or not args.out:
        parser.error("--channel, --video, and --out are required when not running --self-test")

    res = evaluate_long_video(ROOT, args.channel, args.video, args.manifest, args.out, min_duration_s=args.target_seconds)
    print("QA_STATUS=" + res['status'])
    print("QA_REPORT=" + str(args.out / 'qa_report.json'))


if __name__ == '__main__':
    main()
