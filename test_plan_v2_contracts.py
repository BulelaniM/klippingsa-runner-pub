from copy import deepcopy
from pathlib import Path
import json

import pytest

from plan_v2_contracts import (
    ContractValidationError,
    resolve_model_beat_timings,
    resolve_word_range,
    validate_bundle,
    validate_model_payload,
    validate_storygraph,
    validate_claim_ledger,
    validate_asset_manifest,
    validate_timeline_edl,
)


def good_bundle():
    ledger = {
        "schema_version": "2.0.0", "story_id": "STORY1",
        "sources": [{"source_id": "SRC1", "source_type": "official_record", "title": "Official record",
                     "url": "https://example.org/record", "reliability_note": "Primary source"}],
        "claims": [{"claim_id": "CL1", "claim_text": "The record was filed in March.", "claim_type": "verified_fact",
                    "confidence_basis": "The date is visible in the official record.", "supporting_source_ids": ["SRC1"],
                    "contrary_source_ids": [], "response_or_denial_source_ids": [], "fact_check_status": "approved",
                    "approved_narration_phrase": "The official record shows a March filing.", "legal_or_sensitivity_flag": []}]
    }
    assets = {
        "schema_version": "2.0.0", "story_id": "STORY1",
        "assets": [
            {"asset_id": "AS_NARRATION", "asset_type": "narration", "path": "assets/narration.wav", "source_id": None,
             "rights_status": "user_owned", "duration_s": 20.0},
            {"asset_id": "AS_DOC", "evidence_id": "EV1", "asset_type": "document", "path": "assets/doc.png", "source_id": "SRC1",
             "rights_status": "licensed", "license_name": "Test license", "attribution_text": "Example source"},
            {"asset_id": "AS_CLIP", "asset_type": "source_video", "path": "assets/clip.mp4", "source_id": "SRC1",
             "rights_status": "licensed", "license_name": "Test license", "duration_s": 10.0}
        ]
    }
    story = {
        "schema_version": "2.0.0", "story_id": "STORY1", "title": "Test story", "profile_id": "documentary_evidence_v1",
        "narration_asset_id": "AS_NARRATION",
        "chapters": [{"chapter_id": "CH1", "order": 0, "title": "The record", "start_s": 0.0, "end_s": 5.0, "beat_ids": ["B1"]}],
        "beats": [{"beat_id": "B1", "chapter_id": "CH1", "order": 0, "purpose": "Introduce primary record",
                   "narrative_role": "evidence_reveal", "narration_text": "The official record shows a March filing.",
                   "narration_asset_id": "AS_NARRATION", "narration_start_s": 1.0, "narration_end_s": 3.0, "phrase_ids": ["PH1"],
                   "claim_ids": ["CL1"], "evidence_ids": ["EV1"], "source_ids": ["SRC1"],
                   "visual_intent": "Show the relevant date on the authentic record", "visual_category": "direct_evidence",
                   "candidate_asset_ids": ["AS_DOC", "AS_CLIP"], "motion_in": "document_slide_settle",
                   "motion_hold": "highlight_date", "motion_out": "transition_to_chronology", "focal_point": {"x": 0.5, "y": 0.5},
                   "subtitle_policy": "sentence_bottom", "audio_design_cues": [], "transition_intent": "Continue to chronology",
                   "continuity_constraints": ["Do not obscure the date"], "source_attribution": "Example source",
                   "notes": "Synthetic test fixture only", "warnings": [], "status": "resolved_by_code"}]
    }
    edl = {
        "schema_version": "2.0.0", "story_id": "STORY1", "profile_id": "documentary_evidence_v1", "canvas_profile": "1920x1080",
        "events": [{"event_id": "EVT1", "beat_id": "B1", "asset_id": "AS_CLIP", "track": "video",
                    "timeline_start_s": 0.0, "timeline_end_s": 2.0, "source_in_s": 2.0, "source_out_s": 4.0,
                    "timing_basis": "word_timestamps", "resolved_by_code": True, "transform_keyframes": [], "crop_mode": "evidence_safe",
                    "overlay_ids": [], "mask_id": None, "subtitle_ids": [], "audio_cue_ids": [], "transition_in": "", "transition_out": "",
                    "attribution_text": "Example source", "source_id": "SRC1", "validation_status": "valid", "validation_errors": []}],
        "metadata": {"timeline_duration_s": 2.0, "resolved_by": "python"}
    }
    return story, ledger, assets, edl


def errors_for(bundle, **kwargs):
    return validate_bundle(*bundle, **kwargs)


