from __future__ import annotations

import edit_compiler


def _events():
    return [
        {"transform": "push", "start": 0.0, "end": 1.5, "intensity": 1},
        {"transform": "punch_in", "start": 1.5, "end": 2.7, "intensity": 2},
        {"transform": "push", "start": 3.0, "end": 4.5, "intensity": 1},
        {"transform": "punch_in", "start": 4.5, "end": 5.5, "intensity": 3},
        {"transform": "push", "start": 6.0, "end": 7.0, "intensity": 1},
    ]


def test_batched_short_zoompan_contains_all_timed_events_and_one_stage():
    graph_filter = edit_compiler._build_batched_short_zoompan_filter(
        _events(), 1080, 1920, fps=30
    )
    assert graph_filter is not None
    assert graph_filter.startswith("zoompan=z='min(1.35,max(1.0,")
    assert graph_filter.count("if(between(in_time,") == 5
    assert "between(in_time,0.0000,1.5000),1.055000,1" in graph_filter
    assert "between(in_time,1.5000,2.7000),1.088000,1" in graph_filter
    assert "between(in_time,4.5000,5.5000),1.096000,1" in graph_filter
    assert ":d=1:s=1080x1920:fps=30" in graph_filter
    assert "split=2" not in graph_filter
    assert "overlay=" not in graph_filter


def test_batched_short_zoompan_preserves_cumulative_zoom_for_overlaps():
    events = [
        {"transform": "push", "start": 1, "end": 3, "intensity": 1},
        {"transform": "punch_in", "start": 2, "end": 4, "intensity": 1},
        {"transform": "push", "start": 4, "end": 5, "intensity": 1},
        {"transform": "punch_in", "start": 5, "end": 6, "intensity": 1},
    ]
    graph_filter = edit_compiler._build_batched_short_zoompan_filter(events, 720, 1280)
    assert graph_filter is not None
    assert graph_filter.count("if(between(in_time,") == 4
    assert "*" in graph_filter
    assert "min(1.35,max(1.0," in graph_filter


def test_batched_short_zoompan_fails_closed_for_unsupported_transform():
    events = _events()
    events[0] = {**events[0], "transform": "shake"}
    assert edit_compiler._build_batched_short_zoompan_filter(events, 1080, 1920) is None


def test_batched_short_zoompan_fails_closed_for_bad_timing_or_dimensions():
    events = _events()
    events[0] = {**events[0], "end": 0.0}
    assert edit_compiler._build_batched_short_zoompan_filter(events, 1080, 1920) is None
    assert edit_compiler._build_batched_short_zoompan_filter(_events(), 0, 1920) is None
    assert edit_compiler._build_batched_short_zoompan_filter(_events(), 1080, 1920, fps=0) is None
