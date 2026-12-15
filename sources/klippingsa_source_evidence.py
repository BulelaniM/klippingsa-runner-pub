"""Acquire public source windows for the creator-discovery handoff."""
import json
import os
from datetime import datetime
import re
import subprocess
import time
from uuid import uuid4

from klippingsa_drama_research import CONTROL_IDS, SourceBelowHD, _acquire, _audio_transcript, _source_evidence
from klippingsa_story_paths import Storage
from newsroom.common import write_json

from .klippingsa_trending import topic_tokens


def _default_transcriber(storage, model_name):
    def local_transcribe(media, source_storage):
        media_path = source_storage.input(media)
        if os.name != "nt" or os.environ.get("SA_BOT_KLIPPINGSA_DAILY_POLICY") != "1":
            return _audio_transcript(media_path, source_storage, model_name=model_name)
        import msvcrt

        lock_path = storage.output("cache/klippingsa_whisper.lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + 120
        with lock_path.open("a+b") as lock:
            lock.seek(0)
            while True:
                try:
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError("ASR slot unavailable")
                    time.sleep(.25)
            try:
                return _audio_transcript(media_path, source_storage, model_name=model_name)
            finally:
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)

    def transcribe(media, source_storage):
        media_path = source_storage.input(media)
        if os.environ.get("SA_BOT_KLIPPINGSA_MODAL_ASR") == "1":
            from .klippingsa_modal_asr import transcribe_with_fallback

            return transcribe_with_fallback(
                media_path, source_storage,
                local_fallback=lambda: local_transcribe(media_path, source_storage),
            )
        if os.environ.get("SA_BOT_KLIPPINGSA_GROQ_ASR") != "1":
            return local_transcribe(media_path, source_storage)
        from .klippingsa_groq_asr import transcribe_with_fallback

        return transcribe_with_fallback(
            media_path, source_storage,
            local_fallback=lambda: local_transcribe(media_path, source_storage),
        )

    return transcribe


def _download_failure(exc):
    stderr = exc.stderr or ""
    if isinstance(stderr, bytes):
        stderr = stderr.decode("utf-8", errors="replace")
    if re.search(r"captcha|not a bot|sign in to confirm|HTTP Error 429", stderr, re.IGNORECASE):
        return "PROVIDER_ACCESS_CHALLENGE"
    return "PUBLIC_MEDIA_DOWNLOAD_FAILED"


def _acquisition_issue(exc):
    """Expose only known local failure codes, never arbitrary provider text."""
    if str(exc) in {"PROMO_TRAILER_REJECTED", "NON_SA_LOCALE_SOURCE",
                    "CAPTION_SEARCH_NO_VALID_WINDOW", "CAPTION_SEARCH_INDEX_CHANGED",
                    "CAPTION_SEARCH_CONTEXT_BUDGET_EXCEEDED"}:
        return str(exc)
    return {
        "Candidate could not be verified as a dated public source": "PUBLIC_SOURCE_METADATA_UNVERIFIED",
        "Public source channel ID changed": "SOURCE_CHANNEL_ID_MISMATCH",
        "Long source has no bounded English caption index": "SOURCE_CAPTION_INDEX_UNAVAILABLE",
        "No relevant caption window found": "SOURCE_CAPTIONS_TOPIC_NOT_FOUND",
        "Candidate media unavailable or outside size cap": "SOURCE_MEDIA_SIZE_OR_AVAILABILITY",
        "No timestamped speech in source": "SOURCE_TIMESTAMPED_SPEECH_MISSING",
        "Transcript is not bound to this audio/video": "SOURCE_TRANSCRIPT_HASH_MISMATCH",
    }.get(str(exc), type(exc).__name__)


def _caption_search_clues(captured, source, storage):
    caption = captured.get("caption_index_path")
    if not caption:
        return []
    try:
        path = storage.input(caption)
        if path.stat().st_size > 8 * 1024 * 1024:
            return []
        events = json.loads(path.read_text(encoding="utf-8"))["events"]
    except (OSError, ValueError, KeyError):
        return []
    offset = source.get("source_time_offset", 0)
    captured_end = max(line["end"] for line in source["lines"])
    return [{"start": event["tStartMs"] / 1000 - offset,
             "text": " ".join("".join(segment.get("utf8", "") for segment in event["segs"]).split()),
             "basis": "PLATFORM_CAPTION_LEAD"}
            for event in events if event.get("segs") and isinstance(event.get("tStartMs"), (int, float))
            and offset <= event["tStartMs"] / 1000 <= offset + captured_end][:160]


