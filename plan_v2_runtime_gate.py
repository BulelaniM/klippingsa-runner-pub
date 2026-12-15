"""Opt-in bridge from the legacy saved output plan into Plan V2 contracts.

The adapter is deliberately conservative: it validates clip order, source ranges,
source IDs, durations, and linked contract shape. It does not infer claim approval
or asset rights. Draft mode may preflight the current legacy plan; publication mode
requires a hand-reviewed, fully linked Plan V2 bundle bound to the exact saved plan.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

CONTRACT_FILENAMES = {
    "storygraph": "storygraph.json",
    "claim_ledger": "claim_ledger.json",
    "asset_manifest": "asset_manifest.json",
    "edl": "edl_timeline.json",
}
SCHEMA_VERSION = "2.0.0"


class PlanV2GateError(RuntimeError):
    """The opt-in Plan V2 render preflight rejected a saved plan."""


def _num(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result == result and abs(result) != float("inf") else None


def _valid_range(start: Any, end: Any) -> bool:
    a, b = _num(start), _num(end)
    return a is not None and b is not None and 0 <= a < b


def _id(prefix: str, raw: Any, suffix: str = "") -> str:
    text = re.sub(r"[^A-Za-z0-9_.:-]+", "_", str(raw or "item")).strip("_.:-") or "item"
    value = f"{prefix}_{text}{suffix}"
    return value[:150]


def _iso_date(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    if re.fullmatch(r"\d{8}", value):
        return f"{value[:4]}-{value[4:6]}-{value[6:8]}"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        try:
            datetime.strptime(value, "%Y-%m-%d")
            return value
        except ValueError:
            return None
    return None


def _canonical_json(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")


def saved_plan_digest(plan: Mapping[str, Any], spec: Mapping[str, Any]) -> str:
    """Bind a reviewed contract bundle to the selected native output and its sources."""
    selected_vids = sorted({str(row.get("vid")) for row in spec.get("items", [])
                            if isinstance(row, dict) and row.get("vid")})
    src_rows = []
    for row in plan.get("sources", []) if isinstance(plan.get("sources"), list) else []:
        if not isinstance(row, dict) or str(row.get("id")) not in selected_vids:
            continue
        src_rows.append({k: row.get(k) for k in ("id", "title", "channel", "date", "duration")})
    payload = {"topic": plan.get("topic"), "output": spec, "source_facts": src_rows}
    return hashlib.sha256(_canonical_json(payload)).hexdigest()


def _source_index(plan: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    sources = plan.get("sources")
    if isinstance(sources, list):
        for row in sources:
            if isinstance(row, dict) and row.get("id"):
                out[str(row["id"])] = row
    return out


def adapt_legacy_output(plan: Mapping[str, Any], spec: Mapping[str, Any], stamp: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Map a saved legacy output to a draft-only Plan V2 bundle.

    Non-clip cards and auxiliary visuals are noted but not asserted to be contract-
    validated. Source rights and fact approvals remain unknown rather than invented.
    """
    output_id = str(spec.get("id") or "output")
    digest = saved_plan_digest(plan, spec)
    story_id = _id("STORY", f"{stamp}_{output_id}")
    profile_id = _id("PROFILE", spec.get("profile") or "other")
    source_by_id = _source_index(plan)
    items = spec.get("items")
    if not isinstance(items, list) or not items:
        raise PlanV2GateError(f"output {output_id!r} has no item list")

    clip_rows: list[tuple[int, dict[str, Any]]] = [
        (index, item) for index, item in enumerate(items)
        if isinstance(item, dict) and item.get("k") == "clip"
    ]
    if not clip_rows:
        raise PlanV2GateError(f"output {output_id!r} has no primary clip items to adapt")

    warnings: list[str] = [
        "Draft bridge only validates primary clip IDs/order/timing and linked references.",
        "Claim approval was not inferred: claim ledger starts empty and all beats require editorial/fact review.",
        "Asset rights were not inferred: source assets use rights_status='unknown'.",
    ]
    omitted: list[dict[str, Any]] = []
    unmapped_features: list[dict[str, Any]] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            omitted.append({"index": index, "reason": "item is not an object"})
            unmapped_features.append({"item_index": index, "feature": "legacy_item"})
            continue
        if item.get("k") != "clip":
            kind = str(item.get("k") or "unknown")
            omitted.append({"index": index, "kind": kind,
                            "reason": "non-clip item not mapped by the conservative bridge"})
            unmapped_features.append({"item_index": index, "feature": "legacy_item", "kind": kind})
        if isinstance(item.get("visuals"), list) and item["visuals"]:
            warnings.append(f"item {index} has {len(item['visuals'])} auxiliary visual(s) not represented as separate EDL events")
            for visual_index, _visual in enumerate(item["visuals"]):
                unmapped_features.append({"item_index": index, "feature": "visual", "visual_index": visual_index})
        for feature_name in ("overlay_text", "reaction", "effect", "subscribe_overlay"):
            value = item.get(feature_name)
            if (feature_name == "subscribe_overlay" and bool(value)) or (feature_name != "subscribe_overlay" and value not in (None, "", False)):
                unmapped_features.append({"item_index": index, "feature": feature_name})

    source_records: dict[str, dict[str, Any]] = {}
    asset_records: dict[str, dict[str, Any]] = {}
    chapters: list[dict[str, Any]] = []
    chapter_by_title: dict[str, dict[str, Any]] = {}
    beats: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    errors: list[str] = []
    timeline_cursor = 0.0

    role_map = {
        "hook": "hook", "setup": "setup", "context": "context", "evidence": "evidence_reveal",
        "escalation": "consequence", "reaction": "reaction", "response": "counterpoint",
        "consequence": "consequence", "aftermath": "resolution", "resolution": "resolution",
        "cta": "cta", "claim": "claim", "counterpoint": "counterpoint",
        "transition": "transition",
    }

    for order, (original_index, item) in enumerate(clip_rows):
        vid = str(item.get("vid") or "").strip()
        source_in, source_out = _num(item.get("s")), _num(item.get("e"))
        if not vid:
            errors.append(f"items[{original_index}] clip is missing source video id")
            continue
        if source_in is None or source_out is None or not (0 <= source_in < source_out):
            errors.append(f"items[{original_index}] clip {vid!r} has an invalid source range")
            continue

        src = source_by_id.get(vid, {})
        duration = _num(src.get("duration", src.get("duration_s")))
        if duration is None or duration <= 0:
            errors.append(f"items[{original_index}] source {vid!r} has no known positive source duration")
        elif source_out > duration + 0.001:
            errors.append(f"items[{original_index}] source range ends at {source_out:.3f}s beyond {vid!r} duration {duration:.3f}s")

        source_id = _id("SRC", vid)
        asset_id = _id("AS", vid)
        title = str(item.get("source_title") or src.get("title") or f"Source video {vid}")[:1000]
        publisher = str(item.get("source_channel") or src.get("channel") or "")[:500]
        url = str(item.get("source_url") or f"https://www.youtube.com/watch?v={vid}")
        if source_id not in source_records:
            source_row: dict[str, Any] = {
                "source_id": source_id,
                "source_type": "other",
                "title": title,
                "publisher": publisher or None,
                "url": url,
                "reliability_note": "Traceability only; source quality and reuse rights require separate review.",
                "notes": "Generated from legacy saved plan; no claim approval inferred.",
            }
            published = _iso_date(item.get("source_date") or src.get("date"))
            if published:
                source_row["publication_date"] = published
            source_records[source_id] = source_row
            asset_records[asset_id] = {
                "asset_id": asset_id,
                "asset_type": "source_video",
                "source_url": url,
                "source_id": source_id,
                "rights_status": "unknown",
                "duration_s": duration if duration and duration > 0 else None,
                "notes": "Rights not inferred; publication must provide a cleared local path and reviewed rights status.",
            }

        chapter_title = str(item.get("chapter") or "Output timeline").strip()[:300] or "Output timeline"
        if chapter_title not in chapter_by_title:
            chapter_id = _id("CH", chapter_title, f"_{len(chapters) + 1:03d}")
            row = {"chapter_id": chapter_id, "order": len(chapters), "title": chapter_title,
                   "start_s": timeline_cursor, "end_s": timeline_cursor + (source_out - source_in), "beat_ids": []}
            chapters.append(row)
            chapter_by_title[chapter_title] = row
        chapter = chapter_by_title[chapter_title]

        beat_id = _id("BEAT", item.get("mid") or f"item_{original_index + 1}", f"_{order + 1:03d}")
        excerpt = str(item.get("transcript_excerpt") or item.get("editorial_summary") or title).strip()[:12000]
        if not excerpt:
            excerpt = "Transcript excerpt unavailable; manual editorial review required."
        role = role_map.get(str(item.get("role") or "").strip().lower(), "other")
        summary = str(item.get("editorial_summary") or "Review this source segment in its original context.")[:1000]
        beat = {
            "beat_id": beat_id,
            "chapter_id": chapter["chapter_id"],
            "order": order,
            "purpose": summary or "Review saved source segment",
            "narrative_role": role,
            "narration_text": excerpt,
            "claim_ids": [],
            "evidence_ids": [],
            "source_ids": [source_id],
            "visual_intent": "Use the selected source interval only if it supports this beat; review visual relevance manually.",
            "visual_category": "other",
            "candidate_asset_ids": [asset_id],
            "subtitle_policy": "review_required",
            "transition_intent": "Preserve saved edit order; review cut and transition manually.",
            "continuity_constraints": ["Preserve source attribution and uncertainty language.",
                                       "Review captions against source-burned text and sensitive graphic screens."],
            "source_attribution": (f"{title} — {publisher}" if publisher else title)[:1000],
            "warnings": ["Legacy-plan bridge does not approve claims, rights, or visual suitability."],
            "status": "review_required",
            "notes": f"Legacy item index {original_index}; boundary_quality={str(item.get('boundary_quality') or 'unknown')}.",
        }
        beats.append(beat)
        chapter["beat_ids"].append(beat_id)
        chapter["start_s"] = min(float(chapter["start_s"]), timeline_cursor)
        chapter["end_s"] = max(float(chapter["end_s"]), timeline_cursor + (source_out - source_in))

        boundary = str(item.get("boundary_quality") or "unknown").lower()
        timing_basis = "word_timestamps" if boundary == "word_aligned" else "manual" if boundary == "manual" else "source_time"
        event = {
            "event_id": _id("EVT", f"{original_index + 1:03d}"),
            "beat_id": beat_id,
            "asset_id": asset_id,
            "track": "video",
            "timeline_start_s": round(timeline_cursor, 6),
            "timeline_end_s": round(timeline_cursor + (source_out - source_in), 6),
            "source_in_s": source_in,
            "source_out_s": source_out,
            "timing_basis": timing_basis,
            # The bridge derives a sequential timeline from the saved source ranges;
            # `timing_basis` preserves whether the source boundary was word-aligned.
            "resolved_by_code": True,
            "transform_keyframes": [],
            "crop_mode": "evidence_safe",
            "overlay_ids": [],
            "subtitle_ids": [],
            "audio_cue_ids": [],
            "transition_in": "",
            "transition_out": "",
            "attribution_text": title[:2000],
            "source_id": source_id,
            "validation_status": "review_required",
            "validation_errors": [],
            "metadata": {"legacy_item_index": original_index, "legacy_feature": "primary_clip",
                         "boundary_quality": boundary},
        }
        events.append(event)
        timeline_cursor += source_out - source_in

    if errors:
        raise PlanV2GateError("Plan V2 legacy adapter could not validate source ranges: " + " | ".join(errors[:8]))
    if not beats or not events:
        raise PlanV2GateError(f"output {output_id!r} produced no valid clip beats/events")

    digest_meta = {
        "legacy_source_stamp": str(stamp),
        "legacy_output_id": output_id,
        "legacy_plan_sha256": digest,
        "bridge": "legacy_saved_plan_adapter_v1",
        "validation_scope": "primary_clip_order_source_ranges_and_cross_references_only",
        "omitted_items": omitted,
        "unmapped_features": unmapped_features,
        "warnings": warnings,
    }
    storygraph = {
        "schema_version": SCHEMA_VERSION, "story_id": story_id,
        "title": str(spec.get("title") or plan.get("topic") or output_id)[:300],
        "profile_id": profile_id, "chapters": chapters, "beats": beats,
        "metadata": dict(digest_meta),
    }
    claim_ledger = {
        "schema_version": SCHEMA_VERSION, "story_id": story_id,
        "sources": list(source_records.values()), "claims": [],
        "metadata": {**digest_meta, "claims_imported": False},
    }
    asset_manifest = {
        "schema_version": SCHEMA_VERSION, "story_id": story_id,
        "assets": list(asset_records.values()),
        "metadata": {**digest_meta, "rights_inferred": False},
    }
    edl = {
        "schema_version": SCHEMA_VERSION, "story_id": story_id,
        "profile_id": profile_id,
        "canvas_profile": "portrait_9x16" if str(spec.get("profile")) in {"short", "teaser"} else "landscape_16x9",
        "events": events,
        "metadata": {**digest_meta, "timeline_duration_s": round(timeline_cursor, 6),
                      "resolved_by": "python_legacy_plan_adapter", "timeline_mode": "sequential_duration_estimate"},
    }
    report = {
        "status": "draft_built",
        "mode": "draft",
        "stamp": str(stamp),
        "output_id": output_id,
        "legacy_plan_sha256": digest,
        "clip_count": len(events),
        "source_count": len(source_records),
        "claim_count": 0,
        "asset_count": len(asset_records),
        "omitted_item_count": len(omitted),
        "unmapped_feature_count": len(unmapped_features),
        "unmapped_features": unmapped_features,
        "warnings": warnings,
    }
    return storygraph, claim_ledger, asset_manifest, edl, report


