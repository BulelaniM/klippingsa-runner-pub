from __future__ import annotations

import unittest

import cut_scorer
import longform_pacing
import short_reframe
import transition_planner
import bot
from unittest.mock import patch


class SourceTimebaseTests(unittest.TestCase):
    def test_regional_word_times_shift_once_and_invalid_rows_are_dropped(self):
        result = cut_scorer.shift_word_timestamps_to_source_time(
            [
                {"start": 2.0, "end": 2.35, "text": "hello", "estimated": False},
                {"start": 9.98, "end": 10.04, "text": "edge", "estimated": False},
                {"start": 10.3, "end": 10.5, "text": "outside", "estimated": False},
                {"start": 4.0, "end": 3.9, "text": "inverted", "estimated": False},
                {"start": 33.0, "end": 33.2, "text": "already source", "timebase": "source"},
            ],
            offset_seconds=20.0, source_duration=100.0, region_duration=10.0,
        )
        words = result["words"]
        self.assertEqual([w["text"] for w in words], ["hello", "edge", "already source"])
        self.assertAlmostEqual(words[0]["start"], 22.0)
        self.assertAlmostEqual(words[0]["end"], 22.35)
        self.assertAlmostEqual(words[1]["end"], 30.0)  # tolerance-only overshoot is clamped
        self.assertAlmostEqual(words[2]["start"], 33.0)  # no double shift
        self.assertEqual(result["diagnostics"]["dropped_region_bounds"], 1)
        self.assertEqual(result["diagnostics"]["dropped_invalid_words"], 1)
        self.assertEqual(result["diagnostics"]["already_source_words"], 1)

    def test_region_and_source_bounds_are_respected(self):
        result = cut_scorer.shift_word_timestamps_to_source_time(
            [{"start": 4.8, "end": 5.2, "text": "past region"}],
            offset_seconds=8, source_duration=10, region_duration=5,
        )
        self.assertEqual(result["words"], [])
        self.assertEqual(result["diagnostics"]["dropped_region_bounds"], 1)

    def test_silence_interval_shift_validates_region_bounds(self):
        spans = (x for x in [
            {"start": 1.0, "end": 1.4},
            {"start": -2.0, "end": -1.0},
            {"start": 9.9, "end": 10.04},
        ])
        result = cut_scorer.shift_silence_intervals_to_source_time(
            spans, offset_seconds=20.0, source_duration=100.0, region_duration=10.0,
        )
        self.assertEqual(result["diagnostics"]["input_intervals"], 3)
        self.assertEqual(result["diagnostics"]["dropped_intervals"], 1)
        self.assertEqual(result["silences"][0], {"start": 21.0, "end": 21.4})
        self.assertEqual(result["silences"][1], {"start": 29.9, "end": 30.0})


class ThoughtBoundaryTests(unittest.TestCase):
    def test_ellipsis_is_not_a_terminal_sentence(self):
        for text in ("Personally, I think about…", "Personally, I think about...", 'He paused and said “maybe…”'):
            complete, reason = cut_scorer.sentence_completeness(text)
            self.assertFalse(complete, (text, reason))
            self.assertFalse(cut_scorer.has_terminal_sentence_punctuation(text))
        self.assertTrue(cut_scorer.has_terminal_sentence_punctuation('That is enough.”'))
        self.assertTrue(cut_scorer.sentence_completeness('That is enough.”')[0])

    def test_sentence_candidates_continue_after_trailing_ellipsis(self):
        words = [
            {"start": 0.0, "end": 0.25, "text": "Personally,"},
            {"start": 0.25, "end": 0.45, "text": "I"},
            {"start": 0.45, "end": 0.85, "text": "think"},
            {"start": 0.85, "end": 1.0, "text": "about…"},
            {"start": 1.1, "end": 1.45, "text": "a"},
            {"start": 1.45, "end": 1.85, "text": "better"},
            {"start": 1.85, "end": 2.15, "text": "solution."},
        ]
        spans = cut_scorer.complete_sentence_spans(words, 0, 4, min_seconds=1, max_seconds=5)
        self.assertEqual(len(spans), 1)
        self.assertIn("about… a better solution.", spans[0]["text"])

    def test_transition_flags_trailing_ellipsis_and_manual_review(self):
        flags = transition_planner.boundary_review_flags(
            {"k": "clip", "transcript_excerpt": "I still think about…", "boundary_review_required": True},
            {"k": "clip", "transcript_excerpt": "But there is another side."},
        )
        self.assertIn("left_ends_with_ellipsis", flags)
        self.assertIn("left_boundary_requires_word_timing_review", flags)
        self.assertIn("right_starts_with_connector", flags)


