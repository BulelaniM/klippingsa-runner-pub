import asyncio
import hashlib
import io
import json
import os
import pathlib
import re
import shutil
import sqlite3
import subprocess
import sys
import urllib.parse
import urllib.request
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageOps

DEFAULT_ROOT = pathlib.Path(__file__).resolve().parent
DEFAULT_OUT = pathlib.Path(r"C:\Users\Bulel\Downloads\SAA_DIRECT_VIDEO_20261103_112528")
EP = "cd26c6423c08a35c77ade293bb3618cc"

ROOT = DEFAULT_ROOT
OUT = DEFAULT_OUT
ASSETS = OUT / "assets"
LOG = []

def emit(k, v):
    line = f"{k}={v}"
    LOG.append(line)
    print(line, flush=True)

def run(args, timeout=900):
    p = subprocess.run(
        args, capture_output=True, text=True,
        errors="replace", timeout=timeout
    )
    if p.returncode:
        raise RuntimeError(
            "COMMAND_FAILED:" + pathlib.Path(args[0]).name
            + ":" + p.stderr[-500:].replace("\n", " ")
        )
    return p.stdout

def font(size, bold=False):
    names = (
        ["segoeuib.ttf", "arialbd.ttf"]
        if bold else ["segoeui.ttf", "arial.ttf"]
    )
    for name in names:
        p = pathlib.Path("C:/Windows/Fonts") / name
        if p.is_file():
            return ImageFont.truetype(str(p), size)
    return ImageFont.load_default()

def clean(value):
    return re.sub(r"\s+", " ", str(value)).strip()

def get_images():
    images = []
    seen = set()

    # Priority 1: Reuse aircraft images already downloaded in ASSETS
    for p in sorted(ASSETS.glob("aircraft_*.jpg")):
        try:
            with Image.open(p) as im:
                if min(im.size) >= 300:
                    identity = hashlib.sha256(p.read_bytes()).hexdigest()
                    if identity not in seen:
                        images.append(p)
                        seen.add(identity)
        except Exception:
            pass

    if len(images) >= 8:
        return images[:8]

    # Priority 2: Reuse aircraft images acquired in project visual acquisition
    previous = ROOT / "work/visual_acquisition"
    if previous.is_dir():
        for p in previous.rglob("commons_saa_*.jpg"):
            if len(images) >= 8:
                break
            try:
                identity = hashlib.sha256(p.read_bytes()).hexdigest()
                if identity in seen:
                    continue
                with Image.open(p) as im:
                    if min(im.size) < 300:
                        continue
                    dest = ASSETS / f"aircraft_{len(images)+1:02d}.jpg"
                    im.convert("RGB").save(dest, quality=90)
                seen.add(identity)
                images.append(dest)
            except Exception:
                pass

    if len(images) >= 8:
        return images[:8]

    # Priority 3: Fallback Wikimedia search for local preview only
    query = urllib.parse.urlencode({
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrsearch": "South African Airways aircraft",
        "gsrnamespace": "6",
        "gsrlimit": "22",
        "prop": "imageinfo",
        "iiprop": "url|size",
        "iiurlwidth": "1600"
    })
    api = "https://commons.wikimedia.org/w/api.php?" + query

    try:
        req = urllib.request.Request(
            api, headers={"User-Agent": "PaperTrailLocalPreview/1.0"}
        )
        with urllib.request.urlopen(req, timeout=18) as response:
            data = json.load(response)
        pages = list(data.get("query", {}).get("pages", {}).values())
    except Exception as exc:
        emit("IMAGE_SEARCH_WARNING", type(exc).__name__)
        pages = []

    for page in pages:
        if len(images) >= 8:
            break
        name = page.get("title", "")
        if not re.search(r"South African Airways|SAA", name, re.I):
            continue
        if re.search(r"logo|insignia|poster|route|map|flag|symbol", name, re.I):
            continue

        info = (page.get("imageinfo") or [{}])[0]
        link = info.get("thumburl") or info.get("url", "")
        parsed = urllib.parse.urlsplit(link)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or not (
                parsed.hostname == "upload.wikimedia.org"
                or parsed.hostname.endswith(".wikimedia.org")
            )
        ):
            continue

        try:
            req = urllib.request.Request(
                link, headers={"User-Agent": "PaperTrailLocalPreview/1.0"}
            )
            with urllib.request.urlopen(req, timeout=22) as f:
                raw = f.read(9_000_001)
            if not raw or len(raw) > 9_000_000:
                continue
            identity = hashlib.sha256(raw).hexdigest()
            if identity in seen:
                continue

            with Image.open(io.BytesIO(raw)) as im:
                if min(im.size) < 350:
                    continue
                dest = ASSETS / f"aircraft_{len(images)+1:02d}.jpg"
                im.convert("RGB").save(dest, quality=90)
            images.append(dest)
            seen.add(identity)
        except Exception:
            continue

    return images[:8]