def _read_json(path: Path, label: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as exc:
        raise PlanV2GateError(f"publication bundle missing {label}: {path}") from exc
    except json.JSONDecodeError as exc:
        raise PlanV2GateError(f"publication bundle has invalid JSON for {label}: {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise PlanV2GateError(f"publication bundle {label} root must be a JSON object: {path}")
    return value


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _validate_publication_binding(docs: Mapping[str, Any], *, stamp: str, output_id: str, digest: str, profile_id: str,
                                  expected_edl: Mapping[str, Any], adapter_report: Mapping[str, Any]) -> list[str]:
    errors: list[str] = []
    for label in ("storygraph", "claim_ledger", "asset_manifest", "edl"):
        metadata = docs[label].get("metadata")
        if not isinstance(metadata, dict):
            errors.append(f"publication {label}.metadata must bind the contract to the saved plan")
            continue
        if metadata.get("legacy_source_stamp") != str(stamp):
            errors.append(f"publication {label} legacy_source_stamp does not match {stamp!r}")
        if metadata.get("legacy_output_id") != str(output_id):
            errors.append(f"publication {label} legacy_output_id does not match {output_id!r}")
        if metadata.get("legacy_plan_sha256") != digest:
            errors.append(f"publication {label} legacy_plan_sha256 is stale or missing")
    storygraph = docs["storygraph"]
    edl = docs["edl"]
    if storygraph.get("profile_id") != profile_id:
        errors.append("publication StoryGraph.profile_id does not match the saved output profile")
    if edl.get("profile_id") != profile_id:
        errors.append("publication TimelineEDL.profile_id does not match the saved output profile")
    claims = docs["claim_ledger"].get("claims", [])
    if not claims:
        errors.append("publication mode requires a manually reviewed claim ledger; the legacy adapter never invents approvals")
    for i, claim in enumerate(claims if isinstance(claims, list) else []):
        if isinstance(claim, dict) and claim.get("fact_check_status") not in {"approved", "rejected"}:
            errors.append(f"publication ClaimLedger.claims[{i}] remains unreviewed ({claim.get('fact_check_status')!r})")
    beats = storygraph.get("beats", [])
    for i, beat in enumerate(beats if isinstance(beats, list) else []):
        if not isinstance(beat, dict):
            continue
        if beat.get("status") != "approved":
            errors.append(f"publication StoryGraph.beats[{i}].status must be 'approved' after editorial review")
        if not beat.get("claim_ids") and "[claim_review:not_applicable]" not in str(beat.get("notes") or ""):
            errors.append(f"publication StoryGraph.beats[{i}] needs reviewed claim_ids or notes marker [claim_review:not_applicable]")

    # The compatibility adapter must not silently discard a legacy visual or graphic.
    # Require an explicit Plan V2 EDL event carrying a matching legacy mapping marker.
    actual_events = docs["edl"].get("events", [])
    if not isinstance(actual_events, list):
        actual_events = []
    expected_events = expected_edl.get("events", [])
    expected_primary = [e for e in expected_events if isinstance(e, dict)]
    for expected in expected_primary:
        idx = (expected.get("metadata") or {}).get("legacy_item_index")
        matches = [e for e in actual_events if isinstance(e, dict)
                   and e.get("track") == "video"
                   and isinstance(e.get("metadata"), dict)
                   and e["metadata"].get("legacy_item_index") == idx
                   and e["metadata"].get("legacy_feature") == "primary_clip"]
        if len(matches) != 1:
            errors.append(f"publication TimelineEDL must map exactly one primary video event for legacy item {idx}")
            continue
        actual = matches[0]
        for field in ("source_in_s", "source_out_s", "source_id"):
            left, right = expected.get(field), actual.get(field)
            if isinstance(left, (int, float)) and isinstance(right, (int, float)):
                same = abs(float(left) - float(right)) <= 0.001
            else:
                same = left == right
            if not same:
                errors.append(f"publication primary event for legacy item {idx} changed {field} without regenerating the saved plan")

    for feature in adapter_report.get("unmapped_features", []) if isinstance(adapter_report.get("unmapped_features"), list) else []:
        idx, name = feature.get("item_index"), feature.get("feature")
        visual_idx = feature.get("visual_index")
        matches = []
        for event in actual_events:
            if not isinstance(event, dict) or not isinstance(event.get("metadata"), dict):
                continue
            meta = event["metadata"]
            if meta.get("legacy_item_index") != idx or meta.get("legacy_feature") != name:
                continue
            if name == "visual" and meta.get("legacy_visual_index") != visual_idx:
                continue
            matches.append(event)
        if len(matches) != 1:
            label = f"item {idx} feature {name}" + (f"[{visual_idx}]" if name == "visual" else "")
            errors.append(f"publication TimelineEDL must explicitly map {label}; the bridge does not silently certify omitted overlays/cards")
    return errors


def validate_outputs(*, plan: Mapping[str, Any], specs: Sequence[Mapping[str, Any]], stamp: str,
                     project_root: str | Path, work_dir: str | Path, config: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Run preflight for an explicit render-path opt-in; disabled means no file access."""
    if not bool(config.get("plan_v2_render_gate_enabled", False)):
        return []
    mode = str(config.get("plan_v2_render_gate_mode", "draft")).strip().lower()
    if mode not in {"draft", "publication"}:
        raise PlanV2GateError("plan_v2_render_gate_mode must be 'draft' or 'publication'")
    if mode == "draft" and bool(config.get("upload", False)):
        raise PlanV2GateError("draft preflight is for offline/private review only; set upload=false or prepare a reviewed publication bundle")

    from plan_v2_contracts import validate_bundle  # local project module and schema set

    root = Path(project_root).expanduser().resolve()
    work = Path(work_dir).expanduser().resolve()
    reports: list[dict[str, Any]] = []
    for spec in specs:
        if not isinstance(spec, Mapping):
            raise PlanV2GateError("render output spec must be an object")
        output_id = str(spec.get("id") or "output")
        out_dir = work / str(stamp) / output_id
        try:
            draft_docs = adapt_legacy_output(plan, spec, stamp)
        except PlanV2GateError as exc:
            failure_report = {"status": "blocked", "mode": mode, "stamp": str(stamp),
                              "output_id": output_id, "errors": [str(exc)]}
            report_path = out_dir / ("draft" if mode == "draft" else "publication") / "validation_report.json"
            _write_json(report_path, failure_report)
            raise PlanV2GateError(f"{exc}; report: {report_path}") from exc
        storygraph, claim_ledger, asset_manifest, edl, adapter_report = draft_docs
        digest = adapter_report["legacy_plan_sha256"]

        if mode == "draft":
            docs = {"storygraph": storygraph, "claim_ledger": claim_ledger,
                    "asset_manifest": asset_manifest, "edl": edl}
            errors = validate_bundle(storygraph, claim_ledger, asset_manifest, edl,
                                     base_dir=root, allowed_roots=[root], check_files=False, publication=False)
            for label, filename in CONTRACT_FILENAMES.items():
                _write_json(out_dir / "draft" / filename, docs[label])
            report = {**adapter_report, "mode": "draft", "valid": not errors,
                      "status": "draft_structural_pass" if not errors else "draft_structural_blocked",
                      "coverage_complete": not bool(adapter_report.get("unmapped_feature_count")),
                      "errors": errors,
                      "report_path": str(out_dir / "draft" / "validation_report.json"),
                      "bundle_dir": str(out_dir / "draft")}
            _write_json(out_dir / "draft" / "validation_report.json", report)
            reports.append(report)
            if errors:
                raise PlanV2GateError(f"draft preflight blocked output {output_id!r}: " + " | ".join(errors[:8]) + f"; report: {report['report_path']}")
            continue

        bundle_root_raw = config.get("plan_v2_contract_bundle_dir")
        if not isinstance(bundle_root_raw, str) or not bundle_root_raw.strip():
            raise PlanV2GateError("publication mode requires plan_v2_contract_bundle_dir pointing to manually reviewed bundles")
        bundle_root = Path(bundle_root_raw)
        if not bundle_root.is_absolute():
            bundle_root = root / bundle_root
        bundle_dir = bundle_root / str(stamp) / output_id
        docs = {key: _read_json(bundle_dir / filename, key) for key, filename in CONTRACT_FILENAMES.items()}
        bind_errors = _validate_publication_binding(docs, stamp=str(stamp), output_id=output_id,
                                                    digest=digest, profile_id=str(storygraph.get("profile_id")),
                                                    expected_edl=edl, adapter_report=adapter_report)
        errors = bind_errors + validate_bundle(docs["storygraph"], docs["claim_ledger"], docs["asset_manifest"], docs["edl"],
                                               base_dir=root, allowed_roots=[root], check_files=True, publication=True)
        report = {"status": "blocked" if errors else "pass", "mode": "publication", "valid": not errors,
                  "stamp": str(stamp), "output_id": output_id, "legacy_plan_sha256": digest,
                  "bundle_dir": str(bundle_dir), "errors": errors}
        _write_json(out_dir / "publication_validation_report.json", report)
        reports.append(report)
        if errors:
            raise PlanV2GateError(f"publication contract gate blocked output {output_id!r}: " + " | ".join(errors[:10]) + f"; report: {out_dir / 'publication_validation_report.json'}")
    return reports

# PLAN_V2_LEGACY_AUXILIARY_FEATURE_MAPPING_V1
# Maps supported legacy auxiliary directives into explicit Plan V2 overlay events.
# Visual design/placement remains review-required; unresolved timing blocks the gate.

_planv2_base_adapt_legacy_output = adapt_legacy_output
_planv2_base_validate_outputs = validate_outputs
_planv2_base_validate_publication_binding = _validate_publication_binding


def adapt_legacy_output(plan, spec, stamp):
    storygraph, claim_ledger, asset_manifest, edl, adapter_report = (
        _planv2_base_adapt_legacy_output(plan, spec, stamp)
    )
    items = spec.get("items", [])
    if not isinstance(items, list):
        items = []

    primary_by_index = {}
    for event in edl.get("events", []):
        if not isinstance(event, dict):
            continue
        metadata = event.get("metadata")
        if isinstance(metadata, dict) and metadata.get("legacy_feature") == "primary_clip":
            primary_by_index[metadata.get("legacy_item_index")] = event

    added_events = []
    mapped_features = []
    feature_issues = []

    def add_issue(index, feature, code, message, **details):
        issue = {
            "item_index": index,
            "feature": feature,
            "code": code,
            "message": message,
        }
        issue.update(details)
        feature_issues.append(issue)

    for index, item in enumerate(items):
        if not isinstance(item, dict) or item.get("k") != "clip":
            continue
        parent = primary_by_index.get(index)
        if not isinstance(parent, dict):
            continue
        try:
            clip_start = float(parent["timeline_start_s"])
            clip_end = float(parent["timeline_end_s"])
        except (KeyError, TypeError, ValueError):
            continue
        if clip_end <= clip_start:
            continue

        parent.setdefault("overlay_ids", [])
        if not isinstance(parent["overlay_ids"], list):
            parent["overlay_ids"] = []

        # A legacy reaction is a directive, not the StoryGraph beat role. There
        # are no exact reaction time bounds, so keep an explicit clip-scope event
        # marked for review rather than inventing animation or placement.
        reaction = item.get("reaction")
        if reaction not in (None, "", False):
            reaction_value = str(reaction).strip()
            if reaction_value:
                event_id = _id("AUX", f"{stamp}_{spec.get('id', 'output')}_{index}_reaction")
                event = {
                    "event_id": event_id,
                    "beat_id": parent["beat_id"],
                    "asset_id": parent["asset_id"],
                    "track": "overlay",
                    "timeline_start_s": round(clip_start, 6),
                    "timeline_end_s": round(clip_end, 6),
                    "timing_basis": "duration_fallback",
                    "resolved_by_code": True,
                    "validation_status": "review_required",
                    "validation_errors": [],
                    "metadata": {
                        "legacy_item_index": index,
                        "legacy_feature": "reaction",
                        "legacy_value": reaction_value,
                        "temporal_scope": "clip_scope_fallback",
                        "timing_note": (
                            "The legacy directive has no explicit time bounds. "
                            "Clip-wide scope is a fallback requiring visual review; "
                            "exact graphic and placement are not inferred."
                        ),
                    },
                }
                added_events.append(event)
                parent["overlay_ids"].append(event_id)
                mapped_features.append({
                    "item_index": index,
                    "feature": "reaction",
                    "event_id": event_id,
                    "legacy_value": reaction_value,
                    "timeline_start_s": round(clip_start, 6),
                    "timeline_end_s": round(clip_end, 6),
                })

        # Timed inline text. Keep original requested end and overrun in metadata;
        # clamp only the structural event boundary, and separately block the gate.
        raw_text = item.get("overlay_text")
        text_value = str(raw_text).strip() if raw_text not in (None, "", False) else ""
        if text_value:
            relative_start = _num(item.get("overlay_start_seconds"))
            duration = _num(item.get("overlay_seconds"))
            if relative_start is None or duration is None or relative_start < 0 or duration <= 0:
                add_issue(
                    index, "overlay_text", "invalid_overlay_timing",
                    f"Legacy overlay on item {index} has missing or invalid start/duration values; manual timing review is required.",
                )
                continue

            requested_start = clip_start + relative_start
            requested_end = requested_start + duration
            if requested_start >= clip_end:
                add_issue(
                    index, "overlay_text", "overlay_starts_after_clip",
                    f"Legacy overlay on item {index} starts at or after the clip end; it cannot be represented as a visible event.",
                    requested_start_s=round(requested_start, 6),
                    clip_end_s=round(clip_end, 6),
                )
                continue

            mapped_end = min(requested_end, clip_end)
            overrun = max(0.0, requested_end - clip_end)
            if overrun > 0.001:
                message = (
                    f"Overlay {text_value!r} on legacy item {index} ends "
                    f"{overrun:.3f}s after its clip boundary; retime and review before rendering."
                )
                add_issue(
                    index, "overlay_text", "overlay_exceeds_clip", message,
                    requested_start_s=round(requested_start, 6),
                    requested_end_s=round(requested_end, 6),
                    clip_end_s=round(clip_end, 6),
                    overrun_seconds=round(overrun, 6),
                )

            event_id = _id("AUX", f"{stamp}_{spec.get('id', 'output')}_{index}_overlay_text")
            event = {
                "event_id": event_id,
                "beat_id": parent["beat_id"],
                "asset_id": parent["asset_id"],
                "track": "overlay",
                "timeline_start_s": round(requested_start, 6),
                "timeline_end_s": round(mapped_end, 6),
                "timing_basis": "manual",
                "resolved_by_code": True,
                "validation_status": "review_required",
                # Timing issues live in feature_issues so the wrapper can persist
                # a precise fail-closed report instead of a generic schema error.
                "validation_errors": [],
                "metadata": {
                    "legacy_item_index": index,
                    "legacy_feature": "overlay_text",
                    "legacy_value": text_value,
                    "overlay_style": str(item.get("overlay_style") or ""),
                    "relative_start_s": round(relative_start, 6),
                    "requested_duration_s": round(duration, 6),
                    "requested_timeline_end_s": round(requested_end, 6),
                    "mapped_timeline_end_s": round(mapped_end, 6),
                    "overrun_seconds": round(overrun, 6),
                    "timing_clamped_for_contract": overrun > 0.001,
                },
            }
            added_events.append(event)
            parent["overlay_ids"].append(event_id)
            mapped_features.append({
                "item_index": index,
                "feature": "overlay_text",
                "event_id": event_id,
                "legacy_value": text_value,
                "timeline_start_s": round(requested_start, 6),
                "timeline_end_s": round(mapped_end, 6),
                "requested_timeline_end_s": round(requested_end, 6),
                "overrun_seconds": round(overrun, 6),
            })

    mapped_keys = {
        (feature["item_index"], feature["feature"]) for feature in mapped_features
    }
    unmapped = [
        feature for feature in adapter_report.get("unmapped_features", [])
        if (feature.get("item_index"), feature.get("feature")) not in mapped_keys
    ]

    edl["events"] = sorted(
        list(edl.get("events", [])) + added_events,
        key=lambda event: (
            float(event.get("timeline_start_s", 0)),
            0 if event.get("track") == "video" else 1,
            str(event.get("event_id", "")),
        ),
    )
    warnings = list(adapter_report.get("warnings", []))
    if mapped_features:
        warnings.append(
            "Legacy reactions and teaser text are represented as overlay events; "
            "visual appearance and exact placement still require review."
        )
    if feature_issues:
        warnings.append(
            "One or more mapped legacy features have unresolved timing; "
            "the runtime gate blocks rendering until corrected."
        )

    adapter_report.update({
        "unmapped_features": unmapped,
        "unmapped_feature_count": len(unmapped),
        "mapped_features": mapped_features,
        "feature_issues": feature_issues,
        "feature_issue_count": len(feature_issues),
        "warnings": list(dict.fromkeys(warnings)),
    })
    for document in (storygraph, claim_ledger, asset_manifest, edl):
        metadata = document.setdefault("metadata", {})
        if not isinstance(metadata, dict):
            metadata = {}
            document["metadata"] = metadata
        metadata.update({
            "unmapped_features": unmapped,
            "unmapped_feature_count": len(unmapped),
            "mapped_features": mapped_features,
            "feature_issues": feature_issues,
            "feature_issue_count": len(feature_issues),
            "warnings": adapter_report["warnings"],
        })
    edl["metadata"]["validation_scope"] = (
        "primary_clip_order_source_ranges_plus_explicit_reaction_and_text_overlay_events"
    )
    return storygraph, claim_ledger, asset_manifest, edl, adapter_report


def _validate_publication_binding(
    docs, *, stamp, output_id, digest, profile_id, expected_edl, adapter_report
):
    errors = _planv2_base_validate_publication_binding(
        docs, stamp=stamp, output_id=output_id, digest=digest,
        profile_id=profile_id, expected_edl=expected_edl,
        adapter_report=adapter_report,
    )
    actual_events = docs.get("edl", {}).get("events", [])
    if not isinstance(actual_events, list):
        actual_events = []
    actual_by_id = {
        event.get("event_id"): event for event in actual_events
        if isinstance(event, dict)
    }
    expected_parents = {
        (event.get("metadata") or {}).get("legacy_item_index"): event
        for event in expected_edl.get("events", [])
        if isinstance(event, dict) and event.get("track") == "video"
        and isinstance(event.get("metadata"), dict)
        and event["metadata"].get("legacy_feature") == "primary_clip"
    }
    for mapping in adapter_report.get("mapped_features", []):
        if not isinstance(mapping, dict):
            continue
        idx, feature = mapping.get("item_index"), mapping.get("feature")
        event_id = mapping.get("event_id")
        actual = actual_by_id.get(event_id)
        if not isinstance(actual, dict):
            errors.append(f"publication TimelineEDL is missing mapped legacy feature {feature!r} for item {idx}")
            continue
        metadata = actual.get("metadata") if isinstance(actual.get("metadata"), dict) else {}
        if actual.get("track") != "overlay" or metadata.get("legacy_item_index") != idx or metadata.get("legacy_feature") != feature:
            errors.append(f"publication TimelineEDL has an invalid mapping for legacy item {idx} feature {feature!r}")
            continue
        if metadata.get("legacy_value") != mapping.get("legacy_value"):
            errors.append(f"publication TimelineEDL changed content of mapped legacy item {idx} feature {feature!r}")
        for field in ("timeline_start_s", "timeline_end_s"):
            try:
                same = abs(float(mapping.get(field)) - float(actual.get(field))) <= 0.001
            except (TypeError, ValueError):
                same = mapping.get(field) == actual.get(field)
            if not same:
                errors.append(f"publication TimelineEDL changed {field} for mapped legacy item {idx} feature {feature!r}")
        parent = expected_parents.get(idx)
        if parent is None or event_id not in parent.get("overlay_ids", []):
            errors.append(f"publication expected primary clip for item {idx} does not link feature {feature!r}")
            continue
        actual_parent = next((
            event for event in actual_events
            if isinstance(event, dict) and event.get("track") == "video"
            and isinstance(event.get("metadata"), dict)
            and event["metadata"].get("legacy_item_index") == idx
            and event["metadata"].get("legacy_feature") == "primary_clip"
        ), None)
        if actual_parent is None or event_id not in actual_parent.get("overlay_ids", []):
            errors.append(f"publication TimelineEDL removed overlay link for item {idx} feature {feature!r}")
    return errors


def validate_outputs(*, plan, specs, stamp, project_root, work_dir, config):
    mode = str(config.get("plan_v2_render_gate_mode", "draft")).strip().lower()
    try:
        reports = _planv2_base_validate_outputs(
            plan=plan, specs=specs, stamp=stamp, project_root=project_root,
            work_dir=work_dir, config=config,
        )
    except PlanV2GateError as exc:
        # The base validator can raise as soon as contract validation fails. If
        # that report contains our auxiliary timing issues, rewrite it with the
        # actionable issue details before re-raising a clear fail-closed error.
        blocked = []
        for spec in specs:
            if not isinstance(spec, Mapping):
                continue
            output_id = str(spec.get("id") or "output")
            out_dir = Path(work_dir) / str(stamp) / output_id
            report_path = (
                out_dir / "draft" / "validation_report.json"
                if mode == "draft"
                else out_dir / "publication_validation_report.json"
            )
            if not report_path.is_file():
                continue
            try:
                report = json.loads(report_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            issues = report.get("feature_issues", [])
            if not issues:
                continue
            report["valid"] = False
            report["coverage_complete"] = False
            report["status"] = "draft_structural_blocked" if mode == "draft" else "blocked"
            errors = list(report.get("errors", []))
            for issue in issues:
                message = str(issue.get("message") or "Unresolved mapped feature timing.")
                if message not in errors:
                    errors.append(message)
            report["errors"] = errors
            report["report_path"] = str(report_path)
            _write_json(report_path, report)
            blocked.append(f"{output_id}: unresolved mapped feature timing (report: {report_path})")
        if blocked:
            raise PlanV2GateError("; ".join(blocked)) from exc
        raise

    blocking = []
    for report in reports:
        issues = report.get("feature_issues", [])
        if not issues:
            continue
        report["valid"] = False
        report["coverage_complete"] = False
        report["status"] = "draft_structural_blocked" if mode == "draft" else "blocked"
        errors = list(report.get("errors", []))
        for issue in issues:
            message = str(issue.get("message") or "Unresolved mapped feature timing.")
            if message not in errors:
                errors.append(message)
        report["errors"] = errors
        report_path = report.get("report_path")
        if not report_path:
            out_dir = Path(work_dir) / str(stamp) / str(report.get("output_id", "output"))
            report_path = out_dir / "draft" / "validation_report.json" if mode == "draft" else out_dir / "publication_validation_report.json"
            report["report_path"] = str(report_path)
        _write_json(Path(report_path), report)
        blocking.append(f"{report.get('output_id', 'output')}: unresolved mapped feature timing (report: {report_path})")
    if blocking:
        raise PlanV2GateError("; ".join(blocking))
    return reports
