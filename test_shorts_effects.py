"""Phase-2 Shorts effects, safety budgets and offline FFmpeg regression tests."""
from __future__ import annotations
import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import edit_compiler
import fx_library
import shorts_effects

FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
FFPROBE = shutil.which("ffprobe") or "ffprobe"
HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def _make_video(path: Path, seconds: float = 6.0, size: str = "360x640"):
    subprocess.run([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                    f"testsrc2=s={size}:r=24:d={seconds}", "-f", "lavfi", "-i",
                    f"sine=frequency=440:sample_rate=48000:duration={seconds}", "-shortest",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "96k", str(path)], check=True, timeout=60)


class TestPhase2Budgets(unittest.TestCase):
    def test_effect_spacing_and_flash_budget(self):
        rows = [
            {"transform": "flash", "start": .2, "end": .3},
            {"transform": "push", "start": 1.0, "end": 1.5},
            {"transform": "flash", "start": 3.0, "end": 3.1},
            {"transform": "punch_in", "start": 4.0, "end": 4.4},
            {"transform": "flash", "start": 5.3, "end": 5.4},
            {"effect_type": "kinetic_text", "start": 7.2, "end": 8.0},
        ]
        got = shorts_effects.enforce_effect_budgets(rows, 10)
        starts = [x["start"] for x in got]
        self.assertTrue(all(b-a >= 1.5 for a,b in zip(starts, starts[1:])))
        flashes = [x["start"] for x in got if (x.get("transform") or x.get("effect_type")) == "flash"]
        self.assertTrue(all(b-a >= 5 for a,b in zip(flashes, flashes[1:])))
        self.assertFalse(any(a.get("transform")==b.get("transform") and a.get("transform") for a,b in zip(got,got[1:])))

    def test_sfx_spacing_and_runtime_budget(self):
        rows = [{"type": typ, "time": t} for typ,t in [
            ("hit",0), ("pop",1), ("whoosh",2.49), ("ding",2.5), ("glitch",5.1), ("riser",30)]]
        got = shorts_effects.enforce_sfx_spacing(rows, 10, min_gap=2.5, max_events=4)
        ts = [x["time"] for x in got]
        self.assertEqual(ts, [0.0, 2.5, 5.1])
        self.assertTrue(all(b-a >= 2.5 for a,b in zip(ts,ts[1:])))

    def test_unknown_effects_are_never_admitted_by_compiler_budget(self):
        got = shorts_effects.enforce_effect_budgets([
            {"transform":"laser_beam","start":1,"end":2},
            {"effect_type":"kinetic_text","start":2,"end":3}], 5)
        self.assertEqual([x.get("effect_type") for x in got], ["kinetic_text"])

    def test_edit_level_off_overrides_enabled_feature_switches(self):
        self.assertFalse(shorts_effects.shorts_effects_enabled("off", {
            "edit_effects_enabled": True, "edit_sfx_enabled": True}))
        self.assertTrue(shorts_effects.shorts_effects_enabled("pro", {
            "edit_effects_enabled": True, "edit_sfx_enabled": False}))
        self.assertFalse(shorts_effects.shorts_effects_enabled("standard", {
            "edit_effects_enabled": False, "edit_sfx_enabled": False}))


@unittest.skipUnless(HAS_FFMPEG, "FFmpeg and ffprobe required")
class TestAllSynthesizedSfx(unittest.TestCase):
    def test_all_sfx_types_generate_a_valid_cached_stereo_wav(self):
        import sfx_library
        with tempfile.TemporaryDirectory() as td:
            cache = Path(td)
            self.assertEqual(len(sfx_library.SFX_TYPES), 11)
            for kind in sorted(sfx_library.SFX_TYPES):
                with self.subTest(kind=kind):
                    asset = sfx_library.generate_sfx(kind, cache, ffmpeg=FFMPEG)
                    self.assertTrue(asset.is_file())
                    self.assertGreater(asset.stat().st_size, 1000)
                    probe = subprocess.run(
                        [FFPROBE, "-v", "error", "-show_entries", "format=duration:stream=codec_type,sample_rate,channels",
                         "-of", "json", str(asset)], capture_output=True, text=True, timeout=20, check=True)
                    data = json.loads(probe.stdout)
                    streams = data.get("streams", [])
                    audio = next((row for row in streams if row.get("codec_type") == "audio"), None)
                    self.assertIsNotNone(audio)
                    self.assertEqual(int(audio.get("channels", 0)), 2)
                    minimum_duration = 0.05 if kind == "tick" else 0.1
                    self.assertGreater(float((data.get("format") or {}).get("duration") or 0), minimum_duration)
                    self.assertEqual(sfx_library.generate_sfx(kind, cache, ffmpeg=FFMPEG), asset)