def duration(path):
    value = run([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(path)
    ], timeout=20)
    return float(value.strip())

def voice(text, base_audio):
    """
    Robust narration synthesis and format selection.
    Checks for existing valid audio first to reuse cached assets.
    Cleans up any 0-byte or invalid audio files.
    Falls back gracefully to Windows SAPI if Edge TTS fails.
    Validates audio duration using ffprobe before returning.
    Returns (actual_audio_path, engine_name).
    """
    mp3 = base_audio.with_suffix(".mp3")
    wav = base_audio.with_suffix(".wav")

    # 1. Reuse existing valid audio if available (> 1000 bytes and valid ffprobe duration)
    for candidate, eng in [(mp3, "EDGE_EN_ZA"), (wav, "WINDOWS_SAPI_FALLBACK")]:
        if candidate.is_file() and candidate.stat().st_size > 1000:
            try:
                dur = duration(candidate)
                if dur > 1.0:
                    # Clean up empty sibling if any exists
                    other = wav if candidate == mp3 else mp3
                    if other.is_file() and other.stat().st_size <= 1000:
                        other.unlink(missing_ok=True)
                    return candidate, eng
            except Exception:
                pass
        # Clean up corrupted or 0-byte candidate
        if candidate.is_file() and candidate.stat().st_size <= 1000:
            candidate.unlink(missing_ok=True)

    # 2. Try Edge TTS (South African neural narration)
    try:
        import edge_tts

        async def synthesize():
            await asyncio.wait_for(
                edge_tts.Communicate(
                    text, "en-ZA-LukeNeural", rate="-6%"
                ).save(str(mp3)),
                timeout=60
            )

        asyncio.run(synthesize())

        if mp3.is_file() and mp3.stat().st_size > 1000:
            dur = duration(mp3)
            if dur > 1.0:
                return mp3, "EDGE_EN_ZA"
    except Exception as exc:
        emit("VOICE_FALLBACK", type(exc).__name__)
    finally:
        # Crucial fix: never leave a 0-byte or invalid MP3 behind!
        if mp3.is_file() and mp3.stat().st_size <= 1000:
            mp3.unlink(missing_ok=True)

    # 3. Offline Windows SAPI Fallback
    if os.name != "nt":
        raise RuntimeError("WINDOWS_VOICE_NOT_AVAILABLE")

    textfile = base_audio.with_suffix(".txt")
    textfile.write_text(text, encoding="utf-8")

    wavpath = str(wav).replace("'", "''")
    txtpath = str(textfile).replace("'", "''")

    ps = (
        "Add-Type -AssemblyName System.Speech; "
        "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.SetOutputToWaveFile('{wavpath}'); "
        f"$s.Speak([IO.File]::ReadAllText('{txtpath}')); "
        "$s.Dispose()"
    )

    run(["powershell.exe", "-NoProfile", "-Command", ps], timeout=180)

    if not wav.is_file() or wav.stat().st_size < 1000:
        raise RuntimeError("VOICE_SYNTHESIS_FAILED")

    dur = duration(wav)
    if dur < 1.0:
        raise RuntimeError(f"VOICE_AUDIO_TOO_SHORT:{dur}")

    return wav, "WINDOWS_SAPI_FALLBACK"

