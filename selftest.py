#!/usr/bin/env python3
"""
Offline self-test: builds synthetic videos + captions, fakes Gemini/yt-dlp, and runs the REAL
pipeline (anchoring, ordering, review, ffmpeg rendering, chapters, thumbnail).
Needs only ffmpeg. No internet, no API keys.     python selftest.py
"""
import json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="sabot_test_"))
os.environ["SA_BOT_ROOT"] = str(TMP)
for f in ("bot.py",):
    shutil.copy(HERE / f, TMP / f)
for exe in ("ffmpeg.exe", "yt-dlp.exe"):
    if (HERE / exe).exists():
        shutil.copy(HERE / exe, TMP / exe)
(TMP / "config.json").write_text(json.dumps({"upload": False, "gemini_api_key": "x"}))
sys.path.insert(0, str(TMP))
import types  # offline stand-in for edge-tts (the real one needs internet)
_ff = str(TMP / "ffmpeg.exe") if (TMP / "ffmpeg.exe").exists() else "ffmpeg"
_stub = types.ModuleType("edge_tts")


class _Communicate:
    def __init__(self, text, voice):
        pass

    async def save(self, path):
        subprocess.run([_ff, "-y", "-f", "lavfi", "-i", "sine=f=300:d=2", "-ar", "24000", "-ac", "1", str(path)], capture_output=True)


_stub.Communicate = _Communicate
sys.modules["edge_tts"] = _stub
import bot  # noqa: E402

FF = bot.exe("ffmpeg")
A, B = "AAAAAAAAAAA", "BBBBBBBBBBB"
for vid, size in ((A, "640x360"), (B, "360x640")):  # one landscape, one portrait source
    bot.run([FF, "-y", "-f", "lavfi", "-i", f"testsrc=s={size}:r=10:d=100", "-f", "lavfi", "-i", "sine=f=440:d=100",
             "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", bot.CACHE / f"{vid}.mp4"])
CAPS = {v: [[4.0 * i, 4.0 * i + 3.8, f"line {i} of {v[0]} says something about topic alpha"] for i in range(25)] for v in (A, B)}
META = [{"id": A, "date": "20261005", "duration": 100, "channel": "ChanA", "views": 9000, "title": "Original clip"},
        {"id": B, "date": "20261007", "duration": 100, "channel": "ChanB", "views": 5000, "title": "The response"}]


def mom(vid, s, e, q, eq, order, imp, role, ps=None):
    return {"id": vid, "start": s, "end": e, "quote": q, "end_quote": eq, "punch_start": ps or s + 2, "punch_end": (ps or s + 2) + 5,
            "who": "Speaker " + vid[0], "summary": f"Speaker {vid[0]} says something at {s}", "when": "day " + str(order),
            "event_order": order, "importance": imp, "role": role}


MOMENTS = {"moments": [
    mom("V1", 17, 29, "line 4 of A says something", "line 6 of A says something about topic", 7, 6, "escalation"),  # misaligned
    mom(A, 40, 52, "line 10 of A says something", "line 12 of A says something about topic", 6, 9, "escalation"),  # order flipped
    mom(A, 8, 20, "line 2 of A says something", "line 4 of A says something about topic", 1, 5, "setup"),
    mom("V2", 10, 22, "line 3 of B says something", "line 5 of B says something about topic", 3, 8, "response"),
    mom(B, 50, 60, "line 13 of B says something", "line 14 of B says something about topic", 4, 7, "aftermath"),
    mom(B, 52, 62, "line 13 of B says something", "line 15 of B says something about topic", 5, 3, "aftermath"),  # overlap dupe
    mom("ZZZZZZZZZZZ", 1, 9, "nothing", "nothing", 2, 9, "setup"),  # hallucinated video
    mom(A, 70, 82, "line 17 of A says something", "line 19 of A says something about topic", 8, 4, "aftermath"),
]}
LOG = {"reorder_applied": None}


