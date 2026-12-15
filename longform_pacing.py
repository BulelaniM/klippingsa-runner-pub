"""Deterministic long-form pacing layer for Editorial Pro v7.3.

Runs after the saved EDL and cached Edit Director pass. It may add restrained visual
interrupts and chapter cards, but never chooses clips, edits narration, or changes
research order. Every enhancement degrades to the original render on failure.
"""
from __future__ import annotations
import math

import hashlib
import re
from pathlib import Path
from typing import Any, Iterable

VISUAL_TRANSFORMS = {"push", "punch_in", "freeze_zoom", "shake", "flash", "speed_ramp"}
FACE_ZOOM_REASONS = {"new_entity", "emphasis", "punchline", "reveal"}
GRAPHIC_EFFECTS = {"whip", "highlight_box", "kinetic_text", "stat_pop", "date_stamp", "quote_card", "emoji_pop"}


def pacing_enabled(config: dict | None, kind: str = "long") -> bool:
    cfg = config or {}
    return (str(kind).lower() == "long" and bool(cfg.get("longform_pacing_enabled", True))
            and str(cfg.get("edit_level_long", cfg.get("edit_level", "standard"))).lower() != "off")


def _starts(part_items: list[dict], part_durations: list[float], join_specs: list[dict] | None,
            crossfade_seconds: float) -> list[float]:
    try:
        import edit_compiler
        return edit_compiler.map_clip_output_starts(part_items, part_durations, join_specs, crossfade_seconds)
    except Exception:
        out, t = [], 0.0
        specs = list(join_specs or [])
        for i, duration in enumerate(part_durations):
            if i:
                spec = specs[i-1] if i-1 < len(specs) else {}
                t += float(spec.get("pause_seconds", 0.0))
                if spec.get("mode") not in {"chapter_breath", "j_cut"}:
                    t -= float(spec.get("crossfade_seconds", crossfade_seconds))
            out.append(max(0.0, t))
            incoming = specs[i - 1] if i > 0 and i - 1 < len(specs) else {}
            actual_duration = float(duration)
            if incoming.get("mode") == "j_cut":
                actual_duration -= float(incoming.get("lead_seconds", incoming.get("crossfade_seconds", 0.28)))
            t += max(0.0, actual_duration)
        return out


def _match_context(context: dict, part_items: list[dict], starts: list[float]) -> dict[str, tuple[int, dict, float]]:
    segments = context.get("segments", []) if isinstance(context, dict) else []
    used: set[int] = set()
    matches: dict[str, tuple[int, dict, float]] = {}
    for seg in segments:
        bid = str(seg.get("beat_id", ""))
        for i, item in enumerate(part_items):
            if i in used or item.get("k") not in {"clip","voiceover"}:
                continue
            try:
                if item.get("k")=="voiceover":
                    import hashlib
                    same=seg.get("narration_digest")==hashlib.sha256(str(item.get("narration","")).encode()).hexdigest()
                else:
                    same = (str(item.get("vid")) == str(seg.get("vid"))
                            and abs(float(item.get("s", 0)) - float(seg.get("source_start", 0))) < 0.08
                            and abs(float(item.get("e", 0)) - float(seg.get("source_end", 0))) < 0.08)
            except (TypeError, ValueError):
                same = False
            if same:
                matches[bid] = (i, item, starts[i] if i < len(starts) else 0.0)
                used.add(i)
                break
    return matches


def _safe_word_text(words_by: dict[int, dict], start: int, end: int, cap: int = 12) -> str:
    selected = [str(words_by[i].get("text", "")) for i in range(start, min(end, start + cap - 1) + 1) if i in words_by]
    return " ".join(x for x in selected if x).strip()[:150]


