import bot, json, shutil, time
from pathlib import Path

bot.RUN = bot.ROOT / "work/runs/20261106_1636"
p = json.load(open("work/runs/20261106_1636/plan.json", encoding="utf-8"))
doc = next(o for o in p["outputs"] if o["id"] == "documentary")
beat0 = doc["items"][0]

(bot.RUN / "voiceovers").mkdir(parents=True, exist_ok=True)
audio = bot.RUN / "voiceovers/0_narration.wav"
shutil.copy("out/doc_b0_audio.wav", audio)
duration = bot.get_audio_duration(audio)
visuals = beat0.get("visuals") or []
span = duration / len(visuals)
print(f"DURATION: {duration}, VISUALS: {len(visuals)}, SPAN: {span}")

args = [bot.exe("ffmpeg"), "-y", "-hide_banner"]
graph_parts, video_labels, durations = [], [], []
input_index = 0
for visual in visuals:
    src = bot.download(str(visual["vid"]))
    ss = max(0.0, float(visual.get("s", 0)))
    source_end = max(ss + 0.5, float(visual.get("e", ss + span)))
    segment = max(1.0, min(span, source_end - ss, 13.0))
    args += ["-ss", f"{ss:.3f}", "-t", f"{segment:.3f}", "-i", str(src)]
    vf = "scale=1920:1080:force_original_aspect_ratio=increase:flags=lanczos,crop=1920:1080,setsar=1,fps=30,format=yuv420p,setpts=PTS-STARTPTS"
    graph_parts.append(f"[{input_index}:v]{vf}[v{input_index}]")
    video_labels.append(f"[v{input_index}]")
    durations.append(segment)
    input_index += 1

args += ["-i", str(audio)]
audio_index = input_index
concat_inputs = "".join(video_labels)
total_visual = sum(durations)
graph_parts.append(f"{concat_inputs}concat=n={len(video_labels)}:v=1:a=0,tpad=stop_mode=clone:stop_duration={max(0.0, duration-total_visual):.3f},trim=duration={duration:.3f},setpts=PTS-STARTPTS[vbase]")
ass = bot.RUN / "voiceovers/0.ass"
bot.make_voiceover_ass(beat0["narration"], duration, "long", ass, None, None)
sub_filter = f"[vbase]subtitles='{bot.ff_filter_path(ass)}'[vout]"
graph_parts.append(sub_filter)

out = bot.OUT / "test_b0.mp4"
cmd = args + ["-t", f"{duration:.3f}", "-filter_complex", ";".join(graph_parts),
              "-map", "[vout]", "-map", f"{audio_index}:a:0", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
              *bot.enc(), "-movflags", "+faststart", str(out)]

t0 = time.time()
print("RUNNING FFMPEG...")
r = bot.run(cmd, check=False, full=True)
print(f"FFMPEG CODE: {r.returncode}, ELAPSED: {time.time() - t0:.2f}s")
if r.returncode != 0:
    print("STDERR:", r.stderr[-500:])
else:
    print(f"SUCCESS! Output size: {out.stat().st_size} bytes, duration: {bot.get_audio_duration(out):.2f}s")
