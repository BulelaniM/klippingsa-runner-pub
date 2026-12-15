"""Source-bound client for one admission-gated, stateless Modal Whisper call."""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
from datetime import datetime, timezone

from .klippingsa_groq_asr import _audio_duration, _extract_audio, _sha


POLICY = "klippingsa-modal-asr-v1"
MODEL = "Systran/faster-whisper-large-v3"
MODEL_REVISION = "edaa852ec7e145841d8ffdb056a99866b5f0a478"
MODEL_ID = MODEL + "@" + MODEL_REVISION
MAX_AUDIO_BYTES = 25_000_000


def _fresh_admission(storage):
    snapshot_ref = os.getenv("SA_BOT_KLIPPINGSA_MODAL_ASR_BILLING_SNAPSHOT")
    if not snapshot_ref:
        raise ValueError("MODAL_ASR_BILLING_SNAPSHOT_REQUIRED")
    snapshot_path = storage.input(snapshot_ref)
    try:
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("MODAL_ASR_BILLING_SNAPSHOT_INVALID") from exc
    from klippingsa_provider_admission import admit
    from tools.klippingsa_modal_render import _fresh_budget_snapshot

    budget = _fresh_budget_snapshot(snapshot)
    use_cpu = os.environ.get("SA_BOT_KLIPPINGSA_MODAL_ASR_CPU") == "1"
    admission = admit(channel="klippingsa", provider="modal", snapshot=snapshot,
        seconds=600, cpu=4, memory_gib=8, gpu=None if use_cpu else "T4")
    if admission.get("paid_usage_authorized") is not False:
        raise ValueError("MODAL_ASR_PAID_USAGE_NOT_AUTHORIZED")
    return snapshot_path, budget, admission


def _validate_transcript(result, *, source_sha256, audio_sha256, audio_duration):
    if (not isinstance(result, dict) or result.get("status") != "PASS"
            or result.get("channel") != "klippingsa"
            or result.get("source_sha256") != source_sha256
            or result.get("audio_sha256") != audio_sha256
            or result.get("worker_verified_audio_sha256") != audio_sha256
            or result.get("provider") != "modal" or result.get("model") != MODEL_ID):
        raise ValueError("MODAL_ASR_RESULT_BINDING_INVALID")
    elapsed = result.get("actual_elapsed_seconds")
    if isinstance(elapsed, bool) or not isinstance(elapsed, (int, float)) or not math.isfinite(elapsed) or elapsed < 0:
        raise ValueError("MODAL_ASR_RESULT_TIMING_INVALID")
    language = result.get("language")
    if language is not None and (not isinstance(language, str) or not language.strip()):
        raise ValueError("MODAL_ASR_RESULT_LANGUAGE_INVALID")
    rows = result.get("segments")
    if not isinstance(rows, list) or not rows:
        raise ValueError("MODAL_ASR_RESULT_TIMESTAMPS_MISSING")
    seen_words = set()
    normalized = []
    for segment in rows:
        if not isinstance(segment, dict):
            raise ValueError("MODAL_ASR_RESULT_TIMING_INVALID")
        start, end = _time(segment.get("start")), _time(segment.get("end"))
        if end <= start or end > audio_duration + .05:
            raise ValueError("MODAL_ASR_RESULT_TIMING_INVALID")
        words = segment.get("words")
        if not isinstance(words, list) or not words:
            raise ValueError("MODAL_ASR_RESULT_TIMESTAMPS_MISSING")
        copied_words = []
        for word in words:
            if not isinstance(word, dict):
                raise ValueError("MODAL_ASR_RESULT_TIMING_INVALID")
            word_start, word_end = _time(word.get("start")), _time(word.get("end"))
            token = str(word.get("word") or "")
            if (word_end <= word_start or word_end > audio_duration + .05
                    or word_start < start - .05 or word_end > end + .05 or not token.strip()):
                raise ValueError("MODAL_ASR_RESULT_TIMING_INVALID")
            key = (word_start, word_end, token)
            if key in seen_words:
                raise ValueError("MODAL_ASR_DUPLICATE_WORD_TIMESTAMP")
            seen_words.add(key)
            copied_words.append({"word": token, "text": token, "start": word_start,
                                 "end": word_end,
                                 **({"probability": word["probability"]}
                                    if isinstance(word.get("probability"), (int, float))
                                    and math.isfinite(word["probability"]) else {})})
        normalized.append({"start": start, "end": end,
                           "text": str(segment.get("text") or "").strip(),
                           "words": copied_words})
    return {"source_sha256": source_sha256, "audio_sha256": audio_sha256,
            "provider": "modal", "model": MODEL_ID, "asr_model": "faster-whisper-large-v3",
            "asr_policy": POLICY, "language": language, "segments": normalized,
            "actual_elapsed_seconds": float(elapsed), "paid_api_calls": False,
            "observed_at": datetime.now(timezone.utc).isoformat()}