def _effect_text(typ: str, fx: dict, beat: dict, seg: dict, words_by: dict[int, dict]) -> str:
    at = int(fx.get("at_word", beat.get("start_word", 0)))
    if typ == "date_stamp":
        # Only use a date that exists in source metadata; never invent one.
        return str(seg.get("source_date", "")).strip()[:40]
    if typ == "quote_card":
        # The words come directly from the supplied timestamped transcript context.
        return _safe_word_text(words_by, int(beat.get("start_word", at)), int(beat.get("end_word", at)), 12)
    if typ == "stat_pop":
        window = _safe_word_text(words_by, max(int(beat.get("start_word", at)), at - 2),
                                 min(int(beat.get("end_word", at)), at + 5), 8)
        return window if re.search(r"\d|\b(one|two|three|four|five|six|seven|eight|nine|ten|hundred|thousand|million|billion|percent)\b", window, re.I) else ""
    if typ == "kinetic_text":
        return _safe_word_text(words_by, at, min(int(beat.get("end_word", at)), at + 3), 4)
    if typ == "highlight_box":
        return _safe_word_text(words_by, at, min(int(beat.get("end_word", at)), at + 3), 4)
    if typ == "whip":
        return _safe_word_text(words_by, at, min(int(beat.get("end_word", at)), at + 2), 3)
    if typ == "emoji_pop":
        return "KEY MOMENT"
    return _safe_word_text(words_by, at, min(int(beat.get("end_word", at)), at + 4), 5)


def _person_mention_near_cue(beat: dict, at_word: int, words_by: dict[int, dict], window: int) -> bool:
    """Require a validated person entity whose transcript mention is close to the effect cue."""
    for entity in beat.get("entities", []) if isinstance(beat.get("entities"), list) else []:
        if not isinstance(entity, dict) or str(entity.get("type", "")).lower().strip() != "person":
            continue
        try:
            first = int(entity.get("first_mention_word"))
        except (TypeError, ValueError):
            continue
        if first not in words_by or abs(int(at_word) - first) > max(0, int(window)):
            continue
        name_tokens = [t for t in re.findall(r"[a-z0-9]+", str(entity.get("name", "")).lower()) if len(t) >= 3]
        if not name_tokens:
            continue
        nearby_tokens = set()
        for ix in range(max(0, first - 2), first + 4):
            nearby_tokens.update(re.findall(r"[a-z0-9]+", str(words_by.get(ix, {}).get("text", "")).lower()))
        if any(token in nearby_tokens for token in name_tokens):
            return True
    return False


def _safe_face_center(video_path: str | Path | None, timestamp: float, vision_module) -> list[float] | None:
    """Return normalized face centre only when a real detector successfully sees a face."""
    if video_path is None or vision_module is None:
        return None
    detector = getattr(vision_module, "face_center_at", None)
    if not callable(detector):
        return None
    try:
        face = detector(video_path, float(timestamp))
        if not isinstance(face, dict) or not face.get("available") or not face.get("detected"):
            return None
        cx, cy = float(face.get("center_x")), float(face.get("center_y"))
        if not (0.0 <= cx <= 1.0 and 0.0 <= cy <= 1.0):
            return None
        return [round(cx, 4), round(cy, 4)]
    except Exception:
        return None


def _plan_v3_build_camera_candidate(event_id, transform, start_s, end_s, reason, intensity, motion_warranted, origin):
    """Create a source-provenanced, inert Plan V3 candidate beside a legacy event."""
    if transform not in {"push", "punch_in"}:
        return None
    if motion_warranted is not True:
        return None
    if not isinstance(event_id, str) or not event_id.strip():
        return None
    if not isinstance(reason, str) or not reason.strip():
        return None
    if isinstance(start_s, bool) or not isinstance(start_s, (int, float)):
        return None
    if isinstance(end_s, bool) or not isinstance(end_s, (int, float)):
        return None
    start, end = float(start_s), float(end_s)
    if not (math.isfinite(start) and math.isfinite(end) and 0.0 <= start < end):
        return None
    if end - start > 2.2 + 1e-9:
        return None
    if not isinstance(origin, dict) or not origin:
        return None
    hook_guard = origin.get("hook_guard_seconds")
    if isinstance(hook_guard, bool) or not isinstance(hook_guard, (int, float)):
        return None
    if not math.isfinite(float(hook_guard)) or start < float(hook_guard) - 1e-9:
        return None
    if isinstance(intensity, bool) or not isinstance(intensity, int) or intensity not in (1, 2, 3):
        return None
    return {
        "event_id": event_id.strip(),
        "family": "camera.push_in",
        "start_s": start,
        "end_s": end,
        "reason": reason.strip(),
        "timing_basis": "output_timeline_seconds",
        "motion_warranted": True,
        "params": {"transform": transform, "intensity": intensity},
        "origin": dict(origin),
    }


