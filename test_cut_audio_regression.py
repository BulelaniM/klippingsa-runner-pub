"""Regression: smooth source clips must retain audible source audio after accurate seeking."""
from __future__ import annotations
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import bot

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")


@unittest.skipUnless(FFMPEG and FFPROBE, "ffmpeg/ffprobe not available")
class CutAudioRegressionTests(unittest.TestCase):
    def test_quality_gate_rejects_an_output_that_is_mostly_silent(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            silent = root / "mostly_silent.mp4"
            made = subprocess.run(
                [FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
                 "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=4",
                 "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=4",
                 "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                 "-c:a", "aac", "-shortest", str(silent)],
                capture_output=True, text=True, timeout=45)
            self.assertEqual(made.returncode, 0, made.stderr)

            old_root, old_logs = bot.ROOT, bot.LOGS
            old_cfg = dict(bot.CFG)
            try:
                bot.ROOT = root
                bot.LOGS = root / "logs"
                bot.LOGS.mkdir()
                bot.CFG.update({"visual_analysis": False, "qa_critical_silent_pct_threshold": 85.0})
                report = bot.qa_report(silent, "long", full_decode=False, render_verified=True)
                self.assertGreaterEqual(report["silent_pct"], 85.0)
                self.assertTrue(any("audio is near-silent" in x for x in report["critical_failures"]),
                                report["critical_failures"])
                self.assertEqual(report["status"], "critical_failure")
            finally:
                bot.ROOT, bot.LOGS = old_root, old_logs
                bot.CFG.clear()
                bot.CFG.update(old_cfg)

    def test_smooth_clip_seek_preserves_source_audio(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / "source_with_tone.mp4"
            made = subprocess.run(
                [FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
                 "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=12",
                 "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=12",
                 "-c:v", "libx264", "-preset", "ultrafast", "-crf", "27",
                 "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(source)],
                capture_output=True, text=True, timeout=45)
            self.assertEqual(made.returncode, 0, made.stderr)

            old = {"ROOT": bot.ROOT, "RUN": bot.RUN, "download": bot.download, "captions": bot.captions}
            old_cfg = dict(bot.CFG)
            try:
                bot.ROOT = root
                bot.RUN = root / "run"
                bot.RUN.mkdir()
                bot.download = lambda _vid: source
                bot.captions = lambda _vid: []
                bot.CFG.update({
                    "natural_editing_enabled": True,
                    "smooth_rendering_enabled": True,
                    "burn_captions": False,
                    "audio_aware_clip_ends": False,
                    "clip_preroll_seconds": 0.0,
                    "clip_postroll_seconds": 1.6,
                    "avoid_duplicate_source_captions": False,
                    "face_aware_punch_ins": False,
                    "smooth_punch_ins": False,
                    "reaction_overlays": False,
                    "subscribe_overlay_enabled": False,
                })
                output = root / "cut.mp4"
                duration = bot.cut("fixture", 5.0, 8.0, "long", output, "audio_regression")
                self.assertGreater(duration, 2.0)
                self.assertTrue(output.is_file())

                measured = subprocess.run(
                    [FFMPEG, "-hide_banner", "-ss", "0.5", "-t", "1.0", "-i", str(output),
                     "-vn", "-af", "volumedetect", "-f", "null", "-"],
                    capture_output=True, text=True, timeout=45)
                self.assertEqual(measured.returncode, 0, measured.stderr)
                match = re.search(r"mean_volume:\s*(-?\d+(?:\.\d+)?)\s*dB", measured.stderr)
                self.assertIsNotNone(match, "FFmpeg did not report measured audio volume")
                mean_db = float(match.group(1))
                self.assertGreater(mean_db, -40.0,
                                   f"rendered clip is effectively silent (mean audio volume {mean_db:.1f} dB)")
            finally:
                bot.ROOT, bot.RUN, bot.download, bot.captions = old["ROOT"], old["RUN"], old["download"], old["captions"]
                bot.CFG.clear()
                bot.CFG.update(old_cfg)


if __name__ == "__main__":
    unittest.main(verbosity=2)