def test_valid_linked_bundle_passes():
    bundle = good_bundle()
    assert validate_bundle(*bundle, base_dir=Path.cwd(), publication=True) == []


def test_unknown_chapter_id_rejected():
    b = list(good_bundle()); b[0] = deepcopy(b[0]); b[0]["beats"][0]["chapter_id"] = "CH_MISSING"
    assert any("unknown chapter" in e for e in errors_for(b))


def test_unknown_claim_id_rejected():
    b = list(good_bundle()); b[0] = deepcopy(b[0]); b[0]["beats"][0]["claim_ids"] = ["CL_MISSING"]
    assert any("unknown ID 'CL_MISSING'" in e for e in errors_for(b))


def test_unknown_evidence_id_rejected():
    b = list(good_bundle()); b[0] = deepcopy(b[0]); b[0]["beats"][0]["evidence_ids"] = ["EV_MISSING"]
    assert any("evidence_ids references unknown ID 'EV_MISSING'" in e for e in errors_for(b))


def test_unknown_source_id_rejected_in_claim_ledger():
    b = list(good_bundle()); b[1] = deepcopy(b[1]); b[1]["claims"][0]["supporting_source_ids"] = ["SRC_GHOST"]
    assert any("references unknown source 'SRC_GHOST'" in e for e in validate_claim_ledger(b[1]))


def test_unknown_asset_id_rejected_in_storygraph():
    b = list(good_bundle()); b[0] = deepcopy(b[0]); b[0]["beats"][0]["candidate_asset_ids"] = ["AS_GHOST"]
    assert any("candidate_asset_ids references unknown ID 'AS_GHOST'" in e for e in errors_for(b))


def test_unknown_beat_id_rejected_in_edl():
    b = list(good_bundle()); b[3] = deepcopy(b[3]); b[3]["events"][0]["beat_id"] = "B_GHOST"
    assert any("references unknown beat 'B_GHOST'" in e for e in errors_for(b))


def test_unknown_edl_asset_id_rejected():
    b = list(good_bundle()); b[3] = deepcopy(b[3]); b[3]["events"][0]["asset_id"] = "AS_GHOST"
    assert any("references unknown asset 'AS_GHOST'" in e for e in errors_for(b))


def test_mismatched_story_ids_rejected():
    b = list(good_bundle()); b[2] = deepcopy(b[2]); b[2]["story_id"] = "OTHER_STORY"
    assert any("AssetManifest.story_id does not match" in e for e in errors_for(b))


def test_invalid_source_range_rejected():
    b = list(good_bundle()); b[3] = deepcopy(b[3]); b[3]["events"][0]["source_in_s"] = 4.5; b[3]["events"][0]["source_out_s"] = 11.0
    assert any("exceeds source asset duration" in e for e in errors_for(b))


def test_invalid_timeline_range_rejected():
    b = list(good_bundle()); b[3] = deepcopy(b[3]); b[3]["events"][0]["timeline_end_s"] = 0.0
    assert any("invalid timeline range" in e for e in errors_for(b))


def test_fabricated_duration_beyond_edl_rejected():
    b = list(good_bundle()); b[3] = deepcopy(b[3]); b[3]["events"][0]["timeline_end_s"] = 3.0
    assert any("exceeds EDL timeline_duration_s" in e for e in errors_for(b))


def test_primary_video_overlap_without_transition_rejected():
    b = list(good_bundle()); b[3] = deepcopy(b[3])
    extra = deepcopy(b[3]["events"][0]); extra.update(event_id="EVT2", timeline_start_s=1.0, timeline_end_s=2.5, source_in_s=4.0, source_out_s=5.5, transition_in="", transition_out="")
    b[3]["events"].append(extra); b[3]["metadata"]["timeline_duration_s"] = 3.0
    assert any("overlap without an explicit transition" in e for e in errors_for(b))


def test_overlap_with_explicit_transition_is_allowed():
    b = list(good_bundle()); b[3] = deepcopy(b[3])
    extra = deepcopy(b[3]["events"][0]); extra.update(event_id="EVT2", timeline_start_s=1.0, timeline_end_s=2.5, source_in_s=4.0, source_out_s=5.5, transition_in="xfade")
    b[3]["events"].append(extra); b[3]["metadata"]["timeline_duration_s"] = 3.0
    assert not any("overlap without an explicit transition" in e for e in errors_for(b))


