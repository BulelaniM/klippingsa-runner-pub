"""Measured pacing and sound profile; warning-only unless caller enforces a hard gate."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Iterable


def _run(cmd, timeout=300):
    """Run a command and capture text output consistently on Windows and Unix."""
    return subprocess.run(
        [str(x) for x in cmd],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def _escape_filter_path(path: str | Path) -> str:
    """Escape a filesystem path for use as a quoted FFmpeg filter option.

    FFmpeg filter expressions treat colons as option separators, including the
    drive-letter colon in a Windows path. Use forward slashes and escape the
    colon before placing the path inside a drawtext filter expression.
    """
    value = str(path).replace("\\", "/")
    value = value.replace(":", r"\:")
    value = value.replace("'", r"\'")
    return value


def measure_loudness(path: str | Path, ffmpeg="ffmpeg") -> dict:
    r = _run(
        [
            ffmpeg,
            "-hide_banner",
            "-nostats",
            "-i",
            str(path),
            "-vn",
            "-af",
            "ebur128=peak=true",
            "-f",
            "null",
            "-",
        ],
        900,
    )
    output = r.stderr or ""
    integ = re.findall(r"\bI:\s*(-?\d+(?:\.\d+)?)\s*LUFS", output)
    peak = re.findall(r"\bPeak:\s*(-?\d+(?:\.\d+)?)\s*dBFS", output)
    lra = re.findall(r"\bLRA:\s*(\d+(?:\.\d+)?)\s*LU", output)
    return {
        "integrated_lufs": float(integ[-1]) if integ else None,
        "true_peak_dbfs": float(peak[-1]) if peak else None,
        "loudness_range_lu": float(lra[-1]) if lra else None,
        "measurement_ok": r.returncode == 0 and bool(integ),
        "note": "ffmpeg ebur128 measurement" if integ else output[-500:],
    }


def profile_video(
    path: str | Path,
    *,
    shot_durations: Iterable[float],
    hook_seconds=0.0,
    profile="long",
    ffmpeg="ffmpeg",
    target_avg_shot=26.8,
    min_avg_shot=15.0,
    target_hook_min=15.0,
    target_hook_max=25.0,
    target_lufs=-12.0,
) -> dict:
    ds = [float(x) for x in shot_durations if float(x) > 0]
    total = sum(ds)
    avg = total / len(ds) if ds else 0.0
    cuts = max(0, len(ds) - 1)
    cuts_per_min = cuts / (total / 60.0) if total > 0 else 0.0
    warnings = []

    if profile == "long" and ds and avg < float(min_avg_shot):
        warnings.append(
            f"average shot length {avg:.1f}s is below minimum {min_avg_shot:.1f}s"
        )
    if profile == "long" and total > 180 and (cuts_per_min < 0.7 or cuts_per_min > 3.5):
        warnings.append(
            f"cut density {cuts_per_min:.2f}/min is far from the reference target (~2.2/min)"
        )
    if hook_seconds and not (target_hook_min <= float(hook_seconds) <= target_hook_max):
        warnings.append(
            f"teaser hook {hook_seconds:.1f}s is outside "
            f"{target_hook_min:.0f}-{target_hook_max:.0f}s target"
        )

    loud = measure_loudness(path, ffmpeg=ffmpeg)
    if (
        loud.get("integrated_lufs") is not None
        and abs(float(loud["integrated_lufs"]) - float(target_lufs)) > 2.0
    ):
        warnings.append(
            f"integrated loudness {loud['integrated_lufs']:.1f} LUFS "
            f"differs from target {target_lufs:.1f}"
        )

    return {
        "path": str(path),
        "profile": profile,
        "duration_seconds": round(total, 3),
        "shot_count": len(ds),
        "cut_count": cuts,
        "cuts_per_minute": round(cuts_per_min, 3),
        "average_shot_seconds": round(avg, 3),
        "median_shot_seconds": round(sorted(ds)[len(ds) // 2], 3) if ds else 0,
        "hook_seconds": round(float(hook_seconds), 3),
        "audio": loud,
        "warnings": warnings,
        "target_profile": {
            "average_shot_seconds": target_avg_shot,
            "min_average_shot_seconds": min_avg_shot,
            "hook_seconds": [target_hook_min, target_hook_max],
            "integrated_lufs": target_lufs,
        },
    }


def _render_animated_end_card(
    out: Path,
    *,
    text: str,
    width: int,
    height: int,
    duration: float,
    ffmpeg: str,
    fontfile: str | None,
    crf: int,
    brand: str = "KlippingSA",
) -> dict:
    """Try the animated renderer using escaped Windows-safe filter paths."""
    stem = out.with_suffix("")
    text_paths = {
        "headline": stem.with_name(stem.name + ".endcard_headline.txt"),
        "eyebrow": stem.with_name(stem.name + ".endcard_eyebrow.txt"),
        "brand": stem.with_name(stem.name + ".endcard_brand.txt"),
        "cta": stem.with_name(stem.name + ".endcard_cta.txt"),
        "footer": stem.with_name(stem.name + ".endcard_footer.txt"),
    }
    contents = {
        "headline": str(text or "THANKS FOR WATCHING").strip()[:70],
        "eyebrow": str(brand).upper() + "  /  EDITORIAL PRO",
        "brand": "NEW DEEP DIVES  •  " + str(brand).upper(),
        "cta": "SUBSCRIBE FOR MORE",
        "footer": "LIKE  •  COMMENT  •  SUBSCRIBE",
    }
    try:
        for key, path in text_paths.items():
            path.write_text(contents[key], encoding="utf-8")

        draw_font = f"fontfile='{_escape_filter_path(fontfile)}':" if fontfile else "font='Arial':"
        headline_size = max(36, min(78, int(width * 0.037)))
        eyebrow_size = max(17, min(26, int(width * 0.013)))
        brand_size = max(19, min(32, int(width * 0.016)))
        cta_size = max(23, min(38, int(width * 0.018)))
        footer_size = max(14, min(21, int(width * 0.0105)))
        headline_path, eyebrow_path, brand_path, cta_path, footer_path = (
            _escape_filter_path(text_paths[k])
            for k in ("headline", "eyebrow", "brand", "cta", "footer")
        )

        # Commas in expressions must be escaped for FFmpeg's filtergraph parser.
        rule_width = r"iw*0.56*min(1\,max(0\,(t-0.12)/0.85))"
        rule_x = rf"(iw-({rule_width}))/2"
        headline_y = r"main_h*0.335+28*(1-min(1\,max(0\,(t-0.20)/0.75)))"
        fade_headline = r"min(1\,max(0\,(t-0.20)/0.65))"
        fade_brand = r"min(1\,max(0\,(t-0.82)/0.75))"
        pulse = r"0.82+0.18*sin(2*PI*t/1.45)"
        filters = [
            "drawbox=x=0:y=0:w=iw:h=ih*0.20:color=0x0B0D11@0.72:t=fill",
            "drawbox=x=iw*0.075:y=ih*0.115:w=4:h=ih*0.77:color=0xFFC857@0.55:t=fill",
            f"drawbox=x='{rule_x}':y=ih*0.245:w='{rule_width}':h=5:color=0xFFC857@0.95:t=fill",
            f"drawtext={draw_font}textfile='{eyebrow_path}':fontcolor=0xFFC857:fontsize={eyebrow_size}:"
            f"x=main_w*0.115:y=main_h*0.135:alpha='{fade_brand}':fix_bounds=1",
            f"drawtext={draw_font}textfile='{headline_path}':fontcolor=white:fontsize={headline_size}:"
            f"borderw=2:bordercolor=0x000000@0.25:shadowcolor=0x000000@0.30:shadowx=2:shadowy=3:"
            f"x=(w-text_w)/2:y='{headline_y}':alpha='{fade_headline}':fix_bounds=1",
            f"drawtext={draw_font}textfile='{brand_path}':fontcolor=0xD9DCE2:fontsize={brand_size}:"
            f"x=(main_w-text_w)/2:y=main_h*0.49:alpha='{fade_brand}':fix_bounds=1",
            "drawbox=x=iw*0.32:y=ih*0.625:w=iw*0.36:h=ih*0.095:color=0xFFC857@0.18:t=fill:enable='gte(t\\,1.25)'",
            "drawbox=x=iw*0.32:y=ih*0.625:w=iw*0.36:h=ih*0.095:color=0xFFC857@0.95:t=3:enable='gte(t\\,1.25)'",
            f"drawtext={draw_font}textfile='{cta_path}':fontcolor=white:fontsize={cta_size}:"
            f"borderw=1:bordercolor=0x111318@0.7:x=(main_w-text_w)/2:y=main_h*0.651:alpha='{pulse}':"
            "fix_bounds=1:enable='gte(t\\,1.25)'",
            f"drawtext={draw_font}textfile='{footer_path}':fontcolor=0x8F96A3:fontsize={footer_size}:"
            f"x=(main_w-text_w)/2:y=main_h*0.81:alpha='{fade_brand}':fix_bounds=1",
        ]
        out.unlink(missing_ok=True)
        r = _run([
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", f"color=c=0x111318:s={int(width)}x{int(height)}:r=30:d={duration:.3f}",
            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
            "-map", "0:v:0", "-map", "1:a:0", "-t", f"{duration:.3f}", "-vf", ",".join(filters),
            "-c:v", "libx264", "-crf", str(max(16, min(23, int(crf)))), "-pix_fmt", "yuv420p",
            "-r", "30", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out)
        ], 300)
        if r.returncode or not out.exists() or out.stat().st_size < 10_000:
            err = (r.stderr or "no FFmpeg diagnostics")[-1000:]
            out.unlink(missing_ok=True)
            raise RuntimeError(err)
        return {"path": str(out), "duration_seconds": duration, "template": "klippingsa_animated_end_card" if brand == "KlippingSA" else "channel_animated_end_card"}
    finally:
        for path in text_paths.values():
            path.unlink(missing_ok=True)


def _render_static_end_card_fallback(
    out: Path,
    *,
    text: str,
    width: int,
    height: int,
    duration: float,
    ffmpeg: str,
    fontfile: str | None,
    crf: int,
    brand: str = "KlippingSA",
) -> dict:
    """Use the known-simple FFmpeg slate if animation filters fail on a host."""
    safe_text = out.with_suffix(".txt")
    safe_text.write_text(
        "\n".join([str(text or "THANKS FOR WATCHING").strip()[:70], "NEW DEEP DIVES • " + str(brand).upper()]),
        encoding="utf-8",
    )
    try:
        draw_font = f"fontfile='{_escape_filter_path(fontfile)}':" if fontfile else "font='Arial':"
        escaped_textfile = _escape_filter_path(safe_text)
        vf = (
            "drawbox=x=0:y=0:w=iw:h=ih:color=0x101217@0.45:t=fill,"
            f"drawtext={draw_font}textfile='{escaped_textfile}':"
            "fontcolor=white:fontsize=64:line_spacing=18:borderw=3:"
            "bordercolor=black:x=(w-text_w)/2:y=(h-text_h)/2:fix_bounds=1"
        )
        out.unlink(missing_ok=True)
        r = _run([
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", f"color=c=0x111318:s={int(width)}x{int(height)}:r=30:d={duration:.3f}",
            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
            "-map", "0:v:0", "-map", "1:a:0", "-t", f"{duration:.3f}", "-vf", vf,
            "-c:v", "libx264", "-crf", str(max(16, min(23, int(crf)))), "-pix_fmt", "yuv420p",
            "-r", "30", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out)
        ], 300)
        if r.returncode or not out.exists() or out.stat().st_size < 10_000:
            err = (r.stderr or "no FFmpeg diagnostics")[-1000:]
            out.unlink(missing_ok=True)
            raise RuntimeError("static fallback render failed: " + err)
        return {
            "path": str(out),
            "duration_seconds": duration,
            "template": "klippingsa_end_card_static_fallback",
            "warning": "Animated FFmpeg filters failed; rendered the compatible static end card instead.",
        }
    finally:
        safe_text.unlink(missing_ok=True)


def make_end_card(
    output: str | Path,
    *,
    text: str,
    width=1920,
    height=1080,
    seconds=6.0,
    ffmpeg="ffmpeg",
    fontfile: str | None = None,
    crf=18,
    brand="KlippingSA",
) -> dict:
    """Render an animated branded end card; fall back to a compatible static slate if needed."""
    out = Path(output)
    out.parent.mkdir(parents=True, exist_ok=True)
    duration = max(1.0, min(10.0, float(seconds)))
    try:
        return _render_animated_end_card(
            out, text=text, width=int(width), height=int(height), duration=duration,
            ffmpeg=str(ffmpeg), fontfile=fontfile, crf=int(crf),
            **({"brand": brand} if brand != "KlippingSA" else {}),
        )
    except Exception as animated_error:
        # Compatibility fallback is intentionally local: preserve a usable end card
        # on FFmpeg builds where a complex drawtext expression is unsupported.
        try:
            result = _render_static_end_card_fallback(
                out, text=text, width=int(width), height=int(height), duration=duration,
                ffmpeg=str(ffmpeg), fontfile=fontfile, crf=int(crf),
                **({"brand": brand} if brand != "KlippingSA" else {}),
            )
            result["animation_error"] = str(animated_error)[-500:]
            return result
        except Exception as fallback_error:
            raise RuntimeError(
                "End-card render failed in both animated and static modes. "
                f"Animated error: {str(animated_error)[-500:]}; "
                f"fallback error: {str(fallback_error)[-500:]}"
            ) from fallback_error
