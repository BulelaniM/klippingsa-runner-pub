"""Deterministic Phase-1 overlay compiler for Editorial Pro 7.0.

No model calls happen here. All overlays are PNG assets compiled into FFmpeg once per output.
Failures are intentionally non-fatal: the original render is retained.
"""
from __future__ import annotations

import json
import math
import subprocess
import hashlib
import copy
import re
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlsplit, parse_qsl


def compile_bible_motion_cards(cards: list[dict[str, Any]]) -> dict[str, Any]:
    """Compile motion cards using RemotionAdapter with license and anti-jitter compliance."""
    try:
        from tools.adapter_bakeoff import RemotionAdapter
        remotion = RemotionAdapter()
        lic = remotion.verify_license()
        res = remotion.render_motion_cards(cards)
        return {"status": "SUCCESS", "license": lic, "result": res}
    except Exception as exc:
        return {"status": f"FALLBACK:{exc}", "cards_count": len(cards)}


def _rect_tuple(rect: Any) -> tuple[float, float, float, float] | None:
    if isinstance(rect, dict):
        try:
            if all(k in rect for k in ("x", "y", "w", "h")):
                return tuple(float(rect[k]) for k in ("x", "y", "w", "h"))  # type: ignore[return-value]
            if all(k in rect for k in ("left", "top", "right", "bottom")):
                x, y, r, b = (float(rect[k]) for k in ("left", "top", "right", "bottom"))
                return x, y, r-x, b-y
        except (TypeError, ValueError):
            return None
    try:
        x, y, w, h = rect[:4]
        return float(x), float(y), float(w), float(h)
    except (TypeError, ValueError, IndexError):
        return None


def intersects(a: Any, b: Any, margin: float = 0.0) -> bool:
    """Rectangle intersection. Face margin expands the face box by a fraction of its size."""
    aa, bb = _rect_tuple(a), _rect_tuple(b)
    if aa is None or bb is None:
        return False
    ax, ay, aw, ah = aa
    bx, by, bw, bh = bb
    m = max(0.0, float(margin))
    bx -= bw*m; by -= bh*m; bw *= 1 + 2*m; bh *= 1 + 2*m
    return ax < bx+bw and ax+aw > bx and ay < by+bh and ay+ah > by


def placement_candidates(frame_width: int, frame_height: int, kind: str,
                         overlay_width: int, overlay_height: int) -> list[dict[str, Any]]:
    """Ordered candidate regions; Shorts avoid the right 14% and bottom 22% safe zones."""
    fw, fh = max(1, int(frame_width)), max(1, int(frame_height))
    ow, oh = max(1, int(overlay_width)), max(1, int(overlay_height))
    is_short = str(kind).lower() == "short"
    max_w = int(fw * (0.38 if is_short else 0.28))
    if ow > max_w:
        scale = max_w / ow
        ow, oh = max_w, max(1, int(oh*scale))
    margin_x = int(fw * (0.04 if is_short else 0.035))
    top_y = int(fh * (0.12 if is_short else 0.14))
    # Keep title cards below the first hook band and clear of the bottom caption/UI zone.
    lower_y = int(fh * (0.49 if is_short else 0.59))
    candidates = [
        {"name": "left", "rect": (margin_x, top_y, ow, oh), "width": ow, "height": oh},
        {"name": "right", "rect": (int(fw*(0.86 if is_short else 0.965))-ow, top_y, ow, oh), "width": ow, "height": oh},
        {"name": "lower_third", "rect": (margin_x, lower_y, ow, oh), "width": ow, "height": oh},
    ]
    out = []
    for c in candidates:
        x, y, w, h = c["rect"]
        if x < 0 or y < 0 or x+w > fw or y+h > fh:
            continue
        if is_short and (x+w > fw*0.86 or y+h > fh*0.78):
            continue
        if y+h > fh*(0.78 if is_short else 0.82):
            continue
        out.append(c)
    return out


def choose_placement(face_samples: Iterable[Iterable[Any]], frame_width: int, frame_height: int,
                     kind: str, overlay_width: int, overlay_height: int,
                     *, detector_available: bool = True, reserved_rects: Iterable[Any] = ()) -> dict[str, Any] | None:
    """Try both sides, then a lower third; reject any region colliding with a sampled face.

    If face detection is unavailable, return None rather than guessing and covering a face.
    """
    if not detector_available:
        return None
    samples = [list(sample or []) for sample in face_samples]
    reserved = list(reserved_rects or [])
    for candidate in placement_candidates(frame_width, frame_height, kind, overlay_width, overlay_height):
        rect = candidate["rect"]
        if any(intersects(rect, other, margin=0.0) for other in reserved): continue
        if all(not intersects(rect, face, margin=0.10) for sample in samples for face in sample):
            return candidate
    return None


def sample_face_boxes(video_path: str | Path, start: float, end: float, *, interval: float = 0.5) -> dict[str, Any]:
    """Sample the rendered output every 0.5s so placement matches its actual crop/reframe."""
    try:
        import cv2  # type: ignore
    except Exception as exc:
        return {"available": False, "width": 0, "height": 0, "samples": [],
                "reason": f"OpenCV import failed: {type(exc).__name__}: {str(exc)[:180]}"}
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        cap.release()
        return {"available": False, "width": 0, "height": 0, "samples": [],
                "reason": "OpenCV could not open the output video for face sampling"}
    cascade = None
    try:
        cascade_path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
        cascade = cv2.CascadeClassifier(str(cascade_path))
        if cascade.empty():
            cascade = None
    except Exception:
        cascade = None
    if cascade is None:
        cap.release()
        return {"available": False, "width": 0, "height": 0, "samples": [],
                "reason": "OpenCV Haar face cascade is missing or could not be loaded"}
    samples: list[list[tuple[int, int, int, int]]] = []
    sample_times: list[float] = []
    fw = fh = 0
    step = max(0.25, min(0.5, float(interval)))
    t = max(0.0, float(start))
    stop = max(t, float(end))
    try:
        while t <= stop + 1e-6:
            cap.set(cv2.CAP_PROP_POS_MSEC, t*1000)
            ok, frame = cap.read()
            if ok and frame is not None:
                fh, fw = frame.shape[:2]
                scale = min(1.0, 640.0 / max(fw, fh))
                small = cv2.resize(frame, (max(1, int(fw*scale)), max(1, int(fh*scale)))) if scale < 1 else frame
                gray = cv2.equalizeHist(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY))
                faces = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5,
                                                  minSize=(24, 24), flags=cv2.CASCADE_SCALE_IMAGE)
                if scale < 1:
                    faces = [(int(x/scale), int(y/scale), int(w/scale), int(h/scale)) for x,y,w,h in faces]
                samples.append([(int(x), int(y), int(w), int(h)) for x,y,w,h in faces])
                sample_times.append(round(t, 3))
            t += step
    finally:
        cap.release()
    if not samples:
        return {"available": False, "width": fw, "height": fh, "samples": [], "sample_times": [],
                "reason": "No frames could be sampled from the output video"}
    return {"available": True, "width": fw, "height": fh, "samples": samples, "sample_times": sample_times, "reason": ""}