class MotionContinuityTests(unittest.TestCase):
    def test_stabilizer_clamps_values_times_and_velocity(self):
        original = [
            {"t": 0.0, "x": 0.1, "y": 0.5},
            {"t": 0.5, "x": 0.95, "y": 0.5},
            {"t": 0.51, "x": -0.5, "y": 1.5},  # duplicate-close, clamped and merged
            {"t": 1.0, "x": 0.9, "y": 0.4},
            {"t": 2.0, "x": 0.92, "y": 0.4},
        ]
        result = short_reframe.stabilize_keyframes(original, 2.0, max_velocity_per_second=0.2)
        self.assertEqual(result[0]["t"], 0.0)
        self.assertEqual(result[-1]["t"], 2.0)
        self.assertTrue(all(0 <= row["x"] <= 1 and 0 <= row["y"] <= 1 for row in result))
        for left, right in zip(result, result[1:]):
            dt = right["t"] - left["t"]
            if dt > 0:
                self.assertLessEqual(abs(right["x"] - left["x"]), 0.2 * dt + 1e-5)
                self.assertLessEqual(abs(right["y"] - left["y"]), 0.2 * dt + 1e-5)

    def test_smoothstep_motion_expression_is_explicit_and_escaped(self):
        track = [{"t": 0.0, "x": 0.1}, {"t": 1.0, "x": 0.9}, {"t": 2.0, "x": 0.4}]
        linear = short_reframe.motion_expression(track, "x", 2.0)
        eased = short_reframe.motion_expression(track, "x", 2.0, interpolation="smoothstep")
        self.assertIn("if(lt(t\\,", eased)
        self.assertIn("3-2*(", eased)
        self.assertNotEqual(linear, eased)
        self.assertNotIn("nan", eased.lower())

    def test_longform_motion_gate_drops_unverified_or_too_close_zoom_events(self):
        events = [
            {"transform": "push", "start": "not-a-time", "end": 1.5, "reason": "emphasis",
             "face_cue_verified": True, "face_center": [0.5, 0.5]},
            {"transform": "push", "start": 10.0, "end": 11.5, "reason": "deterministic_pacing"},
            {"transform": "punch_in", "start": 20.0, "end": 21.5, "reason": "emphasis",
             "face_cue_verified": True, "face_center": [0.5, 0.5]},
            {"transform": "push", "start": 25.0, "end": 26.5, "reason": "reveal",
             "face_cue_verified": True, "face_center": [0.4, 0.45]},
            {"transform": "push", "start": 35.0, "end": 36.5, "reason": "reveal",
             "face_cue_verified": True, "face_center": [0.4, 0.45]},
            {"png": "chapter.png", "start": 40.0, "end": 42.0, "chapter_boundary": True},
        ]
        accepted, report = longform_pacing.enforce_motion_continuity(events, duration=50, minimum_zoom_gap_seconds=11)
        self.assertEqual([row.get("start") for row in accepted if row.get("transform")], [20.0, 35.0])
        self.assertTrue(all(row.get("motion_continuity_validated") for row in accepted if row.get("transform")))
        self.assertTrue(any(row.get("chapter_boundary") for row in accepted))
        self.assertEqual(report["dropped_unverified_zoom_events"], 1)
        self.assertEqual(report["dropped_zoom_spacing_events"], 1)
        self.assertEqual(report["dropped_invalid_zoom_events"], 1)


class StrictBoundaryModeTests(unittest.TestCase):
    def test_missing_word_timing_marks_manual_review(self):
        keys = {
            "natural_editing_enabled": True,
            "word_timestamp_scoring_enabled": True,
            "cut_silence_snap_enabled": False,
            "join_scoring_enabled": False,
            "phase3_strict_word_boundaries_enabled": True,
        }
        old = {key: bot.CFG.get(key) for key in keys}
        bot.CFG.update(keys)
        item = {"k": "clip", "vid": "fixture", "s": 1.0, "e": 2.0}
        try:
            with patch.object(bot, "_natural_source_data", return_value={"words": [], "silences": [], "quality": "unknown"}):
                result = bot.prepare_natural_edit_items([item], "short")
            self.assertTrue(result[0]["boundary_review_required"])
            self.assertEqual(result[0]["cut_diagnostics"]["phase3_boundary_status"], "manual_review_required")
            self.assertEqual(result[0]["s"], 1.0)
            self.assertEqual(result[0]["e"], 2.0)
        finally:
            for key, value in old.items():
                if value is None:
                    bot.CFG.pop(key, None)
                else:
                    bot.CFG[key] = value

    def test_estimated_timing_keeps_original_cut_and_marks_manual_review(self):
        keys = {
            "natural_editing_enabled": True,
            "word_timestamp_scoring_enabled": True,
            "cut_silence_snap_enabled": False,
            "join_scoring_enabled": False,
            "phase3_strict_word_boundaries_enabled": True,
            "cut_preroll_word_seconds": 0.12,
            "cut_postroll_word_seconds": 0.25,
            "cut_silence_snap_tolerance_seconds": 0.30,
            "cut_sentence_expand_seconds": 5.0,
            "sentence_max_seconds": 75,
        }
        old = {key: bot.CFG.get(key) for key in keys}
        bot.CFG.update(keys)
        item = {"k": "clip", "vid": "fixture", "s": 1.0, "e": 2.0}
        estimated_source = {
            "words": [
                {"start": 0.8, "end": 1.1, "text": "Personally," , "estimated": True},
                {"start": 1.1, "end": 1.4, "text": "I", "estimated": True},
                {"start": 1.4, "end": 1.8, "text": "think", "estimated": True},
                {"start": 1.8, "end": 2.3, "text": "about…", "estimated": True},
            ],
            "silences": [],
            "quality": "caption_estimate",
        }
        try:
            with patch.object(bot, "_natural_source_data", return_value=estimated_source):
                result = bot.prepare_natural_edit_items([item], "short")
            self.assertEqual(result[0]["s"], 1.0)
            self.assertEqual(result[0]["e"], 2.0)
            self.assertTrue(result[0]["boundary_review_required"])
            self.assertEqual(result[0]["cut_diagnostics"]["phase3_boundary_status"], "manual_review_required")
        finally:
            for key, value in old.items():
                if value is None:
                    bot.CFG.pop(key, None)
                else:
                    bot.CFG[key] = value


if __name__ == "__main__":
    unittest.main(verbosity=2)
