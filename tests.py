"""Run: python tests.py   (needs ffmpeg + ffprobe on PATH; no models, no network)."""
import json, os, random, shutil, subprocess, tempfile, datetime
from clipper import config as C, candidates, scoring, captions, crop_path, llm_chain, render, gate, face_track, pipeline

FILL = "market council budget family road school water power police street letter money story night truth answer".split()
HOOKS = ["Here's the thing, nobody told you the real number.", "What if the tender was never advertised?",
         "But the commission heard R4 million went missing in Gauteng.", "The truth is the municipality lied again."]

def synth_words(total_s=90.0, seed=1):
    rnd = random.Random(seed); t = 0.5; words = []; k = 0
    while t < total_s - 6:
        text = HOOKS[k % len(HOOKS)] if k % 3 == 0 else " ".join(rnd.choice(FILL) for _ in range(rnd.randint(9, 14))).capitalize() + "."
        if k % 7 == 3: text = "And " + text[0].lower() + text[1:]
        toks = text.split()
        for tok in toks:
            d = rnd.uniform(0.28, 0.42)
            words.append({"word": tok, "start": round(t, 3), "end": round(t + d, 3)}); t += d + 0.02
        t += 0.35; k += 1
    return words

def test_candidates():
    w = synth_words(); sents = candidates.build_sentences(w)
    assert len(sents) > 10
    cs = candidates.generate(w)
    assert cs, "no candidates"
    starts = {w[s["i0"]]["start"] for s in sents}; ends = {w[s["i1"]]["end"] for s in sents}
    for c in cs:
        assert C.MIN_CLIP_S - 1 <= c["duration"] <= C.MAX_CLIP_S + 1, c["duration"]
        assert w[c["i0"]]["start"] in starts and w[c["i1"]]["end"] in ends, "not on sentence boundaries"
        assert not candidates.is_dangling(c["text"]), "dangling start"
        if c["i0"] > 0: assert c["start"] >= w[c["i0"] - 1]["end"], "pad overlaps previous word"
        assert c["start"] <= w[c["i0"]]["start"] and c["end"] >= w[c["i1"]]["end"]
        assert c["end"] - w[c["i1"]]["end"] <= C.PAD_END_S + 1e-6

def test_nms():
    a = {"start": 0, "end": 30, "score": 90}; b = {"start": 5, "end": 35, "score": 80}; c = {"start": 40, "end": 70, "score": 70}
    kept = candidates.select([b, a, c], max_n=5)
    assert [k["score"] for k in kept] == [90, 70]

def test_scoring():
    w = synth_words(); cs = candidates.generate(w)
    s1 = [scoring.score(c, w) for c in cs]; s2 = [scoring.score(c, w) for c in cs]
    assert [x["score"] for x in s1] == [x["score"] for x in s2], "not deterministic"
    assert all(0 <= x["score"] <= 100 for x in s1) and all(len(x["reasons"]) == 3 for x in s1)
    mk = lambda txt: [{"word": t, "start": i * 0.4, "end": i * 0.4 + 0.35} for i, t in enumerate(txt.split())]
    good = mk("What if the SIU found R5 million stolen in Gauteng? But nobody was arrested. The commission heard the truth today.")
    bad = mk("um so like you know basically it was kind of uh like a thing and um yeah so basically like it was fine.")
    g = scoring.score({"i0": 0, "i1": len(good) - 1, "start": 0, "end": good[-1]["end"]}, good)
    b = scoring.score({"i0": 0, "i1": len(bad) - 1, "start": 0, "end": bad[-1]["end"]}, bad)
    assert g["score"] > b["score"] + 10, (g["score"], b["score"])

def test_risk_flags():
    assert "ALLEGATION_NAMED_PERSON" in scoring.risk_flags("They say John Mokoena stole the money.")
    assert "ALLEGATION" in scoring.risk_flags("the money was stolen last year")
    assert "HEALTH_CLAIM" in scoring.risk_flags("this will cure cancer")
    assert scoring.risk_flags("the weather was lovely today") == []
    assert scoring.needs_review([], "COMMENTARY_REPORTING") and not scoring.needs_review([], "OWN")
    assert scoring.needs_review(["MINORS"], "OWN")

