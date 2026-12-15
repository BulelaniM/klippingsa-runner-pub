from copy import deepcopy

import pytest

from edl_author import rule_based_edl
from edl_contract import validate_edl
from edl_normalize import edl_normalize


def base_edl(kind="short"):
    words = [
        {"text": "The", "start_s": 0.10, "end_s": 0.28, "timing_source": "aligned"},
        {"text": "truth", "start_s": 0.29, "end_s": 0.55, "timing_source": "aligned"},
        {"text": "matters!", "start_s": 0.56, "end_s": 0.90, "timing_source": "aligned"},
        {"text": "Watch", "start_s": 1.20, "end_s": 1.42, "timing_source": "aligned"},
        {"text": "this", "start_s": 1.43, "end_s": 1.68, "timing_source": "aligned"},
        {"text": "now.", "start_s": 1.70, "end_s": 2.03, "timing_source": "aligned"},
    ]
    return rule_based_edl({"asset_id": "fixture", "duration_s": 3.0}, words,
                          profile_id="shorts_energy_v1" if kind == "short" else "longform_narrative_v1",
                          kind=kind)


def test_rule_based_edl_is_valid_and_deterministic():
    first = base_edl()
    second = base_edl()
    assert first == second
    assert validate_edl(first) == []
    assert first["author"] == "rule_based"
    assert len(first["segments"]) == 1
    assert first["events"]


def test_rejects_unknown_segment_and_out_of_source_range():
    edl = base_edl()
    bad = deepcopy(edl)
    bad["segments"][0]["source_end_s"] = 20.0
    assert any("exceeds source duration" in e for e in validate_edl(bad))
    bad = deepcopy(edl)
    bad["events"][0]["segment_id"] = "missing"
    assert any("unknown segment" in e for e in validate_edl(bad))


def test_normalizer_drops_unknown_event_types_and_records_warning():
    edl = base_edl()
    edl["events"].append({
        "event_id": "bad_effect", "segment_id": "seg_source_001",
        "kind": "effect", "type": "exec_filtergraph", "start_s": 0.2, "end_s": 0.4,
        "params": {"payload": "not shell"}
    })
    normalized = edl_normalize(edl)
    assert all(e["event_id"] != "bad_effect" for e in normalized["events"])
    assert normalized["metadata"]["normalization"]["dropped_unknown_events"] == 1
    assert any("dropped unknown event type" in w for w in normalized["metadata"]["normalization"]["warnings"])
    assert validate_edl(normalized) == []


def test_filter_and_overlay_budgets_keep_high_priority_first():
    edl = base_edl()
    seg = "seg_source_001"
    # Six push-ins cost 18 filter units; only four can fit in the 12-unit budget.
    for i in range(6):
        edl["events"].append({
            "event_id": "push_%02d" % i, "segment_id": seg, "kind": "effect",
            "type": "push_in", "start_s": 0.1 + i * 0.25, "end_s": 0.35 + i * 0.25,
            "params": {"priority": float(i)}
        })
    for i in range(8):
        edl["events"].append({
            "event_id": "overlay_%02d" % i, "segment_id": seg, "kind": "overlay",
            "type": "text_card", "start_s": 0.1 + i * 0.25, "end_s": 0.6 + i * 0.25,
            "text": "card", "params": {"priority": float(i)}
        })
    normalized = edl_normalize(edl)
    pushes = [e for e in normalized["events"] if e["event_id"].startswith("push_")]
    overlays = [e for e in normalized["events"] if e["event_id"].startswith("overlay_")]
    assert len(pushes) == 4
    assert {e["event_id"] for e in pushes} == {"push_02", "push_03", "push_04", "push_05"}
    assert len(overlays) == 6
    assert {e["event_id"] for e in overlays} == {"overlay_02", "overlay_03", "overlay_04", "overlay_05", "overlay_06", "overlay_07"}
    assert validate_edl(normalized) == []


def test_flash_spacing_white_flash_spacing_and_sfx_spacing():
    edl = base_edl()
    seg = "seg_source_001"
    # White flashes that are too close are dropped; short SFX spacing is 2.5 s.
    for i, start in enumerate([0.1, 0.3, 1.1]):
        edl["events"].append({
            "event_id": "flash_%d" % i, "segment_id": seg, "kind": "effect",
            "type": "white_flash", "start_s": start, "end_s": start + 0.08,
            "params": {"priority": 1}
        })
    for i, start in enumerate([0.3, 1.0, 2.9]):
        edl["events"].append({
            "event_id": "sfx_%d" % i, "segment_id": seg, "kind": "sfx",
            "type": "hit", "start_s": start, "end_s": start + 0.1,
            "params": {"priority": 1}
        })
    normalized = edl_normalize(edl)
    flash_ids = {e["event_id"] for e in normalized["events"] if e["event_id"].startswith("flash_")}
    sfx_ids = {e["event_id"] for e in normalized["events"] if e["event_id"].startswith("sfx_")}
    assert len(flash_ids) <= 2
    assert "flash_0" in flash_ids and "flash_1" not in flash_ids
    assert sfx_ids == {"sfx_0", "sfx_2"}
    assert validate_edl(normalized) == []


def test_caption_emotion_colour_is_assigned_from_palette():
    edl = base_edl()
    normalized = edl_normalize(edl)
    captions = [e for e in normalized["events"] if e["kind"] == "caption"]
    assert captions
    assert all(e["colour"].startswith("#") and len(e["colour"]) == 7 for e in captions)
    assert all(len(e["emphasis_words"]) <= 2 for e in captions)


def test_normalizer_only_snaps_to_nearby_word_boundaries():
    edl = base_edl()
    edl["segments"][0]["source_start_s"] = 0.12  # supplied first word starts at 0.10; within 40 ms
    edl["segments"][0]["timeline_start_s"] = 0.12
    # Keep timeline duration aligned for schema/invariants.
    edl["segments"][0]["timeline_end_s"] = 3.0
    normalized = edl_normalize(edl, tolerance_s=0.04)
    assert normalized["segments"][0]["source_start_s"] == 0.1
    assert any("snapped" in x for x in normalized["metadata"]["normalization"]["changes"])
    assert validate_edl(normalized) == []


def test_rejects_extra_root_properties_even_without_jsonschema():
    edl = base_edl()
    edl["raw_filtergraph"] = "drawtext=..."
    errors = validate_edl(edl, use_jsonschema=False)
    assert any("unknown root property" in e for e in errors)


def test_long_form_rule_path_never_adds_timer_zoom():
    edl = base_edl(kind="long")
    assert not any(e["kind"] == "effect" and e["type"] in {"push_in", "shake"} for e in edl["events"])
