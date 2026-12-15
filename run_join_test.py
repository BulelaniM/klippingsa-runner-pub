#!/usr/bin/env python3
"""Run a word-boundary/join-score diagnostic on a two-minute source sample.

Usage:
  python run_join_test.py path/to/source.mp4
  python run_join_test.py path/to/source.mp4 --start 120 --duration 120 --interval 20
  python run_join_test.py path/to/source.mp4 --captions path/to/captions.json

For accurate timing install requirements-smooth-edit.txt and allow faster-whisper's
chosen model to download once. Optional --captions JSON should be a list of [start,end,text]
triples or objects with start/end/text; these are estimated word spans, not word alignment.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import cut_scorer


def run(cmd, timeout=900):
    return subprocess.run([str(x) for x in cmd], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)


def duration_of(path: Path, ffprobe: str) -> float:
    r = run([ffprobe, "-v", "error", "-show_entries", "format=duration", "-of",
             "default=noprint_wrappers=1:nokey=1", str(path)], 30)
    if r.returncode:
        raise RuntimeError(f"ffprobe failed: {r.stderr[-400:]}")
    return float(r.stdout.strip() or 0)


def crop_sample(source: Path, dest: Path, start: float, duration: float, ffmpeg: str) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    r = run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(source),
             "-ss", f"{start:.3f}", "-t", f"{duration:.3f}",
             "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
             "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(dest)], 1200)
    if r.returncode or not dest.is_file() or dest.stat().st_size < 1024:
        raise RuntimeError("could not create two-minute test sample: " + (r.stderr or "")[-700:])
    return dest


def choose_boundaries(duration: float, interval: float, words: list[dict[str, Any]],
                      silences: list[dict[str, float]]) -> list[dict[str, Any]]:
    """Pick code-owned split points nearest each target, preferring measured silences."""
    targets = []
    t = interval
    while t < duration - 5.0:
        targets.append(t)
        t += interval
    candidates: list[tuple[float, float, str]] = []
    for span in silences:
        a, b = float(span["start"]), float(span["end"])
        if b - a >= 0.15:
            point = (a + b) / 2.0
            if 1.0 < point < duration - 1.0 and not cut_scorer.is_inside_word(point, words):
                candidates.append((point, 0.0, "silence_midpoint"))
    ordered = sorted(words, key=lambda w: float(w["start"]))
    for left, right in zip(ordered, ordered[1:]):
        gap = float(right["start"]) - float(left["end"])
        if gap > 0.015:
            point = (float(left["end"]) + float(right["start"])) / 2.0
            if 1.0 < point < duration - 1.0 and not cut_scorer.is_inside_word(point, words):
                candidates.append((point, 1.0 if gap < 0.12 else 0.15, "word_gap"))
    # Word starts/ends remain safe even when there is no measurable silence.
    for word in ordered:
        for point in (float(word["start"]), float(word["end"])):
            if 1.0 < point < duration - 1.0 and not cut_scorer.is_inside_word(point, words):
                candidates.append((point, 2.0, "word_edge"))

    selected: list[dict[str, Any]] = []
    last = 0.0
    for target in targets:
        feasible = [c for c in candidates if abs(c[0] - target) <= min(interval * 0.45, 7.0)
                    and c[0] - last >= 7.0]
        if not feasible:
            continue
        point, penalty, source = min(feasible, key=lambda c: abs(c[0] - target) + c[1])
        # Choose exact point once only; avoid a repeated split around dense word boundaries.
        if any(abs(point - old["time"]) < 2.0 for old in selected):
            continue
        selected.append({"time": round(point, 4), "target": round(target, 3), "boundary_source": source,
                         "distance_from_target": round(abs(point - target), 3)})
        last = point
    return selected


def words_text(words: list[dict[str, Any]], start: float, end: float) -> str:
    return " ".join(str(w.get("text", "")).strip() for w in words
                    if float(w.get("end", 0)) > start and float(w.get("start", 0)) < end).strip()


def render_edge_window(sample: Path, output: Path, start: float, end: float, ffmpeg: str) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.unlink(missing_ok=True)
    r = run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(sample),
             "-ss", f"{max(0.0, start):.4f}", "-t", f"{max(0.1, end-start):.4f}",
             "-vf", "fps=24,scale='min(640,iw)':-2:flags=lanczos,format=yuv420p",
             "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
             "-c:a", "aac", "-b:a", "96k", str(output)], 300)
    if r.returncode or not output.is_file() or output.stat().st_size < 512:
        raise RuntimeError("could not render join edge sample: " + (r.stderr or "")[-300:])
    return output


def load_captions(path: Path | None, *, offset_seconds: float = 0.0, duration_seconds: float | None = None):
    if path is None:
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("--captions JSON must be a list of [start,end,text] or {start,end,text} items")
    lines = []
    for row in data:
        if isinstance(row, dict):
            a, b, text = float(row["start"]), float(row["end"]), str(row.get("text", ""))
        elif isinstance(row, (list, tuple)) and len(row) >= 3:
            a, b, text = float(row[0]), float(row[1]), str(row[2])
        else:
            continue
        # JSON timestamps refer to the original source. Shift them into the cropped sample's clock.
        a, b = a - float(offset_seconds), b - float(offset_seconds)
        if duration_seconds is not None and (b <= 0 or a >= float(duration_seconds)):
            continue
        a = max(0.0, a)
        if duration_seconds is not None:
            b = min(float(duration_seconds), b)
        if b > a:
            lines.append((a, b, text))
    return lines


def main() -> int:
    ap = argparse.ArgumentParser(description="Inspect word-safe joins on a two-minute source sample")
    ap.add_argument("source", type=Path, help="source MP4 or another FFmpeg-readable video")
    ap.add_argument("--start", type=float, default=0.0, help="sample start time in source seconds")
    ap.add_argument("--duration", type=float, default=120.0, help="sample duration; default 120 seconds")
    ap.add_argument("--interval", type=float, default=20.0, help="target shot length for diagnostic joins")
    ap.add_argument("--model", default="base.en", help="faster-whisper model name")
    ap.add_argument("--language", default="en", help="ASR language; use an empty string to auto-detect")
    ap.add_argument("--captions", type=Path, help="optional caption JSON fallback; timestamps are estimates")
    ap.add_argument("--ffmpeg", default="ffmpeg")
    ap.add_argument("--ffprobe", default="ffprobe")
    ap.add_argument("--cache-dir", type=Path, default=Path("cache") / "join_test_words")
    ap.add_argument("--out", type=Path, default=Path("logs") / "sample_join_scores.json")
    args = ap.parse_args()
    source = args.source.resolve()
    if not source.is_file():
        ap.error(f"source file not found: {source}")
    if args.duration < 115:
        ap.error("use a sample of at least 115 seconds; default is the requested 2-minute sample")
    if args.interval < 8:
        ap.error("--interval must be at least 8 seconds")
    full_duration = duration_of(source, args.ffprobe)
    if args.start < 0 or args.start + args.duration > full_duration + 0.05:
        ap.error(f"requested {args.duration:.1f}s sample at {args.start:.1f}s, but source duration is {full_duration:.1f}s")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.cache_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="editorial_join_test_") as td:
        sample = crop_sample(source, Path(td) / "sample_120s.mp4", args.start, args.duration, args.ffmpeg)
        sample_id = hashlib.sha256(f"{source}:{args.start}:{args.duration}:{source.stat().st_size}".encode()).hexdigest()[:20]
        fallback = load_captions(args.captions, offset_seconds=args.start, duration_seconds=args.duration)
        timing = cut_scorer.get_word_timestamps(sample_id, sample, args.cache_dir,
            model_name=args.model, language=args.language, max_minutes=5,
            fallback_lines=fallback, ffprobe=args.ffprobe)
        words = timing.get("words", [])
        if not words:
            note = timing.get("note", "no word timestamps returned")
            print("ERROR: no word timings are available for the sample.")
            print(f"Reason: {note}")
            print("Install the optional dependency with: python -m pip install -r requirements-smooth-edit.txt")
            print("The first run also downloads the selected Whisper model. Alternatively provide --captions <captions.json>.")
            return 2
        if timing.get("quality") != "word_aligned":
            print("WARNING: using estimated word spans from captions; this checks the code path but does not prove speech-accurate cuts.")
        silence_path = args.cache_dir / f"{sample_id}.silences.json"
        silences = cut_scorer.detect_silences(sample, ffmpeg=args.ffmpeg, threshold_db=-35.0,
            min_duration=0.15, cache_file=silence_path)
        boundaries = choose_boundaries(args.duration, args.interval, words, silences)
        if not boundaries:
            print("ERROR: could not find safe join candidates in this sample. Try a different segment or interval.")
            return 3
        results = []
        failures = 0
        edge_dir = Path(td) / "edges"
        for index, entry in enumerate(boundaries, 1):
            point = float(entry["time"])
            inside = cut_scorer.is_inside_word(point, words)
            # 2 seconds on either side creates a small actual sample for acoustic/visual edge scoring.
            left_path = render_edge_window(sample, edge_dir / f"join_{index:02d}_left.mp4", max(0.0, point - 2.0), point, args.ffmpeg)
            right_path = render_edge_window(sample, edge_dir / f"join_{index:02d}_right.mp4", point, min(args.duration, point + 2.0), args.ffmpeg)
            clip_a = {"k": "clip", "s": max(0.0, point - 8.0), "e": point,
                      "text": words_text(words, max(0.0, point - 8.0), point)}
            clip_b = {"k": "clip", "s": point, "e": min(args.duration, point + 8.0),
                      "text": words_text(words, point, min(args.duration, point + 8.0))}
            scored = cut_scorer.score_join(clip_a, clip_b, words_a=words, words_b=words,
                silences_a=silences, silences_b=silences, media_a=left_path, media_b=right_path,
                ffmpeg=args.ffmpeg, threshold=70)
            passed = not inside and not scored["details"]["left_word_boundary_inside"] and not scored["details"]["right_word_boundary_inside"]
            if not passed:
                failures += 1
            row = {**entry, "join_id": f"sample_join_{index:02d}", "no_cut_inside_word": passed,
                   "code_score": scored["score"], "factor_scores": scored["factors"],
                   "issues": scored["issues"], "details": scored["details"],
                   "timing_quality": timing.get("quality"), "timing_note": timing.get("note", "")}
            results.append(row)
            f = scored["factors"]
            print(f"{point:7.3f}s | score {scored['score']:5.1f} | word={f['word_boundary']:5.1f} "
                  f"audio={f['boundary_loudness']:5.1f} sentence={f['sentence_completeness']:5.1f} "
                  f"pause={f['natural_pause']:5.1f} visual={f['visual_discontinuity']:5.1f} "
                  f"word-cut={'FAIL' if not passed else 'PASS'} | {entry['boundary_source']} | "
                  f"{', '.join(scored['issues']) if scored['issues'] else 'no code flags'}")
        report = {"source": str(source), "sample_start": args.start, "sample_duration_seconds": args.duration,
                  "timing_quality": timing.get("quality"), "timing_note": timing.get("note", ""),
                  "word_count": len(words), "silence_count": len(silences), "join_count": len(results),
                  "no_cut_inside_word_failures": failures, "joins": results}
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"\nSample: {args.duration:.1f}s; words: {len(words)} ({timing.get('quality')}); "
              f"silence intervals: {len(silences)}; scored joins: {len(results)}")
        print(f"Word-boundary acceptance: {'PASS' if failures == 0 else 'FAIL'} ({failures}/{len(results)} boundaries cut inside a word)")
        print(f"Detailed report: {args.out.resolve()}")
        return 0 if failures == 0 else 4


if __name__ == "__main__":
    raise SystemExit(main())
