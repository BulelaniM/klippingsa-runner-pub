"""Deterministic, non-LLM cut timing and join scoring for Editorial Pro.

The module deliberately separates moment selection (semantic) from exact timing.
All returned timestamps are computed from word/silence data in Python.
"""
from __future__ import annotations

import array
import hashlib
import json
import math
import re
import subprocess
import threading
from pathlib import Path
from typing import Any, Iterable

_FRAGMENT_STARTS = {"and", "but", "so", "like", "because", "which", "that", "then", "or", "although", "while", "if", "when", "um", "uh"}
_FRAGMENT_ENDS = {"and", "but", "so", "because", "if", "that", "which", "who", "whom", "whose", "to", "with", "of", "at", "for", "when", "while", "although", "or", "the", "a", "an", "into", "from", "by"}
_MODEL_LOCK = threading.RLock()
_MODEL: dict[str, Any] = {"name": None, "instance": None}


def _run(cmd: list[str], timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run([str(x) for x in cmd], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, encoding="utf-8", errors="replace", timeout=timeout)


def _word_record(start: float, end: float, text: str, probability: float | None = None,
                 estimated: bool = False) -> dict[str, Any]:
    return {"start": max(0.0, float(start)), "end": max(float(start), float(end)),
            "text": str(text or "").strip(), "probability": probability, "estimated": bool(estimated)}


def caption_lines_to_words(lines: Iterable, *, fallback_estimated: bool = True) -> list[dict[str, Any]]:
    """Spread caption words over cue duration as a marked fallback, never as true alignment."""
    out: list[dict[str, Any]] = []
    for cue in lines or []:
        try:
            start, end, text = float(cue[0]), float(cue[1]), str(cue[2] or "")
        except (TypeError, ValueError, IndexError, KeyError):
            continue
        parts = re.findall(r"\S+", text)
        if not parts or end <= start:
            continue
        weights = [max(1, len(re.sub(r"\W", "", p))) for p in parts]
        total = sum(weights) or len(parts)
        cursor = start
        for i, (token, weight) in enumerate(zip(parts, weights)):
            finish = end if i == len(parts) - 1 else cursor + (end - start) * weight / total
            out.append(_word_record(cursor, finish, token, estimated=fallback_estimated))
            cursor = finish
    out.sort(key=lambda w: (w["start"], w["end"]))
    return out


def get_word_timestamps(video_id: str, media_path: str | Path, cache_dir: str | Path, *,
                        model_name: str = "base.en", language: str = "en", max_minutes: float = 45,
                        fallback_lines: Iterable | None = None, ffprobe: str = "ffprobe") -> dict[str, Any]:
    """Return cached faster-whisper word timestamps, falling back to estimated caption word spans.

    Cache is invalidated when the source file size/mtime or model changes. A cache record's
    ``quality`` clearly states whether the data is genuinely word-aligned.
    """
    media = Path(media_path)
    cache_root = Path(cache_dir); cache_root.mkdir(parents=True, exist_ok=True)
    cache = cache_root / f"{re.sub(r'[^A-Za-z0-9_-]', '_', str(video_id))}.words.json"
    try:
        stat = media.stat()
        source_meta = {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
    except OSError:
        source_meta = {"size": 0, "mtime_ns": 0}
    if cache.exists():
        try:
            data = json.loads(cache.read_text("utf-8"))
            if (data.get("source") == source_meta and data.get("model") == model_name
                    and data.get("language", "en") == language and data.get("words")):
                return data
        except (OSError, json.JSONDecodeError):
            pass

    duration = 0.0
    try:
        r = _run([ffprobe, "-v", "error", "-show_entries", "format=duration", "-of",
                  "default=noprint_wrappers=1:nokey=1", str(media)], timeout=30)
        if r.returncode == 0:
            duration = float(r.stdout.strip() or 0)
    except Exception:
        duration = 0.0

    words: list[dict[str, Any]] = []
    quality = "word_aligned"
    note = ""
    if duration and duration > float(max_minutes) * 60:
        quality = "caption_estimate"
        note = f"source duration {duration:.1f}s exceeds local word-alignment limit"
    else:
        try:
            from faster_whisper import WhisperModel  # type: ignore
            with _MODEL_LOCK:
                if _MODEL["instance"] is None or _MODEL["name"] != model_name:
                    _MODEL["instance"] = WhisperModel(model_name, device="cpu", compute_type="int8")
                    _MODEL["name"] = model_name
                model = _MODEL["instance"]
            segments, _info = model.transcribe(str(media), language=language or None, vad_filter=True,
                                                word_timestamps=True)
            for segment in segments:
                for word in (getattr(segment, "words", None) or []):
                    token = str(getattr(word, "word", "") or "").strip()
                    if not token:
                        continue
                    probability = getattr(word, "probability", None)
                    words.append(_word_record(float(word.start), float(word.end), token,
                                              float(probability) if probability is not None else None))
            if not words:
                quality = "caption_estimate"
                note = "faster-whisper returned no word timestamps"
        except Exception as exc:
            quality = "caption_estimate"
            note = f"word alignment unavailable: {type(exc).__name__}: {str(exc)[:160]}"
    if not words:
        words = caption_lines_to_words(fallback_lines or [])
    data = {"video_id": str(video_id), "source": source_meta, "model": model_name, "language": language,
            "duration": duration, "quality": quality if any(not w["estimated"] for w in words) else "caption_estimate",
            "note": note, "words": words}
    tmp = cache.with_suffix(cache.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
    tmp.replace(cache)
    return data


def detect_silences(media_path: str | Path, *, ffmpeg: str = "ffmpeg", threshold_db: float = -35.0,
                    min_duration: float = 0.15, cache_file: str | Path | None = None) -> list[dict[str, float]]:
    """Get silence spans with FFmpeg silencedetect; intervals are source-relative seconds."""
    path = Path(media_path)
    if cache_file and Path(cache_file).exists():
        try:
            saved = json.loads(Path(cache_file).read_text("utf-8"))
            if saved.get("size") == path.stat().st_size and saved.get("mtime_ns") == path.stat().st_mtime_ns \
                    and saved.get("threshold_db") == threshold_db and saved.get("min_duration") == min_duration:
                return saved.get("silences", [])
        except Exception:
            pass
    r = _run([ffmpeg, "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af",
              f"silencedetect=noise={float(threshold_db):.2f}dB:d={float(min_duration):.3f}", "-f", "null", "-"], timeout=900)
    if r.returncode != 0 and "silence_" not in r.stderr:
        raise RuntimeError(f"FFmpeg silencedetect failed: {r.stderr[-600:]}")
    starts = [float(x) for x in re.findall(r"silence_start:\s*(-?\d+(?:\.\d+)?)", r.stderr)]
    ends = [(float(e), float(d)) for e, d in re.findall(r"silence_end:\s*(-?\d+(?:\.\d+)?).*?silence_duration:\s*(\d+(?:\.\d+)?)", r.stderr)]
    silences = []
    pending = None
    j = 0
    for start in starts:
        if j < len(ends):
            end, _dur = ends[j]; j += 1
            if end >= start:
                silences.append({"start": max(0.0, start), "end": end})
        else:
            pending = start
    if pending is not None:
        try:
            probe = _run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                          "default=noprint_wrappers=1:nokey=1", str(path)], timeout=20)
            end = float(probe.stdout.strip()) if probe.returncode == 0 else pending
            if end > pending:
                silences.append({"start": max(0.0, pending), "end": end})
        except Exception:
            pass
    if cache_file:
        cp = Path(cache_file); cp.parent.mkdir(parents=True, exist_ok=True)
        st = path.stat()
        cp.write_text(json.dumps({"size": st.st_size, "mtime_ns": st.st_mtime_ns,
                                  "threshold_db": threshold_db, "min_duration": min_duration,
                                  "silences": silences}, indent=2), "utf-8")
    return silences


def _silence_snap(edge: float, silences: list[dict[str, float]], kind: str, tolerance: float) -> float | None:
    options = []
    for span in silences or []:
        a, b = float(span["start"]), float(span["end"])
        # For a clip start, land at the end of the silence before the first word. For a clip end,
        # land near the start of a pause after the last word; never select the interior of speech.
        point = b - 0.01 if kind == "start" else a + 0.01
        if abs(point - edge) <= tolerance:
            options.append((abs(point - edge), point))
    return min(options)[1] if options else None


def is_inside_word(point: float, words: Iterable[dict[str, Any]], tolerance: float = 0.012) -> bool:
    return any(float(w["start"]) + tolerance < point < float(w["end"]) - tolerance for w in words or [])


def snap_cut(words: Iterable[dict[str, Any]], silences: list[dict[str, float]], start: float, end: float, *,
             start_preroll: float = 0.12, end_postroll: float = 0.25, silence_tolerance: float = 0.30) -> dict[str, Any]:
    """Resolve rough bounds to complete words then to a nearby safe silence, if one exists."""
    ws = sorted([w for w in (words or []) if float(w.get("end", 0)) > float(w.get("start", 0))],
                key=lambda x: float(x["start"]))
    s_req, e_req = max(0.0, float(start)), max(float(start), float(end))
    if not ws or e_req <= s_req:
        return {"start": s_req, "end": e_req, "quality": "no_words", "cut_inside_word": None}
    overlapping = [w for w in ws if float(w["end"]) > s_req and float(w["start"]) < e_req]
    if not overlapping:
        after = [w for w in ws if float(w["start"]) >= s_req]
        if not after:
            return {"start": s_req, "end": e_req, "quality": "outside_transcript", "cut_inside_word": None}
        first = after[0]
        last = next((w for w in reversed(ws) if float(w["end"]) <= e_req), first)
        if float(last["end"]) < float(first["end"]):
            last = first
    else:
        first, last = overlapping[0], overlapping[-1]
    raw_s = max(0.0, float(first["start"]) - max(0.0, start_preroll))
    raw_e = float(last["end"]) + max(0.0, end_postroll)
    s = _silence_snap(raw_s, silences, "start", silence_tolerance)
    e = _silence_snap(raw_e, silences, "end", silence_tolerance)
    # Silence edges are used only if they remain outside the actual first/last selected word.
    if s is None or s > float(first["start"]) - 0.005:
        s = raw_s
    if e is None or e < float(last["end"]) + 0.005:
        e = raw_e
    s = max(0.0, s)
    if e <= s:
        e = raw_e

    # HARD GUARANTEE: preroll/postroll and silence snapping must never leave an edge
    # inside any aligned word. For the start, move outward to include the complete
    # overlapping word. For the end, if post-roll runs into a *following* word, use
    # the nearest safe gap before it rather than clipping its first syllable. If ASR
    # word intervals overlap, include the whole overlapping word and retry.
    start_repairs = []
    for _ in range(len(ws) + 2):
        enclosing = next((w for w in ws if float(w["start"]) + 0.012 < s < float(w["end"]) - 0.012), None)
        if enclosing is None:
            break
        s = max(0.0, float(enclosing["start"]) - 0.005)
        start_repairs.append(str(enclosing.get("text", "")))

    end_repairs = []
    for _ in range(len(ws) + 2):
        enclosing = next((w for w in ws if float(w["start"]) + 0.012 < e < float(w["end"]) - 0.012), None)
        if enclosing is None:
            break
        # This is a word after the last word selected by the caller; preserve that
        # selected sentence and stop in the gap before the following word.
        if float(enclosing["start"]) >= float(last["end"]) - 0.005:
            gap_start = float(last["end"])
            gap_end = float(enclosing["start"])
            if gap_end > gap_start:
                e = gap_start + (gap_end - gap_start) / 2.0
                if is_inside_word(e, ws):
                    e = gap_start
                end_repairs.append("postroll shortened to safe pre-word gap")
                break
        # In overlapping ASR intervals there may be no safe gap; include the complete
        # word, then re-check against any following word.
        e = float(enclosing["end"]) + 0.005
        end_repairs.append(str(enclosing.get("text", "")))

    s = max(0.0, s)
    if e <= s:
        e = max(raw_e, float(last["end"]) + 0.005)
    inside_start = is_inside_word(s, ws)
    inside_end = is_inside_word(e, ws)
    inside = inside_start or inside_end
    selected_text = " ".join(str(w.get("text", "")) for w in overlapping).strip()
    complete, end_reason = sentence_completeness(selected_text)
    start_fragment, start_reason = starts_with_fragment(str(first.get("text", "")))
    return {"start": round(s, 4), "end": round(e, 4), "raw_start": round(raw_s, 4), "raw_end": round(raw_e, 4),
            "quality": "word_aligned" if not any(w.get("estimated") for w in overlapping) else "caption_estimate",
            "cut_inside_word": inside, "cut_inside_start_word": inside_start, "cut_inside_end_word": inside_end,
            "start_boundary_repair": start_repairs, "end_boundary_repair": end_repairs,
            "start_fragment": start_fragment, "start_reason": start_reason,
            "sentence_complete": complete, "sentence_reason": end_reason, "first_word": first.get("text", ""),
            "last_word": last.get("text", ""), "selected_text": selected_text}


def starts_with_fragment(text: str) -> tuple[bool, str]:
    tokens = re.findall(r"[\w'-]+", str(text or "").lower())
    if tokens and tokens[0] in _FRAGMENT_STARTS:
        return True, f"clip begins with discourse fragment '{tokens[0]}'"
    return False, "ok"


def _strip_closing_sentence_marks(text: str) -> str:
    """Remove closing quotes/brackets only; keep terminal punctuation and ellipses visible."""
    value = str(text or "").strip()
    closers = '"\'’”)]}』」'
    while value and value[-1] in closers:
        value = value[:-1].rstrip()
    return value


def has_terminal_sentence_punctuation(text: str) -> bool:
    """True for a closed .?! sentence, false for an ellipsis/trailing-off marker."""
    core = _strip_closing_sentence_marks(text)
    if not core or core.endswith(("…", "...")):
        return False
    return bool(re.search(r"[.!?]$", core))


def shift_word_timestamps_to_source_time(
    words: Iterable[dict[str, Any]], *, offset_seconds: float,
    source_duration: float | None = None, region_duration: float | None = None,
    tolerance_seconds: float = 0.08,
) -> dict[str, Any]:
    """Validate local-region word times and shift them into source-relative time once.

    Invalid or materially out-of-region intervals are dropped instead of being silently
    converted to plausible-looking source timestamps. Records already marked ``timebase=source``
    are validated but never shifted twice. The returned diagnostics are safe to log.
    """
    offset = float(offset_seconds)
    tolerance = max(0.0, min(0.5, float(tolerance_seconds)))
    if not math.isfinite(offset) or offset < 0:
        raise ValueError("source offset must be finite and non-negative")
    src_dur = None if source_duration is None else max(0.0, float(source_duration))
    reg_dur = None if region_duration is None else max(0.0, float(region_duration))
    diagnostics = {"offset_seconds": round(offset, 4), "input_words": 0, "shifted_words": 0,
                   "already_source_words": 0, "dropped_invalid_words": 0,
                   "dropped_region_bounds": 0, "dropped_source_bounds": 0,
                   "clamped_words": 0}
    result: list[dict[str, Any]] = []
    for original in words or []:
        diagnostics["input_words"] += 1
        if not isinstance(original, dict):
            diagnostics["dropped_invalid_words"] += 1
            continue
        try:
            start, end = float(original["start"]), float(original["end"])
            if not math.isfinite(start) or not math.isfinite(end) or end <= start:
                raise ValueError("non-finite or inverted interval")
        except (KeyError, TypeError, ValueError, OverflowError):
            diagnostics["dropped_invalid_words"] += 1
            continue
        word = dict(original)
        already_source = str(word.get("timebase", "")).lower() == "source"
        if not already_source and reg_dur is not None:
            if start < -tolerance or end > reg_dur + tolerance or start > reg_dur + tolerance:
                diagnostics["dropped_region_bounds"] += 1
                continue
            old_start, old_end = start, end
            start, end = min(reg_dur, max(0.0, start)), min(reg_dur, max(0.0, end))
            if (start, end) != (old_start, old_end):
                diagnostics["clamped_words"] += 1
        if not already_source:
            start += offset
            end += offset
            diagnostics["shifted_words"] += 1
        else:
            diagnostics["already_source_words"] += 1
        if src_dur is not None and src_dur > 0:
            if start < -tolerance or end > src_dur + tolerance or start > src_dur + tolerance:
                diagnostics["dropped_source_bounds"] += 1
                continue
            old_start, old_end = start, end
            start, end = min(src_dur, max(0.0, start)), min(src_dur, max(0.0, end))
            if (start, end) != (old_start, old_end):
                diagnostics["clamped_words"] += 1
        if end <= start:
            diagnostics["dropped_invalid_words"] += 1
            continue
        word["start"], word["end"], word["timebase"] = round(start, 4), round(end, 4), "source"
        word["source_offset_applied_seconds"] = 0.0 if already_source else round(offset, 4)
        result.append(word)
    result.sort(key=lambda word: (float(word["start"]), float(word["end"])))
    diagnostics["output_words"] = len(result)
    diagnostics["dropped_words"] = diagnostics["input_words"] - len(result)
    return {"words": result, "diagnostics": diagnostics}


def shift_silence_intervals_to_source_time(
    silences: Iterable[dict[str, Any]], *, offset_seconds: float,
    source_duration: float | None = None, region_duration: float | None = None,
    tolerance_seconds: float = 0.08,
) -> dict[str, Any]:
    """Validate and shift region-relative silence intervals into source time."""
    offset = float(offset_seconds)
    tolerance = max(0.0, min(0.5, float(tolerance_seconds)))
    if not math.isfinite(offset) or offset < 0:
        raise ValueError("source offset must be finite and non-negative")
    src_dur = None if source_duration is None else max(0.0, float(source_duration))
    reg_dur = None if region_duration is None else max(0.0, float(region_duration))
    input_items = list(silences or [])
    result: list[dict[str, float]] = []
    dropped = 0
    clamped = 0
    for item in input_items:
        try:
            start, end = float(item["start"]), float(item["end"])
            if not math.isfinite(start) or not math.isfinite(end) or end <= start:
                raise ValueError("invalid interval")
        except (KeyError, TypeError, ValueError, OverflowError):
            dropped += 1
            continue
        if reg_dur is not None:
            if start < -tolerance or end > reg_dur + tolerance or start > reg_dur + tolerance:
                dropped += 1
                continue
            before = (start, end)
            start, end = min(reg_dur, max(0.0, start)), min(reg_dur, max(0.0, end))
            clamped += int((start, end) != before)
        start, end = start + offset, end + offset
        if src_dur is not None and src_dur > 0:
            if start < -tolerance or end > src_dur + tolerance:
                dropped += 1
                continue
            before = (start, end)
            start, end = min(src_dur, max(0.0, start)), min(src_dur, max(0.0, end))
            clamped += int((start, end) != before)
        if end <= start:
            dropped += 1
            continue
        result.append({"start": round(start, 4), "end": round(end, 4)})
    result.sort(key=lambda span: (span["start"], span["end"]))
    return {"silences": result, "diagnostics": {"input_intervals": len(input_items),
            "output_intervals": len(result), "dropped_intervals": dropped, "clamped_intervals": clamped,
            "offset_seconds": round(offset, 4)}}


def sentence_completeness(text: str) -> tuple[bool, str]:
    value = str(text or "").strip()
    tokens = re.findall(r"[\w'-]+", value.lower())
    if not tokens:
        return False, "no transcript text"
    core = _strip_closing_sentence_marks(value)
    if core.endswith(("…", "...")):
        return False, "trailing ellipsis indicates an unfinished or trailing-off thought"
    # A terminal demonstrative can complete a prepositional phrase. Preserve
    # the conservative trailing-"that" rule generally, but accept this exact
    # punctuated idiom used in source interviews (e.g. "I don't get involved
    # in that."). Unpunctuated or other trailing-"that" captions still HOLD.
    terminal_core = core.casefold().rstrip(".!?")
    punctuated_that_object = (
        tokens[-1] == "that"
        and re.search(r"[.!?]$", core) is not None
        and (re.search(r"\bget\s+involved\s+in\s+that$", terminal_core) is not None
             or re.search(r"\b(?:do|does|did|would\s+do|will\s+do|can\s+do|could\s+do|should\s+do|might\s+do|must\s+do)\s+that$", terminal_core) is not None)
    )
    if tokens[-1] in _FRAGMENT_ENDS and not punctuated_that_object:
        return False, f"trailing connector '{tokens[-1]}' suggests interrupted thought"
    if re.search(r"[,;:\-–—]$", core):
        return False, "punctuation indicates continuation"
    if re.search(r"[.!?]$", core):
        return True, "terminal sentence punctuation present"
    # Captions often omit punctuation; retain the legacy heuristic but label it uncertain.
    return True, "punctuation absent; heuristic pass"


def _boundary_inside(edge: float, words: Iterable[dict[str, Any]]) -> bool:
    return is_inside_word(edge, words)


def _rms_db(samples: array.array) -> float:
    if not samples:
        return -120.0
    mean = sum(float(v) * float(v) for v in samples) / len(samples)
    return 20 * math.log10(max(1e-6, math.sqrt(mean) / 32768.0))


def _pcm_edge(path: str | Path, *, at_end: bool, ffmpeg: str = "ffmpeg", window_s: float = 0.12) -> dict[str, float]:
    p = Path(path)
    try:
        pr = _run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                   "default=noprint_wrappers=1:nokey=1", str(p)], timeout=15)
        duration = float(pr.stdout.strip())
        start = max(0.0, duration - window_s) if at_end else 0.0
        r = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-ss", f"{start:.4f}", "-t", f"{window_s:.4f}",
                            "-i", str(p), "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
        smp = array.array("h"); smp.frombytes(r.stdout[:len(r.stdout) - (len(r.stdout) % 2)])
        if not smp:
            return {"rms_db": -120.0, "first": 0.0, "last": 0.0, "peak": 0.0, "available": 0.0}
        return {"rms_db": _rms_db(smp), "first": smp[0] / 32768, "last": smp[-1] / 32768,
                "peak": max(abs(v) for v in smp) / 32768, "available": 1.0}
    except Exception:
        return {"rms_db": -120.0, "first": 0.0, "last": 0.0, "peak": 0.0, "available": 0.0}


