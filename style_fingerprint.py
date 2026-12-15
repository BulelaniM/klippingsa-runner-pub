"""Reproducible, dependency-light editorial fingerprinting for KlippingSA.

The script measures observable video/audio properties. Scene/flash/face metrics
are sampled estimates, not a substitute for human review. OpenCV and FFmpeg are
optional at import time and reported when unavailable.
Python 3.11 compatible.
"""
from __future__ import annotations

import argparse
import array
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


def _run_json(cmd: list[str], timeout: float = 60.0) -> dict[str, Any]:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "command failed")[-1500:])
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("tool returned invalid JSON") from exc


def _ratio(value: Any) -> float | None:
    if value in (None, "", "0/0", "N/A"):
        return None
    try:
        if isinstance(value, str) and "/" in value:
            a, b = value.split("/", 1)
            return float(a) / float(b) if float(b) else None
        return float(value)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def probe_media(path: str | Path, ffprobe: str | None = None) -> dict[str, Any]:
    media_path = Path(path)
    if not media_path.is_file():
        raise FileNotFoundError("media file not found: " + str(media_path))
    binary = ffprobe or shutil.which("ffprobe") or "ffprobe"
    data = _run_json([
        binary, "-v", "error", "-show_streams", "-show_format",
        "-of", "json", str(media_path)
    ])
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not video:
        raise ValueError("no video stream found")
    fmt = data.get("format", {})
    duration = _ratio(video.get("duration")) or _ratio(fmt.get("duration"))
    fps = _ratio(video.get("avg_frame_rate")) or _ratio(video.get("r_frame_rate"))
    width = int(video.get("width") or 0)
    height = int(video.get("height") or 0)
    return {
        "path": str(media_path.resolve()),
        "file_name": media_path.name,
        "file_size_bytes": media_path.stat().st_size,
        "duration_s": round(float(duration or 0.0), 4),
        "width": width,
        "height": height,
        "fps": round(float(fps or 0.0), 4),
        "pixel_format": video.get("pix_fmt"),
        "video_codec": video.get("codec_name"),
        "audio_present": bool(audio),
        "audio_codec": audio.get("codec_name") if audio else None,
        "audio_sample_rate_hz": int(audio.get("sample_rate") or 0) if audio else None,
        "audio_channels": int(audio.get("channels") or 0) if audio else None,
        "container": fmt.get("format_name"),
        "orientation": (
            "portrait" if height > width else "landscape" if width > height else "square"
        ),
    }


def _ffmpeg_loudness(path: str | Path, ffmpeg: str | None = None) -> dict[str, Any]:
    binary = ffmpeg or shutil.which("ffmpeg")
    if not binary:
        return {"available": False, "reason": "ffmpeg not found"}
    command = [
        binary, "-hide_banner", "-nostats", "-i", str(path), "-vn", "-sn", "-dn",
        "-af", "loudnorm=I=-14:TP=-1:LRA=11:print_format=json",
        "-f", "null", "-"
    ]
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=150, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"available": False, "reason": str(exc)[:220]}
    match = re.search(r"\{\s*\"input_i\".*?\}", proc.stderr, re.S)
    if not match:
        return {"available": False, "reason": "loudnorm analysis unavailable"}
    try:
        raw = json.loads(match.group(0))
    except json.JSONDecodeError:
        return {"available": False, "reason": "loudnorm JSON could not be parsed"}
    def val(key: str) -> float | None:
        try:
            value = float(raw.get(key))
            return value if math.isfinite(value) else None
        except (TypeError, ValueError):
            return None
    return {
        "available": True,
        "integrated_lufs": val("input_i"),
        "loudness_range_lu": val("input_lra"),
        "true_peak_dbtp": val("input_tp"),
        "threshold_lufs": val("input_thresh"),
    }


