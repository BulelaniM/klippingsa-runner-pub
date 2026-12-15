"""Deterministic normalisation for KlippingSA EDL v1.0.0."""
from __future__ import annotations

import copy
import math
from collections import defaultdict
from typing import Any

from edl_contract import EFFECT_TYPES, OVERLAY_TYPES, CAPTION_TYPES, SFX_TYPES, validate_edl

DEFAULT_COLOURS = {
    "neutral": "#FFFFFF",
    "joy": "#FFC857",
    "anger": "#FF5A5F",
    "sadness": "#7DB7FF",
    "fear": "#C6A0FF",
    "surprise": "#20C997",
    "emphasis": "#FFC857",
    "uncertain": "#C9CED8",
}
FILTER_COSTS = {
    "push_in": 3, "shake": 2, "colour_flash": 2, "white_flash": 2,
    "bw_beat": 1, "punchy_grade": 4,
}
DURATION_LIMITS = {
    "push_in": (0.20, 6.0),
    "shake": (0.03, 1.0),
    "colour_flash": (0.05, 0.25),
    "white_flash": (0.033, 0.25),
    "bw_beat": (0.10, 2.0),
    "punchy_grade": (0.20, 30.0),
    "pip": (0.20, 30.0),
    "zoom_box": (0.20, 30.0),
    "sticker": (0.20, 10.0),
    "text_card": (0.50, 30.0),
    "lower_third": (0.50, 20.0),
    "pullup": (0.50, 20.0),
    "timeline": (0.50, 40.0),
    "map": (0.50, 40.0),
    "phrase_caption": (0.10, 8.0),
    "sentence_subtitle": (0.25, 15.0),
    "whoosh": (0.05, 2.0), "riser": (0.20, 5.0), "hit": (0.03, 1.0),
    "boom": (0.05, 1.2), "pop": (0.03, 0.8), "ding": (0.03, 0.8),
    "scratch": (0.03, 1.0), "swell": (0.20, 5.0),
}


def _nearest_boundary(value: float, candidates: list[float], tolerance: float) -> float | None:
    best = None
    best_delta = float("inf")
    for candidate in candidates:
        delta = abs(float(candidate) - value)
        if delta < best_delta:
            best, best_delta = candidate, delta
    return float(best) if best is not None and best_delta <= tolerance else None


def _valid_words(edl: dict[str, Any]) -> list[dict[str, Any]]:
    words = edl.get("word_timings", [])
    result = []
    for row in words if isinstance(words, list) else []:
        if not isinstance(row, dict):
            continue
        try:
            start, end = float(row["start_s"]), float(row["end_s"])
            text = str(row.get("text", ""))
        except (KeyError, TypeError, ValueError):
            continue
        if text and math.isfinite(start) and math.isfinite(end) and 0 <= start < end:
            result.append({**row, "start_s": start, "end_s": end})
    return sorted(result, key=lambda row: (row["start_s"], row["end_s"]))


def _source_to_timeline(source_time: float, segment: dict[str, Any]) -> float:
    source_start = float(segment["source_start_s"])
    source_end = float(segment["source_end_s"])
    timeline_start = float(segment["timeline_start_s"])
    timeline_end = float(segment["timeline_end_s"])
    source_span = max(0.0001, source_end - source_start)
    timeline_span = max(0.0001, timeline_end - timeline_start)
    fraction = (source_time - source_start) / source_span
    return timeline_start + fraction * timeline_span


def _snap_edl_segment_boundaries(edl: dict[str, Any], words: list[dict[str, Any]],
                                 tolerance_s: float, changes: list[str]) -> None:
    candidates = sorted({float(x) for w in words for x in (w["start_s"], w["end_s"])})
    if not candidates:
        return
    source_duration = float(edl["source"]["duration_s"])
    for seg in edl.get("segments", []):
        for field in ("source_start_s", "source_end_s"):
            old = float(seg[field])
            proposed = _nearest_boundary(old, candidates, tolerance_s)
            if proposed is not None and field == "source_start_s" and old <= 0.001:
                continue  # Preserve a true source head at zero.
            if proposed is not None and field == "source_end_s" and abs(old - source_duration) <= 0.001:
                continue  # Preserve the true source tail.
            if proposed is not None and proposed != old:
                # Only move when the snap remains a non-empty valid source range.
                other = float(seg["source_end_s"] if field == "source_start_s" else seg["source_start_s"])
                valid = proposed < other if field == "source_start_s" else proposed > other
                if valid and proposed >= 0 and proposed <= source_duration:
                    seg[field] = round(proposed, 4)
                    changes.append("%s snapped %.4f -> %.4f" % (seg["segment_id"], old, proposed))