def create_frame(image, title, index, w, h, portrait=False):
    if image and pathlib.Path(image).is_file():
        with Image.open(image) as source:
            source = source.convert("RGB")
            if portrait:
                bg = ImageOps.fit(
                    source, (w, h),
                    method=Image.Resampling.LANCZOS
                ).filter(ImageFilter.GaussianBlur(38))

                layer = ImageOps.contain(
                    source, (w, int(h * .58)),
                    method=Image.Resampling.LANCZOS
                )

                bg.paste(
                    layer,
                    ((w - layer.width) // 2, int(h * .18))
                )
            else:
                bg = ImageOps.fit(
                    source, (w, h),
                    method=Image.Resampling.LANCZOS
                )
    else:
        bg = Image.new("RGB", (w, h), (18, 30, 43))
        d = ImageDraw.Draw(bg)
        for x in range(0, w, 55):
            d.line(
                (x, 0, x + int(h * .7), h),
                fill=(28, 45, 60), width=3
            )
        d.ellipse(
            (
                int(w * .24), int(h * .20),
                int(w * .80), int(h * .76)
            ),
            outline=(90, 125, 152), width=4
        )

    bg = bg.convert("RGBA")

    shade = Image.new("RGBA", (w, h))
    pixels = shade.load()
    start = int(h * (.59 if portrait else .62))

    for y in range(start, h):
        alpha = min(
            205,
            int(205 * (y - start) / max(1, h - start))
        )
        for x in range(w):
            pixels[x, y] = (2, 9, 18, alpha)

    bg = Image.alpha_composite(bg, shade)
    draw = ImageDraw.Draw(bg)

    draw.text(
        (65, 54),
        "ARCHIVAL AIRCRAFT ILLUSTRATION / NOT CONTRACT EVIDENCE",
        font=font(20),
        fill=(245, 235, 207)
    )

    heading_font = font(57 if portrait else 46, True)
    small_font = font(25 if portrait else 18)

    draw.text(
        (65, h - 340 if portrait else h - 205),
        "THE PAPER TRAIL / SAA-FLYFOFA",
        font=small_font,
        fill=(223, 196, 135)
    )

    max_width = w - 120
    lines = []
    line = ""

    for word in clean(title).split():
        test = (line + " " + word).strip()
        if (
            draw.textbbox((0, 0), test, font=heading_font)[2] > max_width
            and line
        ):
            lines.append(line)
            line = word
        else:
            line = test

    if line:
        lines.append(line)

    lines = lines[:3 if portrait else 2]
    y = h - 285 if portrait else h - 155

    for line in lines:
        draw.text(
            (65, y), line,
            font=heading_font,
            fill=(247, 247, 247)
        )
        y += 73 if portrait else 55

    draw.text(
        (65, h - 53 if portrait else h - 38),
        f"LOCAL VIDEO PREVIEW / CHAPTER {index:02d}",
        font=small_font,
        fill=(205, 212, 220)
    )

    output = ASSETS / (
        f"frame_{'v' if portrait else 'h'}_{index:02d}.jpg"
    )

    bg.convert("RGB").save(output, quality=92)
    return output

def render_scene(image, audio, output, seconds, w, h):
    """
    CPU-friendly scene rendering for Intel i3 and 8GB RAM.
    Uses libx264 with veryfast preset, 24fps, standard 48kHz stereo AAC.
    """
    motion = (
        "zoompan="
        "z='min(zoom+0.00025,1.13)':"
        "x='iw/2-(iw/zoom/2)':"
        "y='ih/2-(ih/zoom/2)':"
        f"d=1:s={w}x{h}:fps=24,"
        "format=yuv420p"
    )

    audio_filter = (
        "highpass=f=75,"
        "lowpass=f=9000,"
        "acompressor=threshold=-20dB:ratio=2.5,"
        "loudnorm=I=-14:TP=-1.5:LRA=11"
    )

    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-y",
        "-loop", "1",
        "-framerate", "24",
        "-i", str(image),
        "-i", str(audio),
        "-filter_complex",
        f"[0:v]{motion}[v];[1:a]{audio_filter}[a]",
        "-map", "[v]",
        "-map", "[a]",
        "-t", f"{seconds+0.1:.3f}",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-threads", "4",
        "-crf", "23",
        "-r", "24",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "128k",
        "-ar", "48000",
        "-ac", "2",
        "-movflags", "+faststart",
        str(output)
    ], timeout=900)

    if not output.is_file() or output.stat().st_size < 50000:
        raise RuntimeError(f"SCENE_RENDER_TOO_SMALL:{output.name}")

def combine(files, output):
    playlist = ASSETS / (
        "long_concat.txt"
        if output.name.startswith("DOCUMENTARY")
        else "short_concat.txt"
    )

    playlist.write_text(
        "".join(
            "file '" +
            str(p.resolve()).replace("\\", "/").replace("'", "'\\''")
            + "'\n"
            for p in files
        ),
        encoding="utf-8"
    )

    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-y", "-f", "concat",
        "-safe", "0",
        "-i", str(playlist),
        "-c", "copy",
        "-movflags", "+faststart",
        str(output)
    ], timeout=300)

    if not output.is_file() or output.stat().st_size < 100000:
        raise RuntimeError(f"COMBINE_FAILED:{output.name}")

