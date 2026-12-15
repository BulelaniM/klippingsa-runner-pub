"""Plan V3 source-aware disposition for operator-confirmed source-authored disclaimers.

The helper does not analyze media pixels and never changes canonical QA JSON itself.
It is called by the short-form QA critical-collision branch and only demotes times
that map uniquely to an operator-attested source clip identity + a narrow offset within that exact clip occurrence.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import math
import os
import re
import shutil
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

ENGINE_ID = "plan_v3_source_text_disposition_v1_2"
POLICY_TYPE = "plan_v3_source_text_disclaimer_policy_v2"
MODULE_NAME = "plan_v3_source_text_disposition.py"
POLICY_RELATIVE = Path("work") / "experiments" / "plan_v3_editing_director" / "policies" / "source_text_disclaimer_policy_v2.json"
REPORT_RELATIVE = Path("work") / "experiments" / "plan_v3_editing_director" / "reports" / "cli_outputs"
BACKUP_RELATIVE = Path("work") / "experiments" / "plan_v3_editing_director" / "backups"
PROD_ROOT = Path(r"C:\Users\Bulel\sa_viral_bot")
EXPECTED_ROOT = Path(r"C:\Users\Bulel\sa_viral_bot_dev_planv2_gate_20261014_172223")
EXPECTED_CONFIG_SHA256 = "1b7491511b94e6bed9decb2a10fac82b7c96dc93dd519ee5f929aefac1373037"
EXPECTED_SOURCE_SHA256 = {
    "bot.py": "c64cfd07b496a58dd8ebf34b2c3e35bc0d88ba6acc4edf8d554d0e09ac66747e",
    "bot_editorial_pro.py": "3e977414a03cbf2691fb1ca37e12c44ae65abf9b4dc853ab8ea054410d0819ba",
}
IMPORT_BEGIN = "# PLAN_V3_SOURCE_TEXT_DISPOSITION_V1_2_IMPORT_BEGIN"
IMPORT_END = "# PLAN_V3_SOURCE_TEXT_DISPOSITION_V1_2_IMPORT_END"
PATCH_BEGIN = "# PLAN_V3_SOURCE_TEXT_DISPOSITION_V1_2_BEGIN"
PATCH_END = "# PLAN_V3_SOURCE_TEXT_DISPOSITION_V1_2_END"
MANIFEST_IMPORT = "import plan_v3_render_segment_manifest as _p3_render_segment_manifest"
COLLISION_APPEND = 'q["critical_failures"].append("possible caption/background text collision in short-form output: " + collision_note)'
EXPECTED_COLLISION_TIMES = [32.25, 33.0, 33.75]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp_name, path)
    finally:
        try:
            os.unlink(tmp_name)
        except FileNotFoundError:
            pass


def finite_number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number):
        return None
    return number


def normalize_collision_times(values: Sequence[Any]) -> list[float]:
    result: list[float] = []
    seen: set[float] = set()
    keys = ("output_time_s", "timestamp_s", "time_s", "timestamp", "time", "t", "at_s")
    for value in values if isinstance(values, (list, tuple)) else []:
        number = finite_number(value)
        if isinstance(value, Mapping):
            number = None
            for key in keys:
                if key in value:
                    number = finite_number(value[key])
                    if number is not None:
                        break
        if number is not None and number >= 0:
            rounded = round(number, 3)
            if rounded not in seen:
                seen.add(rounded)
                result.append(rounded)
    return sorted(result)


def qa_collision_times(qa: Mapping[str, Any]) -> list[float]:
    visual = qa.get("visual_analysis") if isinstance(qa, Mapping) else None
    subs = visual.get("embedded_subtitles") if isinstance(visual, Mapping) else None
    values = subs.get("collision_timestamps") if isinstance(subs, Mapping) else None
    if not isinstance(values, list):
        values = qa.get("collision_timestamps") if isinstance(qa, Mapping) else None
    return normalize_collision_times(values if isinstance(values, list) else [])


def _load_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"JSON root is not an object: {path.name}")
    return data


def _segment_matches_for_time(manifest: Mapping[str, Any], timestamp: float) -> list[dict[str, Any]]:
    matches = []
    for segment in manifest.get("segments", []) if isinstance(manifest.get("segments"), list) else []:
        if not isinstance(segment, Mapping):
            continue
        start = finite_number(segment.get("output_start_s"))
        end = finite_number(segment.get("output_end_s"))
        if start is None or end is None or end <= start:
            continue
        if start <= timestamp <= end:
            source_start = finite_number(segment.get("source_start_s"))
            source_end = finite_number(segment.get("source_end_s"))
            source_id = str(segment.get("source_id") or "").strip()
            correspondence = str(segment.get("source_time_correspondence") or "")
            delta = finite_number(segment.get("source_to_output_duration_delta_s"))
            source_estimate = None
            if (source_start is not None and source_end is not None and source_end > source_start
                    and correspondence == "clip_identity_and_source_span_explicit"
                    and (delta is None or abs(delta) <= 0.75)):
                ratio = min(1.0, max(0.0, (timestamp - start) / (end - start)))
                source_estimate = round(source_start + ratio * (source_end - source_start), 3)
            matches.append({
                "segment_id": segment.get("segment_id"),
                "segment_index": segment.get("segment_index"),
                "clip_occurrence_id": segment.get("clip_occurrence_id"),
                "source_id": source_id or None,
                "source_start_s": source_start,
                "source_end_s": source_end,
                "source_time_estimate_s": source_estimate,
                "source_time_correspondence": correspondence,
                "source_to_output_duration_delta_s": delta,
                "output_start_s": start,
                "output_end_s": end,
            })
    return matches


def _same_optional_number(left: Any, right: Any, tolerance: float = 0.001) -> bool:
    a = finite_number(left)
    b = finite_number(right)
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= tolerance


def build_operator_policy(qa: Mapping[str, Any], manifest: Mapping[str, Any], *, video_sha256: str,
                          qa_sha256: str, manifest_sha256: str, map_sha256: str,
                          output_name: str, created_at: str | None = None) -> dict[str, Any]:
    """Build a narrow attestation from source/clip identity plus output offset.

    The current manifest sometimes contains trustworthy output segment boundaries but
    deliberately does not assert a source-time mapping (for example when rendered and
    source durations differ). Do not invent source times. Instead, bind the finding to
    the same source ID, clip occurrence ID, source-span identity when known, and a small
    offset window relative to that occurrence's own output start.
    """
    times = qa_collision_times(qa)
    if times != EXPECTED_COLLISION_TIMES:
        raise ValueError(f"Expected the exact scoped collision times {EXPECTED_COLLISION_TIMES}, found {times}")
    if str(qa.get("status")) != "critical_failure":
        raise ValueError("Expected current canonical QA status critical_failure")
    critical = qa.get("critical_failures")
    if not isinstance(critical, list) or len(critical) != 1:
        raise ValueError("Expected one canonical critical failure; refusing broad policy generation")
    expected_phrase = "possible caption/background text collision in short-form output:"
    if not str(critical[0]).lower().startswith(expected_phrase):
        raise ValueError("The only critical failure is not the expected caption/background overlap")
    if str((qa.get("visual_analysis") or {}).get("embedded_subtitles", {}).get("collision_method")) != "large_saturated_background_text_overlap_v1":
        raise ValueError("Unexpected collision detector method; refusing policy generation")
    if str(manifest.get("manifest_type")) != "plan_v3_render_segment_manifest_v1":
        raise ValueError("Unexpected segment manifest type")
    if str(manifest.get("output_sha256")) != video_sha256:
        raise ValueError("Manifest does not identify the current MP4 hash")
    if str(manifest.get("status")) != "PASS_RENDER_SEGMENT_MAP_CREATED":
        raise ValueError("Segment manifest is not in a passing status")

    observations: list[dict[str, Any]] = []
    for timestamp in times:
        matches = _segment_matches_for_time(manifest, timestamp)
        if len(matches) != 1:
            raise ValueError(f"Collision at {timestamp:.2f}s maps to {len(matches)} segments; ambiguous overlaps are not exempted")
        segment = matches[0]
        source_id = str(segment.get("source_id") or "").strip()
        occurrence_id = str(segment.get("clip_occurrence_id") or "").strip()
        output_start = finite_number(segment.get("output_start_s"))
        output_end = finite_number(segment.get("output_end_s"))
        if not source_id or not occurrence_id:
            raise ValueError(f"Collision at {timestamp:.2f}s lacks a stable source ID or clip occurrence ID")
        if output_start is None or output_end is None or output_end <= output_start:
            raise ValueError(f"Collision at {timestamp:.2f}s has an invalid output segment interval")
        source_start = finite_number(segment.get("source_start_s"))
        source_end = finite_number(segment.get("source_end_s"))
        if (source_start is None) != (source_end is None) or (source_start is not None and source_end <= source_start):
            raise ValueError(f"Collision at {timestamp:.2f}s has an incomplete source-span identity")
        output_duration = output_end - output_start
        offset = timestamp - output_start
        window_start = round(max(0.0, offset - 0.5), 3)
        window_end = round(min(output_duration, offset + 0.5), 3)
        if window_end <= window_start:
            raise ValueError(f"Collision at {timestamp:.2f}s produced an empty clip-relative output window")
        observations.append({
            "timestamp": timestamp,
            "source_id": source_id,
            "clip_occurrence_id": occurrence_id,
            "source_start_s": source_start,
            "source_end_s": source_end,
            "segment_id": segment.get("segment_id"),
            "segment_index": segment.get("segment_index"),
            "output_start_s": output_start,
            "output_end_s": output_end,
            "output_duration_s": round(output_duration, 6),
            "offset": round(offset, 3),
            "window_start": window_start,
            "window_end": window_end,
        })

    observations.sort(key=lambda row: (row["source_id"], row["clip_occurrence_id"],
                                       str(row["source_start_s"]), str(row["source_end_s"]), row["window_start"]))
    merged: list[dict[str, Any]] = []
    for row in observations:
        identity = (row["source_id"], row["clip_occurrence_id"], row["source_start_s"], row["source_end_s"])
        if merged:
            prior = merged[-1]
            prior_identity = (prior["source_id"], prior["clip_occurrence_id"], prior["source_span_identity_start_s"], prior["source_span_identity_end_s"])
        else:
            prior = None
            prior_identity = None
        if prior is not None and identity == prior_identity and row["window_start"] <= prior["relative_output_offset_end_s"] + 0.001:
            prior["relative_output_offset_end_s"] = max(prior["relative_output_offset_end_s"], row["window_end"])
            prior["observed_output_timestamps_s"].append(row["timestamp"])
            prior["observed_clip_relative_offsets_s"].append(row["offset"])
            prior["initial_segment_ids"].append(row["segment_id"])
            prior["initial_segment_output_durations_s"].append(row["output_duration_s"])
        else:
            merged.append({
                "source_id": row["source_id"],
                "clip_occurrence_id": row["clip_occurrence_id"],
                "source_span_identity_start_s": row["source_start_s"],
                "source_span_identity_end_s": row["source_end_s"],
                "relative_output_offset_start_s": row["window_start"],
                "relative_output_offset_end_s": row["window_end"],
                "observed_output_timestamps_s": [row["timestamp"]],
                "observed_clip_relative_offsets_s": [row["offset"]],
                "initial_segment_ids": [row["segment_id"]],
                "initial_segment_output_durations_s": [row["output_duration_s"]],
            })
    rule_rows = []
    for row in merged:
        start = round(row["relative_output_offset_start_s"], 3)
        end = round(row["relative_output_offset_end_s"], 3)
        source_id = row["source_id"]
        occurrence_id = row["clip_occurrence_id"]
        rule_id = f"source-disclaimer-{source_id}-{occurrence_id}-{int(start * 1000)}-{int(end * 1000)}"
        durations = row["initial_segment_output_durations_s"]
        rule_rows.append({
            "rule_id": rule_id,
            "classification": "source_authored_disclaimer_text",
            "source_id": source_id,
            "clip_occurrence_id": occurrence_id,
            "source_span_identity_start_s": row["source_span_identity_start_s"],
            "source_span_identity_end_s": row["source_span_identity_end_s"],
            "relative_output_offset_start_s": start,
            "relative_output_offset_end_s": end,
            "initial_segment_output_duration_s": round(durations[0], 6),
            "max_segment_output_duration_delta_s": 0.75,
            "output_offset_match_tolerance_s": 0.05,
            "initial_segment_ids": row["initial_segment_ids"],
            "observed_output_timestamps_s": sorted(row["observed_output_timestamps_s"]),
            "observed_clip_relative_offsets_s": sorted(row["observed_clip_relative_offsets_s"]),
            "offset_window_method": "per-observation-plus-minus-0.5s-within-clip-output-interval; adjacent-windows-merged",
            "operator_attested": True,
            "rationale": "The operator confirms the source-authored full-screen disclaimer is present at these moments while project-generated captions are separately placed; source-time mapping was not inferred.",
            "blocking_effect": "only matching source/clip-occurrence-relative-offset findings become contextual flags",
            "visual_layer_ground_truth": False,
        })
    note = (
        "The operator confirms the broad full-screen disclaimer text at these flagged output moments was already present in the downloaded source video from its original creator; "
        "the project-generated captions are separately positioned at the bottom. The detector is a spatial candidate heuristic, not OCR or source-layer ground truth. "
        "Because the current manifest does not provide trustworthy source-time correspondence for these samples, rules are bound to source ID, clip occurrence identity, source-span identity when available, and a narrow clip-relative output-offset window; no source timestamps are invented."
    )
    return {
        "policy_type": POLICY_TYPE,
        "schema_version": 2,
        "engine": ENGINE_ID,
        "created_at": created_at or datetime.now().astimezone().isoformat(),
        "operator_attestation": {
            "attested": True,
            "scope": "only the source ID + exact clip occurrence + source-span identity (when available) + narrow clip-relative output-offset windows for the three operator-confirmed disclaimer samples; never a blanket source or time exemption",
            "rationale": note,
        },
        "initial_evidence": {
            "output_name": output_name,
            "output_sha256": video_sha256,
            "canonical_qa_sha256": qa_sha256,
            "segment_manifest_sha256": manifest_sha256,
            "qa_timeline_map_sha256": map_sha256,
            "collision_timestamps_s": times,
            "detector_method": "large_saturated_background_text_overlap_v1",
            "canonical_qa_modified_by_installer": False,
            "source_time_mapping_used": False,
        },
        "rules": rule_rows,
        "fail_closed": True,
        "release_approved": False,
    }


def classify_source_disclaimer_overlap(*, path: Path | str, qa: Mapping[str, Any],
                                       collision_times: Sequence[Any], root: Path | str) -> dict[str, Any]:
    """Match only the attested clip occurrence and a narrow offset within it.

    Source-time conversion is intentionally not used: this manifest may not support it.
    Unmatched, ambiguous, changed-span, or changed-duration occurrences remain blocking.
    """
    video_path = Path(path)
    project_root = Path(root)
    times = normalize_collision_times(collision_times)
    result: dict[str, Any] = {
        "engine": ENGINE_ID,
        "status": "NO_MATCH_BLOCKING",
        "matched": False,
        "matched_collision_times": [],
        "unmatched_collision_times": times,
        "matches": [],
        "policy_path_name": POLICY_RELATIVE.name,
        "canonical_qa_modified": False,
        "release_approved": False,
    }
    try:
        manifest_path = video_path.with_name(video_path.stem + "_segment_manifest.json")
        policy_path = project_root / POLICY_RELATIVE
        if not video_path.is_file() or not manifest_path.is_file() or not policy_path.is_file():
            result["reason"] = "video, matching segment manifest, or attested policy is missing"
            return result
        video_hash = sha256_file(video_path)
        manifest = _load_json(manifest_path)
        if str(manifest.get("output_sha256")) != video_hash:
            result["reason"] = "current render hash does not match its segment manifest"
            return result
        if str(manifest.get("manifest_type")) != "plan_v3_render_segment_manifest_v1":
            result["reason"] = "unexpected segment manifest type"
            return result
        policy = _load_json(policy_path)
        if (policy.get("policy_type") != POLICY_TYPE or policy.get("schema_version") != 2
                or policy.get("fail_closed") is not True or policy.get("release_approved") is not False):
            result["reason"] = "policy type/schema/release boundary is not accepted"
            return result
        attestation = policy.get("operator_attestation")
        rules = policy.get("rules")
        if not isinstance(attestation, Mapping) or attestation.get("attested") is not True or not isinstance(rules, list):
            result["reason"] = "policy lacks operator attestation or rules"
            return result
        matched = []
        unmatched = []
        for timestamp in times:
            segment_matches = _segment_matches_for_time(manifest, timestamp)
            if len(segment_matches) != 1:
                unmatched.append(timestamp)
                continue
            segment = segment_matches[0]
            source_id = str(segment.get("source_id") or "").strip()
            occurrence_id = str(segment.get("clip_occurrence_id") or "").strip()
            output_start = finite_number(segment.get("output_start_s"))
            output_end = finite_number(segment.get("output_end_s"))
            if not source_id or not occurrence_id or output_start is None or output_end is None or output_end <= output_start:
                unmatched.append(timestamp)
                continue
            current_duration = output_end - output_start
            offset = timestamp - output_start
            source_start = finite_number(segment.get("source_start_s"))
            source_end = finite_number(segment.get("source_end_s"))
            valid_rules = []
            for rule in rules:
                if not isinstance(rule, Mapping) or rule.get("operator_attested") is not True:
                    continue
                if str(rule.get("classification")) != "source_authored_disclaimer_text":
                    continue
                if str(rule.get("source_id")) != source_id or str(rule.get("clip_occurrence_id")) != occurrence_id:
                    continue
                if not _same_optional_number(source_start, rule.get("source_span_identity_start_s")) or not _same_optional_number(source_end, rule.get("source_span_identity_end_s")):
                    continue
                initial_duration = finite_number(rule.get("initial_segment_output_duration_s"))
                max_duration_delta = finite_number(rule.get("max_segment_output_duration_delta_s"))
                if initial_duration is None or max_duration_delta is None or abs(current_duration - initial_duration) > max_duration_delta:
                    continue
                r_start = finite_number(rule.get("relative_output_offset_start_s"))
                r_end = finite_number(rule.get("relative_output_offset_end_s"))
                tolerance = finite_number(rule.get("output_offset_match_tolerance_s")) or 0.0
                if r_start is not None and r_end is not None and r_end > r_start and (r_start - tolerance) <= offset <= (r_end + tolerance):
                    valid_rules.append(rule)
            if len(valid_rules) == 1:
                rule = valid_rules[0]
                matched.append({
                    "output_timestamp_s": timestamp,
                    "source_id": source_id,
                    "clip_occurrence_id": occurrence_id,
                    "clip_relative_output_offset_s": round(offset, 3),
                    "segment_id": segment.get("segment_id"),
                    "rule_id": rule.get("rule_id"),
                    "classification": "source_authored_disclaimer_text",
                })
            else:
                unmatched.append(timestamp)
        result.update({
            "status": "MATCHED_SOURCE_DISCLAIMER" if matched else "NO_MATCH_BLOCKING",
            "matched": bool(matched),
            "matched_collision_times": [x["output_timestamp_s"] for x in matched],
            "unmatched_collision_times": unmatched,
            "matches": matched,
            "output_sha256_verified": True,
            "canonical_qa_modified": False,
            "release_approved": False,
        })
        if not matched:
            result["reason"] = "none of the collision timestamps matched the attested source/clip-occurrence-relative-offset rule"
        elif unmatched:
            result["reason"] = "only matching source/clip-occurrence-relative-offset timestamps are contextualized; unmatched timestamps remain blocking"
        else:
            result["reason"] = "all current collision timestamps match the operator-attested source disclaimer occurrence/offset rule"
        return result
    except Exception as exc:
        result["reason"] = "fail-closed classification error: " + type(exc).__name__
        return result

def _patch_source_text(source_bytes: bytes, filename: str) -> bytes:
    # The collision-failure append is in bot.py's QA branch, not bot_editorial_pro.py.
    # Refuse to patch another module even if it happens to contain similar text.
    if Path(filename).name.casefold() != "bot.py":
        raise ValueError(f"{filename}: source-aware collision policy is restricted to bot.py's canonical QA branch")
    had_bom = source_bytes.startswith(b"\xef\xbb\xbf")
    source = source_bytes.decode("utf-8-sig")
    newline = "\r\n" if "\r\n" in source else "\n"
    normalized = source.replace("\r\n", "\n")
    if PATCH_BEGIN in normalized or IMPORT_BEGIN in normalized:
        if normalized.count(PATCH_BEGIN) == normalized.count(PATCH_END) == normalized.count(IMPORT_BEGIN) == normalized.count(IMPORT_END) == 1:
            return source_bytes
        raise ValueError(f"{filename}: partial source-text-disposition markers found")
    if normalized.count(MANIFEST_IMPORT) != 1:
        raise ValueError(f"{filename}: expected exactly one installed manifest-helper import")
    if normalized.count(COLLISION_APPEND) != 1:
        raise ValueError(f"{filename}: expected exactly one target collision-failure append")
    import_block = (
        IMPORT_BEGIN + "\n"
        + "import plan_v3_source_text_disposition as _p3_source_text_disposition\n"
        + IMPORT_END
    )
    normalized = normalized.replace(MANIFEST_IMPORT, MANIFEST_IMPORT + "\n" + import_block, 1)
    pattern = re.compile(r"^(?P<indent>[ \t]*)" + re.escape(COLLISION_APPEND) + r"[ \t]*$", re.M)
    replacement = '''<<INDENT>># PLAN_V3_SOURCE_TEXT_DISPOSITION_V1_2_BEGIN
<<INDENT>>_p3_source_disposition = _p3_source_text_disposition.classify_source_disclaimer_overlap(
<<INDENT>>    path=path, qa=q, collision_times=collision_times, root=ROOT)
<<INDENT>>q["source_text_collision_disposition"] = _p3_source_disposition
<<INDENT>>if _p3_source_disposition.get("matched_collision_times"):
<<INDENT>>    _p3_matched_times = _p3_source_disposition["matched_collision_times"]
<<INDENT>>    q["flags"].append(
<<INDENT>>        "operator-attested source-authored disclaimer text matched at "
<<INDENT>>        + ", ".join(f"{float(t):.2f}s" for t in _p3_matched_times)
<<INDENT>>        + "; spatial overlap heuristic alone does not establish generated-caption misplacement")
<<INDENT>>    _p3_unmatched_times = _p3_source_disposition.get("unmatched_collision_times") or []
<<INDENT>>    if _p3_unmatched_times:
<<INDENT>>        _p3_unmatched_note = ("caption-like text spatially overlaps a broad, large-font saturated text row at "
<<INDENT>>                             + ", ".join(f"{float(t):.2f}s" for t in _p3_unmatched_times[:8])
<<INDENT>>                             + "; inspect the flagged contact-sheet frames to confirm")
<<INDENT>>        q["critical_failures"].append("possible caption/background text collision in short-form output: " + _p3_unmatched_note)
<<INDENT>>else:
<<INDENT>>    q["critical_failures"].append("possible caption/background text collision in short-form output: " + collision_note)
<<INDENT>># PLAN_V3_SOURCE_TEXT_DISPOSITION_V1_2_END'''
    normalized, count = pattern.subn(lambda match: replacement.replace("<<INDENT>>", match.group("indent")), normalized, count=1)
    if count != 1:
        raise ValueError(f"{filename}: target collision branch patch was not unique")
    # Check exact marker count and Python syntax before committing any file.
    if any(normalized.count(marker) != 1 for marker in (PATCH_BEGIN, PATCH_END, IMPORT_BEGIN, IMPORT_END)):
        raise ValueError(f"{filename}: source markers are not unique after patch")
    ast.parse(normalized, filename=filename)
    encoded = normalized.replace("\n", newline).encode("utf-8")
    return (b"\xef\xbb\xbf" + encoded) if had_bom else encoded


def _safe_project_root(root: Path) -> None:
    resolved = root.resolve()
    expected = EXPECTED_ROOT.resolve()
    prod = PROD_ROOT.resolve()
    if os.name == "nt":
        equal = lambda a, b: str(a).casefold() == str(b).casefold()
        beneath = lambda a, b: str(a).casefold().startswith(str(b).rstrip("\\/").casefold() + os.sep.casefold())
    else:
        equal = lambda a, b: str(a) == str(b)
        beneath = lambda a, b: str(a).startswith(str(b).rstrip("/\\") + os.sep)
    if not equal(resolved, expected):
        raise ValueError(f"project root mismatch: expected {expected}, got {resolved}")
    if equal(resolved, prod) or beneath(resolved, prod):
        raise ValueError("production tree is prohibited")


def _check_config(root: Path) -> str:
    config = root / "config.json"
    digest = sha256_file(config)
    if digest != EXPECTED_CONFIG_SHA256:
        raise ValueError(f"pinned config SHA-256 mismatch: {digest}")
    data = _load_json(config)
    if data.get("upload") is not False or data.get("plan_v2_render_gate_enabled") is not False:
        raise ValueError("upload and Plan V2 runtime gate must both be false")
    return digest


def _build_policy_from_current_output(root: Path, stamp: str) -> tuple[dict[str, Any], dict[str, str], dict[str, Any]]:
    out = root / "out"
    stem = "20261013_1145_teaser"
    video = out / f"{stem}.mp4"
    qa_path = out / f"{stem}_qa.json"
    manifest_path = out / f"{stem}_segment_manifest.json"
    map_path = out / f"{stem}_qa_timeline_map.json"
    intake_path = out / f"{stem}_adaptive_logo_evidence_intake.json"
    required = [video, qa_path, manifest_path, map_path, intake_path]
    missing = [x.name for x in required if not x.is_file()]
    if missing:
        raise ValueError("current render artefact(s) missing: " + ", ".join(missing))
    hashes = {key: sha256_file(path) for key, path in {
        "video": video, "canonical_qa": qa_path, "manifest": manifest_path,
        "qa_timeline_map": map_path, "logo_intake": intake_path,
    }.items()}
    qa = _load_json(qa_path)
    manifest = _load_json(manifest_path)
    map_data = _load_json(map_path)
    intake = _load_json(intake_path)
    if manifest.get("output_sha256") != hashes["video"] or map_data.get("output_sha256") != hashes["video"] or intake.get("output_sha256") != hashes["video"]:
        raise ValueError("render/manifest/timeline-map/logo-intake hashes do not all match the current MP4")
    if map_data.get("canonical_qa_modified") is not False or map_data.get("release_approved") is not False:
        raise ValueError("timeline map does not preserve the non-release canonical QA boundary")
    map_points = map_data.get("mapped_collision_points")
    if not isinstance(map_points, list):
        raise ValueError("timeline map lacks mapped collision point records")
    map_times = normalize_collision_times([x.get("output_timestamp_s") for x in map_points if isinstance(x, Mapping)])
    if map_times != EXPECTED_COLLISION_TIMES:
        raise ValueError(f"timeline map collision points differ from expectation: {map_times}")
    if intake.get("trims_applied") is not False or intake.get("crops_applied") is not False:
        raise ValueError("logo intake unexpectedly claims crops or trims were applied")
    policy = build_operator_policy(
        qa, manifest, video_sha256=hashes["video"], qa_sha256=hashes["canonical_qa"],
        manifest_sha256=hashes["manifest"], map_sha256=sha256_file(map_path), output_name=stem, created_at=stamp)
    return policy, hashes, {"qa": qa, "manifest": manifest, "map": map_data, "intake": intake,
                           "video_path": str(video), "qa_path": str(qa_path), "manifest_path": str(manifest_path)}


def _report_paths(root: Path, stamp: str) -> tuple[Path, Path]:
    reports = root / REPORT_RELATIVE
    reports.mkdir(parents=True, exist_ok=True)
    stem = f"plan_v3_source_text_disposition_v1_2_{stamp}"
    return reports / (stem + ".json"), reports / (stem + ".md")


def install(root: Path) -> dict[str, Any]:
    """Transactional dev-only install; patch only bot.py's canonical QA branch."""
    stamp = datetime.now().astimezone().strftime("%Y%m%d_%H%M%S")
    iso = datetime.now().astimezone().isoformat()
    report: dict[str, Any] = {
        "report_type": ENGINE_ID,
        "created_at": iso,
        "status": "BLOCKED",
        "project_root": str(root),
        "production_modified": False,
        "render_started": False,
        "media_probe_started": False,
        "canonical_qa_modified": False,
        "release_approved": False,
        "uploads_or_publishing_invoked": False,
    }
    touched: dict[Path, bytes | None] = {}
    backup_dir: Path | None = None
    safe_root_verified = False
    try:
        _safe_project_root(root)
        safe_root_verified = True
        config_hash = _check_config(root)
        report["config_sha256"] = config_hash
        src_paths = {name: root / name for name in EXPECTED_SOURCE_SHA256}
        if any(not path.is_file() for path in src_paths.values()):
            raise ValueError("required application source files are missing")
        source_hashes_before = {name: sha256_file(path) for name, path in src_paths.items()}
        for name, digest in source_hashes_before.items():
            if digest != EXPECTED_SOURCE_SHA256[name]:
                raise ValueError(f"{name} SHA-256 differs from verified post-manifest baseline: {digest}")

        qa_source = src_paths["bot.py"].read_text(encoding="utf-8-sig")
        editorial_source = src_paths["bot_editorial_pro.py"].read_text(encoding="utf-8-sig")
        qa_markers_complete = all(marker in qa_source for marker in (PATCH_BEGIN, PATCH_END, IMPORT_BEGIN, IMPORT_END))
        qa_markers_partial = any(marker in qa_source for marker in (PATCH_BEGIN, PATCH_END, IMPORT_BEGIN, IMPORT_END))
        editorial_has_markers = any(marker in editorial_source for marker in (PATCH_BEGIN, PATCH_END, IMPORT_BEGIN, IMPORT_END))
        helper_path = root / MODULE_NAME
        policy_path = root / POLICY_RELATIVE
        if qa_markers_complete and not editorial_has_markers and helper_path.is_file() and policy_path.is_file():
            helper_hash = sha256_file(helper_path)
            if helper_hash != sha256_file(Path(__file__)):
                raise ValueError("source-aware helper already exists but does not match this installer; refusing to overwrite")
            report.update({"status": "PASS_ALREADY_INSTALLED_NO_WRITES", "source_sha256": source_hashes_before,
                           "helper_sha256": helper_hash, "policy_sha256": sha256_file(policy_path),
                           "message": "The bot.py QA branch and supporting policy are already installed; no second patch applied."})
            _write_report(root, stamp, report)
            return report
        if qa_markers_partial or editorial_has_markers:
            raise ValueError("partial/unexpected source-disposition markers found; refusing blind repair")
        if helper_path.exists() or policy_path.exists():
            raise ValueError("pre-existing helper or policy found without a complete matching bot.py QA patch; refusing to overwrite")

        policy, evidence_hashes, artifacts = _build_policy_from_current_output(root, iso)
        patched_qa = _patch_source_text(src_paths["bot.py"].read_bytes(), "bot.py")
        report["source_sha256_before"] = source_hashes_before
        report["source_sha256_candidate"] = {"bot.py": sha256_bytes(patched_qa), "bot_editorial_pro.py": source_hashes_before["bot_editorial_pro.py"]}
        report["source_modified_files"] = ["bot.py"]
        report["current_output_evidence_hashes"] = evidence_hashes
        report["source_rules"] = policy["rules"]
        report["policy_sha256_candidate"] = sha256_bytes((json.dumps(policy, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))

        backup_dir = root / BACKUP_RELATIVE / f"source_text_disposition_v1_2_{stamp}"
        backup_dir.mkdir(parents=True, exist_ok=False)
        tracked_paths = [src_paths["bot.py"], helper_path, policy_path]
        for path in tracked_paths:
            touched[path] = path.read_bytes() if path.exists() else None
            if path.exists():
                shutil.copy2(path, backup_dir / (path.name + ".before_source_text_disposition.bak"))
        report["backup_dir"] = str(backup_dir)

        helper_bytes = Path(__file__).read_bytes()
        policy_bytes = (json.dumps(policy, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        atomic_write(helper_path, helper_bytes)
        atomic_write(policy_path, policy_bytes)
        atomic_write(src_paths["bot.py"], patched_qa)
        current_qa_source = src_paths["bot.py"].read_bytes()
        ast.parse(current_qa_source.decode("utf-8-sig"), filename="bot.py")
        if sha256_bytes(current_qa_source) != sha256_bytes(patched_qa):
            raise ValueError("post-write source hash mismatch for bot.py")
        if sha256_file(src_paths["bot_editorial_pro.py"]) != source_hashes_before["bot_editorial_pro.py"]:
            raise ValueError("bot_editorial_pro.py changed unexpectedly; rolling back")
        if _check_config(root) != config_hash:
            raise ValueError("config changed during installation")
        # Exercise the policy against current JSON metadata; do not open or decode the MP4.
        target_video = Path(artifacts["video_path"])
        dry = classify_source_disclaimer_overlap(path=target_video, qa=artifacts["qa"],
                                                 collision_times=qa_collision_times(artifacts["qa"]), root=root)
        if dry.get("matched_collision_times") != EXPECTED_COLLISION_TIMES or dry.get("unmatched_collision_times"):
            raise ValueError("installed policy did not classify exactly the three attested disclaimer timestamps")
        report.update({
            "status": "PASS_SOURCE_AWARE_DISCLAIMER_POLICY_V1_2_INSTALLED",
            "source_sha256_after": {name: sha256_file(path) for name, path in src_paths.items()},
            "helper_sha256": sha256_file(helper_path),
            "policy_sha256": sha256_file(policy_path),
            "policy_path": str(policy_path),
            "runtime_policy_simulation": dry,
            "qa_canonical_file_unchanged": sha256_file(Path(artifacts["qa_path"])) == evidence_hashes["canonical_qa"],
            "render_hash_unchanged": sha256_file(target_video) == evidence_hashes["video"],
            "manifest_hash_unchanged": sha256_file(Path(artifacts["manifest_path"])) == evidence_hashes["manifest"],
            "config_safe": True,
            "render_started": False,
            "media_probe_started": False,
            "canonical_qa_modified": False,
            "release_approved": False,
            "uploads_or_publishing_invoked": False,
            "message": "Only bot.py's canonical short-form QA collision branch is source-aware. bot_editorial_pro.py is verified but deliberately not patched because it contains caption layout, not the critical QA append. Unmatched/ambiguous collisions remain critical.",
        })
        _write_report(root, stamp, report)
        return report
    except Exception as exc:
        rollback_errors = []
        for path, previous in touched.items():
            try:
                if previous is None:
                    if path.exists():
                        path.unlink()
                else:
                    atomic_write(path, previous)
            except Exception as rollback_exc:
                rollback_errors.append(f"{path.name}:{type(rollback_exc).__name__}")
        report.update({"status": "FAIL_SOURCE_AWARE_DISPOSITION_INSTALL", "error": f"{type(exc).__name__}: {exc}",
                       "rollback_attempted": bool(touched), "rollback_errors": rollback_errors,
                       "canonical_qa_modified": False, "release_approved": False})
        if safe_root_verified:
            _write_report(root, stamp, report)
        return report


def _write_report(root: Path, stamp: str, report: dict[str, Any]) -> None:
    try:
        json_path, md_path = _report_paths(root, stamp)
        report["report"] = str(json_path)
        report["markdown"] = str(md_path)
        atomic_write(json_path, (json.dumps(report, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
        lines = [
            "# Plan V3 Source-Aware Disclaimer Disposition V1.2",
            "",
            f"- Status: `{report.get('status')}`",
            f"- Created: `{report.get('created_at')}`",
            f"- Development root: `{report.get('project_root')}`",
            f"- Source backup: `{report.get('backup_dir', 'not created')}`",
            f"- Canonical QA modified: `{report.get('canonical_qa_modified')}`",
            f"- Release approved: `{report.get('release_approved')}`",
            f"- Render started: `{report.get('render_started')}`",
            f"- Media probe started: `{report.get('media_probe_started')}`",
            "",
            "## Effect",
            "",
            "Only a collision timestamp that maps uniquely to the operator-attested source ID and bounded clip-relative output-offset window is downgraded to a contextual source-disclaimer flag.",
            "All unmatched or ambiguous collision timestamps remain critical. The raw vision collision timestamps are not deleted, canonical QA JSON is not overwritten by installer, and no release approval is recorded.",
            "",
            "## Report details",
            "",
            "```json",
            json.dumps(report, indent=2, ensure_ascii=False),
            "```",
        ]
        atomic_write(md_path, ("\n".join(lines) + "\n").encode("utf-8"))
    except Exception as exc:
        report["report_write_error"] = type(exc).__name__


# Minimal self-test fixture helpers. All are synthetic and never access project media.
def _test_manifest(source_id="srcA", start=100.0, end=110.0, output_start=30.0, output_end=40.0, delta=0.0,
                   correspondence="clip_identity_and_source_span_explicit"):
    return {
        "manifest_type": "plan_v3_render_segment_manifest_v1",
        "status": "PASS_RENDER_SEGMENT_MAP_CREATED",
        "output_name": "synthetic",
        "output_sha256": "a" * 64,
        "segments": [{"segment_id": "synthetic:001:srcA", "segment_index": 1, "item_kind": "clip",
                      "source_id": source_id, "clip_occurrence_id": "clip-1", "output_start_s": output_start,
                      "output_end_s": output_end, "source_start_s": start, "source_end_s": end,
                      "source_time_correspondence": correspondence, "source_to_output_duration_delta_s": delta}],
    }


def _test_qa(times=None):
    times = EXPECTED_COLLISION_TIMES if times is None else times
    return {"status": "critical_failure",
            "critical_failures": ["possible caption/background text collision in short-form output: caption-like text spatially overlaps a broad, large-font saturated text row at 32.25s, 33.00s, 33.75s"],
            "visual_analysis": {"embedded_subtitles": {"collision_method": "large_saturated_background_text_overlap_v1", "collision_timestamps": list(times)}}}


class _HelperTests(unittest.TestCase):
    def test_collision_times_sorted_and_deduplicated(self):
        self.assertEqual(normalize_collision_times([33.0, {"time_s": 32.25}, 33.0, {"time_s": 33.75}]), EXPECTED_COLLISION_TIMES)

    def test_bool_timestamp_rejected(self):
        self.assertEqual(normalize_collision_times([True, 32.25]), [32.25])

    def test_policy_creation_requires_exact_scope(self):
        qa = _test_qa()
        manifest = _test_manifest()
        # Set synthetic segment source/output times so the three collision points map to 100.56..103.75s.
        policy = build_operator_policy(qa, manifest, video_sha256="a"*64, qa_sha256="b"*64,
                                       manifest_sha256="c"*64, map_sha256="d"*64, output_name="synthetic")
        self.assertEqual(policy["policy_type"], POLICY_TYPE)
        self.assertTrue(policy["operator_attestation"]["attested"])
        self.assertFalse(policy["release_approved"])
        self.assertLessEqual(policy["rules"][0]["relative_output_offset_end_s"]-policy["rules"][0]["relative_output_offset_start_s"], 2.5)

    def test_policy_refuses_wrong_times(self):
        with self.assertRaises(ValueError):
            build_operator_policy(_test_qa([10.0]), _test_manifest(), video_sha256="a"*64, qa_sha256="b"*64,
                                  manifest_sha256="c"*64, map_sha256="d"*64, output_name="synthetic")

    def test_untrusted_source_time_mapping_uses_clip_relative_offset(self):
        m = _test_manifest(correspondence="output_interval_only_source_span_unknown")
        policy = build_operator_policy(_test_qa(), m, video_sha256="a"*64, qa_sha256="b"*64,
                                       manifest_sha256="c"*64, map_sha256="d"*64, output_name="synthetic")
        self.assertTrue(all(rule["clip_occurrence_id"] == "clip-1" for rule in policy["rules"]))
        self.assertTrue(all("relative_output_offset_start_s" in rule for rule in policy["rules"]))
        self.assertFalse(policy["initial_evidence"]["source_time_mapping_used"])

    def test_policy_refuses_crossfade_ambiguity(self):
        m = _test_manifest()
        m["segments"].append({**m["segments"][0], "segment_id": "synthetic:002:other", "source_id": "srcB"})
        with self.assertRaises(ValueError):
            build_operator_policy(_test_qa(), m, video_sha256="a"*64, qa_sha256="b"*64,
                                  manifest_sha256="c"*64, map_sha256="d"*64, output_name="synthetic")

    def test_policy_refuses_multiple_source_segments(self):
        m = _test_manifest()
        m["segments"].append({"segment_id":"other", "source_id":"srcA", "clip_occurrence_id":"clip-2",
                              "output_start_s":33.0, "output_end_s":34.0, "source_start_s":300,
                              "source_end_s":310, "source_time_correspondence":"clip_identity_and_source_span_explicit",
                              "source_to_output_duration_delta_s":0.0})
        with self.assertRaises(ValueError):
            build_operator_policy(_test_qa(), m, video_sha256="a"*64, qa_sha256="b"*64,
                                  manifest_sha256="c"*64, map_sha256="d"*64, output_name="synthetic")

    def test_policy_scopes_different_source_ids_to_separate_rules(self):
        qa = _test_qa()
        manifest = _test_manifest()
        manifest["segments"] = [
            {"segment_id":"s1", "source_id":"srcA", "clip_occurrence_id":"c1", "output_start_s":30,
             "output_end_s":32.5, "source_start_s":100, "source_end_s":102.5,
             "source_time_correspondence":"clip_identity_and_source_span_explicit", "source_to_output_duration_delta_s":0.0},
            {"segment_id":"s2", "source_id":"srcB", "clip_occurrence_id":"c2", "output_start_s":32.5,
             "output_end_s":34, "source_start_s":200, "source_end_s":201.5,
             "source_time_correspondence":"clip_identity_and_source_span_explicit", "source_to_output_duration_delta_s":0.0},
            {"segment_id":"s3", "source_id":"srcA", "clip_occurrence_id":"c3", "output_start_s":34,
             "output_end_s":40, "source_start_s":102.5, "source_end_s":108.5,
             "source_time_correspondence":"clip_identity_and_source_span_explicit", "source_to_output_duration_delta_s":0.0},
        ]
        policy = build_operator_policy(qa, manifest, video_sha256="a"*64, qa_sha256="b"*64,
                                       manifest_sha256="c"*64, map_sha256="d"*64, output_name="synthetic")
        self.assertEqual({r["source_id"] for r in policy["rules"]}, {"srcA", "srcB"})
        self.assertTrue(all(r["relative_output_offset_end_s"] - r["relative_output_offset_start_s"] <= 2.5 for r in policy["rules"]))

    def test_large_source_duration_delta_does_not_invent_source_time(self):
        m = _test_manifest(delta=1.0)
        self.assertIsNone(_segment_matches_for_time(m, 32.25)[0]["source_time_estimate_s"])
        policy = build_operator_policy(_test_qa(), m, video_sha256="a"*64, qa_sha256="b"*64,
                                       manifest_sha256="c"*64, map_sha256="d"*64, output_name="synthetic")
        self.assertIn("relative_output_offset_start_s", policy["rules"][0])
        self.assertNotIn("source_time_start_s", policy["rules"][0])

    def test_segment_time_mapping_uses_output_not_source_interval(self):
        m = _test_manifest(start=300, end=310, output_start=30, output_end=40)
        matches = _segment_matches_for_time(m, 32.25)
        self.assertEqual(matches[0]["source_time_estimate_s"], 302.25)

    def test_source_estimation_unavailable_for_nonexplicit_span(self):
        m = _test_manifest(correspondence="clip_identity_and_source_span_explicit_but_rendered_duration_differs; source-time correspondence needs review")
        self.assertIsNone(_segment_matches_for_time(m, 32.25)[0]["source_time_estimate_s"])

    def test_current_disposition_match(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); out = root / "out"; out.mkdir()
            video = out / "synthetic.mp4"; video.write_bytes(b"synthetic-no-media-probe")
            manifest = _test_manifest()
            manifest["output_sha256"] = sha256_file(video)
            (out / "synthetic_segment_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            policy = build_operator_policy(_test_qa(), manifest, video_sha256=sha256_file(video), qa_sha256="b"*64,
                                           manifest_sha256="c"*64, map_sha256="d"*64, output_name="synthetic")
            p = root / POLICY_RELATIVE; p.parent.mkdir(parents=True); p.write_text(json.dumps(policy), encoding="utf-8")
            result = classify_source_disclaimer_overlap(path=video, qa=_test_qa(), collision_times=EXPECTED_COLLISION_TIMES, root=root)
            self.assertEqual(result["matched_collision_times"], EXPECTED_COLLISION_TIMES)
            self.assertFalse(result["unmatched_collision_times"])
            self.assertFalse(result["release_approved"])

    def test_unmatched_source_id_stays_blocking(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); out = root / "out"; out.mkdir()
            video = out / "synthetic.mp4"; video.write_bytes(b"synthetic")
            initial_manifest = _test_manifest(source_id="srcA"); initial_manifest["output_sha256"] = sha256_file(video)
            manifest = _test_manifest(source_id="srcB"); manifest["output_sha256"] = sha256_file(video)
            (out / "synthetic_segment_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            policy = build_operator_policy(_test_qa(), initial_manifest, video_sha256=sha256_file(video),
                                           qa_sha256="b"*64, manifest_sha256="c"*64, map_sha256="d"*64, output_name="synthetic")
            p = root / POLICY_RELATIVE; p.parent.mkdir(parents=True); p.write_text(json.dumps(policy), encoding="utf-8")
            result = classify_source_disclaimer_overlap(path=video, qa=_test_qa(), collision_times=EXPECTED_COLLISION_TIMES, root=root)
            self.assertEqual(result["matched_collision_times"], [])
            self.assertEqual(result["unmatched_collision_times"], EXPECTED_COLLISION_TIMES)

    def test_matching_known_disclaimer_keeps_unrelated_collision_blocking(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); out = root / "out"; out.mkdir()
            video = out / "synthetic.mp4"; video.write_bytes(b"synthetic")
            manifest = _test_manifest(); manifest["output_sha256"] = sha256_file(video)
            (out / "synthetic_segment_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            policy = build_operator_policy(_test_qa(), manifest, video_sha256=sha256_file(video), qa_sha256="b"*64,
                                           manifest_sha256="c"*64, map_sha256="d"*64, output_name="synthetic")
            p = root / POLICY_RELATIVE; p.parent.mkdir(parents=True); p.write_text(json.dumps(policy), encoding="utf-8")
            result = classify_source_disclaimer_overlap(path=video, qa=_test_qa(),
                collision_times=[32.25, 33.0, 33.75, 38.0], root=root)
            self.assertEqual(result["matched_collision_times"], EXPECTED_COLLISION_TIMES)
            self.assertEqual(result["unmatched_collision_times"], [38.0])

    def test_missing_policy_fails_closed(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); out = root / "out"; out.mkdir()
            video = out / "synthetic.mp4"; video.write_bytes(b"synthetic")
            manifest = _test_manifest(); manifest["output_sha256"] = sha256_file(video)
            (out / "synthetic_segment_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            result = classify_source_disclaimer_overlap(path=video, qa=_test_qa(), collision_times=EXPECTED_COLLISION_TIMES, root=root)
            self.assertFalse(result["matched"])
            self.assertTrue(result.get("reason"))

    def test_hash_mismatch_fails_closed(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); out = root / "out"; out.mkdir()
            video = out / "synthetic.mp4"; video.write_bytes(b"video")
            manifest = _test_manifest(); manifest["output_sha256"] = sha256_file(video)
            policy = build_operator_policy(_test_qa(), manifest, video_sha256=sha256_file(video), qa_sha256="b"*64,
                                           manifest_sha256="c"*64, map_sha256="d"*64, output_name="synthetic")
            p = root / POLICY_RELATIVE; p.parent.mkdir(parents=True); p.write_text(json.dumps(policy), encoding="utf-8")
            manifest["output_sha256"] = "f"*64
            (out / "synthetic_segment_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            result = classify_source_disclaimer_overlap(path=video, qa=_test_qa(), collision_times=EXPECTED_COLLISION_TIMES, root=root)
            self.assertFalse(result["matched"])
            self.assertIn("hash", result.get("reason", ""))

    def test_canonical_qa_not_modified(self):
        qa = _test_qa(); before = json.dumps(qa, sort_keys=True)
        normalize_collision_times(qa_collision_times(qa))
        self.assertEqual(json.dumps(qa, sort_keys=True), before)

    def test_policy_never_approves_release(self):
        p = build_operator_policy(_test_qa(), _test_manifest(), video_sha256="a"*64, qa_sha256="b"*64,
                                  manifest_sha256="c"*64, map_sha256="d"*64, output_name="synthetic")
        self.assertIs(p["release_approved"], False)

    def test_patch_only_replaces_expected_branch(self):
        source = (MANIFEST_IMPORT + "\n\ndef qa_report(path, q, collision_times, ROOT):\n    " + COLLISION_APPEND + "\n").encode()
        changed = _patch_source_text(source, "bot.py").decode()
        self.assertIn("classify_source_disclaimer_overlap", changed)
        self.assertEqual(changed.count(PATCH_BEGIN), 1)
        self.assertEqual(changed.count(COLLISION_APPEND), 1)  # preserved in fail-closed else branch

    def test_patch_refuses_ambiguous_anchor(self):
        source = (MANIFEST_IMPORT + "\n" + MANIFEST_IMPORT + "\n" + COLLISION_APPEND + "\n").encode()
        with self.assertRaises(ValueError):
            _patch_source_text(source, "bot.py")

    def test_patch_refuses_caption_module_without_qa_collision_branch(self):
        source = (MANIFEST_IMPORT + "\n" + COLLISION_APPEND + "\n").encode()
        with self.assertRaisesRegex(ValueError, "restricted to bot.py"):
            _patch_source_text(source, "bot_editorial_pro.py")

    def test_patch_is_idempotent(self):
        source = (MANIFEST_IMPORT + "\n\ndef qa_report(path, q, collision_times, ROOT):\n    " + COLLISION_APPEND + "\n").encode()
        once = _patch_source_text(source, "bot.py")
        twice = _patch_source_text(once, "bot.py")
        self.assertEqual(once, twice)

    def test_policy_window_is_narrow(self):
        policy = build_operator_policy(_test_qa(), _test_manifest(), video_sha256="a"*64, qa_sha256="b"*64,
                                       manifest_sha256="c"*64, map_sha256="d"*64, output_name="synthetic")
        self.assertTrue(policy["rules"])
        self.assertTrue(all(rule["relative_output_offset_end_s"] - rule["relative_output_offset_start_s"] <= 2.5 for rule in policy["rules"]))

    def test_rule_requires_operator_attestation_at_runtime(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); out = root / "out"; out.mkdir()
            video = out / "synthetic.mp4"; video.write_bytes(b"synthetic")
            manifest = _test_manifest(); manifest["output_sha256"] = sha256_file(video)
            (out / "synthetic_segment_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            policy = build_operator_policy(_test_qa(), manifest, video_sha256=sha256_file(video), qa_sha256="b"*64,
                                           manifest_sha256="c"*64, map_sha256="d"*64, output_name="synthetic")
            policy["operator_attestation"]["attested"] = False
            p = root / POLICY_RELATIVE; p.parent.mkdir(parents=True); p.write_text(json.dumps(policy), encoding="utf-8")
            result = classify_source_disclaimer_overlap(path=video, qa=_test_qa(), collision_times=EXPECTED_COLLISION_TIMES, root=root)
            self.assertFalse(result["matched"])


def _run_self_tests() -> int:
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(_HelperTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    print(f"SOURCE_TEXT_DISPOSITION_V1_2_SELF_TEST_RESULT={result.testsRun - len(result.failures) - len(result.errors)}/{result.testsRun}")
    return 0 if result.wasSuccessful() else 1


def _install_cli(root: Path) -> int:
    result = install(root)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    print("SOURCE_TEXT_DISPOSITION_V1_2_STATUS=" + str(result.get("status")))
    return 0 if str(result.get("status", "")).startswith("PASS_") else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--self-test", action="store_true")
    group.add_argument("--install", action="store_true")
    parser.add_argument("--root", type=Path)
    args = parser.parse_args(argv)
    if args.self_test:
        return _run_self_tests()
    if args.root is None:
        parser.error("--root is required with --install")
    return _install_cli(args.root)


if __name__ == "__main__":
    raise SystemExit(main())