def test_captions():
    w = captions.apply_vocab(synth_words(), {"market": "Market"})
    w[10]["word"] = "madlanga,"; w2 = captions.apply_vocab(w, {"madlanga": "Madlanga"}); assert w2[10]["word"] == "Madlanga,"
    ass = captions.build_ass(w, 10.0, 40.0)
    assert "PlayResX: 1080" in ass and "PlayResY: 1920" in ass
    assert gate.ass_font_size(ass) >= 46
    ev = [l for l in ass.splitlines() if l.startswith("Dialogue:")]; assert ev
    last = -1
    for l in ev:
        p = l.split(",", 9); h, m, s = p[1].split(":"); st = int(h) * 3600 + int(m) * 60 + float(s)
        assert st >= last - 1e-6; last = st; assert "\\k" in p[9]
    for ch in captions.chunk_words(w[:60]):
        assert len(ch) <= C.CAPTION_MAX_WORDS

def test_crop_path():
    src_w, cw = 1920, 606
    samples = [(t / 10, 600 + t * 4.0) for t in range(0, 100)]           # slow drift right
    path = crop_path.smooth_path(samples, src_w, cw, duration=9.9)
    xs = [x for _, x in path]; assert min(xs) >= 0 and max(xs) <= src_w - cw
    step = C_STEP = 0.35 * cw / 10 + 1e-6
    assert all(abs(b - a) <= step for a, b in zip(xs, xs[1:])), "too fast"
    for (t, x), (_, cx) in zip(path[10:], samples[10:]):
        assert x - 5 <= cx <= x + cw + 5, "face left the crop"
    still = crop_path.smooth_path([(0, 900), (1, 905), (2, 895)], src_w, cw, duration=2.0)
    assert len({x for _, x in still}) == 1, "dead zone failed"
    cut = crop_path.smooth_path([(0, 300), (2.99, 300), (3.0, 1500), (6, 1500)], src_w, cw, duration=6.0, cut_times=[3.0])
    at3 = dict(cut)[3.0]; assert abs(at3 - (1500 - cw / 2)) < 2, "no snap at cut"
    assert "crop@c x" in crop_path.to_sendcmd(path)

def test_llm_chain():
    tmp = tempfile.mkdtemp(); store = llm_chain.QuotaStore(os.path.join(tmp, "q.json"))
    cands = [{"id": 0, "duration": 30, "text": "a", "score": 60}, {"id": 1, "duration": 30, "text": "b", "score": 50}]
    good = json.dumps({"clips": [{"id": 0, "llm_score": 80, "hook_line": "h", "why_it_works": "w", "context_needed": False, "title_options": ["t"], "hashtags": ["#a"]},
                                 {"id": 1, "llm_score": 90}, {"id": 99, "llm_score": 10}]})
    def limited(p): raise llm_chain.RateLimited("429")
    calls = {"n": 0}
    def flaky(p):
        calls["n"] += 1
        return "not json at all" if calls["n"] == 1 else "```json\n" + good + "\n```"
    provs = [{"name": "gemini", "fn": limited, "daily_cap": 5, "local": False},
             {"name": "groq", "fn": flaky, "daily_cap": 5, "local": False}]
    by, used, log = llm_chain.rerank(cands, provs, store)
    assert used == "groq" and set(by) == {0, 1} and calls["n"] == 2, (used, by, log)
    merged = llm_chain.merge(cands, by); assert merged[0]["id"] == 0 and merged[0]["final_score"] == 66.0 and merged[1]["final_score"] == 62.0
    assert store.used("groq") == 2 and store.used("gemini") == 1
    by, used, log = llm_chain.rerank(cands, [{"name": "capped", "fn": flaky, "daily_cap": 0, "local": False}], store)
    assert used is None and by == {}
    seen = []
    loc = {"name": "ollama", "fn": lambda p: (seen.append(1), good)[1], "daily_cap": 9, "local": True}
    cloud = {"name": "gemini2", "fn": lambda p: (_ for _ in ()).throw(AssertionError("cloud used!")), "daily_cap": 9, "local": False}
    by, used, log = llm_chain.rerank(cands, [cloud, loc], store, local_only=True); assert used == "ollama" and seen
    bad = os.path.join(tmp, "bad.json"); open(bad, "w").write("{broken")
    s2 = llm_chain.QuotaStore(bad); assert not s2.can_use("x", 5), "must fail closed"
    assert llm_chain.merge(cands, {})[0]["final_score"] == 60