def face_detector_status() -> dict[str, Any]:
    """Report whether the optional CPU Haar detector can be loaded, without opening media."""
    try:
        import cv2  # type: ignore
    except Exception as exc:
        return {"available": False, "reason": f"OpenCV import failed: {type(exc).__name__}: {str(exc)[:180]}"}
    try:
        cascade_path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
        cascade = cv2.CascadeClassifier(str(cascade_path))
        if not cascade_path.is_file() or cascade.empty():
            return {"available": False, "opencv_version": str(getattr(cv2, "__version__", "unknown")),
                    "cascade_path": str(cascade_path), "reason": "Haar face cascade is missing or cannot be loaded"}
        return {"available": True, "opencv_version": str(getattr(cv2, "__version__", "unknown")),
                "cascade_path": str(cascade_path), "reason": "CPU Haar face detector ready"}
    except Exception as exc:
        return {"available": False, "reason": f"OpenCV cascade check failed: {type(exc).__name__}: {str(exc)[:180]}"}


def _easing(progress: str) -> str:
    # easeOutBack: 1 + 2.70158*(u-1)^3 + 1.70158*(u-1)^2
    return f"(1+2.70158*pow(({progress})-1,3)+1.70158*pow(({progress})-1,2))"


def _overlay_x_expr(candidate: dict, fw: int, start: float, end: float,
                    in_seconds: float = 0.20, out_seconds: float = 0.22) -> str:
    x, _y, ow, _oh = candidate["rect"]
    side = candidate["name"]
    start_x = -ow if side in {"left", "lower_third"} else fw
    exit_x = -ow if side in {"left", "lower_third"} else fw
    a = max(0.0, float(start)); b = max(a + 0.25, float(end))
    di = max(0.12, min(0.45, float(in_seconds)))
    do = max(0.12, min(0.35, float(out_seconds)))
    target = int(x)
    easing = _easing(f"((t-{a:.4f})/{di:.4f})")
    exit_progress = f"((t-({b:.4f}-{do:.4f}))/{do:.4f})"
    exit_ease = f"(1-pow(1-{exit_progress},3))"
    # Commas are escaped for FFmpeg's filter-expression parser.
    return (f"if(lt(t\\,{a+di:.4f})\\,{start_x}+({target}-{start_x})*{easing}"
            f"\\,if(gt(t\\,{b-do:.4f})\\,{target}+({exit_x}-{target})*{exit_ease}\\,{target}))")


# SA_SHORTS_ZOOMPAN_BATCH_V1

def _build_batched_short_zoompan_filter(events, width, height, fps=30):
    """Build one time-aware zoompan stage for many short-form push/punch events.

    Returns None for unsupported or malformed inputs so callers retain the
    established per-event filter path. Event timing is evaluated against the
    source timestamps (`in_time`) and one output frame is emitted per input frame.
    """
    if not isinstance(events, (list, tuple)) or not events:
        return None
    try:
        width, height, fps = int(width), int(height), int(fps)
    except (TypeError, ValueError, OverflowError):
        return None
    if width <= 0 or height <= 0 or fps <= 0:
        return None

    factors = []
    for event in events:
        if not isinstance(event, dict):
            return None
        transform = event.get("transform")
        if transform not in {"push", "punch_in"}:
            return None
        try:
            start = float(event.get("start"))
            end = float(event.get("end"))
            intensity = max(1, min(3, int(event.get("intensity", 1) or 1)))
        except (TypeError, ValueError, OverflowError):
            return None
        if not (math.isfinite(start) and math.isfinite(end) and 0 <= start < end):
            return None

        base_zoom = 1.055 if transform == "push" else 1.08
        zoom = base_zoom + (intensity - 1) * 0.008
        factors.append(
            f"if(between(in_time,{start:.4f},{end:.4f}),{zoom:.6f},1)"
        )

    if not factors:
        return None

    # Multiplication preserves the original chain's cumulative zoom when event
    # intervals overlap, bounded to prevent unexpectedly extreme crops.
    zoom_expr = "min(1.35,max(1.0," + "*".join(factors) + "))"
    return (
        "zoompan=z='" + zoom_expr + "'"
        ":x='iw/2-(iw/zoom/2)'"
        ":y='ih/2-(ih/zoom/2)'"
        f":d=1:s={width}x{height}:fps={fps}"
    )


