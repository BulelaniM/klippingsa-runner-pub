r"""Guarded dev-only Plan V2 auxiliary-feature adapter patch.

Run from C:\Users\Bulel\sa_viral_bot_dev_planv2_gate_20261014_172223.
Backs up the two edited files and restores them if compile/tests fail.
No render, upload, or publish operation is invoked.
"""
from __future__ import annotations

import ast
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

EXPECTED_ROOT = "sa_viral_bot_dev_planv2_gate_20261014_172223"
PATCH_MARKER = "# PLAN_V2_LEGACY_AUXILIARY_FEATURE_MAPPING_V1"
TEST_MARKER = "# PLAN_V2_LEGACY_AUXILIARY_FEATURE_TESTS_V1"
OLD_TEST = "test_adapter_marks_inline_overlays_and_auxiliary_visuals_as_unmapped"

PATCH_CODE = r'''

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
'''

TEST_ADDITION = r'''

# PLAN_V2_LEGACY_AUXILIARY_FEATURE_TESTS_V1

def _planv2_legacy_feature_case(*, overlay_start=3.0, overlay_seconds=1.0, include_visual=False):
    first = {
        "k": "clip", "mid": "m_test_1", "vid": "FeatureTest01",
        "s": 10.0, "e": 15.0, "role": "evidence", "reaction": "shocked",
        "source_title": "Feature mapping test source", "source_channel": "Test channel",
        "source_date": "20261001", "source_url": "https://www.youtube.com/watch?v=FeatureTest01",
        "speaker": "Test speaker", "transcript_excerpt": "A test excerpt with source attribution.",
        "editorial_summary": "Test evidence moment.", "importance": 8,
        "chapter": "Test chapter", "boundary_quality": "word_aligned",
    }
    if include_visual:
        first["visuals"] = [{"kind": "decorative_test_visual"}]
    second = {
        "k": "clip", "mid": "m_test_2", "vid": "FeatureTest01",
        "s": 20.0, "e": 25.0, "role": "response",
        "source_title": "Feature mapping test source", "source_channel": "Test channel",
        "source_date": "20261001", "source_url": "https://www.youtube.com/watch?v=FeatureTest01",
        "speaker": "Test speaker", "transcript_excerpt": "A second test excerpt.",
        "editorial_summary": "Test response moment.", "importance": 7,
        "chapter": "Test chapter", "boundary_quality": "word_aligned",
        "overlay_text": "FULL CONVERSATION SOON", "overlay_style": "teaser_end",
        "overlay_start_seconds": overlay_start, "overlay_seconds": overlay_seconds,
    }
    plan = {
        "topic": "Legacy auxiliary feature contract test",
        "sources": [{"id": "FeatureTest01", "title": "Feature mapping test source",
                     "channel": "Test channel", "date": "20261001", "duration": 120.0}],
    }
    spec = {"id": "teaser", "profile": "short", "title": "Legacy feature test", "items": [first, second]}
    return plan, spec


def test_planv2_legacy_feature_mapping_is_explicit_and_contract_valid():
    from plan_v2_runtime_gate import adapt_legacy_output
    from plan_v2_contracts import validate_bundle
    plan, spec = _planv2_legacy_feature_case()
    storygraph, claim_ledger, asset_manifest, edl, report = adapt_legacy_output(plan, spec, "TEST_FEATURE_MAPPING")
    assert report["unmapped_feature_count"] == 0, report["unmapped_features"]
    assert report["feature_issue_count"] == 0, report["feature_issues"]
    aux = [event for event in edl["events"] if event.get("track") == "overlay"]
    assert len(aux) == 2
    by_feature = {event["metadata"]["legacy_feature"]: event for event in aux}
    assert by_feature["reaction"]["metadata"]["legacy_value"] == "shocked"
    assert by_feature["overlay_text"]["metadata"]["legacy_value"] == "FULL CONVERSATION SOON"
    assert by_feature["overlay_text"]["timeline_end_s"] <= 10.0
    assert by_feature["overlay_text"]["validation_errors"] == []
    parents = {event["metadata"]["legacy_item_index"]: event for event in edl["events"]
               if event.get("track") == "video"}
    for event in aux:
        idx = event["metadata"]["legacy_item_index"]
        assert event["event_id"] in parents[idx]["overlay_ids"]
    errors = validate_bundle(storygraph, claim_ledger, asset_manifest, edl,
                             base_dir=Path.cwd(), allowed_roots=[Path.cwd()],
                             check_files=False, publication=False)
    assert errors == [], "\n".join(errors)


def test_planv2_legacy_overlay_overrun_blocks_draft_gate_and_persists_report(tmp_path):
    import pytest
    from plan_v2_runtime_gate import PlanV2GateError, validate_outputs
    plan, spec = _planv2_legacy_feature_case(overlay_start=4.5, overlay_seconds=1.0)
    work_dir = tmp_path / "gate_work"
    gate_config = {"plan_v2_render_gate_enabled": True,
                   "plan_v2_render_gate_mode": "draft", "upload": False}
    with pytest.raises(PlanV2GateError, match="unresolved mapped feature timing"):
        validate_outputs(plan=plan, specs=[spec], stamp="TEST_OVERLAY_OVERRUN",
                         project_root=tmp_path, work_dir=work_dir, config=gate_config)
    report_path = work_dir / "TEST_OVERLAY_OVERRUN" / "teaser" / "draft" / "validation_report.json"
    assert report_path.is_file(), "Blocked preflight must persist its report."
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["valid"] is False
    assert report["coverage_complete"] is False
    assert report["status"] == "draft_structural_blocked"
    issue = next(issue for issue in report["feature_issues"] if issue.get("code") == "overlay_exceeds_clip")
    assert abs(issue["overrun_seconds"] - 0.5) <= 0.001
    assert any("0.500s after its clip boundary" in err for err in report["errors"])
'''

