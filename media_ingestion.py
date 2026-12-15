"""Validation and rights-aware ingestion helpers for web/social and stock media.

This module does not remove watermarks, bypass logins, or claim that an accessible URL is licensed.
"""
from __future__ import annotations
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any


def _fraction(value: str | None) -> float:
    try:
        a, b = str(value or "0/1").split("/", 1)
        return float(a) / float(b) if float(b) else 0.0
    except Exception:
        try:
            return float(value or 0)
        except Exception:
            return 0.0


def probe_media(path: str | Path, ffprobe: str = "ffprobe") -> dict[str, Any]:
    target = Path(path)
    if not target.is_file() or target.stat().st_size < 1024:
        raise ValueError("file is missing or too small")
    exe = shutil.which(ffprobe) or (ffprobe if Path(ffprobe).is_file() else None)
    if not exe:
        raise RuntimeError("ffprobe is not installed or not on PATH")
    proc = subprocess.run([exe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(target)],
                          capture_output=True, text=True, timeout=45)
    if proc.returncode:
        raise ValueError("ffprobe could not parse the media")
    data = json.loads(proc.stdout)
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not video:
        raise ValueError("no video stream detected")
    fmt = data.get("format", {})
    return {"width": int(video.get("width") or 0), "height": int(video.get("height") or 0),
            "fps": _fraction(video.get("avg_frame_rate") or video.get("r_frame_rate")),
            "duration_seconds": float(fmt.get("duration") or video.get("duration") or 0),
            "has_audio": bool(audio), "video_codec": video.get("codec_name"),
            "audio_codec": audio.get("codec_name") if audio else None,
            "file_bytes": target.stat().st_size, "pixel_format": video.get("pix_fmt"),
            "format_name": fmt.get("format_name", "")}


def validate_media(path: str | Path, *, media_kind: str = "video", ffmpeg: str = "ffmpeg",
                   ffprobe: str = "ffprobe", min_width: int = 640, min_height: int = 360,
                   min_fps: float = 23.0, max_duration: float = 300.0, full_decode: bool = True) -> tuple[bool, dict[str, Any]]:
    target = Path(path)
    report: dict[str, Any] = {"path": str(target), "media_kind": media_kind, "errors": [], "warnings": []}
    try:
        if media_kind == "photo":
            try:
                from PIL import Image
                with Image.open(target) as im:
                    im.verify()
                with Image.open(target) as im:
                    report.update({"width": im.width, "height": im.height, "format": im.format,
                                   "file_bytes": target.stat().st_size})
                    if im.width < min_width or im.height < min_height:
                        report["errors"].append(f"image resolution too low ({im.width}x{im.height} < {min_width}x{min_height})")
            except ImportError:
                if not target.exists() or target.stat().st_size < 1024:
                    raise ValueError("image missing or too small; install Pillow for format validation")
                report["warnings"].append("Pillow unavailable; image format not deeply validated")
            except Exception as exc:
                report["errors"].append(f"invalid image: {type(exc).__name__}")
            return not report["errors"], report
        meta = probe_media(target, ffprobe=ffprobe)
        report.update(meta)
        if meta["width"] < min_width or meta["height"] < min_height:
            report["errors"].append(f"resolution too low ({meta['width']}x{meta['height']} < {min_width}x{min_height})")
        if meta["fps"] and meta["fps"] < min_fps:
            report["errors"].append(f"frame rate too low ({meta['fps']:.2f} fps < {min_fps:.2f})")
        if meta["duration_seconds"] <= 0:
            report["errors"].append("invalid duration")
        if meta["duration_seconds"] > max_duration:
            report["warnings"].append(f"long source clip ({meta['duration_seconds']:.1f}s)")
        if full_decode and not report["errors"]:
            exe = shutil.which(ffmpeg) or (ffmpeg if Path(ffmpeg).is_file() else None)
            if not exe:
                report["warnings"].append("ffmpeg missing; full decode test was skipped")
            else:
                proc = subprocess.run([exe, "-v", "error", "-xerror", "-i", str(target), "-f", "null", "-"],
                                      capture_output=True, text=True, timeout=max(60, int(meta["duration_seconds"] * 3)))
                if proc.returncode:
                    report["errors"].append("full decode failed: " + (proc.stderr.strip()[-220:] or "FFmpeg error"))
    except Exception as exc:
        report["errors"].append(f"validation failed: {type(exc).__name__}: {str(exc)[:180]}")
    return not report["errors"], report