def visual_join_score(path_a: str | Path, path_b: str | Path, *, ffmpeg: str = "ffmpeg") -> dict[str, Any]:
    """Estimate whether a cut has a jarring exposure/colour discontinuity (not scene similarity)."""
    try:
        import cv2  # type: ignore
        import numpy as np  # type: ignore
        frames = []
        for path, is_end in ((Path(path_a), True), (Path(path_b), False)):
            cap = cv2.VideoCapture(str(path))
            if not cap.isOpened():
                return {"score": 72.0, "available": False, "note": "could not open frame source"}
            frame_count = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
            fps = cap.get(cv2.CAP_PROP_FPS) or 30
            pos = max(0, (frame_count - 1) if is_end else 0)
            cap.set(cv2.CAP_PROP_POS_FRAMES, pos)
            ok, frame = cap.read(); cap.release()
            if not ok:
                return {"score": 72.0, "available": False, "note": "could not read boundary frame"}
            hsv = cv2.cvtColor(cv2.resize(frame, (64, 36)), cv2.COLOR_BGR2HSV)
            hist = cv2.calcHist([hsv], [0, 1], None, [24, 16], [0, 180, 0, 256])
            cv2.normalize(hist, hist, 0, 1, cv2.NORM_MINMAX)
            luma = float(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).mean()) / 255.0
            frames.append((hist, luma))
        distance = float(cv2.compareHist(frames[0][0], frames[1][0], cv2.HISTCMP_BHATTACHARYYA))
        luma_jump = abs(frames[0][1] - frames[1][1])
        score = max(0.0, min(100.0, 100 - 45 * distance - 35 * luma_jump))
        return {"score": round(score, 2), "available": True, "histogram_distance": distance, "luma_jump": luma_jump}
    except Exception as exc:
        return {"score": 72.0, "available": False, "note": f"visual check unavailable: {type(exc).__name__}"}


