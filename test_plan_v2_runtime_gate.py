from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from plan_v2_runtime_gate import (
    PlanV2GateError,
    adapt_legacy_output,
    validate_outputs,
)


class PlanV2RuntimeGateTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="plan-v2-runtime-gate-"))
        self.work = self.root / "work" / "gate_reports"
        self.plan = {
            "topic": {"topic": "Example topic"},
            "sources": [
                {"id": "VID_A", "title": "Source A", "channel": "Channel A", "date": "20261010", "duration": 100.0},
                {"id": "VID_B", "title": "Source B", "channel": "Channel B", "date": "20261011", "duration": 80.0},
            ],
            "script": {"cards": []},
        }
        self.spec = {
            "id": "teaser",
            "profile": "short",
            "title": "Test teaser",
            "items": [
                {"k": "clip", "vid": "VID_A", "s": 10.0, "e": 15.0, "mid": "m1",
                 "role": "evidence", "importance": 9, "boundary_quality": "word_aligned",
                 "source_title": "Source A", "source_channel": "Channel A", "source_date": "20261010",
                 "transcript_excerpt": "A source excerpt with an attributed allegation.",
                 "editorial_summary": "Introduce the topic.", "source_url": "https://www.youtube.com/watch?v=VID_A"},
                {"k": "card", "text": "chapter label"},
                {"k": "clip", "vid": "VID_B", "s": 20.0, "e": 27.0, "mid": "m2",
                 "role": "response", "importance": 8, "boundary_quality": "manual",
                 "source_title": "Source B", "source_channel": "Channel B", "source_date": "20261011",
                 "transcript_excerpt": "The speaker says the claim has not been verified.",
                 "editorial_summary": "Provide the response.", "chapter": "Response",
                 "source_url": "https://www.youtube.com/watch?v=VID_B"},
            ],
        }

    def tearDown(self):
        import shutil
        shutil.rmtree(self.root, ignore_errors=True)

    def test_draft_adapter_creates_consistent_linked_bundle_without_inventing_claims_or_rights(self):
        story, claims, assets, edl, report = adapt_legacy_output(self.plan, self.spec, "20261014_1200")
        self.assertEqual(story["schema_version"], "2.0.0")
        self.assertEqual(len(story["beats"]), 2)
        self.assertEqual(len(claims["sources"]), 2)
        self.assertEqual(claims["claims"], [])
        self.assertTrue(all(a["rights_status"] == "unknown" for a in assets["assets"]))
        self.assertEqual(len(edl["events"]), 2)
        self.assertEqual(edl["events"][0]["timeline_start_s"], 0.0)
        self.assertEqual(edl["events"][1]["timeline_start_s"], 5.0)
        self.assertEqual(report["omitted_item_count"], 1)
        self.assertTrue(report["legacy_plan_sha256"])

    def test_adapter_maps_inline_features_and_preserves_unknown_visuals(self):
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

    def test_missing_source_duration_fails_closed(self):
        plan = json.loads(json.dumps(self.plan))
        plan["sources"][0].pop("duration")
        with self.assertRaisesRegex(PlanV2GateError, "no known positive source duration"):
            adapt_legacy_output(plan, self.spec, "20261014_1200")

    def test_out_of_range_source_cut_fails_closed(self):
        spec = json.loads(json.dumps(self.spec))
        spec["items"][0]["e"] = 150.0
        with self.assertRaisesRegex(PlanV2GateError, "beyond 'VID_A' duration"):
            adapt_legacy_output(self.plan, spec, "20261014_1200")

    def test_flag_off_performs_no_validation_or_file_writes(self):
        reports = validate_outputs(plan={}, specs=[], stamp="x", project_root=self.root,
                                   work_dir=self.work, config={"plan_v2_render_gate_enabled": False})
        self.assertEqual(reports, [])
        self.assertFalse(self.work.exists())

    def test_draft_mode_writes_bundle_and_report(self):
        reports = validate_outputs(plan=self.plan, specs=[self.spec], stamp="20261014_1200",
                                   project_root=self.root, work_dir=self.work,
                                   config={"plan_v2_render_gate_enabled": True, "plan_v2_render_gate_mode": "draft"})
        self.assertEqual(len(reports), 1)
        self.assertTrue(reports[0]["valid"], reports[0]["errors"])
        self.assertEqual(reports[0]["status"], "draft_structural_pass")
        self.assertFalse(reports[0]["coverage_complete"])
        self.assertGreater(reports[0]["unmapped_feature_count"], 0)
        bundle = Path(reports[0]["bundle_dir"])
        self.assertTrue((bundle / "storygraph.json").is_file())
        self.assertTrue((bundle / "claim_ledger.json").is_file())
        self.assertTrue((bundle / "asset_manifest.json").is_file())
        self.assertTrue((bundle / "edl_timeline.json").is_file())
        self.assertTrue((bundle / "validation_report.json").is_file())

    def test_publication_mode_fails_closed_without_contract_directory(self):
        with self.assertRaisesRegex(PlanV2GateError, "requires plan_v2_contract_bundle_dir"):
            validate_outputs(plan=self.plan, specs=[self.spec], stamp="20261014_1200",
                             project_root=self.root, work_dir=self.work,
                             config={"plan_v2_render_gate_enabled": True, "plan_v2_render_gate_mode": "publication"})

    def test_draft_mode_refuses_when_upload_is_enabled(self):
        with self.assertRaisesRegex(PlanV2GateError, "set upload=false"):
            validate_outputs(plan=self.plan, specs=[self.spec], stamp="20261014_1200",
                             project_root=self.root, work_dir=self.work,
                             config={"plan_v2_render_gate_enabled": True, "plan_v2_render_gate_mode": "draft", "upload": True})

    def test_publication_bundle_requires_reviewed_claims_and_rights(self):
        # Manually map the saved card item rather than silently dropping it from the strict bundle.
        strict_spec = json.loads(json.dumps(self.spec))
        reports = validate_outputs(plan=self.plan, specs=[strict_spec], stamp="20261014_1200",
                                   project_root=self.root, work_dir=self.work,
                                   config={"plan_v2_render_gate_enabled": True, "plan_v2_render_gate_mode": "draft"})
        draft = Path(reports[0]["bundle_dir"])
        bundle = self.root / "work" / "approved_contracts" / "20261014_1200" / "teaser"
        bundle.mkdir(parents=True)
        docs = {}
        for name in ("storygraph.json", "claim_ledger.json", "asset_manifest.json", "edl_timeline.json"):
            doc = json.loads((draft / name).read_text(encoding="utf-8"))
            docs[name] = doc

        source_ids = [s["source_id"] for s in docs["claim_ledger.json"]["sources"]]
        docs["claim_ledger.json"]["claims"] = [{
            "claim_id": "CL_REVIEWED",
            "claim_text": "The source speaker says the allegation has not been verified.",
            "claim_type": "attributed_claim",
            "confidence_basis": "Attributed to the source speaker; not asserted as established fact.",
            "supporting_source_ids": [source_ids[0]],
            "contrary_source_ids": [],
            "response_or_denial_source_ids": [source_ids[1]],
            "fact_check_status": "approved",
            "approved_narration_phrase": "The speaker says the allegation has not been verified.",
            "legal_or_sensitivity_flag": ["allegation"],
        }]
        for beat in docs["storygraph.json"]["beats"]:
            beat["claim_ids"] = ["CL_REVIEWED"]
            beat["status"] = "approved"
        for asset in docs["asset_manifest.json"]["assets"]:
            asset["rights_status"] = "licensed"
            asset["license_name"] = "Reviewed test license"
            relpath = Path("test_media") / (asset["asset_id"] + ".mp4")
            absolute = self.root / relpath
            absolute.parent.mkdir(parents=True, exist_ok=True)
            absolute.write_bytes(b"test asset placeholder")
            asset["path"] = str(absolute)
        for event in docs["edl_timeline.json"]["events"]:
            event["validation_status"] = "valid"
            event["validation_errors"] = []

        card_asset = self.root / "test_media" / "chapter_card.svg"
        card_asset.parent.mkdir(parents=True, exist_ok=True)
        card_asset.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="320" height="180"></svg>', encoding="utf-8")
        for name, doc in docs.items():
            (bundle / name).write_text(json.dumps(doc, indent=2), encoding="utf-8")
        with self.assertRaisesRegex(PlanV2GateError, "must explicitly map item 1 feature legacy_item"):
            validate_outputs(
                plan=self.plan, specs=[strict_spec], stamp="20261014_1200",
                project_root=self.root, work_dir=self.work,
                config={"plan_v2_render_gate_enabled": True, "plan_v2_render_gate_mode": "publication",
                        "plan_v2_contract_bundle_dir": "work/approved_contracts"},
            )
        docs["asset_manifest.json"]["assets"].append({
            "asset_id": "AS_CARD", "asset_type": "graphic", "path": str(card_asset),
            "rights_status": "user_owned", "notes": "Reviewed card asset for legacy item mapping.",
        })
        docs["edl_timeline.json"]["events"].append({
            "event_id": "EVT_CARD", "beat_id": docs["storygraph.json"]["beats"][0]["beat_id"],
            "asset_id": "AS_CARD", "track": "graphic", "timeline_start_s": 4.9,
            "timeline_end_s": 5.1, "timing_basis": "frame_time", "resolved_by_code": True,
            "transform_keyframes": [], "crop_mode": "none", "overlay_ids": [], "subtitle_ids": [],
            "audio_cue_ids": [], "transition_in": "", "transition_out": "", "validation_status": "valid",
            "validation_errors": [], "metadata": {"legacy_item_index": 1, "legacy_feature": "legacy_item", "legacy_kind": "card"},
        })

        for name, doc in docs.items():
            (bundle / name).write_text(json.dumps(doc, indent=2), encoding="utf-8")

        result = validate_outputs(
            plan=self.plan, specs=[strict_spec], stamp="20261014_1200",
            project_root=self.root, work_dir=self.work,
            config={"plan_v2_render_gate_enabled": True, "plan_v2_render_gate_mode": "publication",
                    "plan_v2_contract_bundle_dir": "work/approved_contracts"},
        )
        self.assertEqual(result[0]["status"], "pass")
        self.assertTrue(result[0]["valid"])

    def test_stale_publication_bundle_is_rejected(self):
        strict_spec = json.loads(json.dumps(self.spec))
        strict_spec["items"] = [item for item in strict_spec["items"] if item.get("k") == "clip"]
        reports = validate_outputs(plan=self.plan, specs=[strict_spec], stamp="20261014_1200",
                                   project_root=self.root, work_dir=self.work,
                                   config={"plan_v2_render_gate_enabled": True, "plan_v2_render_gate_mode": "draft"})
        draft = Path(reports[0]["bundle_dir"])
        bundle = self.root / "work" / "approved_contracts" / "20261014_1200" / "teaser"
        bundle.mkdir(parents=True)
        for name in ("storygraph.json", "claim_ledger.json", "asset_manifest.json", "edl_timeline.json"):
            doc = json.loads((draft / name).read_text(encoding="utf-8"))
            if name == "storygraph.json":
                doc["metadata"]["legacy_plan_sha256"] = "stale"
            (bundle / name).write_text(json.dumps(doc, indent=2), encoding="utf-8")
        with self.assertRaisesRegex(PlanV2GateError, "legacy_plan_sha256 is stale"):
            validate_outputs(
                plan=self.plan, specs=[strict_spec], stamp="20261014_1200",
                project_root=self.root, work_dir=self.work,
                config={"plan_v2_render_gate_enabled": True, "plan_v2_render_gate_mode": "publication",
                        "plan_v2_contract_bundle_dir": "work/approved_contracts"},
            )


if __name__ == "__main__":
    unittest.main()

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