def verify_handoff(root, handoff, *, acquire=_acquire, transcribe=None, progress=None):
    """Treat captions as a search index and independently transcribe the downloaded audio."""
    storage = Storage(root)
    if transcribe is None:
        model_name = "small.en" if storage.input("cache/models/faster-whisper-small.en/model.bin").is_file() else "base"
        transcribe = _default_transcriber(storage, model_name)
    folder = storage.output("research/creator_evidence") / uuid4().hex[:12]
    folder.mkdir(parents=True, exist_ok=False)
    terms = topic_tokens(handoff["video_query"])
    for generic in ("calls", "drama", "finally", "new", "reacts", "speaks", "viral"):
        terms.discard(generic)
    attempts = []
    report = {"status": "NO_VERIFIED_SOURCE", "attempts": attempts, "sources": [], "attributed_sources": [],
              "topic": handoff["trend"]["title"], "report_path": str(folder / "evidence.json")}

    def record(url, status, **details):
        attempts.append({"url": url, "status": status, **details})
        report["status"] = ("SOURCE_AUDIO_VERIFIED" if report["sources"] else
                            "ATTRIBUTED_AUDIO_ONLY" if report["attributed_sources"] else "NO_VERIFIED_SOURCE")
        if progress is not None:
            from klippingsa_daily_slots import write_checkpoint

            write_checkpoint(folder / "evidence.json", report)
            progress(report)
    questions = [{"terms": sorted(terms), "alternate_terms": handoff.get("audio_search_terms", [])}]
    candidates = [handoff["candidate_video"], *handoff["related_video_leads"]]
    for row in candidates[:3]:
        video_id = row["video_id"]
        url = row["source_url"]
        options = {}
        if row.get("source_kind") == "public_post":
            link = re.fullmatch(r"https://(?:www\.)?(?:x|twitter)\.com/([\w]+)/status/(\d+)", url)
            if not link or link[2] != video_id:
                continue
            try:
                date = datetime.strptime(row["upload_date"], "%Y%m%d").date().isoformat()
            except (ValueError, TypeError, KeyError):
                continue
            options = {"handle": "@" + link[1], "published": date, "public_post_window": True,
                       "source_time_offset": row.get("source_time_offset", 0)}
        elif (video_id in CONTROL_IDS or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id)
              or url != f"https://www.youtube.com/watch?v={video_id}"):
            continue
        try:
            captured = acquire({"url": url, "publisher": row["uploader"], "questions": questions,
                                "discovery_title": handoff["trend"]["title"],
                                "publisher_id": row.get("uploader_id"),
                                "context": handoff.get("audio_reference_context", ""), **options}, folder)
            evidence_capture = captured
            if ((os.environ.get("SA_BOT_KLIPPINGSA_MODAL_ASR") == "1"
                    or os.environ.get("SA_BOT_KLIPPINGSA_GROQ_ASR") == "1")
                    and isinstance(captured, dict) and captured.get("transcript")):
                # A prior local/base cache is not evidence for the explicitly
                # selected stronger provider route. Keep its artifact untouched.
                evidence_capture = dict(captured)
                evidence_capture.pop("transcript", None)
            source = _source_evidence(evidence_capture, storage, folder, transcribe)
        except subprocess.CalledProcessError as exc:
            reason = _download_failure(exc)
            record(url, reason)
            if reason == "PROVIDER_ACCESS_CHALLENGE":
                break
            continue
        except SourceBelowHD as exc:
            record(url, str(exc))
            continue
        except MemoryError:
            record(url, "ASR_MEMORY_LIMIT")
            continue
        except (OSError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired) as exc:
            record(url, type(exc).__name__, reason_code=_acquisition_issue(exc))
            continue
        spoken_terms = set().union(*(topic_tokens(line["text"]) for line in source["lines"]))
        matched = sorted(terms & spoken_terms)
        source["caption_search_clues"] = _caption_search_clues(captured, source, storage)
        source["matched_reference_terms"] = sorted(
            spoken_terms & {term for group in questions[0]["alternate_terms"] for term in group}
        )
        if len(matched) < min(2, max(1, len(terms))):
            report["attributed_sources"].append({**source, "matched_terms": matched})
            record(url, "TOPIC_TERMS_NOT_CONFIRMED_IN_AUDIO", matched=matched)
            continue
        report["sources"].append({**source, "matched_terms": matched})
        record(url, "ATTRIBUTED_AUDIO_CAPTURED")
    write_json(folder / "evidence.json", report)
    return report
