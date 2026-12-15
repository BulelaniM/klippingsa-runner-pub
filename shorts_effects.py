"""Deterministic Shorts visual-effect planning and speech-ducked SFX mixing.

This module is Shorts-only. It does not rewrite narration, reorder EDL parts, or
modify long-form output. FFmpeg failures are handled as no-op fallbacks.
"""
from __future__ import annotations

import json
import math
import re
import subprocess
from pathlib import Path
from typing import Any

TRANSFORMS = {"punch_in", "push", "freeze_zoom", "shake", "flash", "speed_ramp"}
GRAPHICS = {"whip", "highlight_box", "kinetic_text", "stat_pop", "date_stamp", "quote_card", "emoji_pop"}
ALL_EFFECTS = TRANSFORMS | GRAPHICS
SFX_TYPES = {"whoosh", "riser", "hit", "boom", "record_scratch", "pop", "ding", "shutter", "glitch", "swell", "tick"}


def _run(cmd, timeout=60):
    return subprocess.run([str(x) for x in cmd], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


def _clip_number(value, low, high, default):
    try: return max(low, min(high, float(value)))
    except (TypeError, ValueError, OverflowError): return default


def shorts_effects_enabled(edit_level: str, config: dict | None = None) -> bool:
    """Respect an explicit edit_level=off before deterministic fallback effects are added."""
    config = config or {}
    if str(edit_level or "").strip().lower() == "off":
        return False
    return bool(config.get("edit_effects_enabled", False) or config.get("edit_sfx_enabled", False))


def _word_text(words_by: dict[int, dict], start_idx: int, end_idx: int, max_words: int = 7) -> str:
    bits = []
    for idx in range(start_idx, min(end_idx, start_idx + max_words - 1) + 1):
        row = words_by.get(idx)
        if row and str(row.get("text", "")).strip(): bits.append(str(row["text"]).strip())
    return " ".join(bits).strip()


def _mapping(context: dict, part_items: list[dict], part_durations: list[float], join_specs: list[dict] | None,
             edit_compiler_module) -> tuple[dict, dict, dict]:
    words = {int(w["index"]): w for w in context.get("words", []) if isinstance(w, dict) and str(w.get("index", "")).isdigit()}
    segments = {str(s.get("beat_id")): s for s in context.get("segments", []) if isinstance(s, dict)}
    starts = edit_compiler_module.map_clip_output_starts(part_items, part_durations, join_specs,
        float(0.05 if join_specs else 0.0))
    matches = {}
    used = set()
    for bid, seg in segments.items():
        for i, item in enumerate(part_items):
            if i in used or item.get("k") != "clip": continue
            try:
                same = (str(item.get("vid")) == str(seg.get("vid"))
                        and abs(float(item.get("s", 0))-float(seg.get("source_start", 0))) < 0.08
                        and abs(float(item.get("e", 0))-float(seg.get("source_end", 0))) < 0.08)
            except (TypeError, ValueError): same = False
            if same:
                matches[bid] = (i, item, float(starts[i] if i < len(starts) else 0.0))
                used.add(i)
                break
    return words, segments, matches


_SHORTFORM_GENERIC_MOTION_REASONS = frozenset(('auto', 'automatic', 'automatic_fallback_hook', 'automatic_visual_rhythm', 'director', 'editorial cue', 'emphasis', 'general emphasis', 'pattern interrupt', 'pattern_interrupt', 'unspecified'))

def _shortform_motion_has_story_warrant(typ: str, at_word: int, beat_lo: int, beat_hi: int, reason: object) -> bool:
    """Require beat-local timing and explicit non-generic rationale for push/punch-in."""
    if typ not in {"push", "punch_in"}:
        return True
    if isinstance(at_word, bool) or not isinstance(at_word, int):
        return False
    if isinstance(beat_lo, bool) or not isinstance(beat_lo, int) or isinstance(beat_hi, bool) or not isinstance(beat_hi, int):
        return False
    if not (beat_lo <= at_word <= beat_hi):
        return False
    clean_reason = str(reason or "").strip().lower()
    if not clean_reason or clean_reason in _SHORTFORM_GENERIC_MOTION_REASONS:
        return False
    return True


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
    hook_guard = origin.get("hook_guard_seconds")
    if isinstance(hook_guard, bool) or not isinstance(hook_guard, (int, float)):
        return None
    if not math.isfinite(float(hook_guard)) or start < float(hook_guard) - 1e-9:
        return None
    if isinstance(intensity, bool) or not isinstance(intensity, int) or intensity not in (1, 2, 3):
        return None
    if not isinstance(origin, dict) or not origin:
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


def _build_events(directive: dict, context: dict, part_items: list[dict], part_durations: list[float],
                  join_specs: list[dict] | None, *, root: str | Path, run_name: str,
                  config: dict, style: dict, fx_library_module, edit_compiler_module) -> tuple[list[dict], list[dict], dict]:
    root = Path(root)
    words, segments, matches = _mapping(context, part_items, part_durations, join_specs, edit_compiler_module)
    cache = root / "work" / "edit_assets" / "shorts_effects"
    cache.mkdir(parents=True, exist_ok=True)
    visual: list[dict] = []
    sfx: list[dict] = []
    effects_seen: list[dict] = []
    actual_duration = max(0.0, sum(float(x) for x in part_durations))
    if join_specs and hasattr(edit_compiler_module, "map_clip_output_starts"):
        try:
            # Join-aware duration is most reliable when supplied by the compiler helper.
            from transition_planner import expected_timeline_duration
            actual_duration = expected_timeline_duration(part_durations, join_specs)
        except Exception: pass

    def map_word(bid: str, word_idx: int):
        seg = segments.get(bid); match = matches.get(bid); word = words.get(word_idx)
        if not seg or not match or not word: return None
        try: local = float(word.get("start", 0)) - float(seg.get("source_start", 0))
        except (TypeError, ValueError): return None
        _pi, _item, out_start = match
        return max(0.0, out_start + local)

    # Compile the model's validated effect and sound requests into deterministic timeline events.
    for beat in directive.get("beats", []) if isinstance(directive.get("beats"), list) else []:
        if not isinstance(beat, dict): continue
        bid = str(beat.get("beat_id", "")); seg = segments.get(bid); match = matches.get(bid)
        if not seg or not match: continue
        lo = int(beat.get("start_word", seg.get("word_start_index", 0)) or 0)
        hi = int(beat.get("end_word", seg.get("word_end_index", lo)) or lo)
        for fx in (beat.get("effects", []) if config.get("edit_effects_enabled", False) else []) if isinstance(beat.get("effects", []), list) else []:
            if not isinstance(fx, dict): continue
            typ = str(fx.get("type", "")).lower().strip()
            if typ not in ALL_EFFECTS: continue
            try: at = int(fx.get("at_word"))
            except (TypeError, ValueError): continue
            story_warranted = _shortform_motion_has_story_warrant(typ, at, lo, hi, fx.get("reason"))
            if not story_warranted:
                continue
            start = map_word(bid, at)
            if start is None or start >= actual_duration: continue
            intensity = max(1, min(3, int(fx.get("intensity", 1) or 1)))
            duration = _clip_number(fx.get("duration"), 0.15, 1.2, 0.55)
            # Text is transcribed word data, never a model-invented statistic/date.
            nearby = _word_text(words, at, min(hi, at + 6), 7)
            if typ == "stat_pop":
                nums = re.findall(r"(?:\$|R)?\d[\d,.]*(?:%|k|m|b)?", nearby, flags=re.I)
                if not nums: continue
                nearby = " ".join(nums[:2])
            elif typ == "date_stamp":
                date = str(seg.get("source_date", "")).strip()
                if not date:
                    date = next((str(words[i].get("text", "")) for i in range(max(lo, at-3), min(hi, at+4)+1)
                                 if re.fullmatch(r"(?:19|20)\d{2}|\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?", str(words.get(i, {}).get("text", "")))), "")
                if not date: continue
                nearby = date
            elif typ == "quote_card":
                nearby = _word_text(words, max(lo, at-2), min(hi, at+4), 7)
                if not nearby: continue
            elif typ == "emoji_pop":
                nearby = " ".join(nearby.split()[:2])
            elif typ == "kinetic_text":
                emphasis = [int(x) for x in beat.get("emphasis_words", []) if str(x).isdigit() and int(x) in words]
                if at in emphasis:
                    nearby = _word_text(words, at, min(hi, at+2), 3) or nearby
                nearby = " ".join(nearby.split()[:4])
            elif typ == "highlight_box":
                nearby = " ".join(nearby.split()[:4])
            if typ in TRANSFORMS:
                dur_cap = {"flash": 0.12, "shake": 0.32, "freeze_zoom": 0.70, "speed_ramp": 1.2,
                           "punch_in": 0.62, "push": 0.90}.get(typ, 0.8)
                event = {"transform": typ, "start": start, "end": min(actual_duration, start + min(duration, dur_cap)),
                         "duration": min(duration, dur_cap), "intensity": intensity,
                         "reason": str(fx.get("reason", "emphasis")), "label": typ, "allow_hook": False,
                         "hook_guard_seconds": float(config.get("edit_hook_protect_seconds_short", 1.5))}
            else:
                token = __import__("hashlib").sha256((typ + "|" + nearby + "|" + str(style)).encode()).hexdigest()[:18]
                png = cache / f"{typ}_{token}.png"
                if not png.is_file():
                    fx_library_module.render_short_effect_overlay(png, effect_type=typ, text=nearby,
                        reason=str(fx.get("reason", "emphasis")), intensity=intensity,
                        width=500, height=220, style=style)
                duration = min(2.2, max(0.35, duration))
                event = {"png": str(png), "start": start, "end": min(actual_duration, start+duration),
                         "label": f"{typ}: {nearby}".strip(), "effect_type": typ,
                         "reason": str(fx.get("reason", "emphasis")), "allow_hook": typ == "kinetic_text",
                         "hook_guard_seconds": float(config.get("edit_hook_protect_seconds_short", 1.5))}
            if event["end"] > event["start"]:
                if event.get("transform") in {"push", "punch_in"}:
                    _candidate_seed = "|".join((str(run_name), str(bid), str(at), str(typ), str(len(visual)), format(float(event["start"]), ".6f")))
                    _candidate_id = "short-" + __import__("hashlib").sha256(_candidate_seed.encode("utf-8")).hexdigest()[:24]
                    _candidate = _plan_v3_build_camera_candidate(
                        event_id=_candidate_id, transform=str(event["transform"]),
                        start_s=event["start"], end_s=event["end"], reason=event.get("reason"),
                        intensity=event.get("intensity"), motion_warranted=story_warranted,
                        origin={"producer": "shorts_effects._build_events", "run_name": str(run_name), "beat_id": bid, "at_word": at,
                                "warrant_basis": "beat_local_word_and_explicit_non_generic_reason",
                                "time_basis": "map_word_output_segment_start_plus_word_local_offset",
                                "hook_guard_seconds": event.get("hook_guard_seconds", 1.5)},
                    )
                    if _candidate is not None:
                        event["plan_v3_candidate"] = _candidate
                visual.append(event); effects_seen.append({"type": typ, "start": start, "reason": event.get("reason", "emphasis")})

        for row in (beat.get("sfx", []) if config.get("edit_sfx_enabled", False) else []) if isinstance(beat.get("sfx", []), list) else []:
            if not isinstance(row, dict): continue
            typ = str(row.get("type", "")).lower().strip()
            if typ not in SFX_TYPES: continue
            try: at = int(row.get("at_word"))
            except (TypeError, ValueError): continue
            t = map_word(bid, at)
            if t is not None and t < actual_duration:
                sfx.append({"type": typ, "time": max(0.0, t-0.06), "at_word": at, "reason": "director"})

    # Deterministic hook: if the Director omitted one, use exact opening words plus a quiet hit.
    matched_words = []
    for bid, seg in segments.items():
        if bid not in matches: continue
        for idx in range(int(seg.get("word_start_index", 0) or 0), int(seg.get("word_end_index", -1) or -1)+1):
            t = map_word(bid, idx)
            if t is not None and idx in words: matched_words.append((t, idx, bid))
    matched_words.sort()
    opening_hook_text = ""
    if matched_words:
        _first_t, first_idx, first_bid = matched_words[0]
        opening_hook_text = _word_text(words, first_idx,
            min(int(segments[first_bid].get("word_end_index", first_idx)), first_idx+3), 4)
    if config.get("edit_effects_enabled", False) and matched_words and not any(str(e.get("effect_type", "")) == "kinetic_text" and float(e.get("start", 99)) < 1.5 for e in visual):
        hook_time, hook_idx, hook_bid = matched_words[0]
        hook_text = opening_hook_text or _word_text(words, hook_idx, min(int(segments[hook_bid].get("word_end_index", hook_idx)), hook_idx+3), 4)
        token = __import__("hashlib").sha256(("hook|" + hook_text + "|" + str(style)).encode()).hexdigest()[:18]
        png = cache / f"kinetic_text_hook_{token}.png"
        if not png.is_file():
            fx_library_module.render_short_effect_overlay(png, effect_type="kinetic_text", text=hook_text,
                reason="emphasis", intensity=2, width=540, height=240, style=style)
        visual.append({"png": str(png), "start": max(0.02, hook_time), "end": min(actual_duration, max(0.02, hook_time)+0.65),
                       "label": "short hook kinetic text", "effect_type": "kinetic_text", "allow_hook": True,
                       "hook_guard_seconds": float(config.get("edit_hook_protect_seconds_short", 1.5))})
        effects_seen.append({"type": "kinetic_text", "start": hook_time, "reason": "automatic_hook"})
    if config.get("edit_sfx_enabled", False) and matched_words and not any(x["time"] < 1.5 for x in sfx):
        hook_time = matched_words[0][0]
        sfx.append({"type": "hit", "time": max(0.0, hook_time-0.06), "at_word": matched_words[0][1], "reason": "automatic_hook"})

    # If Gemini/director output is unavailable, retain a modest deterministic opening
    # motion and impact cue. This is non-factual (no invented hook text) and keeps the
    # visual path useful without a validated directive.
    if not matched_words and actual_duration > 1.5:
        # Story-driven motion guard: no automatic visual movement without a transcript-linked beat.
        # Keep the established SFX fallback below; it does not change camera framing.
        if config.get("edit_sfx_enabled", False) and not any(float(e.get("time", 99)) < 1.5 for e in sfx):
            sfx.append({"type": "hit", "time": 0.12, "reason": "automatic_fallback_hook"})

    # Leave a 300 ms SFX-free lead-in before any explicitly marked reveal. We never
    # mute or truncate narration to manufacture silence; dialogue remains intelligible.
    reveal_times = [float(e.get("start", 0)) for e in visual if str(e.get("reason", "")).lower() == "reveal"]
    if reveal_times:
        sfx = [row for row in sfx if not any((reveal - 0.30) <= float(row.get("time", 0)) < reveal
                                             for reveal in reveal_times)]

    # Plan V3 creative policy: do not inject timer-only push/punch motion fillers.
    # Stable framing is preferred unless an effect request is tied to a story beat.

    # Loop-friendly close: echo the exact opening words near the end, without inventing text.
    # Skip if the last effect is already kinetic text, the transcript is unavailable, or spacing is tight.
    if (config.get("edit_effects_enabled", False) and config.get("short_loop_friendly_ending", True)
            and opening_hook_text and actual_duration >= 5.0):
        ordered_visual = sorted(visual, key=lambda e: float(e.get("start", 0)))
        last_event = ordered_visual[-1] if ordered_visual else None
        last_type = str((last_event or {}).get("transform") or (last_event or {}).get("effect_type") or "").lower()
        last_start = float((last_event or {}).get("start", -1e9))
        target_start = max(actual_duration - 0.72, last_start + 1.5)
        if last_type != "kinetic_text" and target_start <= actual_duration - 0.35:
            token = __import__("hashlib").sha256(("loop-hook|" + opening_hook_text + "|" + str(style)).encode()).hexdigest()[:18]
            png = cache / f"kinetic_text_loop_{token}.png"
            if not png.is_file():
                fx_library_module.render_short_effect_overlay(png, effect_type="kinetic_text", text=opening_hook_text,
                    reason="emphasis", intensity=1, width=540, height=240, style=style)
            visual.append({"png": str(png), "start": target_start, "end": actual_duration,
                           "label": "loop-friendly hook echo", "effect_type": "kinetic_text",
                           "reason": "emphasis", "allow_hook": True,
                           "hook_guard_seconds": float(config.get("edit_hook_protect_seconds_short", 1.5))})
            effects_seen.append({"type": "kinetic_text", "start": target_start, "reason": "loop_hook_echo"})

    visual = enforce_effect_budgets(visual, actual_duration)
    # SFX is always kept quieter than narration and requires at least 2.5 seconds between hits.
    sfx = enforce_sfx_spacing(sfx, actual_duration, min_gap=2.5, max_events=30)
    return visual, sfx, {"duration": round(actual_duration, 3), "planned_effects": len(visual),
                         "planned_sfx": len(sfx), "types": [str(e.get("transform") or e.get("effect_type") or "") for e in visual],
                         "hook_text_added": any(e.get("label") == "short hook kinetic text" for e in visual)}


def enforce_effect_budgets(events: list[dict], duration: float) -> list[dict]:
    accepted = []; last_t = -1e9; last_type = ""; last_white_flash = -1e9
    max_count = max(0, int(math.floor(max(0.0, duration)/1.5)) + 1)
    for event in sorted(events, key=lambda e: float(e.get("start", 0))):
        try: start = float(event.get("start", 0)); end = float(event.get("end", start))
        except (TypeError, ValueError): continue
        typ = str(event.get("transform") or event.get("effect_type") or "").lower()
        if typ not in ALL_EFFECTS or start < 0 or start >= duration or end <= start: continue
        if start-last_t < 1.5 or typ == last_type: continue
        if typ == "flash" and start-last_white_flash < 5.0: continue
        accepted.append(event); last_t = start; last_type = typ
        if typ == "flash": last_white_flash = start
        if len(accepted) >= max_count: break
    return accepted


def enforce_sfx_spacing(events: list[dict], duration: float, *, min_gap: float = 2.5, max_events: int = 30) -> list[dict]:
    accepted = []; last = -1e9
    for event in sorted(events, key=lambda e: float(e.get("time", 0))):
        typ = str(event.get("type", "")).lower().strip()
        try: t = float(event.get("time", 0))
        except (TypeError, ValueError): continue
        if typ not in SFX_TYPES or t < 0 or t >= duration or t-last < min_gap: continue
        accepted.append({**event, "time": round(t, 3)}); last = t
        if len(accepted) >= max_events: break
    return accepted


def build_short_effect_events(directive: dict, context: dict, part_items: list[dict], part_durations: list[float],
                              join_specs: list[dict] | None, *, root: str | Path, run_name: str,
                              config: dict, style: dict, fx_library_module, edit_compiler_module) -> tuple[list[dict], list[dict], dict]:
    """Public wrapper; failures are caught by the caller so a broken effect never blocks a render."""
    return _build_events(directive, context, part_items, part_durations, join_specs, root=root, run_name=run_name,
                         config=config, style=style, fx_library_module=fx_library_module,
                         edit_compiler_module=edit_compiler_module)


def _local_sfx_file(root: Path, typ: str, local_dir: str = "assets/sfx") -> Path | None:
    folder = root / local_dir
    for ext in (".wav", ".mp3", ".ogg", ".m4a", ".flac"):
        p = folder / f"{typ}{ext}"
        if p.is_file() and p.stat().st_size > 1024: return p
    return None




def _measure_integrated_lufs(path: str | Path, *, ffmpeg: str = "ffmpeg", is_video: bool = False) -> float | None:
    """Return an EBU R128 integrated LUFS reading; measurement failures are non-fatal."""
    cmd = [ffmpeg, "-hide_banner", "-nostats", "-i", str(path)]
    if is_video:
        cmd += ["-map", "0:a:0", "-vn"]
    cmd += ["-af", "ebur128=peak=true", "-f", "null", "-"]
    try:
        r = _run(cmd, 900)
    except Exception:
        return None
    values = re.findall(r"\bI:\s*(-?\d+(?:\.\d+)?)\s*LUFS", r.stderr or "")
    return float(values[-1]) if r.returncode == 0 and values else None


def _measure_loudness_balance(source: Path, prepared: list[dict], cache: Path, *, ffmpeg: str = "ffmpeg") -> dict[str, Any]:
    """Compare the pre-SFX program LUFS with a representative SFX bank at its 0.62 mix gain.

    This is a diagnostic balance reference, not an attempt to unmix speech and effects after
    sidechain compression. Any metering failure is reported as unavailable and never blocks render.
    """
    reference = None
    try:
        program_lufs = _measure_integrated_lufs(source, ffmpeg=ffmpeg, is_video=True)
        unique = []
        seen = set()
        for row in prepared:
            value = Path(row["path"])
            key = str(value.resolve())
            if key not in seen:
                seen.add(key); unique.append(value)
        if not unique:
            return {"available": False, "reason": "no prepared SFX audio"}
        signature = "|".join(f"{p.name}:{p.stat().st_size}:{p.stat().st_mtime_ns}" for p in unique)
        import hashlib
        digest = hashlib.sha256(signature.encode("utf-8")).hexdigest()[:16]
        reference = cache / f"sfx_loudness_reference_{digest}.wav"
        if not reference.is_file():
            cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
            for asset in unique:
                cmd += ["-i", str(asset)]
            filters = []
            labels = []
            for i in range(len(unique)):
                label = f"sfxmeter{i}"
                filters.append(f"[{i}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,volume=0.62,asetpts=PTS-STARTPTS[{label}]")
                labels.append(f"[{label}]")
            if len(labels) == 1:
                filters.append(f"{labels[0]}anull[out]")
            else:
                filters.append("".join(labels) + f"concat=n={len(labels)}:v=0:a=1[out]")
            cmd += ["-filter_complex", ";".join(filters), "-map", "[out]", "-c:a", "pcm_s16le", str(reference)]
            made = _run(cmd, 180)
            if made.returncode or not reference.is_file() or reference.stat().st_size < 1024:
                reference.unlink(missing_ok=True)
                return {"available": False, "reason": "could not render SFX reference bus"}
        sfx_lufs = _measure_integrated_lufs(reference, ffmpeg=ffmpeg, is_video=False)
        if program_lufs is None or sfx_lufs is None:
            return {"available": False, "program_audio_lufs": program_lufs,
                    "sfx_reference_lufs_after_gain": sfx_lufs,
                    "reason": "EBU R128 measurement unavailable"}
        return {"available": True, "program_audio_lufs": round(program_lufs, 2),
                "sfx_reference_lufs_after_gain": round(sfx_lufs, 2),
                "sfx_minus_program_lufs": round(sfx_lufs-program_lufs, 2),
                "gain_applied_db": round(20 * math.log10(0.62), 2),
                "method": "EBU R128 program audio before mix vs concatenated SFX bank at 0.62 gain, before sidechain ducking"}
    except Exception as exc:
        return {"available": False, "reason": f"metering skipped: {type(exc).__name__}: {str(exc)[:160]}"}
    finally:
        # Keep the tiny cached reference WAV; it avoids re-rendering the same short SFX bank.
        pass


def apply_sfx_mix(video_path: str | Path, events: list[dict], *, root: str | Path,
                  cache_dir: str | Path, ffmpeg: str = "ffmpeg", ffprobe: str = "ffprobe",
                  config: dict | None = None, log_fn=None) -> dict[str, Any]:
    """Mix SFX below speech with sidechain compression; keep original if anything fails."""
    source = Path(video_path); config = config or {}
    if not source.is_file() or not events: return {"status": "skipped", "applied": 0, "reason": "no input or no SFX"}
    tmp = source.with_name(source.stem + ".sfxmix_tmp.mp4"); tmp.unlink(missing_ok=True)
    try:
        p = _run([ffprobe, "-v", "error", "-show_entries", "format=duration:stream=codec_type", "-of", "json", source], 20)
        if p.returncode: raise RuntimeError("ffprobe failed before SFX mix")
        pdata = json.loads(p.stdout); duration = float((pdata.get("format") or {}).get("duration") or 0)
        streams = pdata.get("streams", [])
        if not any(s.get("codec_type") == "audio" for s in streams):
            return {"status": "skipped", "applied": 0, "reason": "no speech/audio stream; original preserved"}
        import sfx_library
        cache = Path(cache_dir); cache.mkdir(parents=True, exist_ok=True)
        root = Path(root)
        prepared = []
        for row in enforce_sfx_spacing(events, duration, min_gap=2.5, max_events=int(config.get("short_sfx_max_per_video", 30))):
            typ = str(row["type"])
            at = max(0.0, min(duration-0.02, float(row["time"])))
            asset = _local_sfx_file(root, typ, str(config.get("edit_sfx_dir", "assets/sfx")))
            try:
                if asset is None: asset = sfx_library.generate_sfx(typ, cache, ffmpeg=ffmpeg)
                if asset.is_file() and asset.stat().st_size > 1024:
                    prepared.append({"type": typ, "time": at, "path": asset, "reason": row.get("reason", "director")})
            except Exception as exc:
                if log_fn: log_fn(f"SFX asset {typ} unavailable; dropping this sound safely:", str(exc)[:120])
        if not prepared: return {"status": "skipped", "applied": 0, "reason": "no SFX assets could be prepared"}
        loudness_balance = {"available": False, "reason": "metering disabled"}
        if bool(config.get("qa_sfx_loudness_enabled", False)):
            loudness_balance = _measure_loudness_balance(source, prepared, cache, ffmpeg=ffmpeg)
        cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(source)]
        for row in prepared: cmd += ["-i", str(row["path"])]
        graph = ["[0:a]asplit=2[speech][sidechain]"]
        fx_labels = []
        sfx_gain=max(0.0,min(1.0,float(config.get("sfx_mix_gain",0.62))))
        for i, row in enumerate(prepared, start=1):
            delay = int(max(0.0, float(row["time"])) * 1000)
            label = f"fx{i}"
            graph.append(f"[{i}:a]adelay={delay}|{delay},volume={sfx_gain:.3f}[{label}]")
            fx_labels.append(f"[{label}]")
        graph.append("".join(fx_labels) + f"amix=inputs={len(fx_labels)}:duration=longest:normalize=0,alimiter=limit=0.80[fxbus]")
        duck_ratio=max(1.0,min(20.0,float(config.get("sfx_duck_ratio",8.0))))
        graph.append(f"[fxbus][sidechain]sidechaincompress=threshold=0.025:ratio={duck_ratio:.2f}:attack=8:release=160:makeup=1[fxduck]")
        graph.append("[speech][fxduck]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.94[aout]")
        cmd += ["-filter_complex", ";".join(graph), "-map", "0:v:0", "-map", "[aout]", "-c:v", "copy",
                "-c:a", "aac", "-b:a", "192k", "-t", f"{duration:.3f}", "-movflags", "+faststart", str(tmp)]
        proc = _run(cmd, max(60, min(300, duration * 2.2)))
        if proc.returncode or not tmp.is_file() or tmp.stat().st_size < 1000:
            raise RuntimeError((proc.stderr or "SFX filter returned no output")[-600:])
        check = _run([ffprobe, "-v", "error", "-show_entries", "format=duration:stream=codec_type", "-of", "json", tmp], 20)
        if check.returncode: raise RuntimeError("SFX output failed ffprobe")
        out = json.loads(check.stdout); out_dur = float((out.get("format") or {}).get("duration") or 0)
        if not any(s.get("codec_type") == "video" for s in out.get("streams", [])) or not any(s.get("codec_type") == "audio" for s in out.get("streams", [])):
            raise RuntimeError("SFX output lost video/audio stream")
        if duration and abs(out_dur-duration) > max(0.35, duration*0.01): raise RuntimeError("SFX mix changed program duration")
        import os; os.replace(tmp, source)
        return {"status": "pass", "applied": len(prepared), "types": [x["type"] for x in prepared],
                "duration_seconds": round(out_dur, 3),
                "mix": "sidechain-ducked-under-speech" if duck_ratio>1 else "fixed-level-soft-effects",
                "sfx_gain": sfx_gain,"duck_ratio":duck_ratio,"audio_only_encode": True,
                "loudness_balance": loudness_balance}
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        if log_fn: log_fn("SFX mix failed safely; keeping the original audio track:", str(exc)[:200])
        return {"status": "fallback", "applied": 0, "reason": f"{type(exc).__name__}: {str(exc)[:240]}"}


