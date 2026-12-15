import unittest
import bot

class PlanV2QualityPolicyTests(unittest.TestCase):
    def setUp(self):
        self.old = bot.CFG.get("plan_v2_audio_targets_enabled")
        bot.CFG["plan_v2_audio_targets_enabled"] = True

    def tearDown(self):
        bot.CFG["plan_v2_audio_targets_enabled"] = self.old

    def test_plan_v2_enforcement_flags_are_off_by_default(self):
        self.assertFalse(bot.DEFAULTS["plan_v2_audio_targets_enabled"])
        self.assertFalse(bot.DEFAULTS["plan_v2_outro_required"])
        self.assertFalse(bot.DEFAULTS["qa_block_caption_text_collisions"])

    def test_long_and_short_share_requested_minus_14_lufs_target(self):
        short = bot._plan_v2_audio_targets("short")
        long = bot._plan_v2_audio_targets("long")
        self.assertEqual(short["target_lufs"], -14.0)
        self.assertEqual(long["target_lufs"], -14.0)
        self.assertEqual(short["lufs_tolerance"], 1.0)
        self.assertEqual(long["lufs_tolerance"], 1.0)

    def test_loudness_and_true_peak_both_required(self):
        t = bot._plan_v2_audio_targets("long")
        self.assertTrue(bot._audio_metrics_within_targets({"available": True, "integrated_lufs": -14.0, "true_peak_dbfs": -1.2}, t))
        self.assertFalse(bot._audio_metrics_within_targets({"available": True, "integrated_lufs": -9.1, "true_peak_dbfs": -1.2}, t))
        self.assertFalse(bot._audio_metrics_within_targets({"available": True, "integrated_lufs": -14.0, "true_peak_dbfs": 1.7}, t))
        self.assertFalse(bot._audio_metrics_within_targets({"available": False}, t))

    def test_ellipsis_is_not_a_closed_teaser_sentence(self):
        self.assertFalse(bot.editorial_formats.teaser_sentence_ends("Personally, I think a..."))
        self.assertFalse(bot.editorial_formats.teaser_sentence_ends("Personally, I think a…"))
        self.assertTrue(bot.editorial_formats.teaser_sentence_ends("The point is clear."))
        self.assertTrue(bot.editorial_formats.teaser_sentence_ends("Did you see that?"))


    @unittest.skipUnless(__import__("shutil").which("ffmpeg") and __import__("shutil").which("ffprobe"), "FFmpeg/ffprobe required")
    def test_qa_blocks_audio_outside_plan_v2_range(self):
        import json
        import shutil
        import subprocess
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        old_outro = bot.CFG.get("plan_v2_outro_required")
        old_visual = bot.CFG.get("visual_analysis")
        try:
            bot.CFG["plan_v2_audio_targets_enabled"] = True
            bot.CFG["plan_v2_outro_required"] = False
            bot.CFG["visual_analysis"] = False
            with tempfile.TemporaryDirectory() as td:
                video = Path(td) / "out_of_range.mp4"
                build = subprocess.run([
                    shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25:duration=5",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=5",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(video)
                ], capture_output=True, text=True, timeout=30)
                self.assertEqual(build.returncode, 0, build.stderr)
                with patch.object(bot, "_write_qa_artifacts", return_value=None):
                    qa = bot.qa_report(video, "long", expected_seconds=5, full_decode=True, render_verified=False)
                self.assertEqual(qa["status"], "critical_failure")
                self.assertTrue(any("integrated loudness" in reason for reason in qa["critical_failures"]))
                self.assertTrue(bot.qa_blocks_upload(qa))
        finally:
            bot.CFG["plan_v2_outro_required"] = old_outro
            bot.CFG["visual_analysis"] = old_visual

    @unittest.skipUnless(__import__("shutil").which("ffmpeg") and __import__("shutil").which("ffprobe"), "FFmpeg/ffprobe required")
    def test_collision_gate_fails_closed_when_visual_module_unavailable(self):
        import shutil
        import subprocess
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        old_gate = bot.CFG.get("qa_block_caption_text_collisions")
        old_visual_enabled = bot.CFG.get("visual_analysis")
        old_vision = bot.editorial_vision
        try:
            bot.CFG["qa_block_caption_text_collisions"] = True
            bot.CFG["visual_analysis"] = True
            bot.editorial_vision = None
            with tempfile.TemporaryDirectory() as td:
                video = Path(td) / "collision_gate.mp4"
                built = subprocess.run([
                    shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25:duration=5",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=5",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(video)
                ], capture_output=True, text=True, timeout=30)
                self.assertEqual(built.returncode, 0, built.stderr)
                with patch.object(bot, "_write_qa_artifacts", return_value=None):
                    qa = bot.qa_report(video, "short", expected_seconds=5, full_decode=True, render_verified=False)
                self.assertTrue(any("collision gate could not run" in x for x in qa["critical_failures"]))
                self.assertTrue(bot.qa_blocks_upload(qa))
                # A loaded analyzer can also return an explicit unavailable result; that must fail closed too.
                from types import SimpleNamespace
                bot.editorial_vision = SimpleNamespace(analyze_video=lambda *a, **k: {
                    "available": False, "error": "simulated scanner failure"})
                with patch.object(bot, "_write_qa_artifacts", return_value=None):
                    qa2 = bot.qa_report(video, "short", expected_seconds=5, full_decode=True, render_verified=False)
                self.assertTrue(any("returned unavailable" in x for x in qa2["critical_failures"]))
                self.assertTrue(bot.qa_blocks_upload(qa2))
        finally:
            bot.CFG["qa_block_caption_text_collisions"] = old_gate
            bot.CFG["visual_analysis"] = old_visual_enabled
            bot.editorial_vision = old_vision

    @unittest.skipUnless(__import__("shutil").which("ffmpeg") and __import__("shutil").which("ffprobe"), "FFmpeg/ffprobe required")
    def test_short_collision_gate_forces_full_scan_and_blocks_single_flagged_frame(self):
        import shutil
        import subprocess
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import patch

        old_gate = bot.CFG.get("qa_block_caption_text_collisions")
        old_visual_enabled = bot.CFG.get("visual_analysis")
        old_scan_mode = bot.CFG.get("visual_scan_mode")
        old_visual = bot.editorial_vision
        captured = {}
        try:
            bot.CFG["qa_block_caption_text_collisions"] = True
            bot.CFG["visual_analysis"] = True
            bot.CFG["visual_scan_mode"] = "keyframes"
            def fake_analyze(*args, **kwargs):
                captured.update(kwargs)
                return {
                    "available": True, "scene_cut_count": 1, "average_shot_seconds": 2.5,
                    "scene_cut_timestamps": [], "potential_duplicate_shots": [],
                    "ui_dominant_sections": [], "ui_like_frame_samples": [],
                    "embedded_subtitles": {"collision_method": "large_saturated_background_text_overlap_v1",
                        "multiple_text_bands_pct": 11.1, "frames_with_multiple_text_bands": 1,
                        "multiple_text_band_timestamps": [40.53], "collision_timestamps": [40.53],
                        "likely_present": True, "presence_pct": 33.3},
                    "black_frame_sampling": {"sampled_black_frames": 0},
                    "face_detection": {"near_edge_pct_of_face_detections": 0, "frames_with_face": 0},
                    "contact_sheets": [], "limitations": [], "caption_collision_suspected_pct": 11.1
                }
            bot.editorial_vision = SimpleNamespace(analyze_video=fake_analyze)
            with tempfile.TemporaryDirectory() as td:
                video = Path(td) / "short_collision.mp4"
                built = subprocess.run([
                    shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25:duration=5",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=5",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(video)
                ], capture_output=True, text=True, timeout=30)
                self.assertEqual(built.returncode, 0, built.stderr)
                with patch.object(bot, "_write_qa_artifacts", return_value=None):
                    qa = bot.qa_report(video, "short", expected_seconds=5, full_decode=True, render_verified=False)
            self.assertEqual(captured.get("scan_mode"), "full")
            self.assertTrue(any("caption/background text collision" in x and "40.53s" in x
                                for x in qa["critical_failures"]))
            self.assertTrue(bot.qa_blocks_upload(qa))
        finally:
            bot.CFG["qa_block_caption_text_collisions"] = old_gate
            bot.CFG["visual_analysis"] = old_visual_enabled
            bot.CFG["visual_scan_mode"] = old_scan_mode
            bot.editorial_vision = old_visual


    @unittest.skipUnless(__import__("shutil").which("ffmpeg") and __import__("shutil").which("ffprobe"), "FFmpeg/ffprobe required")
    def test_collision_gate_fails_closed_for_legacy_analyzer_schema(self):
        import shutil
        import subprocess
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import patch

        old_gate = bot.CFG.get("qa_block_caption_text_collisions")
        old_visual_enabled = bot.CFG.get("visual_analysis")
        old_scan_mode = bot.CFG.get("visual_scan_mode")
        old_visual = bot.editorial_vision
        try:
            bot.CFG["qa_block_caption_text_collisions"] = True
            bot.CFG["visual_analysis"] = True
            bot.CFG["visual_scan_mode"] = "full"
            bot.editorial_vision = SimpleNamespace(analyze_video=lambda *args, **kwargs: {
                "available": True,
                "embedded_subtitles": {"multiple_text_bands_pct": 0.0, "collision_timestamps": []},
                "scene_cut_count": 0, "average_shot_seconds": 5.0,
                "scene_cut_timestamps": [], "potential_duplicate_shots": [],
                "ui_dominant_sections": [], "ui_like_frame_samples": [],
                "black_frame_sampling": {"sampled_black_frames": 0},
                "face_detection": {"near_edge_pct_of_face_detections": 0, "frames_with_face": 0},
                "contact_sheets": [], "limitations": [],
            })
            with tempfile.TemporaryDirectory() as td:
                video = Path(td) / "short_legacy_analyzer.mp4"
                built = subprocess.run([
                    shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25:duration=5",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=5",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(video)
                ], capture_output=True, text=True, timeout=30)
                self.assertEqual(built.returncode, 0, built.stderr)
                with patch.object(bot, "_write_qa_artifacts", return_value=None):
                    qa = bot.qa_report(video, "short", expected_seconds=5, full_decode=True, render_verified=False)
            self.assertTrue(any("does not provide spatial overlap evidence" in x for x in qa["critical_failures"]))
        finally:
            bot.CFG["qa_block_caption_text_collisions"] = old_gate
            bot.CFG["visual_analysis"] = old_visual_enabled
            bot.CFG["visual_scan_mode"] = old_scan_mode
            bot.editorial_vision = old_visual


    @unittest.skipUnless(__import__("shutil").which("ffmpeg") and __import__("shutil").which("ffprobe"), "FFmpeg/ffprobe required")
    def test_collision_gate_does_not_block_generic_bright_bands_without_spatial_overlap(self):
        import shutil
        import subprocess
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import patch

        old_gate = bot.CFG.get("qa_block_caption_text_collisions")
        old_visual_enabled = bot.CFG.get("visual_analysis")
        old_scan_mode = bot.CFG.get("visual_scan_mode")
        old_visual = bot.editorial_vision
        try:
            bot.CFG["qa_block_caption_text_collisions"] = True
            bot.CFG["visual_analysis"] = True
            bot.CFG["visual_scan_mode"] = "keyframes"
            bot.editorial_vision = SimpleNamespace(analyze_video=lambda *args, **kwargs: {
                "available": True, "scene_cut_count": 1, "average_shot_seconds": 2.5,
                "scene_cut_timestamps": [], "potential_duplicate_shots": [],
                "ui_dominant_sections": [], "ui_like_frame_samples": [],
                "embedded_subtitles": {
                    "collision_method": "large_saturated_background_text_overlap_v1",
                    "multiple_text_bands_pct": 20.0, "frames_with_multiple_text_bands": 2,
                    "multiple_text_band_timestamps": [1.5, 3.0], "collision_timestamps": [],
                    "likely_present": True, "presence_pct": 40.0,
                },
                "black_frame_sampling": {"sampled_black_frames": 0},
                "face_detection": {"near_edge_pct_of_face_detections": 0, "frames_with_face": 0},
                "contact_sheets": [], "limitations": [], "caption_collision_suspected_pct": 20.0,
            })
            with tempfile.TemporaryDirectory() as td:
                video = Path(td) / "short_bright_scene.mp4"
                built = subprocess.run([
                    shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25:duration=5",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=5",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(video)
                ], capture_output=True, text=True, timeout=30)
                self.assertEqual(built.returncode, 0, built.stderr)
                with patch.object(bot, "_write_qa_artifacts", return_value=None):
                    qa = bot.qa_report(video, "short", expected_seconds=5, full_decode=True, render_verified=False)
            self.assertFalse(any("caption/background text collision" in x for x in qa["critical_failures"]))
            self.assertTrue(any("no spatial overlap" in x for x in qa["flags"]))
        finally:
            bot.CFG["qa_block_caption_text_collisions"] = old_gate
            bot.CFG["visual_analysis"] = old_visual_enabled
            bot.CFG["visual_scan_mode"] = old_scan_mode
            bot.editorial_vision = old_visual


    def test_teaser_audio_tail_override_is_honoured_after_detected_silence(self):
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import patch

        config_keys = {
            "audio_aware_clip_ends": bot.CFG.get("audio_aware_clip_ends"),
            "clip_postroll_seconds": bot.CFG.get("clip_postroll_seconds"),
            "clip_max_tail_seconds": bot.CFG.get("clip_max_tail_seconds"),
            "clip_tail_silence_threshold_db": bot.CFG.get("clip_tail_silence_threshold_db"),
            "clip_tail_silence_min_seconds": bot.CFG.get("clip_tail_silence_min_seconds"),
        }
        try:
            bot.CFG["audio_aware_clip_ends"] = True
            bot.CFG["clip_postroll_seconds"] = 1.8
            bot.CFG["clip_max_tail_seconds"] = 5.0
            bot.CFG["clip_tail_silence_threshold_db"] = -38
            bot.CFG["clip_tail_silence_min_seconds"] = 0.22
            with tempfile.TemporaryDirectory() as td:
                source = Path(td) / "source.mp4"
                source.write_bytes(b"test placeholder for stat/cache identity")
                # scan starts at end-0.25=9.75, then a 0.45-second silence onset maps to 10.20s.
                fake_run = SimpleNamespace(returncode=0, stderr="silence_start: 0.500\n")
                with patch.object(bot, "run", return_value=fake_run):
                    chosen, method = bot.natural_clip_end(source, 10.0, 100.0, max_tail_override=0.35)
                self.assertEqual(method, "audio_silence_boundary")
                self.assertLessEqual(chosen, 10.351)
                self.assertGreaterEqual(chosen, 10.30)
        finally:
            for key, value in config_keys.items():
                if value is None:
                    bot.CFG.pop(key, None)
                else:
                    bot.CFG[key] = value

    def test_saved_teaser_plan_tail_is_clamped_on_rerender(self):
        cfg = dict(bot.DEFAULTS)
        cfg["teaser_sentence_tail_seconds"] = 0.35
        cfg["clip_max_tail_seconds"] = 5.0
        teaser = {"k": "clip", "max_tail_seconds": 1.9}
        hot_clip = {"k": "clip", "max_tail_seconds": 1.9}
        self.assertEqual(bot.effective_clip_tail_seconds("20261013_1145_teaser", "short", teaser, 1.9, cfg), 0.35)
        self.assertEqual(bot.effective_clip_tail_seconds("20261013_1145_hot_01", "short", hot_clip, 1.9, cfg), 1.9)
        self.assertIsNone(bot.effective_clip_tail_seconds("20261012_1800_story", "long", teaser, None, cfg))

    def test_teaser_tail_default_is_tight_and_release_version_is_bumped(self):
        self.assertEqual(bot.DEFAULTS["teaser_sentence_tail_seconds"], 0.35)
        self.assertEqual(bot.PIPELINE_VERSION, "7.6.1")

    def test_outro_is_added_only_for_long_form_when_required(self):
        old = bot.CFG.get("plan_v2_outro_required")
        try:
            bot.CFG["plan_v2_outro_required"] = True
            long_items = bot.prepare_long_form_templates([], "long", "test")
            short_items = bot.prepare_long_form_templates([], "short", "test")
            self.assertEqual(sum(x.get("template") == "end_card" for x in long_items), 1)
            self.assertFalse(any(x.get("template") == "end_card" for x in short_items))
        finally:
            bot.CFG["plan_v2_outro_required"] = old

if __name__ == "__main__":
    unittest.main(verbosity=2)