def _time(value):
    if isinstance(value, bool):
        raise ValueError("MODAL_ASR_RESULT_TIMING_INVALID")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("MODAL_ASR_RESULT_TIMING_INVALID") from exc
    if not math.isfinite(result) or result < 0:
        raise ValueError("MODAL_ASR_RESULT_TIMING_INVALID")
    return result


def _validate_cache(cache, *, source_sha256, audio_sha256, audio_duration):
    if (not isinstance(cache, dict) or cache.get("source_sha256") != source_sha256
            or cache.get("audio_sha256") != audio_sha256 or cache.get("provider") != "modal"
            or cache.get("model") != MODEL_ID or cache.get("asr_policy") != POLICY):
        raise ValueError("MODAL_ASR_CACHE_BINDING_INVALID")
    normalized_input = {**cache, "status": "PASS", "channel": "klippingsa",
                        "worker_verified_audio_sha256": audio_sha256}
    return _validate_transcript(normalized_input, source_sha256=source_sha256,
                                audio_sha256=audio_sha256, audio_duration=audio_duration)


def _write_failure(storage, *, source_sha, audio_sha, code):
    path = storage.output(f"cache/asr/failures/modal/{POLICY}/{source_sha}.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"provider": "modal", "model": MODEL_ID, "policy": POLICY,
               "source_sha256": source_sha, "audio_sha256": audio_sha,
               "failure_code": code, "observed_at": datetime.now(timezone.utc).isoformat()}
    path.write_text(json.dumps(payload), encoding="utf-8")


def _invoke_modal_worker(audio_path, *, source_sha, audio_sha, snapshot_path,
                         initial_prompt=None, subprocess_run=subprocess.run):
    from tools.klippingsa_modal_profile import profile_environment

    _, _, child_env = profile_environment()
    child_env.pop("GROQ_API_KEY", None)
    worker = Path(__file__).resolve().parents[1] / "tools" / "klippingsa_modal_asr.py"
    command = [sys.executable, "-B", str(worker), "--invoke",
               "--billing-snapshot", str(snapshot_path), "--audio-path", str(audio_path),
               "--source-sha256", source_sha, "--audio-sha256", audio_sha]
    if isinstance(initial_prompt, str) and initial_prompt.strip():
        command.extend(["--initial-prompt", initial_prompt.strip()[:320]])
    try:
        completed = subprocess_run(command, cwd=str(worker.parents[1]), env=child_env,
            capture_output=True, text=True, timeout=660)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("MODAL_ASR_WORKER_TIMEOUT") from exc
    if completed.returncode != 0:
        raise RuntimeError("MODAL_ASR_WORKER_FAILED")
    try:
        return json.loads(completed.stdout.strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError) as exc:
        raise ValueError("MODAL_ASR_WORKER_RESULT_INVALID") from exc


