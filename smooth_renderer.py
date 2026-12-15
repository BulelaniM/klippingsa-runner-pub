"""Optional frame-accurate per-part rendering and short audio overlaps for FFmpeg.

This helper never makes editorial choices; it only normalises and stitches the edit
plan that the caller has already validated.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Iterable


def _run(cmd: list[str], timeout: int = 1800) -> subprocess.CompletedProcess:
    return subprocess.run([str(x) for x in cmd], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, encoding="utf-8", errors="replace", timeout=timeout)


def media_duration(path: str | Path, ffprobe: str = "ffprobe") -> float:
    r = _run([ffprobe, "-v", "error", "-show_entries", "format=duration", "-of",
              "default=noprint_wrappers=1:nokey=1", str(path)], timeout=30)
    if r.returncode:
        raise RuntimeError(f"ffprobe failed for {path}: {r.stderr[-300:]}")
    return max(0.0, float(r.stdout.strip() or 0))


def render_clip_accurate(*, source: str | Path, output: str | Path, start: float, duration: float,
                         filter_complex: str, video_map: str, audio_map: str, extra_inputs: Iterable[str | Path] = (),
                         ffmpeg: str = "ffmpeg", encoder_args: Iterable[str] = (), edge_fade: float = 0.05) -> dict:
    """Reference implementation for an accurate clip seek; -ss is an OUTPUT option after every -i.

    The main bot's rich caption/effect graph is more complex and hooks this seek placement in-place;
    this function is also used by small integration tests and is safe to reuse by future renderers.
    """
    out = Path(output); out.parent.mkdir(parents=True, exist_ok=True); out.unlink(missing_ok=True)
    cmd = [ffmpeg, "-y", "-hide_banner", "-i", str(source)]
    for inp in extra_inputs:
        cmd += ["-i", str(inp)]
    cmd += ["-ss", f"{max(0.0, float(start)):.4f}", "-t", f"{max(0.1, float(duration)):.4f}",
            "-filter_complex", filter_complex, "-map", video_map, "-map", audio_map,
            *list(encoder_args), "-movflags", "+faststart", str(out)]
    r = _run(cmd)
    if r.returncode or not out.exists() or out.stat().st_size < 1024:
        out.unlink(missing_ok=True)
        raise RuntimeError("accurate clip render failed: " + (r.stderr or "unknown ffmpeg error")[-1000:])
    return {"path": str(out), "duration": media_duration(out), "accurate_seek": True,
            "edge_fade_seconds": float(edge_fade)}


def _encoder_args(crf: int, preset: str, threads: int) -> list[str]:
    crf = max(16, min(23, int(crf)))
    preset = preset if preset in {"ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower"} else "fast"
    return ["-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p",
            "-profile:v", "high", "-threads", str(max(1, min(8, int(threads)))),
            "-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "192k"]


def concat_with_audio_crossfades(parts: Iterable[str | Path], output: str | Path, *, ffmpeg: str = "ffmpeg",
                                 ffprobe: str = "ffprobe", crf: int = 18, preset: str = "fast", threads: int = 2,
                                 crossfade_seconds: float = 0.05, edge_fade_seconds: float = 0.05,
                                 join_specs: Iterable[dict] | None = None) -> dict:
    """Re-encode aligned parts with adaptive, editorially-aware joins.

    Default behavior remains the legacy hard-video-cut / short-audio-crossfade path.
    Optional ``join_specs`` has one record per adjacent pair:
      - ``crossfade``: short overlapped audio; outgoing video is shortened by that overlap.
      - ``continuous_source``: same-source near-contiguous edit using a very short overlap.
      - ``chapter_breath``: preserve the hard cut but hold the outgoing last frame and
        pad a brief silence at explicitly marked long-form chapter changes.
      - ``j_cut``: begin incoming audio 0.20-0.40s early while the outgoing picture remains,
        then begin the incoming picture after trimming the same lead-in from its source.

    The chapter pause is never inferred from transcript subject matter. Only explicit
    chapter metadata from the existing EDL can trigger it. Source timestamps and EDL
    order remain unchanged.
    """
    files = [Path(p) for p in parts]
    out = Path(output); out.parent.mkdir(parents=True, exist_ok=True); out.unlink(missing_ok=True)
    if len(files) < 2:
        raise ValueError("audio-crossfade concat requires at least two media parts")
    ds = [media_duration(p, ffprobe) for p in files]
    if any(d <= 0.15 for d in ds):
        raise ValueError(f"invalid/too-short rendered part durations: {ds}")
    default_xfade = max(0.008, min(0.08, float(crossfade_seconds)))
    edge = max(0.02, min(0.08, float(edge_fade_seconds)))

    raw_specs = list(join_specs or [])
    specs = []
    for i in range(len(files) - 1):
        raw = dict(raw_specs[i]) if i < len(raw_specs) and isinstance(raw_specs[i], dict) else {}
        mode = str(raw.get("mode", "crossfade"))
        if mode not in {"crossfade", "continuous_source", "chapter_breath", "j_cut"}:
            mode = "crossfade"
        if mode == "chapter_breath":
            xf = 0.0
            lead = 0.0
            pause = max(0.08, min(0.30, float(raw.get("pause_seconds", 0.16))))
        elif mode == "j_cut":
            lead = max(0.20, min(0.40, float(raw.get("lead_seconds", raw.get("crossfade_seconds", 0.28)))))
            xf = lead
            pause = 0.0
        else:
            lead = 0.0
            xf_default = default_xfade if mode == "crossfade" else min(0.03, default_xfade, 0.015)
            xf = max(0.008, min(0.08, float(raw.get("crossfade_seconds", xf_default))))
            pause = 0.0
        specs.append({**raw, "mode": mode, "crossfade_seconds": xf, "lead_seconds": lead, "pause_seconds": pause})

    total_xfade = sum(float(x["crossfade_seconds"]) for x in specs)
    total_pause = sum(float(x["pause_seconds"]) for x in specs)
    expected = max(0.0, sum(ds) - total_xfade + total_pause)

    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
    for p in files:
        cmd += ["-i", str(p)]
    graph = []
    video_labels = []
    audio_labels = []
    for i, d in enumerate(ds):
        outgoing = specs[i] if i < len(specs) else None
        mode = outgoing.get("mode") if outgoing else "last"
        incoming = specs[i - 1] if i > 0 else None
        lead_in = float(incoming.get("lead_seconds", 0.0)) if incoming and incoming.get("mode") == "j_cut" else 0.0
        source_video_duration = max(0.10, d - lead_in)
        if outgoing and mode in {"crossfade", "continuous_source"}:
            vd = max(0.10, source_video_duration - float(outgoing["crossfade_seconds"]))
        else:
            vd = source_video_duration
        vf = f"trim=start={lead_in:.5f}:duration={vd:.5f},setpts=PTS-STARTPTS,fps=30,format=yuv420p"
        if outgoing and mode == "chapter_breath":
            vf += f",tpad=stop_mode=clone:stop_duration={float(outgoing['pause_seconds']):.5f}"
        graph.append(f"[{i}:v]{vf}[v{i}]")

        al = f"a{i}"
        af = f"[{i}:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo,asetpts=PTS-STARTPTS"
        if i == 0:
            af += f",afade=t=in:st=0:d={edge:.4f}"
        # Fade into the deliberate breathing gap at an explicit chapter boundary.
        if outgoing and mode == "chapter_breath":
            fade_len = min(edge, max(0.02, d / 2.0))
            af += f",afade=t=out:st={max(0.0, d-fade_len):.5f}:d={fade_len:.4f}"
        elif i == len(ds) - 1:
            af += f",afade=t=out:st={max(0.0, d-edge):.5f}:d={edge:.4f}"
        graph.append(af + f"[{al}]")
        video_labels.append(f"[v{i}]"); audio_labels.append(f"[{al}]")

    graph.append("".join(video_labels) + f"concat=n={len(files)}:v=1:a=0[vout]")
    audio_chain = audio_labels[0]
    for i, spec in enumerate(specs, start=1):
        next_audio = audio_labels[i]
        if spec["mode"] == "chapter_breath":
            pause = float(spec["pause_seconds"])
            padded = f"pad{i}"
            joined = f"cat{i}"
            # Pad the assembled outgoing audio with exact silence, then append next part.
            graph.append(f"{audio_chain}apad=pad_dur={pause:.5f}[{padded}]")
            graph.append(f"[{padded}]{next_audio}concat=n=2:v=0:a=1[{joined}]")
            audio_chain = f"[{joined}]"
        else:
            xf = float(spec["crossfade_seconds"])
            joined = f"xf{i}"
            graph.append(f"{audio_chain}{next_audio}acrossfade=d={xf:.5f}:c1=qsin:c2=qsin:o=1[{joined}]")
            audio_chain = f"[{joined}]"
    graph.append(f"{audio_chain}apad=pad_dur=0.10,atrim=duration={expected:.5f}[aout]")
    cmd += ["-filter_complex", ";".join(graph), "-map", "[vout]", "-map", "[aout]",
            *_encoder_args(crf, preset, threads), "-movflags", "+faststart", str(out)]
    r = _run(cmd)
    if r.returncode or not out.exists() or out.stat().st_size < 10_000:
        out.unlink(missing_ok=True)
        raise RuntimeError("smooth concat failed: " + (r.stderr or "unknown ffmpeg error")[-1600:])
    duration = media_duration(out, ffprobe)
    if abs(duration - expected) > max(0.6, expected * 0.005):
        out.unlink(missing_ok=True)
        raise RuntimeError(f"smooth concat duration mismatch: {duration:.3f}s, expected {expected:.3f}s")
    return {"path": str(out), "parts": len(files), "part_durations": [round(x, 3) for x in ds],
            "crossfade_seconds": default_xfade, "join_specs": specs,
            "crossfade_count": sum(1 for x in specs if x["mode"] in {"crossfade", "continuous_source"}),
            "j_cut_count": sum(1 for x in specs if x["mode"] == "j_cut"),
            "j_cut_lead_seconds": [round(float(x.get("lead_seconds", 0.0)), 3) for x in specs if x["mode"] == "j_cut"],
            "chapter_breath_count": sum(1 for x in specs if x["mode"] == "chapter_breath"),
            "added_pause_seconds": round(total_pause, 3), "duration_seconds": round(duration, 3),
            "video_transition": "hard_cut_with_chapter_hold" if any(x["mode"] == "chapter_breath" for x in specs) else "hard_cut",
            "audio_transition": "adaptive_crossfade_with_chapter_breaths" if any(x["mode"] == "chapter_breath" for x in specs) else "short_audio_overlap_crossfade",
            "codec": "libx264", "crf": int(crf), "pixel_format": "yuv420p"}
