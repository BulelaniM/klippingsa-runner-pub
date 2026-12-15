"""Regression tests for chapter-aware transitions and cut-boundary diagnostics."""
from __future__ import annotations
import unittest
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
import bot
import transition_planner


class TransitionPlannerTests(unittest.TestCase):
    def test_explicit_long_form_chapter_change_gets_short_breath(self):
        items = [
            {"k": "clip", "vid": "a", "s": 1.0, "e": 8.0, "chapter": "Context", "mid": "m1",
             "transcript_excerpt": "That is where the story ended."},
            {"k": "clip", "vid": "b", "s": 3.0, "e": 9.0, "chapter": "Response", "mid": "m2",
             "transcript_excerpt": "The response was very different."},
        ]
        specs = transition_planner.plan_transitions(items, kind="long", config={"transition_chapter_pause_seconds": 0.16}, enabled=True)
        self.assertEqual(len(specs), 1)
        self.assertEqual(specs[0]["mode"], "chapter_breath")
        self.assertAlmostEqual(specs[0]["pause_seconds"], 0.16)
        self.assertEqual(specs[0]["reason"], "explicit_long_form_chapter_change")

    def test_same_source_near_contiguous_clips_get_short_overlap(self):
        items = [
            {"k": "clip", "vid": "same", "s": 10.0, "e": 15.0, "chapter": "Main", "mid": "m1",
             "cut_diagnostics": {"quality": "word_aligned", "sentence_complete": True,
                                 "cut_inside_word": False, "cut_inside_end_word": False}},
            {"k": "clip", "vid": "same", "s": 15.04, "e": 20.0, "chapter": "Main", "mid": "m2",
             "cut_diagnostics": {"quality": "word_aligned", "sentence_complete": True,
                                 "cut_inside_word": False, "cut_inside_start_word": False, "start_fragment": False}},
        ]
        specs = transition_planner.plan_transitions(items, kind="long", config={}, enabled=True)
        self.assertEqual(specs[0]["mode"], "continuous_source")
        self.assertAlmostEqual(specs[0]["crossfade_seconds"], 0.015)
        self.assertAlmostEqual(specs[0]["source_gap_seconds"], 0.04)

    def test_disabled_mode_preserves_standard_audio_crossfade(self):
        items = [{"k": "clip", "vid": "a", "s": 1, "e": 4, "chapter": "A"},
                 {"k": "clip", "vid": "b", "s": 5, "e": 8, "chapter": "B"}]
        specs = transition_planner.plan_transitions(items, kind="long", config={"join_audio_crossfade_seconds": 0.05}, enabled=False)
        self.assertEqual(specs[0]["mode"], "crossfade")
        self.assertAlmostEqual(specs[0]["crossfade_seconds"], 0.05)
        self.assertEqual(specs[0]["pause_seconds"], 0.0)

    def test_clean_long_form_source_change_can_use_a_j_cut(self):
        items = [
            {"k": "clip", "vid": "source_a", "s": 0.0, "e": 8.0, "chapter": "Context", "mid": "a",
             "transcript_excerpt": "The explanation is complete."},
            {"k": "clip", "vid": "source_b", "s": 2.0, "e": 10.0, "chapter": "Context", "mid": "b",
             "transcript_excerpt": "The response begins here."},
            {"k": "clip", "vid": "source_c", "s": 1.0, "e": 7.0, "chapter": "Context", "mid": "c",
             "transcript_excerpt": "More context follows."},
            {"k": "clip", "vid": "source_d", "s": 4.0, "e": 12.0, "chapter": "Context", "mid": "d",
             "transcript_excerpt": "Finally, a complete sentence."},
        ]
        specs = transition_planner.plan_transitions(items, kind="long",
            config={"longform_j_cut_enabled": True, "longform_j_cut_seconds": 0.28}, enabled=True)
        self.assertEqual(specs[2]["mode"], "j_cut")
        self.assertAlmostEqual(specs[2]["lead_seconds"], 0.28)
        short_specs = transition_planner.plan_transitions(items, kind="short",
            config={"longform_j_cut_enabled": True, "longform_j_cut_seconds": 0.28}, enabled=True)
        self.assertTrue(all(spec["mode"] != "j_cut" for spec in short_specs))

    def test_story_ending_and_fragment_start_are_flagged_for_review(self):
        left = {"k": "clip", "transcript_excerpt": "She refused to answer because"}
        right = {"k": "clip", "transcript_excerpt": "But nobody expected this."}
        flags = transition_planner.boundary_review_flags(left, right)
        self.assertIn("left_ends_with_connector", flags)
        self.assertIn("right_starts_with_connector", flags)

    def test_timeline_accounts_for_pause_and_crossfade(self):
        d = [2.0, 3.0, 4.0]
        specs = [{"mode": "chapter_breath", "pause_seconds": 0.16},
                 {"mode": "crossfade", "crossfade_seconds": 0.05}]
        self.assertAlmostEqual(transition_planner.expected_timeline_duration(d, specs), 9.11)
        self.assertAlmostEqual(transition_planner.cumulative_part_start(d, specs, 1), 2.16)
        self.assertAlmostEqual(transition_planner.cumulative_part_start(d, specs, 2), 5.11)


    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg/ffprobe unavailable")
    def test_bot_render_uses_explicit_chapter_breath_when_feature_enabled(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for name in ("cache", "out", "run"):
                (root / name).mkdir()
            fixture = root / "fixture.mp4"
            built = subprocess.run([
                shutil.which("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=8",
                "-f", "lavfi", "-i", "sine=frequency=430:sample_rate=44100:duration=8",
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "27",
                "-c:a", "aac", "-shortest", str(fixture)], capture_output=True, text=True, timeout=45)
            if built.returncode:
                self.skipTest(f"could not build bot transition fixture: {built.stderr[-300:]}")

            old_paths = (bot.ROOT, bot.CACHE, bot.OUT, bot.RUN, bot.download, bot.captions, bot.LAYOUT["long"],
                         bot._run_render_qc_gate)
            keys = ("transition_quality_enabled", "natural_editing_enabled", "smooth_rendering_enabled",
                    "long_teaser_template_enabled", "subscribe_overlay_enabled", "end_card_enabled",
                    "long_intro_enabled", "master_audio_normalization", "burn_captions", "audio_aware_clip_ends",
                    "transition_chapter_pause_seconds", "longform_chapter_pause_seconds",
                    "transition_contiguous_source_tolerance_seconds", "transition_contiguous_crossfade_seconds",
                    "join_logging_enabled", "style_profile_enabled", "plan_v2_outro_required",
                    "edit_director_enabled", "longform_pacing_enabled", "longform_director_effects_enabled")
            old_settings = {key: bot.CFG.get(key) for key in keys}
            try:
                bot.ROOT = root
                bot.CACHE, bot.OUT, bot.RUN = root / "cache", root / "out", root / "run"
                bot.LAYOUT["long"] = (640, 360, 16, 28)
                bot.download = lambda vid: fixture
                bot.captions = lambda vid: []
                bot.CFG.update({
                    "transition_quality_enabled": True,
                    "natural_editing_enabled": False,
                    "smooth_rendering_enabled": False,
                    "long_teaser_template_enabled": False,
                    "subscribe_overlay_enabled": False,
                    "end_card_enabled": False,
                    # Isolate this transition-planner fixture from the user's config.
                    # Required Plan V2 outro is tested separately and appends a fourth part.
                    "plan_v2_outro_required": False,
                    "long_intro_enabled": False,
                    "master_audio_normalization": False,
                    "burn_captions": False,
                    "audio_aware_clip_ends": False,
                    "transition_chapter_pause_seconds": 0.16,
                    "longform_chapter_pause_seconds": 0.16,
                    "transition_contiguous_source_tolerance_seconds": 0.15,
                    "transition_contiguous_crossfade_seconds": 0.015,
                    "join_logging_enabled": False,
                    "style_profile_enabled": False,
                    "edit_director_enabled": False,
                    "longform_pacing_enabled": False,
                    "longform_director_effects_enabled": False,
                })
                # The assertion is about transition planning/render continuity;
                # strict media admission is covered by qc_gate's own tests.
                bot._run_render_qc_gate = lambda _path, _kind: {"status": "PASS", "exit_code": 0}
                items = [
                    {"k": "clip", "vid": "fixture", "s": 0.0, "e": 2.5, "chapter": "Context", "mid": "a",
                     "cut_diagnostics": {"quality": "word_aligned", "sentence_complete": True,
                                         "cut_inside_word": False, "cut_inside_end_word": False}},
                    {"k": "clip", "vid": "fixture", "s": 2.5, "e": 5.0, "chapter": "Context", "mid": "b",
                     "cut_diagnostics": {"quality": "word_aligned", "sentence_complete": True,
                                         "cut_inside_word": False, "cut_inside_end_word": False,
                                         "cut_inside_start_word": False, "start_fragment": False}},
                    {"k": "clip", "vid": "fixture", "s": 0.5, "e": 3.0, "chapter": "Response", "mid": "c",
                     "cut_diagnostics": {"quality": "word_aligned", "sentence_complete": True,
                                         "cut_inside_word": False, "cut_inside_end_word": False,
                                         "cut_inside_start_word": False, "start_fragment": False}},
                ]
                planned, _ = bot.render(items, "long", "transition_bot_test")
                media = root / "out" / "transition_bot_test.mp4"
                manifest = json.loads((root / "run" / "transition_bot_test_render.json").read_text(encoding="utf-8"))
                self.assertTrue(media.is_file())
                self.assertGreater(planned, 0.0)
                specs = manifest["transition_plan"]
                self.assertEqual(len(specs), 2)
                self.assertEqual(specs[0]["mode"], "continuous_source")
                self.assertEqual(specs[1]["mode"], "chapter_breath")
                self.assertAlmostEqual(manifest["smooth_rendering"]["added_pause_seconds"], 0.16, places=2)
                decoded = subprocess.run([shutil.which("ffmpeg"), "-hide_banner", "-v", "error", "-xerror",
                                          "-i", str(media), "-f", "null", "-"], capture_output=True, text=True, timeout=45)
                self.assertEqual(decoded.returncode, 0, decoded.stderr)
            finally:
                bot.ROOT, bot.CACHE, bot.OUT, bot.RUN, bot.download, bot.captions = old_paths[:6]
                bot.LAYOUT["long"] = old_paths[6]
                bot._run_render_qc_gate = old_paths[7]
                for key, value in old_settings.items():
                    if value is None:
                        bot.CFG.pop(key, None)
                    else:
                        bot.CFG[key] = value


if __name__ == "__main__":
    unittest.main(verbosity=2)