def _audio_activity(path: str | Path, ffmpeg: str | None = None,
                    window_s: float = 0.1, timeout: float = 150.0) -> dict[str, Any]:
    """Estimate silence and transient peaks from downsampled mono PCM."""
    binary = ffmpeg or shutil.which("ffmpeg")
    if not binary:
        return {"available": False, "reason": "ffmpeg not found"}
    cmd = [
        binary, "-hide_banner", "-loglevel", "error", "-i", str(path),
        "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"
    ]
    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"available": False, "reason": str(exc)[:220]}
    if proc.returncode != 0 or not proc.stdout:
        reason = proc.stderr.decode("utf-8", "replace")[-240:] if proc.stderr else "no decodable audio"
        return {"available": False, "reason": reason}
    pcm = array.array("h")
    usable = len(proc.stdout) - (len(proc.stdout) % 2)
    pcm.frombytes(proc.stdout[:usable])
    if not pcm:
        return {"available": False, "reason": "empty audio"}
    sample_rate = 8000
    samples_per_window = max(80, int(sample_rate * window_s))
    rms_values: list[float] = []
    peaks: list[float] = []
    for start in range(0, len(pcm), samples_per_window):
        chunk = pcm[start:start + samples_per_window]
        if not chunk:
            continue
        squares = sum(int(v) * int(v) for v in chunk) / len(chunk)
        rms_values.append(math.sqrt(squares))
        peaks.append(max(abs(int(v)) for v in chunk))
    silent_limit = 100.0  # approximately -50 dBFS RMS on signed 16-bit PCM
    silent_windows = sum(1 for value in rms_values if value < silent_limit)
    # Approximate transients from sharp RMS rises; this is not semantic SFX recognition.
    hits = 0
    last_hit = -10_000
    for i in range(1, len(rms_values) - 1):
        prev = rms_values[i - 1]
        now = rms_values[i]
        nxt = rms_values[i + 1]
        baseline = statistics.median(rms_values[max(0, i - 20):i]) if i else prev
        if now >= max(1400.0, baseline * 2.8, prev * 2.0) and now >= nxt * 1.25:
            if (i - last_hit) * window_s >= 0.3:
                hits += 1
                last_hit = i
    duration = len(pcm) / float(sample_rate)
    minutes = duration / 60.0 if duration else 0.0
    return {
        "available": True,
        "pcm_duration_s": round(duration, 3),
        "analysis_window_s": window_s,
        "silence_threshold_dbfs_rms_approx": -50.3,
        "silent_pct": round(100.0 * silent_windows / max(1, len(rms_values)), 4),
        "transient_peaks_per_min_approx": round(hits / minutes, 3) if minutes else 0.0,
        "note": "Transient peaks are a heuristic and are not proof of authored sound effects.",
    }