def score_join(clip_a: dict[str, Any], clip_b: dict[str, Any], *, words_a: Iterable[dict[str, Any]] = (),
               words_b: Iterable[dict[str, Any]] = (), silences_a: list[dict[str, float]] | None = None,
               silences_b: list[dict[str, float]] | None = None, media_a: str | Path | None = None,
               media_b: str | Path | None = None, ffmpeg: str = "ffmpeg", threshold: float = 70.0) -> dict[str, Any]:
    """Return an explainable 0..100 join score and per-factor details."""
    ea, sb = float(clip_a.get("e", 0)), float(clip_b.get("s", 0))
    wa, wb = list(words_a or []), list(words_b or [])
    inside_a, inside_b = _boundary_inside(ea, wa), _boundary_inside(sb, wb)
    exact_a = bool(wa) and not all(bool(w.get("estimated")) for w in wa)
    exact_b = bool(wb) and not all(bool(w.get("estimated")) for w in wb)
    if inside_a or inside_b:
        word_score = 0.0
    elif exact_a and exact_b:
        word_score = 100.0
    elif bool(wa) and bool(wb):
        word_score = 70.0 if all(w.get("estimated") for w in wa + wb) else 82.0
    elif bool(wa) or bool(wb):
        word_score = 62.0
    else:
        word_score = 35.0  # unknown is not a pass; do not reward a missing transcript
    text_a = str(clip_a.get("text") or clip_a.get("transcript_excerpt") or clip_a.get("narration") or clip_a.get("editorial_summary") or "")
    text_b = str(clip_b.get("text") or clip_b.get("transcript_excerpt") or clip_b.get("narration") or clip_b.get("editorial_summary") or "")
    complete_a, complete_reason_a = sentence_completeness(text_a)
    start_fragment_b, fragment_reason_b = starts_with_fragment(text_b)
    complete_b, _ = sentence_completeness(text_b)
    if (clip_a.get("k") != "clip" or clip_b.get("k") != "clip") and not (text_a and text_b):
        sentence_score = 80.0  # cards/voiceover beats do not contain source-word boundary evidence
    else:
        sentence_score = (50.0 * (1 if complete_a else 0) + 30.0 * (1 if not start_fragment_b else 0)
                          + 20.0 * (1 if complete_b else 0))
    sentence_score = round(sentence_score, 2)

    pause_a = any(float(x.get("start", 0)) <= ea + 0.04 and float(x.get("end", 0)) >= ea - 0.08 for x in (silences_a or []))
    pause_b = any(float(x.get("start", 0)) <= sb + 0.08 and float(x.get("end", 0)) >= sb - 0.04 for x in (silences_b or []))
    pause_score = 92.0 if pause_a and pause_b else 82.0 if (pause_a or pause_b) else 65.0
    audio_a = _pcm_edge(media_a, at_end=True, ffmpeg=ffmpeg) if media_a else {"available": 0}
    audio_b = _pcm_edge(media_b, at_end=False, ffmpeg=ffmpeg) if media_b else {"available": 0}
    if audio_a.get("available") and audio_b.get("available"):
        rms_diff = abs(float(audio_a["rms_db"]) - float(audio_b["rms_db"]))
        sample_jump = abs(float(audio_a["last"]) - float(audio_b["first"]))
        clipping = max(float(audio_a["peak"]), float(audio_b["peak"])) >= 0.999
        loudness_score = max(0.0, 100.0 - min(70.0, rms_diff * 2.2) - min(25.0, sample_jump * 25) - (15 if clipping else 0))
        loudness_detail = {"rms_difference_db": round(rms_diff, 2), "boundary_sample_jump": round(sample_jump, 5), "clipping_near_edge": clipping}
    else:
        loudness_score = 72.0
        loudness_detail = {"available": False, "note": "boundary PCM measurement unavailable"}
    visual = visual_join_score(media_a, media_b, ffmpeg=ffmpeg) if media_a and media_b else {"score": 72.0, "available": False}
    factors = {"word_boundary": round(word_score, 2), "boundary_loudness": round(loudness_score, 2),
               "sentence_completeness": sentence_score, "natural_pause": pause_score,
               "visual_discontinuity": float(visual.get("score", 72.0))}
    weights = {"word_boundary": 0.25, "boundary_loudness": 0.20, "sentence_completeness": 0.25,
               "natural_pause": 0.15, "visual_discontinuity": 0.15}
    score = round(sum(factors[k] * weights[k] for k in weights), 2)
    issues = []
    if inside_a: issues.append("left clip edge falls inside a word")
    if inside_b: issues.append("right clip edge falls inside a word")
    if not wa or not wb:
        issues.append("word timestamp evidence unavailable for one or both clips")
    if not complete_a: issues.append(complete_reason_a)
    if start_fragment_b: issues.append(fragment_reason_b)
    if not complete_b: issues.append("right clip may end mid-thought")
    if loudness_score < 60: issues.append("possible boundary click or loudness discontinuity")
    if pause_score < 70: issues.append("no detectable natural pause at either boundary")
    action = ("transcription_required" if not wa or not wb else
              "keep" if score >= float(threshold) and not issues else "resnap_or_review")
    return {"score": score, "threshold_pass": score >= float(threshold), "threshold": float(threshold), "factors": factors, "weights": weights,
            "details": {"left_word_boundary_inside": inside_a, "right_word_boundary_inside": inside_b,
                        "left_word_timestamps_available": bool(wa), "right_word_timestamps_available": bool(wb),
                        "left_timestamps_exact": exact_a, "right_timestamps_exact": exact_b,
                        "left_sentence_reason": complete_reason_a, "right_start_reason": fragment_reason_b,
                        "boundary_loudness": loudness_detail, "visual": visual},
            "issues": issues, "recommended_action": action}




