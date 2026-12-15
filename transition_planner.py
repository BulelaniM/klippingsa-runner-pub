"""Deterministic transition planning for Editorial Pro's existing edit decision list.

The planner does not reorder moments, invent footage, or alter source timestamps. It
chooses a small number of renderer-level join modes from explicit EDL metadata:
- short audio crossfade for normal source changes,
- a shorter overlap for nearly-contiguous selections from the same source,
- a brief held-frame/silence beat only at explicitly-labelled long-form chapter changes.

It also emits conservative review flags for suspicious sentence boundaries. These flags
are diagnostic; they never rewrite speech or suppress a clip on their own.
"""
from __future__ import annotations

import re
from typing import Any, Iterable

_CONNECTOR_ENDS = {
    "and", "but", "so", "because", "if", "that", "which", "who", "whom",
    "whose", "to", "with", "of", "at", "for", "when", "while", "although",
    "or", "the", "a", "an", "into", "from", "by", "then",
}
_CONNECTOR_STARTS = {
    "and", "but", "so", "because", "which", "that", "although", "while", "if", "when", "or",
}


def _text(item: dict[str, Any], side: str) -> str:
    if side == "left":
        keys = ("transcript_excerpt", "text", "narration", "editorial_summary")
    else:
        keys = ("transcript_excerpt", "text", "narration", "editorial_summary")
    for key in keys:
        value = str(item.get(key) or "").strip()
        if value:
            return value
    return ""


def _tokens(value: str) -> list[str]:
    return re.findall(r"[\w'-]+", str(value or "").lower())


def boundary_review_flags(left: dict[str, Any], right: dict[str, Any]) -> list[str]:
    """Return conservative flags for possibly unfinished thought boundaries."""
    flags: list[str] = []
    left_text = _text(left, "left")
    right_text = _text(right, "right")
    left_tokens, right_tokens = _tokens(left_text), _tokens(right_text)
    left_diag = left.get("cut_diagnostics") or {}
    right_diag = right.get("cut_diagnostics") or {}
    if left_diag.get("sentence_complete") is False:
        flags.append("left_thought_may_be_incomplete")
    if left.get("boundary_review_required") or left_diag.get("phase3_boundary_status") == "manual_review_required":
        flags.append("left_boundary_requires_word_timing_review")
    if right.get("boundary_review_required") or right_diag.get("phase3_boundary_status") == "manual_review_required":
        flags.append("right_boundary_requires_word_timing_review")
    if left_tokens and left_tokens[-1] in _CONNECTOR_ENDS:
        flags.append("left_ends_with_connector")
    if left_text.rstrip().endswith(("…", "...")):
        flags.append("left_ends_with_ellipsis")
    if right_diag.get("start_fragment") is True:
        flags.append("right_starts_with_fragment")
    if right_tokens and right_tokens[0] in _CONNECTOR_STARTS:
        flags.append("right_starts_with_connector")
    # Preserve order but avoid duplicate flags from transcript text and cut diagnostics.
    return list(dict.fromkeys(flags))


def _source_id(item: dict[str, Any]) -> str:
    return str(item.get("vid") or item.get("source_id") or "").strip()



def is_safe_continuous_source_join(left: dict[str, Any], right: dict[str, Any],
                                  config: dict[str, Any] | None = None) -> bool:
    """Whether two adjacent clips can be joined without generated tail/preroll.

    Requires real word-aligned boundary diagnostics for both sides. This avoids
    suppressing protective tails when only approximate YouTube-caption timing exists.
    """
    cfg = config or {}
    if left.get("k") != "clip" or right.get("k") != "clip":
        return False
    source = _source_id(left)
    if not source or source != _source_id(right):
        return False
    try:
        gap = float(right.get("s", 0.0)) - float(left.get("e", 0.0))
    except (TypeError, ValueError):
        return False
    tolerance = max(0.0, min(0.75, float(cfg.get("transition_contiguous_source_tolerance_seconds", 0.15))))
    # An overlap can replay already-heard words; only allow a tiny rounding tolerance.
    if gap < -0.02 or gap > tolerance:
        return False
    left_diag = left.get("cut_diagnostics") or {}
    right_diag = right.get("cut_diagnostics") or {}
    if left_diag.get("quality") != "word_aligned" or right_diag.get("quality") != "word_aligned":
        return False
    if left_diag.get("cut_inside_word") or left_diag.get("cut_inside_end_word"):
        return False
    if right_diag.get("cut_inside_word") or right_diag.get("cut_inside_start_word"):
        return False
    if left_diag.get("sentence_complete") is False or right_diag.get("start_fragment") is True:
        return False
    if boundary_review_flags(left, right):
        return False
    return True


def is_explicit_chapter_change(left: dict[str, Any], right: dict[str, Any], kind: str) -> bool:
    left_chapter = str(left.get("chapter") or "").strip()
    right_chapter = str(right.get("chapter") or "").strip()
    return bool(kind == "long" and left.get("k") == "clip" and right.get("k") == "clip"
                and left_chapter and right_chapter and left_chapter.casefold() != right_chapter.casefold())