def _scan_video(path: str | Path, metadata: dict[str, Any], sample_fps: float = 2.0,
                analysis_fps: float = 8.0, ffmpeg: str | None = None) -> dict[str, Any]:
    try:
        import cv2
        import numpy as np
    except ImportError:
        return {"available": False, "reason": "OpenCV/NumPy unavailable"}
    binary = ffmpeg or shutil.which("ffmpeg")
    if not binary:
        return {"available": False, "reason": "ffmpeg not found"}
    duration = float(metadata.get("duration_s") or 0)
    width = int(metadata.get("width") or 0)
    height = int(metadata.get("height") or 0)
    if duration <= 0 or width <= 0 or height <= 0:
        return {"available": False, "reason": "duration or dimensions unavailable"}
    # FFmpeg decodes sequentially but emits only small sampled frames. This is
    # materially faster than decoding every original 1080p/4K frame in Python.
    if width >= height:
        out_w = 320
        out_h = max(2, int(round((height * out_w / width) / 2.0)) * 2)
    else:
        out_h = 320
        out_w = max(2, int(round((width * out_h / height) / 2.0)) * 2)
    analysis_fps = max(2.0, min(15.0, float(analysis_fps)))
    sample_fps = max(0.25, min(10.0, float(sample_fps)))
    scene_stride = max(1, int(round(analysis_fps / sample_fps)))
    command = [
        binary, "-hide_banner", "-loglevel", "error", "-i", str(path),
        "-vf", "fps=%s,scale=%d:%d" % (analysis_fps, out_w, out_h),
        "-an", "-sn", "-dn", "-f", "rawvideo", "-pix_fmt", "bgr24", "pipe:1"
    ]
    try:
        proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as exc:
        return {"available": False, "reason": str(exc)[:220]}
    if proc.stdout is None:
        proc.kill()
        return {"available": False, "reason": "could not open FFmpeg video pipe"}
    frame_bytes = out_w * out_h * 3
    luma_track: list[tuple[float, float]] = []
    saturation_track: list[tuple[float, float]] = []
    scene_times: list[float] = []
    black_samples = 0
    sample_count = 0
    face_samples = 0
    face_samples_with_face = 0
    potential_overlap_frames = 0
    caption_anchor_samples = 0
    previous_scene_gray = None
    face_classifier = None
    try:
        cascade_path = os.path.join(cv2.data.haarcascades, "haarcascade_frontalface_default.xml")
        if os.path.isfile(cascade_path):
            classifier = cv2.CascadeClassifier(cascade_path)
            if not classifier.empty():
                face_classifier = classifier
    except Exception:
        face_classifier = None
    try:
        while True:
            raw = proc.stdout.read(frame_bytes)
            if len(raw) != frame_bytes:
                break
            frame = np.frombuffer(raw, dtype=np.uint8).reshape((out_h, out_w, 3))
            t = sample_count / analysis_fps
            small_gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
            mean_luma = float(small_gray.mean())
            mean_sat = float(hsv[:, :, 1].mean())
            luma_track.append((t, mean_luma))
            saturation_track.append((t, mean_sat))
            if mean_luma < 16.0:
                black_samples += 1
            if sample_count % scene_stride == 0:
                if previous_scene_gray is not None:
                    diff = float(cv2.absdiff(small_gray, previous_scene_gray).mean()) / 255.0
                    if diff >= 0.12:
                        scene_times.append(t)
                previous_scene_gray = small_gray.copy()
                # Face boxes run only at about 2 Hz. Coordinates remain on a
                # proportionally scaled frame, and are used as a location cue only.
                if face_classifier is not None:
                    faces = face_classifier.detectMultiScale(small_gray, scaleFactor=1.1,
                                                              minNeighbors=4, minSize=(18, 18))
                    face_samples += 1
                    if len(faces):
                        face_samples_with_face += 1
                        if out_h > out_w:
                            y0, y1 = int(out_h * 0.53), int(out_h * 0.74)
                        else:
                            y0, y1 = int(out_h * 0.80), int(out_h * 0.97)
                        if any((y < y1 and y + h0 > y0 and x < out_w * 0.94 and x + w0 > out_w * 0.06)
                               for (x, y, w0, h0) in faces):
                            potential_overlap_frames += 1
                        caption_anchor_samples += 1
            sample_count += 1
    finally:
        try:
            proc.stdout.close()
        except Exception:
            pass
    try:
        stderr = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""
        return_code = proc.wait(timeout=10)
    except Exception:
        proc.kill()
        return {"available": False, "reason": "FFmpeg sample scan did not terminate cleanly"}
    if return_code != 0 or sample_count == 0:
        return {"available": False, "reason": (stderr or "no sampled frames")[-300:]}
    minutes = duration / 60.0 if duration else 0.0
    changes = len(scene_times)
    bw_runs = 0
    in_bw = False
    bw_run_start = 0.0
    for t, sat in saturation_track:
        bw = sat <= 20.0
        if bw and not in_bw:
            in_bw = True
            bw_run_start = t
        elif not bw and in_bw:
            if t - bw_run_start >= 0.5:
                bw_runs += 1
            in_bw = False
    if in_bw and saturation_track and saturation_track[-1][0] - bw_run_start >= 0.5:
        bw_runs += 1
    flashes = 0
    last_flash_t = -10.0
    for i in range(1, len(luma_track) - 1):
        t, luma = luma_track[i]
        prev_luma = luma_track[i - 1][1]
        next_luma = luma_track[i + 1][1]
        if luma - prev_luma >= 35.0 and luma - next_luma >= 28.0 and t - last_flash_t >= 0.5:
            flashes += 1
            last_flash_t = t
    return {
        "available": True,
        "analysis_sample_count": sample_count,
        "requested_scene_face_sample_fps": sample_fps,
        "brightness_flash_sample_fps": analysis_fps,
        "scene_change_threshold": 0.12,
        "visual_changes_per_min": round(changes / minutes, 3) if minutes else 0.0,
        "scene_change_count_sampled_approx": changes,
        "average_shot_s_approx": round(duration / (changes + 1), 3) if duration else None,
        "mean_frame_luma_0_255": round(statistics.fmean(v for _, v in luma_track), 3) if luma_track else None,
        "black_frame_pct_sampled": round(100.0 * black_samples / max(1, sample_count), 3),
        "bw_beats_per_min_approx": round(bw_runs / minutes, 3) if minutes else 0.0,
        "bw_run_count_sampled_approx": bw_runs,
        "flashes_per_min_approx": round(flashes / minutes, 3) if minutes else 0.0,
        "flash_detector_note": "Sampled luminance heuristic; brief flashes may be missed. Not a certified frame-level flash detector.",
        "face_detector_available": face_classifier is not None,
        "face_samples": face_samples,
        "face_samples_with_face_pct": round(100.0 * face_samples_with_face / max(1, face_samples), 3),
        "potential_face_caption_anchor_overlap_pct": (
            round(100.0 * potential_overlap_frames / max(1, caption_anchor_samples), 3)
            if caption_anchor_samples else None
        ),
        "face_overlap_note": "Potential overlap with an estimated caption-anchor band; this does not locate the actual rendered caption box or identify a person.",
    }