def complete_sentence_spans(words: Iterable[dict[str, Any]], start: float, end: float, *,
                            min_seconds: float = 2.5, max_seconds: float = 8.0,
                            preroll: float = 0.12, postroll: float = 0.25) -> list[dict[str, Any]]:
    """Return code-derived complete-sentence candidates from word-aligned transcript data.

    This is intentionally conservative: spans require terminal punctuation or an obvious
    terminal token. It never asks an LLM for timestamps.
    """
    ws = sorted([dict(w) for w in (words or [])
                 if float(w.get("end", 0)) > float(w.get("start", 0))
                 and float(w.get("end", 0)) > float(start)
                 and float(w.get("start", 0)) < float(end)],
                key=lambda w: float(w["start"]))
    results: list[dict[str, Any]] = []
    current: list[dict[str, Any]] = []
    for word in ws:
        token = str(word.get("text", "")).strip()
        if not token:
            continue
        current.append(word)
        joined = " ".join(str(x.get("text", "")).strip() for x in current).strip()
        duration = float(current[-1]["end"]) - float(current[0]["start"])
        terminal = has_terminal_sentence_punctuation(token)
        if terminal:
            first = str(current[0].get("text", ""))
            is_fragment, _ = starts_with_fragment(first)
            complete, reason = sentence_completeness(joined)
            if complete and not is_fragment and float(min_seconds) <= duration <= float(max_seconds):
                a = max(0.0, float(current[0]["start"]) - max(0.0, float(preroll)))
                b = float(current[-1]["end"]) + max(0.0, float(postroll))
                results.append({"start": round(a, 4), "end": round(b, 4),
                                "sentence_start": round(float(current[0]["start"]), 4),
                                "sentence_end": round(float(current[-1]["end"]), 4),
                                "text": joined, "duration": round(b - a, 4),
                                "estimated": any(bool(x.get("estimated")) for x in current),
                                "completeness_reason": reason})
            current = []
        elif duration > float(max_seconds) * 1.5:
            # A long unpunctuated run is not a complete-sentence candidate. Don't split it
            # arbitrarily merely to meet a teaser duration.
            current = []
    return results


