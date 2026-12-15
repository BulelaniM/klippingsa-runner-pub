"""Focused regression tests for optional ducked background music."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path

import bot


class BackgroundMusicMixTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ffmpeg = bot.exe("ffmpeg")
        if not shutil.which(cls.ffmpeg) and not Path(cls.ffmpeg).exists():
            raise unittest.SkipTest("FFmpeg unavailable")

    def setUp(self):
        self._old_cfg = dict(bot.CFG)
        self.temp = tempfile.TemporaryDirectory(prefix="editorialpro-music-test-")
        self.root = Path(self.temp.name)
        self.media = self.root / "source.mp4"
        self.music_dir = self.root / "music"
        self.music_dir.mkdir()

    def tearDown(self):
        bot.CFG.clear()
        bot.CFG.update(self._old_cfg)
        self.temp.cleanup()

    def _ff(self, args):
        proc = subprocess.run([self.ffmpeg, "-hide_banner", "-loglevel", "error", *map(str, args)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stderr[-1000:])
        return proc

    def _make_source(self):
        # Six seconds of video: audible voice tone for 2s, followed by 4s of silence.
        self._ff([
            "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=6",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2",
            "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000:duration=4",
            "-filter_complex", "[1:a][2:a]concat=n=2:v=0:a=1[a]",
            "-map", "0:v:0", "-map", "[a]", "-t", "6",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", self.media,
        ])
        self.assertGreater(self.media.stat().st_size, 100_000)

    def _make_music(self):
        # A local generated tone is a test fixture, not a bundled music asset.
        music = self.music_dir / "test_bed.wav"
        self._ff(["-y", "-f", "lavfi", "-i", "sine=frequency=250:sample_rate=48000:duration=10",
                  "-c:a", "pcm_s16le", music])
        return music

    def test_disabled_does_not_modify_media(self):
        self._make_source()
        before = self.media.read_bytes()
        bot.CFG["background_music_enabled"] = False
        result = bot.mix_background_music(self.media, "long", "music_disabled_test")
        self.assertEqual(result["status"], "disabled")
        self.assertEqual(self.media.read_bytes(), before)

    def test_short_output_is_unchanged_by_default_even_when_music_is_enabled(self):
        self._make_source()
        self._make_music()
        before = self.media.read_bytes()
        bot.CFG.update({"background_music_enabled": True,
                        "background_music_long_only": True,
                        "background_music_dir": str(self.music_dir)})
        result = bot.mix_background_music(self.media, "short", "music_short_policy_test")
        self.assertEqual(result["status"], "skipped_short_by_policy")
        self.assertEqual(self.media.read_bytes(), before)

    def test_enabled_without_track_uses_generated_rights_clean_bed(self):
        self._make_source()
        before = self.media.read_bytes()
        bot.CFG.update({"background_music_enabled": True,
                        "background_music_dir": str(self.music_dir)})
        result = bot.mix_background_music(self.media, "long", "music_no_track_test")
        self.assertEqual(result["status"], "pass", result)
        self.assertTrue(result["generated_original"])
        self.assertEqual(result["target_bed_lufs"], -28)
        self.assertNotEqual(self.media.read_bytes(), before)

    def test_real_ffmpeg_mix_preserves_audio_video_duration_and_adds_music_in_silent_gap(self):
        self._make_source()
        music = self._make_music()
        bot.CFG.update({
            "background_music_enabled": True,
            "background_music_dir": str(self.music_dir),
            "background_music_volume_db": -18.0,
            "background_music_duck_threshold": 0.025,
            "background_music_duck_ratio": 8.0,
            "background_music_attack_ms": 20,
            "background_music_release_ms": 450,
            "background_music_fade_seconds": 1.0,
        })
        result = bot.mix_background_music(self.media, "long", "music_real_mix_test")
        self.assertEqual(result["status"], "pass", result)
        info = bot.probe_media(self.media)
        streams = info.get("streams", [])
        self.assertTrue(any(s.get("codec_type") == "video" for s in streams))
        self.assertTrue(any(s.get("codec_type") == "audio" for s in streams))
        self.assertAlmostEqual(float(info["format"]["duration"]), 6.0, delta=0.15)
        self.assertEqual(result["track"], music.name)

        # The final four seconds of the source were silent; with a music bed, that interval is audible.
        measured = subprocess.run(
            [self.ffmpeg, "-hide_banner", "-nostats", "-loglevel", "info", "-ss", "3", "-t", "1",
             "-i", str(self.media), "-af", "astats=metadata=1:reset=0", "-f", "null", "-"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(measured.returncode, 0, measured.stderr[-1000:])
        text = measured.stderr
        import re
        rms = re.findall(r"RMS level dB:\s*(-?[0-9.]+)", text)
        self.assertTrue(rms, text[-1000:])
        self.assertGreater(float(rms[-1]), -60.0, f"music gap appears silent: RMS={rms[-1]} dB")

    def test_music_settings_and_assets_invalidate_render_signature(self):
        self._make_music()
        bot.CFG.update({"background_music_enabled": False,
                        "background_music_dir": str(self.music_dir)})
        old = bot.render_plan_signature([], "long")
        bot.CFG["background_music_enabled"] = True
        new = bot.render_plan_signature([], "long")
        self.assertNotEqual(old, new)
        (self.music_dir / "extra.wav").write_bytes(b"placeholder")
        newer = bot.render_plan_signature([], "long")
        self.assertNotEqual(new, newer)


if __name__ == "__main__":
    unittest.main(verbosity=2)
