"""Regression tests for the Phase 3 long-form pacing and chapter layer."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import edit_compiler
import fx_library
import longform_pacing


class LongFormPacingTests(unittest.TestCase):
    def test_pacing_is_long_form_only_and_respects_off(self):
        self.assertTrue(longform_pacing.pacing_enabled({"longform_pacing_enabled": True}, "long"))
        self.assertFalse(longform_pacing.pacing_enabled({"longform_pacing_enabled": True}, "short"))
        self.assertFalse(longform_pacing.pacing_enabled({"longform_pacing_enabled": True, "edit_level_long": "off"}, "long"))
        self.assertFalse(longform_pacing.pacing_enabled({"longform_pacing_enabled": False}, "long"))

    def test_pattern_interrupts_are_deterministic_bounded_and_alternate(self):
        first = longform_pacing.plan_pattern_interrupts(102, interval_seconds=20, start_seconds=20,
                                                         occupied_times=[20], hook_guard_seconds=2.5)
        second = longform_pacing.plan_pattern_interrupts(102, interval_seconds=20, start_seconds=20,
                                                          occupied_times=[20], hook_guard_seconds=2.5)
        self.assertEqual(first, second)
        self.assertTrue(first)
        self.assertEqual([e["transform"] for e in first[:2]], ["push", "punch_in"])
        self.assertTrue(all(15 <= (b["start"] - a["start"]) <= 25 for a, b in zip(first, first[1:])))
        self.assertTrue(all(e["start"] >= 20 and e["end"] <= 102 for e in first))
        self.assertNotIn(20.0, [e["start"] for e in first])

    def test_pattern_interval_is_clamped_to_15_25_seconds(self):
        events = longform_pacing.plan_pattern_interrupts(80, interval_seconds=1, start_seconds=15)
        self.assertTrue(events)
        if len(events) > 1:
            self.assertAlmostEqual(events[1]["start"] - events[0]["start"], 15.0)

    def test_director_effects_snap_to_transcript_time_and_keep_reason(self):
        directive = {"beats": [{"beat_id": "b1", "start_word": 0, "end_word": 2,
            "effects": [{"type": "flash", "at_word": 1, "duration": 1.2, "intensity": 1,
                         "reason": "topic change"}]}]}
        context = {"words": [{"index": 0, "text": "Before", "start": 1.0},
                             {"index": 1, "text": "reveal", "start": 3.1},
                             {"index": 2, "text": "now", "start": 4.0}],
                   "segments": [{"beat_id": "b1", "vid": "srcA", "source_start": 1.0,
                                 "source_end": 10.0, "source_date": "2025-02-03"}]}
        items = [{"k": "clip", "vid": "srcA", "s": 1.0, "e": 10.0, "chapter": "Context"}]
        events = longform_pacing.build_director_effect_events(directive, context, items, [9.0], [],
            root=Path(tempfile.mkdtemp()), config={"edit_hook_protect_seconds_long": 0}, style={},
            fx_library_module=fx_library, edit_compiler_module=edit_compiler)
        self.assertEqual(len(events), 1)
        self.assertAlmostEqual(events[0]["start"], 2.1, places=3)
        self.assertEqual(events[0]["transform"], "flash")
        self.assertEqual(events[0]["reason"], "topic change")

    def test_chapter_cards_only_appear_at_explicit_chapter_changes(self):
        with tempfile.TemporaryDirectory() as td:
            items = [
                {"k": "clip", "vid": "a", "s": 0, "e": 10, "chapter": "Background"},
                {"k": "clip", "vid": "b", "s": 0, "e": 10, "chapter": "Background"},
                {"k": "clip", "vid": "c", "s": 0, "e": 10, "chapter": "Response"},
                {"k": "clip", "vid": "d", "s": 0, "e": 10, "chapter": "Conclusion"},
            ]
            joins = [{"mode": "crossfade", "crossfade_seconds": .04},
                     {"mode": "chapter_breath", "pause_seconds": .2},
                     {"mode": "chapter_breath", "pause_seconds": .2}]
            events = longform_pacing.chapter_title_events(items, [10, 10, 10, 10], joins,
                root=td, config={"longform_chapter_cards_enabled": True, "edit_hook_protect_seconds_long": 0},
                style={}, fx_library_module=fx_library, existing_events=[])
            self.assertEqual(len(events), 2)
            self.assertIn("Response", events[0]["label"])
            self.assertIn("Conclusion", events[1]["label"])
            self.assertTrue(Path(events[0]["png"]).is_file())
            self.assertAlmostEqual(events[0]["start"], 20.16, places=2)

    def test_longform_sfx_are_word_aligned_spaced_and_hook_guarded(self):
        directive = {"beats": [{"beat_id": "b1", "sfx": [
            {"type": "hit", "at_word": 0}, {"type": "hit", "at_word": 2},
            {"type": "whoosh", "at_word": 3}
        ]}]}
        context = {"segments": [{"beat_id": "b1", "vid": "src", "source_start": 10.0,
                    "source_end": 40.0, "word_start_index": 0, "word_end_index": 3}],
                   "words": [{"index": 0, "start": 10.2, "end": 10.5, "text": "Opening"},
                             {"index": 1, "start": 11.0, "end": 11.3, "text": "continues"},
                             {"index": 2, "start": 20.0, "end": 20.3, "text": "reveal"},
                             {"index": 3, "start": 21.0, "end": 21.3, "text": "now"}]}
        items = [{"k": "clip", "vid": "src", "s": 10.0, "e": 40.0, "chapter": "Story"}]
        cues = longform_pacing.build_longform_sfx_events(directive, context, items, [30.0], [], [],
            {"edit_hook_protect_seconds_long": 2.5, "longform_sfx_min_gap_seconds": 8,
             "longform_sfx_max_per_video": 18})
        self.assertEqual(len(cues), 1)
        self.assertEqual(cues[0]["type"], "hit")
        self.assertAlmostEqual(cues[0]["time"], 10.0)

    def test_timeline_card_renders_png_from_only_supplied_milestones(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "timeline.png"
            fx_library.render_timeline_card(target, text="2022: claim | 2023: response | 2024: review")
            from PIL import Image
            with Image.open(target) as im:
                self.assertEqual(im.mode, "RGBA")
                self.assertGreater(im.width, 300)
                self.assertGreater(im.height, 100)

    def test_events_respect_effect_budget_and_minimum_gap(self):
        with tempfile.TemporaryDirectory() as td:
            config = {"longform_pacing_enabled": True, "edit_level_long": "standard",
                      "longform_director_effects_enabled": False, "longform_chapter_cards_enabled": False,
                      "longform_pattern_interrupts_enabled": True, "longform_random_pattern_interrupts_enabled": True,
                      "longform_pattern_interval_seconds": 20,
                      "longform_pattern_start_seconds": 20, "longform_effects_max_per_video": 3,
                      "edit_hook_protect_seconds_long": 2.5}
            items = [{"k": "clip", "vid": str(i), "s": 0, "e": 12, "chapter": "A" if i < 3 else "B"}
                     for i in range(7)]
            durations = [12.0] * len(items)
            joins = [{"mode": "crossfade", "crossfade_seconds": .04} for _ in range(len(items)-1)]
            events, report = longform_pacing.build_longform_events({}, {"segments": [], "words": []}, items,
                durations, joins, [], root=td, run_name="test", config=config, style={}, fx_library_module=fx_library,
                edit_compiler_module=edit_compiler)
            self.assertLessEqual(len(events), 3)
            self.assertEqual(report["returned_events"], len(events))
            self.assertGreaterEqual(report["dropped_by_budget"], 0)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg/ffprobe unavailable")
    def test_real_ffmpeg_longform_preview_keeps_audio_and_video(self):
        with tempfile.TemporaryDirectory() as td:
            info = longform_pacing.render_preview(td, ffmpeg=shutil.which("ffmpeg"), ffprobe=shutil.which("ffprobe"),
                fx_library_module=fx_library, edit_compiler_module=edit_compiler, style=fx_library.load_style("style.json"))
            self.assertTrue(info["audio_video_streams_verified"])
            self.assertAlmostEqual(info["duration_seconds"], 30.0, delta=0.5)
            self.assertTrue(Path(info["video"]).is_file())
            self.assertTrue(Path(info["contact_sheet"]).is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