def caption_candidates(video_label: str, lines: Iterable, *, max_seconds: float = 7.0,
                       max_words: int = 28) -> list[dict[str, Any]]:
    """Group caption cues into candidate sentence-like units. Timestamps stay code-side."""
    cues = []
    for i, item in enumerate(lines or []):
        try:
            s, e, text = float(item[0]), float(item[1]), str(item[2] or "").strip()
        except (IndexError, TypeError, ValueError):
            continue
        if e > s and text:
            cues.append({"idx": i, "start": s, "end": e, "text": text})
    groups: list[list[dict[str, Any]]] = []
    cur: list[dict[str, Any]] = []
    for cue in cues:
        if cur and (cue["start"] - cur[0]["start"] >= max_seconds or
                    sum(len(x["text"].split()) for x in cur) + len(cue["text"].split()) > max_words):
            groups.append(cur); cur = []
        cur.append(cue)
        txt = " ".join(x["text"] for x in cur).strip()
        span = cur[-1]["end"] - cur[0]["start"]
        if has_terminal_sentence_punctuation(txt) and (span >= 1.0 or len(txt.split()) >= 4):
            groups.append(cur); cur = []
    if cur:
        groups.append(cur)
    out = []
    for i, group in enumerate(groups, 1):
        text = re.sub(r"\s+", " ", " ".join(x["text"] for x in group)).strip()
        out.append({"caption_id": f"{video_label}_C{i:04d}", "video_label": video_label,
                    "start": group[0]["start"], "end": group[-1]["end"],
                    "text": text, "caption_indices": [x["idx"] for x in group]})
    return out


