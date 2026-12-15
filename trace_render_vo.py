import bot, json, time
from pathlib import Path

bot.RUN = bot.ROOT / "work/runs/20261106_1636"
p = json.load(open("work/runs/20261106_1636/plan.json", encoding="utf-8"))
doc = next(o for o in p["outputs"] if o["id"] == "documentary")
beat0 = doc["items"][0]

print("1. Calling speak...")
t0 = time.time()
audio_base = bot.RUN / "voiceovers"
audio = bot.speak(beat0["narration"], audio_base / "0_narration", bot.CFG.get("voice"), profile="long")
print(f"2. Audio returned in {time.time() - t0:.2f}s: {audio}")

print("3. Getting duration...")
dur = bot.get_audio_duration(audio)
print(f"4. Duration: {dur:.2f}s")

print("5. Checking visuals...")
visuals = beat0.get("visuals") or []
print(f"6. Visuals: {len(visuals)}")

print("7. Calling full render_voiceover...")
t1 = time.time()
d = bot.render_voiceover(beat0, "long", bot.OUT / "test_step_doc.mp4", "0")
print(f"8. Full render finished in {time.time() - t1:.2f}s, returned: {d}")