REPLACEMENT_TEST = r'''    def test_adapter_maps_inline_features_and_preserves_unknown_visuals(self):
        from plan_v2_runtime_gate import adapt_legacy_output
        plan, spec = _planv2_legacy_feature_case(include_visual=True)
        storygraph, claim_ledger, asset_manifest, edl, report = adapt_legacy_output(
            plan, spec, "TEST_FEATURE_MAPPING"
        )
        assert report["unmapped_feature_count"] == 1
        assert report["unmapped_features"] == [
            {"item_index": 0, "feature": "visual", "visual_index": 0}
        ]
        assert report["feature_issue_count"] == 0
        auxiliary = [event for event in edl["events"] if event.get("track") == "overlay"]
        assert {
            (event["metadata"]["legacy_item_index"], event["metadata"]["legacy_feature"])
            for event in auxiliary
        } == {(0, "reaction"), (1, "overlay_text")}
        parents = {event["metadata"]["legacy_item_index"]: event for event in edl["events"]
                   if event.get("track") == "video"}
        for event in auxiliary:
            idx = event["metadata"]["legacy_item_index"]
            assert event["event_id"] in parents[idx]["overlay_ids"]
'''


def main() -> int:
    root = Path.cwd().resolve()
    if root.name.casefold() != EXPECTED_ROOT.casefold():
        print(f"STOP: run from the isolated development root {EXPECTED_ROOT!r}; current: {root}")
        return 2
    module_path = root / "plan_v2_runtime_gate.py"
    test_path = root / "test_plan_v2_runtime_gate.py"
    config_path = root / "config.json"
    for path in (module_path, test_path, config_path):
        if not path.is_file():
            print(f"STOP: required file missing: {path}")
            return 2
    config = json.loads(config_path.read_text(encoding="utf-8"))
    if config.get("upload", False) is not False:
        print("STOP: dev upload flag is not false.")
        return 2
    if config.get("plan_v2_render_gate_enabled", False) is not False:
        print("STOP: persistent gate flag is not false.")
        return 2

    source = module_path.read_text(encoding="utf-8")
    test_source = test_path.read_text(encoding="utf-8")
    if PATCH_MARKER in source or TEST_MARKER in test_source:
        print("STOP: patch marker already exists; inspect current state first.")
        return 2
    try:
        tree = ast.parse(test_source)
    except SyntaxError as exc:
        print(f"STOP: test file syntax error: {exc}")
        return 2
    target = next((node for node in ast.walk(tree)
                   if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                   and node.name == OLD_TEST), None)
    if target is None:
        print(f"STOP: expected test {OLD_TEST!r} not found.")
        return 2

    backup_dir = root / "work" / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    suffix = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    module_backup = backup_dir / f"plan_v2_runtime_gate.py.backup_aux_mapping_{suffix}"
    test_backup = backup_dir / f"test_plan_v2_runtime_gate.py.backup_aux_mapping_{suffix}"
    shutil.copy2(module_path, module_backup)
    shutil.copy2(test_path, test_backup)

    try:
        module_path.write_text(source.rstrip() + "\n\n" + PATCH_CODE.lstrip(), encoding="utf-8")
        lines = test_source.splitlines(keepends=True)
        replacement_lines = REPLACEMENT_TEST.splitlines(keepends=True)
        if replacement_lines and not replacement_lines[-1].endswith(("\n", "\r")):
            replacement_lines[-1] += "\n"
        revised = "".join(lines[:target.lineno - 1] + replacement_lines + lines[target.end_lineno:])
        revised = revised.rstrip() + "\n\n" + TEST_ADDITION.lstrip()
        test_path.write_text(revised, encoding="utf-8")

        import py_compile
        py_compile.compile(str(module_path), doraise=True)
        py_compile.compile(str(test_path), doraise=True)
        print("=== Focused tests (no rendering or publishing) ===", flush=True)
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "test_plan_v2_runtime_gate.py", "test_plan_v2_contracts.py"],
            cwd=str(root), check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(f"Focused tests failed with exit code {result.returncode}.")
        final_config = json.loads(config_path.read_text(encoding="utf-8"))
        if final_config.get("upload", False) is not False:
            raise RuntimeError("Upload flag changed unexpectedly.")
        if final_config.get("plan_v2_render_gate_enabled", False) is not False:
            raise RuntimeError("Persistent gate flag changed unexpectedly.")
        print("\nPASS: patch compiled and focused tests passed.")
        print("Backup:", module_backup)
        print("Backup:", test_backup)
        print("Uploads remain disabled; persistent gate remains disabled.")
        print("No render, upload, or publishing operation was invoked.")
        return 0
    except Exception as exc:
        shutil.copy2(module_backup, module_path)
        shutil.copy2(test_backup, test_path)
        print(f"\nPATCH NOT ACCEPTED: {type(exc).__name__}: {exc}")
        print("Both edited files were restored from the exact backups.")
        print("Backups:", module_backup, test_backup)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
