import math
import pytest
from style_fingerprint import _ratio, style_distance


def test_ratio_parsing_is_safe():
    assert _ratio("30000/1001") == pytest.approx(29.97002997)
    assert _ratio("0/0") is None
    assert _ratio("N/A") is None
    assert _ratio("abc") is None


def test_style_distance_compares_only_valid_measured_values_and_is_bounded():
    fingerprint = {
        "visual": {"visual_changes_per_min": 30.0, "average_shot_s_approx": 2.0},
        "media": {},
        "audio": {"integrated_lufs": -8.7},
    }
    profile = {
        "targets": {"visual_changes_per_min": 28.0, "average_shot_s_approx": 2.2, "integrated_lufs": -12.5},
        "tolerances": {"visual_changes_per_min": 8.0, "average_shot_s_approx": 0.8, "integrated_lufs": 1.5},
        "weights": {"visual_changes_per_min": 0.5, "average_shot_s_approx": 0.3, "integrated_lufs": 0.2},
    }
    score = style_distance(fingerprint, profile)
    assert score["available"] is True
    assert 0.0 <= score["style_distance"] <= 1.0
    assert score["target_count_compared"] == 3
    assert "lower is closer" in score["interpretation"].lower()


def test_style_distance_reports_missing_metrics_instead_of_guessing():
    score = style_distance({"visual": {}, "media": {}, "audio": {}}, {
        "targets": {"visual_changes_per_min": 5},
        "tolerances": {"visual_changes_per_min": 2},
        "weights": {"visual_changes_per_min": 1}
    })
    assert score["available"] is False
    assert score["missing_metrics"] == ["visual_changes_per_min"]


def test_reference_fingerprints_are_not_used_as_loudness_targets():
    from pathlib import Path
    import json
    root = Path(__file__).parent / "styles"
    for name in ("shorts_energy_v1.json", "conversation_multicam_v1.json"):
        profile = json.loads((root / name).read_text(encoding="utf-8"))
        assert profile["audio_policy"]["true_peak_max_dbtp"] <= -1.0
        assert profile["audio_policy"]["target_lufs"] in (-12.5, -14.0)


def test_style_profiles_use_current_measured_visual_targets_not_reference_loudness():
    from pathlib import Path
    import json
    root = Path(__file__).parent / "styles"
    pairs = (
        ("shorts_energy_v1.json", "reference_short_portrait_fingerprint.json"),
        ("conversation_multicam_v1.json", "reference_conversation_landscape_fingerprint.json"),
    )
    for profile_name, reference_name in pairs:
        profile = json.loads((root / profile_name).read_text(encoding="utf-8"))
        reference = json.loads((root / reference_name).read_text(encoding="utf-8"))
        measured = reference["measurement"]["visual"]
        assert profile["evidence_status"] == "draft"
        assert profile["target_evidence"]["evidence_status"] == "draft"
        for key in ("visual_changes_per_min", "average_shot_s_approx",
                    "flashes_per_min_approx", "bw_beats_per_min_approx"):
            assert profile["targets"][key] == measured[key]
        assert "black_frame_pct_sampled" not in profile["targets"]
        assert "integrated_lufs" not in profile["targets"]
        assert "true_peak_dbtp" not in profile["targets"]
