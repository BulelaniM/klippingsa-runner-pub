"""Local, credential-free regression tests for bot.py (current entry point).

Run: python -m unittest -v test_bot_editorial_pro.py
The media integration test is skipped if ffmpeg/ffprobe are unavailable.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import subprocess
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import bot as bot
import editorial_vision
import editorial_formats


class FakeRequest:
    def __init__(self, fn):
        self.fn = fn

    def execute(self):
        return self.fn()


class FakeVideos:
    def __init__(self, privacy="private"):
        self.privacy = privacy

    def list(self, **kwargs):
        return FakeRequest(lambda: {"items": [{"status": {"privacyStatus": self.privacy}}]})

    def update(self, **kwargs):
        def update():
            self.privacy = kwargs["body"]["status"]["privacyStatus"]
            return {"id": kwargs["body"]["id"]}
        return FakeRequest(update)


class FakeYouTube:
    def __init__(self, privacy="private"):
        self._videos = FakeVideos(privacy)

    def videos(self):
        return self._videos


class EditorialProTests(unittest.TestCase):
    def setUp(self):
        # The dedicated visual-analyzer test covers vision; keep the other media QA tests fast and focused.
        self._visual_analysis_before = bot.CFG.get("visual_analysis", True)
        bot.CFG["visual_analysis"] = False

    def tearDown(self):
        bot.CFG["visual_analysis"] = self._visual_analysis_before

    def test_upload_policy_is_private_only(self):
        self.assertEqual(bot.CFG["privacy"], "private")

    def test_tts_order_is_edge_first_and_kokoro_is_shorts_only(self):
        original = bot.CFG.get("tts_order")
        try:
            # Even a legacy order with Azure ahead of Edge must follow the profile policy.
            bot.CFG["tts_order"] = ["azure", "edge", "piper", "kokoro", "sapi"]
            self.assertEqual(bot._tts_engines_for_profile("long"), ["edge", "azure", "piper", "sapi"])
            self.assertEqual(bot._tts_engines_for_profile("short"), ["edge", "kokoro", "azure", "piper", "sapi"])

            # A customized fallback order is preserved after the forced profile priorities.
            bot.CFG["tts_order"] = ["piper", "azure", "edge", "unknown"]
            self.assertEqual(bot._tts_engines_for_profile("long"), ["edge", "piper", "azure"])
            self.assertEqual(bot._tts_engines_for_profile("short"), ["edge", "kokoro", "piper", "azure"])
        finally:
            if original is None:
                bot.CFG.pop("tts_order", None)
            else:
                bot.CFG["tts_order"] = original

    def test_narration_call_sites_pass_the_output_profile(self):
        source = Path(bot.__file__).read_text(encoding="utf-8")
        self.assertIn("audio = speak(text, audio_base, voice_name, profile=kind)", source)
        self.assertIn('audio = speak(narration, audio_base / f"{idx}_narration", CFG.get("voice"), profile=kind)', source)

    def test_tts_runtime_routes_kokoro_only_for_short_outputs(self):
        old_order = bot.CFG.get("tts_order")
        old_key = bot.CFG.get("azure_speech_key")

        def write_fake_audio(text, path, *args, **kwargs):
            Path(path).write_bytes(b"test-audio" * 300)
            return True

        async def edge_failure(*args, **kwargs):
            raise RuntimeError("mock Edge outage")

        try:
            bot.CFG["tts_order"] = ["azure", "edge", "piper", "kokoro", "sapi"]
            bot.CFG["azure_speech_key"] = "test-key"
            with tempfile.TemporaryDirectory() as tmp, \
                 unittest.mock.patch.object(bot, "tts_allowed", return_value=True), \
                 unittest.mock.patch.object(bot, "tts_mark_failed"), \
                 unittest.mock.patch.object(bot, "log"):
                # Short output: Edge fails, Kokoro is the immediate fallback before Azure.
                edge_short = unittest.mock.AsyncMock(side_effect=edge_failure)
                short_kokoro = unittest.mock.Mock(side_effect=write_fake_audio)
                short_azure = unittest.mock.Mock(side_effect=write_fake_audio)
                with unittest.mock.patch.object(bot, "synthesize_voiceover", edge_short), \
                     unittest.mock.patch.object(bot, "tts_kokoro", short_kokoro), \
                     unittest.mock.patch.object(bot, "tts_azure", short_azure):
                    short_out = bot.speak("short narration", Path(tmp) / "short_voice", "en-ZA-LukeNeural", profile="short")
                self.assertIsNotNone(short_out)
                short_kokoro.assert_called_once()
                short_azure.assert_not_called()
                self.assertEqual(bot.LAST_TTS_SELECTION, {"engine": "kokoro", "profile": "short"})

                # Long output: even if Edge fails, the selector must skip Kokoro entirely.
                edge_long = unittest.mock.AsyncMock(side_effect=edge_failure)
                long_kokoro = unittest.mock.Mock(side_effect=write_fake_audio)
                long_azure = unittest.mock.Mock(side_effect=write_fake_audio)
                with unittest.mock.patch.object(bot, "synthesize_voiceover", edge_long), \
                     unittest.mock.patch.object(bot, "tts_kokoro", long_kokoro), \
                     unittest.mock.patch.object(bot, "tts_azure", long_azure):
                    long_out = bot.speak("long narration", Path(tmp) / "long_voice", "en-ZA-LukeNeural", profile="long")
                self.assertIsNotNone(long_out)
                long_kokoro.assert_not_called()
                long_azure.assert_called_once()
                self.assertEqual(bot.LAST_TTS_SELECTION, {"engine": "azure", "profile": "long"})
        finally:
            if old_order is None:
                bot.CFG.pop("tts_order", None)
            else:
                bot.CFG["tts_order"] = old_order
            if old_key is None:
                bot.CFG.pop("azure_speech_key", None)
            else:
                bot.CFG["azure_speech_key"] = old_key

    def test_public_config_is_overridden_to_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config.json").write_text(json.dumps({"privacy": "public"}), encoding="utf-8")
            env = os.environ.copy()
            env["SA_BOT_ROOT"] = str(root)
            env["PYTHONPATH"] = str(Path(bot.__file__).resolve().parent) + os.pathsep + env.get("PYTHONPATH", "")
            code = "import bot as b; print(b.CFG['privacy'] + '|' + b._CONFIG_PRIVACY_REQUESTED)"
            proc = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("private|public", proc.stdout)

    def test_warnings_do_not_block_private_upload(self):
        self.assertFalse(bot.qa_blocks_upload({"flags": ["loudness off"], "critical_failures": [], "full_decode_checked": True}))

    def test_critical_media_failure_blocks_upload(self):
        self.assertTrue(bot.qa_blocks_upload({"flags": [], "critical_failures": ["missing audio stream"]}))

    def test_missing_or_invalid_qa_blocks_upload(self):
        self.assertTrue(bot.qa_blocks_upload(None))
        self.assertTrue(bot.qa_blocks_upload({"flags": []}))

    def test_fast_qa_without_prior_decode_proof_blocks_upload(self):
        self.assertTrue(bot.qa_blocks_upload({"flags": [], "critical_failures": [],
                                               "full_decode_checked": False,
                                               "prior_render_full_decode_verified": False}))

    def test_fast_qa_with_render_decode_proof_allows_warning_only_upload(self):
        self.assertFalse(bot.qa_blocks_upload({"flags": ["pacing warning"], "critical_failures": [],
                                                "full_decode_checked": False,
                                                "prior_render_full_decode_verified": True}))

    def test_visibility_is_confirmed_if_private(self):
        result = bot.ensure_private_visibility(FakeYouTube("private"), "abc123")
        self.assertTrue(result["verified"])
        self.assertEqual(result["observed"], "private")

    def test_unexpected_public_visibility_is_corrected(self):
        yt = FakeYouTube("public")
        result = bot.ensure_private_visibility(yt, "abc123")
        self.assertTrue(result["verified"])
        self.assertEqual(yt._videos.privacy, "private")
        self.assertEqual(result["action"], "forced_private")

    def test_edit_decision_list_rejects_repeated_intervals(self):
        items = [
            {"k": "clip", "vid": "source1", "s": 1, "e": 6},
            {"k": "clip", "vid": "source1", "s": 1, "e": 6},
        ]
        with self.assertRaisesRegex(RuntimeError, "repeats the exact same"):
            bot.validate_edit_items(items, "long")

    def test_short_edit_rejects_more_than_60_seconds(self):
        items = [{"k": "clip", "vid": f"s{i}", "s": 0, "e": 20} for i in range(4)]
        with self.assertRaisesRegex(RuntimeError, "Shorts target must remain at or below 60s"):
            bot.validate_edit_items(items, "short")

    def test_select_long_does_not_keep_same_role_duplicate_from_another_source(self):
        old_target = bot.CFG["long_target_seconds"]
        bot.CFG["long_target_seconds"] = 120
        try:
            moments = [
                {"mid": "m1", "vid": "v1", "s": 0.0, "e": 8.0, "order": 1, "imp": 9,
                 "role": "response", "summary": "The artist denies the allegation during the radio interview.",
                 "text": "The artist denies the allegation during the radio interview."},
                {"mid": "m2", "vid": "v2", "s": 4.0, "e": 12.0, "order": 2, "imp": 7,
                 "role": "response", "summary": "The artist denies the allegation during the radio interview.",
                 "text": "The artist denies the allegation during the radio interview."},
                {"mid": "m3", "vid": "v3", "s": 14.0, "e": 24.0, "order": 3, "imp": 8,
                 "role": "evidence", "summary": "The published contract states a different payment date and amount.",
                 "text": "The published contract states a different payment date and amount."},
                {"mid": "m4", "vid": "v4", "s": 30.0, "e": 40.0, "order": 4, "imp": 8,
                 "role": "aftermath", "summary": "The event organiser later issued a written cancellation notice.",
                 "text": "The event organiser later issued a written cancellation notice."},
            ]
            selected = bot.select_long(moments)
            ids = {m["mid"] for m in selected}
            self.assertFalse({"m1", "m2"}.issubset(ids))
        finally:
            bot.CFG["long_target_seconds"] = old_target

    def test_select_long_respects_runtime_and_uses_varied_sources(self):
        old_target = bot.CFG["long_target_seconds"]
        bot.CFG["long_target_seconds"] = 120
        try:
            moments = []
            for i in range(12):
                moments.append({
                    "mid": f"m{i}", "vid": f"v{i % 4}", "s": float(i * 15), "e": float(i * 15 + 10),
                    "order": i, "imp": 5 + (i % 5), "role": ["setup", "response", "aftermath"][i % 3],
                    "summary": f"Distinct evidence point number {i}.",
                })
            selected = bot.select_long(moments)
            self.assertTrue(selected)
            self.assertLessEqual(sum((m["e"] - m["s"]) + 2.5 for m in selected) + 10, 120)
            self.assertGreaterEqual(len({m["vid"] for m in selected}), 2)
            self.assertEqual(selected, sorted(selected, key=lambda m: (m.get("order", 0), m["s"])))
        finally:
            bot.CFG["long_target_seconds"] = old_target

    def test_render_scheduler_runs_outputs_concurrently_and_returns_priority_order(self):
        import time
        import threading
        old_parallel = bot.CFG.get("parallel_rendering", True)
        old_workers = bot.CFG.get("max_parallel_renders", 2)
        active = {"n": 0, "max": 0}
        guard = threading.Lock()
        original_render = bot.render
        original_qa = bot.qa_report
        try:
            bot.CFG["parallel_rendering"] = True
            bot.CFG["max_parallel_renders"] = 3
            def fake_render(items, profile, key):
                with guard:
                    active["n"] += 1
                    active["max"] = max(active["max"], active["n"])
                time.sleep(0.08)
                with guard:
                    active["n"] -= 1
                return 12.0, []
            def fake_qa(path, kind, **kwargs):
                return {"file": Path(path).name, "kind": kind, "flags": [], "critical_failures": [],
                        "full_decode_checked": False, "prior_render_full_decode_verified": True,
                        "status": "pass", "technical_score": 100}
            bot.render = fake_render
            bot.qa_report = fake_qa
            specs = [{"id": key, "profile": "short", "items": [], "title": key} for key in ("story", "hot_01", "teaser")]
            result = bot.render_outputs_concurrently(specs, {"topic": "test", "script": {}}, "teststamp")
            self.assertGreaterEqual(active["max"], 2, "render jobs were not overlapped")
            self.assertEqual(list(result), ["story", "hot_01", "teaser"])
            self.assertTrue(all("qa" in v for v in result.values()))
        finally:
            bot.render = original_render
            bot.qa_report = original_qa
            bot.CFG["parallel_rendering"] = old_parallel
            bot.CFG["max_parallel_renders"] = old_workers

    def test_render_scheduler_can_fall_back_to_serial_mode(self):
        old_parallel = bot.CFG.get("parallel_rendering", True)
        old_workers = bot.CFG.get("max_parallel_renders", 2)
        original_render = bot.render
        original_qa = bot.qa_report
        calls = []
        try:
            bot.CFG["parallel_rendering"] = False
            bot.CFG["max_parallel_renders"] = 4
            bot.render = lambda items, profile, key: (8.0, calls.append(key) or [])
            bot.qa_report = lambda path, kind, **kwargs: {"file": Path(path).name, "kind": kind,
                "flags": [], "critical_failures": [], "full_decode_checked": False,
                "prior_render_full_decode_verified": True, "status": "pass", "technical_score": 100}
            specs = [{"id": key, "profile": "short", "items": [], "title": key} for key in ("a", "b")]
            result = bot.render_outputs_concurrently(specs, {"topic": "test", "script": {}}, "serial")
            self.assertEqual(calls, ["serial_a", "serial_b"])
            self.assertEqual(list(result), ["a", "b"])
        finally:
            bot.render = original_render
            bot.qa_report = original_qa
            bot.CFG["parallel_rendering"] = old_parallel
            bot.CFG["max_parallel_renders"] = old_workers

    def test_run_version_invalidation_only_removes_versioned_caches(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "pipeline_version.txt").write_text("2.0", encoding="utf-8")
            for name in ("plan.json", "long_render.json", "short_render.json", "sources.json", "moments.json"):
                (d / name).write_text("{}", encoding="utf-8")
            bot.prepare_run_version(d)
            self.assertFalse((d / "plan.json").exists())
            self.assertFalse((d / "long_render.json").exists())
            self.assertTrue((d / "sources.json").exists())
            self.assertTrue((d / "moments.json").exists())
            self.assertEqual((d / "pipeline_version.txt").read_text(encoding="utf-8"), bot.PIPELINE_VERSION)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg/ffprobe unavailable")
    def test_missing_audio_is_a_critical_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            clip = Path(tmp) / "video_only.mp4"
            cmd = [
                shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=8",
                "-an", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23", str(clip),
            ]
            built = subprocess.run(cmd, capture_output=True, text=True)
            if built.returncode != 0:
                self.skipTest(f"could not build ffmpeg fixture: {built.stderr[-300:]}")
            result = bot.qa_report(clip, "short", expected_seconds=8)
            self.assertIn("missing audio stream", result["critical_failures"])
            self.assertEqual(result["status"], "critical_failure")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg/ffprobe unavailable")
    def test_render_and_cache_reuse_with_local_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cache, out, run_dir = base / "cache", base / "out", base / "run"
            cache.mkdir(); out.mkdir(); run_dir.mkdir()
            fixture = base / "fixture.mp4"
            cmd = [
                shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=8",
                "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=8",
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23",
                "-c:a", "aac", "-b:a", "160k", "-shortest", str(fixture),
            ]
            built = subprocess.run(cmd, capture_output=True, text=True)
            if built.returncode != 0:
                self.skipTest(f"could not build ffmpeg fixture: {built.stderr[-300:]}")
            old = (bot.CACHE, bot.OUT, bot.RUN, bot.download, bot.captions)
            try:
                bot.CACHE, bot.OUT, bot.RUN = cache, out, run_dir
                bot.download = lambda vid: fixture
                bot.captions = lambda vid: []
                items = [
                    {"k": "clip", "vid": "fixture", "s": 0.0, "e": 3.0, "chapter": ""},
                    {"k": "clip", "vid": "fixture", "s": 3.0, "e": 6.0, "chapter": ""},
                ]
                planned, marks = bot.render(items, "short", "render_test")
                self.assertTrue((out / "render_test.mp4").exists())
                self.assertTrue((run_dir / "render_test_render.json").exists())
                reused_planned, reused_marks = bot.render(items, "short", "render_test")
                self.assertEqual(planned, reused_planned)
                self.assertEqual(marks, reused_marks)
                q = bot.qa_report(out / "render_test.mp4", "short", expected_seconds=planned)
                self.assertEqual(q["critical_failures"], [])
                manifest = json.loads((run_dir / "render_test_render.json").read_text(encoding="utf-8"))
                self.assertEqual(manifest["sha256"], bot.sha256_file(out / "render_test.mp4"))
                self.assertEqual(manifest["audio_master"]["status"], "pass")
                # A changed output must never be silently re-used from its otherwise plausible metadata.
                with open(out / "render_test.mp4", "ab") as fh:
                    fh.write(b"changed-cache-sentinel")
                rebuilt_planned, rebuilt_marks = bot.render(items, "short", "render_test")
                self.assertEqual(rebuilt_planned, planned)
                self.assertEqual(rebuilt_marks, marks)
                refreshed = json.loads((run_dir / "render_test_render.json").read_text(encoding="utf-8"))
                self.assertEqual(refreshed["sha256"], bot.sha256_file(out / "render_test.mp4"))
            finally:
                bot.CACHE, bot.OUT, bot.RUN, bot.download, bot.captions = old

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg/ffprobe unavailable")
    def test_smart_short_reframe_branch_renders_with_tracked_crop(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("cache", "out", "run", "subs"):
                (root / name).mkdir()
            fixture = root / "moving_speaker.mp4"
            cmd = [
                shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=24:duration=8",
                "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=8",
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "27",
                "-c:a", "aac", "-b:a", "96k", "-shortest", str(fixture),
            ]
            built = subprocess.run(cmd, capture_output=True, text=True)
            if built.returncode != 0:
                self.skipTest(f"could not build reframe fixture: {built.stderr[-300:]}")
            settings = (
                "avoid_duplicate_source_captions", "face_aware_punch_ins", "reject_ui_silent_segments",
                "smooth_punch_ins", "master_audio_normalization", "burn_captions", "reaction_overlays",
                "short_smart_reframe_enabled", "short_reframe_min_clip_seconds", "short_reframe_samples",
                "short_reframe_min_detection_ratio", "short_reframe_min_motion_fraction",
            )
            old_settings = {key: bot.CFG.get(key) for key in settings}
            old_paths = (bot.ROOT, bot.CACHE, bot.OUT, bot.RUN, bot.SUBS)
            old_layout = bot.LAYOUT["short"]
            track = [
                {"t": 0.0, "x": 0.08, "y": 0.5},
                {"t": 2.0, "x": 0.42, "y": 0.5},
                {"t": 4.0, "x": 0.88, "y": 0.5},
            ]
            try:
                bot.ROOT = root
                bot.CACHE, bot.OUT, bot.RUN, bot.SUBS = root / "cache", root / "out", root / "run", root / "subs"
                # Keep the Shorts composition contract at the fixture's
                # portrait canvas so the tracked-crop filter is exercised.
                bot.LAYOUT["short"] = (360, 640, 16, 28)
                bot.CFG.update({
                    "avoid_duplicate_source_captions": False, "face_aware_punch_ins": False,
                    "reject_ui_silent_segments": False, "smooth_punch_ins": False,
                    "master_audio_normalization": False, "burn_captions": False,
                    "reaction_overlays": False, "short_smart_reframe_enabled": True,
                    "short_reframe_min_clip_seconds": 4.5, "short_reframe_samples": 5,
                    "short_reframe_min_detection_ratio": 0.55, "short_reframe_min_motion_fraction": 0.025,
                })
                with unittest.mock.patch.object(bot, "download", return_value=fixture), \
                     unittest.mock.patch.object(bot, "captions", return_value=[]), \
                     unittest.mock.patch.object(bot.editorial_vision, "face_crop_track_for_interval",
                                                return_value={"detected": True, "keyframes": track,
                                                              "detection_ratio": 1.0, "note": "test track"}) as tracker, \
                     unittest.mock.patch.object(bot.editorial_vision, "face_center_at",
                                                return_value={"detected": False}), \
                     unittest.mock.patch.object(bot.short_reframe, "motion_expression",
                                                wraps=bot.short_reframe.motion_expression) as motion:
                    output = root / "smart_reframe.mp4"
                    duration = bot.cut("fixture", 0.0, 4.5, "short", output, "smart_reframe_test")
                self.assertGreater(duration, 4.5)
                self.assertTrue(output.exists())
                self.assertGreater(output.stat().st_size, 50_000)
                self.assertTrue(tracker.called)
                self.assertEqual(motion.call_count, 2)
                probe = bot.probe_media(output)
                self.assertTrue(any(x.get("width") == 360 and x.get("height") == 640
                                    for x in probe.get("streams", [])))
                self.assertTrue(any(x.get("codec_type") == "audio" for x in probe.get("streams", [])))
            finally:
                bot.ROOT, bot.CACHE, bot.OUT, bot.RUN, bot.SUBS = old_paths
                bot.LAYOUT["short"] = old_layout
                for key, value in old_settings.items():
                    if value is None:
                        bot.CFG.pop(key, None)
                    else:
                        bot.CFG[key] = value

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg/ffprobe unavailable")
    def test_overlay_and_eased_zoom_render_on_a_fresh_project_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("cache", "out", "run"):
                (root / name).mkdir()
            fixture = root / "fixture.mp4"
            cmd = [
                shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=8",
                "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=8",
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "27",
                "-c:a", "aac", "-b:a", "96k", "-shortest", str(fixture),
            ]
            built = subprocess.run(cmd, capture_output=True, text=True)
            if built.returncode != 0:
                self.skipTest(f"could not build overlay fixture: {built.stderr[-300:]}")
            setting_keys = ("avoid_duplicate_source_captions", "face_aware_punch_ins", "reject_ui_silent_segments",
                            "smooth_punch_ins", "smooth_zoom_min_importance", "master_audio_normalization",
                            "burn_captions", "reaction_overlays")
            old_settings = {key: bot.CFG.get(key) for key in setting_keys}
            old_paths = (bot.ROOT, bot.CACHE, bot.OUT, bot.RUN)
            old_layout = bot.LAYOUT["short"]
            try:
                bot.ROOT = root
                bot.CACHE, bot.OUT, bot.RUN = root / "cache", root / "out", root / "run"
                bot.LAYOUT["short"] = (360, 640, 16, 28)
                bot.CFG.update({"avoid_duplicate_source_captions": False, "face_aware_punch_ins": False,
                                "reject_ui_silent_segments": False, "smooth_punch_ins": True,
                                "smooth_zoom_min_importance": 9, "master_audio_normalization": False,
                                "burn_captions": True, "reaction_overlays": False})
                with unittest.mock.patch.object(bot, "download", return_value=fixture), \
                     unittest.mock.patch.object(bot, "captions", return_value=[]):
                    output = root / "overlay_zoom.mp4"
                    duration = bot.cut("fixture", 1.0, 5.0, "short", output, "overlay_zoom_test",
                                       overlay_text="FULL CONVERSATION SOON", overlay_style="teaser_end",
                                       overlay_start_seconds=3.9, effect="loading", importance=10)
                self.assertGreater(duration, 5.0)
                self.assertTrue(output.exists())
                self.assertGreater(output.stat().st_size, 50_000)
                probe = bot.probe_media(output)
                self.assertTrue(any(x.get("codec_type") == "video" for x in probe.get("streams", [])))
                self.assertTrue(any(x.get("codec_type") == "audio" for x in probe.get("streams", [])))
                self.assertTrue((root / "work" / "subs" / "soverlay_zoom_test.ass").exists())
            finally:
                bot.ROOT, bot.CACHE, bot.OUT, bot.RUN = old_paths
                bot.LAYOUT["short"] = old_layout
                for key, value in old_settings.items():
                    if value is None:
                        bot.CFG.pop(key, None)
                    else:
                        bot.CFG[key] = value

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg/ffprobe unavailable")
    def test_concurrent_scheduler_renders_two_real_local_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cache, out, run_dir = base / "cache", base / "out", base / "run"
            cache.mkdir(); out.mkdir(); run_dir.mkdir()
            fixture = base / "fixture.mp4"
            cmd = [
                shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=24:duration=6",
                "-f", "lavfi", "-i", "sine=frequency=550:sample_rate=44100:duration=6",
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "26",
                "-c:a", "aac", "-b:a", "96k", "-shortest", str(fixture),
            ]
            built = subprocess.run(cmd, capture_output=True, text=True)
            if built.returncode != 0:
                self.skipTest(f"could not build parallel fixture: {built.stderr[-300:]}")
            old = (bot.CACHE, bot.OUT, bot.RUN, bot.download, bot.captions, bot.LAYOUT.copy(),
                   bot.CFG.get("max_parallel_renders"), bot.CFG.get("parallel_rendering"),
                   bot.CFG.get("master_audio_normalization"), bot.CFG.get("edit_director_enabled"),
                   bot._run_render_qc_gate)
            try:
                bot.CACHE, bot.OUT, bot.RUN = cache, out, run_dir
                bot.download = lambda vid: fixture
                bot.captions = lambda vid: []
                bot.LAYOUT["short"] = (360, 640, 16, 28)
                bot.CFG["max_parallel_renders"] = 2
                bot.CFG["parallel_rendering"] = True
                bot.CFG["master_audio_normalization"] = True
                # This test isolates concurrent render orchestration. Strict
                # QC behavior has dedicated tests and must not turn this into
                # two full-media-analysis jobs.
                bot.CFG["edit_director_enabled"] = False
                bot._run_render_qc_gate = lambda _path, _kind: {"status": "PASS", "exit_code": 0}
                specs = [
                    {"id": "parallel_a", "tier": 1, "label": "test A", "profile": "long", "items": [
                        {"k": "clip", "vid": "fixture", "s": 0.0, "e": 1.2, "chapter": ""},
                        {"k": "clip", "vid": "fixture", "s": 2.1, "e": 3.3, "chapter": ""},
                        {"k": "clip", "vid": "fixture", "s": 4.1, "e": 5.3, "chapter": ""}], "title": "A"},
                    {"id": "parallel_b", "tier": 1, "label": "test B", "profile": "long", "items": [
                        {"k": "clip", "vid": "fixture", "s": 0.0, "e": 1.2, "chapter": ""},
                        {"k": "clip", "vid": "fixture", "s": 2.1, "e": 3.3, "chapter": ""},
                        {"k": "clip", "vid": "fixture", "s": 4.1, "e": 5.3, "chapter": ""}], "title": "B"},
                ]
                result = bot.render_outputs_concurrently(specs, {"topic": "parallel fixture", "script": {}}, "parallel")
                self.assertEqual(list(result), ["parallel_a", "parallel_b"])
                for key in ("parallel_a", "parallel_b"):
                    media = out / f"parallel_{key}.mp4"
                    self.assertTrue(media.exists(), f"missing {media}")
                    self.assertGreater(media.stat().st_size, 100_000)
                    # This deliberately synthetic scheduler fixture has no
                    # verified narration/outro and is not a quality proof.
                    # Assert successful MP4 rendering and inspectable QA data;
                    # production admission remains covered by strict QC tests.
                    self.assertEqual(result[key]["qa"]["file"], media.name)
                    probe = bot.probe_media(media)
                    self.assertTrue(any(row.get("codec_type") == "video" for row in probe.get("streams", [])))
                    self.assertTrue(any(row.get("codec_type") == "audio" for row in probe.get("streams", [])))
            finally:
                bot.CACHE, bot.OUT, bot.RUN, bot.download, bot.captions = old[:5]
                bot.LAYOUT.clear(); bot.LAYOUT.update(old[5])
                bot.CFG["max_parallel_renders"] = old[6]
                bot.CFG["parallel_rendering"] = old[7]
                bot.CFG["master_audio_normalization"] = old[8]
                bot.CFG["edit_director_enabled"] = old[9]
                bot._run_render_qc_gate = old[10]

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg/ffprobe unavailable")
    def test_real_media_integrity_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            clip = Path(tmp) / "fixture.mp4"
            cmd = [
                shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=8",
                "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=8",
                "-af", "volume=7.8dB",
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23",
                "-c:a", "aac", "-b:a", "160k", "-shortest", str(clip),
            ]
            built = subprocess.run(cmd, capture_output=True, text=True)
            if built.returncode != 0:
                self.skipTest(f"could not build ffmpeg fixture: {built.stderr[-300:]}")
            result = bot.qa_report(clip, "short", expected_seconds=8)
            self.assertEqual(result["critical_failures"], [])
            self.assertEqual(result["width"], 1280)
            self.assertEqual(result["height"], 720)
            self.assertEqual(result["audio_codec"], "aac")
            report = Path(tmp) / "fixture_qa.json"
            self.assertTrue(report.exists())
            saved = json.loads(report.read_text(encoding="utf-8"))
            self.assertEqual(saved["status"], result["status"])

    @unittest.skipUnless(editorial_vision.available() and shutil.which("ffmpeg"), "OpenCV/NumPy/FFmpeg unavailable")
    def test_subtitle_detector_finds_text_like_lower_third(self):
        import cv2
        import numpy as np
        frame = np.zeros((360, 640, 3), dtype=np.uint8)
        cv2.putText(frame, "THIS IS A TEST SUBTITLE", (60, 325), cv2.FONT_HERSHEY_SIMPLEX,
                    0.9, (255, 255, 255), 2, cv2.LINE_AA)
        signal = editorial_vision._subtitle_signal(frame, "long")
        self.assertTrue(signal["detected"], signal)
        self.assertGreaterEqual(signal["line_count"], 1)

    @unittest.skipUnless(editorial_vision.available() and shutil.which("ffmpeg") and shutil.which("ffprobe"),
                         "OpenCV/NumPy/FFmpeg unavailable")
    def test_visual_analysis_creates_report_and_contact_sheet(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "visual_fixture.mp4"
            cmd = [
                shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25:duration=8",
                "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=8",
                "-c:v", "libx264", "-preset", "ultrafast", "-g", "25", "-c:a", "aac",
                "-shortest", str(video),
            ]
            built = subprocess.run(cmd, capture_output=True, text=True)
            if built.returncode != 0:
                self.skipTest(f"could not build visual fixture: {built.stderr[-300:]}")
            report = editorial_vision.analyze_video(video, "long", 1.5, True, 8, shutil.which("ffmpeg"))
            self.assertTrue(report["available"])
            self.assertIsInstance(report["scene_cut_count"], int)
            self.assertTrue(Path(report["visual_report_path"]).exists())
            self.assertTrue(report["contact_sheets"])
            self.assertTrue(all(Path(x).exists() for x in report["contact_sheets"]))
            deep = editorial_vision.analyze_video(video, "long", 1.5, False, 8, shutil.which("ffmpeg"), "full")
            self.assertEqual(deep["scan_mode"], "full")
            self.assertGreaterEqual((deep.get("embedded_subtitles") or {}).get("sampled_frames", 0), 4)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg/ffprobe unavailable")
    def test_master_audio_normalization_targets_youtube_loudness(self):
        old_plan_v2_audio = bot.CFG.get("plan_v2_audio_targets_enabled", False)
        bot.CFG["plan_v2_audio_targets_enabled"] = True
        try:
            with tempfile.TemporaryDirectory() as tmp:
                video = Path(tmp) / "audio_master.mp4"
                cmd = [
                    shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25:duration=5",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=5",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(video),
                ]
                built = subprocess.run(cmd, capture_output=True, text=True)
                if built.returncode != 0:
                    self.skipTest(f"could not build audio fixture: {built.stderr[-300:]}")
                result = bot.master_audio_track(video)
                self.assertEqual(result["status"], "pass")
                self.assertAlmostEqual(result["target_lufs"], -14.0)
                probe = bot.probe_media(video)
                self.assertTrue(any(st.get("codec_type") == "audio" for st in probe["streams"]))
        finally:
            bot.CFG["plan_v2_audio_targets_enabled"] = old_plan_v2_audio


    def test_complete_statement_bounds_extends_to_sentence_end(self):
        lines = [
            [0.0, 1.5, "He was saying"],
            [1.5, 3.0, "that everybody should wait"],
            [3.0, 5.0, "because the final numbers were not ready"],
            [5.0, 6.0, "yet."],
            [6.0, 7.5, "Then he changed the topic."],
        ]
        start, end, quality = editorial_formats.complete_statement_bounds(lines, 1.5, 3.0, max_seconds=20)
        self.assertEqual(start, 0.0)
        self.assertEqual(end, 6.0)
        self.assertIn("punctuation", quality)

    def test_complete_statement_does_not_apply_old_fourteen_second_cap(self):
        lines = [[0.0, 6.0, "This is a long sentence that continues"],
                 [6.0, 12.0, "because the speaker is explaining the entire point"],
                 [12.0, 17.0, "and it is finally finished here."]]
        start, end, quality = editorial_formats.complete_statement_bounds(lines, 0.0, 6.0, max_seconds=30)
        self.assertEqual(start, 0.0)
        self.assertEqual(end, 17.0)
        self.assertEqual(quality, "extended_to_punctuation")

    def test_hot_clip_selection_returns_standalone_full_moments(self):
        moments = [
            {"mid":"m1","vid":"v1","s":0,"e":19,"imp":9,"text":"This is absolutely unbelievable and I cannot believe what happened today.","summary":"The guest describes an unbelievable event."},
            {"mid":"m2","vid":"v2","s":30,"e":47,"imp":8,"text":"That is hilarious, everybody in the room was laughing loudly.","summary":"The host makes a joke."},
            {"mid":"m3","vid":"v3","s":80,"e":150,"imp":10,"text":"This one is too long to qualify as a vertical hot clip because it lasts more than a minute.","summary":"Long answer."},
            {"mid":"m4","vid":"v4","s":15,"e":22,"imp":4,"text":"A short sentence with not enough importance.","summary":"Minor note."},
        ]
        selected = editorial_formats.select_hot_moments(moments, max_count=2, max_seconds=58)
        self.assertEqual(len(selected), 2)
        self.assertTrue(all((m["e"]-m["s"]) <= 58 for m in selected))
        self.assertEqual(len({m["vid"] for m in selected}), 2)

    def test_reaction_classifier_avoids_low_importance_clutter(self):
        low = {"imp": 5, "text": "This was an unbelievable story.", "summary": "Wild event"}
        high = {"imp": 9, "text": "I cannot believe it, this is unbelievable.", "summary": "A shocking statement"}
        self.assertIsNone(editorial_formats.choose_reaction(low))
        self.assertEqual(editorial_formats.choose_reaction(high), "mind_blown")

    def test_mixup_gets_loading_effect_even_without_high_drama_score(self):
        moment = {"imp": 4, "role": "reaction", "text": "Wait, what do you mean? I thought you said the other person.",
                  "summary": "The guest seems confused by a mix-up."}
        self.assertEqual(editorial_formats.choose_reaction(moment), "loading")

    def test_teaser_end_slate_appears_only_at_the_end(self):
        items = [
            {"k": "clip", "s": 10.0, "e": 16.0, "overlay_text": "COMING SOON"},
            {"k": "clip", "s": 22.0, "e": 27.0, "overlay_text": "FULL HIGHLIGHTS COMING SOON"},
        ]
        got = editorial_formats.apply_teaser_end_slate(items, pre_roll=0.45, post_roll=1.9, duration=1.65)
        self.assertNotIn("overlay_text", got[0])
        self.assertEqual(got[-1]["overlay_text"], "FULL CONVERSATION SOON")
        self.assertEqual(got[-1]["overlay_style"], "teaser_end")
        self.assertGreater(got[-1]["overlay_start_seconds"], 3.0)

    def test_text_meme_assets_are_generated_without_external_downloads(self):
        with tempfile.TemporaryDirectory() as tmp:
            made = editorial_formats.create_reaction_assets(Path(tmp))
            names = {Path(x).name for x in made}
            self.assertIn("meme_no_way.png", names)
            self.assertIn("meme_plot_twist.png", names)
            self.assertTrue((Path(tmp) / "meme_laugh.png").exists())

    def test_caption_lines_split_into_phrase_sized_chunks(self):
        pieces = bot._split_caption_phrase("I honestly cannot believe they said that in front of everybody", 4)
        self.assertEqual(pieces, ["I honestly cannot believe", "they said that in", "front of everybody"])

    def test_caption_generator_moves_to_top_safe_zone_for_embedded_subtitles(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "captions.ass"
            lines = [[0.0, 2.0, "The guest explained the mix-up in detail and everyone reacted."]]
            self.assertTrue(bot.make_ass(lines, 0.0, 2.0, 0.0, "short", out, alternate_position=True))
            data = out.read_text(encoding="utf-8")
            self.assertIn("Alignment", data)
            self.assertIn("Dialogue:", data)
            self.assertIn("The guest explained", data)

    def test_long_intro_and_tiktok_captions_enabled_by_default(self):
        self.assertTrue(bot.CFG.get("long_intro_enabled"))
        self.assertEqual(bot.CFG.get("long_intro_path"), "assets/intro/KlippingSA_Intro.mp4")
        self.assertEqual(bot.CFG.get("caption_theme"), "tiktok")
        self.assertTrue(bot.CFG.get("caption_word_highlight"))

    def test_tiktok_caption_theme_highlights_each_active_word_in_source_captions(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "tiktok.ass"
            lines = [[0.0, 2.4, "This is a proper TikTok style caption"]]
            self.assertTrue(bot.make_ass(lines, 0.0, 2.4, 0.0, "long", out))
            data = out.read_text(encoding="utf-8")
            self.assertIn("Style: Default,Arial,60", data)
            self.assertIn("Outline, Shadow", data)
            self.assertIn(r"{\c&H0000D7FF&}", data)
            self.assertIn("proper", data)
            self.assertGreater(data.count("Dialogue:"), 4)

    def test_tiktok_caption_style_is_shared_by_documentary_voiceover(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "voiceover.ass"
            self.assertTrue(bot.make_voiceover_ass("A longer documentary sentence with evidence and context.", 4.5, "long", out))
            data = out.read_text(encoding="utf-8")
            self.assertIn("Style: Default,Arial,60", data)
            self.assertIn(r"{\c&H0000D7FF&}", data)
            self.assertIn("evidence", data)

    def test_long_intro_injected_after_hook_only_for_long_form(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "intro.mp4").write_bytes(b"test asset placeholder")
            setting_keys = ("long_intro_enabled", "long_intro_path", "long_intro_placement")
            old = {key: bot.CFG.get(key) for key in setting_keys}
            try:
                bot.CFG["long_intro_enabled"] = True
                bot.CFG["long_intro_path"] = "intro.mp4"
                bot.CFG["long_intro_placement"] = "after_hook"
                specs = [
                    {"id": "story", "profile": "long", "items": [{"k": "clip", "vid": "a", "s": 1, "e": 4}, {"k": "clip", "vid": "b", "s": 5, "e": 9}]},
                    {"id": "short", "profile": "short", "items": [{"k": "clip", "vid": "c", "s": 1, "e": 4}]},
                ]
                count = bot.add_long_intro_to_outputs(specs, root_dir=root)
                self.assertEqual(count, 1)
                self.assertEqual([x["k"] for x in specs[0]["items"]], ["clip", "intro", "clip"])
                self.assertEqual([x["k"] for x in specs[1]["items"]], ["clip"])
            finally:
                for key, value in old.items():
                    if value is None:
                        bot.CFG.pop(key, None)
                    else:
                        bot.CFG[key] = value

    def test_caption_style_changes_render_signature(self):
        items = [{"k": "clip", "vid": "fixture", "s": 0.0, "e": 2.0}]
        old = bot.CFG.get("caption_word_highlight", True)
        try:
            bot.CFG["caption_word_highlight"] = True
            a = bot.render_plan_signature(items, "long")
            bot.CFG["caption_word_highlight"] = False
            b = bot.render_plan_signature(items, "long")
            self.assertNotEqual(a, b)
        finally:
            bot.CFG["caption_word_highlight"] = old

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg/ffprobe unavailable")
    def test_tiktok_captions_render_in_real_ffmpeg_clip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "caption_fixture.mp4"
            cmd = [shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y",
                   "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=5",
                   "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=5",
                   "-c:v", "libx264", "-preset", "ultrafast", "-crf", "25", "-c:a", "aac", "-shortest", str(source)]
            built = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
            if built.returncode != 0:
                self.skipTest(f"could not build caption fixture: {built.stderr[-300:]}")
            old_paths = (bot.ROOT, bot.RUN, bot.download, bot.captions, bot.editorial_vision)
            setting_keys = ("audio_aware_clip_ends", "burn_captions", "avoid_duplicate_source_captions", "face_aware_punch_ins", "reaction_overlays")
            old_settings = {key: bot.CFG.get(key) for key in setting_keys}
            try:
                bot.ROOT = root
                bot.RUN = root / "run"
                bot.RUN.mkdir()
                bot.download = lambda vid: source
                bot.captions = lambda vid: [[0.0, 2.8, "This is the highlighted TikTok caption test"]]
                bot.editorial_vision = None
                bot.CFG["audio_aware_clip_ends"] = False
                bot.CFG["burn_captions"] = True
                bot.CFG["avoid_duplicate_source_captions"] = False
                bot.CFG["face_aware_punch_ins"] = False
                bot.CFG["reaction_overlays"] = False
                out = root / "captioned.mp4"
                duration = bot.cut("fixture", 0.15, 3.0, "long", out, "caption_test")
                self.assertGreater(duration, 2.0)
                self.assertTrue(out.is_file())
                decoded = subprocess.run([shutil.which("ffmpeg"), "-hide_banner", "-v", "error", "-i", str(out), "-f", "null", "-"],
                                         capture_output=True, text=True, timeout=45)
                self.assertEqual(decoded.returncode, 0, decoded.stderr)
                ass = root / "work" / "subs" / "scaption_test.ass"
                self.assertTrue(ass.exists())
                self.assertIn(r"{\c&H0000D7FF&}", ass.read_text(encoding="utf-8"))
            finally:
                bot.ROOT, bot.RUN, bot.download, bot.captions, bot.editorial_vision = old_paths
                for key, value in old_settings.items():
                    if value is None:
                        bot.CFG.pop(key, None)
                    else:
                        bot.CFG[key] = value

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg/ffprobe unavailable")
    def test_supplied_brand_intro_transcodes_to_valid_long_form_media(self):
        intro = Path(bot.ROOT) / "assets" / "intro" / "KlippingSA_Intro.mp4"
        if not intro.is_file():
            self.skipTest("brand intro asset is not present in this project copy")
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "intro_render.mp4"
            duration = bot.render_brand_intro({"path": str(intro)}, "long", output)
            self.assertGreaterEqual(duration, 5.5)
            info = bot.probe_media(output)
            streams = info.get("streams", [])
            self.assertTrue(any(s.get("codec_type") == "video" for s in streams))
            self.assertTrue(any(s.get("codec_type") == "audio" for s in streams))
            video = next(s for s in streams if s.get("codec_type") == "video")
            self.assertEqual((int(video["width"]), int(video["height"])), (1920, 1080))

    def test_encoder_uses_hq_crf_and_compatible_pixel_format(self):
        args = bot.enc()
        self.assertIn("-crf", args)
        self.assertEqual(args[args.index("-crf") + 1], "18")
        self.assertIn("yuv420p", args)

    def test_teaser_sentence_selection_uses_complete_sentence(self):
        lines = [[0.0, 2.0, "They told me to stop"], [2.0, 4.0, "but I refused to quit."],
                 [4.0, 6.0, "Then everything changed." ]]
        span = editorial_formats.extract_teaser_sentence(lines, 0, 6, max_seconds=10)
        self.assertIsNotNone(span)
        a, b = span
        self.assertGreaterEqual(a, 0)
        self.assertLessEqual(b, 6)

    def test_teaser_sentence_selection_rejects_trailing_ellipsis_as_incomplete(self):
        lines = [[0.0, 1.5, "Personally, I think"], [1.5, 3.0, "a..."]]
        self.assertIsNone(editorial_formats.extract_teaser_sentence(lines, 0, 3, max_seconds=10))

    def test_teaser_sentence_selection_accepts_terminal_punctuation(self):
        lines = [[0.0, 1.5, "Personally, I think"], [1.5, 3.0, "a better plan is needed."]]
        self.assertIsNotNone(editorial_formats.extract_teaser_sentence(lines, 0, 3, max_seconds=10))

    def test_plan_v2_audio_targets_match_required_formats(self):
        original = bot.CFG.get("plan_v2_audio_targets_enabled")
        try:
            bot.CFG["plan_v2_audio_targets_enabled"] = True
            short = bot._plan_v2_audio_targets("short")
            long = bot._plan_v2_audio_targets("long")
            self.assertEqual(short["target_lufs"], -14.0)
            self.assertEqual(short["lufs_min"], -15.0)
            self.assertEqual(short["lufs_max"], -13.0)
            self.assertEqual(long["target_lufs"], -14.0)
            self.assertEqual(long["lufs_min"], -15.0)
            self.assertEqual(long["lufs_max"], -13.0)
            self.assertEqual(short["true_peak_ceiling_db"], -1.0)
        finally:
            bot.CFG["plan_v2_audio_targets_enabled"] = original

    def test_plan_v2_audio_metrics_fail_if_true_peak_exceeds_ceiling(self):
        original = bot.CFG.get("plan_v2_audio_targets_enabled")
        try:
            bot.CFG["plan_v2_audio_targets_enabled"] = True
            targets = bot._plan_v2_audio_targets("long")
            good = {"available": True, "integrated_lufs": -14.1, "true_peak_dbfs": -1.2}
            bad = {"available": True, "integrated_lufs": -14.1, "true_peak_dbfs": -0.8}
            self.assertTrue(bot._audio_metrics_within_targets(good, targets))
            self.assertFalse(bot._audio_metrics_within_targets(bad, targets))
        finally:
            bot.CFG["plan_v2_audio_targets_enabled"] = original

    def test_voiceover_edl_requires_visuals_and_narration(self):
        with self.assertRaisesRegex(RuntimeError, "needs narration and supporting visuals"):
            bot.validate_edit_items([{"k":"voiceover","narration":"A story."}], "long")


    def test_audio_aware_clip_end_uses_natural_pause(self):
        from types import SimpleNamespace
        import tempfile
        bot._AUDIO_TAIL_CACHE.clear()
        old = {k: bot.CFG.get(k) for k in ("audio_aware_clip_ends", "clip_postroll_seconds", "clip_max_tail_seconds")}
        try:
            bot.CFG["audio_aware_clip_ends"] = True
            bot.CFG["clip_postroll_seconds"] = 1.15
            bot.CFG["clip_max_tail_seconds"] = 3.5
            with tempfile.NamedTemporaryFile(suffix=".mp4") as f:
                f.write(b"fixture media bytes"); f.flush()
                # Scan starts at 2.75s for transcript end 3.0s; silence onset 1.05s
                # in the scan window means the natural pause starts at 3.80s in the source.
                fake = SimpleNamespace(returncode=0, stderr="silence_start: 1.050\n")
                with unittest.mock.patch.object(bot, "run", return_value=fake):
                    end, method = bot.natural_clip_end(f.name, 3.0, 20.0)
                self.assertEqual(method, "audio_silence_boundary")
                self.assertGreaterEqual(end, 4.20)
                self.assertLessEqual(end, 4.25)
        finally:
            for k, v in old.items():
                if v is None: bot.CFG.pop(k, None)
                else: bot.CFG[k] = v
            bot._AUDIO_TAIL_CACHE.clear()

    def test_audio_aware_clip_end_uses_postroll_if_no_natural_pause(self):
        from types import SimpleNamespace
        import tempfile
        bot._AUDIO_TAIL_CACHE.clear()
        old = {k: bot.CFG.get(k) for k in ("audio_aware_clip_ends", "clip_postroll_seconds", "clip_max_tail_seconds")}
        try:
            bot.CFG["audio_aware_clip_ends"] = True
            bot.CFG["clip_postroll_seconds"] = 1.15
            bot.CFG["clip_max_tail_seconds"] = 3.5
            with tempfile.NamedTemporaryFile(suffix=".mp4") as f:
                f.write(b"fixture media bytes"); f.flush()
                fake = SimpleNamespace(returncode=0, stderr="")
                with unittest.mock.patch.object(bot, "run", return_value=fake):
                    end, method = bot.natural_clip_end(f.name, 3.0, 20.0)
                self.assertEqual(method, "postroll_fallback")
                self.assertGreaterEqual(end, 4.58)
                self.assertLessEqual(end, 4.62)
        finally:
            for k, v in old.items():
                if v is None: bot.CFG.pop(k, None)
                else: bot.CFG[k] = v
            bot._AUDIO_TAIL_CACHE.clear()

    def test_hot_clip_rejects_incomplete_boundary(self):
        moment = {"vid": "v1", "s": 1.0, "e": 15.0, "imp": 10,
                  "text": "That was the most unbelievable thing I have ever seen",
                  "summary": "Big shocking event", "boundary_quality": "caption_boundary_fallback"}
        self.assertEqual(editorial_formats.select_hot_moments([moment], max_count=1), [])

    def test_primary_long_target_remains_near_ten_minutes(self):
        old = bot.CFG.get("long_target_seconds")
        try:
            bot.CFG["long_target_seconds"] = 540
            self.assertEqual(bot.target_long_seconds(), 600)
            bot.CFG["long_target_seconds"] = 720
            self.assertEqual(bot.target_long_seconds(), 720)
        finally:
            bot.CFG["long_target_seconds"] = old

    def test_caption_boundary_expands_to_sentence_completion(self):
        lines = [[0.0, 1.0, "What people don't understand"],
                 [1.0, 2.1, "is that the contract was never signed"],
                 [2.1, 2.7, "by either party."],
                 [2.7, 3.5, "That is why the case changed."]]
        start, end, quality = editorial_formats.complete_statement_bounds(lines, 0.3, 2.0, max_seconds=10)
        self.assertLessEqual(start, 0.0 + 1e-6)
        self.assertGreaterEqual(end, 2.7)
        self.assertIn(quality, {"extended_to_punctuation", "punctuation"})

    def test_silence_parser_keeps_exact_long_intervals(self):
        log_text = """[silencedetect] silence_start: 17.490