def selections_to_moments(raw: dict[str, Any], candidate_map: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Convert model-selected caption IDs into timestamp candidates. No model times are consumed."""
    out = []
    for obj in (raw or {}).get("moments", []):
        if not isinstance(obj, dict):
            continue
        ids = obj.get("caption_ids") or obj.get("sentence_ids") or []
        candidates = [candidate_map[x] for x in ids if x in candidate_map]
        if not candidates:
            continue
        # Keep only a contiguous same-video run. This prevents one moment merging unrelated clips.
        candidates.sort(key=lambda c: c["start"])
        label = candidates[0]["video_label"]
        same = [c for c in candidates if c["video_label"] == label]
        if not same:
            continue
        selected = [same[0]]
        for c in same[1:]:
            if abs(float(c["start"]) - float(selected[-1]["end"])) > 2.0:
                break
            selected.append(c)
        first, last = selected[0], selected[-1]
        start, end = float(first["start"]), float(last["end"])
        if end - start < 2.5:
            # Extend to adjacent sentence-like units only when necessary, without asking the model for time values.
            neighbors = [c for c in candidate_map.values() if c["video_label"] == label and
                         (abs(float(c["end"]) - start) <= 0.6 or abs(float(c["start"]) - end) <= 0.6)]
            if neighbors:
                neighbors.sort(key=lambda c: abs(float(c["start"]) - start) + abs(float(c["end"]) - end))
                c = neighbors[0]
                start, end = min(start, float(c["start"])), max(end, float(c["end"]))
        quote = str(obj.get("quote") or first["text"].split(" ", 12)[0])
        end_quote = str(obj.get("end_quote") or " ".join(last["text"].split()[-8:]))
        duration = max(0.0, end - start)
        out.append({"id": label, "start": start, "end": end, "quote": quote, "end_quote": end_quote,
                    "punch_start": start, "punch_end": min(end, start + min(8.0, duration)),
                    "who": str(obj.get("who", "Unidentified speaker")), "summary": str(obj.get("summary", "")),
                    "when": str(obj.get("when", "")), "event_order": int(obj.get("event_order", len(out) + 1) or len(out) + 1),
                    "importance": max(1, min(10, int(obj.get("importance", 5) or 5))),
                    "role": str(obj.get("role", "context")), "selected_caption_ids": [c["caption_id"] for c in selected]})
    return {"moments": out}


def resnap_moment(moment: dict[str, Any], words: list[dict[str, Any]], silences: list[dict[str, float]], *,
                  start_preroll: float = 0.12, end_postroll: float = 0.25, tolerance: float = 0.30) -> dict[str, Any]:
    proposed = snap_cut(words, silences, float(moment["s"]), float(moment["e"]), start_preroll=start_preroll,
                        end_postroll=end_postroll, silence_tolerance=tolerance)
    updated = dict(moment)
    if proposed.get("quality") in {"word_aligned", "caption_estimate"} and proposed["end"] > proposed["start"]:
        updated["s"], updated["e"] = proposed["start"], proposed["end"]
        updated["cut_quality"] = proposed["quality"]
        updated["cut_diagnostics"] = proposed
        if proposed.get("selected_text"):
            updated["text"] = proposed["selected_text"]
    return updated


def repair_complete_thought(words: Iterable[dict[str, Any]], start: float, end: float, *,
                            max_context_seconds: float = 5.0) -> dict[str, Any]:
    """Expand a proposed interval around obvious connector fragments; return code-chosen bounds."""
    ws = sorted([w for w in (words or []) if float(w.get("end", 0)) > float(w.get("start", 0))],
                key=lambda x: float(x["start"]))
    if not ws:
        return {"start": float(start), "end": float(end), "changed": False, "reason": "no word timestamps"}
    inside = [i for i, w in enumerate(ws) if float(w["end"]) > start and float(w["start"]) < end]
    if not inside:
        return {"start": float(start), "end": float(end), "changed": False, "reason": "no words in interval"}
    first_i, last_i = inside[0], inside[-1]
    changed = False; reasons = []
    first_token = re.sub(r"[^a-z]", "", str(ws[first_i].get("text", "")).lower())
    if first_token in _FRAGMENT_STARTS:
        floor = float(start) - max_context_seconds
        i = first_i - 1
        while i >= 0 and float(ws[i]["start"]) >= max(0.0, floor):
            first_i = i; changed = True
            token = str(ws[i].get("text", ""))
            if has_terminal_sentence_punctuation(token):
                break
            i -= 1
        reasons.append("expanded start to recover connector context")
    last_token = re.sub(r"[^a-z]", "", str(ws[last_i].get("text", "")).lower())
    if last_token in _FRAGMENT_ENDS or not has_terminal_sentence_punctuation(str(ws[last_i].get("text", ""))):
        ceiling = float(end) + max_context_seconds
        i = last_i + 1
        while i < len(ws) and float(ws[i]["start"]) <= ceiling:
            last_i = i; changed = True
            token = str(ws[i].get("text", ""))
            if has_terminal_sentence_punctuation(token):
                break
            i += 1
        reasons.append("expanded end to nearest sentence stop within context limit")
    return {"start": max(0.0, float(ws[first_i]["start"]) - 0.12),
            "end": float(ws[last_i]["end"]) + 0.25, "changed": changed,
            "reason": "; ".join(reasons) if reasons else "no expansion needed",
            "first_word": ws[first_i].get("text", ""), "last_word": ws[last_i].get("text", "")}
