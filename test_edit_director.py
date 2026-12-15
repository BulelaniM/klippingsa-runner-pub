"""Phase-1 Edit Director validation, placement, fallback and FFmpeg smoke tests."""
from __future__ import annotations
import hashlib
import json
import random
import shutil
import subprocess
import tempfile
import unittest
import sys
from unittest import mock
from pathlib import Path

import edit_compiler
import edit_director
import entity_assets
import fx_library
import sfx_library

FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
FFPROBE = shutil.which("ffprobe") or "ffprobe"


def words(n=24):
    out=[]
    for i in range(n):
        start=i*0.32
        token=f"word{i}"
        if i in {7, 15, 23}: token += "."
        out.append({"index":i,"text":token,"start":start,"end":start+0.25,"timeline_time":start,"beat_id":"0"})
    return out


class TestDirectiveValidation(unittest.TestCase):
    def test_format_level_defaults_and_overrides(self):
        self.assertEqual(edit_director.level_for_format({}, "long"), "standard")
        self.assertEqual(edit_director.level_for_format({}, "short"), "pro")
        self.assertEqual(edit_director.level_for_format({"edit_level": "off"}, "short"), "off")
        self.assertEqual(edit_director.level_for_format({"edit_level": "light", "edit_level_short": "pro"}, "short"), "pro")

    def test_snap_time_within_40ms_only(self):
        ws=[{"start":1.0,"end":1.2},{"start":1.4,"end":1.6}]
        self.assertEqual(edit_director.snap_time_to_word_boundary(1.03, ws), 1.0)
        self.assertIsNone(edit_director.snap_time_to_word_boundary(1.05, ws))

    def test_unknown_effect_and_entity_types_are_dropped(self):
        ws=words()
        seg=[{"beat_id":"0","word_start_index":0,"word_end_index":23}]
        raw={"beats":[{"beat_id":"0","start_word":0,"end_word":23,
            "entities":[{"name":"word3","type":"alien","first_mention_word":3,"importance":5}],
            "effects":[{"type":"laser_beam","at_word":4,"duration":0.5,"intensity":2,"reason":"reveal"}],
            "sfx":[{"type":"laser","at_word":4}],"cards":[{"type":"unknown_card","text":"hello"}]}]}
        got=edit_director.validate_directive(raw,ws,seg,"long",level="pro")
        self.assertEqual(got["beats"][0]["entities"],[])
        self.assertEqual(got["beats"][0]["effects"],[])
        self.assertEqual(got["beats"][0]["sfx"],[])
        self.assertEqual(got["beats"][0]["cards"],[])

    def test_effect_budget_reason_and_no_repeated_type(self):
        ws=words(80)
        seg=[{"beat_id":"0","word_start_index":0,"word_end_index":79}]
        effects=[]
        for idx,typ in [(1,"push"),(8,"push"),(40,"flash"),(42,"shake")]:
            effects.append({"type":typ,"at_word":idx,"duration":0.6,"intensity":2,"reason":"emphasis"})
        raw={"beats":[{"beat_id":"0","start_word":0,"end_word":79,"effects":effects}]}
        got=edit_director.validate_directive(raw,ws,seg,"short",level="pro")
        accepted=got["beats"][0]["effects"]
        self.assertTrue(all(x["reason"] for x in accepted))
        self.assertFalse(any(a["type"]==b["type"] for a,b in zip(accepted,accepted[1:])))
        times=[ws[x["at_word"]]["timeline_time"] for x in accepted]
        self.assertTrue(all(b-a >= 1.5 for a,b in zip(times,times[1:])))

    def test_sfx_spacing_applies_across_beats(self):
        ws=words(24)
        seg=[{"beat_id":"0","word_start_index":0,"word_end_index":11},
             {"beat_id":"1","word_start_index":12,"word_end_index":23}]
        for w in ws[12:]: w["beat_id"]="1"
        raw={"beats":[
            {"beat_id":"0","start_word":0,"end_word":11,"sfx":[{"type":"whoosh","at_word":3},{"type":"hit","at_word":7}]},
            {"beat_id":"1","start_word":12,"end_word":23,"sfx":[{"type":"ding","at_word":13},{"type":"pop","at_word":22}]},
        ]}
        got=edit_director.validate_directive(raw,ws,seg,"short",level="pro")
        accepted=[x for b in got["beats"] for x in b["sfx"]]
        ts=sorted(ws[x["at_word"]]["timeline_time"] for x in accepted)
        self.assertTrue(all(b-a >= 2.5 for a,b in zip(ts,ts[1:])))


