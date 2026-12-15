"""Strict EDL contract validation; no third-party runtime dependency is required."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

SCHEMA_PATH = Path(__file__).with_name("edl_schema.json")
EFFECT_TYPES = {"push_in", "shake", "colour_flash", "white_flash", "bw_beat", "punchy_grade"}
OVERLAY_TYPES = {"pip", "zoom_box", "sticker", "text_card", "lower_third", "pullup", "timeline", "map"}
CAPTION_TYPES = {"phrase_caption", "sentence_subtitle"}
SFX_TYPES = {"whoosh", "riser", "hit", "boom", "pop", "ding", "scratch", "swell"}
KNOWN_TYPES = EFFECT_TYPES | OVERLAY_TYPES | CAPTION_TYPES | SFX_TYPES


class EDLValidationError(ValueError):
    """Raised when an EDL violates the schema or timeline invariants."""


def load_schema(path: str | Path | None = None) -> dict[str, Any]:
    target = Path(path) if path else SCHEMA_PATH
    with target.open("r", encoding="utf-8") as stream:
        result = json.load(stream)
    if not isinstance(result, dict):
        raise EDLValidationError("EDL schema must be a JSON object")
    return result


def _basic_errors(edl: Any) -> list[str]:
    errors: list[str] = []
    if not isinstance(edl, dict):
        return ["EDL root must be an object"]
    required = {"schema_version", "profile_id", "author", "source", "canvas", "segments", "beats", "events"}
    allowed_root = required | {"word_timings", "metadata"}
    for extra in sorted(set(edl) - allowed_root):
        errors.append("unknown root property: " + str(extra))
    missing = sorted(required - set(edl))
    if missing:
        errors.append("missing required properties: " + ", ".join(missing))
        return errors
    if edl.get("schema_version") != "1.0.0":
        errors.append("schema_version must be '1.0.0'")
    if not isinstance(edl.get("profile_id"), str) or not re.match(r"^[A-Za-z0-9_.-]+$", edl.get("profile_id", "")):
        errors.append("profile_id must contain only letters, digits, underscore, dot or hyphen")
    if edl.get("author") not in {"rule_based", "groq", "gemini", "manual"}:
        errors.append("author is not an allowed author")
    source = edl.get("source")
    if not isinstance(source, dict):
        errors.append("source must be an object")
        source = {}
    for extra in sorted(set(source) - {"asset_id", "duration_s", "path", "sha256", "source_id"}):
        errors.append("unknown source property: " + str(extra))
    try:
        source_duration = float(source.get("duration_s"))
        if not source.get("asset_id") or source_duration <= 0:
            errors.append("source requires asset_id and positive duration_s")
    except (TypeError, ValueError):
        errors.append("source.duration_s must be positive number")
        source_duration = 0.0
    canvas = edl.get("canvas")
    if not isinstance(canvas, dict):
        errors.append("canvas must be an object")
    else:
        for extra in sorted(set(canvas) - {"width", "height", "fps"}):
            errors.append("unknown canvas property: " + str(extra))
        for key, low, high in (("width", 240, 7680), ("height", 240, 4320)):
            value = canvas.get(key)
            if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
                errors.append("canvas.%s must be an integer from %d to %d" % (key, low, high))
        try:
            fps = float(canvas.get("fps"))
            if not 1 <= fps <= 120:
                errors.append("canvas.fps must be between 1 and 120")
        except (TypeError, ValueError):
            errors.append("canvas.fps must be numeric")
    segments = edl.get("segments")
    if not isinstance(segments, list) or not segments:
        errors.append("segments must be a non-empty array")
        segments = []
    segment_ids: set[str] = set()
    timeline_ranges: list[tuple[float, float, str]] = []
    for i, seg in enumerate(segments):
        prefix = "segments[%d]" % i
        if not isinstance(seg, dict):
            errors.append(prefix + " must be an object")
            continue
        for extra in sorted(set(seg) - {"segment_id", "source_start_s", "source_end_s", "timeline_start_s", "timeline_end_s", "reason", "beat_id"}):
            errors.append(prefix + " has unknown property: " + str(extra))
        sid = seg.get("segment_id")
        if not isinstance(sid, str) or not sid or sid in segment_ids:
            errors.append(prefix + ".segment_id must be a unique non-empty string")
        else:
            segment_ids.add(sid)
        values = {}
        for key in ("source_start_s", "source_end_s", "timeline_start_s", "timeline_end_s"):
            try:
                values[key] = float(seg.get(key))
            except (TypeError, ValueError):
                errors.append(prefix + "." + key + " must be numeric")
                values[key] = 0.0
        if values["source_start_s"] < 0 or values["source_end_s"] <= values["source_start_s"]:
            errors.append(prefix + " has an invalid source range")
        if values["source_end_s"] > source_duration + 0.001:
            errors.append(prefix + " source_end_s exceeds source duration")
        if values["timeline_start_s"] < 0 or values["timeline_end_s"] <= values["timeline_start_s"]:
            errors.append(prefix + " has an invalid timeline range")
        else:
            timeline_ranges.append((values["timeline_start_s"], values["timeline_end_s"], str(sid)))
        if not isinstance(seg.get("reason"), str) or not seg.get("reason", "").strip():
            errors.append(prefix + ".reason must be a non-empty string")
    timeline_ranges.sort()
    for left, right in zip(timeline_ranges, timeline_ranges[1:]):
        if right[0] < left[1] - 0.001:
            errors.append("timeline segments overlap: %s and %s" % (left[2], right[2]))
    beats = edl.get("beats")
    if not isinstance(beats, list):
        errors.append("beats must be an array")
        beats = []
    beat_ids: set[str] = set()
    for i, beat in enumerate(beats):
        if not isinstance(beat, dict):
            errors.append("beats[%d] must be an object" % i)
            continue
        if set(beat) - {"beat_id", "start_word", "end_word", "start_s", "end_s", "emotion", "emphasis_words", "reason", "source_ids"}:
            errors.append("beats[%d] has unknown properties" % i)
        beat_id = beat.get("beat_id")
        if not isinstance(beat_id, str) or not beat_id or beat_id in beat_ids:
            errors.append("beats[%d].beat_id must be a unique non-empty string" % i)
        else:
            beat_ids.add(beat_id)
        try:
            if int(beat["start_word"]) < 0 or int(beat["end_word"]) < int(beat["start_word"]):
                errors.append("beats[%d] has invalid word range" % i)
            if float(beat["start_s"]) < 0 or float(beat["end_s"]) <= float(beat["start_s"]) or float(beat["end_s"]) > source_duration + 0.001:
                errors.append("beats[%d] has invalid source timing" % i)
        except (KeyError, TypeError, ValueError):
            errors.append("beats[%d] requires word indexes and numeric start_s/end_s" % i)
        if beat.get("emotion") not in {"neutral", "joy", "anger", "sadness", "fear", "surprise", "emphasis", "uncertain"}:
            errors.append("beats[%d].emotion is not supported" % i)
        if not isinstance(beat.get("reason"), str) or not beat.get("reason", "").strip():
            errors.append("beats[%d].reason must be non-empty" % i)

    words = edl.get("word_timings", [])
    if not isinstance(words, list):
        errors.append("word_timings must be an array when supplied")
        words = []
    last_word_start = -1.0
    for i, word in enumerate(words):
        if not isinstance(word, dict):
            errors.append("word_timings[%d] must be an object" % i)
            continue
        for extra in sorted(set(word) - {"text", "start_s", "end_s", "speaker_id", "confidence", "timing_source"}):
            errors.append("word_timings[%d] has unknown property: %s" % (i, extra))
        try:
            start, end = float(word["start_s"]), float(word["end_s"])
            if start < 0 or end <= start or end > source_duration + 0.001:
                errors.append("word_timings[%d] has invalid source timing" % i)
            if start < last_word_start:
                errors.append("word_timings must be ordered by start_s")
            last_word_start = start
        except (KeyError, TypeError, ValueError):
            errors.append("word_timings[%d] requires numeric start_s/end_s" % i)
        if not isinstance(word.get("text"), str) or not word.get("text"):
            errors.append("word_timings[%d].text must be a non-empty string" % i)
    events = edl.get("events")
    if not isinstance(events, list):
        errors.append("events must be an array")
        events = []
    event_ids: set[str] = set()
    segment_lookup = {str(s.get("segment_id")): s for s in segments if isinstance(s, dict)}
    for i, event in enumerate(events):
        prefix = "events[%d]" % i
        if not isinstance(event, dict):
            errors.append(prefix + " must be an object")
            continue
        for extra in sorted(set(event) - {"event_id", "segment_id", "kind", "type", "start_s", "end_s", "text", "emotion", "colour", "emphasis_words", "params", "asset_id", "source_id", "reason"}):
            errors.append(prefix + " has unknown property: " + str(extra))
        eid = event.get("event_id")
        if not isinstance(eid, str) or not eid or eid in event_ids:
            errors.append(prefix + ".event_id must be a unique non-empty string")
        else:
            event_ids.add(eid)
        sid = event.get("segment_id")
        if sid not in segment_lookup:
            errors.append(prefix + ".segment_id references an unknown segment")
        kind, typ = event.get("kind"), event.get("type")
        kind_types = {
            "effect": EFFECT_TYPES, "overlay": OVERLAY_TYPES,
            "caption": CAPTION_TYPES, "sfx": SFX_TYPES
        }
        if kind not in kind_types:
            errors.append(prefix + ".kind is not supported")
        elif typ not in kind_types[kind]:
            errors.append(prefix + ".type is not whitelisted for kind '%s'" % kind)
        try:
            start, end = float(event["start_s"]), float(event["end_s"])
            if start < 0 or end <= start:
                errors.append(prefix + " has invalid event duration")
            if sid in segment_lookup and isinstance(segment_lookup[sid], dict):
                seg = segment_lookup[sid]
                if start < float(seg["timeline_start_s"]) - 0.001 or end > float(seg["timeline_end_s"]) + 0.001:
                    errors.append(prefix + " falls outside its segment timeline range")
        except (KeyError, TypeError, ValueError):
            errors.append(prefix + " requires numeric start_s/end_s")
        if kind == "caption" and (not isinstance(event.get("text"), str) or not event.get("text")):
            errors.append(prefix + " caption event requires non-empty text")
    return errors


def validate_edl(edl: Any, schema_path: str | Path | None = None,
                 *, use_jsonschema: bool = True) -> list[str]:
    """Return all actionable validation errors; an empty list means valid."""
    errors = _basic_errors(edl)
    if errors or not use_jsonschema:
        return errors
    try:
        import jsonschema  # optional; used for full JSON Schema conformance if installed
    except ImportError:
        return errors
    schema = load_schema(schema_path)
    validator = jsonschema.Draft202012Validator(schema)
    for error in sorted(validator.iter_errors(edl), key=lambda e: list(map(str, e.absolute_path))):
        loc = ".".join(str(part) for part in error.absolute_path) or "$"
        errors.append("%s: %s" % (loc, error.message))
    return errors


def assert_valid_edl(edl: Any, schema_path: str | Path | None = None,
                     *, use_jsonschema: bool = True) -> dict[str, Any]:
    errors = validate_edl(edl, schema_path, use_jsonschema=use_jsonschema)
    if errors:
        raise EDLValidationError("EDL validation failed:\n- " + "\n- ".join(errors))
    return edl