def _normalise_event_time(event: dict[str, Any], segment: dict[str, Any],
                          words: list[dict[str, Any]], tolerance_s: float,
                          changes: list[str]) -> None:
    start = float(event.get("start_s", 0.0))
    end = float(event.get("end_s", start + 0.1))
    low = float(segment["timeline_start_s"])
    high = float(segment["timeline_end_s"])
    start = min(max(start, low), high)
    end = min(max(end, low), high)
    if end <= start:
        end = min(high, start + 0.1)
        if end <= start:
            start = max(low, high - 0.1)
            end = high
    # Event time may snap to a source word boundary only if the mapped boundary is close.
    timeline_boundaries = []
    for word in words:
        for boundary in (word["start_s"], word["end_s"]):
            if float(segment["source_start_s"]) - tolerance_s <= boundary <= float(segment["source_end_s"]) + tolerance_s:
                timeline_boundaries.append(_source_to_timeline(boundary, segment))
    old_start, old_end = start, end
    snapped_start = _nearest_boundary(start, timeline_boundaries, tolerance_s)
    snapped_end = _nearest_boundary(end, timeline_boundaries, tolerance_s)
    if snapped_start is not None:
        start = snapped_start
    if snapped_end is not None:
        end = snapped_end
    if end <= start:
        start, end = old_start, old_end
    if start != old_start or end != old_end:
        changes.append("%s event timing snapped/clamped" % event.get("event_id", "unnamed"))
    event["start_s"] = round(start, 4)
    event["end_s"] = round(end, 4)


def _priority(event: dict[str, Any]) -> float:
    try:
        return float(event.get("params", {}).get("priority", 0.0))
    except (TypeError, ValueError, AttributeError):
        return 0.0