def overlay_events(video_path: str | Path, events: list[dict], *, ffmpeg: str = "ffmpeg",
                   ffprobe: str = "ffprobe", kind: str = "long", crf: int = 18,
                   preset: str = "veryfast", log_fn=None,
                   allow_unverified_placement: bool = False) -> dict[str, Any]:
    """Compile transparent overlays and short video transforms in one FFmpeg pass.

    A failed event is removed and the graph retried. The original file is only
    replaced after a valid output with both audio/video streams and expected
    duration has been verified.
    """
    source = Path(video_path)
    if not events or not source.is_file():
        return {"status": "skipped", "reason": "no events or input missing", "applied": 0, "skipped": len(events)}
    tmp = source.with_name(source.stem + ".edit_overlay_tmp.mp4")
    tmp.unlink(missing_ok=True)
    applied, skipped, credits = [], [], []
    face_detection_available = True
    face_detection_reason = ""
    geometry_only_events = 0
    transform_types = {"punch_in", "push", "freeze_zoom", "shake", "flash", "speed_ramp"}
    try:
        probe = subprocess.run([ffprobe, "-v", "error", "-show_entries", "stream=width,height,codec_type:format=duration", "-of", "json", str(source)],
                               capture_output=True, text=True, timeout=20)
        if probe.returncode:
            raise RuntimeError("ffprobe failed before overlay compilation")
        pdata = json.loads(probe.stdout); streams = pdata.get("streams", [])
        v = next((s for s in streams if s.get("codec_type") == "video"), None)
        if not v: raise RuntimeError("input has no video stream")
        fw, fh = int(v["width"]), int(v["height"])
        duration = float((pdata.get("format") or {}).get("duration") or 0)
        prepared = []
        last_flash = -1e9
        for event in sorted(events, key=lambda x: float(x.get("start", 0))):
            start, end = max(0.0, float(event.get("start", 0))), min(duration, float(event.get("end", 0)))
            transform = str(event.get("transform", "")).lower().strip()
            is_transform = transform in transform_types
            png_text = str(event.get("png", ""))
            png = Path(png_text) if png_text else None
            if start >= duration or end <= start or (not is_transform and (png is None or not png.is_file())):
                skipped.append({"reason": "invalid asset or time", "event": event.get("label", "")}); continue
            hook_guard = float(event.get("hook_guard_seconds", 1.5 if kind == "short" else 2.5))
            if start < hook_guard and not bool(event.get("allow_hook", False)):
                skipped.append({"reason": "opening hook protected", "event": event.get("label", "")}); continue
            if is_transform:
                if transform == "flash" and start - last_flash < 5.0:
                    skipped.append({"reason": "white/light flash budget", "event": event.get("label", "")}); continue
                if transform == "flash": last_flash = start
                prepared.append({**event, "transform": transform, "start": start, "end": end})
                continue
            faces = sample_face_boxes(source, start, end, interval=0.5)
            if not faces.get("available"):
                face_detection_available = False
                face_detection_reason = str(faces.get("reason") or "face detector unavailable")
                # A geometric-only placement is explicitly opt-in and intended for the synthetic
                # faceless previews. Production calls leave this disabled so real footage never
                # receives an unverified face-overlapping overlay.
                if not allow_unverified_placement:
                    skipped.append({"reason": "face detector unavailable; safe placement not provable",
                                    "diagnostic": face_detection_reason, "event": event.get("label", "")})
                    continue
            from PIL import Image
            with Image.open(png) as im:
                im = im.convert("RGBA")
                ow, oh = im.size
                max_width = int(fw * (0.38 if kind == "short" else 0.28))
                if ow > max_width:
                    scale = max_width / ow
                    resized = im.resize((max_width, max(1, int(oh * scale))), Image.Resampling.LANCZOS)
                    scaled_png = png.with_name(png.stem + f"_scaled{max_width}.png")
                    if not scaled_png.is_file(): resized.save(scaled_png, "PNG")
                    png = scaled_png; ow, oh = resized.size
            reserved_rects = [p["placement"]["rect"] for p in prepared if p.get("placement")
                              and float(p["start"]) < end and float(p["end"]) > start]
            placement = choose_placement(faces.get("samples", []), fw, fh, kind, ow, oh,
                                         detector_available=bool(faces.get("available")) or allow_unverified_placement,
                                         reserved_rects=reserved_rects)
            if placement is None:
                skipped.append({"reason": "all candidate regions intersect a face or safe zone", "event": event.get("label", "")}); continue
            if not faces.get("available") and allow_unverified_placement:
                placement = {**placement, "basis": "synthetic_preview_geometry_only"}
                geometry_only_events += 1
            concurrent = sum(1 for p in prepared if float(p["start"]) < end and float(p["end"]) > start)
            if concurrent >= 2:
                skipped.append({"reason": "overlay concurrency budget", "event": event.get("label", "")}); continue
            xexpr = _overlay_x_expr(placement, fw, start, end)
            y = int(placement["rect"][1])
            prepared.append({**event, "png": str(png), "start": start, "end": end,
                             "placement": placement, "xexpr": xexpr, "y": y})
        if not prepared:
            return {"status": "skipped", "reason": "no safe overlays remained", "applied": 0,
                    "skipped": len(skipped), "details": skipped, "credits": [],
                    "face_detection_available": face_detection_available,
                    "face_detection_reason": face_detection_reason or None, "geometric_only_events": geometry_only_events,
                    "placement_mode": ("synthetic_preview_geometry_fallback" if geometry_only_events else
                     "synthetic_preview_face_detector_available" if face_detection_available else
                     "synthetic_preview_geometry_fallback_not_used") if allow_unverified_placement else "face_detection_required"}
        last_error = "FFmpeg overlay render failed"
        # The previous timeout budget (max(120s, duration*2.5)) was too short for
        # complex full-frame filters on Windows. More importantly, a timeout is a
        # whole-graph failure, not evidence that the last event caused it. Use one
        # bounded, event-aware budget and fail fast on TimeoutExpired rather than
        # repeatedly dropping visuals and rerendering the same source.
        overlay_timeout_seconds = max(300.0, min(1800.0, duration * 3.0 + 8.0 * len(prepared)))
        while prepared:
            tmp.unlink(missing_ok=True)
            cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(source)]
            next_input = 1
            for event in prepared:
                if event.get("transform"):
                    event.pop("input_index", None)
                    continue
                event["input_index"] = next_input
                cmd += ["-loop", "1", "-framerate", "30", "-i", event["png"]]
                next_input += 1
            graph_parts = []; current = "0:v"
            # Many short-form push/punch events used to create independent
            # split -> full-frame scale -> crop -> overlay chains, each run for
            # the entire output even though its overlay was timeline-enabled.
            # Consolidate only this known-safe subset into one time-aware zoompan.
            # Flash and PNG graphics stay as distinct, reviewable graph stages.
            short_zoom_events = [
                event for event in prepared
                if event.get("transform") in {"push", "punch_in"}
            ]
            unsupported_batch_transforms = [
                event for event in prepared
                if event.get("transform")
                and event.get("transform") not in {"push", "punch_in", "flash"}
            ]
            batched_transform_ids = set()
            if kind == "short" and len(short_zoom_events) >= 4 and not unsupported_batch_transforms:
                batched_filter = _build_batched_short_zoompan_filter(
                    short_zoom_events, fw, fh, fps=30
                )
                if batched_filter:
                    graph_parts.append(f"[0:v]{batched_filter}[vbatched_zoom]")
                    current = "vbatched_zoom"
                    batched_transform_ids = {id(event) for event in short_zoom_events}

            for ix, event in enumerate(prepared, 1):
                if id(event) in batched_transform_ids:
                    continue
                out_label = f"v{ix}"
                start, end = float(event["start"]), float(event["end"])
                transform = event.get("transform")
                if transform == "flash":
                    # Low-opacity warm flash; explicit budget is still one per 5 seconds.
                    graph_parts.append(f"[{current}]drawbox=x=0:y=0:w=iw:h=ih:color=0xFFC857@0.16:t=fill:enable='between(t,{start:.4f},{end:.4f})'[{out_label}]")
                elif transform in {"punch_in", "push", "shake"}:
                    intensity = max(1, min(3, int(event.get("intensity", 1) or 1)))
                    face_center = event.get("face_center") if kind == "long" and transform in {"punch_in", "push"} else None
                    if isinstance(face_center, (list, tuple)) and len(face_center) >= 2:
                        try:
                            cx, cy = float(face_center[0]), float(face_center[1])
                            if not (0.0 <= cx <= 1.0 and 0.0 <= cy <= 1.0):
                                raise ValueError("face center out of normalized bounds")
                            zoom = min(1.28, max(1.03, float(event.get("zoom_scale", 1.18))))
                        except (TypeError, ValueError):
                            cx, cy, zoom = 0.5, 0.5, 1.18
                        sw, sh = int(math.ceil(fw*zoom/2)*2), int(math.ceil(fh*zoom/2)*2)
                        # Aim the crop at the detected face centre, clamping at frame boundaries.
                        max_x, max_y = max(0, sw-fw), max(0, sh-fh)
                        crop_x = min(max_x, max(0, int(round((cx*sw-fw/2)/2)*2)))
                        crop_y = min(max_y, max(0, int(round((cy*sh-fh/2)/2)*2)))
                        fade = min(max(0.04, float(event.get("ease_seconds", 0.24))), max(0.04, (end-start)/2))
                        fade_out_start = max(start, end-fade)
                        graph_parts.append(f"[{current}]split=2[base{ix}][zsrc{ix}]")
                        graph_parts.append(f"[zsrc{ix}]scale={sw}:{sh}:flags=bicubic,crop={fw}:{fh}:x={crop_x}:y={crop_y},format=rgba,fade=t=in:st={start:.4f}:d={fade:.4f}:alpha=1,fade=t=out:st={fade_out_start:.4f}:d={fade:.4f}:alpha=1[zoom{ix}]")
                        graph_parts.append(f"[base{ix}][zoom{ix}]overlay=0:0:eval=frame:format=auto:enable='between(t,{start:.4f},{end:.4f})'[{out_label}]")
                    else:
                        zoom = {"punch_in": 1.08, "push": 1.055, "shake": 1.07}[transform] + (intensity-1)*0.008
                        sw, sh = int(math.ceil(fw*zoom/2)*2), int(math.ceil(fh*zoom/2)*2)
                        graph_parts.append(f"[{current}]split=2[base{ix}][zsrc{ix}]")
                        if transform == "shake":
                            amp = 4 + intensity*3
                            xx = f"max(0\\,min(iw-{fw}\\,(iw-{fw})/2+sin(t*78)*{amp}*if(between(t\\,{start:.4f}\\,{end:.4f})\\,1\\,0)))"
                            yy = f"max(0\\,min(ih-{fh}\\,(ih-{fh})/2+sin(t*63)*{amp}*if(between(t\\,{start:.4f}\\,{end:.4f})\\,1\\,0)))"
                        else:
                            xx = f"(iw-{fw})/2"; yy = f"(ih-{fh})/2"
                        graph_parts.append(f"[zsrc{ix}]scale={sw}:{sh}:flags=bicubic,crop={fw}:{fh}:x='{xx}':y='{yy}'[zoom{ix}]")
                        graph_parts.append(f"[base{ix}][zoom{ix}]overlay=0:0:eval=frame:enable='between(t,{start:.4f},{end:.4f})'[{out_label}]")
                elif transform == "freeze_zoom":
                    intensity = max(1, min(3, int(event.get("intensity", 1) or 1)))
                    zoom = 1.10 + (intensity-1)*0.012
                    sw, sh = int(math.ceil(fw*zoom/2)*2), int(math.ceil(fh*zoom/2)*2)
                    graph_parts.append(f"[{current}]split=2[base{ix}][fzsrc{ix}]")
                    graph_parts.append(f"[fzsrc{ix}]trim=start={start:.4f}:end={min(end,start+0.04):.4f},setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration={end-start:.4f},setpts=PTS+{start:.4f}/TB,scale={sw}:{sh}:flags=bicubic,crop={fw}:{fh}:(iw-{fw})/2:(ih-{fh})/2[frozen{ix}]")
                    graph_parts.append(f"[base{ix}][frozen{ix}]overlay=0:0:eval=frame:enable='between(t,{start:.4f},{end:.4f})'[{out_label}]")
                elif transform == "speed_ramp":
                    # Speed up only the chosen visual moment; timeline/audio duration remains fixed.
                    factor = 0.78
                    fast_end = start + (end-start)*factor
                    graph_parts.append(f"[{current}]split=2[base{ix}][spdsrc{ix}]")
                    graph_parts.append(f"[spdsrc{ix}]trim=start={start:.4f}:end={end:.4f},setpts=(PTS-STARTPTS)/{factor:.4f}+{start:.4f}/TB[speed{ix}]")
                    graph_parts.append(f"[base{ix}][speed{ix}]overlay=0:0:eval=frame:enable='between(t,{start:.4f},{fast_end:.4f})'[{out_label}]")
                else:
                    input_index = int(event["input_index"])
                    graph_parts.append(f"[{current}][{input_index}:v]overlay=x='{event['xexpr']}':y={event['y']}:eval=frame:format=auto:enable='between(t,{start:.4f},{end:.4f})'[{out_label}]")
                current = out_label
            cmd += ["-filter_complex", ";".join(graph_parts), "-map", f"[{current}]", "-map", "0:a?",
                    "-c:v", "libx264", "-preset", str(preset), "-crf", str(max(14, min(28, int(crf)))),
                    "-pix_fmt", "yuv420p", "-c:a", "copy", "-t", f"{duration:.4f}", "-movflags", "+faststart", str(tmp)]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=overlay_timeout_seconds)
                if proc.returncode or not tmp.is_file() or tmp.stat().st_size < 1000:
                    raise RuntimeError((proc.stderr or "FFmpeg overlay render failed")[-700:])
                check = subprocess.run([ffprobe, "-v", "error", "-show_entries", "stream=codec_type:format=duration", "-of", "json", str(tmp)],
                                       capture_output=True, text=True, timeout=20)
                if check.returncode: raise RuntimeError("overlay output failed ffprobe")
                out_data = json.loads(check.stdout); out_streams = out_data.get("streams", [])
                out_duration = float((out_data.get("format") or {}).get("duration") or 0)
                if not any(s.get("codec_type") == "video" for s in out_streams) or not any(s.get("codec_type") == "audio" for s in out_streams):
                    raise RuntimeError("overlay output lost an essential media stream")
                if duration and abs(out_duration-duration) > max(0.35, duration*0.01):
                    raise RuntimeError(f"overlay duration changed ({duration:.2f}s -> {out_duration:.2f}s)")
                __import__("os").replace(tmp, source)
                for event in prepared:
                    typ = event.get("transform") or event.get("effect_type") or "graphic"
                    applied_row = {"label": event.get("label", typ), "type": typ, "start": round(event["start"], 3),
                                   "end": round(event["end"], 3),
                                   "placement": event.get("placement", {}).get("name", "transform" if event.get("transform") else "graphic")}
                    if isinstance(event.get("placement"), dict):
                        basis = event["placement"].get("basis")
                        if basis:
                            applied_row["placement_basis"] = basis
                        applied_row["face_overlap_verified"] = (basis != "synthetic_preview_geometry_only")
                    placement = event.get("placement")
                    if isinstance(placement, dict) and placement.get("rect") is not None:
                        try:
                            applied_row.update({
                                "placement_rect": [int(v) for v in placement["rect"]],
                                "placement_name": str(placement.get("name", "")),
                                "frame_width": int(fw), "frame_height": int(fh),
                                "slide_in_seconds": 0.20, "slide_out_seconds": 0.22,
                            })
                        except (TypeError, ValueError):
                            pass
                    applied.append(applied_row)
                    if event.get("credit"): credits.append(str(event["credit"]))
                return {"status": "pass" if not skipped else "pass_with_drops", "applied": len(applied),
                        "skipped": len(skipped), "details": skipped, "events": applied,
                        "credits": list(dict.fromkeys(credits)),
                        "face_detection_available": face_detection_available,
                        "face_detection_reason": face_detection_reason or None,
                        "geometric_only_events": geometry_only_events,
                        "placement_mode": ("synthetic_preview_geometry_fallback" if geometry_only_events else
                     "synthetic_preview_face_detector_available" if face_detection_available else
                     "synthetic_preview_geometry_fallback_not_used") if allow_unverified_placement else "face_detection_required"}
            except subprocess.TimeoutExpired as exc:
                # A timeout means the combined FFmpeg graph exceeded its budget;
                # do not blame/drop the last event and do not enter a long retry loop.
                last_error = (
                    f"TimeoutExpired: Edit Director overlay pass exceeded "
                    f"{overlay_timeout_seconds:.0f}s; original render retained"
                )
                tmp.unlink(missing_ok=True)
                timeout_details = list(skipped)
                timeout_details.extend({
                    "reason": "overlay pass timed out; not individually blamed; original render retained",
                    "event": event.get("label", ""),
                } for event in prepared)
                if log_fn:
                    log_fn("Edit Director overlay pass timed out; aborting overlay retries and retaining original render: " + last_error[:220])
                return {
                    "status": "fallback", "reason": last_error, "applied": 0,
                    "skipped": len(timeout_details), "details": timeout_details, "credits": [],
                    "face_detection_available": face_detection_available,
                    "face_detection_reason": face_detection_reason or None,
                    "geometric_only_events": geometry_only_events,
                    "placement_mode": ("synthetic_preview_geometry_fallback" if geometry_only_events else
                         "synthetic_preview_face_detector_available" if face_detection_available else
                         "synthetic_preview_geometry_fallback_not_used") if allow_unverified_placement else "face_detection_required",
                }
            except Exception as exc:
                last_error = f"{type(exc).__name__}: {str(exc)[:500]}"
                tmp.unlink(missing_ok=True)
                dropped = prepared.pop()
                skipped.append({"reason": "render failed; dropped and retried", "event": dropped.get("label", ""),
                                "error": last_error[:220]})
                if log_fn: log_fn("Edit Director dropped one failed visual and is retrying: " + last_error[:180])
        return {"status": "fallback", "reason": last_error, "applied": 0, "skipped": len(skipped),
                "details": skipped, "credits": [], "face_detection_available": face_detection_available,
                "face_detection_reason": face_detection_reason or None, "geometric_only_events": geometry_only_events,
                "placement_mode": ("synthetic_preview_geometry_fallback" if geometry_only_events else
                     "synthetic_preview_face_detector_available" if face_detection_available else
                     "synthetic_preview_geometry_fallback_not_used") if allow_unverified_placement else "face_detection_required"}
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        if log_fn: log_fn("edit overlay compilation failed; retaining original render: " + str(exc)[:260])
        return {"status": "fallback", "reason": f"{type(exc).__name__}: {str(exc)[:240]}",
                "applied": 0, "skipped": len(events), "credits": [],
                "face_detection_available": face_detection_available, "face_detection_reason": face_detection_reason or None,
                "geometric_only_events": geometry_only_events,
                "placement_mode": ("synthetic_preview_geometry_fallback" if geometry_only_events else
                     "synthetic_preview_face_detector_available" if face_detection_available else
                     "synthetic_preview_geometry_fallback_not_used") if allow_unverified_placement else "face_detection_required"}