def build_director_effect_events(directive: dict, context: dict, part_items: list[dict],
                                 part_durations: list[float], join_specs: list[dict] | None, *,
                                 root: str | Path, config: dict, style: dict,
                                 fx_library_module, edit_compiler_module,
                                 assembled_video: str | Path | None = None,
                                 editorial_vision_module=None) -> list[dict]:
    """Map validated long-form directives to deterministic transform/graphic events."""
    words_by = {int(w["index"]): w for w in context.get("words", [])
                if isinstance(w, dict) and str(w.get("index", "")).isdigit()}
    seg_by = {str(s.get("beat_id")): s for s in context.get("segments", [])}
    starts = _starts(part_items, part_durations, join_specs,
                     float(config.get("longform_audio_crossfade_seconds", 0.04)))
    matches = _match_context(context, part_items, starts)
    cache = Path(root) / "work" / "edit_assets" / "longform_effects"
    cache.mkdir(parents=True, exist_ok=True)
    events: list[dict] = []
    for beat in directive.get("beats", []) if isinstance(directive, dict) else []:
        bid = str(beat.get("beat_id", ""))
        seg = seg_by.get(bid)
        match = matches.get(bid)
        if not seg or not match:
            continue
        _part_i, item, out_start = match
        for fx in beat.get("effects", []) if isinstance(beat.get("effects"), list) else []:
            typ = str(fx.get("type", "")).lower().strip()
            at = fx.get("at_word")
            if typ not in VISUAL_TRANSFORMS | GRAPHIC_EFFECTS or not str(at).isdigit() or int(at) not in words_by:
                continue
            at = int(at)
            # These center-only transforms are deliberately suppressed in long-form.
            if typ in {"freeze_zoom", "shake"}:
                continue
            word = words_by[at]
            try:
                when = out_start + max(0.0, float(word.get("start", 0)) - float(seg.get("source_start", 0)))
            except (TypeError, ValueError):
                continue
            duration = max(0.4, min(2.2, float(fx.get("duration", 1.0))))
            hook_guard = max(0.0, float(config.get("edit_hook_protect_seconds_long", 2.5)))
            if when < hook_guard:
                continue
            try:
                intensity = max(1, min(2, int(fx.get("intensity", 1))))
            except (TypeError, ValueError):
                intensity = 1
            reason = str(fx.get("reason", "")).lower().strip()
            event = {"start": when, "end": when + duration, "label": f"long-form {typ}: {reason or 'editorial cue'}",
                     "hook_guard_seconds": hook_guard, "reason": reason, "intensity": intensity}
            if typ in {"punch_in", "push"}:
                if not bool(config.get("longform_face_zoom_enabled", True)):
                    continue
                if reason not in FACE_ZOOM_REASONS:
                    continue
                window = max(0, min(40, int(config.get("longform_face_zoom_mention_window_words", 8))))
                if not _person_mention_near_cue(beat, at, words_by, window):
                    continue
                face_center = _safe_face_center(assembled_video, when, editorial_vision_module)
                if face_center is None:
                    continue
                try:
                    punch_scale = min(1.28, max(1.03, float(config.get("longform_face_zoom_scale", 1.18))))
                except (TypeError, ValueError):
                    punch_scale = 1.18
                event["face_center"] = face_center
                event["zoom_scale"] = round(punch_scale if typ == "punch_in" else max(1.03, punch_scale - 0.06), 3)
                try:
                    event["ease_seconds"] = min(0.50, max(0.05, float(config.get("longform_zoom_ease_seconds", 0.24))))
                except (TypeError, ValueError):
                    event["ease_seconds"] = 0.24
                event["face_cue_verified"] = True
            if typ in VISUAL_TRANSFORMS:
                event["transform"] = typ
                if (typ in {"push", "punch_in"} and event.get("face_cue_verified") is True
                        and reason in FACE_ZOOM_REASONS and event.get("face_center") is not None
                        and event["end"] <= max((float(st) + float(dur) for st, dur in zip(starts, part_durations)), default=0.0) + 1e-6):
                    _candidate_seed = "|".join((str(assembled_video or root), str(bid), str(at), str(typ), str(len(events)), format(float(when), ".6f")))
                    _candidate_id = "long-" + __import__("hashlib").sha256(_candidate_seed.encode("utf-8")).hexdigest()[:24]
                    _candidate = _plan_v3_build_camera_candidate(
                        event_id=_candidate_id, transform=typ, start_s=event["start"], end_s=event["end"],
                        reason=reason, intensity=event["intensity"], motion_warranted=True,
                        origin={"producer": "longform_pacing.build_director_effect_events", "beat_id": bid,
                                "at_word": at, "warrant_basis": "approved_face_cue_and_semantic_reason",
                                "time_basis": "matched_output_start_plus_word_offset_from_segment_source_start",
                                "hook_guard_seconds": event.get("hook_guard_seconds", 2.5)},
                    )
                    if _candidate is not None:
                        event["plan_v3_candidate"] = _candidate
                events.append(event)
                continue
            text = _effect_text(typ, fx, beat, seg, words_by)
            if typ in {"date_stamp", "stat_pop", "quote_card", "kinetic_text", "highlight_box", "whip"} and not text:
                continue
            sig = hashlib.sha256((typ + "|" + text + "|" + str(style)).encode("utf-8")).hexdigest()[:20]
            png = cache / f"{sig}.png"
            if not png.is_file():
                try:
                    fx_library_module.render_short_effect_overlay(png, effect_type=typ, text=text,
                        reason=str(fx.get("reason", "emphasis")), intensity=intensity,
                        width=760, height=210, style=style)
                except Exception:
                    continue
            event["png"] = str(png)
            event["label"] = f"long-form {typ}: {text[:60]}"
            events.append(event)
    return sorted(events, key=lambda e: float(e.get("start", 0)))


