"""Opt-in clip-led revisions: two brief bridges and visual identification cards."""
import copy
import hashlib
import json
from pathlib import Path
import re
import subprocess
import uuid

from klippingsa_owner_voice import transcript_check


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def first_sentence(chunk):
    text = re.split(r"(?<=[.!?])\s+", chunk["text"].strip(), maxsplit=1)[0]
    words = chunk.get("words", [])
    for index in range(len(words)):
        selected = words[:index+1]
        observed = " ".join(w.get("word", w.get("text", "")).strip() for w in selected)
        check = transcript_check(text, observed)
        if check["status"] == "PASS":
            start, end = max(0, selected[0]["start"]-.04), selected[-1]["end"]+.08
            if end - start > 6.5:
                raise ValueError("Brief bridge exceeds 6.5 seconds; choose a shorter complete sentence")
            return text, observed, start, end, check
    raise ValueError("No word-aligned complete first sentence in verified narration")


def adapt(config_path, storage, *, portraits=None, outro=None, participants=None):
    cfg = read(storage.input(config_path))
    manifest = copy.deepcopy(read(storage.input(cfg["research_manifest"])))
    if manifest.get("participants") and all(isinstance(p,str) for p in manifest["participants"]):
        manifest["story_participants"] = manifest.pop("participants")
    if cfg.get("channel") != "klippingsa" or manifest.get("channel") != "klippingsa":
        raise ValueError("KlippingSA-only revision")
    folder = storage.output("profiles/clip_led_" + uuid.uuid4().hex[:10])
    folder.mkdir(parents=True)
    project = next(p for p in manifest["projects"] if p["kind"] == "long")
    project["measured_outro_duck"] = True
    keep = {"spark_setup", "ltido_response_setup", "second_response_setup"}
    segments = []
    for original in project["segments"]:
        segment = copy.deepcopy(original)
        if segment.get("narration_path"):
            if segment["id"] not in keep:
                continue
            receipt_path = storage.input(segment["narration_receipt_path"])
            receipt = read(receipt_path)
            source = storage.input(segment["narration_path"])
            if sha(receipt_path) != segment["narration_receipt_sha256"] or sha(source) != receipt["wav_sha256"]:
                raise ValueError("Verified parent narration changed")
            text, observed, start, end, check = first_sentence(receipt)
            audio = folder / (segment["id"] + ".wav")
            subprocess.run(["ffmpeg", "-nostdin", "-n", "-v", "error", "-ss", f"{start:.6f}", "-t", f"{end-start:.6f}",
                "-i", str(source), "-af", "afade=t=in:d=0.015,afade=t=out:st="+str(max(0,end-start-.025))+":d=0.025",
                "-ar", "24000", "-ac", "1", str(audio)], check=True, timeout=30)
            trimmed = {**receipt, "text": text, "observed_text": observed, "text_sha256": hashlib.sha256(text.encode()).hexdigest(),
                "wav_sha256": sha(audio), "transcript_check": check, "duration_seconds": end-start,
                "parent_wav_sha256": sha(source), "parent_voice_window": [start,end], "identity_verified": False}
            trimmed["words"] = [{**w,"start":w["start"]-start,"end":w["end"]-start}
                                for w in receipt["words"] if start <= w["start"] and w["end"] <= end]
            rp = folder / (segment["id"] + ".receipt.json")
            rp.write_text(json.dumps(trimmed, indent=2), encoding="utf-8")
            segment.update(text=text, narration_text=text, narration_path=str(audio), narration_sha256=sha(audio),
                narration_text_sha256=trimmed["text_sha256"], narration_receipt_path=str(rp), narration_receipt_sha256=sha(rp))
        segments.append(segment)
    from tools.klippingsa_drama_production import story_card
    people = participants or manifest.get("story_participants")
    if not people or len(people) != 2:
        raise ValueError("Two source-identified participants required")
    sources = {s["source_id"]:s for s in manifest["sources"]}
    portraits = dict(portraits or {})
    for segment in segments:
        role = segment["id"].removesuffix("_setup")
        source = sources[segment["source_id"]]
        beat = {"role": role, "source": {"media_sha256": source["sha256"],
            "publisher": segment.get("display_label") or "Source clip", "published": segment["published"]}}
        layout = story_card(folder, beat, "", people, cadence_seconds=cfg.get("drama_cadence_seconds",12))
        layout["minimum_layout_hold_seconds"] = 2
        if role not in portraits:
            from PIL import Image
            still = folder / (role+"_source_frame.png")
            source_clip = next(s for s in segments if s["id"] == role)
            subprocess.run(["ffmpeg","-nostdin","-n","-v","error","-ss",str(source_clip["source_start"]+.1),
                "-i",str(storage.input(source["path"])),"-frames:v","1",str(still)],check=True,timeout=30)
            with Image.open(still) as picture:
                width,height=picture.size
            portraits[role]={"path":str(still),"sha256":sha(still),"crop":[0,0,width,height],
                             "label":"SOURCE FRAME","note":"FRAME FROM THIS CLIP"}
        if portraits and role in portraits:
            from PIL import Image, ImageDraw, ImageFont, ImageFilter
            record = portraits[role]
            if record.get("participants") is not None and record["participants"] != people:
                raise ValueError("Portrait belongs to a different story's participants")
            image_path = storage.input(record["path"])
            if sha(image_path) != record["sha256"]:
                raise ValueError("Portrait provenance asset changed")
            background = Image.open(layout["background_path"]).convert("RGB")
            photo = Image.open(image_path).convert("RGB").crop(tuple(record["crop"]))
            photo.thumbnail((376,525), Image.Resampling.LANCZOS)
            x,y = 1482+(376-photo.width)//2,325
            shadow = Image.new("RGBA",background.size)
            sd = ImageDraw.Draw(shadow);sd.rounded_rectangle((x-9,y-9,x+photo.width+9,y+photo.height+9),radius=23,fill="#ff49aa")
            background=Image.alpha_composite(background.convert("RGBA"),shadow.filter(ImageFilter.GaussianBlur(8)))
            mask=Image.new("L",photo.size);ImageDraw.Draw(mask).rounded_rectangle((0,0,photo.width,photo.height),radius=18,fill=255)
            background.paste(photo,(x,y),mask)
            draw=ImageDraw.Draw(background);font=lambda n:ImageFont.truetype("C:/Windows/Fonts/arialbd.ttf",n)
            draw.text((1465,267),record["label"],font=font(35),fill="#ffffff")
            draw.text((1465,885),record.get("note","SOURCE PORTRAIT"),font=font(22),fill="#b9c4d5")
            background.convert("RGB").save(layout["background_path"])
            layout["background_sha256"]=sha(Path(layout["background_path"]))
            layout["portrait_provenance"]={k:record[k] for k in ("path","sha256","label","note")}
        layout.pop("alternate_full_frame_seconds",None) if segment.get("narration_path") else None
        if role == "first_exchange":
            layout.pop("alternate_full_frame_seconds",None)  # Keep caller identification visible throughout.
        segment["visual_layout"] = layout
    project["segments"] = segments
    if outro:
        source=storage.input(outro)
        target=folder/"supplied_outro_quiet.mp4"
        subprocess.run(["ffmpeg","-nostdin","-n","-v","error","-i",str(source),"-c:v","copy",
            "-af","loudnorm=I=-23:TP=-3:LRA=7,afade=t=out:st=11.2:d=0.8","-c:a","aac","-b:a","192k",str(target)],check=True,timeout=40)
        project["long_finish"].update(path=str(target),sha256=sha(target))
    manifest["script"]["sections"]=[{"beat_type":s["beat_type"],"text":s["text"],"evidence_ids":s["evidence_ids"]} for s in segments]
    mp=folder/"story_manifest.json";mp.write_text(json.dumps(manifest,indent=2),encoding="utf-8")
    cfg.update(research_manifest=str(mp),output_root=str(storage.output("renders/clip_led")),drama_clip_led=True)
    cp=folder/"config.json";cp.write_text(json.dumps(cfg,indent=2),encoding="utf-8")
    return str(cp)