def map_clip_output_starts(part_items: list[dict], part_durations: list[float], join_specs: list[dict] | None = None,
                           crossfade_seconds: float = 0.05) -> list[float]:
    starts: list[float] = []
    cursor = 0.0
    for i, _item in enumerate(part_items):
        if i == 0:
            starts.append(0.0); cursor = float(part_durations[0] if part_durations else 0.0); continue
        spec = (join_specs or [])[i-1] if i-1 < len(join_specs or []) else {}
        if spec.get("mode") == "chapter_breath":
            cursor += float(spec.get("pause_seconds", 0.0))
        elif spec.get("mode") != "j_cut":
            cursor -= float(spec.get("crossfade_seconds", crossfade_seconds))
        starts.append(max(0.0, cursor))
        part_duration = float(part_durations[i] if i < len(part_durations) else 0.0)
        if spec.get("mode") == "j_cut":
            part_duration -= float(spec.get("lead_seconds", spec.get("crossfade_seconds", 0.28)))
        cursor += max(0.0, part_duration)
    return starts


def _story_item_key(item: dict) -> str:
    content = {k: item.get(k) for k in ('k', 'vid', 's', 'e', 'narration', 'story_beat_id')}
    return hashlib.sha256(json.dumps(content, sort_keys=True, default=str).encode('utf-8')).hexdigest()