def chapter_title_events(part_items: list[dict], part_durations: list[float], join_specs: list[dict] | None, *,
                         root: str | Path, config: dict, style: dict, fx_library_module,
                         existing_events: Iterable[dict] = ()) -> list[dict]:
    """Generate an animated chapter tag only at explicit chapter changes; avoid duplicates."""
    if not bool(config.get("longform_chapter_cards_enabled", True)):
        return []
    starts = _starts(part_items, part_durations, join_specs,
                     float(config.get("longform_audio_crossfade_seconds", 0.04)))
    cache = Path(root) / "work" / "edit_assets" / "longform_chapters"
    cache.mkdir(parents=True, exist_ok=True)
    existing = list(existing_events or [])
    output: list[dict] = []
    prev = ""
    guard = max(0.0, float(config.get("edit_hook_protect_seconds_long", 2.5)))
    for i, item in enumerate(part_items):
        if item.get("k") not in {"clip","voiceover"}:
            continue
        chapter = " ".join(str(item.get("chapter", "")).split())[:70]
        if not chapter:
            continue
        changed = bool(prev and chapter.casefold() != prev.casefold())
        prev = chapter
        if not changed:
            continue
        start = starts[i] if i < len(starts) else 0.0
        if start < guard:
            continue
        if any(abs(float(ev.get("start", -999)) - start) <= 2.5 and "chapter" in str(ev.get("label", "")).lower()
               for ev in existing):
            continue
        sig = hashlib.sha256((chapter + "|" + str(style)).encode("utf-8")).hexdigest()[:20]
        png = cache / f"chapter_{sig}.png"
        if not png.is_file():
            try:
                fx_library_module.render_chapter_tag(png, text=chapter, width=1000, height=190, style=style)
            except Exception:
                continue
        output.append({"png": str(png), "start": start, "end": start + 2.7,
                       "label": f"chapter title: {chapter}", "hook_guard_seconds": guard, "chapter_boundary": True})
    return output


def plan_pattern_interrupts(duration: float, *, interval_seconds: float = 20.0,
                            start_seconds: float = 20.0, occupied_times: Iterable[float] = (),
                            hook_guard_seconds: float = 2.5) -> list[dict]:
    """Add quiet push/punch interrupts at a deterministic 15-25 second cadence."""
    duration = max(0.0, float(duration))
    interval = max(15.0, min(25.0, float(interval_seconds)))
    occupied = [float(x) for x in occupied_times if _float_ok(x)]
    first = max(interval, float(start_seconds), float(hook_guard_seconds) + 1.0)
    events = []
    when = first
    idx = 0
    while when < duration - 3.0:
        if all(abs(when - used) >= 8.0 for used in occupied):
            typ = "push" if idx % 2 == 0 else "punch_in"
            events.append({"start": round(when, 3), "end": round(min(duration, when + 1.8), 3),
                           "transform": typ, "intensity": 1, "hook_guard_seconds": hook_guard_seconds,
                           "label": f"long-form pattern interrupt: {typ}", "reason": "deterministic_pacing"})
            idx += 1
        when += interval
    return events