def test_model_supplied_final_timestamps_are_rejected():
    payload = {"schema_version": "2.0.0", "story_id": "STORY1", "profile_id": "documentary_evidence_v1", "beats": [{
        "beat_id": "B1", "chapter_id": "CH1", "order": 0, "purpose": "p", "narrative_role": "context",
        "phrase_ids": ["PH1"], "claim_ids": ["CL1"], "evidence_ids": ["EV1"], "source_ids": ["SRC1"],
        "visual_intent": "show source", "visual_category": "direct_evidence", "candidate_asset_ids": ["AS_DOC"],
        "transition_intent": "cut", "timeline_start_s": 9.9}]}
    errs = validate_model_payload(payload, known_story_id="STORY1", known_profile_ids={"documentary_evidence_v1"},
        known_chapter_ids={"CH1"}, known_phrase_ids={"PH1"}, known_claim_ids={"CL1"}, known_evidence_ids={"EV1"},
        known_source_ids={"SRC1"}, known_asset_ids={"AS_DOC"})
    assert any("timeline_start_s is forbidden" in e for e in errs)


def test_model_executable_filtergraph_is_rejected():
    payload = {"schema_version": "2.0.0", "story_id": "STORY1", "profile_id": "documentary_evidence_v1", "beats": [{
        "beat_id": "B1", "chapter_id": "CH1", "order": 0, "purpose": "p", "narrative_role": "context",
        "phrase_ids": ["PH1"], "claim_ids": ["CL1"], "evidence_ids": ["EV1"], "source_ids": ["SRC1"],
        "visual_intent": "show source", "visual_category": "direct_evidence", "candidate_asset_ids": ["AS_DOC"],
        "transition_intent": "cut", "filtergraph": "dangerous raw filter"}]}
    errs = validate_model_payload(payload, known_story_id="STORY1", known_profile_ids={"documentary_evidence_v1"},
        known_chapter_ids={"CH1"}, known_phrase_ids={"PH1"}, known_claim_ids={"CL1"}, known_evidence_ids={"EV1"},
        known_source_ids={"SRC1"}, known_asset_ids={"AS_DOC"})
    assert any("filtergraph" in e for e in errs)


def test_model_unknown_reference_rejected():
    payload = {"schema_version": "2.0.0", "story_id": "STORY1", "profile_id": "documentary_evidence_v1", "beats": [{
        "beat_id": "B1", "chapter_id": "CH1", "order": 0, "purpose": "p", "narrative_role": "context",
        "phrase_ids": ["PH_GHOST"], "claim_ids": ["CL1"], "evidence_ids": ["EV1"], "source_ids": ["SRC1"],
        "visual_intent": "show source", "visual_category": "direct_evidence", "candidate_asset_ids": ["AS_DOC"],
        "transition_intent": "cut"}]}
    errs = validate_model_payload(payload, known_story_id="STORY1", known_profile_ids={"documentary_evidence_v1"},
        known_chapter_ids={"CH1"}, known_phrase_ids={"PH1"}, known_claim_ids={"CL1"}, known_evidence_ids={"EV1"},
        known_source_ids={"SRC1"}, known_asset_ids={"AS_DOC"})
    assert any("unknown ID 'PH_GHOST'" in e for e in errs)


def test_unverified_claim_rejected_for_publication_but_allowed_in_draft():
    b = list(good_bundle()); b[1] = deepcopy(b[1]); b[1]["claims"][0]["fact_check_status"] = "unverified"
    assert any("fact_check_status 'unverified'" in e for e in errors_for(b, publication=True))
    assert not any("fact_check_status 'unverified'" in e for e in errors_for(b, publication=False))


def test_used_asset_with_unknown_rights_rejected_for_publication():
    b = list(good_bundle()); b[2] = deepcopy(b[2]); b[2]["assets"][2]["rights_status"] = "unknown"
    assert any("non-cleared rights_status 'unknown'" in e for e in errors_for(b, publication=True))
    assert not any("non-cleared rights_status 'unknown'" in e for e in errors_for(b, publication=False))


def test_relative_asset_path_traversal_rejected():
    b = list(good_bundle()); b[2] = deepcopy(b[2]); b[2]["assets"][1]["path"] = "assets/../../secret.png"
    assert any("parent-directory traversal" in e for e in validate_asset_manifest(b[2], b[1], base_dir=Path.cwd()))


def test_absolute_asset_path_outside_root_rejected(tmp_path):
    b = list(good_bundle()); b[2] = deepcopy(b[2]); b[2]["assets"][1]["path"] = str((tmp_path.parent / "out-of-root.png").resolve())
    assert any("outside allowed roots" in e for e in validate_asset_manifest(b[2], b[1], base_dir=tmp_path))


def test_check_files_rejects_missing_local_asset(tmp_path):
    b = list(good_bundle())
    assert any("does not exist as a file" in e for e in validate_asset_manifest(b[2], b[1], base_dir=tmp_path, check_files=True))