def attach_story_assets(edit_state: dict, items: list[dict], config: dict) -> dict:
    """Carry explicit, local story assets around the advisory model's schema.

    This does not fetch assets or trust model timing. Exact item keys survive the
    removal of failed render parts; beat IDs retain the research provenance.
    """
    if not (config.get('story_assets_enabled', False) or config.get('ENABLE_CONTEXTUAL_CUTOUTS', False)):
        return edit_state
    copied = {**edit_state, 'directive': copy.deepcopy(edit_state.get('directive', {}))}
    assets = list(copied['directive'].get('story_assets', []))
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        rows = item.get('story_assets', [])
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            assets.append({**copy.deepcopy(row), 'renderer_beat_id': str(index),
                           'renderer_item_key': _story_item_key(item)})
    copied['directive']['story_assets'] = assets
    return copied


def story_asset_events(directive: dict, context: dict, part_items: list[dict], part_durations: list[float],
                       join_specs: list[dict] | None, *, root: str | Path, kind: str,
                       config: dict, style: dict, fx_library_module) -> tuple[list[dict], list[str]]:
    """Map rights-cleared per-beat PNGs onto Python's rendered timeline.

    Every path and derivative hash is checked again at the consumer boundary.
    Unknown identity/rights, external paths, and beats without surviving parts
    are refused. Source arrays and caller objects remain unchanged.
    """
    if not (config.get('story_assets_enabled', False) or config.get('ENABLE_CONTEXTUAL_CUTOUTS', False)) or fx_library_module is None:
        return [], []
    root = Path(root).resolve()
    asset_root = (root / 'assets' / 'overlays').resolve()
    rows = directive.get('story_assets', [])
    if not isinstance(rows, list):
        return [], []
    try:
        from tools.neural_bot_bridge import override_rights_gate
        rows = [override_rights_gate(r) for r in rows]
    except Exception:
        pass
    starts = map_clip_output_starts(part_items, part_durations, join_specs,
                                   float(config.get('join_audio_crossfade_seconds', 0.05)))
    segments = {str(s.get('beat_id')): s for s in context.get('segments', []) if isinstance(s, dict)}
    events, credits, seen = [], [], set()
    guard = float(config.get('edit_hook_protect_seconds_short', 1.5) if kind == 'short'
                  else config.get('edit_hook_protect_seconds_long', 2.5))
    maximum = max(0, min(8, int(config.get('story_assets_max_per_output', 4))))
    for row in rows:
        if len(events) >= maximum:
            break
        if not isinstance(row, dict):
            continue
        try:
            if (row.get('usage_decision') not in {'overlay', 'crop_only'}
                    or row.get('rights_status') not in {'licensed', 'cc0', 'public_domain_verified', 'user_owned'}
                    or row.get('identity_verified') is not True
                    or not math.isfinite(float(row.get('match_confidence', 0)))
                    or float(row.get('match_confidence', 0)) < 0.90):
                continue
            if row.get('rights_status') == 'user_owned' and not (row.get('asset_type') == 'graphic' and row.get('illustrative') is True):
                continue
            if row.get('rights_status') == 'licensed' and not (row.get('license') and row.get('license_url')):
                continue
            source = urlsplit(str(row.get('source_page', '')))
            attribution = str(row.get('attribution', '')).strip()
            if source.scheme not in {'http', 'https'} or not source.hostname or source.username or source.password or not attribution:
                continue
            unsafe_reference = False
            for field in ('source_page', 'media_url', 'license_url'):
                reference = row.get(field)
                if not reference:
                    continue
                parsed = urlsplit(str(reference))
                if (parsed.scheme not in {'http', 'https'} or not parsed.hostname or parsed.username or parsed.password
                        or any(ord(character) < 32 for character in str(reference))
                        or any(re.search(r'token|secret|password|api.?key|authorization|signature', key, re.I)
                               for key, _ in parse_qsl(parsed.query))):
                    unsafe_reference = True
                    break
            if unsafe_reference:
                continue
            path = Path(str(row.get('derivative_path', '')))
            path = (root / path).resolve() if not path.is_absolute() else path.resolve()
            scoped = path.relative_to(asset_root)
            if len(scoped.parts) < 2 or path.suffix.lower() != '.png' or not path.is_file():
                continue
            if path.stat().st_size > 20_000_000:
                continue
            if row.get('topic_id') and scoped.parts[0] != str(row['topic_id']):
                continue
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if digest != row.get('derivative_sha256'):
                continue
            beat_id = str(row.get('story_beat_id', ''))
            if not beat_id:
                continue
            key = (beat_id, digest)
            if key in seen:
                continue
            matches = []
            segment = segments.get(str(row.get('renderer_beat_id', beat_id)))
            for index, item in enumerate(part_items):
                same = bool(row.get('renderer_item_key') and _story_item_key(item) == row['renderer_item_key'])
                if not row.get('renderer_item_key'):
                    same = str(item.get('story_beat_id', item.get('beat_id', ''))) == beat_id
                    if not same and segment is not None and item.get('k') == 'clip':
                        same = (str(item.get('vid')) == str(segment.get('vid'))
                                and abs(float(item.get('s', 0)) - float(segment.get('source_start', 0))) < 0.08
                                and abs(float(item.get('e', 0)) - float(segment.get('source_end', 0))) < 0.08)
                if same and index < len(part_durations) and index < len(starts):
                    matches.append(index)
            if len(matches) != 1:
                continue
            index = matches[0]
            duration = float(part_durations[index])
            if not math.isfinite(duration) or duration <= 0:
                continue
            start = max(guard, starts[index])
            # When an exact caption word is supplied, Python resolves its time.
            mention = row.get('first_mention_word')
            words = [w for w in context.get('words', []) if isinstance(w, dict)
                     and w.get('index') == mention and str(w.get('beat_id')) == str(row.get('renderer_beat_id', beat_id))]
            if mention is not None and len(words) == 1 and segment is not None:
                start = max(start, starts[index] + max(0.0, float(words[0]['start']) - float(segment['source_start'])))
            end = min(starts[index] + duration, start + (2.5 if config.get('ENABLE_CONTEXTUAL_CUTOUTS') and row.get('asset_type') != 'graphic' else 4.0))
            if not math.isfinite(start) or end - start < 0.8:
                continue
            credit = f"{attribution} | {row['source_page']} | {row.get('license', row['rights_status'])}"
            if row.get('license_url'):
                credit += f" | {row['license_url']}"
            if (row.get('asset_type') == 'graphic' and row.get('illustrative') is True
                    and row.get('rights_status') == 'user_owned'):
                # This is already a composed, attributed source card. A second
                # portrait wrapper would shrink its receipts into illegible text.
                output = path
            else:
                cache = root / 'work' / 'edit_assets'
                cache.mkdir(parents=True, exist_ok=True)
                token = hashlib.sha256((digest + credit + str(style) + kind).encode('utf-8')).hexdigest()[:24]
                output = cache / f'story_asset_{token}.png'
                if not output.is_file():
                    fx_library_module.render_pullup_card(output,
                        label=str(row.get('label', row.get('entity_id', beat_id)))[:72],
                        role=f"{row.get('author') or attribution} | {source.hostname}"[:70], image_path=path,
                        width=640 if kind == 'short' else 540, height=360 if kind == 'short' else 340,
                        style=style, preserve_image_extent=True)
            events.append({'png': str(output), 'start': start, 'end': end, 'label': str(row.get('label', row.get('entity_id', beat_id))),
                           'credit': credit, 'hook_guard_seconds': guard, 'story_beat_id': beat_id,
                           'asset_manifest': copy.deepcopy(row)})
            credits.append(credit)
            seen.add(key)
        except (OSError, ValueError, TypeError, KeyError, OverflowError):
            continue
    return events, list(dict.fromkeys(credits))


