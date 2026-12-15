"""Conservative story-flow and source-provenance gate for KlippingSA EDLs.

This module only inspects supplied artifacts. It makes no model calls and has
no import-time I/O. The optional rendered-style check delegates measurement to
the repository's ``style_fingerprint`` implementation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any
from klippingsa_story_paths import Storage

SPINE = ("hook", "context", "receipt", "escalation", "resolution")
_PLACEHOLDER_SOURCE_IDS = {f"source{i}" for i in range(1, 7)} | {
    f"control_source_{i}" for i in range(1, 7)
}
_CONTROL_IDS = {"9vgqmcdjwg4", "6zea3mvrpts", "-mk-zh2m-mw", "zpda0reaxq4", "9efgnyyix98", "j3fgcyzpgx4"}
_DEFAULT_MAX_STYLE_DISTANCE = 0.35
_DEFAULT_MIN_STYLE_COVERAGE = 0.70


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _allowed_path(value: Any, storage: Storage, *, allow_code_refs: bool = False) -> Path | None:
    if not isinstance(value, (str, Path)) or not str(value).strip():
        return None
    return storage.input(value, allow_code_refs=allow_code_refs)


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _norm(text: Any) -> str:
    return " ".join(re.findall(r"[\w']+", str(text or "").casefold()))


def _issue(issues: list[dict[str, str]], code: str, message: str,
           project: str | None = None, segment: str | None = None) -> None:
    row = {"code": code, "message": message}
    if project is not None:
        row["project"] = project
    if segment is not None:
        row["segment"] = segment
    issues.append(row)


def _source_proof(path_value: Any, expected_hash: Any, storage: Storage, issues: list,
                  *, project: str, segment: str, required: bool = True) -> Path | None:
    try:
        path = _allowed_path(path_value, storage)
    except (OSError, ValueError, PermissionError) as exc:
        _issue(issues, "PATH_OUTSIDE_ROOT", f"Source path is outside the permitted DEV/channel data roots: {exc}.", project, segment)
        return None
    if path is None:
        if required:
            _issue(issues, "SOURCE_PATH_MISSING", "Segment has no source path.", project, segment)
        return None
    if not isinstance(expected_hash, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", expected_hash):
        _issue(issues, "SOURCE_HASH_MISSING", "Segment source SHA-256 is missing or malformed.", project, segment)
        return path
    if not path.is_file():
        _issue(issues, "SOURCE_FILE_MISSING", f"Source file is unavailable: {path}.", project, segment)
        return path
    if _sha256(path).lower() != expected_hash.lower():
        _issue(issues, "SOURCE_HASH_MISMATCH", f"Source changed since the EDL was prepared: {path}.", project, segment)
    return path


def _transcript_rows(value: Any) -> list[dict[str, Any]]:
    """Read common word-timestamp JSON layouts without trusting EDL word arrays."""
    if isinstance(value, list):
        result: list[dict[str, Any]] = []
        for row in value:
            if not isinstance(row, dict):
                continue
            nested = row.get("words")
            if isinstance(nested, list):
                result.extend(_transcript_rows(nested))
            elif ("start" in row or "start_s" in row) and ("text" in row or "word" in row):
                result.append(row)
        return result
    if isinstance(value, dict):
        direct = value.get("words")
        if isinstance(direct, list):
            return _transcript_rows(direct)
        result: list[dict[str, Any]] = []
        for key in ("segments", "transcript", "items"):
            rows = value.get(key)
            if isinstance(rows, list):
                for row in rows:
                    if isinstance(row, dict):
                        nested = row.get("words")
                        if isinstance(nested, list):
                            result.extend(_transcript_rows(nested))
                        elif "start" in row or "start_s" in row:
                            result.append(row)
                if result:
                    return result
    return []


def _word_text(word: dict[str, Any]) -> str:
    return _norm(word.get("text", word.get("word", "")))


def _transcript_binding(source: dict[str, Any], storage: Storage, issues: list,
                        source_id: str) -> list[dict[str, Any]]:
    transcript = source.get("transcript")
    if not isinstance(transcript, dict):
        _issue(issues, "TRANSCRIPT_BINDING_MISSING", "Each source catalog entry must identify a hashed, source-bound timestamped transcript.", source_id)
        return []
    source_hash = str(source.get("sha256") or "").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", source_hash):
        _issue(issues, "EDL_SOURCE_HASH_MISSING", "Source catalog SHA-256 is missing or invalid.", source_id)
    if str(transcript.get("source_sha256") or "").lower() != source_hash:
        _issue(issues, "TRANSCRIPT_SOURCE_MISMATCH", "Transcript is not explicitly bound to this source media SHA-256.", source_id)
        return []
    try:
        path = _allowed_path(transcript.get("path"), storage)
    except (OSError, ValueError, PermissionError) as exc:
        _issue(issues, "PATH_OUTSIDE_ROOT", f"Transcript path is outside the permitted DEV/channel data roots: {exc}.", source_id)
        return []
    if path is None:
        _issue(issues, "TRANSCRIPT_PATH_MISSING", "Transcript path is missing.", source_id)
        return []
    expected = str(transcript.get("sha256") or "").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        _issue(issues, "TRANSCRIPT_HASH_MISSING", "Transcript SHA-256 is missing or invalid.", source_id)
        return []
    if not path.is_file():
        _issue(issues, "TRANSCRIPT_FILE_MISSING", "Transcript file is unavailable.", source_id)
        return []
    if _sha256(path) != expected:
        _issue(issues, "TRANSCRIPT_HASH_MISMATCH", "Transcript changed since the EDL was prepared.", source_id)
        return []
    try:
        rows = _transcript_rows(json.loads(path.read_text(encoding="utf-8")))
    except Exception as exc:
        _issue(issues, "TRANSCRIPT_READ_FAILED", f"Transcript could not be read: {type(exc).__name__}.", source_id)
        return []
    normalized = []
    for row in rows:
        start = _number(row.get("start", row.get("start_s")))
        end = _number(row.get("end", row.get("end_s")))
        text = _word_text(row)
        if start is not None and end is not None and end > start and text:
            normalized.append({"start": start, "end": end, "text": text})
    if not normalized:
        _issue(issues, "TRANSCRIPT_WORDS_MISSING", "Hashed transcript contains no valid timestamped words.", source_id)
    return normalized


def _source_catalog(edl: dict[str, Any], storage: Storage,
                    issues: list[dict[str, str]]) -> dict[str, dict[str, Any]]:
    raw_sources = edl.get("sources")
    is_multi_catalog = isinstance(raw_sources, (list, dict))
    rows: list[dict[str, Any]] = []
    if isinstance(raw_sources, list):
        rows = [row for row in raw_sources if isinstance(row, dict)]
        if len(rows) != len(raw_sources):
            _issue(issues, "SOURCE_CATALOG_INVALID", "Every sources catalog item must be an object.")
    elif isinstance(raw_sources, dict):
        for key, value in raw_sources.items():
            if isinstance(value, dict):
                row = dict(value)
                row.setdefault("source_id", key)
                rows.append(row)
            else:
                _issue(issues, "SOURCE_CATALOG_INVALID", "Every sources catalog entry must be an object.", str(key))
    elif isinstance(edl.get("source"), dict):
        # Backward-compatible single-source EDL shape.
        source = dict(edl["source"])
        if not source.get("source_id"):
            segment_ids = {str(segment.get("source_id") or "").strip()
                           for project in edl.get("projects", []) if isinstance(project, dict)
                           for segment in project.get("segments", []) if isinstance(segment, dict)}
            segment_ids.discard("")
            if len(segment_ids) == 1:
                source["source_id"] = next(iter(segment_ids))
            else:
                _issue(issues, "SOURCE_ID_MISSING", "Legacy source without source_id is ambiguous across segments.")
        rows = [source]
    else:
        _issue(issues, "SOURCE_CATALOG_MISSING", "EDL needs a sources catalog or legacy source object.")
        return {}
    if not rows:
        _issue(issues, "SOURCE_CATALOG_MISSING", "Source catalog must contain at least one source entry.")
        return {}

    catalog: dict[str, dict[str, Any]] = {}
    for source in rows:
        source_id = str(source.get("source_id") or "").strip()
        key = source_id.casefold()
        if not key:
            _issue(issues, "SOURCE_ID_MISSING", "Source catalog entry has no source_id.")
            continue
        if key in catalog:
            _issue(issues, "SOURCE_CATALOG_DUPLICATE", f"Duplicate source_id in source catalog: {source_id}.", source_id)
            continue
        source_hash = str(source.get("sha256") or "").lower()
        path = _source_proof(source.get("path"), source_hash, storage, issues,
                             project="source", segment=source_id)
        source_refs = " ".join(str(source.get(field) or "") for field in
                               ("source_id", "source_url", "source_uri", "path", "url", "original_url"))
        if any(control_id in source_refs.casefold() for control_id in _CONTROL_IDS):
            _issue(issues, "CONTROL_SOURCE_PROHIBITED", "Source catalog references a control-video ID.", source_id)
        offset = source.get("source_time_offset")
        if is_multi_catalog and offset is None:
            _issue(issues, "SOURCE_OFFSET_MISSING", "Every source catalog entry needs its original source_time_offset (zero is valid).", source_id)
        if offset is not None and (_number(offset) is None or _number(offset) < 0):
            _issue(issues, "SOURCE_OFFSET_INVALID", "source_time_offset must be finite and non-negative.", source_id)
        rows_for_source = _transcript_binding(source, storage, issues, source_id)
        catalog[key] = {**source, "_resolved_path": str(path) if path else None,
                        "_sha256": source_hash, "_transcript_rows": rows_for_source}
    return catalog


def _words_match_transcript(words: list[Any], transcript_rows: list[dict[str, Any]]) -> bool:
    if not words or not transcript_rows:
        return False
    for raw in words:
        if not isinstance(raw, dict):
            return False
        start = _number(raw.get("start", raw.get("start_s")))
        end = _number(raw.get("end", raw.get("end_s")))
        text = _word_text(raw)
        if start is None or end is None or end <= start or not text:
            return False
        if not any(row["text"] == text and abs(row["start"] - start) <= 0.002 and
                   abs(row["end"] - end) <= 0.002 for row in transcript_rows):
            return False
    return True


def _check_segment(segment: Any, storage: Storage, issues: list, *, project: str,
                   index: int, prior_receipt: bool, project_kind: str = "long",
                   transcript_rows: list[dict[str, Any]] | None = None,
                   source_entry: dict[str, Any] | None = None,
                   boundary_checks: list[dict[str, Any]] | None = None) -> bool:
    if not isinstance(segment, dict):
        _issue(issues, "SEGMENT_INVALID", "Segment must be an object.", project, str(index))
        return prior_receipt
    sid = str(segment.get("id") or index)
    source_id = str(segment.get("source_id") or "").strip().casefold()
    if not source_id:
        _issue(issues, "SOURCE_ID_MISSING", "Segment has no source ID.", project, sid)
    elif source_id in _PLACEHOLDER_SOURCE_IDS:
        _issue(issues, "PLACEHOLDER_SOURCE_ID", "Placeholder/control source IDs are not valid provenance.", project, sid)
    source_refs = " ".join(str(segment.get(key) or "") for key in ("source_id", "source_url", "source_uri", "source_path", "url"))
    if any(control_id in source_refs.casefold() for control_id in _CONTROL_IDS):
        _issue(issues, "CONTROL_SOURCE_PROHIBITED", "This EDL references a control-video source ID.", project, sid)

    if source_entry is None:
        _issue(issues, "SEGMENT_SOURCE_UNCATALOGUED", "Segment source_id is not present in the verified source catalog.", project, sid)
    else:
        expected_hash = str(source_entry.get("_sha256") or "").lower()
        if str(segment.get("source_sha256") or "").lower() != expected_hash:
            _issue(issues, "SEGMENT_SOURCE_MISMATCH", "Segment source hash differs from its source catalog entry.", project, sid)
        try:
            segment_path = _allowed_path(segment.get("source_path"), storage)
            if segment_path is None or str(segment_path) != str(source_entry.get("_resolved_path")):
                _issue(issues, "SEGMENT_SOURCE_PATH_MISMATCH", "Segment source path differs from its source catalog entry.", project, sid)
        except (OSError, ValueError, PermissionError) as exc:
            _issue(issues, "PATH_OUTSIDE_ROOT", f"Segment source path is outside permitted roots: {exc}.", project, sid)
        segment_transcript = segment.get("transcript")
        if segment_transcript is not None:
            catalog_transcript = source_entry.get("transcript") or {}
            if (not isinstance(segment_transcript, dict) or
                    str(segment_transcript.get("source_sha256") or "").lower() != expected_hash or
                    str(segment_transcript.get("sha256") or "").lower() != str(catalog_transcript.get("sha256") or "").lower() or
                    str(segment_transcript.get("path") or "") != str(catalog_transcript.get("path") or "")):
                _issue(issues, "SEGMENT_TRANSCRIPT_MISMATCH", "Segment transcript reference differs from its source catalog entry.", project, sid)
    start, end = _number(segment.get("source_start")), _number(segment.get("source_end"))
    if start is None or end is None or start < 0 or end <= start:
        _issue(issues, "SOURCE_WINDOW_INVALID", "Source bounds must be finite, non-negative, and increasing.", project, sid)
    else:
        duration = end - start
        sentence_start = _number(segment.get("sentence_start"))
        sentence_end = _number(segment.get("sentence_end"))
        if sentence_start is None or sentence_end is None:
            _issue(issues, "SENTENCE_BOUNDS_MISSING", "Source cuts need sentence-bound timestamps.", project, sid)
        elif sentence_start < start - 0.05 or sentence_end > end + 0.05 or sentence_end <= sentence_start:
            _issue(issues, "SENTENCE_BOUNDS_OUTSIDE_CUT", "Sentence bounds must be increasing and contained by the source cut.", project, sid)
        elif sentence_end - sentence_start > duration + 0.05:
            _issue(issues, "SENTENCE_BOUNDS_INVALID", "Sentence duration exceeds its source cut.", project, sid)

    text = str(segment.get("text") or "").strip()
    if not text:
        _issue(issues, "SEGMENT_TEXT_MISSING", "Segment has no transcript or narration text.", project, sid)
    else:
        try:
            from cut_scorer import sentence_completeness
            complete, reason = sentence_completeness(text)
            if not complete:
                _issue(issues, "SENTENCE_FRAGMENT", f"Cut text is not a complete sentence: {reason}.", project, sid)
        except Exception:
            if re.search(r"\b(?:and|or|but|because|although|which|that|to|of|with|for)$", text.casefold()):
                _issue(issues, "SENTENCE_FRAGMENT", "Cut ends on a likely dangling connector.", project, sid)

    words = segment.get("cut_words")
    if not isinstance(words, list) or not words:
        _issue(issues, "CUT_WORDS_MISSING", "Cut needs the source-aligned words used for boundary verification.", project, sid)
    elif not _words_match_transcript(words, transcript_rows or []):
        _issue(issues, "CUT_WORDS_UNBOUND", "Cut words do not match the hashed source transcript text and timestamps.", project, sid)
    elif start is not None and end is not None:
        try:
            from cut_scorer import is_inside_word, snap_cut
            recomputed = snap_cut(words, segment.get("silences") or [], start, end)
            if recomputed.get("quality") not in {"word_aligned", "caption_estimate"}:
                _issue(issues, "CUT_SCORING_FAILED", f"Cut could not be verified: {recomputed.get('quality')}.", project, sid)
            if recomputed.get("cut_inside_word") or recomputed.get("cut_inside_start_word") or recomputed.get("cut_inside_end_word"):
                _issue(issues, "CUT_INSIDE_WORD", "Recomputed cut boundary falls inside a source word.", project, sid)
            # Source speech is inaudible under a separately verified narration.
            # Its picture window need not end at a spoken sentence boundary.
            narration_picture = bool(segment.get("narration_path"))
            if not narration_picture and recomputed.get("sentence_complete") is not True:
                _issue(issues, "CUT_SENTENCE_INCOMPLETE", "Recomputed source words do not form a complete sentence.", project, sid)
            diagnostics = segment.get("cut_diagnostics")
            if not isinstance(diagnostics, dict):
                _issue(issues, "CUT_DIAGNOSTICS_MISSING", "Cut scorer diagnostics are required for review.", project, sid)
            elif diagnostics.get("quality") != recomputed.get("quality") or diagnostics.get("selected_text") != recomputed.get("selected_text"):
                _issue(issues, "CUT_DIAGNOSTICS_MISMATCH", "Recorded cut diagnostics disagree with recomputed source-word boundaries.", project, sid)

            # `snap_cut` may repair an unsafe requested edge. Independently check
            # the actual un-repaired source/FFmpeg edges against the full,
            # source-hash-bound transcript. A safe suggestion does not make an
            # unsafe requested source-audio cut safe retroactively.
            source_words = transcript_rows or []
            first_start = _number(words[0].get("start", words[0].get("start_s")))
            last_end = _number(words[-1].get("end", words[-1].get("end_s")))
            render_start = _number(segment.get("render_source_start", start))
            render_end = _number(segment.get("render_source_end", end))
            if render_start is None or render_end is None or render_start < 0 or render_end <= render_start:
                _issue(issues, "RENDER_SOURCE_WINDOW_INVALID", "Requested render source bounds must be finite, non-negative, and increasing.", project, sid)
            muted_audio = bool(segment.get("narration_path")) or any(
                marker in str(segment.get("audio_mode") or segment.get("render_audio_mode") or "").casefold()
                for marker in ("narration", "muted", "voiceover"))
            full_grounding_contains_words = (first_start is not None and last_end is not None and
                                             start <= first_start + 0.002 and end >= last_end - 0.002)
            if not full_grounding_contains_words:
                _issue(issues, "GROUNDING_WINDOW_EXCLUDES_WORD", "Declared source grounding window must contain the complete first and last selected transcript words.", project, sid)
            if not muted_audio and render_start is not None and render_end is not None:
                if is_inside_word(start, source_words) or is_inside_word(render_start, source_words):
                    _issue(issues, "CUT_INSIDE_WORD_REQUESTED", "Requested source-audio start edge falls inside a word in the full verified source transcript.", project, sid)
                if is_inside_word(end, source_words) or is_inside_word(render_end, source_words):
                    _issue(issues, "CUT_INSIDE_WORD_REQUESTED", "Requested source-audio end edge falls inside a word in the full verified source transcript.", project, sid)
                if first_start is None or last_end is None or render_start > first_start + 0.002 or render_end < last_end - 0.002:
                    _issue(issues, "CUT_EXCLUDES_SELECTED_WORD", "Requested source-audio render window must contain the complete first and last selected words.", project, sid)
            if boundary_checks is not None and render_start is not None and render_end is not None:
                suggested = snap_cut(words, segment.get("silences") or [], render_start, render_end)
                boundary_checks.append({"project": project, "segment": sid,
                    "audio_mode": "narration_source_muted" if muted_audio else "source_audio",
                    "requested_source_window": [start, end],
                    "requested_render_window": [render_start, render_end],
                    "snap_suggested_window": [suggested.get("start"), suggested.get("end")],
                    "snap_suggestion_inside_word": bool(suggested.get("cut_inside_word")),
                    "render_bounds_match_source_window": abs(render_start - start) <= 0.001 and abs(render_end - end) <= 0.001})
        except Exception as exc:
            _issue(issues, "CUT_SCORING_FAILED", f"Cut boundary verification failed: {type(exc).__name__}: {exc}.", project, sid)

    beat = str(segment.get("beat_type") or "").strip().casefold()
    if beat not in SPINE and not (project_kind == "short" and beat in {"short", "passage", "intact_passage"}):
        _issue(issues, "BEAT_TYPE_INVALID", f"Unknown story beat: {beat or '(missing)'}.", project, sid)

    evidence_ids = segment.get("evidence_ids")
    quote = str(segment.get("evidence_quote") or "").strip()
    verified = segment.get("quote_verified") is True
    has_receipt = bool(isinstance(evidence_ids, list) and any(str(x).strip() for x in evidence_ids)
                       and quote and verified)
    if beat == "receipt":
        if not has_receipt:
            _issue(issues, "RECEIPT_UNVERIFIED", "Receipt beat needs evidence IDs, a quote, and quote_verified=true.", project, sid)
        else:
            selected_transcript = [row for row in (transcript_rows or [])
                                   if start is not None and end is not None and
                                   row["end"] > start - 0.02 and row["start"] < end + 0.02]
            source_quote_text = " ".join(row["text"] for row in selected_transcript)
            if not selected_transcript or _norm(quote) not in _norm(source_quote_text):
                _issue(issues, "RECEIPT_NOT_GROUNDED", "Evidence quote is not found in the hashed transcript words inside this source window.", project, sid)
            else:
                prior_receipt = True
    # Escalation may carry a contradiction claim. Require an earlier evidenced receipt.
    if beat == "escalation":
        text_l = text.casefold()
        contradiction_markers = ("contradict", "does not match", "doesn't match", "conflict", "however", "but ")
        if any(marker in text_l for marker in contradiction_markers) and not prior_receipt:
            _issue(issues, "CONTRADICTION_WITHOUT_RECEIPT", "Contradictory escalation has no preceding verified receipt.", project, sid)

    narration_path = segment.get("narration_path")
    if narration_path:
        _source_proof(narration_path, segment.get("narration_sha256"), storage, issues,
                      project=project, segment=sid)
        narration_text = str(segment.get("narration_text") or "")
        text_hash = segment.get("narration_text_sha256")
        actual_text_hash = hashlib.sha256(narration_text.encode("utf-8")).hexdigest()
        if not narration_text or not isinstance(text_hash, str) or text_hash.lower() != actual_text_hash:
            _issue(issues, "NARRATION_TEXT_HASH_MISMATCH", "Narration text is missing or its text SHA-256 does not match.", project, sid)
        if start is not None and end is not None and _number(segment.get("audio_start")) is not None:
            audio_start, audio_end = _number(segment.get("audio_start")), _number(segment.get("audio_end"))
            if audio_end is None or audio_start < 0 or audio_end <= audio_start:
                _issue(issues, "AUDIO_WINDOW_INVALID", "Narration audio bounds must be finite, non-negative, and increasing.", project, sid)
    return prior_receipt


def _check_style(edl: dict[str, Any], storage: Storage, style_reference: str | Path | None,
                 issues: list, checks: dict[str, Any]) -> None:
    base = storage.root
    reference_value = style_reference or edl.get("style_reference") or edl.get("style_profile")
    output_value = edl.get("rendered_path")
    if not output_value:
        projects = edl.get("projects") or []
        output_value = next((p.get("output") for p in projects if isinstance(p, dict) and p.get("output")), None)
    try:
        output = _allowed_path(output_value, storage)
    except (OSError, ValueError, PermissionError) as exc:
        _issue(issues, "PATH_OUTSIDE_ROOT", f"Rendered output is outside the permitted channel data root: {exc}.")
        checks["style_fingerprint"] = {"status": "HOLD", "reason": "output path outside permitted roots"}
        return
    if not reference_value and output is not None and output.is_file():
        project_kinds = {str(p.get("kind") or "").casefold() for p in edl.get("projects", []) if isinstance(p, dict)}
        ref_name = "reference_short_portrait_fingerprint.json" if "short" in project_kinds else "reference_conversation_landscape_fingerprint.json"
        reference_value = str(base / "styles" / ref_name)
    if not reference_value:
        checks["style_fingerprint"] = {"status": "SKIP", "reason": "Style comparison runs when a rendered output is present."}
        return
    try:
        ref = _allowed_path(str(reference_value), storage, allow_code_refs=True)
    except (OSError, ValueError, PermissionError) as exc:
        _issue(issues, "PATH_OUTSIDE_ROOT", f"Style reference is outside the permitted DEV/channel data roots: {exc}.")
        checks["style_fingerprint"] = {"status": "HOLD", "reason": "reference path outside root"}
        return
    if ref is None:
        _issue(issues, "STYLE_REFERENCE_MISSING", "Configured style reference profile is unavailable.")
        checks["style_fingerprint"] = {"status": "HOLD", "reason": "reference profile unavailable"}
        return
    if not ref.is_file():
        _issue(issues, "STYLE_REFERENCE_MISSING", "Configured style reference profile is unavailable.")
        checks["style_fingerprint"] = {"status": "HOLD", "reason": "reference profile unavailable"}
        return
    if output is None or not output.is_file():
        _issue(issues, "STYLE_RENDER_MISSING", "Style check needs an existing rendered output.")
        checks["style_fingerprint"] = {"status": "HOLD", "reason": "rendered output unavailable"}
        return
    try:
        from style_fingerprint import fingerprint_video, load_profile, style_distance
        fingerprint = fingerprint_video(output)
        profile = load_profile(ref)
        distance = style_distance(fingerprint, profile)
        if distance.get("available") is not True:
            _issue(issues, "STYLE_COMPARISON_UNAVAILABLE", "Style profile has no comparable measured targets.")
            checks["style_fingerprint"] = {"status": "HOLD", "fingerprint": fingerprint, "distance": distance}
            return
        score = _number(distance.get("style_distance"))
        weights = profile.get("weights") if isinstance(profile.get("weights"), dict) else {}
        targets = profile.get("targets") if isinstance(profile.get("targets"), dict) else {}
        tolerances = profile.get("tolerances") if isinstance(profile.get("tolerances"), dict) else {}
        invalid_profile_metric = any(
            _number(targets.get(metric)) is None or _number(tolerances.get(metric)) is None or
            _number(tolerances.get(metric)) <= 0 or _number(weight) is None or _number(weight) <= 0
            for metric, weight in weights.items()
        ) or any(metric not in weights for metric in targets)
        total_weight = sum(float(x) for x in weights.values() if _number(x) is not None and float(x) > 0)
        compared_weight = sum(float(row.get("weight", 0)) for row in distance.get("metrics", [])
                              if isinstance(row, dict) and _number(row.get("weight")) is not None)
        coverage = compared_weight / total_weight if total_weight > 0 else float("nan")
        policy = profile.get("acceptance") if isinstance(profile.get("acceptance"), dict) else {}
        configured_max = policy.get("max_style_distance", profile.get("max_style_distance", profile.get("maximum_distance")))
        configured_coverage = policy.get("minimum_coverage", profile.get("minimum_coverage"))
        max_distance = _number(configured_max) if configured_max is not None else _DEFAULT_MAX_STYLE_DISTANCE
        min_coverage = _number(configured_coverage) if configured_coverage is not None else _DEFAULT_MIN_STYLE_COVERAGE
        if (invalid_profile_metric or score is None or max_distance is None or not 0 <= max_distance <= 1 or
                min_coverage is None or not 0 <= min_coverage <= 1 or
                not math.isfinite(coverage) or not math.isfinite(score)):
            _issue(issues, "STYLE_METRICS_INVALID", "Style distance, threshold, or metric coverage is invalid/non-finite.")
            checks["style_fingerprint"] = {"status": "HOLD", "fingerprint": fingerprint, "distance": distance}
            return
        passed = score <= max_distance and coverage >= min_coverage
        if not passed:
            _issue(issues, "STYLE_DISTANCE_OUT_OF_RANGE",
                   f"Style distance {score:.3f} (max {max_distance:.3f}), coverage {coverage:.3f} (min {min_coverage:.3f}).")
        checks["style_fingerprint"] = {"status": "PASS" if passed else "HOLD", "fingerprint": fingerprint,
                                       "distance": distance, "max_distance": max_distance,
                                       "metric_coverage": coverage, "minimum_coverage": min_coverage}
    except Exception as exc:
        _issue(issues, "STYLE_MEASUREMENT_FAILED", f"Style fingerprint failed: {type(exc).__name__}: {exc}")
        checks["style_fingerprint"] = {"status": "HOLD", "reason": str(exc)[:300]}


def check_flow(edl: dict[str, Any], *, root: str | Path | None = None,
               data_root: str | Path | None = None,
               verify_media: bool = False,
               style_reference: str | Path | None = None) -> dict[str, Any]:
    """Check story spine, source provenance, and optionally rendered style.

    Returns a JSON-serializable object with ``status`` (PASS/HOLD), ``issues``
    and named ``checks``. Source files and their recorded hashes are always
    checked; ``verify_media`` additionally asks FFprobe to inspect each source.
    """
    issues: list[dict[str, str]] = []
    checks: dict[str, Any] = {}
    if not isinstance(edl, dict):
        return {"status": "HOLD", "issues": [{"code": "EDL_INVALID", "message": "EDL must be a JSON object."}], "checks": {}}
    base = Path(root).resolve() if root is not None else Path.cwd().resolve()
    try:
        storage = Storage(base, data_root=data_root)
    except (OSError, ValueError, PermissionError) as exc:
        return {"status": "HOLD", "issues": [{"code": "STORAGE_POLICY_REJECTED", "message": str(exc)}], "checks": {}}
    catalog = _source_catalog(edl, storage, issues)
    cut_boundary_checks: list[dict[str, Any]] = []
    alias = edl.get("source") if isinstance(edl.get("source"), dict) else None
    if alias is not None and isinstance(edl.get("sources"), (list, dict)):
        alias_id = str(alias.get("source_id") or "").casefold()
        entry = catalog.get(alias_id)
        if entry is None:
            _issue(issues, "SOURCE_ALIAS_UNMATCHED", "Legacy source alias is not present in the sources catalog.", alias_id or None)
        else:
            if str(alias.get("sha256") or "").lower() != entry.get("_sha256"):
                _issue(issues, "SOURCE_ALIAS_MISMATCH", "Legacy source alias SHA-256 differs from the catalog.", alias_id)
            try:
                alias_path = _allowed_path(alias.get("path"), storage)
                if alias_path is None or str(alias_path).casefold() != str(entry.get("_resolved_path") or "").casefold():
                    _issue(issues, "SOURCE_ALIAS_MISMATCH", "Legacy source alias path differs from the catalog.", alias_id)
            except (OSError, ValueError, PermissionError):
                _issue(issues, "SOURCE_ALIAS_MISMATCH", "Legacy source alias path is outside permitted roots.", alias_id)
    cached_durations: dict[str, float] = {}
    for key, entry in catalog.items():
        cached_media = entry.get("media") if isinstance(entry.get("media"), dict) else {}
        duration = _number(entry.get("duration_s", entry.get("media_duration_s", cached_media.get("duration_s"))))
        if duration is not None:
            cached_durations[key] = duration
    projects = edl.get("projects")
    if not isinstance(projects, list) or not projects:
        _issue(issues, "PROJECTS_MISSING", "EDL must contain at least one project.")
        projects = []
    project_checks = []
    for pi, project in enumerate(projects):
        label = str(project.get("kind") or project.get("id") or f"project-{pi + 1}") if isinstance(project, dict) else f"project-{pi + 1}"
        if not isinstance(project, dict):
            _issue(issues, "PROJECT_INVALID", "Project must be an object.", label)
            continue
        segments = project.get("segments")
        if not isinstance(segments, list) or not segments:
            _issue(issues, "SEGMENTS_MISSING", "Project has no story segments.", label)
            continue
        beats = [str(s.get("beat_type") or "").casefold() if isinstance(s, dict) else "" for s in segments]
        kind = str(project.get("kind") or "").casefold()
        if kind == "short":
            if len(segments) != 1:
                _issue(issues, "SHORT_NOT_INTACT", "A short must use one intact source passage, not multiple beat cuts.", label)
            inherited = project.get("story_spine") or edl.get("story_spine")
            inherited_beats = [str(item.get("beat_type") or "").casefold() if isinstance(item, dict) else str(item).casefold()
                               for item in inherited] if isinstance(inherited, list) else []
            if inherited_beats != list(SPINE):
                _issue(issues, "SHORT_SPINE_MISSING", "Short must link to the ordered parent story spine.", label)
            if not project.get("parent_story_id"):
                _issue(issues, "SHORT_PARENT_MISSING", "Short has no parent_story_id linking it to the long story.", label)
            if not (project.get("parent_evidence_ids") or edl.get("parent_evidence_ids")):
                _issue(issues, "SHORT_EVIDENCE_MISSING", "Short must inherit source evidence IDs from its parent story.", label)
        elif project.get("source_dialogue_profile") is True:
            from klippingsa_source_dialogue import validate_long
            hybrid_commentary = bool(
                kind == "long" and (project.get("allow_hybrid_commentary") is True or edl.get("allow_hybrid_commentary") is True)
            )
            if hybrid_commentary:
                src_only = [
                    s for s in segments
                    if isinstance(s, dict) and not (s.get("narration_path") or s.get("narration_text"))
                ]
                if not src_only:
                    _issue(issues, "SOURCE_DIALOGUE_INVALID", "Hybrid commentary long-form requires at least one source dialogue segment.", label)
                else:
                    for issue in validate_long({**project, "segments": src_only}):
                        _issue(issues, "SOURCE_DIALOGUE_INVALID", issue, label)
            else:
                for issue in validate_long(project):
                    _issue(issues, "SOURCE_DIALOGUE_INVALID", issue, label)
            if project.get("source_dialogue_mode") == "conversation_with_receipts" and project.get("verified_receipt_sequence") is not True and (
                    any(beat not in SPINE for beat in beats) or set(beats) != set(SPINE)
                    or list(beats) != sorted(beats, key=SPINE.index)):
                _issue(issues, "STORY_ORDER_INVALID", "Conversation beats must follow the story spine.", label)
        else:
            positions = []
            for beat in SPINE:
                try:
                    positions.append(beats.index(beat))
                except ValueError:
                    _issue(issues, "STORY_STAGE_MISSING", f"Story spine is missing {beat}.", label)
                    positions.append(-1)
            if all(pos >= 0 for pos in positions) and positions != sorted(positions):
                _issue(issues, "STORY_ORDER_INVALID", "Hook, context, receipt, escalation, and resolution must remain in story order.", label)
        receipt_seen = bool(str(project.get("kind") or "").casefold() == "short" and
                            (project.get("parent_evidence_ids") or edl.get("parent_evidence_ids")))
        for si, segment in enumerate(segments):
            source_key = str(segment.get("source_id") or "").casefold() if isinstance(segment, dict) else ""
            source_entry = catalog.get(source_key)
            receipt_seen = _check_segment(segment, storage, issues, project=label, index=si,
                                          prior_receipt=receipt_seen,
                                          project_kind=str(project.get("kind") or "long").casefold(),
                                          transcript_rows=source_entry.get("_transcript_rows", []) if source_entry else [],
                                          source_entry=source_entry,
                                          boundary_checks=cut_boundary_checks)
            if isinstance(segment, dict) and source_entry is not None:
                expected_offset = _number(source_entry.get("source_time_offset"))
                segment_offset = _number(segment.get("source_time_offset"))
                if expected_offset is not None and (segment_offset is None or abs(segment_offset - expected_offset) > 1e-6):
                    _issue(issues, "SEGMENT_SOURCE_OFFSET_MISMATCH", "Segment source_time_offset differs from its catalog entry; source cuts remain local to downloaded-file seconds.", label,
                           str(segment.get("id") or si))
                elif expected_offset is None and segment.get("source_time_offset") is not None and (segment_offset is None or segment_offset < 0):
                    _issue(issues, "SOURCE_OFFSET_INVALID", "Segment source_time_offset must be finite and non-negative.", label,
                           str(segment.get("id") or si))
            cached_duration = cached_durations.get(source_key)
            if isinstance(segment, dict) and cached_duration is not None:
                segment_end = _number(segment.get("source_end"))
                if segment_end is not None and segment_end > cached_duration + 0.05:
                    _issue(issues, "SOURCE_WINDOW_EXCEEDS_MEDIA", "Source cut exceeds cached source duration metadata.", label,
                           str(segment.get("id") or si))
        project_checks.append({"project": label, "segment_count": len(segments), "beats": beats})
    checks["story_spine"] = {"required_order": list(SPINE), "projects": project_checks}
    checks["cut_boundaries"] = {"status": "HOLD" if any(issue["code"] in {
        "CUT_INSIDE_WORD_REQUESTED", "CUT_EXCLUDES_SELECTED_WORD", "GROUNDING_WINDOW_EXCLUDES_WORD",
        "RENDER_SOURCE_WINDOW_INVALID"} for issue in issues) else "PASS",
        "basis": "requested source/render edges checked against the hashed source transcript before snap repair",
        "segments": cut_boundary_checks}
    catalog_error_codes = {"SOURCE_CATALOG_MISSING", "SOURCE_CATALOG_INVALID", "SOURCE_CATALOG_DUPLICATE",
                           "SOURCE_ALIAS_UNMATCHED", "SOURCE_ALIAS_MISMATCH", "SOURCE_OFFSET_MISSING", "SOURCE_OFFSET_INVALID",
                           "SOURCE_ID_MISSING",
                           "SOURCE_PATH_MISSING", "SOURCE_HASH_MISSING", "SOURCE_FILE_MISSING", "SOURCE_HASH_MISMATCH",
                           "TRANSCRIPT_BINDING_MISSING", "EDL_SOURCE_HASH_MISSING", "TRANSCRIPT_SOURCE_MISMATCH",
                           "TRANSCRIPT_PATH_MISSING", "TRANSCRIPT_HASH_MISSING", "TRANSCRIPT_FILE_MISSING",
                           "TRANSCRIPT_HASH_MISMATCH", "TRANSCRIPT_READ_FAILED", "TRANSCRIPT_WORDS_MISSING",
                           "CONTROL_SOURCE_PROHIBITED"}
    catalog_ok = bool(catalog) and not any(issue["code"] in catalog_error_codes for issue in issues)
    checks["source_catalog"] = {"status": "PASS" if catalog_ok else "HOLD", "source_count": len(catalog),
                                 "source_ids": sorted(str(entry.get("source_id") or key) for key, entry in catalog.items()),
                                 "timestamp_basis": "source-local downloaded-file seconds; source_time_offset is metadata only"}
    checks["source_provenance"] = {"verified_by_file_hash": False, "status": "HOLD"}
    if verify_media:
        try:
            from style_fingerprint import probe_media
            media_rows = []
            durations: dict[str, float] = {}
            for pi, project in enumerate(projects):
                if not isinstance(project, dict):
                    continue
                for si, segment in enumerate(project.get("segments") or []):
                    if not isinstance(segment, dict):
                        continue
                    try:
                        path = _allowed_path(segment.get("source_path"), storage)
                    except (OSError, ValueError, PermissionError) as exc:
                        _issue(issues, "PATH_OUTSIDE_ROOT", f"Media source is outside permitted roots: {exc}.", str(project.get("kind", pi)), str(segment.get("id", si)))
                        path = None
                    if path and path.is_file():
                        try:
                            probe = probe_media(path)
                            durations[str(path)] = float(probe.get("duration_s") or 0)
                            media_rows.append({"project": project.get("kind", pi), "segment": segment.get("id", si), "probe": probe})
                        except Exception as exc:
                            _issue(issues, "MEDIA_PROBE_FAILED", f"Media probe failed: {exc}", str(project.get("kind", pi)), str(segment.get("id", si)))
            for project in projects:
                if not isinstance(project, dict):
                    continue
                for segment in project.get("segments") or []:
                    if not isinstance(segment, dict):
                        continue
                    try:
                        path = _allowed_path(segment.get("source_path"), storage)
                    except (OSError, ValueError, PermissionError):
                        path = None
                    duration = durations.get(str(path)) if path else None
                    end = _number(segment.get("source_end"))
                    if duration is not None and end is not None and end > duration + 0.05:
                        _issue(issues, "SOURCE_WINDOW_EXCEEDS_MEDIA", "Source cut exceeds probed media duration.", str(project.get("kind") or "project"), str(segment.get("id") or "segment"))
            checks["media"] = {"status": "PASS" if not any(i["code"] in {"MEDIA_PROBE_FAILED", "PATH_OUTSIDE_ROOT", "SOURCE_WINDOW_EXCEEDS_MEDIA"} for i in issues) else "HOLD", "sources": media_rows}
        except Exception as exc:
            _issue(issues, "MEDIA_PROBE_UNAVAILABLE", f"Media probing failed: {exc}")
            checks["media"] = {"status": "HOLD", "reason": str(exc)[:300]}
    _check_style(edl, storage, style_reference, issues, checks)
    provenance_codes = {"SOURCE_PATH_MISSING", "SOURCE_HASH_MISSING", "SOURCE_FILE_MISSING", "SOURCE_HASH_MISMATCH",
                        "TRANSCRIPT_BINDING_MISSING", "EDL_SOURCE_HASH_MISSING", "TRANSCRIPT_SOURCE_MISMATCH",
                        "TRANSCRIPT_PATH_MISSING", "TRANSCRIPT_HASH_MISSING", "TRANSCRIPT_FILE_MISSING",
                        "TRANSCRIPT_HASH_MISMATCH", "TRANSCRIPT_READ_FAILED", "TRANSCRIPT_WORDS_MISSING",
                        "CUT_WORDS_MISSING", "CUT_WORDS_UNBOUND", "SEGMENT_SOURCE_MISMATCH", "PATH_OUTSIDE_ROOT",
                        "CONTROL_SOURCE_PROHIBITED", "SOURCE_CATALOG_MISSING", "SOURCE_CATALOG_INVALID",
                        "SOURCE_CATALOG_DUPLICATE", "SOURCE_ALIAS_UNMATCHED", "SOURCE_ALIAS_MISMATCH",
                        "SOURCE_OFFSET_MISSING", "SOURCE_OFFSET_INVALID", "SEGMENT_SOURCE_UNCATALOGUED",
                        "SOURCE_ID_MISSING", "SEGMENT_SOURCE_PATH_MISMATCH", "SEGMENT_TRANSCRIPT_MISMATCH",
                        "SEGMENT_SOURCE_OFFSET_MISMATCH"}
    provenance_ok = not any(issue["code"] in provenance_codes for issue in issues)
    checks["source_provenance"] = {"verified_by_file_hash": provenance_ok, "status": "PASS" if provenance_ok else "HOLD"}
    return {"status": "PASS" if not issues else "HOLD", "issues": issues, "checks": checks}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edl", help="Path to EDL JSON")
    parser.add_argument("--root", help="Base directory for paths recorded in the EDL")
    parser.add_argument("--data-root", help="Explicit channel-scoped external data directory")
    parser.add_argument("--verify-media", action="store_true", help="Probe source files with FFprobe")
    parser.add_argument("--style-reference", help="JSON reference profile for actual style fingerprint comparison")
    args = parser.parse_args(argv)
    try:
        storage = Storage(args.root or Storage().root, data_root=args.data_root)
        edl_path = storage.input(args.edl)
        edl = json.loads(edl_path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(json.dumps({"status": "HOLD", "issues": [{"code": "EDL_READ_FAILED", "message": str(exc)}], "checks": {}}, indent=2))
        return 2
    result = check_flow(edl, root=args.root or storage.root, data_root=args.data_root, verify_media=args.verify_media,
                        style_reference=args.style_reference)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