class TestPhase2Planning(unittest.TestCase):
    def test_directive_maps_word_timestamps_and_adds_hook_hit(self):
        words = []
        for i in range(40):
            words.append({"index":i,"start":i*.3,"end":i*.3+.22,"text":("R120" if i==8 else f"word{i}"),"beat_id":"0"})
        segment = {"beat_id":"0","vid":"abc","source_start":0.0,"source_end":12.0,
                   "word_start_index":0,"word_end_index":39,"source_date":"2026-10-13"}
        item = {"k":"clip","vid":"abc","s":0.0,"e":12.0}
        directive = {"beats":[{"beat_id":"0","start_word":0,"end_word":39,
            "emphasis_words":[2],"effects":[{"type":"punch_in","at_word":8,"duration":.5,"intensity":1,"reason":"reveal"}],
            "sfx":[]} ]}
        with tempfile.TemporaryDirectory() as td:
            visual,sfx,info=shorts_effects.build_short_effect_events(directive,{"words":words,"segments":[segment]},[item],[12.0],[],
                root=td,run_name="unit",config={"edit_effects_enabled":True,"edit_sfx_enabled":True,"short_auto_visual_changes":True,
                "short_visual_change_interval_seconds":2.6,"edit_hook_protect_seconds_short":1.5},style={},
                fx_library_module=fx_library,edit_compiler_module=edit_compiler)
        self.assertTrue(any(x.get("transform")=="punch_in" and abs(x["start"]-2.4)<.01 for x in visual))
        self.assertTrue(any(x.get("label")=="short hook kinetic text" for x in visual))
        self.assertTrue(any(x.get("type")=="hit" and x["time"]<1.5 for x in sfx))
        self.assertGreaterEqual(info["planned_effects"],2)
        self.assertTrue(all(b["start"]-a["start"] >= 1.5 for a,b in zip(visual,visual[1:])))

    def test_empty_directive_keeps_stable_framing_and_fallback_hit(self):
        item = {"k":"clip", "vid":"abc", "s":0.0, "e":8.0}
        with tempfile.TemporaryDirectory() as td:
            visual, sfx, info = shorts_effects.build_short_effect_events(
                {"beats":[]}, {"words":[], "segments":[]}, [item], [8.0], [],
                root=td, run_name="no_directive",
                config={"edit_effects_enabled":True, "edit_sfx_enabled":True, "short_auto_visual_changes":True},
                style={}, fx_library_module=fx_library, edit_compiler_module=edit_compiler)
        self.assertEqual(visual, [], 'No transcript-linked story cue authorizes camera movement')
        self.assertTrue(any(e.get("reason") == "automatic_fallback_hook" for e in sfx))
        self.assertEqual(info["planned_effects"], 0)

    def test_reveal_lead_in_drops_sfx_but_does_not_mutate_visual_or_speech(self):
        item = {"k":"clip", "vid":"abc", "s":0.0, "e":8.0}
        words = [{"index":i,"start":i*.2,"end":i*.2+.15,"text":f"word{i}","beat_id":"0"} for i in range(40)]
        seg = {"beat_id":"0","vid":"abc","source_start":0.0,"source_end":8.0,"word_start_index":0,"word_end_index":39}
        directive = {"beats":[{"beat_id":"0","start_word":0,"end_word":39,
                    "effects":[{"type":"push","at_word":15,"duration":.5,"intensity":1,"reason":"reveal"}],
                    "sfx":[{"type":"pop","at_word":14},{"type":"hit","at_word":15}]}]}
        with tempfile.TemporaryDirectory() as td:
            visual,sfx,_info=shorts_effects.build_short_effect_events(directive,{"words":words,"segments":[seg]},[item],[8],[],
                root=td,run_name="reveal",config={"edit_effects_enabled":True,"edit_sfx_enabled":True,
                "short_auto_visual_changes":False,"edit_hook_protect_seconds_short":1.5},style={},
                fx_library_module=fx_library,edit_compiler_module=edit_compiler)
        reveal = next(e["start"] for e in visual if e.get("reason") == "reveal")
        self.assertFalse(any(reveal-.30 <= float(e["time"]) < reveal for e in sfx))

    def test_loop_friendly_ending_echoes_only_the_exact_opening_transcript(self):
        words = [{"index": i, "start": i*.3, "end": i*.3+.22, "text": f"word{i}", "beat_id": "0"}
                 for i in range(40)]
        segment = {"beat_id": "0", "vid": "abc", "source_start": 0.0, "source_end": 12.0,
                   "word_start_index": 0, "word_end_index": 39}
        item = {"k": "clip", "vid": "abc", "s": 0.0, "e": 12.0}
        directive = {"beats": [{"beat_id": "0", "start_word": 0, "end_word": 39,
            "effects": [{"type": "punch_in", "at_word": 8, "duration": .5, "intensity": 1, "reason": "reveal"}],
            "sfx": []}]}
        with tempfile.TemporaryDirectory() as td:
            visual, _sfx, _info = shorts_effects.build_short_effect_events(
                directive, {"words": words, "segments": [segment]}, [item], [12.0], [],
                root=td, run_name="loop", config={"edit_effects_enabled": True, "edit_sfx_enabled": False,
                "short_auto_visual_changes": False, "short_loop_friendly_ending": True}, style={},
                fx_library_module=fx_library, edit_compiler_module=edit_compiler)
            echo = next(event for event in visual if event.get("label") == "loop-friendly hook echo")
            self.assertGreaterEqual(echo["start"], 10.0)
            self.assertLessEqual(echo["end"], 12.0)
            self.assertTrue(Path(echo["png"]).is_file())

    def test_generic_emphasis_does_not_authorize_camera_motion(self):
        words = [{'index': i, 'start': i*.3, 'end': i*.3+.2, 'text': f'word{i}', 'beat_id': '0'} for i in range(40)]
        segment = {'beat_id': '0', 'vid': 'abc', 'source_start': 0, 'source_end': 12,
                   'word_start_index': 0, 'word_end_index': 39}
        directive = {'beats': [{'beat_id': '0', 'start_word': 0, 'end_word': 39,
            'effects': [{'type': 'punch_in', 'at_word': 8, 'duration': .5, 'intensity': 1, 'reason': 'emphasis'}]}]}
        with tempfile.TemporaryDirectory() as td:
            visual, _, _ = shorts_effects.build_short_effect_events(directive, {'words': words, 'segments': [segment]},
                [{'k': 'clip', 'vid': 'abc', 's': 0, 'e': 12}], [12], [], root=td, run_name='generic',
                config={'edit_effects_enabled': True}, style={}, fx_library_module=fx_library, edit_compiler_module=edit_compiler)
        self.assertFalse(any(e.get('transform') in {'push', 'punch_in', 'shake', 'freeze_zoom'} for e in visual))

    def test_sfx_switch_off_means_no_sfx(self):
        words=[{"index":0,"start":0.0,"end":.2,"text":"hello","beat_id":"0"}]
        seg={"beat_id":"0","vid":"abc","source_start":0,"source_end":2,"word_start_index":0,"word_end_index":0}
        item={"k":"clip","vid":"abc","s":0,"e":2}
        directive={"beats":[{"beat_id":"0","start_word":0,"end_word":0,"sfx":[{"type":"hit","at_word":0}]}]}
        with tempfile.TemporaryDirectory() as td:
            _v,sfx,_info=shorts_effects.build_short_effect_events(directive,{"words":words,"segments":[seg]},[item],[2],[],
                root=td,run_name="off",config={"edit_effects_enabled":False,"edit_sfx_enabled":False},style={},
                fx_library_module=fx_library,edit_compiler_module=edit_compiler)
        self.assertEqual(sfx,[])