def plan_transitions(items: Iterable[dict[str, Any]], *, kind: str, config: dict[str, Any] | None = None,
                     enabled: bool = True) -> list[dict[str, Any]]:
    """Produce one join descriptor for each adjacent rendered part.

    Result length is ``max(0, len(items)-1)``. Disabled mode describes the previous
    standard crossfade path, preserving behavior while still allowing one code path.
    """
    cfg = config or {}
    planned = [dict(item) for item in (items or [])]
    standard = max(0.02, min(0.08, float(cfg.get("join_audio_crossfade_seconds", 0.05))))
    continuous = max(0.008, min(0.03, float(cfg.get("transition_contiguous_crossfade_seconds", 0.015))))
    tolerance = max(0.0, min(0.75, float(cfg.get("transition_contiguous_source_tolerance_seconds", 0.15))))
    pause = max(0.08, min(0.30, float(cfg.get("transition_chapter_pause_seconds", 0.16))))
    j_cut_enabled = bool(kind == "long" and cfg.get("longform_j_cut_enabled", True))
    j_cut_lead = max(0.20, min(0.40, float(cfg.get("longform_j_cut_seconds", 0.28))))
    specs: list[dict[str, Any]] = []

    for index, (left, right) in enumerate(zip(planned, planned[1:])):
        flags = boundary_review_flags(left, right)
        base = {
            "join_index": index,
            "left_id": str(left.get("mid") or left.get("vid") or left.get("k") or index),
            "right_id": str(right.get("mid") or right.get("vid") or right.get("k") or index + 1),
            "review_flags": flags,
        }
        if not enabled:
            specs.append({**base, "mode": "crossfade", "crossfade_seconds": standard,
                          "pause_seconds": 0.0, "reason": "transition_quality_disabled"})
            continue

        if is_explicit_chapter_change(left, right, kind):
            specs.append({**base, "mode": "chapter_breath", "crossfade_seconds": 0.0,
                          "pause_seconds": pause,
                          "reason": "explicit_long_form_chapter_change"})
            continue

        left_source, right_source = _source_id(left), _source_id(right)
        if left.get("k") == "clip" and right.get("k") == "clip" and left_source and left_source == right_source:
            try:
                gap = float(right.get("s", 0.0)) - float(left.get("e", 0.0))
            except (TypeError, ValueError):
                gap = 999.0
            if is_safe_continuous_source_join(left, right, cfg):
                specs.append({**base, "mode": "continuous_source", "crossfade_seconds": continuous,
                              "pause_seconds": 0.0,
                              "reason": "same_source_word_aligned_continuity", "source_gap_seconds": round(gap, 4)})
                continue
            if -0.02 <= gap <= tolerance:
                specs.append({**base, "mode": "crossfade", "crossfade_seconds": standard,
                              "pause_seconds": 0.0,
                              "reason": "same_source_but_word_alignment_not_safe_for_tail_suppression",
                              "source_gap_seconds": round(gap, 4)})
                continue

        # A subtle J-cut on a predictable subset of clean long-form source changes:
        # incoming audio leads its picture by 0.20-0.40s, without changing EDL order.
        if (j_cut_enabled and index % 4 == 2 and not flags
                and left.get("k") == "clip" and right.get("k") == "clip"
                and left_source and right_source and left_source != right_source):
            specs.append({**base, "mode": "j_cut", "crossfade_seconds": j_cut_lead,
                          "lead_seconds": j_cut_lead, "pause_seconds": 0.0,
                          "reason": "restrained_long_form_audio_leads_picture"})
            continue
        specs.append({**base, "mode": "crossfade", "crossfade_seconds": standard,
                      "pause_seconds": 0.0, "reason": "standard_source_or_asset_change"})
    return specs


def transition_adjustment(spec: dict[str, Any]) -> float:
    """Timeline adjustment applied after the left part for a particular join."""
    mode = str((spec or {}).get("mode", "crossfade"))
    if mode == "chapter_breath":
        return max(0.0, float(spec.get("pause_seconds", 0.0)))
    return -max(0.0, float(spec.get("crossfade_seconds", 0.0)))


def expected_timeline_duration(part_durations: Iterable[float], join_specs: Iterable[dict[str, Any]]) -> float:
    durations = [max(0.0, float(x)) for x in (part_durations or [])]
    specs = list(join_specs or [])
    return max(0.0, sum(durations) + sum(transition_adjustment(s) for s in specs[:max(0, len(durations) - 1)]))


def cumulative_part_start(part_durations: Iterable[float], join_specs: Iterable[dict[str, Any]], index: int) -> float:
    """Start time in the composed render for part ``index`` (clamped to valid range)."""
    durations = [max(0.0, float(x)) for x in (part_durations or [])]
    if not durations:
        return 0.0
    index = max(0, min(int(index), len(durations) - 1))
    specs = list(join_specs or [])
    start = 0.0
    for i in range(index):
        start += durations[i]
        if i < len(specs):
            start += transition_adjustment(specs[i])
    return max(0.0, start)