[silencedetect] silence_end: 42.340 | silence_duration: 24.850
"""
        parsed = bot.parse_silence_intervals(log_text, duration=100)
        self.assertEqual(len(parsed), 1)
        self.assertAlmostEqual(parsed[0]["start"], 17.49, places=2)
        self.assertAlmostEqual(parsed[0]["duration"], 24.85, places=2)

    def test_ui_silence_policy_requires_both_signals(self):
        self.assertEqual(editorial_formats.ui_silence_decision(0.94, 0.81, 24.0, "response"), "reject")
        self.assertEqual(editorial_formats.ui_silence_decision(0.94, 0.81, 24.0, "evidence"), "shorten_evidence")
        self.assertEqual(editorial_formats.ui_silence_decision(0.94, 0.12, 24.0, "response"), "keep")
        self.assertEqual(editorial_formats.ui_silence_decision(0.61, 0.81, 24.0, "response"), "keep")

    def test_teaser_language_is_detected(self):
        self.assertTrue(editorial_formats.teaser_language("FULL HIGHLIGHTS COMING SOON"))
        self.assertFalse(editorial_formats.teaser_language("What happened after the interview"))

    def test_v8_cards_disabled_zoom_eased_stock_and_lanczos_used(self):
        self.assertEqual(bot.CFG.get("max_fullscreen_cards_per_story", 0), 0)
        source = Path(bot.__file__).read_text(encoding="utf-8")
        self.assertIn("cos(PI*min(1,on/(30*", source)
        self.assertNotIn("boxblur=8:2,scale={W}:{H}[bg]", source)
        self.assertIn("flags=lanczos", source)
        self.assertIn("PIPELINE_VERSION = \"7.6.1\"", source)



    def test_thumbnail_candidate_ranking_penalizes_ui_and_rewards_faces(self):
        from types import SimpleNamespace
        original_download = bot.download
        original_vision = bot.editorial_vision
        try:
            bot.download = lambda vid: Path(vid)
            def face(path, timestamp):
                if str(path) == "speaker":
                    return {"detected": True, "face_area_fraction": 0.045, "center_x": 0.65, "center_y": 0.4}
                return {"detected": False, "face_area_fraction": 0.0}
            def ui(path, start, end, kind="long", samples=5):
                return {"ui_dominant": str(path) == "screenshot", "ui_like_ratio": 0.9 if str(path) == "screenshot" else 0.0}
            bot.editorial_vision = SimpleNamespace(face_center_at=face, assess_interval_visuals=ui)
            ranked = bot.rank_thumbnail_candidates([
                {"vid": "screenshot", "t": 12, "importance": 10},
                {"vid": "speaker", "t": 8, "importance": 7},
            ])
            self.assertEqual(ranked[0]["vid"], "speaker")
            self.assertFalse(any(x["vid"] == "screenshot" for x in ranked),
                             "UI-dominant frame must be excluded when a non-UI alternative exists")
        finally:
            bot.download = original_download
            bot.editorial_vision = original_vision

    def test_long_form_thumbnails_are_per_output_and_bounded(self):
        source = Path(bot.__file__).read_text(encoding="utf-8")
        self.assertIn('f"{stamp}_{oid}_thumb.jpg"', source)
        self.assertIn('thumbnail_max_words', source)
        self.assertIn('thumb_path = Path(m.get("thumbnail_path", ""))', source)

    def test_video_report_schema_has_long_silence_and_ui_sections(self):
        with tempfile.TemporaryDirectory() as tmp:
            # The report's detailed interval parser is independently tested above; assert
            # the schema keys exist in the source-level QA report initialization.
            source = Path(bot.__file__).read_text(encoding="utf-8")
            self.assertIn('"long_silence_segments": []', source)
            self.assertIn('"ui_dominant_sections": []', source)

if __name__ == "__main__":
    unittest.main(verbosity=2)
