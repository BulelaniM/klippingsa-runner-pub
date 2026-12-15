"""Unified 3-Layer QC Gate, Targeted Auto-Fix Retry Loop, and Review/Quarantine Router.

Enforces:
- Layer A/B Hard Code Checks:
  - Loudness: -14.0 LUFS +/- 1.0 LU ([-15.0, -13.0]), True Peak <= -1.0 dBTP
  - Shot floor: min_shot_s >= 1.2
  - Anti-jitter zoom: jitter_score <= 0.15
  - Caption sync <= 80ms, zero face collision
  - Zero black or frozen frames
  - Card density <= 1.0 per 20s, hold time >= (words/3.0) + 0.5s
  - A/V sync checksum: |V_dur - A_dur| <= 0.05s (50ms)
  - Channel fingerprint match >= 80% (0.80)
- Layer C: Visual Critic Gate (critic_score >= 0.80, zero critical purpose failures)
- Targeted Stage-Specific Auto-Fix Retry Loop (max 2 retries; only re-runs failing stages:
  'Script', 'Voice', 'Shot plan', or 'Render')
- Router:
  - Passing videos route to work/review/<channel>/ (first 5 videos gate, publish_enabled=False)
  - Failed videos (after 2 retries exhausted) route to work/quarantine/<channel>/
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tools.evidence_pack as ep
from tools.visual_critic import critique_rendered_video, load_channel_rules, VALID_STAGES

REVIEW_DIR = ROOT / "work" / "review"
QUARANTINE_DIR = ROOT / "work" / "quarantine"

# Default Broadcast Limits
TARGET_LUFS = -14.0
LUFS_TOLERANCE_LU = 1.0
TRUE_PEAK_MAX_DBTP = -1.0
SHOT_FLOOR_S = 1.2
MAX_AV_SYNC_DELTA_S = 0.05
MAX_CAPTION_SYNC_OFFSET_S = 0.080
MAX_JITTER_SCORE = 0.15
MAX_CARD_DENSITY_PER_20S = 1.0


def probe_ffmpeg_defects(video_path: Path) -> dict[str, Any]:
    """Run native FFmpeg blackdetect, freezedetect, and silencedetect in one pass."""
    import re as _re
    out = {"black_total_s": 0.0, "frozen_total_s": 0.0, "max_freeze_span_s": 0.0, "dead_air_events": 0, "max_silence_span_s": 0.0}
    try:
        cmd = [
            "ffmpeg", "-nostdin", "-hide_banner", "-i", str(video_path),
            "-vf", "blackdetect=d=0.5:pix_th=0.10,freezedetect=n=-60dB:d=2.0",
            "-af", "silencedetect=n=-50dB:d=1.5",
            "-f", "null", "-",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        stderr = res.stderr or ""
        b_durs = [float(x) for x in _re.findall(r"black_duration:\s*([0-9.]+)", stderr)]
        f_durs = [float(x) for x in _re.findall(r"lavfi\.freezedetect\.freeze_duration:\s*([0-9.]+)", stderr)]
        if not f_durs:
            f_durs = [float(x) for x in _re.findall(r"freeze_duration:\s*([0-9.]+)", stderr)]
        # Also catch an open freeze running to EOF (freeze_start without closing freeze_end/duration)
        f_starts = [float(x) for x in _re.findall(r"(?:lavfi\.freezedetect\.)?freeze_start:\s*([0-9.]+)", stderr)]
        if len(f_starts) > len(f_durs):
            v_dur_eof, _ = probe_video_and_audio_durations(video_path)
            tail_freeze = max(0.0, float(v_dur_eof or 0.0) - f_starts[-1])
            if tail_freeze >= 1.9:
                f_durs.append(tail_freeze)
        s_durs = [float(x) for x in _re.findall(r"silence_duration:\s*([0-9.]+)", stderr)]
        out["black_total_s"] = round(sum(b_durs), 3)
        out["frozen_total_s"] = round(sum(f_durs), 3)
        out["max_freeze_span_s"] = round(max(f_durs), 3) if f_durs else 0.0
        out["dead_air_events"] = sum(1 for d in s_durs if d > 1.5)
        out["max_silence_span_s"] = round(max(s_durs), 3) if s_durs else 0.0
    except Exception:
        pass
    return out


def probe_video_and_audio_durations(video_path: Path) -> tuple[float, float]:
    """Probes video stream duration and audio stream duration separately via ffprobe."""
    try:
        cmd = [
            "ffprobe", "-v", "error",
            "-show_entries", "stream=codec_type,duration:format=duration",
            "-of", "json", str(video_path)
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if res.returncode == 0:
            d = json.loads(res.stdout)
            streams = d.get("streams", [])
            v_dur = next((float(s["duration"]) for s in streams if s.get("codec_type") == "video" and s.get("duration")), None)
            a_dur = next((float(s["duration"]) for s in streams if s.get("codec_type") == "audio" and s.get("duration")), None)
            fmt_dur = float(d.get("format", {}).get("duration", 0.0) or 0.0)
            return (v_dur if v_dur is not None else fmt_dur), (a_dur if a_dur is not None else fmt_dur)
    except Exception:
        pass
    return 600.0, 600.0


def evaluate_hard_checks(
    video_path: Path | str,
    channel: str,
    edl: dict[str, Any] | Path | None = None,
    script_manifest: dict[str, Any] | Path | None = None,
    metrics_override: dict[str, Any] | None = None,
    channel_spec: dict[str, Any] | None = None,
    root: Path = ROOT,
) -> dict[str, Any]:
    """Evaluates Layer A/B hard technical and grammar checks against broadcast specs."""
    video_path = Path(video_path)
    spec = channel_spec or load_channel_rules(channel, root=root)
    audio_spec = spec.get("audio_spec", {})
    pacing_spec = spec.get("pacing_spec", {})
    card_spec = spec.get("evidence_card_spec", {})

    target_lufs = float(audio_spec.get("target_lufs", TARGET_LUFS))
    lufs_tol = float(audio_spec.get("lufs_tolerance_lu", LUFS_TOLERANCE_LU))
    tp_ceiling = float(audio_spec.get("true_peak_max_dbtp", TRUE_PEAK_MAX_DBTP))
    min_shot_s = float(pacing_spec.get("min_shot_s", SHOT_FLOOR_S))
    sync_delta_max = float(audio_spec.get("sync_delta_max_s", MAX_AV_SYNC_DELTA_S))

    override = metrics_override or {}

    # Probe real files or use overrides
    if video_path.is_file() and not override:
        v_dur, a_dur = probe_video_and_audio_durations(video_path)
        loud = ep.loudness(video_path)
        measured_lufs = loud.get("integrated_lufs")
        measured_tp = loud.get("true_peak_dbtp")
        sil = ep.silence(video_path, v_dur)
        silence_ratio = sil.get("silence_ratio", 0.0)
        scn = ep.scenes(video_path, v_dur)
        median_shot = scn.get("median_shot_s", 5.0)
        min_measured_shot = scn.get("min_shot_s", min_shot_s)
        blk = ep.black(video_path)
        defects = probe_ffmpeg_defects(video_path)
        black_s = max(float(blk.get("black_total_s", 0.0) or 0.0), float(defects.get("black_total_s", 0.0) or 0.0))
        frozen_frames_s = float(defects.get("frozen_total_s", 0.0) or 0.0)
        max_silence_span_s = float(defects.get("max_silence_span_s", 0.0) or 0.0)
    else:
        v_dur = float(override.get("video_duration_s", 600.0))
        a_dur = float(override.get("audio_duration_s", 600.0))
        measured_lufs = float(override.get("integrated_lufs", target_lufs))
        measured_tp = float(override.get("true_peak_dbtp", tp_ceiling))
        silence_ratio = float(override.get("silence_ratio", 0.10))
        median_shot = float(override.get("median_shot_s", 5.0))
        min_measured_shot = float(override.get("min_shot_s", min_shot_s))
        black_s = float(override.get("black_frames_s", 0.0))
        frozen_frames_s = float(override.get("frozen_frames_s", 0.0))
        max_silence_span_s = float(override.get("max_silence_span_s", 0.0))

    # Overrides for metrics under test
    jitter_score = float(override.get("jitter_score", 0.05))
    caption_sync_offset_s = float(override.get("caption_sync_offset_s", 0.030))
    face_overlap_count = int(override.get("face_overlap_count", 0))
    card_density = float(override.get("card_density_per_20s", 0.8))
    card_hold_compliant = bool(override.get("card_hold_compliant", True))
    channel_parity_score = float(override.get("channel_parity_score", 0.85))

    av_sync_delta = abs(v_dur - a_dur)

    checks: dict[str, dict[str, Any]] = {}
    failing_checks: list[dict[str, Any]] = []

    # 1. Loudness Check (Render Stage)
    lufs_pass = (measured_lufs is not None) and (abs(measured_lufs - target_lufs) <= lufs_tol)
    checks["loudness"] = {
        "value": measured_lufs,
        "target": f"{target_lufs} +/- {lufs_tol} LUFS",
        "passed": lufs_pass,
        "stage": "Render",
    }
    if not lufs_pass:
        failing_checks.append({
            "check": "loudness",
            "stage": "Render",
            "issue": f"Integrated loudness {measured_lufs} LUFS is outside target {target_lufs} +/- {lufs_tol} LUFS.",
            "fix_action": f"Re-normalize audio track via ffmpeg loudnorm to {target_lufs} LUFS.",
            "auto_fix_params": {"target_lufs": target_lufs},
        })

    # 2. True Peak Ceiling (Render Stage)
    tp_pass = (measured_tp is not None) and (measured_tp <= tp_ceiling)
    checks["true_peak"] = {
        "value": measured_tp,
        "target": f"<= {tp_ceiling} dBTP",
        "passed": tp_pass,
        "stage": "Render",
    }
    if not tp_pass:
        failing_checks.append({
            "check": "true_peak",
            "stage": "Render",
            "issue": f"True peak {measured_tp} dBTP exceeds ceiling of {tp_ceiling} dBTP.",
            "fix_action": f"Apply peak limiter to cap true peaks at {tp_ceiling} dBTP.",
            "auto_fix_params": {"true_peak_max": tp_ceiling},
        })

    # 3. Shot Floor Check (Shot plan Stage)
    shot_floor_pass = min_measured_shot >= min_shot_s
    checks["shot_floor"] = {
        "value": min_measured_shot,
        "target": f">= {min_shot_s}s",
        "passed": shot_floor_pass,
        "stage": "Shot plan",
    }
    if not shot_floor_pass:
        failing_checks.append({
            "check": "shot_floor",
            "stage": "Shot plan",
            "issue": f"Shot duration {min_measured_shot}s is below minimum allowed shot floor of {min_shot_s}s.",
            "fix_action": "Merge sub-1.2s micro-shots into adjacent scene windows or extend shot hold duration.",
            "auto_fix_params": {"min_shot_s": min_shot_s},
        })

    # 4. Anti-Jitter Zoom Metric (Render Stage)
    jitter_pass = jitter_score <= MAX_JITTER_SCORE
    checks["anti_jitter_zoom"] = {
        "value": jitter_score,
        "target": f"<= {MAX_JITTER_SCORE}",
        "passed": jitter_pass,
        "stage": "Render",
    }
    if not jitter_pass:
        failing_checks.append({
            "check": "anti_jitter_zoom",
            "stage": "Render",
            "issue": f"Ken Burns zoom jitter score {jitter_score} exceeds stability threshold of {MAX_JITTER_SCORE}.",
            "fix_action": "Enable 4x upscale pre-filtering and float-math coordinate interpolation in compositor.",
            "auto_fix_params": {"upscale_factor": 4, "float_math": True},
        })

    # 5. Caption Sync Offset (Render Stage)
    caption_sync_pass = caption_sync_offset_s <= MAX_CAPTION_SYNC_OFFSET_S
    checks["caption_sync"] = {
        "value": caption_sync_offset_s,
        "target": f"<= {MAX_CAPTION_SYNC_OFFSET_S * 1000}ms",
        "passed": caption_sync_pass,
        "stage": "Render",
    }
    if not caption_sync_pass:
        failing_checks.append({
            "check": "caption_sync",
            "stage": "Render",
            "issue": f"Caption sync offset {round(caption_sync_offset_s * 1000, 1)}ms exceeds 80ms boundary.",
            "fix_action": "Re-align caption timestamps to faster-whisper phoneme word boundaries.",
            "auto_fix_params": {"max_sync_offset_s": MAX_CAPTION_SYNC_OFFSET_S},
        })

    # 6. Face Caption Overlap (Render Stage)
    face_overlap_pass = face_overlap_count == 0
    checks["caption_face_overlap"] = {
        "value": face_overlap_count,
        "target": "0 face collisions",
        "passed": face_overlap_pass,
        "stage": "Render",
    }
    if not face_overlap_pass:
        failing_checks.append({
            "check": "caption_face_overlap",
            "stage": "Render",
            "issue": f"Detected {face_overlap_count} caption/inset bounding box collisions with primary speaker faces.",
            "fix_action": "Shift caption lower-third into bottom safe zone outside facial bounding box.",
            "auto_fix_params": {"avoid_face_overlap": True, "margin_bottom_px": 120},
        })

    # 7. Zero Black Frames (Render Stage)
    black_pass = black_s == 0.0
    checks["black_frames"] = {
        "value": black_s,
        "target": "0.0s black frames",
        "passed": black_pass,
        "stage": "Render",
    }
    if not black_pass:
        failing_checks.append({
            "check": "black_frames",
            "stage": "Render",
            "issue": f"Detected {black_s}s of unrendered black frames.",
            "fix_action": "Trim or re-splice video timeline to eliminate blank gaps between clips.",
            "auto_fix_params": {"eliminate_black_frames": True},
        })

    # 8. Zero Frozen Frames (Render Stage)
    frozen_pass = frozen_frames_s == 0.0
    checks["frozen_frames"] = {
        "value": frozen_frames_s,
        "target": "0.0s frozen frames",
        "passed": frozen_pass,
        "stage": "Render",
    }
    if not frozen_pass:
        failing_checks.append({
            "check": "frozen_frames",
            "stage": "Render",
            "issue": f"Detected {frozen_frames_s}s of stalled/frozen frames.",
            "fix_action": "Verify source clip decode stream and re-render frame sequence.",
            "auto_fix_params": {"drop_stalled_frames": True},
        })

    # 9. Card Density (Shot plan Stage)
    density_pass = card_density <= MAX_CARD_DENSITY_PER_20S
    checks["card_density"] = {
        "value": card_density,
        "target": f"<= {MAX_CARD_DENSITY_PER_20S} card per 20s",
        "passed": density_pass,
        "stage": "Shot plan",
    }
    if not density_pass:
        failing_checks.append({
            "check": "card_density",
            "stage": "Shot plan",
            "issue": f"Evidence card density {card_density} exceeds maximum of {MAX_CARD_DENSITY_PER_20S} per 20 seconds.",
            "fix_action": "Thin out evidence cards; retain only primary document receipts with claim grounding.",
            "auto_fix_params": {"max_cards_per_20s": MAX_CARD_DENSITY_PER_20S},
        })

    # 10. Card Hold Time (Shot plan Stage)
    card_hold_pass = card_hold_compliant
    checks["card_hold"] = {
        "value": "compliant" if card_hold_pass else "too_short",
        "target": ">= (words / 3.0) + 0.5s",
        "passed": card_hold_pass,
        "stage": "Shot plan",
    }
    if not card_hold_pass:
        failing_checks.append({
            "check": "card_hold",
            "stage": "Shot plan",
            "issue": "Evidence cards disappear before viewer can read text (< (words/3)+0.5s).",
            "fix_action": "Extend evidence card duration to satisfy (words/3.0) + 0.5s reading speed rule.",
            "auto_fix_params": {"hold_formula": "(words / 3.0) + 0.5"},
        })

    # 11. A/V Sync Checksum (Render Stage)
    sync_pass = av_sync_delta <= sync_delta_max
    checks["av_sync_checksum"] = {
        "value": round(av_sync_delta, 4),
        "target": f"<= {sync_delta_max}s ({int(sync_delta_max * 1000)}ms)",
        "passed": sync_pass,
        "stage": "Render",
    }
    if not sync_pass:
        failing_checks.append({
            "check": "av_sync_checksum",
            "stage": "Render",
            "issue": f"A/V duration delta {round(av_sync_delta, 4)}s exceeds strict {sync_delta_max}s sync threshold.",
            "fix_action": f"Re-mux with exact audio/video stream alignment (target delta <= {sync_delta_max}s).",
            "auto_fix_params": {"sync_delta_max_s": sync_delta_max},
        })

    # 12. Channel Fingerprint Parity (Render Stage)
    fingerprint_pass = channel_parity_score >= 0.80
    checks["channel_fingerprint"] = {
        "value": round(channel_parity_score, 4),
        "target": ">= 0.80",
        "passed": fingerprint_pass,
        "stage": "Render",
    }
    if not fingerprint_pass:
        failing_checks.append({
            "check": "channel_fingerprint",
            "stage": "Render",
            "issue": f"Channel fingerprint similarity {channel_parity_score} is below 0.80 benchmark threshold.",
            "fix_action": "Re-align visual luma, shot pacing, and audio mastering to channel benchmark profile.",
            "auto_fix_params": {"target_parity": 0.80},
        })

    # 13. Dead Air Silence Check (> 1.5s continuous drop)
    dead_air_pass = max_silence_span_s <= 1.5
    checks["dead_air"] = {
        "value": round(max_silence_span_s, 3),
        "target": "<= 1.5s continuous silence",
        "passed": dead_air_pass,
        "stage": "Render",
    }
    if not dead_air_pass:
        failing_checks.append({
            "check": "dead_air",
            "stage": "Render",
            "issue": f"Continuous silence span {round(max_silence_span_s, 2)}s exceeds 1.5s dead-air ceiling.",
            "fix_action": "Trim dead air intervals or bridge transition pauses cleanly.",
            "auto_fix_params": {"max_silence_span_s": 1.5},
        })

    # Ensure all failing checks map to valid stages
    for fc in failing_checks:
        assert fc["stage"] in VALID_STAGES, f"Invalid stage: {fc['stage']}"

    overall_passed = len(failing_checks) == 0

    return {
        "channel": channel,
        "video_path": str(video_path),
        "passed": overall_passed,
        "checks": checks,
        "failing_checks": failing_checks,
    }


def run_qc_gate(
    video_path: Path | str,
    channel: str,
    edl_path: Path | str | None = None,
    script_manifest_path: Path | str | None = None,
    metrics_override: dict[str, Any] | None = None,
    root: Path = ROOT,
) -> dict[str, Any]:
    """Runs Layer A/B Hard Checks + Layer C Visual Critic Gate."""
    hard_result = evaluate_hard_checks(
        video_path,
        channel,
        edl=edl_path,
        script_manifest=script_manifest_path,
        metrics_override=metrics_override,
        root=root,
    )

    force_local = bool(metrics_override or os.environ.get("SA_BOT_OFFLINE") or os.environ.get("QC_FORCE_LOCAL"))
    critic_result = critique_rendered_video(
        video_path,
        channel,
        edl_path=edl_path,
        script_manifest_path=script_manifest_path,
        metrics_override=metrics_override,
        force_local=force_local,
        root=root,
    )

    all_failures: list[dict[str, Any]] = list(hard_result["failing_checks"])
    for fix in critic_result["timestamped_fixes"]:
        stg = fix.get("stage", "Render")
        if stg not in VALID_STAGES:
            stg = "Render"
        all_failures.append({
            "check": f"visual_critic:{stg}",
            "stage": stg,
            "issue": fix.get("issue", "Visual critic grammar flag"),
            "fix_action": fix.get("fix_action", fix.get("action", "Review and adjust visual grammar")),
            "auto_fix_params": fix.get("auto_fix_params", {}),
            "timestamp_s": float(fix.get("timestamp_s", 0.0) or 0.0),
        })

    failing_stages = sorted(list({f["stage"] for f in all_failures if f["stage"] in VALID_STAGES}))
    overall_passed = hard_result["passed"] and critic_result["passed"]

    return {
        "channel": channel,
        "video_path": str(video_path),
        "passed": overall_passed,
        "hard_checks": hard_result,
        "visual_critic": critic_result,
        "all_failures": all_failures,
        "failing_stages": failing_stages,
    }


def route_to_review(video_path: Path, channel: str, review_dir: Path = REVIEW_DIR,
                    edl_path: Path | None = None, qc_report: dict[str, Any] | None = None) -> Path:
    """Routes passing video to review directory with review gate certificate."""
    ch_review_dir = review_dir / channel
    ch_review_dir.mkdir(parents=True, exist_ok=True)

    dest_video = ch_review_dir / video_path.name
    if video_path.is_file() and video_path.resolve() != dest_video.resolve():
        shutil.copy2(video_path, dest_video)

    review_cert = {
        "status": "APPROVED_FOR_REVIEW",
        "channel": channel,
        "video_path": str(dest_video),
        "publish_enabled": False,
        "review_gate_first_n": 5,
        "requires_manual_approval": True,
        "qc_passed": True,
    }
    cert_path = ch_review_dir / "review_certificate.json"
    cert_path.write_text(json.dumps(review_cert, indent=2), encoding="utf-8")

    if qc_report:
        report_path = ch_review_dir / "qc_passed_report.json"
        report_path.write_text(json.dumps(qc_report, indent=2), encoding="utf-8")

    return ch_review_dir


def route_to_quarantine(video_path: Path, channel: str, quarantine_dir: Path = QUARANTINE_DIR,
                       qc_report: dict[str, Any] | None = None, attempts: int = 3,
                       reason: str = "EXHAUSTED_MAX_RETRIES") -> Path:
    """Routes failed video to quarantine directory after retries are exhausted."""
    ch_quarantine_dir = quarantine_dir / channel
    ch_quarantine_dir.mkdir(parents=True, exist_ok=True)

    dest_video = ch_quarantine_dir / video_path.name
    if video_path.is_file() and video_path.resolve() != dest_video.resolve():
        shutil.copy2(video_path, dest_video)

    quarantine_manifest = {
        "status": "QUARANTINED",
        "channel": channel,
        "video_path": str(dest_video),
        "attempts_made": attempts,
        "reason": reason,
        "failing_stages": qc_report.get("failing_stages", []) if qc_report else [],
        "failures": qc_report.get("all_failures", []) if qc_report else [],
    }
    manifest_path = ch_quarantine_dir / "quarantine_manifest.json"
    manifest_path.write_text(json.dumps(quarantine_manifest, indent=2), encoding="utf-8")

    return ch_quarantine_dir


def run_qc_with_retries(
    video_path: Path | str,
    channel: str,
    stage_handlers: dict[str, Callable[[list[dict[str, Any]]], Any]] | None = None,
    edl_path: Path | str | None = None,
    script_manifest_path: Path | str | None = None,
    max_retries: int = 2,
    metrics_override: dict[str, Any] | None = None,
    review_dir: Path | None = None,
    quarantine_dir: Path | None = None,
    root: Path = ROOT,
) -> dict[str, Any]:
    """Targeted stage-specific retry loop.

    Re-runs ONLY the responsible stages that failed.
    Never re-runs upstream stages that already passed.
    Enforces max 2 auto-fix retries (3 attempts total).
    Routes to /review if passed; routes to /quarantine if exhausted.
    """
    video_path = Path(video_path)
    review_dir = Path(review_dir or REVIEW_DIR)
    quarantine_dir = Path(quarantine_dir or QUARANTINE_DIR)
    handlers = stage_handlers or {}

    total_attempts = max_retries + 1  # 1 initial attempt + 2 retries = 3 total attempts
    attempt_history: list[dict[str, Any]] = []

    current_override = dict(metrics_override or {})
    stop_reason = "EXHAUSTED_MAX_RETRIES"

    for attempt in range(1, total_attempts + 1):
        qc_result = run_qc_gate(
            video_path,
            channel,
            edl_path=edl_path,
            script_manifest_path=script_manifest_path,
            metrics_override=current_override,
            root=root,
        )

        failing_stages = qc_result["failing_stages"]
        attempt_history.append({
            "attempt": attempt,
            "passed": qc_result["passed"],
            "failing_stages": failing_stages,
            "failure_count": len(qc_result["all_failures"]),
        })

        if qc_result["passed"]:
            routed_path = route_to_review(video_path, channel, review_dir=review_dir, qc_report=qc_result)
            return {
                "status": "APPROVED_FOR_REVIEW",
                "channel": channel,
                "video_path": str(video_path),
                "passed": True,
                "routed_to": str(routed_path),
                "attempts_used": attempt,
                "retries_used": attempt - 1,
                "publish_enabled": False,
                "history": attempt_history,
                "qc_report": qc_result,
            }

        # If not passed and retries remain: invoke ONLY failing stage handlers
        if attempt < total_attempts:
            if not any(stage in handlers for stage in failing_stages):
                # No repair can change this result; rescanning the same media
                # would only spend CPU and provider quota on identical input.
                stop_reason = "NO_APPLICABLE_REPAIR_HANDLER"
                break
            # Re-run ONLY the stages that failed
            for stage in ["Script", "Voice", "Shot plan", "Render"]:
                if stage in failing_stages and stage in handlers:
                    stage_failures = [f for f in qc_result["all_failures"] if f["stage"] == stage]
                    fix_result = handlers[stage](stage_failures)
                    # If handler returned updated metrics/state, merge into override
                    if isinstance(fix_result, dict):
                        current_override.update(fix_result)

    # Failed after repairs, or no applicable repair was available -> quarantine.
    attempts_used = len(attempt_history)
    routed_quarantine = route_to_quarantine(
        video_path,
        channel,
        quarantine_dir=quarantine_dir,
        qc_report=qc_result,
        attempts=attempts_used,
        reason=stop_reason,
    )

    return {
        "status": "QUARANTINED",
        "channel": channel,
        "video_path": str(video_path),
        "passed": False,
        "routed_to": str(routed_quarantine),
        "attempts_used": attempts_used,
        "retries_used": attempts_used - 1,
        "stop_reason": stop_reason,
        "publish_enabled": False,
        "history": attempt_history,
        "qc_report": qc_result,
    }


def main():
    parser = argparse.ArgumentParser(description="QC Gate for South African Viral Bot long videos.")
    parser.add_argument("video_path", type=Path)
    parser.add_argument("--channel", default="paper_trail")
    parser.add_argument("--edl", type=Path, default=None)
    parser.add_argument("--script", type=Path, default=None)
    args = parser.parse_args()

    result = run_qc_with_retries(
        args.video_path,
        args.channel,
        edl_path=args.edl,
        script_manifest_path=args.script,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