def extract_url_metadata(url: str, *, ytdlp: str = "yt-dlp", timeout: int = 90) -> dict[str, Any]:
    """Metadata-only inspection of a URL; does not download the audiovisual payload."""
    if not re.match(r"^https://", str(url).strip(), re.I):
        raise ValueError("Only HTTPS URLs are accepted")
    exe = shutil.which(ytdlp) or (ytdlp if Path(ytdlp).is_file() else None)
    if not exe:
        raise RuntimeError("yt-dlp is not installed or not on PATH")
    proc = subprocess.run([exe, "--no-warnings", "--skip-download", "--dump-single-json", "--no-playlist", url],
                          capture_output=True, text=True, timeout=timeout)
    if proc.returncode:
        raise RuntimeError("yt-dlp metadata extraction failed: " + (proc.stderr.strip()[-300:] or "no details"))
    try:
        d = json.loads(proc.stdout)
    except json.JSONDecodeError:
        raise RuntimeError("yt-dlp returned invalid metadata JSON") from None
    return {"id": d.get("id"), "title": d.get("title"), "uploader": d.get("uploader") or d.get("channel"),
            "webpage_url": d.get("webpage_url") or url, "extractor": d.get("extractor_key") or d.get("extractor"),
            "upload_date": d.get("upload_date"), "duration_seconds": d.get("duration"),
            "width": d.get("width"), "height": d.get("height"), "fps": d.get("fps"),
            "availability": d.get("availability"), "license": d.get("license"),
            "note": "Metadata only. Accessibility does not establish copyright permission or licensing."}


def download_permitted_url(url: str, out_dir: str | Path, *, rights_confirmed: bool = False,
                           ytdlp: str = "yt-dlp", max_height: int = 1080, timeout: int = 900) -> Path:
    """Download only after the operator explicitly confirms reuse rights; never strips watermarks."""
    if not rights_confirmed:
        raise PermissionError("Download blocked. Re-run with --rights-confirmed only if you own the content or have permission/licence to reuse it.")
    from source_acquisition import settings, configured_download
    root=Path(__file__).resolve().parent
    cfg=settings(root)
    if cfg['enabled']:
        from newsroom.common import digest
        return configured_download(root,url,Path(out_dir)/(digest(url)[:24]+'.%(ext)s'),ytdlp=ytdlp,cfg=cfg)
    metadata = extract_url_metadata(url, ytdlp=ytdlp)
    # Don't claim support for every service; let yt-dlp report unsupported/blocked sources.
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    template = str(out / "%(id)s_%(extractor_key)s.%(ext)s")
    exe = shutil.which(ytdlp) or (ytdlp if Path(ytdlp).is_file() else None)
    if not exe:
        raise RuntimeError("yt-dlp is not installed or not on PATH")
    before = {p.resolve() for p in out.iterdir() if p.is_file()}
    proc = subprocess.run([exe, "--no-warnings", "--no-playlist", "--restrict-filenames", "-f",
                           f"bv*[height<={int(max_height)}]+ba/b[height<={int(max_height)}]",
                           "--merge-output-format", "mp4", "-o", template, url],
                          capture_output=True, text=True, timeout=timeout)
    if proc.returncode:
        raise RuntimeError("yt-dlp download failed: " + (proc.stderr.strip()[-300:] or "no details"))
    # Only consider files created by this invocation; never silently validate an unrelated old download.
    matches = sorted((p for p in out.iterdir() if p.is_file() and p.resolve() not in before
                      and p.suffix.lower() in {'.mp4','.mkv','.webm','.mov'}),
                     key=lambda p: p.stat().st_mtime, reverse=True)
    if not matches:
        raise RuntimeError("yt-dlp reported success but did not create a new media file (an existing output may need manual review)")
    dest = matches[0]
    ok, report = validate_media(dest, min_fps=20.0, full_decode=True)
    if not ok:
        dest.unlink(missing_ok=True)
        raise RuntimeError("Downloaded source failed validation: " + "; ".join(report.get("errors", [])))
    side = dest.with_suffix(dest.suffix + ".source.json")
    side.write_text(json.dumps({"metadata": metadata, "validation": report,
                                "operator_rights_confirmed": True,
                                "note": "Rights were user-confirmed; verify licence/permission records before publication."},
                               indent=2, ensure_ascii=False), "utf-8")
    return dest


def _safe_glob(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", value)[:80]
