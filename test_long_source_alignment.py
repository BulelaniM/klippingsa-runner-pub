"""Regression tests for bounded ASR on long podcasts with source-relative timestamps."""
from __future__ import annotations
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import bot


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg/ffprobe unavailable")
class LongSourceAlignmentTests(unittest.TestCase):
    def test_long_source_uses_cached_local_region_and_offsets_words_back_to_source_time(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / "long_source.mp4"
            proc = subprocess.run([
                shutil.which("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "color=c=black:s=160x90:r=10:d=90",
                "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=90",
                "-t", "90", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-shortest", str(source)
            ], capture_output=True, timeout=30)
            self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace")[-500:])

            original_cache = bot._NATURAL_SOURCE_CACHE.copy()
            bot._NATURAL_SOURCE_CACHE.clear()
            captions = [[7.5, 8.6, "A complete sentence."], [10.0, 11.0, "Another statement."]]
            mocked_alignment = {"words": [{"start": 5.0, "end": 5.3, "text": "hello", "estimated": False}],
                                "quality": "word_aligned", "note": "fixture alignment"}
            with mock.patch.object(bot, "CACHE", root / "cache"), \
                 mock.patch.object(bot, "download", return_value=source), \
                 mock.patch.object(bot, "captions", return_value=captions), \
                 mock.patch.dict(bot.CFG, {"word_timestamp_max_minutes": 0.1,
                                           "word_timestamp_model": "fixture", "whisper_language": "en",
                                           "cut_sentence_expand_seconds": 5.0,
                                           "cut_silence_snap_enabled": False, "join_scoring_enabled": False}), \
                 mock.patch.object(bot.cut_scorer, "get_word_timestamps", return_value=mocked_alignment) as get_words:
                first = bot._natural_source_data("long-source", start_seconds=8.0, end_seconds=12.0)
                self.assertEqual(first["alignment_scope"], "regional")
                # 6 s contextual padding means region begins at 2 s; local 5 s is source 7 s.
                self.assertAlmostEqual(first["words"][0]["start"], 7.0, places=2)
                self.assertAlmostEqual(first["words"][0]["end"], 7.3, places=2)
                self.assertEqual(first["words"][0]["timebase"], "source")
                self.assertEqual(first["timing_diagnostics"]["shifted_words"], 1)
                self.assertTrue((root / "cache" / "word_regions").exists())
                second = bot._natural_source_data("long-source", start_seconds=8.0, end_seconds=12.0)
                self.assertEqual(len(second["words"]), 1)
                self.assertEqual(get_words.call_count, 1)
                kwargs = get_words.call_args.kwargs
                self.assertEqual(kwargs["fallback_lines"][0][0], 5.5)
            bot._NATURAL_SOURCE_CACHE.clear()
            bot._NATURAL_SOURCE_CACHE.update(original_cache)


if __name__ == "__main__":
    unittest.main(verbosity=2)