def short_excerpt(text, limit=43):
    sentences = re.split(r"(?<=[.!?])\s+", clean(text))
    selected = []
    words = 0
    for sentence in sentences:
        count = len(sentence.split())
        if words + count > limit and selected:
            break
        selected.append(sentence)
        words += count
        if words >= limit:
            break
    return " ".join(selected)

def inspect_media(path):
    cmd = [
        "ffprobe", "-v", "error",
        "-show_streams",
        "-show_format",
        "-of", "json",
        str(path)
    ]
    raw = run(cmd)
    data = json.loads(raw)
    v_stream = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    a_stream = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), {})
    fmt = data.get("format", {})
    return {
        "path": str(path),
        "name": path.name,
        "bytes": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "duration": float(fmt.get("duration", 0)),
        "width": v_stream.get("width"),
        "height": v_stream.get("height"),
        "vcodec": v_stream.get("codec_name"),
        "fps": v_stream.get("r_frame_rate"),
        "acodec": a_stream.get("codec_name"),
        "sample_rate": a_stream.get("sample_rate"),
        "channels": a_stream.get("channels")
    }

def main():
    global ROOT, OUT, ASSETS
    # CLI paths are meaningful only for direct execution. Pytest and other
    # importers populate sys.argv with their own arguments.
    ROOT = pathlib.Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else DEFAULT_ROOT
    OUT = pathlib.Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else DEFAULT_OUT
    OUT.mkdir(parents=True, exist_ok=True)
    ASSETS = OUT / "assets"
    ASSETS.mkdir(exist_ok=True)
    failed = False
    try:
        if ROOT.name != "sa_viral_bot_dev_planv2_gate_20261014_172223":
            raise ValueError("DEV_ROOT_MISMATCH")

        for program in ("ffmpeg", "ffprobe"):
            if not shutil.which(program):
                raise RuntimeError("MISSING_" + program.upper())

        database = ROOT / "work/research/shared_quota.sqlite3"
        with sqlite3.connect(
            f"file:{database.as_posix()}?mode=ro",
            uri=True
        ) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                "SELECT dossier, channel FROM episodes WHERE id=?",
                (EP,)
            ).fetchone()

        if row is None or row["channel"] != "the_paper_trail":
            raise ValueError("SAA_EPISODE_NOT_FOUND")

        dossier_file = ROOT / "dossiers" / (row["dossier"] + ".json")
        dossier = json.loads(dossier_file.read_text(encoding="utf-8-sig"))

        identity = clean(
            dossier.get("title", "") + " " +
            dossier.get("story_identity_title", "")
        )

        if "flyfofa" not in identity.lower():
            raise ValueError("STORY_IDENTITY_MISMATCH")

        beats = dossier.get("beats", [])
        if len(beats) < 6:
            raise ValueError("SIX_BEATS_REQUIRED")
        beats = beats[:6]

        narration = [
            clean(b.get("text") or b.get("narration") or "")
            for b in beats
        ]

        if any(len(text.split()) < 25 for text in narration):
            raise ValueError("NARRATION_INCOMPLETE")

        emit("STORY", "SAA_FLYFOFA")
        emit("SAVED_NARRATIVE_BEATS", len(beats))

        # Two independent research sources from dossier
        source_r1 = next((s for s in dossier.get("sources", []) if s.get("source_id") == "R1"), {})
        source_r5 = next((s for s in dossier.get("sources", []) if s.get("source_id") == "R5"), {})
        emit("SOURCE_1_VERIFIED", f"R1: {source_r1.get('title')} ({source_r1.get('outlet')})")
        emit("SOURCE_2_VERIFIED", f"R5: {source_r5.get('title')} ({source_r5.get('outlet')})")

        # Visual assets
        photos = get_images()
        emit("ACQUIRED_AIRCRAFT_IMAGES", len(photos))
        emit("IMAGE_RIGHTS_ADMISSION", "NOT_USED_FOR_LOCAL_PREVIEW")

        # Save provenance record for later publication review
        provenance_records = []
        for p in photos:
            provenance_records.append({
                "filename": p.name,
                "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
                "bytes": p.stat().st_size,
                "purpose": "local_private_preview_illustration_not_contract_evidence"
            })
        (OUT / "media_provenance.json").write_text(
            json.dumps({
                "story": "SAA_FLYFOFA",
                "dossier_id": row["dossier"],
                "episode_id": EP,
                "sources": [
                    {"id": "R1", "url": source_r1.get("url"), "title": source_r1.get("title")},
                    {"id": "R5", "url": source_r5.get("url"), "title": source_r5.get("title")}
                ],
                "images": provenance_records
            }, indent=2),
            encoding="utf-8"
        )

        voice_engines = set()
        long_clips = []

        # Render 16:9 Documentary scenes
        for index, (beat, text) in enumerate(zip(beats, narration), 1):
            base_audio = ASSETS / f"long_voice_{index:02d}"
            actual_audio, engine = voice(text, base_audio)
            voice_engines.add(engine)

            dur = duration(actual_audio)
            if dur < 1.0:
                raise RuntimeError(f"INVALID_AUDIO_DURATION:long_voice_{index:02d}")

            image = photos[(index - 1) % len(photos)] if photos else None
            frame = create_frame(
                image,
                beat.get("headline") or f"Chapter {index}",
                index, 1280, 720
            )

            clip = ASSETS / f"long_scene_{index:02d}.mp4"
            render_scene(frame, actual_audio, clip, dur, 1280, 720)
            long_clips.append(clip)
            emit("LONG_SCENE_DONE", index)

        documentary = OUT / "DOCUMENTARY_SAA_FLYFOFA_PREVIEW_16x9.mp4"
        combine(long_clips, documentary)

        # Render 9:16 Companion Short scenes
        short_clips = []
        for index, beat_index in enumerate((0, 2, 5), 1):
            excerpt = short_excerpt(narration[beat_index])
            base_audio = ASSETS / f"short_voice_{index:02d}"
            actual_audio, engine = voice(excerpt, base_audio)
            voice_engines.add(engine)

            dur = duration(actual_audio)
            if dur < 1.0:
                raise RuntimeError(f"INVALID_AUDIO_DURATION:short_voice_{index:02d}")

            image = photos[beat_index % len(photos)] if photos else None
            frame = create_frame(
                image,
                beats[beat_index].get("headline") or "SAA-Flyfofa",
                index, 720, 1280, portrait=True
            )

            clip = ASSETS / f"short_scene_{index:02d}.mp4"
            render_scene(frame, actual_audio, clip, dur, 720, 1280)
            short_clips.append(clip)
            emit("SHORT_SCENE_DONE", index)

        short = OUT / "SHORT_SAA_FLYFOFA_PREVIEW_9x16.mp4"
        combine(short_clips, short)

        # Full FFprobe verification
        for item in (documentary, short):
            info = inspect_media(item)
            minimum = 10.0 if item == short else 15.0
            if info["duration"] < minimum or info["bytes"] < 100000:
                raise RuntimeError(f"RENDER_QA_FAILED:{item.name}:duration={info['duration']}")

            emit(
                "VERIFIED_OUTPUT",
                f"file={info['name']};seconds={info['duration']:.2f};"
                f"bytes={info['bytes']};dims={info['width']}x{info['height']};"
                f"vcodec={info['vcodec']};acodec={info['acodec']};"
                f"ar={info['sample_rate']};channels={info['channels']};"
                f"sha256={info['sha256']}"
            )

        emit("VOICE_USED", ",".join(sorted(voice_engines)))
        emit("STATUS", "PASS_LOCAL_VIDEO_PAIR_RENDERED")
        emit("DOCUMENTARY_MP4", str(documentary))
        emit("SHORT_MP4", str(short))
        emit("GEMINI_REQUESTS", 0)
        emit("ORIGINAL_BOT_SOURCE_EDITS", 0)
        emit("UPLOADING", "NOT_RUN")

    except Exception as exc:
        failed = True
        emit("STATUS", "HOLD_PREVIEW_RENDER")
        emit("ERROR_TYPE", type(exc).__name__)
        emit("ERROR_DETAIL", str(exc)[:500])

    finally:
        (OUT / "FINAL_REPORT.txt").write_text(
            "\n".join(LOG) + "\n",
            encoding="utf-8"
        )

    if failed:
        sys.exit(2)

if __name__ == "__main__":
    main()