def fingerprint_video(path: str | Path, *, ffmpeg: str | None = None,
                      ffprobe: str | None = None, sample_fps: float = 2.0,
                      analysis_fps: float = 8.0) -> dict[str, Any]:
    metadata = probe_media(path, ffprobe=ffprobe)
    video = _scan_video(path, metadata, sample_fps=sample_fps, analysis_fps=analysis_fps, ffmpeg=ffmpeg)
    audio = _audio_activity(path, ffmpeg=ffmpeg)
    loudness = _ffmpeg_loudness(path, ffmpeg=ffmpeg) if metadata["audio_present"] else {
        "available": False, "reason": "no audio stream"
    }
    for key in ("contact_frames",):
        video.pop(key, None)
    return {
        "fingerprint_schema_version": "1.0",
        "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "media": metadata,
        "visual": video,
        "audio": {**audio, **loudness},
        "measurement_notes": [
            "Shot and B&W rates are sampled approximations, not frame-perfect edit decisions.",
            "Transient peaks are not proof of authored SFX.",
            "Potential face/caption-anchor overlap is a heuristic, not actual caption-box validation.",
        ],
    }


def load_profile(path: str | Path) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as stream:
        profile = json.load(stream)
    if not isinstance(profile, dict):
        raise ValueError("profile must be a JSON object")
    return profile