def enforce_motion_continuity(events: Iterable[dict], *, duration: float,
                              minimum_zoom_gap_seconds: float = 11.0) -> tuple[list[dict], dict[str, Any]]:
    """Reject unmotivated/overlapping long-form zooms before they reach the compiler.

    ``push`` and ``punch_in`` require a validated semantic reason, a nearby face cue and
    a normalized target centre. Timer-only pattern interrupts have no such evidence and are
    dropped. Non-zoom graphics/transforms are passed through unchanged.
    """
    total = max(0.0, float(duration))
    gap = max(8.0, min(30.0, float(minimum_zoom_gap_seconds)))
    input_events = [dict(e) for e in (events or []) if isinstance(e, dict)]
    zoom_types = {"push", "punch_in", "freeze_zoom", "shake"}
    accepted: list[dict] = []
    dropped_unverified = 0
    dropped_spacing = 0
    dropped_invalid_time = 0
    last_zoom = -1e9
    def _safe_event_start(event: dict) -> float:
        value = event.get("start", 0)
        try:
            result = float(value or 0)
        except (TypeError, ValueError, OverflowError):
            return float("-inf")
        # NaN has unstable ordering semantics; route it through invalid-time rejection.
        if result != result or result in (float("inf"), float("-inf")):
            return float("-inf")
        return result

    for source_event in sorted(input_events, key=_safe_event_start):
        transform = str(source_event.get("transform", "")).lower().strip()
        if transform not in zoom_types:
            accepted.append(source_event)
            continue
        try:
            start = float(source_event.get("start", -1))
            end = float(source_event.get("end", -1))
            if not (0.0 <= start < end <= total):
                raise ValueError("out of bounds")
        except (TypeError, ValueError, OverflowError):
            dropped_invalid_time += 1
            continue
        center = source_event.get("face_center")
        valid_center = (isinstance(center, (tuple, list)) and len(center) == 2
                        and all(_float_ok(x) and 0.0 <= float(x) <= 1.0 for x in center))
        reason = str(source_event.get("reason", "")).lower().strip()
        zoom_verified = (transform in {"push", "punch_in"}
                         and bool(source_event.get("face_cue_verified"))
                         and reason in FACE_ZOOM_REASONS and valid_center)
        if not zoom_verified:
            dropped_unverified += 1
            continue
        if start - last_zoom < gap:
            dropped_spacing += 1
            continue
        source_event["motion_continuity_validated"] = True
        source_event["motion_policy"] = "semantic_face_cue"
        accepted.append(source_event)
        last_zoom = start
    report = {"input_events": len(input_events),
              "accepted_events": len(accepted), "dropped_unverified_zoom_events": dropped_unverified,
              "dropped_zoom_spacing_events": dropped_spacing, "dropped_invalid_zoom_events": dropped_invalid_time,
              "minimum_zoom_gap_seconds": gap}
    return accepted, report


def _float_ok(value: Any) -> bool:
    try:
        import math
        return math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False