def test_claim_used_as_verified_fact_needs_supporting_source():
    b = list(good_bundle()); b[1] = deepcopy(b[1]); b[1]["claims"][0]["supporting_source_ids"] = []
    errs = errors_for(b)
    assert any("verified_fact requires at least one supporting source" in e for e in errs)


def test_source_timing_is_resolved_separately_from_timeline_timing():
    bundle = good_bundle()
    ev = bundle[3]["events"][0]
    assert ev["source_in_s"] == 2.0 and ev["source_out_s"] == 4.0
    assert ev["timeline_start_s"] == 0.0 and ev["timeline_end_s"] == 2.0
    assert validate_bundle(*bundle, base_dir=Path.cwd()) == []


def test_word_range_resolves_inclusive_indexes_deterministically():
    words = [{"text": "The", "start_s": 0.1, "end_s": 0.2, "timing_source": "aligned"},
             {"text": "date", "start_s": 0.21, "end_s": 0.4, "timing_source": "aligned"}]
    out = resolve_word_range(words, 0, 1, 2.0)
    assert out == {"source_start_s": 0.1, "source_end_s": 0.4, "start_word_index": 0, "end_word_index": 1,
                   "resolved_by_code": True, "timing_basis": "word_timestamps"}


def test_word_range_rejects_fabricated_or_out_of_duration_timecodes():
    words = [{"text": "bad", "start_s": 4.0, "end_s": 5.0, "timing_source": "manual"}]
    with pytest.raises(ContractValidationError, match="invalid or out-of-source timing"):
        resolve_word_range(words, 0, 0, 3.0)


def test_word_range_rejects_estimated_timing_by_default():
    words = [{"text": "hello", "start_s": 0.1, "end_s": 0.5, "timing_source": "estimated"}]
    with pytest.raises(ContractValidationError, match="not authoritative"):
        resolve_word_range(words, 0, 0, 2.0)
    assert resolve_word_range(words, 0, 0, 2.0, allow_estimated=True)["resolved_by_code"] is True


def test_word_range_rejects_out_of_inventory_indexes():
    words = [{"text": "hello", "start_s": 0.1, "end_s": 0.5, "timing_source": "aligned"}]
    with pytest.raises(ContractValidationError, match="outside the known"):
        resolve_word_range(words, 0, 3, 2.0)


def test_phrase_inventory_resolves_model_beats_without_model_timecodes():
    payload = {"beats": [{"beat_id": "B1", "phrase_ids": ["PH1", "PH2"]}]}
    phrases = {"PH1": {"start_word_index": 0, "end_word_index": 0}, "PH2": {"start_word_index": 1, "end_word_index": 1}}
    words = [{"text": "hello", "start_s": 0.1, "end_s": 0.3, "timing_source": "aligned"},
             {"text": "world", "start_s": 0.31, "end_s": 0.6, "timing_source": "aligned"}]
    result = resolve_model_beat_timings(payload, phrases, words, 2.0)
    assert result[0]["source_start_s"] == 0.1
    assert result[0]["source_end_s"] == 0.6
    assert result[0]["status"] == "resolved_by_code"


def test_phrase_resolver_rejects_unknown_phrase_id():
    with pytest.raises(ContractValidationError, match="unknown phrase IDs"):
        resolve_model_beat_timings({"beats": [{"phrase_ids": ["PH_BAD"]}]}, {}, [], 2.0)


def test_schemas_are_valid_json_and_have_expected_versions():
    schemas = Path(__file__).with_name("schemas")
    for name in ("storygraph.schema.json", "claim_ledger.schema.json", "asset_manifest.schema.json", "edl_timeline.schema.json", "model_director_payload.schema.json"):
        doc = json.loads((schemas / name).read_text(encoding="utf-8"))
        assert doc["$schema"].endswith("2020-12/schema")
        assert doc["type"] == "object"


def test_edl_status_must_be_valid_for_publication():
    b = list(good_bundle()); b[3] = deepcopy(b[3]); b[3]["events"][0]["validation_status"] = "review_required"
    assert any("must be 'valid' for publication" in e for e in errors_for(b, publication=True))


def test_unresolved_by_code_timestamps_rejected():
    b = list(good_bundle()); b[3] = deepcopy(b[3]); b[3]["events"][0]["resolved_by_code"] = False
    assert any("model-supplied final times are not accepted" in e for e in errors_for(b))


def test_schema_rejects_unknown_root_fields_even_without_cross_refs():
    story = good_bundle()[0]; story["unexpected"] = "should fail"
    assert any("unknown root properties" in e for e in validate_storygraph(story))