def edl_normalize(edl: dict[str, Any], *, tolerance_s: float = 0.04,
                  filter_budget_per_segment: int = 12,
                  overlay_budget_per_segment: int = 6,
                  min_flash_spacing_s: float = 1.0 / 3.0,
                  min_white_flash_spacing_s: float = 5.0,
                  sfx_spacing_s: float | None = None) -> dict[str, Any]:
    """Return a normalised copy; unknown event types are dropped, not executed."""
    if not isinstance(edl, dict):
        raise ValueError("EDL must be an object")
    result = copy.deepcopy(edl)
    changes: list[str] = []
    warnings: list[str] = []
    words = _valid_words(result)
    _snap_edl_segment_boundaries(result, words, max(0.0, float(tolerance_s)), changes)

    segments = result.get("segments", [])
    segment_map = {str(s.get("segment_id")): s for s in segments if isinstance(s, dict)}
    accepted = []
    dropped_unknown = 0
    for event in result.get("events", []):
        if not isinstance(event, dict):
            warnings.append("dropped non-object event")
            continue
        kind, typ = event.get("kind"), event.get("type")
        known = {
            "effect": EFFECT_TYPES, "overlay": OVERLAY_TYPES,
            "caption": CAPTION_TYPES, "sfx": SFX_TYPES,
        }
        if kind not in known or typ not in known.get(kind, set()):
            dropped_unknown += 1
            warnings.append("dropped unknown event type: %s/%s" % (kind, typ))
            continue
        sid = str(event.get("segment_id", ""))
        segment = segment_map.get(sid)
        if segment is None:
            warnings.append("dropped event with unknown segment_id: %s" % sid)
            continue
        event = copy.deepcopy(event)
        _normalise_event_time(event, segment, words, max(0.0, tolerance_s), changes)
        duration = float(event["end_s"]) - float(event["start_s"])
        lo, hi = DURATION_LIMITS.get(typ, (0.05, 30.0))
        bounded = min(hi, max(lo, duration))
        segment_end = float(segment["timeline_end_s"])
        segment_start = float(segment["timeline_start_s"])
        if bounded != duration:
            new_start = float(event["start_s"])
            new_end = min(segment_end, new_start + bounded)
            if new_end - new_start < lo:
                new_start = max(segment_start, segment_end - lo)
                new_end = min(segment_end, new_start + lo)
            if new_end <= new_start:
                warnings.append("dropped event that cannot fit minimum duration: %s" % event["event_id"])
                continue
            event["start_s"], event["end_s"] = round(new_start, 4), round(new_end, 4)
            changes.append("%s duration clamped" % event["event_id"])
        if kind == "caption":
            emotion = str(event.get("emotion", "neutral")).lower()
            event["emotion"] = emotion if emotion in DEFAULT_COLOURS else "neutral"
            event["colour"] = DEFAULT_COLOURS[event["emotion"]]
            emphasis = event.get("emphasis_words", [])
            if not isinstance(emphasis, list):
                emphasis = []
            event["emphasis_words"] = [str(item)[:80] for item in emphasis[:2]]
        accepted.append(event)

    # Effect budget: preserve the highest-priority choices, then restore timeline order.
    for sid in segment_map:
        effects = [e for e in accepted if e.get("segment_id") == sid and e.get("kind") == "effect"]
        ranked = sorted(effects, key=lambda e: (-_priority(e), float(e["start_s"]), str(e["event_id"])))
        chosen = []
        used_cost = 0
        for event in ranked:
            cost = FILTER_COSTS.get(event["type"], 1)
            if used_cost + cost <= filter_budget_per_segment:
                chosen.append(event["event_id"])
                used_cost += cost
            else:
                warnings.append("dropped %s: per-segment filter budget exceeded" % event["event_id"])
        chosen_set = set(chosen)
        accepted = [e for e in accepted if not (
            e.get("segment_id") == sid and e.get("kind") == "effect" and e.get("event_id") not in chosen_set
        )]

        overlays = [e for e in accepted if e.get("segment_id") == sid and e.get("kind") == "overlay"]
        ranked_overlays = sorted(overlays, key=lambda e: (-_priority(e), float(e["start_s"]), str(e["event_id"])))
        keep_overlay_ids = {e["event_id"] for e in ranked_overlays[:max(0, overlay_budget_per_segment)]}
        for event in ranked_overlays[max(0, overlay_budget_per_segment):]:
            warnings.append("dropped %s: per-segment overlay budget exceeded" % event["event_id"])
        accepted = [e for e in accepted if not (
            e.get("segment_id") == sid and e.get("kind") == "overlay" and e.get("event_id") not in keep_overlay_ids
        )]

    # Limit the flash rate, and ensure white flashes are separated by at least 5 s.
    flashes = sorted([e for e in accepted if e.get("kind") == "effect" and
                      e.get("type") in {"colour_flash", "white_flash"}],
                     key=lambda e: (-_priority(e), float(e["start_s"])))
    kept_flashes = []
    for event in flashes:
        start = float(event["start_s"])
        if event["type"] == "white_flash" and any(
            x["type"] == "white_flash" and abs(start - float(x["start_s"])) < min_white_flash_spacing_s
            for x in kept_flashes
        ):
            warnings.append("dropped %s: white flashes must be at least %.2fs apart" %
                            (event["event_id"], min_white_flash_spacing_s))
            continue
        recent = [x for x in kept_flashes if start - float(x["start_s"]) < 1.0 and start >= float(x["start_s"])]
        if len(recent) >= 3:
            warnings.append("dropped %s: more than three flashes per second" % event["event_id"])
            continue
        if any(abs(start - float(x["start_s"])) < min_flash_spacing_s and
               x.get("segment_id") == event.get("segment_id") for x in kept_flashes):
            warnings.append("dropped %s: flash spacing too short" % event["event_id"])
            continue
        kept_flashes.append(event)
    keep_flash_ids = {e["event_id"] for e in kept_flashes}
    accepted = [e for e in accepted if not (
        e.get("kind") == "effect" and e.get("type") in {"colour_flash", "white_flash"}
        and e.get("event_id") not in keep_flash_ids
    )]

    # SFX spacing is profile-specific; the default respects the stricter Shorts rate.
    profile_id = str(result.get("profile_id", "")).lower()
    spacing = sfx_spacing_s if sfx_spacing_s is not None else (2.5 if "short" in profile_id or "shorts" in profile_id else 6.0)
    sfx_events = sorted([e for e in accepted if e.get("kind") == "sfx"],
                        key=lambda e: (-_priority(e), float(e["start_s"])))
    kept_sfx = []
    for event in sfx_events:
        if any(abs(float(event["start_s"]) - float(prev["start_s"])) < spacing
               and event.get("segment_id") == prev.get("segment_id") for prev in kept_sfx):
            warnings.append("dropped %s: SFX spacing %.2fs" % (event["event_id"], spacing))
            continue
        kept_sfx.append(event)
    keep_sfx_ids = {e["event_id"] for e in kept_sfx}
    accepted = [e for e in accepted if not (
        e.get("kind") == "sfx" and e.get("event_id") not in keep_sfx_ids
    )]

    accepted.sort(key=lambda e: (float(e["start_s"]), str(e["segment_id"]), str(e["event_id"])))
    result["events"] = accepted
    metadata = result.setdefault("metadata", {})
    metadata["normalization"] = {
        "version": "1.0.0",
        "word_boundary_tolerance_s": tolerance_s,
        "changes": changes,
        "warnings": warnings,
        "dropped_unknown_events": dropped_unknown,
        "effect_count": sum(1 for e in accepted if e.get("kind") == "effect"),
        "overlay_count": sum(1 for e in accepted if e.get("kind") == "overlay"),
        "caption_count": sum(1 for e in accepted if e.get("kind") == "caption"),
        "sfx_count": sum(1 for e in accepted if e.get("kind") == "sfx"),
    }
    errors = validate_edl(result)
    if errors:
        raise ValueError("normalised EDL is invalid:\n- " + "\n- ".join(errors))
    return result
