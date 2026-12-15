"""Deterministic rule-based EDL author; LLM output is never executed as code."""
from __future__ import annotations

import hashlib
import re
from typing import Any


EMPHASIS_CUES = {
    "never", "always", "first", "last", "proof", "because", "why", "how",
    "not", "only", "exactly", "truth", "secret", "mistake", "warning",
    "important", "real", "actually", "finally",
}
SENTENCE_END = re.compile(r"[.!?…][\"'”’)\]]*$")


def _num(value: Any, default: float | None = None) -> float | None:
    try:
        number = float(value)
        return number if number == number and abs(number) != float("inf") else default
    except (TypeError, ValueError):
        return default


def _word_row(raw: dict[str, Any], duration: float) -> dict[str, Any] | None:
    text = str(raw.get("text", raw.get("word", ""))).strip()
    start = _num(raw.get("start_s", raw.get("start")))
    end = _num(raw.get("end_s", raw.get("end")))
    if not text or start is None or end is None or start < 0 or end <= start:
        return None
    if start >= duration:
        return None
    end = min(end, duration)
    if end <= start:
        return None
    return {
        "text": text, "start_s": round(start, 4), "end_s": round(end, 4),
        "speaker_id": raw.get("speaker_id"),
        "confidence": _num(raw.get("confidence")),
        "timing_source": raw.get("timing_source") if raw.get("timing_source") in {"aligned", "estimated", "manual", "unknown"} else "estimated",
    }


def _is_sentence_end(text: str) -> bool:
    return bool(SENTENCE_END.search(text))


def _emphasis_words(group: list[dict[str, Any]]) -> list[str]:
    candidates = []
    for word in group:
        text = word["text"].strip("“”\"'‘’.,!?;:()[]{}")
        if not text:
            continue
        if re.search(r"\d", text) or text.lower() in EMPHASIS_CUES:
            candidates.append(text.upper())
        elif text.isupper() and len(text) >= 2:
            candidates.append(text)
    return list(dict.fromkeys(candidates))[:2]


def _emotion(group: list[dict[str, Any]]) -> tuple[str, str]:
    joined = " ".join(w["text"] for w in group)
    if "!" in joined:
        return "surprise", "terminal exclamation punctuation cue; not an emotion diagnosis"
    if any(w["text"].lower().strip(".,!?") in EMPHASIS_CUES for w in group):
        return "emphasis", "lexical emphasis cue from a fixed local vocabulary"
    return "neutral", "rule-based default; no model-inferred emotion"


def _groups(words: list[dict[str, Any]], kind: str,
            max_words: int | None = None, max_chars: int | None = None) -> list[list[dict[str, Any]]]:
    short = kind == "short"
    max_words = max_words or (6 if short else 18)
    max_chars = max_chars or (46 if short else 90)
    groups: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    current_chars = 0
    for word in words:
        token_len = len(word["text"]) + (1 if current else 0)
        should_break = bool(current) and (
            len(current) >= max_words or current_chars + token_len > max_chars
        )
        if should_break:
            groups.append(current)
            current, current_chars = [], 0
        current.append(word)
        current_chars += len(word["text"]) + (1 if len(current) > 1 else 0)
        if _is_sentence_end(word["text"]):
            groups.append(current)
            current, current_chars = [], 0
    if current:
        groups.append(current)
    return groups


def _identity(prefix: str, counter: int) -> str:
    return "%s_%04d" % (prefix, counter)