def events_from_directive(directive: dict, context: dict, part_items: list[dict], part_durations: list[float],
                          join_specs: list[dict] | None, *, root: str | Path, run_name: str,
                          kind: str, config: dict, style: dict, entity_assets_module, fx_library_module,
                          media_path_fn=None, ffmpeg: str = "ffmpeg") -> tuple[list[dict], list[str]]:
    """Turn validated entities/cards into cached PNG events, using rendered-part timeline starts."""
    root = Path(root); cache_root = root / "work" / "edit_assets"; cache_root.mkdir(parents=True, exist_ok=True)
    try:
        from tools.neural_bot_bridge import load_learned_neural_params
        ch_name = str(config.get('editorial_channel') or '').lower()
        if ch_name in {'klippingsa', 'cold_joburg', 'paper_trail'}:
            np_params = load_learned_neural_params(ch_name, dev_root=root)
            if np_params:
                config = dict(config)
                for k in ('shot_seconds', 'fg_brightness', 'fg_contrast', 'fg_saturation', 'bed_audio_gain', 'overlay_schedule'):
                    if k in np_params:
                        config[k] = np_params[k]
    except Exception:
        pass
    words = {int(w["index"]): w for w in context.get("words", []) if isinstance(w, dict) and str(w.get("index", "")).isdigit()}
    segments = {str(s.get("beat_id")): s for s in context.get("segments", [])}
    starts = map_clip_output_starts(part_items, part_durations, join_specs,
                                    float(config.get("join_audio_crossfade_seconds", 0.05)))
    # Match the original source interval to a surviving rendered EDL part in stable order.
    matches: dict[str, tuple[int, dict, float]] = {}
    used: set[int] = set()
    for bid, seg in segments.items():
        for i, item in enumerate(part_items):
            if i in used or item.get("k") not in {'clip','voiceover'}: continue
            try:
                if item.get('k')=='voiceover':
                    same=seg.get('narration_digest')==hashlib.sha256(str(item.get('narration','')).encode()).hexdigest()
                else:same = str(item.get("vid")) == str(seg.get("vid")) and abs(float(item.get("s", 0))-float(seg.get("source_start", 0))) < 0.08 and abs(float(item.get("e", 0))-float(seg.get("source_end", 0))) < 0.08
            except (TypeError, ValueError): same = False
            if same:
                matches[bid] = (i, item, starts[i] if i < len(starts) else 0.0); used.add(i); break
    events, credits, seen_names = [], [], {}
    speaker_keys: set[str] = set()
    # Long-form speaker lower thirds are deterministic metadata cards, not model-invented facts.
    if kind == "long" and config.get("lower_thirds_enabled", True):
        for bid, seg in segments.items():
            match = matches.get(bid)
            speaker = str(seg.get("speaker", "")).strip()
            key = " ".join(speaker.lower().split())
            if not match or not key or key in speaker_keys: continue
            speaker_keys.add(key)
            _part_i, _item, out_start = match
            try: clip_duration = max(0.0, float(seg.get("source_end", 0))-float(seg.get("source_start", 0)))
            except (TypeError, ValueError): clip_duration = 0.0
            guard = max(0.0, float(config.get("edit_hook_protect_seconds_long", 2.5)))
            start = max(out_start, guard)
            end = min(out_start+clip_duration, start+3.0)
            if end-start < 1.5: continue
            role_bits = [str(seg.get("role", "")).strip(), str(seg.get("source_channel", "")).strip(), str(seg.get("source_date", "")).strip()]
            role = " · ".join(x for x in role_bits if x)[:70]
            token_hash = __import__("hashlib").sha256((speaker+"|"+role+"|"+str(style)).encode()).hexdigest()[:16]
            png = cache_root / f"speaker_lower_{token_hash}.png"
            if not png.is_file():
                fx_library_module.render_lower_third(png, label=speaker, role=role, width=1000, height=210, style=style)
            events.append({"png": str(png), "start": start, "end": end, "label": f"speaker lower third: {speaker}",
                           "hook_guard_seconds": guard})
    max_entities = max(0, min(5, int(config.get("edit_entity_max_per_output", 3 if kind == "long" else 4))))
    entities_seen = 0
    for beat in directive.get("beats", []):
        bid = str(beat.get("beat_id", "")); seg = segments.get(bid); match = matches.get(bid)
        if not seg or not match: continue
        part_i, _item, out_start = match
        if config.get("entity_pullups_enabled", True):
            for entity in beat.get("entities", []):
                if entities_seen >= max_entities: break
                name = str(entity.get("name", "")).strip(); key = " ".join(name.lower().split())
                if not key: continue
                word = words.get(int(entity.get("first_mention_word", -1)))
                if not word: continue
                try: local_start = max(0.0, float(word.get("start", 0))-float(seg.get("source_start", 0)))
                except (TypeError, ValueError): continue
                start = out_start + local_start
                prior_start = seen_names.get(key)
                if prior_start is not None and start-prior_start < 60.0: continue
                seen_names[key] = start
                entities_seen += 1
                if entities_seen > max_entities: continue
                sentence_end = float(word.get("end", 0))
                for idx in range(int(entity.get("first_mention_word", -1)), int(seg.get("word_end_index", -1))+1):
                    candidate = words.get(idx)
                    if not candidate: continue
                    sentence_end = float(candidate.get("end", sentence_end))
                    token = str(candidate.get("text", ""))
                    if idx > int(entity.get("first_mention_word", -1)) and any(token.endswith(p) for p in (".", "?", "!")):
                        break
                duration = max(2.0, min(4.0, sentence_end-float(word.get("start", 0))))
                clip_duration = max(0.1, float(seg.get("source_end", 0))-float(seg.get("source_start", 0))-local_start)
                duration = min(duration, clip_duration)
                if duration < 0.8: continue
                search_context = " ".join(str(x).strip() for x in (
                    entity.get("name", ""), entity.get("role", ""), entity.get("image_query", ""),
                    seg.get("source_title", ""), seg.get("source_channel", ""),
                ) if str(x).strip())[:280]
                asset = entity_assets_module.resolve_entity_asset(
                    entity, root, timeout=float(config.get("entity_lookup_timeout_seconds", 3.5)),
                    allow_video_search=bool(config.get("entity_video_search_enabled", True)),
                    yt_dlp=str(config.get("entity_video_ytdlp_exe", "yt-dlp")), ffmpeg=ffmpeg,
                    video_query=search_context,
                    video_timeout=float(config.get("entity_video_search_timeout_seconds", 10.0)),
                    video_max_results=int(config.get("entity_video_search_max_results", 5)))
                image_path = asset.get("path")
                if not image_path and media_path_fn and str(entity.get("public_status", "unknown")) == "public":
                    speaker_name = str(seg.get("speaker", ""))
                    try:
                        source_path = media_path_fn(str(seg.get("vid", "")))
                        frame_asset = entity_assets_module.speaker_frame_asset(entity, speaker_name, source_path,
                            float(word.get("start", 0)), cache_root / "speaker_frames", ffmpeg=ffmpeg)
                        if frame_asset:
                            asset = frame_asset; image_path = asset.get("path")
                    except Exception: pass
                if not image_path:
                    # Explicitly private people are nameplate-only; unresolved names remain available in the local missing-asset report.
                    is_private_person = (str(entity.get("type", "")).lower() == "person"
                                         and str(entity.get("public_status", "unknown")).lower() == "private")
                    if not is_private_person:
                        entity_assets_module.record_missing(entity, root, run_name=run_name)
                else:
                    entity_assets_module.record_found(entity, root, run_name=run_name, source=str(asset.get("source", "image")))
                token_hash = __import__("hashlib").sha256((name+"|"+str(image_path or "nameplate")+"|"+str(style)).encode()).hexdigest()[:16]
                png = cache_root / f"pullup_{token_hash}.png"
                if not png.is_file():
                    fx_library_module.render_pullup_card(png, label=str(entity.get("label") or name), role=str(entity.get("role", "")),
                        image_path=image_path, width=640 if kind == "short" else 540,
                        height=360 if kind == "short" else 340, style=style)
                events.append({"png": str(png), "start": start, "end": start+duration,
                    "label": name, "credit": asset.get("credit") if asset.get("source") in {"Wikimedia Commons", "public_video_frame", "source_video_frame"} else "",
                    "hook_guard_seconds": float(config.get("edit_hook_protect_seconds_short", 1.5) if kind == "short" else config.get("edit_hook_protect_seconds_long", 2.5))})
        if config.get("animated_cards_enabled", True):
            cards = beat.get("cards", []) if isinstance(beat.get("cards"), list) else []
            for card in cards[:2]:
                typ, text = str(card.get("type", "")), str(card.get("text", ""))
                if not text: continue
                normalized_card = " ".join(text.lower().split())
                if typ == "lower_third" and any(key and key in normalized_card for key in speaker_keys): continue
                if typ == "lower_third" and not config.get("lower_thirds_enabled", True): continue
                if typ != "lower_third" and not config.get("animated_cards_enabled", True): continue
                try:
                    wi = int(beat.get("start_word", seg.get("word_start_index", 0)))
                    wrow = words.get(wi)
                    local = max(0.0, float(wrow.get("start", seg.get("source_start", 0)))-float(seg.get("source_start", 0))) if wrow else 0.0
                except (TypeError, ValueError): local = 0.0
                start = out_start + local
                png = cache_root / f"card_{__import__('hashlib').sha256((typ+'|'+text+'|'+str(style)).encode()).hexdigest()[:16]}.png"
                if not png.is_file():
                    if typ == "lower_third": fx_library_module.render_lower_third(png, label=text, width=1000 if kind == "long" else 760, height=200 if kind == "long" else 190, style=style)
                    elif typ == "quote": fx_library_module.render_quote_card(png, text=text, source=str(seg.get("source_title", "")), width=1100 if kind == "long" else 820, height=280 if kind == "long" else 230, style=style)
                    elif typ == "timeline": fx_library_module.render_timeline_card(png, text=text, width=1200 if kind == "long" else 900, height=260 if kind == "long" else 210, style=style)
                    else: fx_library_module.render_chapter_tag(png, text=text, width=900 if kind == "long" else 760, height=150 if kind == "long" else 130, style=style)
                events.append({"png": str(png), "start": start, "end": start+2.6, "label": f"{typ}: {text}",
                    "hook_guard_seconds": float(config.get("edit_hook_protect_seconds_short", 1.5) if kind == "short" else config.get("edit_hook_protect_seconds_long", 2.5))})
    story_events, story_credits = story_asset_events(directive, context, part_items, part_durations,
        join_specs, root=root, kind=kind, config=config, style=style, fx_library_module=fx_library_module)
    events.extend(story_events)
    credits.extend(story_credits)
    if config.get('ENABLE_TACTILE_COMPOSITOR', False):
        from tactile_compositor import events as tactile_events
        extra, extra_credits = tactile_events(directive, context, part_items, part_durations, join_specs,
            root=root, kind=kind, config={**config, 'channel_profile': config.get('editorial_channel','klippingsa')})
        events.extend(extra)
        credits.extend(extra_credits)
    # Hard cap and deterministic order. Overlay renderer independently enforces max two at once.
    events.sort(key=lambda e: (float(e["start"]), str(e.get("label", ""))))
    return events[:max(1, max_entities + 8)], list(dict.fromkeys(credits))


