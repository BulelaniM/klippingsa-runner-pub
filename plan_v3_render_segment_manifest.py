"""Plan V3 renderer-side segment manifest and QA timeline mapping.

Pure Python helpers used by the development-only renderer integration patch.
The manifest describes successful rendered parts and their scheduled output
intervals. It maps QA output timestamps back to clip occurrences without
inventing source intervals or claiming frame-exact source timing through
crossfades or clip-tail adjustments.
"""
from __future__ import annotations

import json
import math
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Mapping, Sequence

ENGINE_ID = "plan_v3_render_segment_manifest_v1"
SCHEMA_VERSION = 1


def finite_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    n = float(value)
    return n if math.isfinite(n) else None


def _norm(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


def _num_from_mapping(obj: Mapping[str, Any], aliases: set[str]) -> tuple[float | None, str | None]:
    normalized = {_norm(x) for x in aliases}
    for key, value in obj.items():
        if _norm(key) in normalized:
            n = finite_number(value)
            if n is not None and n >= 0:
                return n, str(key)
    return None, None


def explicit_aspect(item: Mapping[str, Any]) -> tuple[float | None, str | None]:
    aspect_aliases = {"source_aspect_ratio", "sourceAspectRatio", "aspect_ratio", "aspectRatio", "display_aspect_ratio"}
    for key, value in item.items():
        if _norm(key) not in {_norm(x) for x in aspect_aliases}:
            continue
        n = finite_number(value)
        if n is not None and 0.1 <= n <= 10:
            return round(n, 6), str(key)
        if isinstance(value, str):
            m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*[:/]\s*(\d+(?:\.\d+)?)\s*", value)
            if m and float(m.group(2)) > 0:
                ratio = float(m.group(1)) / float(m.group(2))
                if 0.1 <= ratio <= 10:
                    return round(ratio, 6), str(key)
    w, wk = _num_from_mapping(item, {"source_width", "sourceWidth", "width", "frame_width", "frameWidth"})
    h, hk = _num_from_mapping(item, {"source_height", "sourceHeight", "height", "frame_height", "frameHeight"})
    if w and h and h > 0 and 0.1 <= w / h <= 10:
        return round(w / h, 6), f"{wk}/{hk}"
    return None, None


def _source_span(item: Mapping[str, Any]) -> tuple[float | None, float | None, str]:
    # In this app's canonical saved/render item schema, s/e are source in/out
    # only for k=clip. They are never interpreted as output timeline points.
    if str(item.get("k", "")).lower() != "clip":
        return None, None, "not_a_clip_item"
    start = finite_number(item.get("s"))
    end = finite_number(item.get("e"))
    if start is None or end is None or start < 0 or end <= start:
        return None, None, "missing_or_invalid_explicit_source_s_e"
    return round(start, 6), round(end, 6), "saved_edl_clip_s_e"


def _simple_starts(durations: Sequence[float], smooth_enabled: bool, crossfade_seconds: float) -> list[float]:
    starts: list[float] = []
    cursor = 0.0
    n = len(durations)
    for i, duration in enumerate(durations):
        starts.append(round(cursor, 6))
        if i < n - 1 and smooth_enabled:
            cursor += max(0.0, duration - max(0.0, crossfade_seconds))
        else:
            cursor += duration
    return starts


def build_manifest(*, name: str, kind: str, pipeline_version: Any, output_file_name: str,
                   output_sha256: str, part_items: Sequence[Mapping[str, Any]],
                   part_durations: Sequence[Any], final_duration_s: Any,
                   planned_duration_s: Any, smooth_enabled: bool,
                   smooth_info: Mapping[str, Any] | None = None,
                   join_specs: Sequence[Mapping[str, Any]] | None = None,
                   transition_planner: Any = None, config: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Build manifest rows from the successful parts actually concatenated.

    Segment boundaries use the same transition planner's cumulative start
    calculation used by the render path where available. Crossfades may make
    adjacent segment intervals overlap. Source s/e values stay separate from
    output start/end values.
    """
    warnings: list[str] = []
    final_duration = finite_number(final_duration_s)
    planned_duration = finite_number(planned_duration_s)
    raw_items = list(part_items)
    raw_durations = list(part_durations)
    if len(raw_durations) != len(raw_items):
        warnings.append("part item/duration count mismatch; manifest only maps paired leading rows")
    count = min(len(raw_items), len(raw_durations))
    # Keep positional correspondence. Once a duration is missing, later cumulative
    # output positions cannot be trusted, so stop rather than shifting rows.
    durations: list[float] = []
    items: list[Mapping[str, Any]] = []
    for i in range(count):
        n = finite_number(raw_durations[i])
        if n is None or n <= 0:
            warnings.append(f"part duration {i} is missing/invalid; later output timing is unknown and was held")
            break
        durations.append(n)
        items.append(raw_items[i])
    count = len(durations)
    smooth = dict(smooth_info or {})
    joins = list(join_specs or [])
    xf = finite_number(smooth.get("crossfade_seconds"))
    if xf is None:
        xf = finite_number((config or {}).get("join_audio_crossfade_seconds"))
    if xf is None:
        xf = 0.05
    starts: list[float] | None = None
    positioning_method = "cumulative_measured_part_durations"
    if smooth_enabled and transition_planner is not None and joins:
        try:
            starts = [float(transition_planner.cumulative_part_start(durations, joins, i)) for i in range(count)]
            if any(not math.isfinite(x) or x < 0 for x in starts):
                raise ValueError("transition planner returned invalid segment start")
            positioning_method = "transition_planner_cumulative_part_start"
        except Exception as exc:
            warnings.append("transition planner start mapping failed; used cumulative crossfade fallback (" + type(exc).__name__ + ")")
    if starts is None:
        starts = _simple_starts(durations, bool(smooth_enabled), xf)
        if smooth_enabled:
            positioning_method = "smooth_crossfade_schedule_fallback"

    segments: list[dict[str, Any]] = []
    for i, (item, part_duration, out_start) in enumerate(zip(items, durations, starts)):
        if not isinstance(item, Mapping):
            item = {}
        raw_end = out_start + part_duration
        if final_duration is not None and final_duration > 0:
            out_end = min(raw_end, final_duration)
        else:
            out_end = raw_end
        if out_end <= out_start + 1e-6:
            warnings.append(f"segment {i} falls outside final output duration and was omitted")
            continue
        source_in, source_out, source_basis = _source_span(item)
        source_duration = round(source_out - source_in, 6) if source_in is not None and source_out is not None else None
        rendered_source_duration_delta = round(part_duration - source_duration, 6) if source_duration is not None else None
        aspect, aspect_basis = explicit_aspect(item)
        mid = str(item.get("mid")) if item.get("mid") is not None else None
        vid = str(item.get("vid")) if item.get("vid") is not None else None
        item_kind = str(item.get("k", "unknown"))
        segment_id = f"{name}:{len(segments) + 1:03d}:{mid or vid or item_kind}"
        mapping_confidence = "clip_identity_and_source_span_explicit" if source_in is not None else "output_interval_only_source_span_unknown"
        if source_duration is not None and abs(part_duration - source_duration) > 0.75:
            mapping_confidence = "clip_identity_and_source_span_explicit_but_rendered_duration_differs; source-time correspondence needs review"
        segment = {
            "segment_id": segment_id,
            "segment_index": i + 1,
            "item_kind": item_kind,
            "clip_occurrence_id": mid,
            "source_id": vid,
            "chapter": str(item.get("chapter"))[:160] if item.get("chapter") is not None else None,
            "role": str(item.get("role"))[:100] if item.get("role") is not None else None,
            "output_start_s": round(float(out_start), 6),
            "output_end_s": round(float(out_end), 6),
            "output_interval_basis": positioning_method,
            "output_interval_is_schedule_derived": True,
            "source_start_s": source_in,
            "source_end_s": source_out,
            "source_duration_s": source_duration,
            "source_interval_basis": source_basis,
            "rendered_part_duration_s": round(part_duration, 6),
            "source_to_output_duration_delta_s": rendered_source_duration_delta,
            "source_aspect_ratio": aspect,
            "source_aspect_basis": aspect_basis,
            "source_time_correspondence": mapping_confidence,
            "visual_logo_evidence_available": False,
            "crop_or_trim_applied_by_this_manifest": False,
        }
        segments.append(segment)
    consistency = None
    if final_duration is not None and planned_duration is not None:
        consistency = abs(final_duration - planned_duration) <= max(3.0, planned_duration * 0.03)
        if not consistency:
            warnings.append("final duration differs from render plan outside existing render tolerance")
    if count == 0:
        status = "BLOCKED_NO_VALID_RENDERED_PARTS"
    elif final_duration is None or final_duration <= 0:
        status = "BLOCKED_FINAL_DURATION_MISSING"
    elif consistency is False:
        status = "REVIEW_FINAL_DURATION_DELTA"
    else:
        status = "PASS_RENDER_SEGMENT_MAP_CREATED"
    return {
        "manifest_type": ENGINE_ID,
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "output_name": str(name),
        "output_file_name": _basename_portable(output_file_name),
        "output_kind": str(kind),
        "pipeline_version": pipeline_version,
        "output_sha256": str(output_sha256),
        "planned_output_duration_s": round(planned_duration, 6) if planned_duration is not None else None,
        "actual_output_duration_s": round(final_duration, 6) if final_duration is not None else None,
        "duration_consistent_with_existing_render_tolerance": consistency,
        "segment_count": len(segments),
        "timing_basis": "successful rendered parts + per-part durations + renderer join schedule; not framewise optical source tracking",
        "transitions_may_create_overlapping_output_intervals": bool(smooth_enabled),
        "segments": segments,
        "warnings": warnings,
        "release_approved": False,
    }


def _basename_portable(value: Any) -> str:
    return str(value or "").replace("\\", "/").rsplit("/", 1)[-1]


def manifest_matches(path: Path | str, output_name: str, final_path: Path | str, output_sha256: str) -> bool:
    try:
        p = Path(path)
        if not p.is_file():
            return False
        data = json.loads(p.read_text(encoding="utf-8-sig"))
        return (
            isinstance(data, dict)
            and data.get("manifest_type") == ENGINE_ID
            and data.get("schema_version") == SCHEMA_VERSION
            and data.get("status") == "PASS_RENDER_SEGMENT_MAP_CREATED"
            and data.get("output_name") == str(output_name)
            and data.get("output_file_name") == _basename_portable(final_path)
            and bool(output_sha256)
            and data.get("output_sha256") == str(output_sha256)
            and isinstance(data.get("segments"), list)
            and len(data.get("segments")) == int(data.get("segment_count", -1))
        )
    except (OSError, ValueError, TypeError):
        return False


def _get_sections(qa: Mapping[str, Any]) -> list[Any]:
    sections = qa.get("ui_dominant_sections")
    if isinstance(sections, list):
        return sections
    visual = qa.get("visual_analysis")
    if isinstance(visual, Mapping) and isinstance(visual.get("ui_dominant_sections"), list):
        return list(visual["ui_dominant_sections"])
    return []


_OUTPUT_START_KEYS = {"output_start_s", "output_start_seconds", "timeline_start_s", "timeline_start_seconds", "start_s", "start_seconds", "output_start", "timeline_start", "start", "begin", "t0", "timestamp_s"}
_OUTPUT_END_KEYS = {"output_end_s", "output_end_seconds", "timeline_end_s", "timeline_end_seconds", "end_s", "end_seconds", "output_end", "timeline_end", "end", "finish", "stop", "t1"}
_DURATION_KEYS = {"duration_s", "duration_seconds", "duration", "length_s", "length_seconds"}


def _explicit_output_interval(section: Mapping[str, Any]) -> tuple[float, float, dict[str, str]] | None:
    start, start_key = _num_from_mapping(section, _OUTPUT_START_KEYS)
    end, end_key = _num_from_mapping(section, _OUTPUT_END_KEYS)
    duration, duration_key = _num_from_mapping(section, _DURATION_KEYS)
    if start is not None and end is None and duration is not None and duration > 0:
        end = start + duration
        end_key = str(duration_key) + " + " + str(start_key)
    if start is None or end is None or end <= start:
        return None
    return start, end, {"start_key": str(start_key), "end_key": str(end_key)}


def _collision_times(qa: Mapping[str, Any]) -> list[tuple[float, str]]:
    candidates: list[Any] = []
    visual = qa.get("visual_analysis")
    if isinstance(visual, Mapping):
        subs = visual.get("embedded_subtitles")
        if isinstance(subs, Mapping) and isinstance(subs.get("collision_timestamps"), list):
            candidates.extend(subs["collision_timestamps"])
    if isinstance(qa.get("collision_timestamps"), list):
        candidates.extend(qa["collision_timestamps"])
    result: list[tuple[float, str]] = []
    seen: set[float] = set()
    time_keys = {"output_time_s", "timestamp_s", "time_s", "timestamp", "time", "t", "at_s"}
    for value in candidates:
        n = finite_number(value)
        key = "numeric_value"
        if isinstance(value, Mapping):
            n, key = _num_from_mapping(value, time_keys)
            key = str(key or "unknown")
        if n is not None and n >= 0 and n not in seen:
            seen.add(n)
            result.append((n, key))
    return sorted(result)


def map_qa_to_manifest(qa: Mapping[str, Any], manifest_path: Path | str) -> dict[str, Any]:
    """Map explicit QA output-time intervals/points to render segment occurrences.

    This creates a separate mapping report. It never mutates or reclassifies QA.
    """
    path = Path(manifest_path)
    if not path.is_file():
        return {"mapping_type": "plan_v3_render_qa_timeline_map_v1", "status": "BLOCKED_MANIFEST_MISSING", "mapped_ui_sections": [], "unmapped_ui_sections": [], "mapped_collision_points": [], "warnings": ["render segment manifest does not exist"], "canonical_qa_modified": False, "release_approved": False}
    try:
        manifest = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        return {"mapping_type": "plan_v3_render_qa_timeline_map_v1", "status": "BLOCKED_MANIFEST_INVALID", "mapped_ui_sections": [], "unmapped_ui_sections": [], "mapped_collision_points": [], "warnings": [type(exc).__name__], "canonical_qa_modified": False, "release_approved": False}
    segments = manifest.get("segments") if isinstance(manifest, dict) else None
    if not isinstance(manifest, dict) or manifest.get("manifest_type") != ENGINE_ID or not isinstance(segments, list):
        return {"mapping_type": "plan_v3_render_qa_timeline_map_v1", "status": "BLOCKED_MANIFEST_SCHEMA", "mapped_ui_sections": [], "unmapped_ui_sections": [], "mapped_collision_points": [], "warnings": ["manifest type/schema mismatch"], "canonical_qa_modified": False, "release_approved": False}
    mapped_sections: list[dict[str, Any]] = []
    unmapped_sections: list[dict[str, Any]] = []
    for index, section in enumerate(_get_sections(qa)):
        if not isinstance(section, Mapping):
            unmapped_sections.append({"section_index": index, "reason": "section is not an object"})
            continue
        interval = _explicit_output_interval(section)
        if not interval:
            keys = [str(k) for k in section.keys() if re.search(r"start|end|time|duration|begin|finish|stop", str(k), re.I)][:30]
            unmapped_sections.append({"section_index": index, "available_timing_keys": keys, "reason": "no explicit output interval found; source intervals are not used as output timing"})
            continue
        start, end, timing_keys = interval
        matches = []
        for seg in segments:
            seg_start = finite_number(seg.get("output_start_s")) if isinstance(seg, Mapping) else None
            seg_end = finite_number(seg.get("output_end_s")) if isinstance(seg, Mapping) else None
            if seg_start is None or seg_end is None or seg_end <= seg_start:
                continue
            overlap = max(0.0, min(end, seg_end) - max(start, seg_start))
            if overlap > 0:
                matches.append({"segment_id": seg.get("segment_id"), "segment_index": seg.get("segment_index"), "source_id": seg.get("source_id"), "clip_occurrence_id": seg.get("clip_occurrence_id"), "source_start_s": seg.get("source_start_s"), "source_end_s": seg.get("source_end_s"), "overlap_s": round(overlap, 6)})
        row = {"section_index": index, "output_start_s": round(start, 6), "output_end_s": round(end, 6), "timing_keys": timing_keys, "segment_matches": matches}
        (mapped_sections if matches else unmapped_sections).append(row if matches else {**row, "reason": "interval does not overlap any manifest segment"})
    mapped_collisions: list[dict[str, Any]] = []
    unmatched_collisions: list[dict[str, Any]] = []
    for timestamp, time_key in _collision_times(qa):
        matches = []
        for seg in segments:
            if not isinstance(seg, Mapping):
                continue
            start = finite_number(seg.get("output_start_s")); end = finite_number(seg.get("output_end_s"))
            if start is None or end is None or not (start <= timestamp <= end):
                continue
            span = None
            src_start = finite_number(seg.get("source_start_s")); src_end = finite_number(seg.get("source_end_s"))
            out_dur = end - start
            src_dur = (src_end - src_start) if src_start is not None and src_end is not None else None
            source_estimate = None
            if src_dur is not None and src_dur > 0 and out_dur > 0 and seg.get("source_time_correspondence") == "clip_identity_and_source_span_explicit":
                source_estimate = round(src_start + min(1.0, max(0.0, (timestamp - start) / out_dur)) * src_dur, 3)
                span = "linear_fraction_of_saved_source_span; approximate near trims/crossfades"
            matches.append({"segment_id": seg.get("segment_id"), "segment_index": seg.get("segment_index"), "source_id": seg.get("source_id"), "clip_occurrence_id": seg.get("clip_occurrence_id"), "source_start_s": src_start, "source_end_s": src_end, "source_time_estimate_s": source_estimate, "source_time_estimate_basis": span, "output_start_s": start, "output_end_s": end})
        row = {"output_timestamp_s": round(timestamp, 6), "timestamp_field": time_key, "segment_matches": matches}
        (mapped_collisions if matches else unmatched_collisions).append(row if matches else {**row, "reason": "timestamp is outside all manifest intervals"})
    status = "PASS_QA_TIMELINE_MAPPED" if mapped_sections or mapped_collisions else "PASS_MANIFEST_PRESENT_NO_EXPLICIT_QA_TIME_MATCHES"
    return {
        "mapping_type": "plan_v3_render_qa_timeline_map_v1",
        "status": status,
        "manifest_path_name": path.name,
        "manifest_sha256": None,
        "output_name": manifest.get("output_name"),
        "output_sha256": manifest.get("output_sha256"),
        "canonical_qa_status": qa.get("status"),
        "canonical_qa_modified": False,
        "mapped_ui_section_count": len(mapped_sections),
        "unmapped_ui_section_count": len(unmapped_sections),
        "mapped_collision_point_count": len(mapped_collisions),
        "unmatched_collision_point_count": len(unmatched_collisions),
        "mapped_ui_sections": mapped_sections,
        "unmapped_ui_sections": unmapped_sections,
        "mapped_collision_points": mapped_collisions,
        "unmatched_collision_points": unmatched_collisions,
        "warnings": ["QA time-to-source values are clip-identity mappings; derived source timestamp estimates are approximate where clip tails/crossfades may differ."],
        "release_approved": False,
    }


def build_logo_evidence_intake(manifest: Mapping[str, Any]) -> dict[str, Any]:
    segments = manifest.get("segments") if isinstance(manifest.get("segments"), list) else []
    clips = []
    for segment in segments:
        if not isinstance(segment, Mapping) or segment.get("item_kind") != "clip":
            continue
        clips.append({
            "segment_id": segment.get("segment_id"),
            "source_id": segment.get("source_id"),
            "clip_occurrence_id": segment.get("clip_occurrence_id"),
            "source_start_s": segment.get("source_start_s"),
            "source_end_s": segment.get("source_end_s"),
            "source_aspect_ratio": segment.get("source_aspect_ratio"),
            "status": "NEEDS_VISUAL_EVIDENCE",
            "decision": "KEEP_ORIGINAL_PENDING_VISUAL_EVIDENCE",
            "branding_candidates": [],
            "protected_boxes": [],
            "speech_intervals": [],
            "story_intervals": [],
            "required_evidence": ["time-localized logo/bumpers with confidence", "face boxes", "caption/subtitle boxes", "important object/text/disclaimer boxes", "source duration and aspect ratio"],
            "reason": "timeline identity is known but this integration did not inspect source pixels; no trim/crop should be applied from absence of evidence",
        })
    return {
        "intake_type": "plan_v3_adaptive_logo_evidence_intake_v1",
        "schema_version": 1,
        "output_name": manifest.get("output_name"),
        "output_sha256": manifest.get("output_sha256"),
        "status": "PASS_CONSERVATIVE_LOGO_EVIDENCE_INTAKE" if clips else "NO_CLIP_SEGMENTS_TO_PLAN",
        "clip_count": len(clips),
        "decision_engine_invoked": False,
        "visual_detection_invoked": False,
        "trims_applied": False,
        "crops_applied": False,
        "clips": clips,
        "release_approved": False,
    }


def write_json_atomic(path: Path | str, value: Mapping[str, Any]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, path)
    finally:
        try:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        except OSError:
            pass


def self_test() -> int:
    import unittest

    class T(unittest.TestCase):
        class FakeTransitionPlanner:
            @staticmethod
            def cumulative_part_start(durations, joins, index):
                cursor = 0.0
                for i in range(index):
                    join = joins[i] if i < len(joins) else {}
                    if join.get("mode") == "chapter_breath":
                        cursor += durations[i] + float(join.get("pause_seconds", 0.0))
                    else:
                        cursor += max(0.0, durations[i] - float(join.get("crossfade_seconds", 0.0)))
                return cursor

        def manifest(self, **overrides):
            args = dict(name="stamp_teaser", kind="short", pipeline_version="7.6.0", output_file_name="stamp_teaser.mp4", output_sha256="a" * 64,
                        part_items=[{"k":"clip","vid":"a","mid":"m1","s":10,"e":15}, {"k":"clip","vid":"b","mid":"m2","s":20,"e":27}, {"k":"clip","vid":"a","mid":"m3","s":30,"e":35}],
                        part_durations=[5,7,5], final_duration_s=17, planned_duration_s=17, smooth_enabled=False, smooth_info=None, join_specs=[], transition_planner=None, config={})
            args.update(overrides)
            return build_manifest(**args)

        def test_source_s_e_are_separate_from_output_times(self):
            m = self.manifest()
            self.assertEqual(m["segments"][0]["source_start_s"], 10)
            self.assertEqual(m["segments"][0]["output_start_s"], 0)
            self.assertEqual(m["segments"][1]["output_start_s"], 5)

        def test_repeated_sources_keep_distinct_occurrences(self):
            m = self.manifest()
            self.assertEqual([x["source_id"] for x in m["segments"]], ["a","b","a"])
            self.assertEqual([x["clip_occurrence_id"] for x in m["segments"]], ["m1","m2","m3"])
            self.assertNotEqual(m["segments"][0]["segment_id"], m["segments"][2]["segment_id"])

        def test_bool_time_rejected(self):
            m = self.manifest(part_items=[{"k":"clip","vid":"a","s":True,"e":5}], part_durations=[4], final_duration_s=4, planned_duration_s=4)
            self.assertIsNone(m["segments"][0]["source_start_s"])

        def test_invalid_source_span_is_not_invented(self):
            m = self.manifest(part_items=[{"k":"clip","vid":"a","s":8,"e":7}], part_durations=[4], final_duration_s=4, planned_duration_s=4)
            self.assertIsNone(m["segments"][0]["source_end_s"])

        def test_smooth_crossfade_schedule_overlaps(self):
            m = self.manifest(part_durations=[5,7,5], final_duration_s=16.5, planned_duration_s=16.5, smooth_enabled=True, smooth_info={"crossfade_seconds":0.25})
            self.assertEqual(m["segments"][1]["output_start_s"], 4.75)
            self.assertLess(m["segments"][0]["output_end_s"], 5.0 + 1e-6)
            self.assertEqual(m["transitions_may_create_overlapping_output_intervals"], True)

        def test_join_planner_used_when_available(self):
            joins=[{"mode":"chapter_breath","pause_seconds":0.2},{"mode":"crossfade","crossfade_seconds":0.1}]
            m=self.manifest(smooth_enabled=True,join_specs=joins,transition_planner=self.FakeTransitionPlanner())
            self.assertAlmostEqual(m["segments"][1]["output_start_s"],5.2)
            self.assertEqual(m["segments"][1]["output_interval_basis"],"transition_planner_cumulative_part_start")

        def test_duration_delta_warning(self):
            m=self.manifest(final_duration_s=30,planned_duration_s=17)
            self.assertEqual(m["status"],"REVIEW_FINAL_DURATION_DELTA")
            self.assertTrue(m["warnings"])

        def test_manifest_matches_hash_and_output_identity(self):
            with tempfile.TemporaryDirectory() as d:
                p=Path(d)/"map.json"
                m=self.manifest()
                p.write_text(json.dumps(m),encoding="utf-8")
                self.assertTrue(manifest_matches(p,"stamp_teaser", "stamp_teaser.mp4", "a"*64))
                self.assertFalse(manifest_matches(p,"wrong", "stamp_teaser.mp4", "a"*64))
                self.assertFalse(manifest_matches(p,"stamp_teaser", "stamp_teaser.mp4", "b"*64))

        def test_missing_manifest_does_not_pass_cache(self):
            self.assertFalse(manifest_matches("no-such-manifest.json","a","a.mp4","x"))

        def test_ui_section_mapped_from_explicit_output_time(self):
            m=self.manifest()
            qa={"status":"critical_failure","ui_dominant_sections":[{"start_s":5.5,"end_s":8.0,"duration":2.5}]}
            with tempfile.TemporaryDirectory() as d:
                p=Path(d)/"m.json"; p.write_text(json.dumps(m),encoding="utf-8")
                result=map_qa_to_manifest(qa,p)
            self.assertEqual(result["mapped_ui_section_count"],1)
            self.assertEqual(result["mapped_ui_sections"][0]["segment_matches"][0]["source_id"],"b")
            self.assertEqual(result["canonical_qa_status"],"critical_failure")

        def test_source_intervals_never_map_as_output_times(self):
            m=self.manifest()
            qa={"ui_dominant_sections":[{"s":20,"e":27,"duration":7}]}
            with tempfile.TemporaryDirectory() as d:
                p=Path(d)/"m.json"; p.write_text(json.dumps(m),encoding="utf-8")
                result=map_qa_to_manifest(qa,p)
            self.assertEqual(result["mapped_ui_section_count"],0)
            self.assertEqual(result["unmapped_ui_section_count"],1)

        def test_collision_timestamp_maps_to_segment_source_id(self):
            m=self.manifest()
            qa={"visual_analysis":{"embedded_subtitles":{"collision_timestamps":[5.5,8.0]}}}
            with tempfile.TemporaryDirectory() as d:
                p=Path(d)/"m.json"; p.write_text(json.dumps(m),encoding="utf-8")
                result=map_qa_to_manifest(qa,p)
            self.assertEqual(result["mapped_collision_point_count"],2)
            self.assertEqual(result["mapped_collision_points"][0]["segment_matches"][0]["source_id"],"b")

        def test_collision_on_crossfade_can_map_multiple_segments(self):
            m=self.manifest(part_durations=[5,7,5],final_duration_s=16.5,planned_duration_s=16.5,smooth_enabled=True,smooth_info={"crossfade_seconds":0.25})
            qa={"visual_analysis":{"embedded_subtitles":{"collision_timestamps":[4.9]}}}
            with tempfile.TemporaryDirectory() as d:
                p=Path(d)/"m.json"; p.write_text(json.dumps(m),encoding="utf-8")
                result=map_qa_to_manifest(qa,p)
            self.assertEqual(len(result["mapped_collision_points"][0]["segment_matches"]),2)

        def test_collision_time_outside_output_unmatched(self):
            m=self.manifest()
            qa={"visual_analysis":{"embedded_subtitles":{"collision_timestamps":[25]}}}
            with tempfile.TemporaryDirectory() as d:
                p=Path(d)/"m.json"; p.write_text(json.dumps(m),encoding="utf-8")
                result=map_qa_to_manifest(qa,p)
            self.assertEqual(result["unmatched_collision_point_count"],1)

        def test_no_logo_visual_evidence_means_keep_original(self):
            m=self.manifest()
            intake=build_logo_evidence_intake(m)
            self.assertEqual(intake["clip_count"],3)
            self.assertTrue(all(x["decision"]=="KEEP_ORIGINAL_PENDING_VISUAL_EVIDENCE" for x in intake["clips"]))
            self.assertFalse(intake["trims_applied"])
            self.assertFalse(intake["crops_applied"])

        def test_explicit_aspect_ratio_read(self):
            m=self.manifest(part_items=[{"k":"clip","vid":"a","s":1,"e":5,"aspect_ratio":"16:9"}],part_durations=[4],final_duration_s=4,planned_duration_s=4)
            self.assertAlmostEqual(m["segments"][0]["source_aspect_ratio"],16/9,places=5)

        def test_aspect_ratio_not_guessed_if_absent(self):
            m=self.manifest()
            self.assertTrue(all(x["source_aspect_ratio"] is None for x in m["segments"]))

        def test_manifest_outputs_no_absolute_project_path(self):
            m=self.manifest(output_file_name=r"C:\Users\secret\out.mp4")
            self.assertEqual(m["output_file_name"],"out.mp4")
            self.assertNotIn("C:\\Users",json.dumps(m))

        def test_manifest_rows_match_item_duration_count(self):
            m=self.manifest(part_items=[{"k":"clip","vid":"a","s":1,"e":5},{"k":"clip","vid":"b","s":2,"e":3}],part_durations=[4],final_duration_s=4,planned_duration_s=4)
            self.assertEqual(m["segment_count"],1)
            self.assertTrue(any("count mismatch" in w for w in m["warnings"]))

        def test_bad_duration_row_does_not_create_false_interval(self):
            m=self.manifest(part_durations=[False,7,5],final_duration_s=12,planned_duration_s=12)
            self.assertEqual(m["segment_count"],0)
            self.assertTrue(any("duration" in w for w in m["warnings"]))

        def test_canonical_qa_is_never_changed(self):
            m=self.manifest()
            qa={"status":"critical_failure","ui_dominant_sections":[]}
            before=json.dumps(qa,sort_keys=True)
            with tempfile.TemporaryDirectory() as d:
                p=Path(d)/"m.json"; p.write_text(json.dumps(m),encoding="utf-8")
                mapping=map_qa_to_manifest(qa,p)
            self.assertEqual(json.dumps(qa,sort_keys=True),before)
            self.assertFalse(mapping["canonical_qa_modified"])

        def test_atomic_json_writer(self):
            with tempfile.TemporaryDirectory() as d:
                p=Path(d)/"nested"/"manifest.json"
                write_json_atomic(p,self.manifest())
                self.assertEqual(json.loads(p.read_text(encoding="utf-8"))["schema_version"],1)

        def test_empty_parts_block(self):
            m=self.manifest(part_items=[],part_durations=[],final_duration_s=0,planned_duration_s=0)
            self.assertEqual(m["status"],"BLOCKED_NO_VALID_RENDERED_PARTS")

        def test_duration_boolean_rejected(self):
            self.assertIsNone(finite_number(True))

        def test_different_source_identity_never_merged(self):
            m=self.manifest()
            self.assertEqual(len({s["segment_id"] for s in m["segments"]}),3)

        def test_source_mapping_confidence_warns_duration_delta(self):
            m=self.manifest(part_durations=[6,7,5])
            self.assertIn("differs",m["segments"][0]["source_time_correspondence"])

        def test_missing_sections_not_fabricated(self):
            m=self.manifest()
            with tempfile.TemporaryDirectory() as d:
                p=Path(d)/"m.json"; p.write_text(json.dumps(m),encoding="utf-8")
                result=map_qa_to_manifest({"status":"critical_failure"},p)
            self.assertEqual(result["mapped_ui_section_count"],0)
            self.assertEqual(result["mapped_collision_point_count"],0)

        def test_timestamps_as_objects(self):
            m=self.manifest()
            with tempfile.TemporaryDirectory() as d:
                p=Path(d)/"m.json"; p.write_text(json.dumps(m),encoding="utf-8")
                result=map_qa_to_manifest({"collision_timestamps":[{"time_s":6.5}]},p)
            self.assertEqual(result["mapped_collision_point_count"],1)

        def test_output_interval_end_is_clamped_to_actual_duration(self):
            m=self.manifest(part_durations=[8,7,5],final_duration_s=17,planned_duration_s=20)
            self.assertLessEqual(max(x["output_end_s"] for x in m["segments"]),17)

        def test_segment_duration_source_mapping_does_not_claim_exact_when_delta_large(self):
            m=self.manifest(part_durations=[6,7,5])
            self.assertIn("needs review",m["segments"][0]["source_time_correspondence"])

        def test_unknown_item_keeps_output_interval_only(self):
            m=self.manifest(part_items=[{"k":"card","text":"A card"}],part_durations=[2],final_duration_s=2,planned_duration_s=2)
            seg=m["segments"][0]
            self.assertEqual(seg["item_kind"],"card")
            self.assertIsNone(seg["source_start_s"])

        def test_manifest_schema_stays_version_one(self):
            self.assertEqual(self.manifest()["schema_version"],SCHEMA_VERSION)

    suite = unittest.defaultTestLoader.loadTestsFromTestCase(T)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    print(f"SELF_TEST_RESULT={result.testsRun - len(result.failures) - len(result.errors)}/{result.testsRun}")
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    import sys
    if "--self-test" in sys.argv:
        raise SystemExit(self_test())
    print(json.dumps({"module": ENGINE_ID, "schema_version": SCHEMA_VERSION}, indent=2))