def rule_based_edl(source: dict[str, Any], words: list[dict[str, Any]], *,
                   profile_id: str = "shorts_energy_v1", kind: str = "short",
                   canvas: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build a conservative EDL from source facts and supplied word timings.

    It deliberately does not invent shot cuts. If no shot-change/asset analysis is
    available, the source stays one continuous segment and beats/captions are
    placed only at provided word times.
    """
    if kind not in {"short", "long"}:
        raise ValueError("kind must be 'short' or 'long'")
    duration = _num(source.get("duration_s"))
    if duration is None or duration <= 0:
        max_end = max((_num(w.get("end_s", w.get("end")), 0.0) or 0.0 for w in words if isinstance(w, dict)), default=0.0)
        duration = max(0.1, max_end)
    asset_id = str(source.get("asset_id") or source.get("source_id") or
                   hashlib.sha256(str(source.get("path", "unknown-source")).encode("utf-8")).hexdigest()[:16])
    normalized_words = []
    for raw in words:
        if isinstance(raw, dict):
            row = _word_row(raw, duration)
            if row is not None:
                normalized_words.append(row)
    normalized_words.sort(key=lambda item: (item["start_s"], item["end_s"]))
    if not normalized_words:
        raise ValueError("rule_based_edl requires at least one valid word timing")

    if canvas is None:
        canvas = {"width": 1080, "height": 1920, "fps": 30} if kind == "short" else {
            "width": 1920, "height": 1080, "fps": 30
        }
    safe_canvas = {
        "width": int(canvas.get("width", 1080 if kind == "short" else 1920)),
        "height": int(canvas.get("height", 1920 if kind == "short" else 1080)),
        "fps": float(canvas.get("fps", 30)),
    }
    edl = {
        "schema_version": "1.0.0",
        "profile_id": profile_id,
        "author": "rule_based",
        "source": {
            "asset_id": asset_id, "duration_s": round(float(duration), 4),
            "path": str(source.get("path", "")) if source.get("path") else "",
            "sha256": source.get("sha256") if isinstance(source.get("sha256"), str) else None,
            "source_id": str(source.get("source_id", asset_id)),
        },
        "canvas": safe_canvas,
        "segments": [{
            "segment_id": "seg_source_001",
            "source_start_s": 0.0,
            "source_end_s": round(float(duration), 4),
            "timeline_start_s": 0.0,
            "timeline_end_s": round(float(duration), 4),
            "reason": "Conservative source-preserving segment; no verified shot boundary was supplied.",
        }],
        "word_timings": normalized_words,
        "beats": [],
        "events": [],
        "metadata": {
            "rule_set": "edl_author.rule_based_edl",
            "mode": kind,
            "timing_source_summary": (
                "supplied timings preserved; rows default to estimated when timing_source is absent"
            ),
            "assumptions": [
                "No cut points are invented when reliable shot-boundary evidence is absent.",
                "Punctuation and lexical emphasis are cues only, not verified emotional states.",
                "Captions use provided word times; timing quality depends on the source alignment.",
            ],
        },
    }

    caption_groups = _groups(normalized_words, kind)
    beat_groups = _groups(normalized_words, kind,
                          max_words=12 if kind == "short" else 24,
                          max_chars=75 if kind == "short" else 150)
    for index, group in enumerate(beat_groups, 1):
        emotion, reason = _emotion(group)
        start = group[0]["start_s"]
        end = group[-1]["end_s"]
        edl["beats"].append({
            "beat_id": _identity("beat", index),
            "start_word": normalized_words.index(group[0]),
            "end_word": normalized_words.index(group[-1]),
            "start_s": start, "end_s": end,
            "emotion": emotion, "emphasis_words": _emphasis_words(group),
            "reason": reason,
            "source_ids": [asset_id],
        })

    for index, group in enumerate(caption_groups, 1):
        start = group[0]["start_s"]
        end = group[-1]["end_s"]
        if end - start < 0.1:
            end = min(float(duration), start + 0.1)
        text = " ".join(word["text"] for word in group).strip()
        if kind == "short":
            text = text.upper()
            event_type = "phrase_caption"
        else:
            event_type = "sentence_subtitle"
        emotion, _reason = _emotion(group)
        event = {
            "event_id": _identity("caption", index),
            "segment_id": "seg_source_001",
            "kind": "caption",
            "type": event_type,
            "start_s": round(start, 4), "end_s": round(end, 4),
            "text": text[:2000],
            "emotion": emotion,
            "emphasis_words": _emphasis_words(group),
            "reason": "Caption phrase formed from supplied word boundaries.",
            "params": {"line_limit": 2, "max_words": 6 if kind == "short" else 18},
        }
        edl["events"].append(event)

    # Only explicit exclamation punctuation can request a single restrained push-in,
    # spaced away from neighbouring events. Caption changes alone never trigger zooms.
    if kind == "short":
        next_allowed = 0.0
        effect_index = 1
        for group in beat_groups:
            joined = " ".join(w["text"] for w in group)
            if "!" not in joined:
                continue
            start = max(0.0, float(group[0]["start_s"]))
            end = min(float(duration), start + 0.7)
            if start < next_allowed or end - start < 0.2:
                continue
            edl["events"].append({
                "event_id": _identity("effect", effect_index),
                "segment_id": "seg_source_001",
                "kind": "effect",
                "type": "push_in",
                "start_s": round(start, 4),
                "end_s": round(end, 4),
                "reason": "Explicit exclamation punctuation cue; no effect is added for ordinary caption changes.",
                "params": {"start_scale": 1.0, "end_scale": 1.04, "easing": "smoothstep", "priority": 1.0},
            })
            effect_index += 1
            next_allowed = end + 2.5

    # Remove empty optional path/sha fields so strict schema remains happy.
    if not edl["source"].get("path"):
        edl["source"].pop("path")
    if not edl["source"].get("sha256"):
        edl["source"].pop("sha256")
    return edl