def transcribe_with_fallback(media, storage, *, local_fallback, worker_call=None,
                             run=subprocess.run, initial_prompt=None):
    """Use cached or admitted stateless Modal ASR; local fallback is explicit."""
    source_path = storage.input(media)
    source_sha = _sha(source_path)
    audio_path = storage.output(f"temp/audio/cache/{source_sha}.flac")
    prompt = (initial_prompt.strip()[:320]
              if isinstance(initial_prompt, str) and initial_prompt.strip() else None)
    if prompt is None:
        cache_path = storage.output(f"cache/asr/modal/{MODEL_REVISION[:7]}/{source_sha}.json")
    else:
        prompt_tag = hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:10]
        cache_path = storage.output(f"cache/asr/modal/{MODEL_REVISION[:7]}/{source_sha}.{prompt_tag}.json")
    audio_sha = None

    def fallback(code):
        try:
            _write_failure(storage, source_sha=source_sha, audio_sha=audio_sha, code=code)
        except OSError:
            raise RuntimeError("MODAL_ASR_FAILURE_AUDIT_WRITE_FAILED") from None
        transcript = local_fallback()
        if not isinstance(transcript, dict) or transcript.get("source_sha256") != source_sha:
            raise ValueError("Local ASR fallback is not bound to source media")
        result = dict(transcript)
        result["asr_route"] = "local_fallback"
        result["asr_fallback"] = {"used": True, "reason": code, "provider": "modal"}
        return result

    try:
        if not audio_path.is_file():
            _extract_audio(source_path, audio_path, run=run)
        audio_sha = _sha(audio_path)
        if audio_path.stat().st_size > MAX_AUDIO_BYTES:
            return fallback("MODAL_ASR_AUDIO_EXCEEDS_25MB")
        duration = _audio_duration(audio_path, run=run)
    except OSError:
        return fallback("MODAL_ASR_AUDIO_CACHE_IO_ERROR")
    except subprocess.SubprocessError:
        return fallback("MODAL_ASR_AUDIO_PREPARATION_FAILED")
    except RuntimeError as exc:
        safe_code = str(exc)
        if safe_code not in {"FFMPEG_UNAVAILABLE", "AUDIO_EXTRACTION_FAILED",
                             "FFPROBE_UNAVAILABLE", "AUDIO_DURATION_PROBE_FAILED"}:
            safe_code = "MODAL_ASR_AUDIO_PREPARATION_FAILED"
        return fallback(safe_code)
    except ValueError:
        return fallback("MODAL_ASR_AUDIO_DURATION_INVALID")

    if cache_path.exists():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError("MODAL_ASR_CACHE_CORRUPT") from exc
        transcript = _validate_cache(cached, source_sha256=source_sha,
                                     audio_sha256=audio_sha, audio_duration=duration)
        transcript["asr_route"] = "modal"
        return transcript

    try:
        snapshot_path, _, _ = _fresh_admission(storage)
    except Exception:
        return fallback("MODAL_ASR_BILLING_ADMISSION_FAILED")
    if worker_call is None:
        worker_call = _invoke_modal_worker
    try:
        call_kwargs = {"source_sha": source_sha, "audio_sha": audio_sha,
                       "snapshot_path": snapshot_path}
        if prompt is not None:
            call_kwargs["initial_prompt"] = prompt
        remote = worker_call(audio_path, **call_kwargs)
    except Exception as exc:
        code = str(exc)
        safe_codes = {"MODAL_ASR_WORKER_TIMEOUT", "MODAL_ASR_WORKER_FAILED",
                      "MODAL_ASR_WORKER_RESULT_INVALID"}
        return fallback(code if code in safe_codes else "MODAL_ASR_WORKER_FAILED")
    try:
        transcript = _validate_transcript(remote, source_sha256=source_sha,
                                          audio_sha256=audio_sha, audio_duration=duration)
    except (ValueError, TypeError, KeyError):
        return fallback("MODAL_ASR_RESULT_VALIDATION_FAILED")

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(transcript, ensure_ascii=False), encoding="utf-8")
    transcript["asr_route"] = "modal"
    return transcript