def build_longform_sfx_events(directive: dict, context: dict, part_items: list[dict],
                               part_durations: list[float], join_specs: list[dict] | None,
                               pattern_events: Iterable[dict], config: dict) -> list[dict]:
    """Map director SFX cues to rendered word times and add rare pattern-interrupt hits.

    Every cue is word-aligned, protected from the opening hook, spaced conservatively, and
    capped. The actual mix remains delegated to shorts_effects.apply_sfx_mix, which ducks
    effects under the program audio and preserves the original on failure.
    """
    allowed = {"whoosh", "riser", "hit", "boom", "record_scratch", "pop", "ding", "shutter", "glitch", "swell"}
    words_by = {int(w["index"]): w for w in context.get("words", [])
                if isinstance(w, dict) and str(w.get("index", "")).isdigit()}
    seg_by = {str(seg.get("beat_id")): seg for seg in context.get("segments", []) if isinstance(seg, dict)}
    starts = _starts(part_items, part_durations, join_specs,
                     float(config.get("longform_audio_crossfade_seconds", 0.04)))
    matches = _match_context(context, part_items, starts)
    timeline_words: list[tuple[float, int, dict]] = []
    output_duration = max(0.0, sum(max(0.0, float(x)) for x in part_durations))
    for bid, seg in seg_by.items():
        match = matches.get(bid)
        if not match:
            continue
        _part_i, _item, out_start = match
        try:
            start_i = int(seg.get("word_start_index", -1)); end_i = int(seg.get("word_end_index", -1))
            src_start = float(seg.get("source_start", 0))
        except (TypeError, ValueError):
            continue
        for index in range(start_i, end_i + 1):
            word = words_by.get(index)
            if not word:
                continue
            try:
                when = out_start + float(word.get("start", src_start)) - src_start
            except (TypeError, ValueError):
                continue
            if 0 <= when < output_duration:
                timeline_words.append((when, index, word))
    timeline_words.sort(key=lambda row: row[0])
    if not timeline_words:
        return []

    guard = max(0.0, float(config.get("edit_hook_protect_seconds_long", 2.5)))
    candidates: list[dict] = []
    for beat in directive.get("beats", []) if isinstance(directive, dict) else []:
        bid = str(beat.get("beat_id", "")); seg = seg_by.get(bid); match = matches.get(bid)
        if not seg or not match:
            continue
        _part_i, _item, out_start = match
        src_start = float(seg.get("source_start", 0))
        for cue in beat.get("sfx", []) if isinstance(beat.get("sfx"), list) else []:
            typ = str(cue.get("type", "")).lower().strip()
            try:
                index = int(cue.get("at_word"))
                word = words_by[index]
                when = out_start + float(word.get("start", src_start)) - src_start
            except (TypeError, ValueError, KeyError):
                continue
            if typ not in allowed or when < guard or when >= output_duration - 0.1:
                continue
            candidates.append({"type": typ, "time": round(when, 3),
                               "reason": str(cue.get("reason", "director emphasis"))[:100]})

    # Add restrained audio punctuation to every other deterministic visual interrupt.
    # Find the nearest real word boundary; never invent transcript text or fire mid-silence.
    for i, visual in enumerate(pattern_events or []):
        if i % 2 == 0:
            continue
        try:
            target = float(visual.get("start", -1))
        except (TypeError, ValueError):
            continue
        nearest = min(timeline_words, key=lambda row: abs(row[0] - target))
        if abs(nearest[0] - target) > 1.0:
            continue
        when = nearest[0]
        if when >= guard and when < output_duration - 0.1:
            candidates.append({"type": "hit", "time": round(when, 3), "reason": "restrained long-form pattern interrupt"})

    min_gap = max(6.0, min(15.0, float(config.get("longform_sfx_min_gap_seconds", 8.0))))
    max_events = max(0, min(30, int(config.get("longform_sfx_max_per_video", 18))))
    out: list[dict] = []
    last_time = -1e9
    last_type = ""
    for cue in sorted(candidates, key=lambda row: float(row["time"])):
        t = float(cue["time"])
        if t - last_time < min_gap:
            continue
        if cue["type"] == last_type:
            continue
        out.append(cue)
        last_time, last_type = t, cue["type"]
        if len(out) >= max_events:
            break
    return out


