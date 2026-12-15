"""Cached, synthesized sound effects for later Edit Director phases.

No downloads. This module is opt-in and only renders a requested effect when called.
"""
from __future__ import annotations
import hashlib, json, math, subprocess
from pathlib import Path

SFX_TYPES = {"whoosh", "riser", "hit", "boom", "record_scratch", "pop", "ding", "shutter", "glitch", "swell", "tick"}


def _spec(kind: str) -> tuple[float, str, float]:
    k = str(kind).lower().strip()
    if k not in SFX_TYPES: raise ValueError(f"unknown SFX type: {kind}")
    specs = {
        "whoosh": (0.55, "anoisesrc=color=white:amplitude=0.22:d=0.55,highpass=f=250,lowpass=f=9000,afade=t=in:d=0.04,afade=t=out:st=0.30:d=0.25", 0.22),
        "riser": (1.10, "anoisesrc=color=pink:amplitude=0.18:d=1.1,highpass=f=500,lowpass=f=10000,afade=t=in:d=0.85,afade=t=out:st=0.90:d=0.20", 0.18),
        "hit": (0.42, "sine=f=110:d=0.42,afade=t=in:d=0.005,afade=t=out:st=0.10:d=0.32", 0.32),
        "boom": (0.75, "sine=f=55:d=0.75,lowpass=f=180,afade=t=in:d=0.01,afade=t=out:st=0.18:d=0.57", 0.30),
        "record_scratch": (0.48, "anoisesrc=color=white:amplitude=0.24:d=0.48,bandpass=f=1800:width_type=h:width=1800,afade=t=in:d=0.01,afade=t=out:st=0.18:d=0.30", 0.18),
        "pop": (0.16, "sine=f=900:d=0.16,afade=t=in:d=0.002,afade=t=out:st=0.025:d=0.13", 0.20),
        "ding": (0.65, "sine=f=1320:d=0.65,aecho=0.8:0.5:80:0.25,afade=t=in:d=0.003,afade=t=out:st=0.22:d=0.43", 0.18),
        "shutter": (0.22, "anoisesrc=color=white:amplitude=0.20:d=0.22,highpass=f=1200,lowpass=f=8000,afade=t=in:d=0.002,afade=t=out:st=0.05:d=0.17", 0.16),
        "glitch": (0.32, "anoisesrc=color=pink:amplitude=0.20:d=0.32,highpass=f=700,afade=t=in:d=0.002,afade=t=out:st=0.12:d=0.20", 0.17),
        "swell": (1.00, "anoisesrc=color=brown:amplitude=0.16:d=1.0,lowpass=f=1800,afade=t=in:d=0.80,afade=t=out:st=0.84:d=0.16", 0.15),
        # Delicate 90 ms sine tick, about 19-22 dB below a -14 LUFS voice
        # after the Shorts SFX bus' 0.62 gain. Used only at approved card reveals.
        "tick": (0.09, "sine=f=1800:d=0.09,afade=t=in:d=0.002,afade=t=out:st=0.025:d=0.065", 0.41),
    }
    return specs[k]


def generate_sfx(kind: str, cache_dir: str | Path, *, ffmpeg: str = "ffmpeg", sample_rate: int = 48000) -> Path:
    duration, source, volume = _spec(kind)
    cache = Path(cache_dir); cache.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(f"{kind}|{duration}|{source}|{volume}|{sample_rate}|v2".encode()).hexdigest()[:16]
    out = cache / f"sfx_{kind}_{key}.wav"
    if out.is_file() and out.stat().st_size > 1000: return out
    tmp = out.with_suffix(".tmp.wav"); tmp.unlink(missing_ok=True)
    command = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", source,
               "-af", f"volume={volume},acompressor=threshold=0.12:ratio=4:attack=3:release=80,alimiter=limit=0.85",
               "-t", f"{duration:.3f}", "-ar", str(int(sample_rate)), "-ac", "2", "-c:a", "pcm_s16le", str(tmp)]
    proc = subprocess.run(command, capture_output=True, text=True, timeout=30)
    if proc.returncode or not tmp.is_file() or tmp.stat().st_size < 1000:
        tmp.unlink(missing_ok=True); raise RuntimeError((proc.stderr or "FFmpeg SFX generation failed")[-500:])
    tmp.replace(out)
    return out


def cached_assets(cache_dir: str | Path) -> list[dict]:
    root = Path(cache_dir)
    return [{"path": str(p), "bytes": p.stat().st_size} for p in sorted(root.glob("sfx_*.wav")) if p.is_file()]
