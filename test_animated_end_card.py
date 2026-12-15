"""Offline tests for the animated KlippingSA end-card renderer.

Run: python -m unittest -v test_animated_end_card
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

import bot
import style_profile


class AnimatedEndCardTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg/ffprobe required")
    def test_end_card_renders_video_audio_and_changes_over_time(self):
        with tempfile.TemporaryDirectory() as td:
            output = Path(td) / "end_card.mp4"
            result = style_profile.make_end_card(
                output, text="THANKS FOR WATCHING", width=640, height=360,
                seconds=4.0, ffmpeg=shutil.which("ffmpeg") or "ffmpeg", crf=20,
            )
            self.assertEqual(result["template"], "klippingsa_animated_end_card")
            self.assertTrue(output.is_file())
            self.assertGreater(output.stat().st_size, 10_000)

            probe = subprocess.run([
                shutil.which("ffprobe") or "ffprobe", "-v", "error",
                "-show_entries", "format=duration:stream=codec_type,width,height,channels",
                "-of", "json", str(output),
            ], capture_output=True, text=True, timeout=30)
            self.assertEqual(probe.returncode, 0, probe.stderr)
            metadata = json.loads(probe.stdout)
            kinds = {s.get("codec_type") for s in metadata.get("streams", [])}
            self.assertIn("video", kinds)
            self.assertIn("audio", kinds)
            self.assertAlmostEqual(float(metadata["format"]["duration"]), 4.0, delta=0.15)

            hashes = []
            for index, seconds in enumerate((0.1, 0.8, 1.8, 3.2)):
                frame = Path(td) / f"frame_{index}.png"
                grab = subprocess.run([
                    shutil.which("ffmpeg") or "ffmpeg", "-y", "-v", "error",
                    "-ss", str(seconds), "-i", str(output), "-frames:v", "1", str(frame),
                ], capture_output=True, text=True, timeout=30)
                self.assertEqual(grab.returncode, 0, grab.stderr)
                hashes.append(hashlib.sha256(frame.read_bytes()).hexdigest())
            self.assertGreater(len(set(hashes)), 1, "end card should visibly animate across frames")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg/ffprobe required")
    def test_static_fallback_renders_if_animated_filter_fails(self):
        with tempfile.TemporaryDirectory() as td:
            output = Path(td) / "end_card_fallback.mp4"
            with patch.object(style_profile, "_render_animated_end_card", side_effect=RuntimeError("simulated Windows filter failure")):
                result = style_profile.make_end_card(
                    output, text="THANKS FOR WATCHING", width=640, height=360,
                    seconds=4.0, ffmpeg=shutil.which("ffmpeg") or "ffmpeg", crf=20,
                )
            self.assertEqual(result["template"], "klippingsa_end_card_static_fallback")
            self.assertIn("simulated Windows filter failure", result["animation_error"])
            self.assertTrue(output.is_file())
            self.assertGreater(output.stat().st_size, 10_000)

    def test_windows_filter_path_escape(self):
        escaped = style_profile._escape_filter_path(r"C:\Users\Bulel\O'Brien\card.txt")
        self.assertEqual(escaped, r"C\:/Users/Bulel/O\'Brien/card.txt")

    def test_end_card_is_added_to_long_form_only(self):
        old_enabled = bot.CFG.get("end_card_enabled", False)
        old_subscribe = bot.CFG.get("subscribe_overlay_enabled", False)
        try:
            bot.CFG["end_card_enabled"] = True
            bot.CFG["subscribe_overlay_enabled"] = False
            long_items = bot.prepare_long_form_templates([], "long", "test")
            short_items = bot.prepare_long_form_templates([], "short", "test")
            self.assertEqual(sum(x.get("template") == "end_card" for x in long_items), 1)
            self.assertFalse(any(x.get("template") == "end_card" for x in short_items))
        finally:
            bot.CFG["end_card_enabled"] = old_enabled
            bot.CFG["subscribe_overlay_enabled"] = old_subscribe

    def test_subscribe_pill_has_slide_and_pulse_animation(self):
        source = Path(bot.__file__).read_text(encoding="utf-8")
        self.assertIn("Animate the subscribe pill: slide in from the right", source)
        self.assertIn("alpha='0.82+0.18*sin(2*PI*(t-", source)
        self.assertIn("1-min(1\\,max(0\\,(t-", source)

    def test_pipeline_version_invalidates_pre_animation_render_cache(self):
        # Cache versions may advance after the animation release. The contract
        # is that pre-animation (<7.5) cached renders cannot be reused.
        version = tuple(int(part) for part in bot.PIPELINE_VERSION.split("."))
        self.assertGreaterEqual(version, (7, 5, 0))


if __name__ == "__main__":
    unittest.main(verbosity=2)