@unittest.skipUnless(HAS_FFMPEG, "FFmpeg and ffprobe required")
class TestRealFFmpegShortsEffects(unittest.TestCase):
    def test_every_effect_renders_and_sfx_mix_keeps_media_intact(self):
        with tempfile.TemporaryDirectory() as td:
            result=shorts_effects.render_effect_preview(Path(td)/"out"/"edit_preview",ffmpeg=FFMPEG,ffprobe=FFPROBE,
                fx_library_module=fx_library,edit_compiler_module=edit_compiler,style=fx_library.load_style(
                    Path(__file__).resolve().parent/"style.json"))
            self.assertTrue(Path(result["video"]).is_file())
            self.assertTrue(Path(result["contact_sheet"]).is_file())
            self.assertEqual(result["visual_effects"]["applied"],13)
            self.assertEqual(len(result["effect_types"]),13)
            self.assertEqual(result["sfx"]["status"],"pass")
            self.assertEqual(result["sfx"]["applied"],7)
            probe=subprocess.run([FFPROBE,"-v","error","-show_entries","format=duration:stream=codec_type","-of","json",result["video"]],
                                 capture_output=True,text=True,timeout=20,check=True)
            data=json.loads(probe.stdout)
            self.assertTrue(any(x.get("codec_type")=="video" for x in data["streams"]))
            self.assertTrue(any(x.get("codec_type")=="audio" for x in data["streams"]))
            self.assertAlmostEqual(float(data["format"]["duration"]),20.0,delta=.35)

    def test_failed_overlay_preserves_original_file(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"input.mp4"; _make_video(path,3)
            before=hashlib.sha256(path.read_bytes()).hexdigest()
            result=edit_compiler.overlay_events(path,[{"transform":"punch_in","start":1,"end":1.5,"hook_guard_seconds":0}],
                ffmpeg=str(Path(td)/"missing-ffmpeg.exe"),ffprobe=FFPROBE,kind="short",preset="ultrafast")
            after=hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(before,after)
            self.assertIn(result["status"],{"fallback","skipped"})

    def test_sfx_mix_failure_preserves_original_file(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"input.mp4"; _make_video(path,3)
            before=hashlib.sha256(path.read_bytes()).hexdigest()
            result=shorts_effects.apply_sfx_mix(path,[{"type":"hit","time":.3}],root=td,cache_dir=Path(td)/"sfx",
                ffmpeg=str(Path(td)/"missing-ffmpeg.exe"),ffprobe=FFPROBE,config={"qa_sfx_loudness_enabled": False})
            after=hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(before,after)
            self.assertIn(result["status"],{"fallback","skipped"})


if __name__=="__main__": unittest.main(verbosity=2)