def style_distance(fingerprint: dict[str, Any], profile: dict[str, Any]) -> dict[str, Any]:
    """Weighted bounded distance for only those target metrics that are measured."""
    targets = profile.get("targets", {})
    tolerances = profile.get("tolerances", {})
    weights = profile.get("weights", {})
    measured = {
        **fingerprint.get("visual", {}),
        **fingerprint.get("audio", {}),
        **fingerprint.get("media", {}),
    }
    values = []
    included_weight = 0.0
    missing = []
    for metric, target in targets.items():
        value = measured.get(metric)
        tol = tolerances.get(metric)
        weight = weights.get(metric, 0.0)
        if not isinstance(value, (int, float)) or not isinstance(target, (int, float)) or not isinstance(tol, (int, float)) or tol <= 0 or weight <= 0:
            missing.append(metric)
            continue
        distance = min(1.0, abs(float(value) - float(target)) / float(tol))
        values.append((metric, round(distance, 4), round(float(weight), 4), value, target, tol))
        included_weight += float(weight)
    if not included_weight:
        return {"available": False, "reason": "profile has no comparable measured targets", "missing_metrics": missing}
    score = sum(distance * weight for _, distance, weight, _, _, _ in values) / included_weight
    return {
        "available": True,
        "style_distance": round(score, 4),
        "target_count_compared": len(values),
        "target_count_missing": len(missing),
        "metrics": [
            {"metric": name, "distance": d, "weight": w, "actual": value, "target": target, "tolerance": tol}
            for name, d, w, value, target, tol in values
        ],
        "missing_metrics": missing,
        "interpretation": "Lower is closer to this profile's measured targets; it does not establish editorial quality.",
    }


def write_contact_sheet(path: str | Path, output_path: str | Path, ffprobe: str | None = None) -> bool:
    """Generate a simple timestamped contact sheet if OpenCV and Pillow are installed."""
    try:
        import cv2
        from PIL import Image, ImageDraw
    except ImportError:
        return False
    metadata = probe_media(path, ffprobe=ffprobe)
    duration = metadata["duration_s"]
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return False
    frames = []
    interval = 8.0 if duration > 120 else 2.0
    try:
        t = 0.0
        while t < duration:
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
            ok, frame = cap.read()
            if ok:
                frame = cv2.cvtColor(cv2.resize(frame, (320, 180)), cv2.COLOR_BGR2RGB)
                frames.append((t, Image.fromarray(frame)))
            t += interval
    finally:
        cap.release()
    if not frames:
        return False
    columns = 4
    rows = math.ceil(len(frames) / columns)
    canvas = Image.new("RGB", (columns * 320, rows * 208), "#20232a")
    draw = ImageDraw.Draw(canvas)
    for i, (timestamp, image) in enumerate(frames):
        x = (i % columns) * 320
        y = (i // columns) * 208
        canvas.paste(image, (x, y))
        draw.text((x + 8, y + 184), "%.2fs" % timestamp, fill="white")
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out, quality=90)
    return True


def run_cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Measure an editorial style fingerprint.")
    parser.add_argument("video", help="Input video")
    parser.add_argument("--profile", help="Optional profile JSON to score against")
    parser.add_argument("--out", help="JSON report path (default: <video>.fingerprint.json)")
    parser.add_argument("--contact-sheet", help="Optional contact-sheet output path")
    parser.add_argument("--ffmpeg", help="Explicit FFmpeg executable path")
    parser.add_argument("--ffprobe", help="Explicit FFprobe executable path")
    parser.add_argument("--sample-fps", type=float, default=2.0)
    parser.add_argument("--analysis-fps", type=float, default=8.0)
    args = parser.parse_args(argv)
    result = fingerprint_video(args.video, ffmpeg=args.ffmpeg, ffprobe=args.ffprobe,
                               sample_fps=max(0.25, min(10.0, args.sample_fps)),
                               analysis_fps=max(2.0, min(15.0, args.analysis_fps)))
    if args.profile:
        result["style_distance"] = style_distance(result, load_profile(args.profile))
    output = Path(args.out) if args.out else Path(args.video).with_suffix(".fingerprint.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    contact = None
    if args.contact_sheet:
        contact = write_contact_sheet(args.video, args.contact_sheet, ffprobe=args.ffprobe)
    print(json.dumps({"report": str(output.resolve()), "contact_sheet_created": bool(contact),
                      "duration_s": result["media"]["duration_s"],
                      "visual_changes_per_min": result["visual"].get("visual_changes_per_min"),
                      "average_shot_s_approx": result["visual"].get("average_shot_s_approx"),
                      "integrated_lufs": result["audio"].get("integrated_lufs"),
                      "style_distance": result.get("style_distance", {}).get("style_distance")}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(run_cli())
