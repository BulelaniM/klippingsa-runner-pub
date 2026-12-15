"""Optional Real-ESRGAN NCNN/Vulkan integration for image/video files.

The portable realesrgan-ncnn-vulkan executable is an external optional dependency. No model or binary is bundled.
"""
from __future__ import annotations
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any


def resolve_upscaler(executable: str | Path | None = None) -> str | None:
    candidates = []
    if executable:
        candidates.append(str(executable))
    candidates.extend(["realesrgan-ncnn-vulkan", "realesrgan-ncnn-vulkan.exe"])
    for candidate in candidates:
        found = shutil.which(candidate)
        if found:
            return found
        p = Path(candidate)
        if p.is_file():
            return str(p.resolve())
        p2 = Path(__file__).resolve().parent / p
        if p2.is_file():
            return str(p2.resolve())
        for folder in (Path(__file__).resolve().parent / "bin", Path(__file__).resolve().parent / "tools"):
            p3 = folder / p.name
            if p3.is_file():
                return str(p3.resolve())
    return None


def _run(cmd: list[str], timeout: int = 3600) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode:
        raise RuntimeError((proc.stderr or proc.stdout or "Real-ESRGAN command failed")[-1000:])
    return proc


def upscale_image(input_path: str | Path, output_path: str | Path, *, executable: str | Path | None = None,
                  model: str = "realesrgan-x4plus", scale: int = 2, timeout: int = 900) -> Path:
    source, dest = Path(input_path).resolve(), Path(output_path).resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    exe = resolve_upscaler(executable)
    if not exe:
        raise RuntimeError("Real-ESRGAN NCNN/Vulkan was not found. Install the portable executable and configure realesrgan_executable.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    scale = max(2, min(4, int(scale)))
    _run([exe, "-i", str(source), "-o", str(dest), "-n", model, "-s", str(scale), "-f", "png"], timeout=timeout)
    if not dest.is_file() or dest.stat().st_size < 1024:
        raise RuntimeError("Real-ESRGAN returned without a valid output image")
    return dest


def upscale_video(input_path: str | Path, output_path: str | Path, *, ffmpeg: str = "ffmpeg", ffprobe: str = "ffprobe",
                  executable: str | Path | None = None, model: str = "realesrgan-x4plus", scale: int = 2,
                  timeout_seconds: int = 7200) -> Path:
    """Upscale all decoded frames via NCNN/Vulkan and remux original audio.

    This is compute/storage intensive. Test on a short copy first; it intentionally requires an explicit command.
    """
    source, dest = Path(input_path).resolve(), Path(output_path).resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    exe = resolve_upscaler(executable)
    if not exe:
        raise RuntimeError("Real-ESRGAN NCNN/Vulkan was not found. Install it separately; see README.")
    ffmpeg_exe = shutil.which(ffmpeg) or (ffmpeg if Path(ffmpeg).is_file() else None)
    ffprobe_exe = shutil.which(ffprobe) or (ffprobe if Path(ffprobe).is_file() else None)
    if not ffmpeg_exe or not ffprobe_exe:
        raise RuntimeError("FFmpeg and ffprobe are required")
    proc = subprocess.run([ffprobe_exe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(source)],
                          capture_output=True, text=True, timeout=45)
    if proc.returncode:
        raise RuntimeError("ffprobe could not read input video")
    info = json.loads(proc.stdout)
    stream = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)
    if not stream:
        raise ValueError("Input has no video stream")
    fmt = info.get("format", {})
    duration = float(fmt.get("duration") or 0)
    fps_s = str(stream.get("avg_frame_rate") or stream.get("r_frame_rate") or "30/1")
    try:
        n, d = fps_s.split("/", 1); fps = float(n) / float(d) if float(d) else 30.0
    except Exception:
        fps = 30.0
    if duration <= 0 or duration * max(1.0, fps) > 2_000_000:
        raise ValueError("Input duration/frame count is invalid or exceeds safety limit (2 million frames)")
    dest.parent.mkdir(parents=True, exist_ok=True)
    scale = max(2, min(4, int(scale)))
    with tempfile.TemporaryDirectory(prefix="editorial_sr_") as temp:
        root = Path(temp); frames_in, frames_out = root / "in", root / "out"
        frames_in.mkdir(); frames_out.mkdir()
        # Keep source-rate decoding; output uses the reported average frame rate.
        _run([ffmpeg_exe, "-y", "-hide_banner", "-v", "error", "-i", str(source), "-map", "0:v:0",
              "-vf", f"fps={fps:.8f}", "-fps_mode", "cfr", str(frames_in / "%08d.png")], timeout=timeout_seconds)
        frame_count = sum(1 for p in frames_in.iterdir() if p.suffix.lower() == ".png")
        if frame_count < 2:
            raise RuntimeError("Frame extraction failed or produced too few frames")
        _run([exe, "-i", str(frames_in), "-o", str(frames_out), "-n", model, "-s", str(scale), "-f", "png"], timeout=timeout_seconds)
        up = sorted(frames_out.glob("*.png"))
        if len(up) < frame_count:
            # Never silently re-encode a partially upscaled video.
            raise RuntimeError(f"Real-ESRGAN produced {len(up)} frames for {frame_count} input frames")
        cmd = [ffmpeg_exe, "-y", "-hide_banner", "-framerate", f"{fps:.8f}", "-i", str(frames_out / "%08d.png"),
               "-i", str(source), "-map", "0:v:0", "-map", "1:a?", "-c:v", "libx264", "-crf", "18",
               "-preset", "fast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-shortest",
               "-movflags", "+faststart", str(dest)]
        # If the executable suffixes images, normalize to sequential filenames before video reconstruction.
        expected = [frames_out / f"{i:08d}.png" for i in range(1, frame_count + 1)]
        if not all(p.exists() for p in expected):
            normalized = root / "normalized"; normalized.mkdir()
            for i, item in enumerate(up[:frame_count], 1):
                shutil.copy2(item, normalized / f"{i:08d}.png")
            cmd[cmd.index(str(frames_out / "%08d.png"))] = str(normalized / "%08d.png")
        _run(cmd, timeout=timeout_seconds)
    if not dest.is_file() or dest.stat().st_size < 1024:
        raise RuntimeError("Upscaled video output was not created correctly")
    return dest
