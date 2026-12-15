"""Opt-in, source-bound Groq Whisper transcription with local-only fallback."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import subprocess
import shutil
from datetime import datetime, timezone
from pathlib import Path


MODEL = "whisper-large-v3"
POLICY = "klippingsa-groq-asr-v1"
MAX_UPLOAD_BYTES = 25_000_000


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _finite_time(value):
    if isinstance(value, bool):
        raise ValueError("Groq ASR returned an invalid timestamp")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Groq ASR returned an invalid timestamp") from exc
    if not math.isfinite(result) or result < 0:
        raise ValueError("Groq ASR returned an invalid timestamp")
    return result


def _token_core(token):
    return re.sub(r"^[^\w]+|[^\w]+$", "", token, flags=re.UNICODE).casefold()


def _segment_punctuation(text, words):
    """Transfer only observed segment punctuation onto matching timed words."""
    tokens = str(text or "").split()
    if len(tokens) != len(words):
        return words
    if any(_token_core(token) != _token_core(str(word.get("word") or ""))
           for token, word in zip(tokens, words)):
        return words
    for token, word in zip(tokens, words):
        punctuation = re.search(r"([,.!?;:…]+[\"'”’\)\]]*)$", token)
        if not punctuation:
            continue
        value = str(word["word"])
        bare = re.sub(r"[,.!?;:…]+[\"'”’\)\]]*$", "", value)
        word["word"] = bare + punctuation.group(1)
        word["text"] = word["word"]
    return words


def _extract_audio(media: Path, audio: Path, *, run=subprocess.run):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("FFMPEG_UNAVAILABLE")
    audio.parent.mkdir(parents=True, exist_ok=True)
    result = run([ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
                  "-i", str(media), "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000",
                  "-c:a", "flac", str(audio)], capture_output=True, timeout=90)
    if result.returncode or not audio.is_file():
        raise RuntimeError("AUDIO_EXTRACTION_FAILED")


def _normalize_response(raw, *, source_sha256, audio_sha256, audio_duration):
    if not isinstance(raw, dict):
        raise ValueError("Groq ASR response is not an object")
    raw_words = raw.get("words")
    raw_segments = raw.get("segments")
    if not isinstance(raw_words, list) or not isinstance(raw_segments, list):
        raise ValueError("Groq ASR response has no timestamped words and segments")

    words = []
    for row in raw_words:
        if not isinstance(row, dict) or not str(row.get("word") or "").strip():
            continue
        start, end = _finite_time(row.get("start")), _finite_time(row.get("end"))
        if end <= start or end > audio_duration + .05:
            raise ValueError("Groq ASR word timestamps exceed the extracted audio")
        word = str(row["word"])
        words.append({"word": word, "text": word, "start": start, "end": end})
    words.sort(key=lambda row: (row["start"], row["end"]))
    if not words:
        raise ValueError("Groq ASR returned no aligned words")

    segment_rows = []
    for row in raw_segments:
        if not isinstance(row, dict):
            continue
        start, end = _finite_time(row.get("start")), _finite_time(row.get("end"))
        if end <= start or end > audio_duration + .05:
            raise ValueError("Groq ASR segment timestamps exceed the extracted audio")
        segment_rows.append({"start": start, "end": end,
                             "text": str(row.get("text") or "").strip(), "words": []})
    if not segment_rows:
        raise ValueError("Groq ASR returned no timestamped segments")

    # Assign each timestamped word once. Midpoint-nearest overlap resolves
    # words straddling a segment boundary without duplicating their timestamps.
    for word in words:
        midpoint = (word["start"] + word["end"]) / 2
        candidates = []
        for index, segment in enumerate(segment_rows):
            overlap = max(0.0, min(word["end"], segment["end"])
                          - max(word["start"], segment["start"]))
            distance = abs(midpoint - (segment["start"] + segment["end"]) / 2)
            if overlap > 0:
                candidates.append((overlap, -distance, -index, index))
        if candidates:
            target = max(candidates)[3]
        else:
            nearest = min(range(len(segment_rows)), key=lambda index: (
                max(segment_rows[index]["start"] - midpoint, 0.0,
                    midpoint - segment_rows[index]["end"]), index))
            segment = segment_rows[nearest]
            distance = max(segment["start"] - midpoint, 0.0, midpoint - segment["end"])
            if distance > .05:
                raise ValueError("Groq ASR word timestamp is outside every segment")
            target = nearest
        segment_rows[target]["words"].append(word)

    segments = []
    for segment in segment_rows:
        contained = sorted(segment["words"], key=lambda word: (word["start"], word["end"]))
        text = segment["text"]
        if not text and contained:
            text = " ".join(word["word"] for word in contained).strip()
        if text and contained:
            _segment_punctuation(text, contained)
            segments.append({"start": segment["start"], "end": segment["end"],
                             "text": text, "words": contained})
    if not segments:
        raise ValueError("Groq ASR returned no aligned speech segments")
    return {"source_sha256": source_sha256, "audio_sha256": audio_sha256,
            "provider": "groq", "asr_model": MODEL, "asr_policy": POLICY,
            "language": raw.get("language"), "text": str(raw.get("text") or ""),
            "segments": segments,
            "provider_segments": [{key: row.get(key) for key in
                                   ("start", "end", "text", "avg_logprob", "no_speech_prob")
                                   if key in row}
                                  for row in raw_segments if isinstance(row, dict)],
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "paid_api_calls": False}


def _validate_cached(cache, *, source_sha256, audio_sha256, audio_duration):
    if (not isinstance(cache, dict) or cache.get("source_sha256") != source_sha256
            or cache.get("audio_sha256") != audio_sha256 or cache.get("provider") != "groq"
            or cache.get("asr_model") != MODEL or cache.get("asr_policy") != POLICY):
        raise ValueError("GROQ_ASR_CACHE_BINDING_INVALID")
    segments = cache.get("segments")
    if not isinstance(segments, list) or not segments:
        raise ValueError("GROQ_ASR_CACHE_TIMESTAMPS_INVALID")
    seen_words = set()
    any_word = False
    for segment in segments:
        if not isinstance(segment, dict):
            raise ValueError("GROQ_ASR_CACHE_TIMESTAMPS_INVALID")
        start, end = _finite_time(segment.get("start")), _finite_time(segment.get("end"))
        if end <= start or end > audio_duration + .05 or not isinstance(segment.get("words"), list):
            raise ValueError("GROQ_ASR_CACHE_TIMESTAMPS_INVALID")
        for word in segment["words"]:
            if not isinstance(word, dict):
                raise ValueError("GROQ_ASR_CACHE_TIMESTAMPS_INVALID")
            word_start = _finite_time(word.get("start"))
            word_end = _finite_time(word.get("end"))
            if (word_end <= word_start or word_end > audio_duration + .05
                    or word_start < start - .05 or word_end > end + .05
                    or not str(word.get("word") or "").strip()):
                raise ValueError("GROQ_ASR_CACHE_TIMESTAMPS_INVALID")
            key = (word_start, word_end, str(word["word"]))
            if key in seen_words:
                raise ValueError("GROQ_ASR_CACHE_TIMESTAMPS_INVALID")
            seen_words.add(key)
            any_word = True
    if not any_word:
        raise ValueError("GROQ_ASR_CACHE_TIMESTAMPS_INVALID")
    return cache


def _save_raw_audit(storage, raw, *, source_sha256, audio_sha256):
    response_bytes = json.dumps(raw, ensure_ascii=False, sort_keys=True,
                                separators=(",", ":")).encode("utf-8")
    response_sha = hashlib.sha256(response_bytes).hexdigest()
    path = storage.output(f"cache/asr/raw/{MODEL}/{POLICY}/{source_sha256}.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    envelope = {"provider": "groq", "model": MODEL, "policy": POLICY,
                "source_sha256": source_sha256, "audio_sha256": audio_sha256,
                "raw_response_sha256": response_sha, "raw_response": raw,
                "captured_at": datetime.now(timezone.utc).isoformat()}
    path.write_text(json.dumps(envelope, ensure_ascii=False), encoding="utf-8")
    return path, response_sha


def _save_failure_audit(storage, *, source_sha256, reason, audio_sha256=None,
                        http_status=None):
    path = storage.output(f"cache/asr/failures/{MODEL}/{POLICY}/{source_sha256}.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"provider": "groq", "model": MODEL, "policy": POLICY,
               "source_sha256": source_sha256, "audio_sha256": audio_sha256,
               "failure_code": reason, "http_status": http_status,
               "observed_at": datetime.now(timezone.utc).isoformat()}
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def _audio_duration(audio: Path, *, run=subprocess.run) -> float:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise RuntimeError("FFPROBE_UNAVAILABLE")
    result = run([ffprobe, "-v", "error", "-show_entries", "format=duration",
                  "-of", "default=noprint_wrappers=1:nokey=1", str(audio)],
                 capture_output=True, text=True, timeout=20)
    if result.returncode:
        raise RuntimeError("AUDIO_DURATION_PROBE_FAILED")
    duration = _finite_time(result.stdout.strip())
    if duration <= 0:
        raise RuntimeError("AUDIO_DURATION_PROBE_FAILED")
    return duration


def transcribe_with_fallback(media, storage, *, local_fallback, request_post=None,
                             run=subprocess.run):
    """Try one Groq request; record and use the existing local transcriber on failure."""
    source_path = storage.input(media)
    source_sha = _sha(source_path)

    def fallback(reason, *, audio_sha256=None, http_status=None):
        try:
            _save_failure_audit(storage, source_sha256=source_sha, audio_sha256=audio_sha256,
                                reason=reason, http_status=http_status)
        except OSError:
            raise RuntimeError("ASR_FAILURE_AUDIT_WRITE_FAILED") from None
        transcript = local_fallback()
        if not isinstance(transcript, dict) or transcript.get("source_sha256") != source_sha:
            raise ValueError("Local ASR fallback is not bound to source media")
        transcript = dict(transcript)
        transcript["asr_route"] = "local_fallback"
        transcript["asr_fallback"] = {"used": True, "reason": reason,
                                       "provider": "local_faster_whisper"}
        return transcript

    key = os.getenv("GROQ_API_KEY")
    if not key:
        return fallback("GROQ_API_KEY_MISSING")

    audio = storage.output(f"temp/audio/cache/{source_sha}.flac")
    cache_path = storage.output(f"cache/asr/{MODEL}/{POLICY}/{source_sha}.json")
    audio_sha = None
    upload_audio = audio
    upload_mime = "audio/flac"
    try:
        if not audio.is_file():
            _extract_audio(source_path, audio, run=run)
        audio_sha = _sha(audio)
        if audio.stat().st_size > MAX_UPLOAD_BYTES:
            ffmpeg = shutil.which("ffmpeg")
            groq_mp3 = storage.output(f"temp/audio/cache/{source_sha}.groq.mp3")
            if ffmpeg and not groq_mp3.is_file():
                groq_mp3.parent.mkdir(parents=True, exist_ok=True)
                run(
                    [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
                     "-i", str(audio), "-ac", "1", "-ar", "16000", "-b:a", "64k", str(groq_mp3)],
                    capture_output=True,
                    timeout=90,
                )
            if groq_mp3.is_file() and 0 < groq_mp3.stat().st_size <= MAX_UPLOAD_BYTES:
                upload_audio = groq_mp3
                upload_mime = "audio/mpeg"
            else:
                return fallback("AUDIO_EXCEEDS_25MB", audio_sha256=audio_sha)
        duration = _audio_duration(audio, run=run)
    except OSError:
        return fallback("AUDIO_CACHE_IO_ERROR")
    except subprocess.SubprocessError:
        return fallback("AUDIO_PREPARATION_FAILED", audio_sha256=audio_sha)
    except RuntimeError as exc:
        code = str(exc)
        safe_codes = {"FFMPEG_UNAVAILABLE", "AUDIO_EXTRACTION_FAILED", "FFPROBE_UNAVAILABLE",
                      "AUDIO_DURATION_PROBE_FAILED"}
        return fallback(code if code in safe_codes else "AUDIO_PREPARATION_FAILED",
                        audio_sha256=audio_sha)
    except ValueError:
        return fallback("AUDIO_DURATION_INVALID", audio_sha256=audio_sha)

    if cache_path.exists():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError("GROQ_ASR_CACHE_CORRUPT") from exc
        return _validate_cached(cached, source_sha256=source_sha, audio_sha256=audio_sha,
                                audio_duration=duration)

    if request_post is None:
        import requests
        request_post = requests.post
    try:
        with upload_audio.open("rb") as stream:
            response = request_post(
                "https://api.groq.com/openai/v1/audio/transcriptions",
                headers={"Authorization": "Bearer " + key, "User-Agent": "groq-python/0.11.0"},
                files={"file": (upload_audio.name, stream, upload_mime)},
                data=[("model", MODEL), ("response_format", "verbose_json"),
                      ("timestamp_granularities[]", "word"),
                      ("timestamp_granularities[]", "segment"), ("temperature", "0")],
                timeout=(15, 90),
            )
    except Exception as exc:
        # Do not include exception strings: HTTP libraries can echo request headers.
        return fallback("GROQ_TRANSPORT_ERROR", audio_sha256=audio_sha)
    status = response.status_code
    if type(status) is not int or not 100 <= status <= 599:
        return fallback("GROQ_INVALID_HTTP_STATUS", audio_sha256=audio_sha)
    if response.status_code != 200:
        raw_txt = re.sub(r"(?:Bearer\s+\S+|gsk_[A-Za-z0-9_-]+)", "[REDACTED]", str(getattr(response, "text", "") or ""))
        snippet = re.sub(r"\s+", " ", raw_txt).strip()[:100]
        if snippet:
            print(f"[groq_asr] http_error status={status} detail={snippet!r}", flush=True)
        return fallback("GROQ_HTTP_ERROR", audio_sha256=audio_sha, http_status=status)
    try:
        raw = response.json()
    except Exception:
        return fallback("GROQ_RESPONSE_JSON_INVALID", audio_sha256=audio_sha,
                        http_status=status)
    try:
        raw_path, raw_sha = _save_raw_audit(storage, raw, source_sha256=source_sha,
                                            audio_sha256=audio_sha)
    except (OSError, TypeError, ValueError):
        return fallback("GROQ_RAW_AUDIT_WRITE_FAILED", audio_sha256=audio_sha,
                        http_status=status)
    try:
        transcript = _normalize_response(raw, source_sha256=source_sha,
                                         audio_sha256=audio_sha, audio_duration=duration)
    except (ValueError, TypeError, KeyError):
        return fallback("GROQ_RESPONSE_SCHEMA_OR_TIMESTAMP_INVALID", audio_sha256=audio_sha,
                        http_status=status)
    transcript["raw_response_path"] = str(raw_path)
    transcript["raw_response_sha256"] = raw_sha

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(transcript, ensure_ascii=False), encoding="utf-8")
    return transcript