class TestPlacementProperties(unittest.TestCase):
    def test_random_face_boxes_never_overlap_selected_placement(self):
        rng=random.Random(72025)
        for kind,fw,fh in [("long",1920,1080),("short",1080,1920)]:
            for _ in range(180):
                face_samples=[]
                for _sample in range(rng.randint(1,8)):
                    face_samples.append([(rng.randint(0,fw-80),rng.randint(0,fh-80),rng.randint(40,100),rng.randint(40,100))
                                         for _ in range(rng.randint(0,3))])
                chosen=edit_compiler.choose_placement(face_samples,fw,fh,kind,int(fw*(0.22 if kind=="long" else 0.30)),
                    int(fw*(0.22 if kind=="long" else 0.30)/1.6),detector_available=True)
                if chosen:
                    self.assertTrue(all(not edit_compiler.intersects(chosen["rect"],face,margin=0.10)
                                        for sample in face_samples for face in sample))
                    x,y,w,h=chosen["rect"]
                    self.assertGreaterEqual(x,0); self.assertGreaterEqual(y,0)
                    self.assertLessEqual(x+w,fw); self.assertLessEqual(y+h,fh)
                    if kind=="short":
                        self.assertLessEqual(x+w,fw*0.86+1)
                        self.assertLessEqual(y+h,fh*0.78+1)

    def test_no_detector_means_no_guess(self):
        self.assertIsNone(edit_compiler.choose_placement([],1920,1080,"long",500,300,detector_available=False))

    def test_missing_asset_is_nameplate_only_for_private_person(self):
        with tempfile.TemporaryDirectory() as td:
            result=entity_assets.resolve_entity_asset({"name":"Private Test Person","type":"person","public_status":"private"},td,
                opener=lambda *a,**k: (_ for _ in ()).throw(AssertionError("network must not be used")))
            self.assertEqual(result["kind"],"nameplate")
            self.assertIsNone(result["path"])

    def test_transparent_card_render(self):
        with tempfile.TemporaryDirectory() as td:
            out=fx_library.render_pullup_card(Path(td)/"card.png",label="Test Name",role="Speaker")
            from PIL import Image
            with Image.open(out) as im:
                self.assertEqual(im.mode,"RGBA")
                self.assertGreater(im.getchannel("A").getextrema()[1],0)
                self.assertEqual(im.getchannel("A").getextrema()[0],0)

    def test_online_video_requires_exact_name_and_public_video_url(self):
        rows = [
            {"title":"Minnie Dlamini Interview: Wedding Cost Claim", "id":"vid001", "ie_key":"Youtube",
             "duration":120, "channel":"Channel A", "channel_id":"A"},
            {"title":"Random celebrity wedding story", "id":"vid002", "ie_key":"Youtube",
             "duration":90, "channel":"Channel B", "channel_id":"B"},
        ]
        chosen = entity_assets._select_video_candidate(rows, {"name":"Minnie Dlamini", "type":"person", "public_status":"public"})
        self.assertIsNotNone(chosen)
        self.assertIn("youtube.com/watch", chosen["webpage_url"])
        self.assertIsNone(entity_assets._select_video_candidate(rows, {"name":"Private Test Person", "type":"person", "public_status":"private"}))

    def test_unknown_person_needs_independent_exact_video_matches(self):
        one = [{"title":"Local Creator Name Interview", "id":"one", "ie_key":"Youtube", "duration":90, "channel":"Channel A", "channel_id":"A"}]
        two = one + [{"title":"Local Creator Name Full Podcast", "id":"two", "ie_key":"Youtube", "duration":100, "channel":"Channel B", "channel_id":"B"}]
        person = {"name":"Local Creator Name", "type":"person", "public_status":"unknown"}
        self.assertIsNone(entity_assets._select_video_candidate(one, person))
        self.assertIsNotNone(entity_assets._select_video_candidate(two, person))

    def test_video_source_credits_are_separated_from_wikimedia(self):
        desc = entity_assets.append_attributions("Story description", [
            "Minnie Dlamini: Artist; CC BY-SA 4.0; https://commons.wikimedia.org/wiki/File:Example",
            'Minnie Dlamini: frame from "Interview" by Channel A; reuse license not verified; https://www.youtube.com/watch?v=abc123',
        ])
        self.assertIn("Wikimedia Commons", desc)
        self.assertIn("Source-video stills", desc)
        self.assertIn("youtube.com/watch?v=abc123", desc)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_public_video_search_extracts_and_caches_a_frame(self):
        real_run = subprocess.run
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            entries = {"_type":"playlist", "entries":[{"title":"Unit Test Brand Product Demo",
                "id":"unitVideo123", "ie_key":"Youtube", "duration":60, "channel":"Unit Channel",
                "channel_id":"UC-unit"}]}
            detail = {"id":"unitVideo123", "title":"Unit Test Brand Product Demo", "duration":60,
                      "channel":"Unit Channel", "license":"reuse license not verified",
                      "webpage_url":"https://www.youtube.com/watch?v=unitVideo123"}
            def fake_run(cmd, **kwargs):
                args = [str(x) for x in cmd]
                if any(x.startswith("ytsearch") for x in args):
                    return subprocess.CompletedProcess(cmd, 0, json.dumps(entries), "")
                if "--download-sections" in args:
                    output_tmpl = Path(args[args.index("-o")+1].replace("%(ext)s", "mp4"))
                    output_tmpl.parent.mkdir(parents=True, exist_ok=True)
                    real_run([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                              "testsrc2=s=640x360:r=15:d=8", "-t", "8", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                              str(output_tmpl)], check=True, timeout=20)
                    return subprocess.CompletedProcess(cmd, 0, "download ok", "")
                if "--dump-single-json" in args and "youtube.com/watch" in args[-1]:
                    return subprocess.CompletedProcess(cmd, 0, json.dumps(detail), "")
                return real_run(cmd, **kwargs)
            with mock.patch.object(entity_assets.subprocess, "run", side_effect=fake_run):
                result = entity_assets.public_video_frame_asset(
                    {"name":"Unit Test Brand", "type":"brand", "public_status":"public"}, root,
                    query="Unit Test Brand Product Demo", cache_dir=root/"cache", yt_dlp=sys.executable, ffmpeg=FFMPEG)
            self.assertIsNotNone(result)
            self.assertTrue(Path(result["path"]).is_file())
            self.assertEqual(result["source"], "public_video_frame")
            self.assertIn("unitVideo123", result["source_url"])
            self.assertTrue(result["credit"])
            with mock.patch.object(entity_assets.subprocess, "run", side_effect=AssertionError("cache should avoid network")):
                cached = entity_assets.public_video_frame_asset(
                    {"name":"Unit Test Brand", "type":"brand", "public_status":"public"}, root,
                    query="Unit Test Brand Product Demo", cache_dir=root/"cache", yt_dlp=sys.executable, ffmpeg=FFMPEG)
            self.assertEqual(cached["path"], result["path"])


