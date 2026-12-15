"""Credential-free tests for stock discovery, source validation and optional SR integration."""
from __future__ import annotations
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import media_ingestion
import stock_media
import super_resolution
import thumbnail_engine


class StockMediaTests(unittest.TestCase):
    def test_pixabay_video_response_normalizes_metadata_without_api_key(self):
        hit = {"id": 123, "tags": "podcast studio interview", "user": "test_creator",
               "pageURL": "https://pixabay.com/videos/id-123/", "duration": 10,
               "videos": {"large": {"url": "https://cdn.pixabay.com/video/test.mp4", "width": 1920, "height": 1080},
                          "medium": {"url": "https://cdn.pixabay.com/video/test_m.mp4", "width": 1280, "height": 720}}}
        item = stock_media._normalise_pixabay(hit, "video", "podcast studio")
        self.assertEqual(item["provider"], "pixabay")
        self.assertEqual(item["media_type"], "video")
        self.assertEqual(item["width"], 1920)
        self.assertNotIn("api_key", item)
        self.assertNotIn("download_location", item)

    def test_pixabay_search_uses_env_key_but_never_returns_it(self):
        response = {"hits": [{"id": 123, "tags": "studio", "user": "A", "pageURL": "https://pixabay.com/videos/id-123/",
                              "duration": 9, "videos": {"medium": {"url": "https://cdn.pixabay.com/video/a.mp4", "width": 1280, "height": 720}}}]}
        with mock.patch.dict(os.environ, {"PIXABAY_API_KEY": "fake-test-secret"}, clear=True), \
             mock.patch.object(stock_media, "_http_json", return_value=response) as req:
            results = stock_media._pixabay_search("podcast studio", "video", 3)
        self.assertEqual(len(results), 1)
        self.assertNotIn("fake-test-secret", json.dumps(results))
        self.assertIn("fake-test-secret", req.call_args.args[0])

    def test_search_without_keys_makes_no_network_calls(self):
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(stock_media, "_http_json") as req:
            self.assertEqual(stock_media.search_assets("podcast", media_type="video"), [])
            req.assert_not_called()

    def test_download_rejects_non_provider_domain(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(stock_media.StockMediaError):
                stock_media._download("https://example.com/file.mp4", Path(td) / "x.mp4", provider="pixabay")

    def test_download_rejects_non_https(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(stock_media.StockMediaError):
                stock_media._download("http://cdn.pixabay.com/file.mp4", Path(td) / "x.mp4", provider="pixabay")

    def test_best_for_text_prefers_relevant_and_does_not_reuse_used_asset(self):
        assets = [
            {"asset_id": "a", "tags": "ocean ship water", "query": "ocean", "width": 1920},
            {"asset_id": "b", "tags": "podcast microphone studio interview", "query": "podcast studio", "width": 1280},
        ]
        best = stock_media.best_for_text(assets, "podcast microphone guest studio", set())
        self.assertEqual(best["asset_id"], "b")
        self.assertIsNone(stock_media.best_for_text(assets[:1], "celebrity podcast interview", set()))

    def test_provider_status_does_not_reveal_keys(self):
        with mock.patch.dict(os.environ, {"PIXABAY_API_KEY": "secret", "PEXELS_API_KEY": "", "UNSPLASH_ACCESS_KEY": ""}, clear=True):
            self.assertEqual(stock_media.configured_providers(), {"pixabay": True, "pexels": False, "unsplash": False})


class IngestionTests(unittest.TestCase):
    def test_social_url_metadata_requires_https(self):
        with self.assertRaises(ValueError):
            media_ingestion.extract_url_metadata("http://example.com/video")

    def test_download_requires_rights_confirmation_before_yt_dlp_call(self):
        with mock.patch.object(media_ingestion, "extract_url_metadata") as meta:
            with self.assertRaises(PermissionError):
                media_ingestion.download_permitted_url("https://example.com/video", "/tmp/x", rights_confirmed=False)
            meta.assert_not_called()

    def test_validate_media_rejects_corrupt_video(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "corrupt.mp4"
            path.write_bytes(b"not a valid mp4 file" * 500)
            ok, report = media_ingestion.validate_media(path, full_decode=True)
            self.assertFalse(ok)
            self.assertTrue(report["errors"])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg/ffprobe not installed")
    def test_validate_media_rejects_low_frame_rate(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "lowfps.mp4"
            proc = subprocess.run([shutil.which("ffmpeg"), "-y", "-v", "error", "-f", "lavfi", "-i",
                                   "color=c=black:s=640x360:r=10", "-t", "1", "-an", "-c:v", "libx264",
                                   "-pix_fmt", "yuv420p", str(path)], capture_output=True, text=True, timeout=30)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            ok, report = media_ingestion.validate_media(path, min_width=320, min_height=180, min_fps=23, full_decode=True)
            self.assertFalse(ok)
            self.assertTrue(any("frame rate too low" in e for e in report["errors"]))

    def test_upscaler_detection_is_optional_and_does_not_crash(self):
        self.assertIsNone(super_resolution.resolve_upscaler("definitely-not-an-upscaler-xyz.exe"))

    def test_upscale_image_fails_with_clear_message_if_executable_missing(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "input.png"
            source.write_bytes(b"fake image" * 200)
            with self.assertRaisesRegex(RuntimeError, "Real-ESRGAN NCNN/Vulkan was not found"):
                super_resolution.upscale_image(source, Path(td) / "out.png", executable="definitely-not-an-upscaler-xyz.exe")


class ThumbnailEngineTests(unittest.TestCase):
    def test_headline_is_limited_to_four_words(self):
        text = thumbnail_engine.clean_headline("The Absolutely Incredible Sandpaper Scandal Returns Tonight")
        self.assertLessEqual(len(text.split()), 4)
        self.assertIn("SANDPAPER", text)

    def test_thumbnail_composes_split_layout_at_youtube_dimensions(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            a, b, out = root / "a.png", root / "b.png", root / "thumbnail.jpg"
            Image.new("RGB", (640, 360), (40, 80, 120)).save(a)
            Image.new("RGB", (640, 360), (120, 60, 40)).save(b)
            report = thumbnail_engine.compose_thumbnail(a, out, "SANDPAPER SCANDAL RETURNS", b)
            with Image.open(out) as im:
                self.assertEqual(im.size, (1280, 720))
            self.assertEqual(report["layout"], "split")
            self.assertLessEqual(report["word_count"], 4)
            self.assertGreater(report["file_bytes"], 1000)


if __name__ == "__main__":
    unittest.main(verbosity=2)
