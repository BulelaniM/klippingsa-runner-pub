"""Opt-in Plan V2 contracts, cross-document validation and deterministic timing.

This module is intentionally not imported by bot.py's production render path in
Phase 2. Model proposals are planning hints; Python resolves final timecodes.
Standard-library validation remains active if `jsonschema` is not installed.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Iterable, Mapping, Sequence
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
SCHEMAS = ROOT / "schemas"
CONTRACT_SCHEMA_VERSION = "2.0.0"
ID_RE = re.compile(r"^[A-Za-z0-9_.:-]+$")
USABLE_RIGHTS = {"user_owned", "permission_obtained", "licensed", "cc0", "public_domain_verified"}
CLAIM_TYPES = {"verified_fact", "attributed_claim", "allegation", "interpretation", "disputed", "unknown"}
FACT_CHECK_STATUSES = {"approved", "needs_review", "rejected", "unverified"}

STORYGRAPH_ROOT_FIELDS = {"schema_version", "story_id", "title", "profile_id", "narration_asset_id", "chapters", "beats", "metadata"}
CHAPTER_FIELDS = {"chapter_id", "order", "title", "start_s", "end_s", "beat_ids", "notes"}
BEAT_FIELDS = {"beat_id", "chapter_id", "order", "purpose", "narrative_role", "narration_text", "narration_asset_id", "narration_start_s", "narration_end_s", "phrase_ids", "claim_ids", "evidence_ids", "source_ids", "visual_intent", "visual_category", "candidate_asset_ids", "motion_in", "motion_hold", "motion_out", "focal_point", "subtitle_policy", "audio_design_cues", "transition_intent", "continuity_constraints", "source_attribution", "notes", "warnings", "status"}
CLAIM_ROOT_FIELDS = {"schema_version", "story_id", "sources", "claims", "metadata"}
SOURCE_FIELDS = {"source_id", "source_type", "title", "publisher", "url", "local_asset_id", "publication_date", "accessed_at", "reliability_note", "sha256", "notes"}
CLAIM_FIELDS = {"claim_id", "claim_text", "claim_type", "confidence_basis", "supporting_source_ids", "contrary_source_ids", "response_or_denial_source_ids", "publication_date", "fact_check_status", "approved_narration_phrase", "legal_or_sensitivity_flag", "notes"}
ASSET_ROOT_FIELDS = {"schema_version", "story_id", "assets", "metadata"}
ASSET_FIELDS = {"asset_id", "evidence_id", "asset_type", "path", "source_url", "source_id", "rights_status", "license_name", "attribution_text", "sha256", "duration_s", "width", "height", "notes"}
EDL_ROOT_FIELDS = {"schema_version", "story_id", "profile_id", "canvas_profile", "events", "metadata"}
EDL_EVENT_FIELDS = {"event_id", "beat_id", "asset_id", "track", "timeline_start_s", "timeline_end_s", "source_in_s", "source_out_s", "timing_basis", "resolved_by_code", "transform_keyframes", "crop_mode", "overlay_ids", "mask_id", "subtitle_ids", "audio_cue_ids", "transition_in", "transition_out", "attribution_text", "source_id", "validation_status", "validation_errors", "metadata"}
MODEL_ROOT_FIELDS = {"schema_version", "story_id", "profile_id", "beats"}
MODEL_BEAT_FIELDS = {"beat_id", "chapter_id", "order", "purpose", "narrative_role", "phrase_ids", "claim_ids", "evidence_ids", "source_ids", "visual_intent", "visual_category", "candidate_asset_ids", "motion_in", "motion_hold", "motion_out", "transition_intent", "continuity_constraints", "notes", "warnings"}
FORBIDDEN_MODEL_TIME_FIELDS = {"start_s", "end_s", "source_in_s", "source_out_s", "timeline_start_s", "timeline_end_s", "source_start_s", "source_end_s", "timecode", "timecodes", "final_start", "final_end", "resolved_by_code"}
FORBIDDEN_MODEL_EXEC_FIELDS = {"command", "shell", "shell_command", "filtergraph", "filter_complex", "ffmpeg", "python_code", "executable", "raw_code"}


class ContractValidationError(ValueError):
    """Raised when a Plan V2 contract or cross-document reference is invalid."""


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _valid_id(value: Any) -> bool:
    return isinstance(value, str) and bool(ID_RE.fullmatch(value))


def _prefix(errors: list[str], prefix: str, items: Any, fields: set[str], required: set[str]) -> bool:
    if not isinstance(items, dict):
        errors.append(f"{prefix} must be an object")
        return False
    extras = sorted(set(items) - fields)
    if extras:
        errors.append(f"{prefix} has unknown properties: {', '.join(map(str, extras))}")
    missing = sorted(required - set(items))
    if missing:
        errors.append(f"{prefix} is missing required properties: {', '.join(missing)}")
    return not missing


def _unique_ids(errors: list[str], rows: Any, key: str, label: str) -> set[str]:
    found: set[str] = set()
    if not isinstance(rows, list):
        errors.append(f"{label} must be an array")
        return found
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        value = row.get(key)
        if not _valid_id(value):
            errors.append(f"{label}[{i}].{key} must be a non-empty identifier")
        elif value in found:
            errors.append(f"{label}[{i}].{key} duplicates {value!r}")
        else:
            found.add(value)
    return found


def _schema_errors(document: Any, schema_name: str) -> list[str]:
    """Use Draft 2020-12 validation when installed; structural guards also run below."""
    try:
        import jsonschema  # optional dependency
    except ImportError:
        return []
    try:
        schema = json.loads((SCHEMAS / schema_name).read_text(encoding="utf-8"))
        validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())
        result = []
        for e in sorted(validator.iter_errors(document), key=lambda x: tuple(map(str, x.absolute_path))):
            loc = ".".join(map(str, e.absolute_path)) or "$"
            result.append(f"schema {loc}: {e.message}")
        return result
    except Exception as exc:  # schema files are part of this release, so surface faults clearly
        return [f"could not validate against {schema_name}: {type(exc).__name__}: {exc}"]


def _base_root(errors: list[str], doc: Any, allowed: set[str], required: set[str], label: str) -> bool:
    if not isinstance(doc, dict):
        errors.append(f"{label} root must be an object")
        return False
    extras = sorted(set(doc) - allowed)
    if extras:
        errors.append(f"{label} has unknown root properties: {', '.join(map(str, extras))}")
    missing = sorted(required - set(doc))
    if missing:
        errors.append(f"{label} missing required properties: {', '.join(missing)}")
    if doc.get("schema_version") != CONTRACT_SCHEMA_VERSION:
        errors.append(f"{label}.schema_version must be {CONTRACT_SCHEMA_VERSION!r}")
    return not missing


def validate_storygraph(storygraph: Any) -> list[str]:
    errors: list[str] = []
    if not _base_root(errors, storygraph, STORYGRAPH_ROOT_FIELDS,
                      {"schema_version", "story_id", "title", "profile_id", "chapters", "beats"}, "StoryGraph"):
        return errors
    errors.extend(_schema_errors(storygraph, "storygraph.schema.json"))
    for key in ("story_id", "profile_id"):
        if not _valid_id(storygraph.get(key)):
            errors.append(f"StoryGraph.{key} must be a non-empty identifier")
    if not isinstance(storygraph.get("title"), str) or not storygraph.get("title", "").strip():
        errors.append("StoryGraph.title must be non-empty text")
    chapters = storygraph.get("chapters")
    if not isinstance(chapters, list) or not chapters:
        errors.append("StoryGraph.chapters must be a non-empty array")
        chapters = []
    chapter_ids = _unique_ids(errors, chapters, "chapter_id", "StoryGraph.chapters")
    for i, chapter in enumerate(chapters):
        if not isinstance(chapter, dict):
            errors.append(f"StoryGraph.chapters[{i}] must be an object")
            continue
        _prefix(errors, f"StoryGraph.chapters[{i}]", chapter, CHAPTER_FIELDS, {"chapter_id", "order", "title"})
        if not isinstance(chapter.get("order"), int) or isinstance(chapter.get("order"), bool) or chapter.get("order", -1) < 0:
            errors.append(f"StoryGraph.chapters[{i}].order must be a non-negative integer")
        for a, b in (("start_s", "end_s"),):
            if a in chapter or b in chapter:
                if not (_is_number(chapter.get(a)) and _is_number(chapter.get(b)) and 0 <= chapter[a] < chapter[b]):
                    errors.append(f"StoryGraph.chapters[{i}] has invalid {a}/{b} range")
        if "beat_ids" in chapter and not isinstance(chapter["beat_ids"], list):
            errors.append(f"StoryGraph.chapters[{i}].beat_ids must be an array")
    beats = storygraph.get("beats")
    if not isinstance(beats, list) or not beats:
        errors.append("StoryGraph.beats must be a non-empty array")
        beats = []
    beat_ids = _unique_ids(errors, beats, "beat_id", "StoryGraph.beats")
    for i, beat in enumerate(beats):
        if not isinstance(beat, dict):
            errors.append(f"StoryGraph.beats[{i}] must be an object")
            continue
        _prefix(errors, f"StoryGraph.beats[{i}]", beat, BEAT_FIELDS,
                {"beat_id", "chapter_id", "order", "purpose", "narrative_role", "narration_text", "claim_ids", "evidence_ids", "source_ids", "visual_intent", "visual_category", "candidate_asset_ids", "subtitle_policy", "transition_intent"})
        if beat.get("chapter_id") not in chapter_ids:
            errors.append(f"StoryGraph.beats[{i}].chapter_id references unknown chapter {beat.get('chapter_id')!r}")
        if not isinstance(beat.get("order"), int) or isinstance(beat.get("order"), bool) or beat.get("order", -1) < 0:
            errors.append(f"StoryGraph.beats[{i}].order must be a non-negative integer")
        for list_key in ("claim_ids", "evidence_ids", "source_ids", "candidate_asset_ids", "phrase_ids", "audio_design_cues", "continuity_constraints", "warnings"):
            if list_key in beat and not isinstance(beat[list_key], list):
                errors.append(f"StoryGraph.beats[{i}].{list_key} must be an array")
        start, end = beat.get("narration_start_s"), beat.get("narration_end_s")
        if start is not None or end is not None:
            if not (_is_number(start) and _is_number(end) and 0 <= start < end):
                errors.append(f"StoryGraph.beats[{i}] has invalid narration time range")
        focal = beat.get("focal_point")
        if focal is not None and (not isinstance(focal, dict) or not _is_number(focal.get("x")) or not _is_number(focal.get("y")) or not 0 <= focal["x"] <= 1 or not 0 <= focal["y"] <= 1 or set(focal) != {"x", "y"}):
            errors.append(f"StoryGraph.beats[{i}].focal_point must contain normalized x/y values from 0 to 1")
    # If chapter beat lists are present, references must exist and match ownership.
    beat_lookup = {b.get("beat_id"): b for b in beats if isinstance(b, dict)}
    for i, chapter in enumerate(chapters):
        if not isinstance(chapter, dict):
            continue
        for bid in chapter.get("beat_ids", []) if isinstance(chapter.get("beat_ids", []), list) else []:
            if bid not in beat_lookup:
                errors.append(f"StoryGraph.chapters[{i}].beat_ids references unknown beat {bid!r}")
            elif beat_lookup[bid].get("chapter_id") != chapter.get("chapter_id"):
                errors.append(f"StoryGraph beat {bid!r} is listed under a different chapter")
    return errors


def validate_claim_ledger(ledger: Any) -> list[str]:
    errors: list[str] = []
    if not _base_root(errors, ledger, CLAIM_ROOT_FIELDS,
                      {"schema_version", "story_id", "sources", "claims"}, "ClaimLedger"):
        return errors
    errors.extend(_schema_errors(ledger, "claim_ledger.schema.json"))
    if not _valid_id(ledger.get("story_id")):
        errors.append("ClaimLedger.story_id must be a non-empty identifier")
    sources = ledger.get("sources")
    if not isinstance(sources, list):
        errors.append("ClaimLedger.sources must be an array")
        sources = []
    source_ids = _unique_ids(errors, sources, "source_id", "ClaimLedger.sources")
    for i, src in enumerate(sources):
        if not isinstance(src, dict):
            errors.append(f"ClaimLedger.sources[{i}] must be an object")
            continue
        _prefix(errors, f"ClaimLedger.sources[{i}]", src, SOURCE_FIELDS, {"source_id", "source_type", "title"})
        if src.get("url") is not None:
            parsed = urlparse(str(src["url"]))
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                errors.append(f"ClaimLedger.sources[{i}].url must be an http(s) URL")
        for date_key in ("publication_date",):
            if src.get(date_key):
                try:
                    date.fromisoformat(str(src[date_key]))
                except ValueError:
                    errors.append(f"ClaimLedger.sources[{i}].{date_key} must use YYYY-MM-DD")
        if src.get("accessed_at"):
            try:
                datetime.fromisoformat(str(src["accessed_at"]).replace("Z", "+00:00"))
            except ValueError:
                errors.append(f"ClaimLedger.sources[{i}].accessed_at must be ISO-8601 date-time")
    claims = ledger.get("claims")
    if not isinstance(claims, list):
        errors.append("ClaimLedger.claims must be an array")
        claims = []
    claim_ids = _unique_ids(errors, claims, "claim_id", "ClaimLedger.claims")
    for i, claim in enumerate(claims):
        if not isinstance(claim, dict):
            errors.append(f"ClaimLedger.claims[{i}] must be an object")
            continue
        _prefix(errors, f"ClaimLedger.claims[{i}]", claim, CLAIM_FIELDS,
                {"claim_id", "claim_text", "claim_type", "confidence_basis", "supporting_source_ids", "contrary_source_ids", "response_or_denial_source_ids", "fact_check_status"})
        if claim.get("claim_type") not in CLAIM_TYPES:
            errors.append(f"ClaimLedger.claims[{i}].claim_type is unsupported")
        if claim.get("fact_check_status") not in FACT_CHECK_STATUSES:
            errors.append(f"ClaimLedger.claims[{i}].fact_check_status is unsupported")
        for key in ("supporting_source_ids", "contrary_source_ids", "response_or_denial_source_ids"):
            values = claim.get(key, [])
            if not isinstance(values, list):
                errors.append(f"ClaimLedger.claims[{i}].{key} must be an array")
                continue
            for source_id in values:
                if source_id not in source_ids:
                    errors.append(f"ClaimLedger.claims[{i}].{key} references unknown source {source_id!r}")
        if claim.get("claim_type") == "verified_fact" and not claim.get("supporting_source_ids"):
            errors.append(f"ClaimLedger.claims[{i}] verified_fact requires at least one supporting source")
        if claim.get("fact_check_status") == "approved" and claim.get("claim_type") in {"allegation", "attributed_claim", "disputed", "unknown"} and not (isinstance(claim.get("approved_narration_phrase"), str) and claim["approved_narration_phrase"].strip()):
            errors.append(f"ClaimLedger.claims[{i}] approved {claim.get('claim_type')} requires approved_narration_phrase that preserves attribution/uncertainty")
    return errors


def _path_errors(raw_path: Any, base_dir: str | Path | None, allowed_roots: Sequence[str | Path] | None,
                 check_files: bool, label: str) -> list[str]:
    errors: list[str] = []
    if raw_path is None:
        return errors
    if not isinstance(raw_path, str) or not raw_path.strip():
        return [f"{label} must be a non-empty path or null"]
    raw = raw_path.strip()
    # Paths belong in `path`; remote URLs belong in `source_url`.
    if urlparse(raw).scheme.lower() in {"http", "https", "ftp", "file", "javascript", "data"}:
        return [f"{label} must be a local path, not a URL"]
    # Reject UNC/network paths and traversal independent of host OS.
    normalized = raw.replace("\\", "/")
    posix = PurePosixPath(normalized)
    win = PureWindowsPath(raw)
    if normalized.startswith("//") or raw.startswith("\\\\"):
        return [f"{label} may not be a UNC/network path"]
    if ".." in posix.parts:
        return [f"{label} contains parent-directory traversal ('..')"]

    is_absolute = posix.is_absolute() or win.is_absolute()
    roots = [Path(p).expanduser().resolve() for p in (allowed_roots or [])]
    base = Path(base_dir).expanduser().resolve() if base_dir is not None else None
    if base is not None:
        roots = [base] + roots
    if is_absolute:
        if win.is_absolute() and sys.platform != "win32":
            # A Windows absolute path cannot be safely checked on POSIX without an explicit Windows-root mapping.
            if not any(str(r).lower().startswith(str(win.drive).lower()) for r in roots):
                return [f"{label} is absolute and cannot be verified inside an allowed root on this host"]
            resolved = None
        else:
            p = Path(raw).expanduser().resolve()
            if roots and not any(_within(p, r) for r in roots):
                return [f"{label} resolves outside allowed roots"]
            resolved = p
    else:
        if base is None:
            return [f"{label} is relative but no base_dir was supplied"]
        resolved = (base / Path(normalized)).resolve()
        if not _within(resolved, base):
            return [f"{label} resolves outside base_dir"]
    if check_files and resolved is not None and not resolved.is_file():
        errors.append(f"{label} does not exist as a file: {resolved}")
    return errors


def _within(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def validate_asset_manifest(manifest: Any, claim_ledger: Any = None, *, base_dir: str | Path | None = None,
                            allowed_roots: Sequence[str | Path] | None = None, check_files: bool = False) -> list[str]:
    errors: list[str] = []
    if not _base_root(errors, manifest, ASSET_ROOT_FIELDS,
                      {"schema_version", "story_id", "assets"}, "AssetManifest"):
        return errors
    errors.extend(_schema_errors(manifest, "asset_manifest.schema.json"))
    if not _valid_id(manifest.get("story_id")):
        errors.append("AssetManifest.story_id must be a non-empty identifier")
    sources = {s.get("source_id") for s in (claim_ledger or {}).get("sources", []) if isinstance(s, dict)}
    assets = manifest.get("assets")
    if not isinstance(assets, list):
        errors.append("AssetManifest.assets must be an array")
        assets = []
    _unique_ids(errors, assets, "asset_id", "AssetManifest.assets")
    evidence_ids: set[str] = set()
    for i, asset in enumerate(assets):
        if not isinstance(asset, dict):
            errors.append(f"AssetManifest.assets[{i}] must be an object")
            continue
        _prefix(errors, f"AssetManifest.assets[{i}]", asset, ASSET_FIELDS,
                {"asset_id", "asset_type", "rights_status"})
        aid = asset.get("asset_id")
        if isinstance(asset.get("evidence_id"), str) and asset["evidence_id"]:
            if asset["evidence_id"] in evidence_ids:
                errors.append(f"AssetManifest.assets[{i}].evidence_id duplicates {asset['evidence_id']!r}")
            evidence_ids.add(asset["evidence_id"])
        if not asset.get("path") and not asset.get("source_url"):
            errors.append(f"AssetManifest.assets[{i}] requires path or source_url")
        if asset.get("path"):
            errors.extend(_path_errors(asset["path"], base_dir, allowed_roots, check_files, f"AssetManifest.assets[{i}].path"))
        if asset.get("source_url"):
            url = urlparse(str(asset["source_url"]))
            if url.scheme not in {"http", "https"} or not url.netloc:
                errors.append(f"AssetManifest.assets[{i}].source_url must be http(s)")
        if asset.get("source_id") and asset["source_id"] not in sources:
            errors.append(f"AssetManifest.assets[{i}].source_id references unknown source {asset['source_id']!r}")
        if asset.get("rights_status") not in {"user_owned", "permission_obtained", "licensed", "cc0", "public_domain_verified", "review_required", "unknown", "blocked"}:
            errors.append(f"AssetManifest.assets[{i}].rights_status is unsupported")
        if asset.get("duration_s") is not None and (not _is_number(asset["duration_s"]) or asset["duration_s"] <= 0):
            errors.append(f"AssetManifest.assets[{i}].duration_s must be positive when supplied")
    return errors


def validate_timeline_edl(edl: Any, storygraph: Any, asset_manifest: Any, claim_ledger: Any = None,
                           *, publication: bool = True) -> list[str]:
    errors: list[str] = []
    if not _base_root(errors, edl, EDL_ROOT_FIELDS,
                      {"schema_version", "story_id", "profile_id", "canvas_profile", "events"}, "TimelineEDL"):
        return errors
    errors.extend(_schema_errors(edl, "edl_timeline.schema.json"))
    if edl.get("story_id") != storygraph.get("story_id"):
        errors.append("TimelineEDL.story_id does not match StoryGraph.story_id")
    if edl.get("story_id") != asset_manifest.get("story_id"):
        errors.append("TimelineEDL.story_id does not match AssetManifest.story_id")
    if claim_ledger is not None and edl.get("story_id") != claim_ledger.get("story_id"):
        errors.append("TimelineEDL.story_id does not match ClaimLedger.story_id")
    beats = {b.get("beat_id"): b for b in storygraph.get("beats", []) if isinstance(b, dict)}
    assets = {a.get("asset_id"): a for a in asset_manifest.get("assets", []) if isinstance(a, dict)}
    source_ids = {s.get("source_id") for s in (claim_ledger or {}).get("sources", []) if isinstance(s, dict)}
    events = edl.get("events")
    if not isinstance(events, list):
        errors.append("TimelineEDL.events must be an array")
        events = []
    event_ids: set[str] = set()
    ranges: list[tuple[float, float, str, dict]] = []
    total = None
    meta = edl.get("metadata")
    if isinstance(meta, dict) and meta.get("timeline_duration_s") is not None:
        total = meta["timeline_duration_s"]
        if not _is_number(total) or total <= 0:
            errors.append("TimelineEDL.metadata.timeline_duration_s must be positive")
            total = None
    for i, ev in enumerate(events):
        if not isinstance(ev, dict):
            errors.append(f"TimelineEDL.events[{i}] must be an object")
            continue
        label = f"TimelineEDL.events[{i}]"
        _prefix(errors, label, ev, EDL_EVENT_FIELDS,
                {"event_id", "beat_id", "asset_id", "track", "timeline_start_s", "timeline_end_s", "timing_basis", "resolved_by_code", "validation_status", "validation_errors"})
        eid, bid, aid = ev.get("event_id"), ev.get("beat_id"), ev.get("asset_id")
        if not _valid_id(eid):
            errors.append(f"{label}.event_id is invalid")
        elif eid in event_ids:
            errors.append(f"{label}.event_id duplicates {eid!r}")
        event_ids.add(eid) if _valid_id(eid) else None
        if bid not in beats:
            errors.append(f"{label}.beat_id references unknown beat {bid!r}")
        if aid not in assets:
            errors.append(f"{label}.asset_id references unknown asset {aid!r}")
        try:
            ts, te = ev["timeline_start_s"], ev["timeline_end_s"]
            if not (_is_number(ts) and _is_number(te) and 0 <= ts < te):
                errors.append(f"{label} has invalid timeline range; expected 0 <= start < end")
            else:
                if total is not None and te > total + 0.001:
                    errors.append(f"{label}.timeline_end_s exceeds EDL timeline_duration_s")
                ranges.append((float(ts), float(te), str(eid), ev))
        except (KeyError, TypeError):
            errors.append(f"{label} requires numeric timeline_start_s/timeline_end_s")
        sin, sout = ev.get("source_in_s"), ev.get("source_out_s")
        if (sin is None) != (sout is None):
            errors.append(f"{label} must provide both source_in_s and source_out_s or neither")
        if sin is not None and sout is not None:
            if not (_is_number(sin) and _is_number(sout) and 0 <= sin < sout):
                errors.append(f"{label} has invalid source range; expected 0 <= source_in_s < source_out_s")
            elif aid in assets:
                duration = assets[aid].get("duration_s")
                if duration is not None and sout > duration + 0.001:
                    errors.append(f"{label}.source_out_s exceeds source asset duration")
                if duration is None and assets[aid].get("asset_type") in {"source_video", "source_audio", "narration", "music", "sfx"}:
                    errors.append(f"{label} time-based asset has no duration_s to validate source range")
        if ev.get("source_id") and ev.get("source_id") not in source_ids:
            errors.append(f"{label}.source_id references unknown source {ev.get('source_id')!r}")
        if ev.get("resolved_by_code") is not True:
            errors.append(f"{label}.resolved_by_code must be true; model-supplied final times are not accepted")
        if ev.get("validation_status") == "rejected":
            errors.append(f"{label} is marked rejected")
        if publication and ev.get("validation_status") != "valid":
            errors.append(f"{label}.validation_status must be 'valid' for publication")
        if ev.get("validation_errors"):
            errors.append(f"{label} has recorded validation_errors")
        for cue_list in ("overlay_ids", "subtitle_ids", "audio_cue_ids"):
            if cue_list in ev and not isinstance(ev[cue_list], list):
                errors.append(f"{label}.{cue_list} must be an array")
        if publication and aid in assets and assets[aid].get("rights_status") not in USABLE_RIGHTS:
            errors.append(f"{label} uses asset with non-cleared rights_status {assets[aid].get('rights_status')!r}")
        if publication and aid in assets and not assets[aid].get("path"):
            errors.append(f"{label} asset has no local path materialized for rendering")
    # Overlapping primary video events are allowed only when explicitly joined by a transition.
    video = sorted((r for r in ranges if r[3].get("track") == "video"), key=lambda r: (r[0], r[1]))
    for left, right in zip(video, video[1:]):
        if right[0] < left[1] - 0.001 and not (left[3].get("transition_out") or right[3].get("transition_in")):
            errors.append(f"primary video events overlap without an explicit transition: {left[2]} and {right[2]}")
    return errors


def validate_bundle(storygraph: Any, claim_ledger: Any, asset_manifest: Any, edl: Any, *,
                    base_dir: str | Path | None = None, allowed_roots: Sequence[str | Path] | None = None,
                    check_files: bool = False, publication: bool = True) -> list[str]:
    """Validate four linked contracts and their IDs/time/path/claim/rights rules."""
    errors: list[str] = []
    errors.extend(validate_storygraph(storygraph))
    errors.extend(validate_claim_ledger(claim_ledger))
    errors.extend(validate_asset_manifest(asset_manifest, claim_ledger, base_dir=base_dir,
                                          allowed_roots=allowed_roots, check_files=check_files))
    # Only cross-document validation depends on all documents being valid roots.
    for label, obj in (("StoryGraph", storygraph), ("ClaimLedger", claim_ledger), ("AssetManifest", asset_manifest)):
        if not isinstance(obj, dict):
            return errors + [f"cannot cross-validate because {label} is not an object"]
    story_id = storygraph.get("story_id")
    for label, obj in (("ClaimLedger", claim_ledger), ("AssetManifest", asset_manifest), ("TimelineEDL", edl)):
        if isinstance(obj, dict) and obj.get("story_id") != story_id:
            errors.append(f"{label}.story_id does not match StoryGraph.story_id")

    source_ids = {s.get("source_id") for s in claim_ledger.get("sources", []) if isinstance(s, dict)}
    claims = {c.get("claim_id"): c for c in claim_ledger.get("claims", []) if isinstance(c, dict)}
    assets = {a.get("asset_id"): a for a in asset_manifest.get("assets", []) if isinstance(a, dict)}
    evidence_ids = set(assets)
    evidence_ids.update(a.get("evidence_id") for a in assets.values() if a.get("evidence_id"))
    for si, src in enumerate(claim_ledger.get("sources", [])):
        if isinstance(src, dict) and src.get("local_asset_id") and src["local_asset_id"] not in assets:
            errors.append(f"ClaimLedger.sources[{si}].local_asset_id references unknown asset {src['local_asset_id']!r}")
    for bi, beat in enumerate(storygraph.get("beats", [])):
        if not isinstance(beat, dict):
            continue
        for key, known in (("claim_ids", set(claims)), ("evidence_ids", evidence_ids), ("source_ids", source_ids), ("candidate_asset_ids", set(assets))):
            for ident in beat.get(key, []) if isinstance(beat.get(key, []), list) else []:
                if ident not in known:
                    errors.append(f"StoryGraph.beats[{bi}].{key} references unknown ID {ident!r}")
        for claim_id in beat.get("claim_ids", []) if isinstance(beat.get("claim_ids", []), list) else []:
            claim = claims.get(claim_id)
            if not claim:
                continue
            if publication and claim.get("fact_check_status") != "approved":
                errors.append(f"StoryGraph.beats[{bi}] uses claim {claim_id!r} with fact_check_status {claim.get('fact_check_status')!r}")
            if claim.get("claim_type") == "verified_fact" and not claim.get("supporting_source_ids"):
                errors.append(f"claim {claim_id!r} has no supporting sources and cannot be treated as verified")
            if publication and claim.get("claim_type") in {"unknown", "disputed"} and not (claim.get("approved_narration_phrase") or "").strip():
                errors.append(f"claim {claim_id!r} needs an approved narration phrase preserving uncertainty/dispute")
        narr_asset_id = beat.get("narration_asset_id")
        if narr_asset_id and narr_asset_id not in assets:
            errors.append(f"StoryGraph.beats[{bi}].narration_asset_id references unknown asset {narr_asset_id!r}")
        elif narr_asset_id and assets[narr_asset_id].get("duration_s") is not None and beat.get("narration_end_s") is not None and beat["narration_end_s"] > assets[narr_asset_id]["duration_s"] + 0.001:
            errors.append(f"StoryGraph.beats[{bi}].narration_end_s exceeds narration asset duration")
    root_narration = storygraph.get("narration_asset_id")
    if root_narration and root_narration not in assets:
        errors.append(f"StoryGraph.narration_asset_id references unknown asset {root_narration!r}")

    if isinstance(edl, dict):
        errors.extend(validate_timeline_edl(edl, storygraph, asset_manifest, claim_ledger, publication=publication))
    return _dedupe(errors)


def _dedupe(items: Iterable[str]) -> list[str]:
    out = []
    seen = set()
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def resolve_word_range(word_timings: Sequence[Mapping[str, Any]], start_word_index: int,
                       end_word_index: int, source_duration_s: float, *, allow_estimated: bool = False) -> dict[str, Any]:
    """Resolve an inclusive zero-based word index range deterministically to source seconds."""
    if not isinstance(start_word_index, int) or isinstance(start_word_index, bool) or not isinstance(end_word_index, int) or isinstance(end_word_index, bool):
        raise ContractValidationError("word indexes must be integers")
    if start_word_index < 0 or end_word_index < start_word_index or end_word_index >= len(word_timings):
        raise ContractValidationError("word range is outside the known word-timing inventory")
    if not _is_number(source_duration_s) or source_duration_s <= 0:
        raise ContractValidationError("source_duration_s must be positive")
    words = list(word_timings)
    prev_start = -1.0
    for i, word in enumerate(words):
        try:
            start, end = word["start_s"], word["end_s"]
        except (TypeError, KeyError):
            raise ContractValidationError(f"word_timings[{i}] lacks start_s/end_s")
        if not (_is_number(start) and _is_number(end) and 0 <= start < end <= source_duration_s + 0.001):
            raise ContractValidationError(f"word_timings[{i}] has invalid or out-of-source timing")
        if start < prev_start:
            raise ContractValidationError("word timings are not in deterministic source order")
        prev_start = float(start)
        basis = word.get("timing_source", "unknown")
        if basis not in {"aligned", "manual"} and not (allow_estimated and basis == "estimated"):
            raise ContractValidationError(f"word_timings[{i}] timing_source {basis!r} is not authoritative")
    start = float(words[start_word_index]["start_s"])
    end = float(words[end_word_index]["end_s"])
    if not 0 <= start < end <= source_duration_s + 0.001:
        raise ContractValidationError("resolved word range is outside source duration")
    return {"source_start_s": start, "source_end_s": end, "start_word_index": start_word_index,
            "end_word_index": end_word_index, "resolved_by_code": True, "timing_basis": "word_timestamps"}


def validate_model_payload(payload: Any, *, known_story_id: str, known_profile_ids: set[str],
                           known_chapter_ids: set[str], known_phrase_ids: set[str], known_claim_ids: set[str],
                           known_evidence_ids: set[str], known_source_ids: set[str], known_asset_ids: set[str]) -> list[str]:
    """Validate model-authored intent only; final timestamps, paths and code are forbidden."""
    errors: list[str] = []
    if not _base_root(errors, payload, MODEL_ROOT_FIELDS,
                      {"schema_version", "story_id", "profile_id", "beats"}, "ModelDirectorPayload"):
        return errors
    errors.extend(_schema_errors(payload, "model_director_payload.schema.json"))
    if payload.get("story_id") != known_story_id:
        errors.append("ModelDirectorPayload.story_id does not match the requested story")
    if payload.get("profile_id") not in known_profile_ids:
        errors.append(f"ModelDirectorPayload.profile_id is not an approved profile: {payload.get('profile_id')!r}")
    beats = payload.get("beats")
    if not isinstance(beats, list) or not beats:
        errors.append("ModelDirectorPayload.beats must be a non-empty array")
        beats = []
    _unique_ids(errors, beats, "beat_id", "ModelDirectorPayload.beats")
    reference_sets = {"phrase_ids": known_phrase_ids, "claim_ids": known_claim_ids, "evidence_ids": known_evidence_ids, "source_ids": known_source_ids, "candidate_asset_ids": known_asset_ids}
    for i, beat in enumerate(beats):
        if not isinstance(beat, dict):
            errors.append(f"ModelDirectorPayload.beats[{i}] must be an object")
            continue
        _prefix(errors, f"ModelDirectorPayload.beats[{i}]", beat, MODEL_BEAT_FIELDS,
                {"beat_id", "chapter_id", "order", "purpose", "narrative_role", "phrase_ids", "claim_ids", "evidence_ids", "source_ids", "visual_intent", "visual_category", "candidate_asset_ids", "transition_intent"})
        for key in FORBIDDEN_MODEL_TIME_FIELDS & set(beat):
            errors.append(f"ModelDirectorPayload.beats[{i}].{key} is forbidden; Python resolves final timecodes from word/phrase inventory")
        for key in FORBIDDEN_MODEL_EXEC_FIELDS & set(beat):
            errors.append(f"ModelDirectorPayload.beats[{i}].{key} is forbidden executable/filter content")
        if beat.get("chapter_id") not in known_chapter_ids:
            errors.append(f"ModelDirectorPayload.beats[{i}].chapter_id references unknown chapter {beat.get('chapter_id')!r}")
        for key, known in reference_sets.items():
            values = beat.get(key, [])
            if not isinstance(values, list):
                errors.append(f"ModelDirectorPayload.beats[{i}].{key} must be an array")
                continue
            for ident in values:
                if ident not in known:
                    errors.append(f"ModelDirectorPayload.beats[{i}].{key} references unknown ID {ident!r}")
    return _dedupe(errors)


def resolve_model_beat_timings(payload: Mapping[str, Any], phrase_inventory: Mapping[str, Mapping[str, int]],
                               word_timings: Sequence[Mapping[str, Any]], source_duration_s: float,
                               *, allow_estimated: bool = False) -> list[dict[str, Any]]:
    """Resolve each proposed beat to times using known phrase IDs and aligned word timing."""
    resolved: list[dict[str, Any]] = []
    for i, beat in enumerate(payload.get("beats", [])):
        phrase_ids = beat.get("phrase_ids", [])
        if not phrase_ids:
            raise ContractValidationError(f"beats[{i}] has no phrase_ids to resolve")
        missing = [pid for pid in phrase_ids if pid not in phrase_inventory]
        if missing:
            raise ContractValidationError(f"beats[{i}] references unknown phrase IDs: {', '.join(map(str, missing))}")
        first = phrase_inventory[phrase_ids[0]]["start_word_index"]
        last = phrase_inventory[phrase_ids[-1]]["end_word_index"]
        times = resolve_word_range(word_timings, int(first), int(last), source_duration_s, allow_estimated=allow_estimated)
        row = dict(beat)
        row.update(times)
        row["status"] = "resolved_by_code"
        resolved.append(row)
    return resolved


def _load_json(path: str | Path, label: str) -> Any:
    p = Path(path)
    try:
        with p.open("r", encoding="utf-8-sig") as stream:
            return json.load(stream)
    except OSError as exc:
        raise ContractValidationError(f"{label} could not be read: {p}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ContractValidationError(f"{label} is not valid JSON: {p}: {exc}") from exc


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Opt-in Plan V2 contract validator (production render path remains unchanged)")
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("validate-bundle", help="Validate linked StoryGraph, ClaimLedger, AssetManifest and timeline EDL")
    check.add_argument("--storygraph", required=True)
    check.add_argument("--claim-ledger", required=True)
    check.add_argument("--asset-manifest", required=True)
    check.add_argument("--edl", required=True)
    check.add_argument("--base-dir", default=".")
    check.add_argument("--allowed-root", action="append", default=[])
    check.add_argument("--check-files", action="store_true", help="Require local asset paths to exist")
    check.add_argument("--model-payload", help="Optional strict model-authored proposal JSON to validate against this bundle’s known IDs")
    check.add_argument("--draft", action="store_true", help="Allow non-approved claims and non-cleared rights for draft review, but never ignore ID/time/path errors")
    time_cmd = sub.add_parser("resolve-word-range", help="Resolve inclusive word indexes against trusted timings")
    time_cmd.add_argument("--word-timings", required=True, help="JSON array of word timing objects")
    time_cmd.add_argument("--start-word", required=True, type=int)
    time_cmd.add_argument("--end-word", required=True, type=int)
    time_cmd.add_argument("--source-duration", required=True, type=float)
    time_cmd.add_argument("--allow-estimated", action="store_true")
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.command == "validate-bundle":
            base = Path(args.base_dir).expanduser().resolve()
            docs = {
                "storygraph": _load_json(args.storygraph, "StoryGraph"),
                "claim_ledger": _load_json(args.claim_ledger, "ClaimLedger"),
                "asset_manifest": _load_json(args.asset_manifest, "AssetManifest"),
                "edl": _load_json(args.edl, "TimelineEDL")
            }
            errors = validate_bundle(docs["storygraph"], docs["claim_ledger"], docs["asset_manifest"], docs["edl"], base_dir=base,
                                    allowed_roots=args.allowed_root, check_files=args.check_files, publication=not args.draft)
            if args.model_payload:
                model_doc = _load_json(args.model_payload, "ModelDirectorPayload")
                known_phrases = {pid for beat in docs["storygraph"].get("beats", []) if isinstance(beat, dict)
                                 for pid in beat.get("phrase_ids", []) if isinstance(beat.get("phrase_ids", []), list)}
                known_claims = {c.get("claim_id") for c in docs["claim_ledger"].get("claims", []) if isinstance(c, dict)}
                known_sources = {s.get("source_id") for s in docs["claim_ledger"].get("sources", []) if isinstance(s, dict)}
                known_assets = {a.get("asset_id") for a in docs["asset_manifest"].get("assets", []) if isinstance(a, dict)}
                known_evidence = set(known_assets) | {a.get("evidence_id") for a in docs["asset_manifest"].get("assets", []) if isinstance(a, dict) and a.get("evidence_id")}
                errors.extend(validate_model_payload(model_doc, known_story_id=str(docs["storygraph"].get("story_id", "")),
                    known_profile_ids={str(docs["storygraph"].get("profile_id", ""))},
                    known_chapter_ids={c.get("chapter_id") for c in docs["storygraph"].get("chapters", []) if isinstance(c, dict)},
                    known_phrase_ids=known_phrases, known_claim_ids=known_claims, known_evidence_ids=known_evidence,
                    known_source_ids=known_sources, known_asset_ids=known_assets))
            print(json.dumps({"valid": not errors, "mode": "draft" if args.draft else "publication", "errors": _dedupe(errors),
                              "schemas_dir": str(SCHEMAS), "production_render_path_integrated": False}, indent=2))
            return 0 if not errors else 1
        word_timings = _load_json(args.word_timings, "word timings")
        result = resolve_word_range(word_timings, args.start_word, args.end_word, args.source_duration, allow_estimated=args.allow_estimated)
        print(json.dumps(result, indent=2))
        return 0
    except ContractValidationError as exc:
        print(json.dumps({"valid": False, "error": str(exc)}, indent=2), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