class TestBotDirectorIntegration(unittest.TestCase):
    def test_one_cached_director_request_per_output(self):
        import bot
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); (root/"work/cache").mkdir(parents=True); (root/"work/runs/tmp").mkdir(parents=True); (root/"out").mkdir()
            source=root/"source.mp4"; source.write_bytes(b"fixture-source")
            old={"ROOT":bot.ROOT,"CACHE":bot.CACHE,"RUN":bot.RUN,"OUT":bot.OUT,
                 "download":bot.download,"captions":bot.captions,"ask":bot.ask,
                 "word_provider":bot._edit_word_provider,"vision":bot.editorial_vision,"cfg":dict(bot.CFG)}
            try:
                bot.ROOT=root; bot.CACHE=root/"work/cache"; bot.RUN=root/"work/runs/tmp"; bot.OUT=root/"out"
                bot.download=lambda vid: source
                bot.captions=lambda vid: [[0.0,4.0,"Today Minnie Dlamini discusses the wedding cost claim."]]
                rows=["Today","Minnie","Dlamini","discusses","the","wedding","cost","claim."]
                bot._edit_word_provider=lambda vid,path,lines: {"quality":"word_aligned","words":[
                    {"start":i*0.45,"end":i*0.45+0.3,"text":token,"estimated":False} for i,token in enumerate(rows)]}
                bot.editorial_vision=None
                calls=[]
                def fake_ask(prompt,system=None,schema=None,retries=5,**kwargs):
                    calls.append((prompt,system,schema))
                    return json.dumps({"beats":[{"beat_id":"0","start_word":0,"end_word":7,
                        "entities":[{"name":"Minnie Dlamini","type":"person","label":"Minnie Dlamini",
                            "role":"Public figure","image_query":"Minnie Dlamini","importance":5,
                            "first_mention_word":1,"public_status":"unknown"}],"effects":[],"sfx":[],"cards":[]}]})
                bot.ask=fake_ask
                bot.CFG.update({"edit_director_enabled":True,"edit_entity_max_per_output":3,"edit_word_alignment_max_minutes":45})
                item={"k":"clip","vid":"fixture","s":0.0,"e":4.0,"text":"Today Minnie Dlamini discusses the wedding cost claim."}
                first=bot._prepare_edit_directive([item],"long","fixture_output")
                second=bot._prepare_edit_directive([item],"long","fixture_output")
                self.assertEqual(len(calls),1)
                self.assertEqual(len(first["directive"]["beats"][0]["entities"]),1)
                self.assertEqual(second["cache_key"],first["cache_key"])
                self.assertIsNotNone(calls[0][2])
            finally:
                bot.ROOT,bot.CACHE,bot.RUN,bot.OUT=old["ROOT"],old["CACHE"],old["RUN"],old["OUT"]
                bot.download,bot.captions,bot.ask=old["download"],old["captions"],old["ask"]
                bot._edit_word_provider=old["word_provider"]; bot.editorial_vision=old["vision"]
                bot.CFG.clear(); bot.CFG.update(old["cfg"])


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg/ffprobe required")
class TestSyntheticFFmpeg(unittest.TestCase):
    def test_real_overlay_render_keeps_audio_video_and_duration(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); video=root/"base.mp4"; card=root/"card.png"
            subprocess.run([FFMPEG,"-y","-hide_banner","-loglevel","error","-f","lavfi","-i",
                "color=c=0x20242b:s=640x360:r=30:d=6","-f","lavfi","-i",
                "sine=frequency=440:sample_rate=48000:duration=6","-shortest","-c:v","libx264","-preset","ultrafast",
                "-pix_fmt","yuv420p","-c:a","aac",str(video)],check=True,timeout=40)
            fx_library.render_pullup_card(card,label="SYNTHETIC PERSON",role="PUBLIC FIGURE",width=240,height=150)
            result=edit_compiler.overlay_events(video,[{"png":str(card),"start":2,"end":4.5,"label":"test","hook_guard_seconds":0}],
                ffmpeg=FFMPEG,ffprobe=FFPROBE,kind="long",crf=24,preset="ultrafast")
            self.assertEqual(result["status"],"pass",result)
            probe=json.loads(subprocess.check_output([FFPROBE,"-v","error","-show_entries","stream=codec_type:format=duration","-of","json",str(video)],text=True))
            self.assertEqual({x["codec_type"] for x in probe["streams"]},{"video","audio"})
            self.assertAlmostEqual(float(probe["format"]["duration"]),6.0,delta=0.1)

    def test_preview_can_use_geometry_only_when_detector_missing_but_production_skips(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); video=root/"base.mp4"; card=root/"card.png"
            subprocess.run([FFMPEG,"-y","-hide_banner","-loglevel","error","-f","lavfi","-i",
                "color=c=0x20242b:s=640x360:r=15:d=3","-f","lavfi","-i","sine=frequency=440:duration=3",
                "-shortest","-c:v","libx264","-preset","ultrafast","-pix_fmt","yuv420p","-c:a","aac",str(video)],
                check=True,timeout=30)
            fx_library.render_pullup_card(card,label="SYNTHETIC PREVIEW",role="NO REAL SUBJECT",width=240,height=130)
            event={"png":str(card),"start":0.5,"end":2.4,"label":"preview card","hook_guard_seconds":0}
            unavailable={"available":False,"width":640,"height":360,"samples":[],"reason":"mock detector unavailable"}
            with mock.patch.object(edit_compiler,"sample_face_boxes",return_value=unavailable):
                production=edit_compiler.overlay_events(video,[event],ffmpeg=FFMPEG,ffprobe=FFPROBE,
                    kind="long",crf=25,preset="ultrafast")
                self.assertEqual(production["status"],"skipped")
                self.assertIn("mock detector unavailable",production["details"][0]["diagnostic"])
                self.assertEqual(production["geometric_only_events"],0)
                preview=edit_compiler.overlay_events(video,[event],ffmpeg=FFMPEG,ffprobe=FFPROBE,
                    kind="long",crf=25,preset="ultrafast",allow_unverified_placement=True)
            self.assertEqual(preview["status"],"pass",preview)
            self.assertEqual(preview["applied"],1)
            self.assertEqual(preview["placement_mode"],"synthetic_preview_geometry_fallback")
            self.assertEqual(preview["geometric_only_events"],1)
            self.assertFalse(preview["events"][0]["face_overlap_verified"])
            self.assertEqual(preview["events"][0]["placement_basis"],"synthetic_preview_geometry_only")

    def test_failed_overlay_preserves_original_file(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); video=root/"base.mp4"
            subprocess.run([FFMPEG,"-y","-hide_banner","-loglevel","error","-f","lavfi","-i",
                "color=c=black:s=320x180:r=15:d=2","-f","lavfi","-i","sine=duration=2","-shortest",
                "-c:v","libx264","-preset","ultrafast","-c:a","aac",str(video)],check=True,timeout=30)
            before=hashlib.sha256(video.read_bytes()).hexdigest()
            result=edit_compiler.overlay_events(video,[{"png":str(root/"missing.png"),"start":0.5,"end":1.5,"label":"missing","hook_guard_seconds":0}],
                ffmpeg=FFMPEG,ffprobe=FFPROBE)
            after=hashlib.sha256(video.read_bytes()).hexdigest()
            self.assertEqual(result["status"],"skipped")
            self.assertEqual(before,after)

    def test_overlay_failure_retries_then_preserves_original(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); video=root/"base.mp4"; card=root/"card.png"
            subprocess.run([FFMPEG,"-y","-hide_banner","-loglevel","error","-f","lavfi","-i",
                "color=c=black:s=320x180:r=15:d=2","-f","lavfi","-i","sine=duration=2","-shortest",
                "-c:v","libx264","-preset","ultrafast","-c:a","aac",str(video)],check=True,timeout=30)
            fx_library.render_pullup_card(card,label="RETRY",width=180,height=110)
            before=hashlib.sha256(video.read_bytes()).hexdigest()
            result=edit_compiler.overlay_events(video,[{"png":str(card),"start":0.5,"end":1.5,"label":"bad-tool","hook_guard_seconds":0}],
                ffmpeg=str(root/"missing_ffmpeg.exe"),ffprobe=FFPROBE)
            self.assertEqual(result["status"],"fallback")
            self.assertEqual(hashlib.sha256(video.read_bytes()).hexdigest(),before)

    def test_sfx_library_generates_all_ten_without_downloads(self):
        with tempfile.TemporaryDirectory() as td:
            for typ in sorted(sfx_library.SFX_TYPES):
                path=sfx_library.generate_sfx(typ,td,ffmpeg=FFMPEG)
                self.assertTrue(path.is_file(),typ)
                self.assertGreater(path.stat().st_size,1000,typ)


if __name__ == "__main__":
    unittest.main(verbosity=2)
