"""Assemble an evidence-bound chronological edit from research and generated owner narration."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from klippingsa_owner_voice import MODEL, transcript_check
from klippingsa_story_paths import Storage

ROLE_VOICES = {"spark": "origin", "first_exchange": "call", "first_account": "responsibility",
               "second_response": "denial", "latest": "latest",
               "nota_account": "responsibility", "ltido_response": "denial"}  # Legacy brief aliases.


def voice_chunks(script, clip_led=False):
    if clip_led:
        return [{"id":"origin","text":"Here is the earlier exchange."},
                {"id":"denial","text":"Now listen to the reply."}]
    return [{"id":ROLE_VOICES[b["role"]],"text":" ".join(p["text"] for p in b["setup"])}
            for b in script["beats"]]


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def revised_cadence(result, current):
    """Propose one bounded picture-only repair from measured long-form rhythm."""
    checks = result.get("post_render_flow_and_style", [])
    if not checks or any(issue["code"] != "STYLE_DISTANCE_OUT_OF_RANGE"
                         for row in checks for issue in row.get("issues", [])):
        return None
    for row in checks:
        if row["kind"] != "long" or row["status"] != "HOLD":
            continue
        metrics = row.get("checks", {}).get("style_fingerprint", {}).get("distance", {}).get("metrics", [])
        rate = next((m for m in metrics if m["metric"] == "visual_changes_per_min"), None)
        if rate and rate["actual"] > 0 and rate["target"] > 0:
            revised = max(6, min(12, round(current * rate["actual"] / rate["target"], 1)))
            return revised if abs(revised - current) >= .5 else None
    return None


def learned_cadence(path, participants, default=9, mode=None):
    """Reuse a successful bounded setting, never a cached release approval."""
    if not path.is_file() or path.stat().st_size > 2 * 1024 * 1024:
        return default
    for line in reversed(path.read_text(encoding="utf-8").splitlines()[-30:]):
        try:
            previous = json.loads(line)
        except json.JSONDecodeError:
            continue
        value = previous.get("cadence_seconds")
        if mode is not None and previous.get("mode") != mode:
            continue
        if (previous.get("participants") == participants and previous.get("technical_style_pass") is True
                and type(value) in (int, float) and 6 <= value <= 12):
            return value
    return default


def generated_rows(path, request, storage):
    """Never reuse a global checkpoint for a different synthesis request."""
    path = storage.input(path)
    generated = read(path)
    expected = {row["id"]: row["text"] for row in request["chunks"]}
    chunks = generated.get("chunks", [])
    if (generated.get("channel") != "klippingsa" or generated.get("model") != MODEL
            or len(chunks) != len(expected)
            or {row["id"]: row["text"] for row in chunks} != expected):
        raise ValueError("Voice checkpoint does not match this request")
    return generated, {row["id"]: {**row, "file": str(path.parent / row["file"])} for row in chunks}


def story_card(folder, beat, narration, participants, cadence_seconds=9):
    """Reuse the established pop palette, preserving the entire live picture."""
    from PIL import Image, ImageDraw, ImageFont
    titles = {"spark": "THE BACKSTORY", "first_exchange": "THE PUBLIC CALL",
              "nota_account": "WHO ANSWERS FOR IT?", "ltido_response": "THE DENIAL",
              "first_account": "THE FIRST ACCOUNT", "second_response": "THE RESPONSE",
              "latest": "THE LATEST REPLY"}
    canvas = Image.new("RGB", (1920, 1080), "#0b111c")
    draw = ImageDraw.Draw(canvas)
    font_dir = Path("C:/Windows/Fonts")
    def font(size, bold=False):
        return ImageFont.truetype(str(font_dir / ("arialbd.ttf" if bold else "arial.ttf")), size)
    def wrapped(text, x, y, width, size=32, color="#f5f5fa", bold=False):
        face = font(size, bold)
        line = ""
        for word in text.split():
            trial = (line + " " + word).strip()
            if draw.textlength(trial, font=face) > width and line:
                draw.text((x, y), line, font=face, fill=color)
                y += size + 12
                line = word
            else:
                line = trial
        if line:
            draw.text((x, y), line, font=face, fill=color)
        return y + size + 12
    draw.polygon([(0, 0), (470, 0), (430, 118), (0, 118)], fill="#ffe343")
    draw.text((28, 25), "KLIPPINGSA", font=font(53, True), fill="#09101b")
    draw.text((510, 26), titles[beat["role"]], font=font(47, True), fill="#ffffff")
    src = beat["source"]
    draw.text((510, 87), src["published"] + "  |  " + src["publisher"], font=font(29), fill="#b9c4d5")
    draw.rounded_rectangle((1440, 155, 1900, 984), radius=25, fill="#25152d", outline="#ff4aa8", width=4)
    y = wrapped(" / ".join(participants), 1465, 182, 408, 39, "#ffe343", True)
    y = wrapped(narration, 1465, y + 24, 408, 29)
    if beat["role"] == "spark":
        wrapped("Earlier on-record account. Original spark footage not independently verified.",
                1465, max(760, y + 20), 408, 25, "#ff8bc6")
    draw.text((28, 1010), "THE CLIPS. THE CHAT.", font=font(38, True), fill="#ffe343")
    draw.text((840, 1010), "WHAT'S YOUR TAKE?", font=font(38, True), fill="#ff68ad")
    path = folder / (beat["role"] + ".png")
    canvas.save(path)
    return {"enabled": True, "mode": "commentary_card", "background_path": str(path),
            "background_sha256": sha(path), "source_sha256": src["media_sha256"],
            "reviewer": "Automated aspect-fit geometry check; full audiovisual review pending",
            "visual_evidence": "Entire source frame preserved by aspect-fit; source and text rectangles are disjoint.",
            "alternate_full_frame_seconds": cadence_seconds,
            "layout_rects": {"source_rect": [24, 190, 1392, 783], "content_rect": [1440, 155, 460, 829]}}


def assemble(research_path, generation_path, storage, *, cadence_seconds=9, clip_led=False):
    research_path = storage.input(research_path)
    research = read(research_path)
    script_path = storage.input(research["script_path"])
    if sha(script_path) != research["script_sha256"]:
        raise ValueError("Research script changed after evidence selection")
    script = read(script_path)
    generation_path = storage.input(generation_path)
    generation = read(generation_path)
    if generation.get("result_manifest"):
        generation_path = storage.input(generation["result_manifest"])
        generation = read(generation_path)
    if generation.get("model") != MODEL or generation.get("channel") != "klippingsa":
        raise ValueError("Owner Base model narration required")
    chunks = {row["id"]: row for row in generation["chunks"]}
    roles = ROLE_VOICES
    beats = [beat for beat in script["beats"] if beat.get("source")]
    if len(beats) != 5 or {roles.get(b["role"]) for b in beats} != {"origin", "call", "responsibility", "denial", "latest"}:
        raise ValueError("Five supported story beats required")
    folder = storage.output("profiles/drama_final_" + generation_path.parent.name + "_" + uuid.uuid4().hex[:8])
    folder.mkdir(parents=True, exist_ok=False)
    sources, segments = {}, []
    stages = ["hook", "context", "receipt", "escalation", "resolution"]
    for index, beat in enumerate(beats):
        src = beat["source"]
        media = storage.input(src["path"])
        tp = storage.input(src["transcript_path"])
        if sha(media) != src["media_sha256"] or sha(tp) != src["transcript_sha256"]:
            raise ValueError("Research audio changed")
        sid = src["source_id"]
        sources[sid] = {"source_id": sid, "path": str(media), "sha256": sha(media),
                        "original_url": src["url"], "source_time_offset": src.get("source_time_offset", 0),
                        "transcript": {"path": str(tp), "sha256": sha(tp), "source_sha256": sha(media)}}
        start, end = beat["evidence"][0]["start"], beat["evidence"][-1]["end"]
        text = " ".join(row["text"] for row in beat["evidence"])
        base = {"id": beat["role"], "beat_type": stages[index], "source_id": sid,
                "evidence_ids": [beat["role"]], "source_start": start, "source_end": end,
                "sentence_start": start, "sentence_end": end, "evidence_quote": text,
                "text": text, "quote_verified": True, "quote_audio_verified": False,
                "quote_verification_basis": "EXACT_HASH_BOUND_ASR_MATCH_NOT_LISTENING_VERIFICATION",
                "display_label": src["publisher"]}
        base["published"] = src["published"]
        if clip_led and roles[beat["role"]] not in {"origin","denial"}:
            base["visual_layout"] = story_card(folder, beat, "", script["participants"], cadence_seconds)
            segments.append(base)
            continue
        chunk = chunks[roles[beat["role"]]]
        if transcript_check(chunk["text"], chunk["observed_text"])["status"] != "PASS":
            raise ValueError("Narration words need repair: " + chunk["id"])
        audio = storage.input(generation_path.parent / chunk["file"])
        if sha(audio) != chunk["wav_sha256"]:
            raise ValueError("Narration WAV changed")
        narration = folder / (chunk["id"] + ".wav")
        subprocess.run(["ffmpeg", "-nostdin", "-n", "-v", "error", "-i", str(audio), "-af",
                        "loudnorm=I=-14:TP=-2:LRA=7", "-ar", "24000", "-ac", "1",
                        str(narration)], check=True, timeout=35)
        receipt = {**chunk, "channel": "klippingsa", "model": MODEL,
                   "reference_sha256": generation["reference_sha256"], "paid_api_calls": False,
                   "wav_sha256": sha(narration), "transcript_check": chunk["transcript_check"]}
        rp = folder / (chunk["id"] + ".receipt.json")
        rp.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
        setup = {**base, "id": beat["role"] + "_setup", "text": chunk["text"],
                 "narration_text": chunk["text"], "narration_path": str(narration),
                 "narration_sha256": sha(narration), "narration_text_sha256": chunk["text_sha256"],
                 "narration_engine": "Qwen3TTS", "narration_receipt_path": str(rp),
                 "narration_receipt_sha256": sha(rp), "audio_mode": "narration_broll_source_muted",
                 "owner_voice": {"channel": "klippingsa", "model": MODEL,
                   "reference_sha256": generation["reference_sha256"], "transcript_status": "PASS"}}
        # A setup must have enough source pictures for its complete voice.
        duration = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(media)], capture_output=True,
            text=True, check=True, timeout=20).stdout)
        if chunk["duration_seconds"] + .2 > duration:
            raise ValueError("Insufficient source pictures for complete setup")
        setup.update(source_start=0, source_end=duration, sentence_start=0, sentence_end=duration)
        layout = story_card(folder, beat, chunk["text"], script["participants"], cadence_seconds)
        setup.update(visual_layout=copy.deepcopy(layout))
        base.update(visual_layout=copy.deepcopy(layout))
        for segment, length in ((setup, chunk["duration_seconds"] + .2), (base, end - start)):
            if length < cadence_seconds + 2:
                segment["visual_layout"].pop("alternate_full_frame_seconds", None)
        segments.extend([setup, base])
    pointer = read(storage.input("assets/owner_phase/outro/latest_manifest.json"))
    outro = read(storage.input(pointer["manifest_path"]))
    if sha(storage.input(outro["path"])) != outro["sha256"] or outro.get("narration_minus_outro_lu", 0) < 6:
        raise ValueError("Measured quieter outro required")
    # Each setup is normalized to -14 LUFS. Match the music to that reference
    # before the complete episode receives its final common mastering gain.
    quiet_outro = folder / "narration_relative_outro.mp4"
    gain = -21.5 - outro["integrated_lufs"]
    subprocess.run(["ffmpeg", "-nostdin", "-n", "-v", "error", "-i", outro["path"],
                    "-c:v", "copy", "-af", f"volume={gain}dB", "-c:a", "aac", "-b:a", "192k",
                    str(quiet_outro)], check=True, timeout=35)
    outro = {**outro, "path": str(quiet_outro), "sha256": sha(quiet_outro)}
    topic = "drama_" + folder.name
    short = copy.deepcopy(next(s for s in segments if s["id"] == "first_exchange"))
    short.pop("visual_layout", None)
    short.pop("suppress_display_label", None)
    short_project = {"kind": "short", "channel": "klippingsa", "parent_story_id": topic,
                     "parent_evidence_ids": short["evidence_ids"], "story_spine": stages, "segments": [short]}
    previous = read(storage.input("profiles/owner_voice_v1/story_manifest.json"))
    tested = next(p for p in previous["projects"] if p["kind"] == "short")
    tested_plan = tested.get("reviewed_camera_plan", {})
    # Reuse only exact-media, exact-window framing evidence, never transfer it
    # to another source or pretend a new crop has already been reviewed.
    if tested_plan.get("source_sha256") == sources[short["source_id"]]["sha256"]:
        tested_clip = copy.deepcopy(tested["segments"][0])
        tested_clip["evidence_ids"] = short["evidence_ids"]
        short_project.update(segments=[tested_clip], reviewed_camera_plan=copy.deepcopy(tested_plan))
    manifest = {"channel": "klippingsa", "story_participants": script["participants"], "topic_id": topic, "primary_source_id": beats[0]["source"]["source_id"],
                "sources": list(sources.values()), "story_spine": stages,
                "script": {"title": " vs ".join(script["participants"]) + ": how the argument unfolded",
                           "sections": [{"beat_type": s["beat_type"], "text": s["text"],
                                         "evidence_ids": s["evidence_ids"]} for s in segments]},
                "projects": [{"kind": "long", "channel": "klippingsa", "story_spine": stages, "segments": segments,
                              "measured_outro_duck": True,
                              "long_finish": {"enabled": True, "channel": "klippingsa", "path": outro["path"],
                              "sha256": outro["sha256"], "chapter_transition_seconds": .12}},
                             short_project]}
    mp = folder / "story_manifest.json"
    mp.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    cfg = read(storage.input("profiles/owner_voice_v1/config.json"))
    cfg.update(research_manifest=str(mp), output_root=str(storage.output("renders/drama_final")),
               quality_review={"allow_free_multimodal": False}, drama_cadence_seconds=cadence_seconds)
    cfg.pop("autonomous_drama_brief", None)
    cfg.pop("drama_research_manifest", None)
    cp = folder / "config.json"
    cp.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return str(cp)


def produce(research, config, storage):
    """Advance a supported research draft through the existing voice and render adapters."""
    import os
    from klippingsa_story_first import run

    script = read(storage.input(research["script_path"]))
    roles = ROLE_VOICES
    if any(not beat.get("source") for beat in script["beats"]) or len(script["beats"]) != 5:
        return research
    if not config.get("drama_production_enabled"):
        return research
    snapshot = config.get("modal_billing_snapshot") or os.environ.get("SA_BOT_KLIPPINGSA_MODAL_BILLING_SNAPSHOT")
    if not snapshot:
        raise ValueError("Fresh included-credit admission required for voice and render")
    folder = Path(research["report_path"]).parent
    request = {"channel": "klippingsa", "reference_manifest": "private/owner_voice/active_reference.json",
               "chunks": voice_chunks(script, config.get("drama_clip_led") is True)}
    request_path = folder / "voice_request.json"
    request_path.write_text(json.dumps(request), encoding="utf-8")
    command = [sys.executable, "-B", str(storage.root / "tools/klippingsa_owner_modal.py"),
               "--channel", "klippingsa", "--billing-snapshot", snapshot, "--request"]
    subprocess.run([*command, str(request_path)], check=False, timeout=1000)
    checkpoint = read(storage.input("private/owner_voice/generation_checkpoint.json"))
    result_path = storage.input(checkpoint["result_manifest"])
    generated, rows = generated_rows(result_path, request, storage)
    failed = [key for key, row in rows.items() if transcript_check(row["text"], row["observed_text"])["status"] != "PASS"]
    if failed:
        # Bound the repair to one simpler setup per defective passage.
        fallback = {
            "origin": "An earlier conversation helps explain the tension. Here is the exchange.",
            "call": "The disagreement then came up during a call. Listen to how the caller described it.",
            "responsibility": "The next speaker explains his argument about responsibility for the channel.",
            "denial": "The reply is a denial. Listen to what the speaker says he did and did not tell the hosts.",
            "latest": "The latest response gives another account of the messages. Those claims have not been independently verified here."}
        retry = {**request, "chunks": [{"id": key, "text": fallback[key]} for key in failed]}
        retry_path = folder / "voice_repair_request.json"
        retry_path.write_text(json.dumps(retry), encoding="utf-8")
        subprocess.run([*command, str(retry_path)], check=False, timeout=1000)
        recovered = read(storage.input("private/owner_voice/generation_checkpoint.json"))
        recovered_path = storage.input(recovered["result_manifest"])
        _, repaired_rows = generated_rows(recovered_path, retry, storage)
        for row in repaired_rows.values():
            if transcript_check(row["text"], row["observed_text"])["status"] != "PASS":
                return {**research, "issues": ["Bounded owner-voice repair remains unverified."], "rendered": []}
            rows[row["id"]] = {**row, "file": str(recovered_path.parent / row["file"])}
    merged = folder / "verified_generation.json"
    merged.write_text(json.dumps({**generated, "chunks": list(rows.values()), "status": "PASS"}), encoding="utf-8")
    cadence = float(config.get("drama_cadence_seconds", 9))
    if config.get("drama_learn_cadence"):
        cadence = learned_cadence(storage.output("reports/drama/learning.jsonl"), script["participants"], cadence,
                                 "clip_led" if config.get("drama_clip_led") else "narrated")
    cp = assemble(research["report_path"], merged, storage, cadence_seconds=cadence,
                  clip_led=config.get("drama_clip_led") is True)
    if config.get("drama_clip_led") is True:
        from tools.klippingsa_clip_led import adapt
        cp = adapt(cp, storage, portraits=config.get("drama_portraits"),
                   outro=config.get("drama_outro_asset"), participants=script["participants"])
    next_config = read(storage.input(cp))
    for key in ("enabled", "shorts_per_topic", "minimum_long_seconds", "modal_daily_bundle_only"):
        if key in config:
            next_config[key] = config[key]
    result = run(storage.root, config=next_config)
    revised = revised_cadence(result, cadence) if config.get("drama_style_repair_enabled") else None
    if revised is not None:
        previous_run = result.get("run_dir")
        cp = assemble(research["report_path"], merged, storage, cadence_seconds=revised,
                      clip_led=config.get("drama_clip_led") is True)
        if config.get("drama_clip_led") is True:
            cp = adapt(cp, storage, portraits=config.get("drama_portraits"),
                       outro=config.get("drama_outro_asset"), participants=script["participants"])
        retry_config = read(storage.input(cp))
        for key in ("enabled", "shorts_per_topic", "minimum_long_seconds"):
            if key in config:
                retry_config[key] = config[key]
        result = run(storage.root, config=retry_config)
        result["bounded_style_repair"] = {"previous_run": previous_run,
            "previous_cadence_seconds": cadence, "cadence_seconds": revised, "maximum_repairs": 1}
        cadence = revised
    if result.get("rendered"):
        from tools.klippingsa_drama_report import write_report
        result["drama_report_path"] = write_report(result, research["report_path"], storage)
    log = storage.output("reports/drama/learning.jsonl")
    with log.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"participants": script["participants"],
            "research": research["report_path"], "acquisition_path": research["acquisition_path"], "config": cp,
            "status": result["status"], "cadence_seconds": cadence,
            "mode": "clip_led" if config.get("drama_clip_led") else "narrated",
            "technical_style_pass": bool(result.get("post_render_flow_and_style")) and
                all(row["status"] == "PASS" for row in result["post_render_flow_and_style"]),
            "quality": result.get("quality_review", {}).get("findings", []),
            "source_failures": research.get("unavailable_source_audio", [])}) + "\n")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--research", required=True)
    parser.add_argument("--generation", required=True)
    args = parser.parse_args()
    print(assemble(args.research, args.generation, Storage().configure_environment()))