def fake_ask(prompt, system=None, search=False, schema=None, **kw):
    if search:
        return json.dumps({"topic": "Test drama", "summary": "Two people disagree publicly.", "queries": ["test drama"]})
    if system == bot.TRIAGE_SYS:
        return json.dumps([{"id": A, "role": "primary"}, {"id": B, "role": "response"}, {"id": "CCCCCCCCCCC", "role": "irrelevant"}])
    if system == bot.MOMENTS_SYS:
        return json.dumps(MOMENTS)
    mids = re.findall(r"^(m\d+) \|", prompt, re.M)
    if system == bot.SCRIPT_SYS:
        return json.dumps({"title_long": "The full story", "title_short": "Wait for it", "description_long": "A. B.",
                           "description_short": "A.", "tags": ["drama", "test"], "thumb_text": "He said WHAT", "intro_long": "Here is the story",
                           "outro_long": "What happens next?", "intro_short": "How it started", "outro_short": "Part 2?",
                           "cards": [{"mid": m, "long_card": f"Card for {m}", "short_card": f"Short {m}", "chapter": f"Chapter {m}"}
                                     for m in mids[:-1]]})  # last mid deliberately missing -> fallback card
    if system == bot.REVIEW_SYS:
        LOG["review_mids"] = mids
        swapped = mids[:]
        swapped[0], swapped[1] = swapped[1], swapped[0]
        return json.dumps({"coherent": False, "reordered": swapped,
                           "issues": [{"mid": mids[2], "problem": "overstated", "action": "rewrite", "new_card": "Rewritten neutral card"}]})
    raise AssertionError("unexpected prompt")


bot.ask = fake_ask
bot.search_meta = lambda q, **kw: META
bot.fetch_meta = lambda ids: META
bot.video_info = lambda vid: None
bot.captions = lambda vid: CAPS.get(vid)
bot.download = lambda vid: bot.CACHE / f"{vid}.mp4"
real_run = bot.run


def run_wrapper(cmd, check=True, full=False):
    if "--update-to" in [str(c) for c in cmd]:
        return ""
    return real_run(cmd, check=check, full=full)


bot.run = run_wrapper
bot.cycle()

fails = []
def expect(cond, msg):
    print(("PASS  " if cond else "FAIL  ") + msg)
    if not cond:
        fails.append(msg)

meta_f = next(bot.OUT.glob("*_meta.json"), None)
expect(meta_f is not None, "pipeline produced meta/plan file")
if meta_f:
    d = json.loads(meta_f.read_text())
    plan, meta = d["plan"], d["meta"]
    ms = json.loads(next((TMP / "work" / "runs").rglob("moments.json")).read_text())
    expect(len(ms) == 6, f"hallucinated + duplicate moments dropped (6 kept, got {len(ms)})")
    a_ms = sorted((m for m in ms if m["vid"] == A), key=lambda m: m["s"])
    expect([m["order"] for m in a_ms] == sorted(m["order"] for m in a_ms), "within-video order follows the video timeline")
    expect(all(abs(m["s"] % 4) < 0.01 for m in ms), "clip starts snapped to caption boundaries")
    expect(any(abs(m["s"] - 16.0) < 0.01 and abs(m["e"] - 27.8) < 0.01 for m in ms), "misaligned Gemini times re-anchored via quotes (16.0-27.8)")
    clips_long = [i for i in plan["long"] if i["k"] == "clip"]
    expect(len(clips_long) >= 6, f"long plan has clips ({len(clips_long)})")
    cards = [i["text"] for i in plan["long"] if i["k"] == "card"]
    expect("Rewritten neutral card" in cards, "review rewrite applied")
    expect(any(c.startswith("Card for") for c in cards), "script cards present")
    first_order = LOG["review_mids"][1]
    body = [i for i in plan["long"][2:] if i["k"] == "clip"]
    expect(body[0]["s"] == next(m for m in ms if m["mid"] == first_order)["s"], "review reorder applied")
    expect(meta["long"]["description"].count("\n0:00 Intro") == 1 or "0:00 Intro" in meta["long"]["description"], "chapters in long description")
    expect("#Shorts" in meta["short"]["description"], "#Shorts tag in short description")
for kind, (w, h, lo, hi) in {"long": (1920, 1080, 40, 400), "short": (1080, 1920, 15, 62)}.items():
    f = next(bot.OUT.glob(f"*_{kind}.mp4"), None)
    expect(f is not None, f"{kind} video rendered")
    if f:
        o = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-show_entries",
                            "format=duration", "-of", "json", str(f)], capture_output=True, text=True).stdout
        j = json.loads(o)
        dur = float(j["format"]["duration"])
        expect((j["streams"][0]["width"], j["streams"][0]["height"]) == (w, h), f"{kind} resolution {w}x{h}")
        expect(lo <= dur <= hi, f"{kind} duration {dur:.0f}s within {lo}-{hi}s")
expect(next(bot.OUT.glob("*_thumb.jpg"), None) is not None, "thumbnail created")
expect(bot.state()["topics"] == ["Test drama"] and bot.state()["current_run"] is None, "state updated, run closed")
print("\nSELFTEST PASSED" if not fails else f"\nSELFTEST FAILED: {fails}")
shutil.rmtree(TMP, ignore_errors=True) if not fails else print("kept", TMP)
sys.exit(1 if fails else 0)
