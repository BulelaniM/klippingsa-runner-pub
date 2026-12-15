"""Modal Cloud Renderer for Paper Trail v2 (Bravos Engine, 1080p / 60fps).

Renders ONLY the `paper_trail` investigative episode remotely on Modal,
extracts representative review frames, and saves the verified MP4 locally.
Strictly enforces SA_BOT_NO_UPLOAD=1 and SA_BOT_NO_PUBLISH=1 (never uploads/publishes).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import modal

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

app = modal.App("paper-trail-bravos-v2-render", include_source=False)

render_image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("ffmpeg", "fonts-dejavu-core")
    .pip_install(
        "Pillow",
        "numpy",
        "opencv-python-headless",
        "pydantic",
        "playwright",
        "edge-tts",
    )
    .run_commands("playwright install chromium --with-deps")
    .env({
        "SA_BOT_NO_UPLOAD": "1",
        "SA_BOT_NO_PUBLISH": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": "/app",
    })
    .add_local_dir(
        ROOT / "v2_bravos_engine",
        "/app/v2_bravos_engine",
        ignore=[
            "out",
            "out/**",
            "cache/beats",
            "cache/beats/**",
            "cache/audio",
            "cache/audio/**",
            "cache/frames",
            "cache/frames/**",
            "cache/pip",
            "cache/pip/**",
            "cache/pip_frames",
            "cache/pip_frames/**",
            "cache/sfx",
            "cache/sfx/**",
            "**/__pycache__",
            "**/__pycache__/**",
            "*.bak",
        ],
    )
    .add_local_file(
        ROOT / "dossiers" / "paper_trail_story.txt",
        "/app/dossiers/paper_trail_story.txt",
    )
    .add_local_file(
        ROOT / "dossiers" / "paper_trail_bravos_storyboard.json",
        "/app/dossiers/paper_trail_bravos_storyboard.json",
    )
    .add_local_file(
        ROOT / "config" / "brand_identity.json",
        "/app/config/brand_identity.json",
    )
)


@app.function(
    image=render_image,
    cpu=8,
    memory=16384,
    timeout=2400,
    retries=0,
    max_containers=1,
    serialized=True,
)
def render_paper_trail_modal(
    fps: int = 60,
    proof_mode: bool = False,
    storyboard_override: dict[str, Any] | None = None,
    source_text_override: str | None = None,
    facts_override: list[dict[str, Any]] | None = None,
    tts_cache_files: dict[str, bytes] | None = None,
    clip_files: dict[str, bytes] | None = None,
    plate_files: dict[str, bytes] | None = None,
) -> dict[str, Any]:
    """Execute the full 1080p/60fps Bravos Engine v2 render for paper_trail inside Modal."""
    import copy
    import json
    import os
    import subprocess
    import sys
    import time
    from pathlib import Path

    os.environ["SA_BOT_NO_UPLOAD"] = "1"
    os.environ["SA_BOT_NO_PUBLISH"] = "1"
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    os.environ.pop("SA_BOT_EXTERNAL_MEDIA_ROOT", None)
    os.environ["SA_BOT_SKIP_WHISPER_TTS_QC"] = "1"
    os.environ.setdefault("SA_BOT_RENDER_WORKERS", "6")

    app_root = Path("/app")
    if str(app_root) not in sys.path:
        sys.path.insert(0, str(app_root))

    if tts_cache_files:
        tts_dir = app_root / "v2_bravos_engine" / "cache" / "tts"
        tts_dir.mkdir(parents=True, exist_ok=True)
        for fname, raw_bytes in tts_cache_files.items():
            safe_name = Path(fname).name
            if safe_name and isinstance(raw_bytes, (bytes, bytearray)):
                (tts_dir / safe_name).write_bytes(bytes(raw_bytes))

    if clip_files:
        clip_dir = app_root / "work" / "private_research" / "paper_trail"
        clip_dir.mkdir(parents=True, exist_ok=True)
        for cname, raw_bytes in clip_files.items():
            safe_name = Path(cname).name
            if safe_name and isinstance(raw_bytes, (bytes, bytearray)):
                (clip_dir / safe_name).write_bytes(bytes(raw_bytes))

    if plate_files:
        plate_dir = app_root / "work" / "private_research" / "paper_trail" / "plates"
        plate_dir.mkdir(parents=True, exist_ok=True)
        for pname, raw_bytes in plate_files.items():
            safe_pname = Path(pname).name
            if safe_pname and isinstance(raw_bytes, (bytes, bytearray)):
                (plate_dir / safe_pname).write_bytes(bytes(raw_bytes))

    from v2_bravos_engine import schema
    from v2_bravos_engine.assemble import assemble_storyboard_video, get_video_info
    from v2_bravos_engine.audio_mixer import mix_soundtrack
    from v2_bravos_engine.html_renderer import render_storyboard_beats
    from v2_bravos_engine.qc import check_audio_qc, check_grounding, check_video_qc
    from v2_bravos_engine.readability import check_readability
    from v2_bravos_engine.script_engine import build_name_allowlist
    from v2_bravos_engine.timing import build_timeline
    from v2_bravos_engine.tts_chunks import process_storyboard_tts

    t0 = time.perf_counter()

    story_path = app_root / "dossiers" / "paper_trail_story.txt"
    sb_path = app_root / "dossiers" / "paper_trail_bravos_storyboard.json"
    if source_text_override:
        source_text = str(source_text_override)
        story_path.parent.mkdir(parents=True, exist_ok=True)
        story_path.write_text(source_text, encoding="utf-8")
    else:
        source_text = story_path.read_text(encoding="utf-8")

    if storyboard_override is not None:
        storyboard = copy.deepcopy(storyboard_override)
        sb_path.parent.mkdir(parents=True, exist_ok=True)
        sb_path.write_text(json.dumps(storyboard, indent=2), encoding="utf-8")
    else:
        storyboard = json.loads(sb_path.read_text(encoding="utf-8"))

    # Validate storyboard schema before rendering (schema.py expects canonical storyboard fps=30; timeline renders at target fps)
    storyboard["fps"] = 30
    schema.validate(storyboard)
    readability_res = check_readability(storyboard)

    # Grounding facts extracted from the active story dossier/report
    facts = facts_override or []
    grounding_res = check_grounding(
        storyboard,
        facts=facts,
        source_text=source_text,
        name_allowlist=build_name_allowlist(source_text, facts),
    )

    # Resolve clip references relative to /app (including Windows D:\ external-drive paths)
    for beat in storyboard.get("beats", []):
        vis = beat.get("visual", {})
        if "clip" in vis and vis["clip"]:
            raw_clip = str(vis["clip"])
            clip_name = raw_clip.replace("\\", "/").rsplit("/", 1)[-1]
            staged_clip = (app_root / "work" / "private_research" / "paper_trail" / clip_name).resolve()
            if staged_clip.is_file():
                vis["clip"] = str(staged_clip)
            else:
                clip_p = Path(raw_clip)
                if not clip_p.is_absolute():
                    vis["clip"] = str((app_root / clip_p).resolve())
        for vis_key in ("cropped_png_path", "photo_path", "bg_image_path", "cutout_path", "inset_cutout_path", "scan_image_path"):
            if vis.get(vis_key):
                plate_name = str(vis[vis_key]).replace("\\", "/").rsplit("/", 1)[-1]
                staged_plate = (app_root / "work" / "private_research" / "paper_trail" / "plates" / plate_name).resolve()
                if staged_plate.is_file():
                    vis[vis_key] = str(staged_plate)

    # 1. TTS chunks (uses pre-synthesized Chatterbox WAVs written above)
    print("[MODAL_BRAVOS] 1/6 Processing TTS chunks...", flush=True)
    tts_results = process_storyboard_tts(storyboard)

    # 2. Timeline at target fps (60fps)
    print(f"[MODAL_BRAVOS] 2/6 Building {fps}fps timeline...", flush=True)
    timeline = build_timeline(storyboard, tts_results, fps=fps)

    # 3. Layered audio mix (-26dB drone bed ducking to -32dB, real SFX, SABC soundbite)
    print("[MODAL_BRAVOS] 3/6 Mixing layered audio soundtrack...", flush=True)
    out_dir = app_root / "v2_bravos_engine" / "out" / "modal_paper_trail"
    out_dir.mkdir(parents=True, exist_ok=True)
    mix_wav = mix_soundtrack(timeline, out_dir=out_dir)
    audio_qc = check_audio_qc(timeline, mix_wav)

    # 4. Render 1080p / 60fps HTML/Playwright & FFmpeg beats
    print("[MODAL_BRAVOS] 4/6 Rendering 1080p/60fps beats via Playwright + FFmpeg...", flush=True)
    cache_beats = out_dir / "beats"
    beat_mp4s = render_storyboard_beats(
        timeline,
        fps=fps,
        proof_mode=proof_mode,
        cache_dir=cache_beats,
    )

    # 5. Assemble final video
    print("[MODAL_BRAVOS] 5/6 Assembling final MP4...", flush=True)
    out_mp4 = out_dir / "paper_trail_modal_v2.mp4"
    assemble_storyboard_video(beat_mp4s, mix_wav, out_mp4, fps=fps)

    render_elapsed = time.perf_counter() - t0

    # 6. Video & Post-AAC Audio QC + telemetry
    print("[MODAL_BRAVOS] 6/6 Running QC & extracting review frames...", flush=True)
    audio_qc_mp4 = check_audio_qc(timeline, out_mp4)
    video_qc = check_video_qc(out_mp4, timeline, fps=fps)
    video_info = get_video_info(out_mp4)

    # 7. Extract 1 representative PNG frame per beat for Gemini visual inspection
    frames: dict[str, bytes] = {}
    for idx, beat in enumerate(timeline.get("beats", []), 1):
        b_start_ms = beat.get("visual_start_ms", 0)
        b_end_ms = beat.get("end_ms", b_start_ms + 2000)
        sample_s = min((b_end_ms - 250) / 1000.0, (b_start_ms + 2200) / 1000.0)
        sample_s = max(b_start_ms / 1000.0 + 0.1, sample_s)
        frame_path = out_dir / f"beat_{idx:02d}.png"
        subprocess.run(
            [
                "ffmpeg", "-y", "-nostdin", "-hide_banner",
                "-ss", f"{sample_s:.3f}",
                "-i", str(out_mp4),
                "-frames:v", "1",
                str(frame_path),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        frames[f"beat_{idx:02d}.png"] = frame_path.read_bytes()

    qc_report = {
        "channel": "paper_trail",
        "backend": "modal",
        "fps": fps,
        "render_seconds": round(render_elapsed, 2),
        "checks": {
            "grounding": grounding_res,
            "readability": readability_res,
            "audio_gate": audio_qc,
            "audio_gate_mp4": audio_qc_mp4,
            "video_gate": video_qc,
            "words_per_beat_le_16": all(
                len(b.get("narration", "").split()) <= 16
                for b in storyboard.get("beats", [])
            ),
        },
        "audio_loudness": audio_qc_mp4.get("loudness", audio_qc.get("loudness", {})),
        "video_info": video_info,
        "all_passed": bool(
            grounding_res.get("valid")
            and readability_res.get("status") == "PASS"
            and audio_qc.get("valid")
            and audio_qc_mp4.get("valid")
            and video_qc.get("valid")
        ),
    }

    return {
        "mp4_bytes": out_mp4.read_bytes(),
        "qc_report": qc_report,
        "timeline": timeline,
        "frames": frames,
    }


def _collect_tts_cache_files(storyboard: dict[str, Any] | None = None) -> dict[str, bytes]:
    """Bundle local cached WAVs, Chatterbox receipts, and trim markers for upload to Modal worker."""
    import hashlib
    import re
    from v2_bravos_engine.tts_chunks import (
        PAPER_TRAIL_VOICE_TAG,
        _resolve_cache_dir,
        normalize_for_speech,
    )

    candidate_dirs = [_resolve_cache_dir(None), ROOT / "v2_bravos_engine" / "cache" / "tts"]
    tts_dirs: list[Path] = []
    for d in candidate_dirs:
        if d.is_dir() and d not in tts_dirs:
            tts_dirs.append(d)

    files: dict[str, bytes] = {}
    beats = storyboard.get("beats", []) if isinstance(storyboard, dict) else []
    if beats and tts_dirs:
        for beat in beats:
            if not isinstance(beat, dict) or beat.get("type") == "PIP_QUOTE":
                continue
            narration = str(beat.get("narration") or "").strip()
            if not narration:
                continue
            cleaned_narr = re.sub(
                r"https?://\S+|\bpic\.twitter\.com/\S+|\bt\.co/\S+|\(@[A-Za-z0-9_]+\)|(?<!\w)@[A-Za-z0-9_]{2,}|\bSubscribe\s*&\s*Follow\b",
                " ",
                narration,
                flags=re.IGNORECASE,
            )
            cleaned_narr = re.sub(r"\s+", " ", cleaned_narr).strip()
            spoken = normalize_for_speech(cleaned_narr or narration)
            ckey = hashlib.sha1(f"{spoken}:{PAPER_TRAIL_VOICE_TAG}".encode("utf-8")).hexdigest()
            for suffix in (".wav", ".wav.chatterbox.json", ".wav.trimmed"):
                fname = f"{ckey}{suffix}"
                if fname in files:
                    continue
                for td in tts_dirs:
                    p = td / fname
                    if p.is_file():
                        files[fname] = p.read_bytes()
                        break
        return files

    for td in tts_dirs:
        for p in td.iterdir():
            if p.is_file() and (p.suffix == ".wav" or p.name.endswith(".chatterbox.json")) and p.name not in files:
                files[p.name] = p.read_bytes()
    return files


def _collect_plate_files(storyboard: dict[str, Any] | None) -> dict[str, bytes]:
    """Bundle local forensic plate PNGs, real SA photos, cutouts, and doc scans referenced in storyboard for Modal."""
    files: dict[str, bytes] = {}
    if not isinstance(storyboard, dict):
        return files
    for beat in storyboard.get("beats", []):
        vis = beat.get("visual", {})
        if not isinstance(vis, dict):
            continue
        for vis_key in ("cropped_png_path", "photo_path", "bg_image_path", "cutout_path", "inset_cutout_path", "scan_image_path"):
            p_str = vis.get(vis_key)
            if not p_str:
                continue
            p = Path(str(p_str))
            if not p.is_absolute():
                p = ROOT / p
            if p.is_file() and p.name not in files:
                files[p.name] = p.read_bytes()
    return files


def _collect_clip_files(storyboard: dict[str, Any] | None) -> dict[str, bytes]:
    """Bundle local clip MP4s referenced in storyboard for upload to Modal worker."""
    files: dict[str, bytes] = {}
    if not isinstance(storyboard, dict):
        return files
    ext_root = os.environ.get("SA_BOT_EXTERNAL_MEDIA_ROOT", "").strip()
    ext_dirs = [Path(ext_root) / "source_clips", Path(ext_root) / "downloads"] if ext_root else []
    ext_dirs.extend([
        Path(r"D:\SA_Viral_Bot\Paper_Trail\source_clips"),
        Path(r"D:\SA_Viral_Bot\Paper_Trail\downloads"),
    ])
    for beat in storyboard.get("beats", []):
        vis = beat.get("visual", {})
        c_str = vis.get("clip") if isinstance(vis, dict) else None
        if c_str:
            c_name = str(c_str).replace("\\", "/").rsplit("/", 1)[-1]
            p = Path(c_str)
            if not p.is_absolute():
                p = ROOT / p
            if not p.is_file():
                for cand_dir in ext_dirs:
                    alt = cand_dir / c_name
                    if alt.is_file():
                        p = alt
                        break
            if p.is_file() and c_name not in files:
                files[c_name] = p.read_bytes()
    return files


def run_modal_bravos_render(
    storyboard: dict[str, Any] | None = None,
    source_text: str | None = None,
    facts: list[dict[str, Any]] | None = None,
    out_mp4: Path | str | None = None,
    fps: int = 60,
    proof_mode: bool = False,
) -> dict[str, Any]:
    """Run the remote Modal Bravos v2 render and persist canonical MP4, QC, timeline, and frames."""
    if os.environ.get("SA_BOT_NO_UPLOAD") != "1" or os.environ.get("SA_BOT_NO_PUBLISH") != "1":
        raise RuntimeError("SAFETY_GUARD_VIOLATION: SA_BOT_NO_UPLOAD=1 and SA_BOT_NO_PUBLISH=1 required")

    out_dir = ROOT / "reports" / "full_videos" / "paper_trail"
    frames_dir = out_dir / "modal_review_frames"
    out_dir.mkdir(parents=True, exist_ok=True)
    frames_dir.mkdir(parents=True, exist_ok=True)

    tts_cache_files = _collect_tts_cache_files(storyboard)
    clip_files = _collect_clip_files(storyboard)
    plate_files = _collect_plate_files(storyboard)

    with modal.enable_output():
        with app.run():
            res = render_paper_trail_modal.remote(
                fps=fps,
                proof_mode=proof_mode,
                storyboard_override=storyboard,
                source_text_override=source_text,
                facts_override=facts,
                tts_cache_files=tts_cache_files,
                clip_files=clip_files,
                plate_files=plate_files,
            )

    modal_mp4 = out_dir / "paper_trail_modal_v2.mp4"
    modal_mp4.write_bytes(res["mp4_bytes"])

    if out_mp4 is not None:
        target_path = Path(out_mp4)
        target_path.parent.mkdir(parents=True, exist_ok=True)
        if target_path.resolve() != modal_mp4.resolve():
            target_path.write_bytes(res["mp4_bytes"])

    qc_path = out_dir / "paper_trail_modal_v2.qc.json"
    qc_path.write_text(json.dumps(res["qc_report"], indent=2), encoding="utf-8")

    timeline_path = out_dir / "paper_trail_modal_v2.timeline.json"
    timeline_path.write_text(json.dumps(res["timeline"], indent=2), encoding="utf-8")

    for old_png in frames_dir.glob("beat_*.png"):
        old_png.unlink(missing_ok=True)
    for name, data in sorted(res["frames"].items()):
        (frames_dir / name).write_bytes(data)

    return res["qc_report"]


def main() -> int:
    qc_report = run_modal_bravos_render(fps=60, proof_mode=False)
    print(json.dumps(qc_report, indent=2))
    return 0 if qc_report.get("all_passed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