def build_longform_events(directive: dict, context: dict, part_items: list[dict], part_durations: list[float],
                          join_specs: list[dict] | None, base_events: list[dict], *, root: str | Path,
                          run_name: str, config: dict, style: dict, fx_library_module,
                          edit_compiler_module, assembled_video: str | Path | None = None,
                          editorial_vision_module=None) -> tuple[list[dict], dict]:
    """Combine approved director events with chapter titles and deterministic interrupts."""
    if not pacing_enabled(config, "long"):
        return [], {"status": "disabled", "applied_candidates": 0}
    existing = list(base_events or [])
    report = {"status": "planned", "director_effects": 0, "chapter_cards": 0, "pattern_interrupts": 0,
              "cadence_seconds": max(15.0, min(25.0, float(config.get("longform_pattern_interval_seconds", 20.0))))}
    events = []
    if bool(config.get("longform_director_effects_enabled", True)):
        events.extend(build_director_effect_events(directive, context, part_items, part_durations, join_specs,
            root=root, config=config, style=style, fx_library_module=fx_library_module,
            edit_compiler_module=edit_compiler_module, assembled_video=assembled_video,
            editorial_vision_module=editorial_vision_module))
        report["director_effects"] = len(events)
    events.extend(chapter_title_events(part_items, part_durations, join_specs, root=root, config=config,
        style=style, fx_library_module=fx_library_module, existing_events=existing + events))
    report["chapter_cards"] = sum(1 for ev in events if ev.get("chapter_boundary"))
    occupied = [float(e.get("start", 0)) for e in existing + events if _float_ok(e.get("start", 0))]
    total_duration = max(0.0, sum(float(x) for x in part_durations))
    # Add chapter breathing pauses and subtract ordinary crossfades as a conservative approximation.
    for spec in join_specs or []:
        if spec.get("mode") == "chapter_breath": total_duration += float(spec.get("pause_seconds", 0))
        else: total_duration -= float(spec.get("lead_seconds", spec.get("crossfade_seconds", 0)))
    pattern = []
    if bool(config.get("longform_random_pattern_interrupts_enabled", False)):
        pattern = plan_pattern_interrupts(total_duration,
            interval_seconds=float(config.get("longform_pattern_interval_seconds", 20.0)),
            start_seconds=float(config.get("longform_pattern_start_seconds", 20.0)),
            occupied_times=occupied, hook_guard_seconds=float(config.get("edit_hook_protect_seconds_long", 2.5)))
        events.extend(pattern)
        report["pattern_interrupts"] = len(pattern)
    # Phase 3 motion policy is explicitly opt-in so flag-off preserves legacy behaviour.
    # When enabled, timer-only zooms without semantic/face evidence are dropped and nearby
    # zooms are spaced to avoid repetitive in/out oscillation.
    if bool(config.get("phase3_motion_continuity_enabled", False)):
        events, motion_report = enforce_motion_continuity(
            events, duration=total_duration,
            minimum_zoom_gap_seconds=float(config.get("phase3_min_zoom_event_gap_seconds", 11.0)))
        report["motion_continuity"] = motion_report
        # Do not add SFX for a pattern interrupt whose visual event was rejected by the motion gate.
        pattern = [ev for ev in pattern if any(
            str(kept.get("label", "")) == str(ev.get("label", ""))
            and abs(float(kept.get("start", -999)) - float(ev.get("start", 0))) < 1e-4
            for kept in events)]
        report["pattern_interrupts"] = len(pattern)
    else:
        report["motion_continuity"] = {"status": "disabled", "reason": "phase3_motion_continuity_enabled=false"}
    # A long-form effect may be suggested only once every 12 seconds after combining
    # model-authored events, auto cards, and permitted semantic zoom events.
    ordered = []
    last_time = -1e9
    hard_cap = max(1, min(120, int(config.get("longform_effects_max_per_video", 36))))
    for ev in sorted(events, key=lambda e: (float(e.get("start", 0)), 0 if e.get("chapter_boundary") else 1)):
        t = float(ev.get("start", 0))
        is_chapter = bool(ev.get("chapter_boundary"))
        if not is_chapter and t - last_time < 11.0:
            continue
        ordered.append(ev)
        last_time = t
        if len(ordered) >= hard_cap:
            break
    report["returned_events"] = len(ordered)
    report["dropped_by_budget"] = max(0, len(events) - len(ordered))
    report["sfx_events"] = (build_longform_sfx_events(directive, context, part_items, part_durations,
        join_specs, pattern, config) if bool(config.get("longform_sfx_enabled", True)) else [])
    report["planned_sfx"] = len(report["sfx_events"])
    report["status"] = "planned" if ordered else "no_safe_events"
    return ordered, report


