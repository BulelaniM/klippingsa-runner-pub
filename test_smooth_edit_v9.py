"""Local FFmpeg tests for the optional smooth renderer and fixed style profile."""
from __future__ import annotations
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import smooth_renderer
import style_profile
import bot

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")


@unittest.skipUnless(FFMPEG and FFPROBE, "ffmpeg/ffprobe not available")
class SmoothRendererTests(unittest.TestCase):
    def _make(self, root: Path, name: str, freq: int, duration: float = 1.6):
        out = root / name
        cmd = [FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
               "-f", "lavfi", "-i", f"testsrc2=size=320x180:rate=30:duration={duration}",
               "-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=44100:duration={duration}",
               "-c:v", "libx264", "-preset", "ultrafast", "-crf", "27",
               "-c:a", "aac", "-shortest", str(out)]
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=45)
        if r.returncode:
            self.skipTest(f"cannot create FFmpeg fixture: {r.stderr[-300:]}")
        return out

    def test_smooth_concat_reencodes_hard_video_cuts_with_audio_crossfade(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            a = self._make(root, "a.mp4", 440)
            b = self._make(root, "b.mp4", 660)
            out = root / "merged.mp4"
            info = smooth_renderer.concat_with_audio_crossfades([a, b], out, ffmpeg=FFMPEG,
                ffprobe=FFPROBE, crf=22, preset="ultrafast", threads=1,
                crossfade_seconds=0.05, edge_fade_seconds=0.05)
            self.assertTrue(out.is_file())
            self.assertEqual(info["video_transition"], "hard_cut")
            self.assertAlmostEqual(info["crossfade_seconds"], 0.05, places=3)
            self.assertLess(abs(smooth_renderer.media_duration(out, FFPROBE) - 3.15), 0.2)
            p = subprocess.run([FFMPEG, "-hide_banner", "-v", "error", "-xerror", "-i", str(out), "-f", "null", "-"],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=45)
            self.assertEqual(p.returncode, 0, p.stderr)


    def test_subscribe_overlay_renders_with_valid_filtergraph(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = self._make(root, "source.mp4", 440, duration=5.0)
            old = {"ROOT": bot.ROOT, "RUN": bot.RUN, "download": bot.download, "captions": bot.captions}
            keys = ("audio_aware_clip_ends", "burn_captions", "avoid_duplicate_source_captions",
                    "face_aware_punch_ins", "smooth_punch_ins", "reaction_overlays", "subscribe_overlay_seconds",
                    "matte_background_color")
            settings = {k: bot.CFG.get(k) for k in keys}
            try:
                bot.ROOT = root
                bot.RUN = root / "run"; bot.RUN.mkdir()
                bot.download = lambda vid: source
                bot.captions = lambda vid: []
                bot.CFG.update({"audio_aware_clip_ends": False, "burn_captions": False,
                    "avoid_duplicate_source_captions": False, "face_aware_punch_ins": False,
                    "smooth_punch_ins": False, "reaction_overlays": False, "subscribe_overlay_seconds": 1.2,
                    "matte_background_color": "0x111318"})
                output = root / "subscribe.mp4"
                duration = bot.cut("fixture", 0.0, 3.0, "long", output, "sub_test",
                                   subscribe_overlay=True)
                self.assertGreater(duration, 2.0)
                self.assertTrue(output.is_file())
                decode = subprocess.run([FFMPEG, "-hide_banner", "-v", "error", "-xerror", "-i",
                                         str(output), "-f", "null", "-"], capture_output=True, text=True, timeout=45)
                self.assertEqual(decode.returncode, 0, decode.stderr)
            finally:
                bot.ROOT, bot.RUN, bot.download, bot.captions = old["ROOT"], old["RUN"], old["download"], old["captions"]
                for key, value in settings.items():
                    if value is None: bot.CFG.pop(key, None)
                    else: bot.CFG[key] = value

    def test_j_cut_leads_incoming_audio_without_corrupting_video(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            a = self._make(root, "jcut_a.mp4", 440, duration=2.2)
            b = self._make(root, "jcut_b.mp4", 700, duration=2.2)
            out = root / "jcut_merged.mp4"
            info = smooth_renderer.concat_with_audio_crossfades([a, b], out, ffmpeg=FFMPEG,
                ffprobe=FFPROBE, crf=23, preset="ultrafast", threads=1,
                edge_fade_seconds=0.04,
                join_specs=[{"mode": "j_cut", "lead_seconds": 0.28, "crossfade_seconds": 0.28}])
            self.assertEqual(info["j_cut_count"], 1)
            self.assertAlmostEqual(info["j_cut_lead_seconds"][0], 0.28, places=2)
            self.assertAlmostEqual(info["duration_seconds"], 4.12, delta=0.2)
            decoded = subprocess.run([FFMPEG, "-hide_banner", "-v", "error", "-xerror", "-i", str(out),
                                      "-f", "null", "-"], capture_output=True, text=True, timeout=45)
            self.assertEqual(decoded.returncode, 0, decoded.stderr)

    def test_end_card_template_is_renderable(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "end.mp4"
            info = style_profile.make_end_card(out, text="THANKS FOR WATCHING", width=640, height=360,
                seconds=1.5, ffmpeg=FFMPEG, crf=23)
            self.assertTrue(out.is_file())
            self.assertAlmostEqual(info["duration_seconds"], 1.5, places=2)
            self.assertGreater(smooth_renderer.media_duration(out, FFPROBE), 1.4)


    def test_adaptive_transition_concat_adds_chapter_breath_but_keeps_hard_cuts(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            a = self._make(root, "a.mp4", 440)
            b = self._make(root, "b.mp4", 660)
            c = self._make(root, "c.mp4", 550)
            out = root / "adaptive.mp4"
            specs = [
                {"mode": "chapter_breath", "pause_seconds": 0.16, "reason": "explicit chapter boundary"},
                {"mode": "crossfade", "crossfade_seconds": 0.05, "reason": "source change"},
            ]
            info = smooth_renderer.concat_with_audio_crossfades([a, b, c], out, ffmpeg=FFMPEG,
                ffprobe=FFPROBE, crf=22, preset="ultrafast", threads=1,
                crossfade_seconds=0.05, edge_fade_seconds=0.05, join_specs=specs)
            self.assertTrue(out.is_file())
            self.assertEqual(info["chapter_breath_count"], 1)
            self.assertAlmostEqual(info["added_pause_seconds"], 0.16, places=2)
            self.assertAlmostEqual(info["duration_seconds"], 4.91, delta=0.2)
            decoded = subprocess.run([FFMPEG, "-hide_banner", "-v", "error", "-xerror", "-i", str(out), "-f", "null", "-"],
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=45)
            self.assertEqual(decoded.returncode, 0, decoded.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