def _speaker_frame_crop(source: str | Path, at: float, output: str | Path) -> str | None:
    """Third-level fallback: crop a detected speaker face only when caller already matched the speaker name."""
    try:
        import cv2
        import editorial_vision
        if not editorial_vision.available(): return None
        cap = cv2.VideoCapture(str(source))
        try:
            cap.set(cv2.CAP_PROP_POS_MSEC, max(0, float(at))*1000)
            ok, frame = cap.read()
        finally:
            cap.release()
        if not ok or frame is None: return None
        cascade = editorial_vision._face_cascade()
        faces = editorial_vision._faces(frame, cascade)
        if not faces: return None
        x,y,w,h = max(faces, key=lambda b: b[2]*b[3])
        H,W = frame.shape[:2]
        pad_x, pad_y = int(w*0.7), int(h*0.9)
        x0,x1 = max(0,x-pad_x), min(W,x+w+pad_x)
        y0,y1 = max(0,y-pad_y), min(H,y+h+pad_y)
        if x1<=x0 or y1<=y0: return None
        from PIL import Image
        out = Path(output); out.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(cv2.cvtColor(frame[y0:y1,x0:x1], cv2.COLOR_BGR2RGB)).save(out, "PNG")
        return str(out)
    except Exception:
        return None


# Editorial quality upgrade: pure helpers; caller must opt in explicitly.
def source_interval_ledger():
    from documentary_quality import VisualLedger
    return VisualLedger()


def reviewed_source_mask(profile, width, height):
    from documentary_quality import source_filter
    return source_filter(profile, width, height)
