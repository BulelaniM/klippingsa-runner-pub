"""v7.3 regressions: long-form zooms require a person cue and a detected output face."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import bot
import edit_compiler
import fx_library
import longform_pacing


class FakeVision:
    def __init__(self, face=None, available=True):
        self.face = face
        self.available = available
        self.calls = []

    def face_center_at(self, path, timestamp):
        self.calls.append((str(path), float(timestamp)))
        if not self.available:
            return {"available": False, "detected": False}
        if self.face is None:
            return {"available": True, "detected": False}
        return {"available": True, "detected": True, "center_x": self.face[0], "center_y": self.face[1]}


def fixture(reason="emphasis", at_word=2, person=True):
    beat = {"beat_id": "b1", "start_word": 0, "end_word": 4,
            "effects": [{"type": "punch_in", "at_word": at_word, "duration": 1.2,
                         "intensity": 1, "reason": reason}]}
    if person:
        beat["entities"] = [{"name": "Lebo M", "type": "person", "first_mention_word": 1}]
    context = {"words": [
        {"index": 0, "text": "Then", "start": 1.0},
        {"index": 1, "text": "Lebo", "start": 2.0},
        {"index": 2, "text": "M", "start": 3.1},
        {"index": 3, "text": "reveals", "start": 4.0},
        {"index": 4, "text": "everything", "start": 4.5},
    ], "segments": [{"beat_id": "b1", "vid": "srcA", "source_start": 1.0,
                     "source_end": 10.0, "word_start_index": 0, "word_end_index": 4}]}
    items = [{"k": "clip", "vid": "srcA", "s": 1.0, "e": 10.0, "chapter": "Context"}]
    return {"beats": [beat]}, context, items


def plan(reason="emphasis", at_word=2, person=True, face=(0.72, 0.38), detector_available=True,
         config=None, assembled=Path("assembled.mp4")):
    directive, context, items = fixture(reason, at_word, person)
    vision = FakeVision(face, detector_available)
    base_cfg = {"edit_hook_protect_seconds_long": 0, "longform_face_zoom_enabled": True,
                "longform_face_zoom_mention_window_words": 8, "longform_face_zoom_scale": 1.18,
                "longform_zoom_ease_seconds": 0.24}
    if config:
        base_cfg.update(config)
    events = longform_pacing.build_director_effect_events(
        directive, context, items, [9.0], [], root=Path(tempfile.mkdtemp()), config=base_cfg,
        style={}, fx_library_module=fx_library, edit_compiler_module=edit_compiler,
        assembled_video=assembled, editorial_vision_module=vision)
    return events, vision


class LongFormPunchInTests(unittest.TestCase):
    def test_per_clip_zoom_is_disabled_for_long_form_but_shorts_policy_is_preserved(self):
        config = {"smooth_punch_ins": True, "smooth_zoom_min_importance": 9}
        self.assertFalse(bot.should_smooth_punch_in("long", importance=10, idx="2", config=config))
        self.assertTrue(bot.should_smooth_punch_in("short", importance=10, idx="1", config=config))
        self.assertTrue(bot.should_smooth_punch_in("short", importance=8, idx="2", config=config))
        self.assertFalse(bot.should_smooth_punch_in("short", importance=8, idx="1", config=config))
        self.assertFalse(bot.should_smooth_punch_in("short", importance=10, idx="1",
                                                    config={**config, "smooth_punch_ins": False}))

    def test_zoom_requires_allowed_semantic_reason(self):
        for reason in ("topic_change", "unknown", ""):
            with self.subTest(reason=reason):
                events, vision = plan(reason=reason)
                self.assertEqual(events, [])
                self.assertEqual(vision.calls, [])

    def test_zoom_requires_nearby_named_person_mention(self):
        events, vision = plan(person=False)
        self.assertEqual(events, [])
        self.assertEqual(vision.calls, [])
        # A valid person mention that is too far from the effect cue must also be rejected.
        directive, context, items = fixture(at_word=4, person=True)
        directive["beats"][0]["effects"][0]["at_word"] = 4
        directive["beats"][0]["entities"][0]["first_mention_word"] = 0
        vision = FakeVision((0.7, 0.4))
        events = longform_pacing.build_director_effect_events(directive, context, items, [9.0], [],
            root=Path(tempfile.mkdtemp()), config={"edit_hook_protect_seconds_long": 0,
            "longform_face_zoom_mention_window_words": 1}, style={}, fx_library_module=fx_library,
            edit_compiler_module=edit_compiler, assembled_video=Path("assembled.mp4"), editorial_vision_module=vision)
        self.assertEqual(events, [])
        self.assertEqual(vision.calls, [])

    def test_zoom_requires_assembled_output_face_detection(self):
        events, vision = plan(face=None)
        self.assertEqual(events, [])
        self.assertEqual(len(vision.calls), 1)
        events, vision = plan(detector_available=False)
        self.assertEqual(events, [])
        self.assertEqual(len(vision.calls), 1)

    def test_admitted_zoom_carries_face_target_scale_and_ease(self):
        events, vision = plan(reason="reveal")
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event["transform"], "punch_in")
        self.assertEqual(event["face_center"], [0.72, 0.38])
        self.assertEqual(event["zoom_scale"], 1.18)
        self.assertEqual(event["ease_seconds"], 0.24)
        self.assertTrue(event["face_cue_verified"])
        self.assertEqual(len(vision.calls), 1)

    def test_push_is_subtler_and_center_only_effects_are_dropped(self):
        directive, context, items = fixture()
        directive["beats"][0]["effects"][0]["type"] = "push"
        directive["beats"][0]["effects"].append({"type": "shake", "at_word": 2, "duration": 1.0, "reason": "emphasis"})
        vision = FakeVision((0.6, 0.4))
        events = longform_pacing.build_director_effect_events(directive, context, items, [9.0], [],
            root=Path(tempfile.mkdtemp()), config={"edit_hook_protect_seconds_long": 0}, style={},
            fx_library_module=fx_library, edit_compiler_module=edit_compiler,
            assembled_video=Path("assembled.mp4"), editorial_vision_module=vision)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["transform"], "push")
        self.assertEqual(events[0]["zoom_scale"], 1.12)

    def test_legacy_pattern_interrupts_require_new_explicit_opt_in(self):
        directive, context, items = fixture(person=False)
        items = [{"k": "clip", "vid": str(i), "s": 0, "e": 30, "chapter": "A"} for i in range(5)]
        durs = [30.0] * len(items)
        joins = [{"mode": "crossfade", "crossfade_seconds": 0.04} for _ in range(4)]
        common = {"longform_pacing_enabled": True, "edit_level_long": "standard",
                  "longform_director_effects_enabled": False, "longform_chapter_cards_enabled": False,
                  "longform_pattern_interrupts_enabled": True, "longform_pattern_interval_seconds": 20,
                  "longform_pattern_start_seconds": 20, "longform_effects_max_per_video": 20,
                  "edit_hook_protect_seconds_long": 2.5, "longform_sfx_enabled": False}
        with tempfile.TemporaryDirectory() as td:
            events, report = longform_pacing.build_longform_events({}, {"segments": [], "words": []}, items,
                durs, joins, [], root=td, run_name="test", config=common, style={}, fx_library_module=fx_library,
                edit_compiler_module=edit_compiler)
            self.assertEqual(report["pattern_interrupts"], 0)
            common["longform_random_pattern_interrupts_enabled"] = True
            events, report = longform_pacing.build_longform_events({}, {"segments": [], "words": []}, items,
                durs, joins, [], root=td, run_name="test", config=common, style={}, fx_library_module=fx_library,
                edit_compiler_module=edit_compiler)
            self.assertGreater(report["pattern_interrupts"], 0)
            legacy_pattern_count = report["pattern_interrupts"]
            # Phase 3's stricter policy is opt-in. Once enabled, unverified timer-only zooms drop.
            common["phase3_motion_continuity_enabled"] = True
            events, report = longform_pacing.build_longform_events({}, {"segments": [], "words": []}, items,
                durs, joins, [], root=td, run_name="test", config=common, style={}, fx_library_module=fx_library,
                edit_compiler_module=edit_compiler)
            self.assertEqual(report["pattern_interrupts"], 0)
            self.assertGreaterEqual(report["motion_continuity"]["dropped_unverified_zoom_events"], legacy_pattern_count)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg/ffprobe unavailable")
    def test_face_directed_zoom_fades_in_and_out_in_native_ffmpeg_graph(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td) / "base.mp4"
            make = subprocess.run([shutil.which("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25:duration=3",
                "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=3", "-shortest",
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(base)],
                capture_output=True, text=True, timeout=60)
            self.assertEqual(make.returncode, 0, make.stderr)
            report = edit_compiler.overlay_events(base, [{"transform": "punch_in", "start": 1.0, "end": 2.2,
                "intensity": 1, "face_center": [0.72, 0.38], "zoom_scale": 1.18, "ease_seconds": 0.24,
                "label": "unit test face punch", "hook_guard_seconds": 0}], ffmpeg=shutil.which("ffmpeg"),
                ffprobe=shutil.which("ffprobe"), kind="long", crf=24, preset="ultrafast")
            self.assertIn(report.get("status"), {"pass", "pass_with_drops"}, report)
            self.assertEqual(report.get("applied"), 1, report)
            probe = subprocess.run([shutil.which("ffprobe"), "-v", "error", "-show_entries",
                "stream=codec_type:format=duration", "-of", "json", str(base)], capture_output=True,
                text=True, timeout=20)
            self.assertEqual(probe.returncode, 0, probe.stderr)
            import json
            data = json.loads(probe.stdout)
            self.assertTrue(any(x.get("codec_type") == "video" for x in data.get("streams", [])))
            self.assertTrue(any(x.get("codec_type") == "audio" for x in data.get("streams", [])))
            self.assertAlmostEqual(float(data["format"]["duration"]), 3.0, delta=0.4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