def render_preview(output_dir: str | Path, *, ffmpeg: str = "ffmpeg", ffprobe: str = "ffprobe",
                   fx_library_module=None, edit_compiler_module=None, style: dict | None = None,
                   log_fn=None) -> dict:
    """Render a deterministic synthetic long-form sample showing chapter, quote, timeline and pacing.

    Uses no real person, web footage, Gemini, Azure, or YouTube. Intended for local QA only.
    """
    import json
    import subprocess
    from PIL import Image, ImageDraw
    if fx_library_module is None or edit_compiler_module is None:
        raise RuntimeError("FX library and overlay compiler are required for the pacing preview")
    outdir = Path(output_dir); outdir.mkdir(parents=True, exist_ok=True)
    base = outdir / "longform_pacing_base.mp4"
    video = outdir / "longform_pacing_preview.mp4"
    spec = outdir / "longform_pacing_contact_sheet.png"
    duration = 30.0
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
           f"testsrc2=size=1280x720:rate=25:duration={duration:.1f}", "-f", "lavfi", "-i",
           f"sine=frequency=330:sample_rate=48000:duration={duration:.1f}", "-shortest", "-c:v", "libx264",
           "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", str(base)]
    built = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if built.returncode or not base.is_file():
        raise RuntimeError("could not create synthetic long-form preview base: " + (built.stderr or "")[-500:])
    assets = {
        "chapter": outdir / "longform_sample_chapter.png",
        "timeline": outdir / "longform_sample_timeline.png",
        "quote": outdir / "longform_sample_quote.png",
        "lower_third": outdir / "longform_sample_lower_third.png",
    }
    fx_library_module.render_chapter_tag(assets["chapter"], text="THE TIMELINE", width=960, height=170, style=style)
    fx_library_module.render_timeline_card(assets["timeline"], text="2022: FIRST REPORT | 2023: PUBLIC RESPONSE | 2024: REVIEW", width=1200, height=260, style=style)
    fx_library_module.render_quote_card(assets["quote"], text="The exact words from a source transcript", source="SYNTHETIC SOURCE · QA SAMPLE", width=1100, height=250, style=style)
    fx_library_module.render_lower_third(assets["lower_third"], label="SPEAKER NAME", role="SOURCE · DATE", width=1000, height=200, style=style)
    events = [
        {"png": str(assets["chapter"]), "start": 3.0, "end": 5.8, "label": "chapter title preview", "hook_guard_seconds": 0},
        {"png": str(assets["timeline"]), "start": 9.0, "end": 12.0, "label": "timeline graphic preview", "hook_guard_seconds": 0},
        {"png": str(assets["quote"]), "start": 15.0, "end": 17.8, "label": "quote card preview", "hook_guard_seconds": 0},
        {"png": str(assets["lower_third"]), "start": 22.0, "end": 24.6, "label": "lower third preview", "hook_guard_seconds": 0},
        {"transform": "push", "start": 20.0, "end": 21.8, "intensity": 1, "label": "pattern interrupt preview", "hook_guard_seconds": 0},
        {"transform": "punch_in", "start": 26.0, "end": 27.8, "intensity": 1, "label": "alternate pattern interrupt preview", "hook_guard_seconds": 0},
    ]
    import shutil
    shutil.copy2(base, video)
    overlay_report = edit_compiler_module.overlay_events(video, events, ffmpeg=ffmpeg, ffprobe=ffprobe,
        kind="long", crf=20, preset="ultrafast", log_fn=log_fn, allow_unverified_placement=True)
    sheet = Image.new("RGB", (1260, 960), (25, 28, 34)); draw = ImageDraw.Draw(sheet)
    labels = [("chapter", "ANIMATED CHAPTER TITLE"), ("timeline", "FACTUAL TIMELINE STRIP"),
              ("quote", "SOURCE-TAGGED QUOTE CARD"), ("lower_third", "SPEAKER LOWER THIRD")]
    for i, (key, label) in enumerate(labels):
        with Image.open(assets[key]) as img:
            img = img.convert("RGBA"); img.thumbnail((570, 300))
            x = 35 + (i % 2) * 615; y = 30 + (i // 2) * 455
            sheet.paste(img, (x, y), img)
            draw.text((x, y + 320), label, fill=(255, 255, 255))
    sheet.save(spec)
    probe = subprocess.run([ffprobe, "-v", "error", "-show_entries", "stream=codec_type:format=duration", "-of", "json", str(video)],
                           capture_output=True, text=True, timeout=20)
    if probe.returncode:
        raise RuntimeError("long-form preview output failed ffprobe")
    info = json.loads(probe.stdout); streams = info.get("streams", [])
    if not any(x.get("codec_type") == "video" for x in streams) or not any(x.get("codec_type") == "audio" for x in streams):
        raise RuntimeError("long-form preview output lost an audio/video stream")
    actual = float((info.get("format") or {}).get("duration") or 0)
    if abs(actual-duration) > 0.5:
        raise RuntimeError(f"long-form preview duration mismatch: {actual:.3f}s")
    return {"status": overlay_report.get("status", "pass"), "video": str(video), "contact_sheet": str(spec),
            "duration_seconds": round(actual, 3), "events": overlay_report.get("events", []),
            "applied": overlay_report.get("applied", 0), "skipped": overlay_report.get("skipped", 0),
            "details": overlay_report.get("details", []),
            "face_detection_available": overlay_report.get("face_detection_available"),
            "face_detection_reason": overlay_report.get("face_detection_reason"),
            "geometric_only_events": overlay_report.get("geometric_only_events", 0),
            "placement_mode": overlay_report.get("placement_mode"),
            "audio_video_streams_verified": True}
