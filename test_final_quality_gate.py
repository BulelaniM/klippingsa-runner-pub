from __future__ import annotations
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
import bot
import qa_batch


class FinalQualityGateTests(unittest.TestCase):
    def test_short_aspect_check_accepts_nine_sixteen(self):
        values, warning = bot._frame_shape_diagnostics(1080, 1920, "short")
        self.assertTrue(values["aspect_ratio_ok"])
        self.assertEqual(values["frame_orientation"], "portrait")
        self.assertIsNone(warning)
        self.assertAlmostEqual(values["aspect_ratio"], 0.5625, places=4)

    def test_wrong_short_aspect_is_warning_not_critical(self):
        values, warning = bot._frame_shape_diagnostics(1920, 1080, "short")
        self.assertFalse(values["aspect_ratio_ok"])
        self.assertIn("expected portrait 9:16", warning)

    def test_long_aspect_check_accepts_sixteen_nine(self):
        values, warning = bot._frame_shape_diagnostics(1920, 1080, "long")
        self.assertTrue(values["aspect_ratio_ok"])
        self.assertEqual(values["frame_orientation"], "landscape")
        self.assertIsNone(warning)

    def test_caption_warning_requires_enough_samples_and_enabled_captions(self):
        visual = {"available": True, "embedded_subtitles": {"sampled_frames": 20, "likely_present": False}}
        self.assertIsNotNone(bot._caption_visibility_warning(visual, True, 8))
        self.assertIsNone(bot._caption_visibility_warning(visual, False, 8))
        self.assertIsNone(bot._caption_visibility_warning({"available": True, "embedded_subtitles": {"sampled_frames": 4}}, True, 8))

    def test_editing_qa_reports_effect_rate_face_overlap_and_sfx_balance(self):
        with tempfile.TemporaryDirectory() as td:
            media = Path(td) / "sample.mp4"
            media.write_bytes(b"synthetic fixture placeholder")
            manifest = {
                "edit_overlays": {"events": [{"label": "sample pull-up", "type": "graphic", "start": 1.0, "end": 3.0,
                    "placement": "left", "placement_name": "left", "placement_rect": [30, 30, 100, 100],
                    "frame_width": 640, "frame_height": 360, "slide_in_seconds": .2, "slide_out_seconds": .22}]},
                "shorts_sfx": {"status": "pass", "applied": 1, "loudness_balance": {
                    "available": True, "program_audio_lufs": -16.0,
                    "sfx_reference_lufs_after_gain": -22.0, "sfx_minus_program_lufs": -6.0,
                    "method": "synthetic test"}}
            }
            sampled = {"available": True, "width": 640, "height": 360,
                       "samples": [[], [(42, 42, 45, 45)], []], "sample_times": [1.5, 2.0, 2.5]}
            with patch.object(bot.edit_compiler, "sample_face_boxes", return_value=sampled):
                metrics = bot._collect_editing_qa(media, 60.0, manifest)
            self.assertEqual(metrics["visual_effect_metrics"]["applied_visual_events"], 1)
            self.assertAlmostEqual(metrics["visual_effect_metrics"]["visual_events_per_minute"], 1.0)
            self.assertEqual(metrics["face_overlap_check"]["status"], "review")
            self.assertEqual(metrics["face_overlap_check"]["overlap_count"], 1)
            self.assertAlmostEqual(metrics["sfx_vs_speech_loudness"]["sfx_minus_program_lufs"], -6.0)

    def test_batch_kind_guess_handles_common_short_labels(self):
        self.assertEqual(qa_batch.guess_kind(Path("20261012_story_short.mp4")), "short")
        self.assertEqual(qa_batch.guess_kind(Path("20261012_teaser.mp4")), "short")
        self.assertEqual(qa_batch.guess_kind(Path("20261012_story.mp4")), "long")

    def test_batch_audit_writes_a_summary_and_never_uploads(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            media = root / "20261012_story_short.mp4"
            media.write_bytes(b"fixture")
            fake = {"status": "pass_with_warnings", "technical_score": 92, "seconds": 15,
                    "width": 1080, "height": 1920, "aspect_ratio": 0.5625,
                    "aspect_ratio_ok": True, "silent_pct": 0.0, "lufs": -14.0,
                    "critical_failures": [], "flags": ["visual review recommended"]}
            with patch.object(qa_batch.bot, "qa_report", return_value=fake) as mocked:
                summary = qa_batch.audit(root, latest=0)
            mocked.assert_called_once()
            self.assertFalse(summary["upload_attempted"])
            self.assertEqual(summary["files_checked"], 1)
            report_path = root / "qa_batch_summary.json"
            self.assertTrue(report_path.exists())
            self.assertEqual(summary["results"][0]["kind"], "short")


if __name__ == "__main__":
    unittest.main(verbosity=2)
