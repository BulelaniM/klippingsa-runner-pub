#!/usr/bin/env python3
"""Measure rendered-video QC requirements without modifying the media or pipeline."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path


LIMITS = {
    "freeze_seconds": {"long": 8.0, "short": 3.0},
    "average_shot_seconds": {"long": 6.0, "short": 3.0},
    "integrated_lufs": (-15.0, -13.0),
    "true_peak_dbfs_max": -1.5,
}


def run(args: list[str]) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode:
        raise RuntimeError(f"Command failed ({proc.returncode}): {' '.join(args)}\n{proc.stderr[-3000:]}")
    return proc


def ffmpeg_path() -> str:
    path = shutil.which("ffmpeg")
    if not path:
        raise RuntimeError("ffmpeg was not found on PATH")
    return path


def ffprobe_path() -> str:
    path = shutil.which("ffprobe")
    if not path:
        raise RuntimeError("ffprobe was not found on PATH")
    return path


def probe(video: Path) -> dict:
    raw = run([
        ffprobe_path(), "-v", "error", "-show_streams", "-show_format",
        "-of", "json", str(video),
    ])
    data = json.loads(raw.stdout)
    streams = data.get("streams", [])
    vstream = next((s for s in streams if s.get("codec_type") == "video"), None)
    astream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not vstream:
        raise RuntimeError("Input contains no video stream")
    if not astream:
        raise RuntimeError("Input contains no audio stream")
    duration = float(data.get("format", {}).get("duration") or vstream.get("duration") or 0)
    if duration <= 0:
        raise RuntimeError("Could not read a positive video duration")
    return {"duration": duration, "video": vstream, "audio": astream}


def filter_log(video: Path, expression: str) -> str:
    return run([
        ffmpeg_path(), "-hide_banner", "-nostats", "-i", str(video), "-vf", expression,
        "-an", "-f", "null", "-",
    ]).stderr


def measure_freezes(video: Path) -> tuple[float, int]:
    log = filter_log(video, "freezedetect=n=-55dB:d=1")
    values = [float(x) for x in re.findall(r"freeze_duration:\s*([0-9.]+)", log)]
    return max(values, default=0.0), len(values)


def measure_shots(video: Path, duration: float) -> tuple[float, int]:
    log = filter_log(video, "select='gt(scene,0.12)',showinfo")
    cuts = len(re.findall(r"\bn:\s*\d+\s+pts:", log))
    return duration / (cuts + 1), cuts


def measure_silence(video: Path) -> tuple[int, list[float]]:
    log = run([
        ffmpeg_path(), "-hide_banner", "-nostats", "-i", str(video), "-vn",
        "-af", "silencedetect=noise=-40dB:d=0.25", "-f", "null", "-",
    ]).stderr
    starts = [float(x) for x in re.findall(r"silence_start:\s*(-?[0-9.]+)", log)]
    return len(starts), starts


def measure_loudness(video: Path) -> tuple[float | None, float | None]:
    log = run([
        ffmpeg_path(), "-hide_banner", "-nostats", "-i", str(video), "-vn",
        "-af", "ebur128=peak=true", "-f", "null", "-",
    ]).stderr
    integrated = re.findall(r"\bI:\s*(-?[0-9.]+)\s*LUFS", log)
    peaks = re.findall(r"\bPeak:\s*(-?[0-9.]+)\s*dBFS", log)
    return (float(integrated[-1]) if integrated else None,
            float(peaks[-1]) if peaks else None)


def sidecar(video: Path, suffix: str, glob_suffix: str) -> Path | None:
    roots = [video.parent]
    for parent in video.parents:
        candidate = parent / "work" / "runs" / "tmp" / "voiceovers"
        if candidate.is_dir() and candidate not in roots:
            roots.append(candidate)
    for root in roots:
        exact = root / f"{video.stem}{suffix}"
        if exact.exists():
            return exact
        matches = sorted(root.glob(f"{video.stem}*{glob_suffix}"))
        if matches:
            return matches[0]
    return None


def parse_ass(video: Path) -> dict | None:
    # The renderer keeps its generated ASS next to the corresponding narration WAV.
    ass = sidecar(video, "_0.ass", ".ass")
    if not ass:
        return None
    text = ass.read_text(encoding="utf-8", errors="replace")
    height_match = re.search(r"(?mi)^PlayResY:\s*(\d+)", text)
    style = re.search(r"(?mi)^Style:\s*Default,(.+)$", text)
    events = []
    for line in text.splitlines():
        if not line.startswith("Dialogue:"):
            continue
        fields = line.split(",", 9)
        if len(fields) == 10:
            events.append((fields[1], fields[9]))
    if not height_match or not style:
        return {"path": str(ass), "error": "ASS PlayResY or Default style missing"}
    parts = [x.strip() for x in style.group(1).split(",")]
    try:
        font_px = float(parts[1])
        alignment = int(parts[17])
        margin_v = float(parts[20])
    except (IndexError, ValueError):
        return {"path": str(ass), "error": "could not parse ASS font/alignment/margin"}
    height = float(height_match.group(1))
    starts = [ass_time_seconds(x[0]) for x in events]
    first_caption = min(starts) if starts else None
    # ASS bottom-center alignment: the text box sits above the bottom margin.
    # Estimate the tallest event from its explicit \N line breaks and styled font size.
    line_counts = [max(1, len(re.split(r"\\N", re.sub(r"\{.*?\}", "", x[1])))) for x in events]
    line_count = max(line_counts, default=1)
    if alignment in (1, 2, 3):
        bottom = height - margin_v
        top = bottom - line_count * font_px * 1.25
    else:
        top = margin_v
        bottom = top + line_count * font_px * 1.25
    return {
        "path": str(ass), "play_res_y": height, "alignment": alignment,
        "font_px": font_px, "margin_v_px": margin_v,
        "caption_box_top_pct": top / height * 100,
        "caption_box_bottom_pct": bottom / height * 100,
        "first_caption_seconds": first_caption,
        "max_lines": line_count,
        "measurement_basis": "generated ASS layout estimate; not pixel OCR",
    }


def ass_time_seconds(value: str) -> float:
    hours, minutes, seconds = value.split(":")
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def measure_first_speech(video: Path) -> tuple[float | None, str]:
    wav = sidecar(video, "_0_narration.wav", "_narration.wav")
    if not wav:
        layout = parse_ass(video)
        if layout and layout.get("first_caption_seconds") is not None:
            return layout["first_caption_seconds"], f"first generated narration-caption cue proxy (isolated WAV unavailable): {layout['path']}"
        return None, "No isolated narration WAV or timed narration-caption sidecar found."
    log = run([
        ffmpeg_path(), "-hide_banner", "-nostats", "-i", str(wav),
        "-af", "silencedetect=noise=-40dB:d=0.02", "-f", "null", "-",
    ]).stderr
    end = re.search(r"silence_end:\s*([0-9.]+)", log)
    if end:
        return float(end.group(1)), f"isolated narration sidecar: {wav}"
    # No detected leading silence means the narration signal is active from sample zero.
    return 0.0, f"isolated narration sidecar has no leading -40 dB silence: {wav}"


def check(ok: bool | None, value, limit, note: str = "") -> dict:
    status = "PASS" if ok is True else "FAIL" if ok is False else "FAIL"
    result = {"status": status, "value": value, "limit": limit}
    if note:
        result["note"] = note
    return result


def evaluate(video: Path, short: bool) -> dict:
    info = probe(video)
    duration = info["duration"]
    max_freeze, freeze_hits = measure_freezes(video)
    avg_shot, cuts = measure_shots(video, duration)
    silence_hits, silence_starts = measure_silence(video)
    integrated, peak = measure_loudness(video)
    fmt = info["video"]
    tag = "short" if short else "long"
    freeze_limit = LIMITS["freeze_seconds"][tag]
    shot_limit = LIMITS["average_shot_seconds"][tag]

    results = {
        "video": str(video.resolve()),
        "profile": tag,
        "duration_seconds": round(duration, 3),
        "checks": {
            "longest_frozen_frame": check(max_freeze <= freeze_limit, round(max_freeze, 3), f"<= {freeze_limit}s", f"detected intervals={freeze_hits}"),
            "average_shot_length": check(avg_shot <= shot_limit, round(avg_shot, 3), f"<= {shot_limit}s", f"scene cuts={cuts}"),
            "digital_silence": check(silence_hits == 0, {"hits": silence_hits, "start_seconds": [round(x, 3) for x in silence_starts]}, "zero hits"),
            "integrated_loudness": check(integrated is not None and LIMITS["integrated_lufs"][0] <= integrated <= LIMITS["integrated_lufs"][1], integrated, "-14 LUFS +/-1"),
            "true_peak": check(peak is not None and peak <= LIMITS["true_peak_dbfs_max"], peak, "<= -1.5 dBFS"),
            "pixel_format_and_color": check(
                fmt.get("pix_fmt") == "yuv420p" and fmt.get("color_range") == "tv" and fmt.get("color_space") == "bt709",
                {"pix_fmt": fmt.get("pix_fmt"), "color_range": fmt.get("color_range"), "colorspace": fmt.get("color_space")},
                "yuv420p, tv, bt709",
            ),
        },
    }
    if short:
        speech, basis = measure_first_speech(video)
        layout = parse_ass(video)
        results["checks"]["first_spoken_word"] = check(speech is not None and speech <= 1.5, None if speech is None else round(speech, 3), "<= 1.5s", basis)
        if layout and "caption_box_top_pct" in layout:
            top, bottom = layout["caption_box_top_pct"], layout["caption_box_bottom_pct"]
            safe = top >= 60.0 and bottom <= 74.0
            value = {k: round(v, 2) if isinstance(v, float) else v for k, v in layout.items()}
            results["checks"]["caption_safe_zone"] = check(safe, value, "caption box entirely within 60%-74% frame height")
        else:
            results["checks"]["caption_safe_zone"] = check(False, layout, "caption box entirely within 60%-74% frame height", "ASS layout sidecar unavailable or invalid")
    results["status"] = "PASS" if all(c["status"] == "PASS" for c in results["checks"].values()) else "FAIL"
    return results


def save_report(video: Path, result: dict) -> Path:
    report_path = video.parent / "qc_report.json"
    payload = {"schema": "sa_viral_bot_qc_report_v1", "videos": {}}
    if report_path.exists():
        try:
            existing = json.loads(report_path.read_text(encoding="utf-8"))
            if existing.get("schema") == payload["schema"] and isinstance(existing.get("videos"), dict):
                payload = existing
        except (OSError, json.JSONDecodeError):
            pass
    payload["videos"][result["video"]] = result
    report_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("--short", action="store_true", help="Use Short-specific thresholds and checks")
    args = parser.parse_args()
    video = args.video.expanduser().resolve()
    if not video.is_file():
        print(f"FAIL  input_file: {video} does not exist", file=sys.stderr)
        return 2
    try:
        result = evaluate(video, args.short)
        report = save_report(video, result)
    except (RuntimeError, OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"FAIL  qc_gate: {exc}", file=sys.stderr)
        return 2
    print(f"QC_GATE={result['status']}  VIDEO={result['video']}  DURATION={result['duration_seconds']:.3f}s")
    for name, item in result["checks"].items():
        print(f"{item['status']:<4}  {name:<28} value={json.dumps(item['value'], ensure_ascii=False)}  limit={item['limit']}" + (f"  note={item['note']}" if item.get("note") else ""))
    print(f"REPORT={report}")
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
