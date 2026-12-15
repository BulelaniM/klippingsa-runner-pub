"""Deterministic, story-beat-driven camera motion for KlippingSA Editorial Pro.

The planner intentionally prefers stable shots. A camera move is created only when a
word-timed caption contains a high-salience story cue in a sufficiently important clip.
No LLM calls, network access, randomness, or source-plan reordering are used here.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Iterable

# Strong cues are explicit story turns. Generic connectors are deliberately lower-weight.
_PUNCH_PATTERNS = (
    (6, "reveal", re.compile(r"\b(?:the truth|the twist|turns out|revealed|exposed|caught|leaked|shocking|surprise|finally|secretly|plot twist)\b", re.I)),
    (5, "contradiction", re.compile(r"\b(?:not enough (?:credible )?evidence|no evidence|cannot confirm|can't confirm|could not confirm|confirmed|denied|disputed|however|despite|in fact|yet)\b", re.I)),
    (4, "stakes", re.compile(r"\b(?:R\s?\d[\d,.]*(?:\s?(?:million|billion))?|\d+(?:\.\d+)?\s?(?:million|billion)|fraud|arrest|court|missing|charges?|evidence|sold|vanished)\b", re.I)),
    (2, "turn", re.compile(r"\b(?:but|actually|instead)\b", re.I)),
)
_RETURN_PATTERN = re.compile(
    r"\b(?:at this time|as of now|what we know|the bigger picture|to be clear|"
    r"the bottom line|the facts are|in context|overall|in short|what matters|"
    r"for now|here is what we know|here's what we know)\b", re.I
)


def _num(value: Any, fallback: float) -> float:
    try:
        result = float(value)
        return result if result == result and abs(result) != float("inf") else fallback
    except (TypeError, ValueError):
        return fallback


def _line_parts(line: Any):
    if isinstance(line, dict):
        start = line.get("start", line.get("s", line.get("t")))
        end = line.get("end", line.get("e"))
        text = line.get("text", line.get("caption", ""))
    elif isinstance(line, (list, tuple)) and len(line) >= 3:
        start, end, text = line[0], line[1], line[2]
    else:
        return None
    try:
        start = float(start)
        end = float(end)
    except (TypeError, ValueError):
        return None
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not text or end <= start:
        return None
    return start, end, text


def _caption_candidates(lines: Iterable[Any], start: float, end: float, importance: int, role: str):
    """Return deterministic cue candidates anchored to actual source-time caption lines."""
    if importance < 8:
        return []
    candidates = []
    for raw_line in lines or []:
        parts = _line_parts(raw_line)
        if not parts:
            continue
        line_start, line_end, text = parts
        if line_end <= start or line_start >= end:
            continue
        best = None
        for weight, category, pattern in _PUNCH_PATTERNS:
            match = pattern.search(text)
            if not match:
                continue
            # A plain “but”/“actually” is only useful for a top-tier story beat.
            if category == "turn" and (importance < 9 or role.lower() not in {
                "response", "escalation", "consequence", "reaction", "evidence"
            }):
                continue
            candidate = {
                "weight": weight,
                "category": category,
                "source_time_seconds": round(max(start, line_start), 3),
                "cue_text": text[:180],
                "matched_phrase": match.group(0)[:80],
                "reason": f"{category} cue '{match.group(0)}' in word-timed caption",
                "importance": importance,
            }
            if best is None or candidate["weight"] > best["weight"]:
                best = candidate
        if best:
            candidates.append(best)
    # Highest story value first; break ties by using the earliest line, not random choice.
    candidates.sort(key=lambda c: (-c["weight"], -c["importance"], c["source_time_seconds"]))
    return candidates


def _context_return(lines: Iterable[Any], start_after: float, end: float, min_gap: float):
    matches = []
    for raw_line in lines or []:
        parts = _line_parts(raw_line)
        if not parts:
            continue
        line_start, line_end, text = parts
        if line_end <= start_after or line_start < start_after + min_gap or line_start >= end - 0.35:
            continue
        m = _RETURN_PATTERN.search(text)
        if m:
            matches.append({
                "action": "pull_back",
                "source_time_seconds": round(line_start, 3),
                "cue_text": text[:180],
                "matched_phrase": m.group(0)[:80],
                "reason": f"restore context on phrase '{m.group(0)}'",
                "target_scale": 1.0,
                "duration_seconds": 0.32,
                "weight": 1,
            })
    return min(matches, key=lambda e: e["source_time_seconds"]) if matches else None


def plan_items(
    items: list[dict[str, Any]],
    kind: str,
    caption_provider: Callable[[str], Iterable[Any]],
    config: dict[str, Any] | None = None,
):
    """Annotate items with sparse editorial motion events and return summary counts.

    `caption_provider(vid)` must return word/source-time aligned [start, end, text] rows.
    Missing captions, weak cues, low-importance clips, and non-clip items remain static.
    """
    cfg = dict(config or {})
    prepared = [dict(item) for item in (items or [])]
    enabled = bool(cfg.get("story_beat_motion_enabled", True))
    counts = {"hold": 0, "punch_in": 0, "snap_zoom": 0, "pull_back": 0, "spacing_dropped": 0}
    if not enabled or kind not in {"short", "long"}:
        return prepared, {"enabled": False, **counts}

    min_importance = int(_num(cfg.get("story_motion_min_importance", 8), 8))
    min_gap = _num(cfg.get("story_motion_min_gap_short" if kind == "short" else "story_motion_min_gap_long"),
                   9.0 if kind == "short" else 22.0)
    max_punches = int(_num(cfg.get("story_motion_max_events_short" if kind == "short" else "story_motion_max_events_long"),
                           3 if kind == "short" else 12))
    preroll = max(0.0, min(1.0, _num(cfg.get("clip_preroll_seconds", 0.45), 0.45)))
    postroll = max(0.0, min(1.5, _num(cfg.get("clip_postroll_seconds", 1.8), 1.0)))
    return_gap = _num(cfg.get("story_motion_min_return_gap_short" if kind == "short" else "story_motion_min_return_gap_long"),
                      4.0 if kind == "short" else 8.0)
    timeline_cursor = 0.0
    potential = []

    # First pass: find semantically grounded cues without modifying the order or cut times.
    for idx, item in enumerate(prepared):
        if str(item.get("k", "clip")) != "clip" or not item.get("vid"):
            item["story_motion"] = {"events": [], "reason": "non_clip_item", "version": 1}
            timeline_cursor += max(0.0, _num(item.get("duration_seconds", item.get("seconds", 1.5)), 1.5))
            continue
        source_start = _num(item.get("s"), -1.0)
        source_end = _num(item.get("e"), -1.0)
        duration = source_end - source_start
        if source_start < 0 or duration <= 0:
            item["story_motion"] = {"events": [], "reason": "invalid_source_interval", "version": 1}
            continue
        try:
            lines = list(caption_provider(str(item["vid"])) or [])
        except Exception:
            lines = []
        importance = int(_num(item.get("importance", item.get("imp", 5)), 5))
        role = str(item.get("role", ""))
        if importance < min_importance:
            candidates = []
        else:
            candidates = _caption_candidates(lines, source_start, source_end, importance, role)
        candidate = candidates[0] if candidates else None
        if candidate:
            category = candidate["category"]
            is_snap = category == "reveal" and importance >= 9
            action = "snap_zoom" if is_snap else "punch_in"
            cue_source = candidate["source_time_seconds"]
            out_time = timeline_cursor + max(0.0, cue_source - source_start + preroll)
            scale_key = "story_motion_snap_scale" if is_snap else "story_motion_punch_scale"
            secs_key = "story_motion_snap_seconds" if is_snap else "story_motion_punch_seconds"
            fallback_scale = 1.28 if is_snap else 1.22
            fallback_secs = 0.14 if is_snap else 0.24
            event = {
                "action": action,
                "source_time_seconds": cue_source,
                "cue_text": candidate["cue_text"],
                "matched_phrase": candidate["matched_phrase"],
                "reason": candidate["reason"],
                "target_scale": round(min(1.28, max(1.10, _num(cfg.get(scale_key), fallback_scale))), 3),
                "duration_seconds": round(min(0.45, max(0.10, _num(cfg.get(secs_key), fallback_secs))), 3),
                "weight": candidate["weight"],
                "importance": importance,
            }
            ret = None
            if duration >= (12.0 if kind == "short" else 22.0):
                ret = _context_return(lines, cue_source, source_end, return_gap)
            potential.append({
                "index": idx, "event": event, "return": ret,
                "output_time": out_time, "output_end": timeline_cursor + duration + preroll + postroll,
                "item_duration": duration + preroll + postroll,
                "importance": importance,
            })
        else:
            item["story_motion"] = {
                "events": [],
                "reason": "no high-confidence story cue on a timed caption line; hold static",
                "version": 1,
            }
        timeline_cursor += duration + preroll + postroll

    # Second pass: keep only spaced punch-ins. If a later context line explicitly restores
    # the bigger picture, allow one story-motivated pullback in that same clip.
    accepted_punches = 0
    last_event_time = -1e9
    accepted_items = set()
    for candidate in sorted(potential, key=lambda c: (c["output_time"], -c["event"]["weight"])):
        if accepted_punches >= max(0, max_punches):
            counts["spacing_dropped"] += 1
            continue
        if candidate["output_time"] - last_event_time < min_gap:
            prepared[candidate["index"]]["story_motion"] = {
                "events": [], "reason": "story cue skipped to preserve shot-size contrast and motion spacing", "version": 1,
            }
            counts["spacing_dropped"] += 1
            continue
        events = [dict(candidate["event"])]
        accepted_punches += 1
        accepted_items.add(candidate["index"])
        counts[candidate["event"]["action"]] += 1
        last_event_time = candidate["output_time"]
        ret = candidate.get("return")
        if ret:
            return_time = candidate["output_time"] + max(
                0.0, _num(ret.get("source_time_seconds"), 0.0) - _num(candidate["event"].get("source_time_seconds"), 0.0)
            )
            # Do not pull back just before a clip cut or too close to the punch-in.
            if (return_time - candidate["output_time"] >= return_gap
                    and return_time <= candidate["output_end"] - 0.8):
                events.append(dict(ret))
                counts["pull_back"] += 1
                last_event_time = return_time
        prepared[candidate["index"]]["story_motion"] = {
            "events": events,
            "reason": "; ".join(event.get("reason", "") for event in events),
            "version": 1,
        }

    for idx, item in enumerate(prepared):
        if str(item.get("k", "clip")) == "clip":
            plan = item.get("story_motion")
            if not isinstance(plan, dict):
                item["story_motion"] = {"events": [], "reason": "no selected story beat; hold static", "version": 1}
            if not item["story_motion"].get("events"):
                counts["hold"] += 1
    return prepared, {"enabled": True, **counts}


def zoom_expression(events: Iterable[dict[str, Any]], fps: int = 30) -> str:
    """Build a bounded FFmpeg zoompan expression from source-timed local motion events.

    Each event must already have `local_seconds`. The expression increases zoom at a
    punch-in cue, holds that scale, and only returns to 1.0 at an explicit pull-back cue.
    """
    if fps < 1:
        fps = 30
    ordered = []
    for event in events or []:
        if not isinstance(event, dict):
            continue
        action = str(event.get("action", ""))
        if action not in {"punch_in", "snap_zoom", "pull_back"}:
            continue
        local = _num(event.get("local_seconds"), -1.0)
        if local < 0:
            continue
        target = 1.0 if action == "pull_back" else _num(event.get("target_scale"), 1.22 if action == "punch_in" else 1.28)
        target = min(1.28, max(1.0, target))
        seconds = min(0.45, max(0.10, _num(event.get("duration_seconds"), 0.24)))
        ordered.append((local, target, seconds))
    ordered.sort(key=lambda row: row[0])
    # Two events per source shot maximum keeps FFmpeg expressions small and auditable.
    ordered = ordered[:2]
    expr = "1"
    for local, target, seconds in ordered:
        frame = local * fps
        ease = f"(0.5-0.5*cos(PI*min(1,max(0,(on-{frame:.3f})/({fps}*{seconds:.3f})))))"
        # Avoid animating to exactly the same level; still render static if every event was invalid.
        expr = f"({expr})+({target:.4f}-({expr}))*{ease}"
    return expr

# === PLAN_V3_NATIVE_SMOOTH_MOTION_INTENT_BRIDGE_V1_3: BEGIN ===
import copy as _plan_v3_nm_copy
import hashlib as _plan_v3_nm_hash
import inspect as _plan_v3_nm_inspect
import json as _plan_v3_nm_json
import math as _plan_v3_nm_math
import re as _plan_v3_nm_re
_PLAN_V3_NATIVE_TIME_PAIRS = (('source_time_seconds', 'duration_seconds'),)
_PLAN_V3_NATIVE_MOTION_TYPES = ("punch_in", "snap_zoom", "pull_back")
def _plan_v3_nm_norm(value):
    return _plan_v3_nm_re.sub(r"\s+", " ", _plan_v3_nm_re.sub(r"[^\w]+", " ", str(value or "").lower())).strip()
def _plan_v3_nm_specific_reason(value):
    if not isinstance(value, str): return False
    text = _plan_v3_nm_norm(value)
    return text not in {"", "zoom here", "emphasis", "make dynamic", "make it dynamic", "zoom", "punch in", "punch in here", "add motion", "emphasize"} and len(text.split()) >= 3
def _plan_v3_nm_valid_candidate(c):
    if not isinstance(c, dict): return False
    if not isinstance(c.get("event_id"), str) or not c["event_id"].strip(): return False
    if str(c.get("family", "")).lower() != "camera": return False
    if str(c.get("transform", "")).lower() not in _PLAN_V3_NATIVE_MOTION_TYPES: return False
    if c.get("motion_warranted") is not True or c.get("timing_basis") != "output_timeline_seconds": return False
    if not isinstance(c.get("cue"), str) or not _plan_v3_nm_norm(c["cue"]): return False
    if not _plan_v3_nm_specific_reason(c.get("reason")): return False
    a,b=c.get("start_s"),c.get("end_s")
    if not (isinstance(a,(int,float)) and not isinstance(a,bool) and isinstance(b,(int,float)) and not isinstance(b,bool) and _plan_v3_nm_math.isfinite(float(a)) and _plan_v3_nm_math.isfinite(float(b)) and float(b)>float(a)): return False
    if c.get("output_duration_s") is not None:
        d=c.get("output_duration_s")
        if not isinstance(d,(int,float)) or isinstance(d,bool) or not _plan_v3_nm_math.isfinite(float(d)) or float(d)<=0 or float(b)>float(d)+1e-6: return False
    return True
def _plan_v3_nm_digest(event):
    raw=_plan_v3_nm_json.dumps(event, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return _plan_v3_nm_hash.sha256(raw).hexdigest()
def _plan_v3_nm_action(event):
    if not isinstance(event, dict): return None
    for key in ("transform", "action", "kind", "type", "motion"):
        value=event.get(key)
        if isinstance(value, str) and value.strip().lower() in _PLAN_V3_NATIVE_MOTION_TYPES: return value.strip().lower()
    return None
def _plan_v3_nm_timing(event):
    if not isinstance(event,dict): return None
    a=event.get("source_time_seconds"); d=event.get("duration_seconds"); scale=event.get("target_scale")
    if not (isinstance(a,(int,float)) and not isinstance(a,bool) and isinstance(d,(int,float)) and not isinstance(d,bool) and isinstance(scale,(int,float)) and not isinstance(scale,bool)): return None
    if not (_plan_v3_nm_math.isfinite(float(a)) and _plan_v3_nm_math.isfinite(float(d)) and _plan_v3_nm_math.isfinite(float(scale)) and float(a)>=0 and 0<float(d)<=10 and float(scale)>0): return None
    return float(a),float(d),float(scale)
def _plan_v3_nm_resolve_local_intervals(candidates,item,caption_rows):
    if isinstance(candidates,dict): candidates=[candidates]
    if not isinstance(candidates,(list,tuple)) or not candidates or not all(_plan_v3_nm_valid_candidate(c) for c in candidates): return None
    if not isinstance(item,dict): return None
    source_in=item.get("s",item.get("source_start_s")); source_out=item.get("e",item.get("source_end_s"))
    if not (isinstance(source_in,(int,float)) and not isinstance(source_in,bool) and isinstance(source_out,(int,float)) and not isinstance(source_out,bool)): return None
    source_in,source_out=float(source_in),float(source_out); duration=source_out-source_in
    if not (_plan_v3_nm_math.isfinite(source_in) and _plan_v3_nm_math.isfinite(source_out) and duration>0): return None
    parsed=[]
    for row in caption_rows if isinstance(caption_rows,(list,tuple)) else []:
        if isinstance(row,dict): a=row.get("start_s",row.get("start")); b=row.get("end_s",row.get("end")); txt=row.get("text",row.get("caption",""))
        elif isinstance(row,(list,tuple)) and len(row)>=3: a,b,txt=row[0],row[1],row[2]
        else: continue
        if not isinstance(a,(int,float)) or isinstance(a,bool) or not isinstance(b,(int,float)) or isinstance(b,bool) or not isinstance(txt,str): continue
        a,b=float(a),float(b)
        if not _plan_v3_nm_math.isfinite(a) or not _plan_v3_nm_math.isfinite(b) or b<=a or b<=source_in or a>=source_out: continue
        left=max(a,source_in)-source_in; right=min(b,source_out)-source_in
        if right>left: parsed.append({"source_start_s":a,"source_end_s":b,"local_start_s":left,"local_end_s":right,"norm":_plan_v3_nm_norm(txt)})
    intervals=[]; source_intervals=[]; details=[]
    for c in candidates:
        cue=_plan_v3_nm_norm(c.get("cue")); hits=[r for r in parsed if cue and (cue in r["norm"] or r["norm"] in cue)]
        if len(hits)!=1: return None
        row=hits[0]; a,b=row["local_start_s"],row["local_end_s"]
        if a<0 or b>duration+1e-6 or b<=a: return None
        intervals.append((a,b)); source_intervals.append((row["source_start_s"],row["source_end_s"]))
        details.append({"candidate_event_id":c["event_id"],"source_subtitle_interval_s":[row["source_start_s"],row["source_end_s"]],"resolved_cut_local_interval_s":[a,b],"time_transform":"cut_local_seconds = source_event_seconds - clip_source_in_seconds"})
    return {"intervals":intervals,"source_intervals":source_intervals,"details":details,"clip_duration_s":duration,"source_range":(source_in,source_out)}
def _plan_v3_nm_match(candidates,native_plan,duration=None,local_intervals=None,source_intervals=None,source_range=None):
    if isinstance(candidates,dict): candidates=[candidates]
    if not isinstance(candidates,(list,tuple)) or not candidates or not all(_plan_v3_nm_valid_candidate(c) for c in candidates): return None
    if not isinstance(native_plan,dict) or not isinstance(native_plan.get("events"),list) or not native_plan["events"]: return None
    if not isinstance(source_intervals,(list,tuple)) or len(source_intervals)!=len(candidates) or not isinstance(source_range,(list,tuple)) or len(source_range)!=2: return None
    source_in,source_out=map(float,source_range)
    if source_out<=source_in: return None
    if local_intervals is not None and (not isinstance(local_intervals,(list,tuple)) or len(local_intervals)!=len(candidates)): return None
    selected={}; details=[]; cue_keys=("cue","cue_text","matched_cue","trigger_text","caption_text","phrase","matched_phrase")
    for ci,c in enumerate(candidates):
        try: cue_a,cue_b=map(float,source_intervals[ci])
        except Exception: return None
        if not (cue_b>cue_a and cue_a>=source_in-1e-6 and cue_b<=source_out+1e-6): return None
        local_a=local_b=None
        if local_intervals is not None:
            try: local_a,local_b=map(float,local_intervals[ci])
            except Exception: return None
            if not (local_b>local_a and local_a>=0 and (duration is None or local_b<=float(duration)+1e-6)): return None
        found=[]; cc=_plan_v3_nm_norm(c["cue"])
        for ev in native_plan["events"]:
            if _plan_v3_nm_action(ev)!=str(c["transform"]).lower(): continue
            timing=_plan_v3_nm_timing(ev)
            if not timing: continue
            point,d,scale=timing
            if point<source_in-1e-6 or point>=source_out-1e-6 or point<cue_a-0.10 or point>cue_b+0.10: continue
            local_t=point-source_in
            if duration is not None and not (0<=local_t<=float(duration)+1e-6): continue
            if local_a is not None and not (local_a-0.10<=local_t<=local_b+0.10): continue
            cue_fields=[ev[k] for k in cue_keys if isinstance(ev.get(k),str) and ev.get(k).strip()]
            if not cue_fields or not any(cc in _plan_v3_nm_norm(v) or _plan_v3_nm_norm(v) in cc for v in cue_fields): continue
            nid=c.get("native_event_id")
            if nid is not None:
                eid=next((ev.get(k) for k in ("event_id","native_event_id","id") if ev.get(k) is not None),None)
                if str(eid)!=str(nid): continue
            found.append((ev,point,d,scale,local_t))
        if len(found)!=1: return None
        ev,point,d,scale,local_t=found[0]; dig=_plan_v3_nm_digest(ev)
        if dig in selected: return None
        selected[dig]=ev
        details.append({"candidate_event_id":c["event_id"],"transform":c["transform"],"native_event_digest":dig,"match_basis":"native_action_plus_source_cue_time_plus_native_cue_text","native_source_time_s":point,"native_duration_seconds":d,"native_target_scale":scale,"native_local_time_s":local_t,"source_subtitle_interval_s":[cue_a,cue_b],"native_event_unchanged":True})
    if not selected: return None
    return {"selected_event_hashes":list(selected.keys()),"selected_event_count":len(selected),"candidate_count":len(candidates),"matches":details,"control_fields_modified":False,"new_native_events_created":0}
def _plan_v3_nm_preserve_unrelated_events(events,evidence):
    if not isinstance(events,list) or not isinstance(evidence,dict): return None
    selected=set(evidence.get("selected_event_hashes",[]))
    if not selected: return None
    chosen=[]
    for ev in events:
        if _plan_v3_nm_digest(ev) in selected:
            t=_plan_v3_nm_timing(ev)
            if t: chosen.append((t[0],t[0]+t[1]))
    if not chosen: return None
    kept=[]; removed=[]
    for ev in events:
        dig=_plan_v3_nm_digest(ev)
        if dig in selected: kept.append(_plan_v3_nm_copy.deepcopy(ev)); continue
        t=_plan_v3_nm_timing(ev); act=_plan_v3_nm_action(ev)
        if not act or not t: kept.append(_plan_v3_nm_copy.deepcopy(ev)); continue
        ea,eb=t[0],t[0]+t[1]; conflict=False
        for sa,sb in chosen:
            overlap=max(0.0,min(eb,sb)-max(ea,sa)); shorter=min(eb-ea,sb-sa)
            if shorter>0 and overlap+1e-9>=0.5*shorter: conflict=True; break
        if conflict: removed.append(dig)
        else: kept.append(_plan_v3_nm_copy.deepcopy(ev))
    if not any(_plan_v3_nm_digest(e) in selected for e in kept): return None
    return {"events":kept,"suppressed_conflicting_native_event_hashes":removed,"native_events_before":len(events),"native_events_after":len(kept)}
def _plan_v3_nm_find_candidates(item):
    if not isinstance(item,dict): return None
    c=item.get("plan_v3_candidate")
    if c is None and isinstance(item.get("metadata"),dict): c=item["metadata"].get("plan_v3_candidate")
    return c
def _plan_v3_nm_wrap_plan_items(original,args,kwargs):
    try: bound=_plan_v3_nm_inspect.signature(original).bind_partial(*args,**kwargs)
    except Exception: return original(*args,**kwargs)
    items=bound.arguments.get("items"); provider=bound.arguments.get("caption_provider")
    captions_by_vid={}
    if not isinstance(items,(list,tuple)) or not callable(provider): return original(*args,**kwargs)
    def _capture_provider(*pa,**pk):
        result=provider(*pa,**pk); vid=pa[0] if pa else pk.get("vid",pk.get("video_id"))
        if isinstance(result,(list,tuple)):
            try: captions_by_vid[str(vid)]=_plan_v3_nm_copy.deepcopy(result)
            except Exception: pass
        return result
    bound.arguments["caption_provider"]=_capture_provider
    result=original(*bound.args,**bound.kwargs)
    if isinstance(result,tuple) and result and isinstance(result[0],list): planned=result[0]; tail=result[1:]
    elif isinstance(result,list): planned=result; tail=None
    else: return result
    if len(items)!=len(planned): return result
    new_planned=None
    for i,(src,out) in enumerate(zip(items,planned)):
        if not isinstance(out,dict): continue
        candidates=_plan_v3_nm_find_candidates(src) or _plan_v3_nm_find_candidates(out)
        if candidates is None: continue
        cue_item=src if isinstance(src,dict) and ("s" in src or "source_start_s" in src) else out
        vid=cue_item.get("vid",cue_item.get("video_id")) if isinstance(cue_item,dict) else None
        rows=captions_by_vid.get(str(vid)); resolved=_plan_v3_nm_resolve_local_intervals(candidates,cue_item,rows)
        if not resolved: continue
        motion=out.get("story_motion"); duration=resolved["clip_duration_s"]
        evidence=_plan_v3_nm_match(candidates,motion,duration=duration,local_intervals=resolved["intervals"],source_intervals=resolved["source_intervals"],source_range=resolved["source_range"])
        if not evidence: continue
        events=motion.get("events",[]); kept=_plan_v3_nm_preserve_unrelated_events(events,evidence)
        if not kept: continue
        if new_planned is None: new_planned=_plan_v3_nm_copy.deepcopy(planned)
        new_motion=_plan_v3_nm_copy.deepcopy(motion); new_motion["events"]=_plan_v3_nm_copy.deepcopy(kept["events"]); new_planned[i]["story_motion"]=new_motion
        report={"status":"matched_native_events","candidate_count":evidence["candidate_count"],"native_event_count_before":len(events),"native_event_count_after":len(kept["events"]),"suppressed_conflicting_native_events":len(kept["suppressed_conflicting_native_event_hashes"]),"cue_time_transform":resolved["details"],"matches":evidence["matches"],"native_trajectory_duration_easing_unchanged":True,"unrelated_native_events_preserved":True,"native_control_fields_modified":False,"new_native_events_created":0,"time_contract":"source_time_seconds + duration_seconds; source media seconds transformed to cut-local seconds by subtracting item source-in"}
        new_planned[i]["_plan_v3_native_intent_bridge_v1_3"]=_plan_v3_nm_copy.deepcopy(report)
    if new_planned is None: return result
    if tail is None: return new_planned
    return (new_planned,*tail)
if callable(globals().get("plan_items")) and not getattr(globals().get("plan_items"),"_plan_v3_native_intent_bridge_v1_3",False):
    _PLAN_V3_NATIVE_ORIGINAL_PLAN_ITEMS_V1_3=plan_items
    def _plan_v3_native_wrapped_plan_items(*args,**kwargs):
        return _plan_v3_nm_wrap_plan_items(_PLAN_V3_NATIVE_ORIGINAL_PLAN_ITEMS_V1_3,args,kwargs)
    _plan_v3_native_wrapped_plan_items._plan_v3_native_intent_bridge_v1_3=True
    plan_items=_plan_v3_native_wrapped_plan_items
# === PLAN_V3_NATIVE_SMOOTH_MOTION_INTENT_BRIDGE_V1_3: END ===

# === PLAN_V3_NATIVE_INTENT_RENDER_DISPATCH_V1_4: BEGIN ===
def _plan_v3_native_intent_apply_v1_4(story_motion, item, candidate_pool=None):
# Select already-existing native motion by Plan V3 cue; preserve native trajectory fields.
    if not isinstance(story_motion, dict) or not isinstance(story_motion.get("events"), list) or not isinstance(item, dict):
        return story_motion
    source_in = item.get("s", item.get("source_start_s"))
    source_out = item.get("e", item.get("source_end_s"))
    if not isinstance(source_in, (int, float)) or isinstance(source_in, bool) or not isinstance(source_out, (int, float)) or isinstance(source_out, bool):
        return story_motion
    source_in, source_out = float(source_in), float(source_out)
    if not (_plan_v3_nm_math.isfinite(source_in) and _plan_v3_nm_math.isfinite(source_out) and source_out > source_in):
        return story_motion
    def extract(value):
        found=[]
        def add(v):
            if isinstance(v, dict) and _plan_v3_nm_valid_candidate(v):
                if not any(x.get("event_id")==v.get("event_id") for x in found): found.append(v)
                return
            if not isinstance(v, dict): return
            nested=v.get("plan_v3_candidate")
            if isinstance(nested, dict): add(nested)
            metadata=v.get("metadata")
            if isinstance(metadata, dict): add(metadata.get("plan_v3_candidate"))
            for key in ("editorial_metadata", "director_metadata", "plan_v3"):
                inner=v.get(key)
                if isinstance(inner,dict): add(inner.get("plan_v3_candidate"))
        if isinstance(value, (list, tuple)):
            for v in value: add(v)
        else: add(value)
        return found
    candidates=[]
    candidates.extend(extract(item))
    metadata=item.get("metadata")
    if isinstance(metadata,dict): candidates.extend(extract(metadata.get("plan_v3_candidate")))
    candidates.extend(extract(candidate_pool))
    unique=[]
    for c in candidates:
        if not any(x.get("event_id")==c.get("event_id") for x in unique): unique.append(c)
    candidates=unique
    if not candidates: return story_motion
    events=story_motion["events"]
    matched=[]; candidate_status=[]; selected_hashes=set()
    cue_keys=("cue", "cue_text", "matched_phrase", "matched_cue", "trigger_text", "caption_text", "phrase")
    for c in candidates:
        cue=_plan_v3_nm_norm(c.get("cue")); transform=str(c.get("transform","")).lower(); found=[]
        for ev in events:
            if not isinstance(ev,dict) or _plan_v3_nm_action(ev)!=transform: continue
            timing=_plan_v3_nm_timing(ev)
            if not timing: continue
            source_t,duration,target_scale=timing
            local_t=source_t-source_in
            if source_t < source_in-1e-6 or source_t >= source_out-1e-6 or duration <= 0 or source_t+duration > source_out+0.05: continue
            if local_t < -1e-6 or local_t >= (source_out-source_in)+1e-6: continue
            cue_values=[ev[k] for k in cue_keys if isinstance(ev.get(k),str) and ev.get(k).strip()]
            if not cue_values or not any(cue in _plan_v3_nm_norm(v) or _plan_v3_nm_norm(v) in cue for v in cue_values): continue
            found.append((ev,source_t,duration,target_scale,local_t))
        if len(found)!=1:
            candidate_status.append({"event_id":c.get("event_id"),"status":"no_unique_native_event","native_matches":len(found)})
            continue
        ev,source_t,duration,target_scale,local_t=found[0]
        digest=_plan_v3_nm_digest(ev)
        if digest in selected_hashes:
            candidate_status.append({"event_id":c.get("event_id"),"status":"native_event_already_consumed","native_matches":1})
            continue
        selected_hashes.add(digest)
        matched.append({"event_id":c.get("event_id"),"transform":transform,"native_event_sha256":digest,"native_source_time_seconds":source_t,"native_cut_local_time_seconds":round(local_t,6),"native_duration_seconds":duration,"native_target_scale":target_scale,"cue_match":True,"native_fields_modified":False})
    if not matched: return story_motion
    # Preserve selected native events and unrelated events. Only suppress another native camera event
    # when its source-time interval overlaps a selected interval by at least half of the shorter event.
    selected_intervals=[]
    for ev in events:
        if _plan_v3_nm_digest(ev) in selected_hashes:
            t=_plan_v3_nm_timing(ev)
            if t: selected_intervals.append((t[0],t[0]+t[1]))
    kept=[]; suppressed=[]
    for ev in events:
        digest=_plan_v3_nm_digest(ev)
        if digest in selected_hashes:
            kept.append(_plan_v3_nm_copy.deepcopy(ev)); continue
        action=_plan_v3_nm_action(ev); timing=_plan_v3_nm_timing(ev)
        if not action or not timing:
            kept.append(_plan_v3_nm_copy.deepcopy(ev)); continue
        start,duration,_=timing; end=start+duration; conflict=False
        for sel_start,sel_end in selected_intervals:
            overlap=max(0.0,min(end,sel_end)-max(start,sel_start)); shorter=min(end-start,sel_end-sel_start)
            if shorter>0 and overlap+1e-9>=0.5*shorter: conflict=True; break
        if conflict: suppressed.append(digest)
        else: kept.append(_plan_v3_nm_copy.deepcopy(ev))
    if not any(_plan_v3_nm_digest(e) in selected_hashes for e in kept): return story_motion
    new_plan=_plan_v3_nm_copy.deepcopy(story_motion)
    new_plan["events"]=kept
    report={"status":"matched_native_events","matched_candidate_count":len(matched),"matches":matched,"candidate_status":candidate_status,"native_event_count_before":len(events),"native_event_count_after":len(kept),"suppressed_conflicting_native_event_count":len(suppressed),"suppressed_event_sha256":suppressed,"native_trajectory_duration_easing_scale_unchanged":True,"unrelated_native_events_preserved":True,"new_native_events_created":0,"overlay_punch_ins_created":0,"time_contract":"native source_time_seconds minus clip source_in; duration_seconds stays native"}
    item["_plan_v3_native_intent_runtime_v1_4"]=_plan_v3_nm_copy.deepcopy(report)
    print("[PLAN_V3_NATIVE_INTENT_V1_4] "+_plan_v3_nm_json.dumps({"status":report["status"],"matched_candidate_count":len(matched),"native_event_count_after":len(kept),"suppressed_conflicts":len(suppressed)},sort_keys=True), flush=True)
    return new_plan
# === PLAN_V3_NATIVE_INTENT_RENDER_DISPATCH_V1_4: END ===

# === PLAN_V3_NATIVE_PRODUCER_SCHEMA_TIMELINE_BRIDGE_V1_5: BEGIN ===
def _plan_v3_native_intent_apply_v1_5(story_motion, item, candidate_pool=None, items_pool=None, join_specs=None, part_durations=None):
    """Match source-provenanced Plan V3 candidates to existing native motion by explicit output-to-source time mapping."""
    import copy as _pv15_copy, hashlib as _pv15_hashlib, json as _pv15_json, math as _pv15_math, re as _pv15_re
    def _norm(value): return _pv15_re.sub(r"\s+", " ", _pv15_re.sub(r"[^\w]+", " ", str(value or "").lower())).strip()
    def _range(obj):
        if not isinstance(obj, dict): return None
        a=obj.get("s",obj.get("source_start_s")); b=obj.get("e",obj.get("source_end_s"))
        if isinstance(a,bool) or isinstance(b,bool) or not isinstance(a,(int,float)) or not isinstance(b,(int,float)): return None
        a,b=float(a),float(b)
        return (a,b) if _pv15_math.isfinite(a) and _pv15_math.isfinite(b) and b>a else None
    def _delta(spec):
        if not isinstance(spec,dict): return 0.0
        mode=str(spec.get("mode","")).lower()
        if mode in ("chapter_breath","pause","hold"):
            v=spec.get("pause_seconds",spec.get("duration_seconds",0.0))
            if isinstance(v,bool) or not isinstance(v,(int,float)) or not _pv15_math.isfinite(float(v)): return None
            return max(0.0,float(v))
        for key in ("crossfade_seconds","xfade_seconds"):
            if key in spec:
                v=spec[key]
                if isinstance(v,bool) or not isinstance(v,(int,float)) or not _pv15_math.isfinite(float(v)) or float(v)<0: return None
                return -float(v)
        return 0.0 if mode in ("","cut","hard_cut","none") else None
    def _output_window(obj):
        sr=_range(obj)
        if sr is None: return None
        seq=items_pool if isinstance(items_pool,(list,tuple)) and items_pool else [obj]
        idx=None
        for i,x in enumerate(seq):
            if x is obj: idx=i; break
        if idx is None:
            sig=(obj.get("vid",obj.get("mid",obj.get("k"))),sr[0],sr[1])
            hits=[]
            for i,x in enumerate(seq):
                xr=_range(x) if isinstance(x,dict) else None
                if xr and (x.get("vid",x.get("mid",x.get("k"))),xr[0],xr[1])==sig: hits.append(i)
            if len(hits)!=1: return None
            idx=hits[0]
        durs=[]
        for i,x in enumerate(seq):
            d=part_durations[i] if isinstance(part_durations,(list,tuple)) and len(part_durations)==len(seq) else None
            if isinstance(d,bool) or not isinstance(d,(int,float)) or not _pv15_math.isfinite(float(d)) or float(d)<=0:
                xr=_range(x) if isinstance(x,dict) else None
                if xr is None: return None
                d=xr[1]-xr[0]
            durs.append(float(d))
        start=0.0
        for i in range(idx):
            start+=durs[i]
            if isinstance(join_specs,(list,tuple)) and i<len(join_specs):
                delta=_delta(join_specs[i])
                if delta is None: return None
                start+=delta
        if not _pv15_math.isfinite(start) or start< -1e-6: return None
        return start,durs[idx],sr[0],sr[1]
    def _normalise(raw,parent=None):
        if not isinstance(raw,dict): return None
        fam=str(raw.get("family","")).lower()
        params=raw.get("params") if isinstance(raw.get("params"),dict) else {}
        transform=str(raw.get("transform") or params.get("transform") or "").lower().strip()
        if transform=="push": transform="punch_in"
        if fam not in ("camera","camera.push_in","camera.punch_in","camera.pull_back"): return None
        if transform not in ("punch_in","snap_zoom","pull_back"): return None
        if raw.get("motion_warranted") is not True or raw.get("timing_basis")!="output_timeline_seconds": return None
        eid=raw.get("event_id"); reason=raw.get("reason"); a=raw.get("start_s"); b=raw.get("end_s")
        if not isinstance(eid,str) or not eid.strip() or not isinstance(reason,str) or len(_norm(reason).split())<3: return None
        if _norm(reason) in {"zoom here","emphasis","make dynamic","make it dynamic","zoom","punch in","add motion","emphasize"}: return None
        if isinstance(a,bool) or isinstance(b,bool) or not isinstance(a,(int,float)) or not isinstance(b,(int,float)): return None
        a,b=float(a),float(b)
        if not (_pv15_math.isfinite(a) and _pv15_math.isfinite(b) and 0<=a<b and b-a<=2.2+1e-9): return None
        origin=raw.get("origin") if isinstance(raw.get("origin"),dict) else {}
        guard=origin.get("hook_guard_seconds")
        if guard is not None and (isinstance(guard,bool) or not isinstance(guard,(int,float)) or not _pv15_math.isfinite(float(guard)) or a<float(guard)-1e-9): return None
        cue=None
        cue_keys=("cue","cue_text","matched_phrase","matched_cue","trigger_text","caption_text","phrase","spoken_text","transcript_text","word_text","token_text")
        for obj in (raw,parent):
            if isinstance(obj,dict):
                for key in cue_keys:
                    value=obj.get(key)
                    if isinstance(value,str) and _norm(value): cue=value.strip(); break
            if cue: break
        return {"event_id":eid.strip(),"transform":transform,"reason":reason.strip(),"start_s":a,"end_s":b,"cue":cue,"origin":origin,"producer_family":fam}
    def _extract(value, out, seen):
        if isinstance(value,dict):
            nested=value.get("plan_v3_candidate")
            if isinstance(nested,dict):
                c=_normalise(nested,value)
                if c and c["event_id"] not in seen: seen.add(c["event_id"]);out.append(c)
            if value.get("family")=="camera" and value.get("event_id"):
                c=_normalise(value,None)
                if c and c["event_id"] not in seen: seen.add(c["event_id"]);out.append(c)
            for key in ("metadata","editorial_metadata","director_metadata","plan_v3"):
                sub=value.get(key)
                if isinstance(sub,dict): _extract(sub,out,seen)
        elif isinstance(value,(list,tuple)):
            for v in value: _extract(v,out,seen)
    if not isinstance(story_motion,dict) or not isinstance(story_motion.get("events"),list) or not isinstance(item,dict): return story_motion
    src=_range(item)
    if src is None: return story_motion
    window=_output_window(item)
    if window is None: return story_motion
    output_start,output_duration,source_in,source_out=window
    if output_duration<=0 or source_out<=source_in: return story_motion
    candidates=[]; seen=set(); _extract(item,candidates,seen); _extract(candidate_pool,candidates,seen)
    if not candidates: return story_motion
    native=story_motion["events"]; selected={}; statuses=[]
    for c in candidates:
        # The producer event is on output timeline. Convert it to clip-local, then back to source media seconds.
        # Any event crossing a clip boundary is ambiguous and is ignored.
        if c["start_s"] < output_start-0.025 or c["end_s"] > output_start+output_duration+0.025:
            statuses.append({"event_id":c["event_id"],"status":"candidate_outside_item_output_window"}); continue
        l0=max(0.0,c["start_s"]-output_start); l1=min(output_duration,c["end_s"]-output_start)
        if l1<=l0: continue
        ratio=(source_out-source_in)/output_duration
        source_a=source_in+l0*ratio; source_b=source_in+l1*ratio
        matches=[]
        for ev in native:
            if not isinstance(ev,dict): continue
            action=None
            for key in ("action","transform","kind","type","motion"):
                value=ev.get(key)
                if isinstance(value,str) and value.strip().lower() in ("punch_in","push","snap_zoom","pull_back"):
                    action="punch_in" if value.strip().lower()=="push" else value.strip().lower(); break
            if action!=c["transform"]: continue
            t=ev.get("source_time_seconds"); d=ev.get("duration_seconds")
            if isinstance(t,bool) or isinstance(d,bool) or not isinstance(t,(int,float)) or not isinstance(d,(int,float)): continue
            t,d=float(t),float(d)
            if not (_pv15_math.isfinite(t) and _pv15_math.isfinite(d) and d>0 and t>=source_a-0.12 and t<=source_b+0.12 and t>=source_in-1e-6 and t<source_out-1e-6 and t+d<=source_out+0.05): continue
            if c.get("cue"):
                vals=[_norm(ev.get(k)) for k in ("cue_text","matched_phrase","cue","text") if isinstance(ev.get(k),str) and _norm(ev.get(k))]
                cue=_norm(c["cue"])
                if not vals or not any(cue in v or v in cue for v in vals): continue
            matches.append((ev,t,d))
        if len(matches)!=1:
            statuses.append({"event_id":c["event_id"],"status":"no_unique_time_aligned_native_event","native_matches":len(matches),"resolved_source_interval_s":[round(source_a,6),round(source_b,6)]}); continue
        ev,t,d=matches[0]
        digest=_pv15_hashlib.sha256(_pv15_json.dumps(ev,sort_keys=True,ensure_ascii=False,separators=(",",":"),default=str).encode()).hexdigest()
        selected[digest]={"candidate_event_id":c["event_id"],"native_transform":c["transform"],"native_source_time_seconds":t,"native_cut_local_time_seconds":round(t-source_in,6),"native_duration_seconds":d,"native_event_sha256":digest,"resolved_output_interval_s":[round(c["start_s"],6),round(c["end_s"],6)],"resolved_source_interval_s":[round(source_a,6),round(source_b,6)],"time_transform":"source_s = item.source_in + (candidate_output_s - item_output_start_s) * source_duration / item_output_duration","cue_match":bool(c.get("cue")),"native_fields_modified":False,"producer_schema":c["producer_family"]}
    if not selected: return story_motion
    selected_intervals=[]
    for ev in native:
        raw=_pv15_json.dumps(ev,sort_keys=True,ensure_ascii=False,separators=(",",":"),default=str).encode(); digest=_pv15_hashlib.sha256(raw).hexdigest()
        if digest in selected:
            t=ev.get("source_time_seconds"); d=ev.get("duration_seconds")
            if isinstance(t,(int,float)) and not isinstance(t,bool) and isinstance(d,(int,float)) and not isinstance(d,bool): selected_intervals.append((float(t),float(t)+float(d)))
    kept=[]; suppressed=[]
    for ev in native:
        raw=_pv15_json.dumps(ev,sort_keys=True,ensure_ascii=False,separators=(",",":"),default=str).encode(); digest=_pv15_hashlib.sha256(raw).hexdigest()
        if digest in selected: kept.append(_pv15_copy.deepcopy(ev)); continue
        action=None
        for key in ("action","transform","kind","type","motion"):
            value=ev.get(key) if isinstance(ev,dict) else None
            if isinstance(value,str) and value.strip().lower() in ("punch_in","push","snap_zoom","pull_back"):
                action="punch_in" if value.strip().lower()=="push" else value.strip().lower(); break
        t=ev.get("source_time_seconds") if isinstance(ev,dict) else None; d=ev.get("duration_seconds") if isinstance(ev,dict) else None
        if action is None or isinstance(t,bool) or isinstance(d,bool) or not isinstance(t,(int,float)) or not isinstance(d,(int,float)):
            kept.append(_pv15_copy.deepcopy(ev)); continue
        conflict=False; end=float(t)+float(d)
        for ss,se in selected_intervals:
            overlap=max(0.0,min(end,se)-max(float(t),ss)); shorter=min(end-float(t),se-ss)
            if shorter>0 and overlap+1e-9>=0.5*shorter: conflict=True; break
        if conflict: suppressed.append(digest)
        else: kept.append(_pv15_copy.deepcopy(ev))
    new_plan=_pv15_copy.deepcopy(story_motion); new_plan["events"]=kept
    report={"status":"matched_native_events","matched_candidate_count":len(selected),"matches":list(selected.values()),"candidate_status":statuses,"native_event_count_before":len(native),"native_event_count_after":len(kept),"suppressed_conflicting_native_event_count":len(suppressed),"suppressed_event_sha256":suppressed,"native_trajectory_duration_easing_scale_unchanged":True,"unrelated_native_events_preserved":True,"new_native_events_created":0,"overlay_punch_ins_created":0,"time_contract":"producer output-timeline interval -> item output window -> source media interval; matched native source-time event fields are unchanged"}
    item["_plan_v3_native_intent_runtime_v1_5"]=_pv15_copy.deepcopy(report)
    print("[PLAN_V3_NATIVE_INTENT_V1_5] "+_pv15_json.dumps({"status":report["status"],"matched_candidate_count":len(selected),"native_event_count_after":len(kept),"suppressed_conflicts":len(suppressed)},sort_keys=True),flush=True)
    return new_plan
# === PLAN_V3_NATIVE_PRODUCER_SCHEMA_TIMELINE_BRIDGE_V1_5: END ===

