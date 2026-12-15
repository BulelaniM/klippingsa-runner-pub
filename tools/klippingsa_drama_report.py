"""Write a source/inclusion ledger and measure the actual final outro balance."""
import json
from pathlib import Path
import subprocess


def measured_lufs(path, start, seconds):
    proc = subprocess.run(["ffmpeg", "-nostdin", "-v", "info", "-ss", str(start), "-t", str(seconds),
        "-i", str(path), "-vn", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json",
        "-f", "null", "-"], capture_output=True, text=True, check=True, timeout=45)
    measurement, _ = json.JSONDecoder().raw_decode(proc.stderr[proc.stderr.rfind("{"):])
    return float(measurement["input_i"])


def finish_outro(media, voice_start, voice_duration, outro_path):
    """Duck after mastering, which may otherwise compress the intended gap."""
    from style_fingerprint import probe_media
    from audio_mastering import measure
    media, outro_path = Path(media), Path(outro_path)
    duration = probe_media(media)["duration_s"]
    tail = probe_media(outro_path)["duration_s"]
    voice = measured_lufs(media, voice_start, voice_duration)
    music = measured_lufs(media, duration - tail, tail)
    gap = voice - music
    if gap >= 7.5:
        return {"path": str(media), "quieter_by_lu": gap, "changed": False}
    output = media.with_name(media.stem + ".quiet_outro.mp4")
    if output.exists():
        raise FileExistsError(f"Outro master already exists: {output}")
    attenuation = 7.8 - gap
    duck = f"volume=-{attenuation:.4f}dB:enable='gte(t,{duration-tail:.6f})'"
    gain = 0.0
    for attempt in range(3):
        candidate = output.with_name(f"{output.stem}.{attempt}.mp4")
        try:
            # Different AAC encoders can reconstruct different peaks. Recheck
            # the encoded file and retry from the original mastered audio.
            filters = duck if not attempt else (
                f"{duck},volume={gain:.4f}dB,aresample=48000,"
                f"alimiter=limit={10 ** ((-2.7 - .5 * (attempt - 1)) / 20):.8f}:level=false:latency=true"
            )
            subprocess.run(["ffmpeg", "-nostdin", "-n", "-v", "error", "-i", str(media),
                "-c:v", "copy", "-af", filters, "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart", str(candidate)], check=True, timeout=max(90, duration * 2))
            actual = measure(candidate)
            new_gap = measured_lufs(candidate, voice_start, voice_duration) - measured_lufs(candidate, duration-tail, tail)
            if new_gap >= 6 and abs(actual["input_i"] + 14) <= 1 and actual["input_tp"] <= -1.5:
                candidate.rename(output)
                return {"path": str(output), "quieter_by_lu": round(new_gap, 2), "changed": True,
                        "integrated_lufs": actual["input_i"], "true_peak_dbfs": actual["input_tp"]}
            gain += max(-1.5, min(1.5, -14 - actual["input_i"]))
        finally:
            candidate.unlink(missing_ok=True)
    raise ValueError(f"Final outro audio gate failed: {new_gap:.2f} LU gap, "
                     f"{actual['input_i']:.2f} LUFS, {actual['input_tp']:.2f} dBTP")


def write_report(result, research_path, storage):
    research = json.loads(storage.input(research_path).read_text(encoding="utf-8"))
    script = json.loads(storage.input(research["script_path"]).read_text(encoding="utf-8"))
    folder = storage.input(result["run_dir"])
    edl = json.loads((folder / "edl.json").read_text(encoding="utf-8"))
    project = next(p for p in edl["projects"] if p["kind"] == "long")
    selected = {s["id"]: s for s in project["segments"] if not s.get("narration_path")}
    timeline = []
    for beat in script["beats"]:
        src = beat.get("source")
        clip = selected.get(beat["role"])
        timeline.append({"role": beat["role"], "date": src["published"] if src else None,
            "source_url": src["url"] if src else None, "attribution": src["publisher"] if src else None,
            "included": clip is not None, "clip_id": clip["id"] if clip else None,
            "episode_window": [src.get("source_time_offset", 0) + clip["source_start"],
                               src.get("source_time_offset", 0) + clip["source_end"]] if clip else None})
    report = {"channel": "klippingsa", "timeline": timeline,
        "original_spark": "UNVERIFIED; earlier on-record backstory is included, not proof of the original incident.",
        "recent_search": research["recent_search"], "production_status": result["status"],
        "rendered": [{k: m[k] for k in ("kind", "path", "sha256")} for m in result.get("rendered", [])],
        "upload_enabled": False, "publish_enabled": False}
    long_media = next((m for m in result.get("rendered", []) if m["kind"] == "long"), None)
    if long_media and project.get("long_finish"):
        from style_fingerprint import probe_media
        media = storage.input(long_media["path"])
        duration = probe_media(media)["duration_s"]
        outro_duration = probe_media(storage.input(project["long_finish"]["path"]))["duration_s"]
        narration = next(s for s in project["segments"] if s.get("narration_path"))
        voice_lufs = measured_lufs(media, narration.get("output_start", 0), narration["duration"])
        outro_lufs = measured_lufs(media, duration - outro_duration, outro_duration)
        gap = voice_lufs - outro_lufs
        report["outro_balance"] = {"narration_lufs": voice_lufs, "outro_lufs": outro_lufs,
            "quieter_by_lu": round(gap, 2), "status": "PASS" if gap >= 6 else "HOLD"}
    target = folder / "drama_report.json"
    target.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return str(target)