def render_effect_preview(output_dir: str | Path, *, ffmpeg: str = "ffmpeg", ffprobe: str = "ffprobe",
                          fx_library_module=None, edit_compiler_module=None,
                          style: dict | None = None, log_fn=None) -> dict[str, Any]:
    """Offline 20-second synthetic demo: all 13 effect types, plus synthesized SFX.

    The numeric/date/quote labels are explicitly sample placeholders, not factual claims.
    """
    if fx_library_module is None or edit_compiler_module is None:
        raise RuntimeError("FX library and edit compiler are required for preview")
    from PIL import Image, ImageDraw
    import sfx_library
    root = Path(output_dir); root.mkdir(parents=True, exist_ok=True)
    base = root / "shorts_fx_preview_base.mp4"
    video = root / "shorts_fx_preview_20s.mp4"
    contact = root / "shorts_fx_contact_sheet.png"
    command = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
               "testsrc2=s=540x960:r=24:d=20", "-f", "lavfi", "-i",
               "sine=frequency=440:sample_rate=48000:duration=20", "-shortest", "-c:v", "libx264",
               "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", str(base)]
    proc = _run(command, 90)
    if proc.returncode or not base.is_file() or base.stat().st_size < 1000:
        raise RuntimeError("could not render synthetic Shorts base: " + (proc.stderr or "")[-300:])
    style = style or {}
    types = ["punch_in", "push", "freeze_zoom", "shake", "flash", "speed_ramp", "whip",
             "highlight_box", "kinetic_text", "stat_pop", "date_stamp", "quote_card", "emoji_pop"]
    times = [0.15 + i*1.5 for i in range(len(types))]
    sample_text = {"whip": "SWISH", "highlight_box": "LOOK HERE", "kinetic_text": "SAMPLE HOOK",
                   "stat_pop": "23% SAMPLE", "date_stamp": "SAMPLE DATE", "quote_card": "SAMPLE QUOTE",
                   "emoji_pop": "WOW"}
    events = []
    graphic_types = GRAPHICS
    for typ, start in zip(types, times):
        if typ in TRANSFORMS:
            events.append({"transform": typ, "start": start, "end": min(20.0, start+0.45),
                           "duration": 0.45, "intensity": 1, "reason": "emphasis",
                           "label": f"preview {typ}", "hook_guard_seconds": 0})
        else:
            png = root / f"preview_{typ}.png"
            fx_library_module.render_short_effect_overlay(png, effect_type=typ, text=sample_text.get(typ, typ.upper()),
                reason="emphasis", intensity=1, width=500, height=220, style=style)
            events.append({"png": str(png), "start": start, "end": min(20.0, start+0.95),
                           "label": f"preview {typ}", "effect_type": typ, "allow_hook": True,
                           "hook_guard_seconds": 0})
    result = edit_compiler_module.overlay_events(base, events, ffmpeg=ffmpeg, ffprobe=ffprobe,
        kind="short", crf=22, preset="ultrafast", log_fn=log_fn, allow_unverified_placement=True)
    if result.get("status") not in {"pass", "pass_with_drops"} or int(result.get("applied", 0)) < 1:
        raise RuntimeError("synthetic effect render failed: " + str(result.get("reason") or result.get("details") or result.get("status")))
    # Base was atomically replaced by overlay_events; now use it as preview output.
    import shutil
    shutil.copy2(base, video)
    sfx_events = [{"type": t, "time": at, "reason": "preview"} for t, at in
                  (("hit", 0.15), ("whoosh", 3.0), ("pop", 6.0), ("boom", 9.0), ("glitch", 12.0), ("ding", 15.0), ("swell", 18.0))]
    sfx_info = apply_sfx_mix(video, sfx_events, root=root.parent.parent, cache_dir=root / "sfx_cache",
                             ffmpeg=ffmpeg, ffprobe=ffprobe, config={"short_sfx_max_per_video": 10}, log_fn=log_fn)
    # Contact sheet is an index of every effect family; text labels are sample/demo only.
    from PIL import ImageFont
    sheet = Image.new("RGB", (1200, 1040), (16, 18, 23)); draw = ImageDraw.Draw(sheet)
    font = fx_library_module._font(24); small = fx_library_module._font(15)
    draw.text((35, 20), "SHORTS FX LIBRARY · SYNTHETIC PREVIEW", font=font, fill=(255,255,255))
    for i, typ in enumerate(types):
        col, row = i%4, i//4
        x, y = 28+col*292, 82+row*232
        draw.rounded_rectangle((x,y,x+268,y+196), radius=16, fill=(33,37,45), outline=(255,200,87), width=2)
        thumb = root / f"preview_{typ}.png"
        if typ not in graphic_types:
            fx_library_module.render_short_effect_overlay(thumb, effect_type="kinetic_text", text=typ.replace("_", " ").upper(),
                reason="emphasis", intensity=1, width=500, height=220, style=style)
        with Image.open(thumb) as image:
            image = image.convert("RGBA"); image.thumbnail((244,130), Image.Resampling.LANCZOS)
            sheet.paste(image, (x+12+(244-image.width)//2, y+12), image)
        draw.text((x+12,y+154), typ.replace("_", " ").upper(), font=small, fill=(255,255,255))
        draw.text((x+12,y+174), f"{times[i]:.2f}s · synthetic sample", font=small, fill=(32,201,151))
    draw.text((32, 1000), "23% / dates / quotes are placeholders only; do not use as story facts.", font=small, fill=(201,206,216))
    sheet.save(contact, "PNG")
    return {"video": str(video), "contact_sheet": str(contact), "visual_effects": result,
            "sfx": sfx_info, "effect_types": types, "duration_seconds": 20.0}