def make_video(path, secs=90, w=1280, h=720):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc2=size={w}x{h}:rate=10:duration={secs}",
                    "-f", "lavfi", "-i", f"sine=frequency=300:sample_rate=48000:duration={secs}", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", path], check=True)

def test_render_gate_and_pipeline():
    tmp = tempfile.mkdtemp(); vid = os.path.join(tmp, "src.mp4"); make_video(vid)
    w = synth_words(88)
    out = os.path.join(tmp, "out")
    try:
        pipeline.run(vid, w, "", "http://x", "t", out); assert False
    except ValueError: pass
    try:
        pipeline.run(vid, w, "OWN", "", "t", out); assert False
    except ValueError: pass
    m = pipeline.run(vid, w, "COMMENTARY_REPORTING", "https://example.com/ep1", "Test Show", out, max_clips=2)
    assert len(m["clips"]) == 2 and not m["failed"], m
    for c in m["clips"]:
        p = render.probe(os.path.join(out, c["file"]))
        assert (p["width"], p["height"]) == (1080, 1920) and p["has_audio"]
        assert c["needs_human_review"] and "Test Show" in c["attribution"] and c["gate_passed"]
    assert os.path.exists(os.path.join(out, "manifest.json"))
    # blurpad and scale modes
    ass = captions.build_ass(w, 10, 30)
    for mode in ("blurpad",):
        o = render.render_clip(vid, 10, 30, ass, os.path.join(tmp, "m"), f"{mode}.mp4", mode=mode)
        assert render.probe(o)["width"] == 1080
    vert = os.path.join(tmp, "v.mp4"); make_video(vert, 25, 720, 1280)
    o = render.render_clip(vert, 2, 22, ass, os.path.join(tmp, "m2"), "v.mp4"); assert render.probe(o)["height"] == 1920
    # gate catches bad clips
    ok, fails = gate.check({"start": 0, "end": 20, "attribution": "", "rights_basis": "X", "risk_flags": ["MINORS"], "needs_human_review": False},
                           os.path.join(out, m["clips"][0]["file"]), ass.replace(",64,", ",30,"))
    assert not ok and any("font" in f for f in fails) and any("attribution" in f for f in fails) and any("rights" in f for f in fails) and any("human" in f for f in fails), fails

def test_crop_render_moves():
    tmp = tempfile.mkdtemp(); vid = os.path.join(tmp, "s.mp4"); make_video(vid, 12)
    path = crop_path.smooth_path([(0, 400), (10, 1500)], 1280, 404, duration=10.0, alpha=0.5, max_speed=1.5)
    o = render.render_clip(vid, 0, 10, captions.build_ass([], 0, 10), os.path.join(tmp, "o"), "c.mp4", crop_path=path)
    p = render.probe(o); assert (p["width"], p["height"]) == (1080, 1920)

def test_scene_cuts():
    tmp = tempfile.mkdtemp(); a = os.path.join(tmp, "a.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=red:s=640x360:d=3:r=10", "-f", "lavfi", "-i", "color=c=blue:s=640x360:d=3:r=10",
                    "-filter_complex", "[0][1]concat=n=2:v=1:a=0", "-pix_fmt", "yuv420p", a], check=True)
    cuts = face_track.detect_cuts(a, 0, 6); assert any(2.8 <= c <= 3.2 for c in cuts), cuts


def test_settings():
    from clipper import settings
    assert settings.build_providers({}) == []
    c = settings.build_providers({"GROQ_API_KEY": "x", "OLLAMA_MODEL": "m", "GEMINI_API_KEY": "y"})
    assert [p["name"] for p in c] == ["gemini", "groq", "ollama"] and c[-1]["local"] and not c[0]["local"]

if __name__ == "__main__":
    fns = [v for k, v in list(globals().items()) if k.startswith("test_")]
    for f in fns:
        f(); print("PASS", f.__name__)
    print(f"\n{len(fns)} passed")
