"""Optional visual intelligence for SA Video Bot Editorial Pro.

Provides scene-cut estimates, perceptual duplicate-shot checks, face-framing
signals, embedded-subtitle detection, and annotated contact sheets. OpenCV and
NumPy are optional: the host bot can continue to run when they are unavailable.
All detections are heuristics and are reported as review signals, not ground truth.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

try:
    import cv2  # type: ignore
    import numpy as np  # type: ignore
except Exception:  # pragma: no cover - exercised on systems without OpenCV
    cv2 = None
    np = None

SAMPLE_WIDTH = 320
SAMPLE_HEIGHT = 180


def available() -> bool:
    return cv2 is not None and np is not None


def _dhash(gray: Any) -> int:
    small = cv2.resize(gray, (9, 8), interpolation=cv2.INTER_AREA)
    return sum((int(small[y, x]) > int(small[y, x + 1])) << (y * 8 + x)
                for y in range(8) for x in range(8))


def _hamming(a: int, b: int) -> int:
    return (int(a) ^ int(b)).bit_count()


def _histogram(frame: Any) -> Any:
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, [24, 16], [0, 180, 0, 256])
    cv2.normalize(hist, hist, alpha=1.0, norm_type=cv2.NORM_L1)
    return hist


def _face_cascade():
    if not available():
        return None
    try:
        path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
        cascade = cv2.CascadeClassifier(str(path))
        return cascade if not cascade.empty() else None
    except Exception:
        return None


def _faces(frame: Any, cascade: Any):
    if cascade is None:
        return []
    h, w = frame.shape[:2]
    scale = min(1.0, 640.0 / max(w, h))
    resized = cv2.resize(frame, (max(1, int(w * scale)), max(1, int(h * scale)))) if scale < 1 else frame
    gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)
    gray = cv2.equalizeHist(gray)
    rects = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5,
                                     minSize=(24, 24), flags=cv2.CASCADE_SCALE_IMAGE)
    if scale != 1:
        return [(int(x / scale), int(y / scale), int(fw / scale), int(fh / scale))
                for x, y, fw, fh in rects]
    return [(int(x), int(y), int(fw), int(fh)) for x, y, fw, fh in rects]


def _subtitle_signal(frame: Any, kind: str = "long") -> dict[str, Any]:
    """Detect text-like bright connected components near the lower part of a frame.

    This is intentionally conservative and cannot distinguish burned-in subtitles
    from logos, lower-thirds or bright scene details with certainty.
    """
    h0, w0 = frame.shape[:2]
    # Text-pattern detection is cheap and reliable enough at 640 px wide; avoid 1080p connected-component cost.
    if w0 > 640:
        frame = cv2.resize(frame, (640, max(1, int(h0 * 640 / w0))), interpolation=cv2.INTER_AREA)
    h, w = frame.shape[:2]
    start_ratio = 0.53 if kind == "short" else 0.62
    roi = frame[int(h * start_ratio):, :]
    if roi.size == 0:
        return {"detected": False, "line_count": 0, "confidence": 0.0, "bands": []}
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    # White text with black outline remains visible to the bright-pixel mask.
    mask = cv2.inRange(gray, 188, 255)
    # Remove broad bright panels and isolate glyph-sized connected components.
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    n, _, stats, centers = cv2.connectedComponentsWithStats(mask, connectivity=8)
    points = []
    for i in range(1, n):
        x, y, cw, ch, area = [int(v) for v in stats[i]]
        if 2 <= cw <= max(60, int(w * 0.12)) and 4 <= ch <= max(36, int(h * 0.035)) and 8 <= area <= max(2200, int(w * h * 0.003)):
            points.append((x, y, cw, ch, area))
    if len(points) < 5:
        return {"detected": False, "line_count": 0, "confidence": 0.0, "bands": []}
    points.sort(key=lambda p: p[1] + p[3] / 2)
    bands = []
    for x, y, cw, ch, area in points:
        cy = y + ch / 2
        target = next((b for b in bands if abs(b["cy"] - cy) <= max(9, h * 0.012)), None)
        if target is None:
            bands.append({"cy": cy, "xs": [x], "rights": [x + cw], "count": 1, "area": area})
        else:
            target["cy"] = (target["cy"] * target["count"] + cy) / (target["count"] + 1)
            target["xs"].append(x); target["rights"].append(x + cw)
            target["count"] += 1; target["area"] += area
    valid = []
    for b in bands:
        span = max(b["rights"]) - min(b["xs"])
        if b["count"] >= 4 and span >= w * 0.12 and b["area"] >= max(80, w * 0.0007):
            valid.append({"y_normalized": round((b["cy"] + int(h * start_ratio)) / h, 3),
                          "x_left_normalized": round(min(b["xs"]) / w, 3),
                          "x_right_normalized": round(max(b["rights"]) / w, 3),
                          "component_count": b["count"], "width_fraction": round(span / w, 3)})
    valid.sort(key=lambda b: b["y_normalized"])
    if not valid:
        return {"detected": False, "line_count": 0, "confidence": 0.0, "bands": []}
    confidence = min(0.98, 0.42 + 0.08 * min(len(points), 7) + 0.12 * (len(valid) - 1)
                    + 0.18 * min(1.0, max(b["width_fraction"] for b in valid) / 0.5))
    return {"detected": True, "line_count": len(valid), "confidence": round(confidence, 2), "bands": valid}



def _large_saturated_text_bands(frame: Any) -> list[dict[str, Any]]:
    """Find broad rows of large, saturated text-like components.

    This is a narrow companion to _subtitle_signal, not OCR. It is intended to catch
    oversized colored text cards that the small-glyph subtitle detector filters out.
    A band is retained only when several components form a nearly frame-wide row and
    multiple components are tall relative to the frame. Bright fabric, reflections,
    and ordinary caption glyphs alone should not satisfy those constraints.
    """
    if not available() or frame is None or frame.size == 0:
        return []
    h0, w0 = frame.shape[:2]
    if w0 > 640:
        frame = cv2.resize(frame, (640, max(1, int(h0 * 640 / w0))), interpolation=cv2.INTER_AREA)
    h, w = frame.shape[:2]
    if h < 60 or w < 160:
        return []
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    # Text in the observed disclaimer card is strongly saturated pink. Keep the hue
    # unrestricted so similarly sized blue, red, green, or yellow text cards are covered.
    mask = cv2.inRange(hsv, np.array([0, 110, 70], dtype=np.uint8),
                       np.array([179, 255, 255], dtype=np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN,
                            cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)))
    n, _, stats, centers = cv2.connectedComponentsWithStats(mask, connectivity=8)
    components = []
    for i in range(1, n):
        x, y, cw, ch, area = [int(v) for v in stats[i]]
        cx, cy = [float(v) for v in centers[i]]
        # Remove small caption glyphs and large solid panels/background regions.
        if area < 70 or cw < 8 or ch < 10 or cw > int(w * 0.32) or ch > int(h * 0.18):
            continue
        components.append({"x": x, "y": y, "w": cw, "h": ch, "area": area, "cx": cx, "cy": cy})
    components.sort(key=lambda p: p["cy"])
    groups: list[dict[str, Any]] = []
    tolerance = max(12.0, h * 0.022)
    for component in components:
        group = next((g for g in groups if abs(g["cy"] - component["cy"]) <= tolerance), None)
        if group is None:
            groups.append({"cy": component["cy"], "components": [component]})
        else:
            group["components"].append(component)
            group["cy"] = sum(x["cy"] for x in group["components"]) / len(group["components"])
    bands = []
    for group in groups:
        rows = group["components"]
        left = min(x["x"] for x in rows)
        right = max(x["x"] + x["w"] for x in rows)
        top = min(x["y"] for x in rows)
        bottom = max(x["y"] + x["h"] for x in rows)
        span_fraction = (right - left) / max(1, w)
        tall_count = sum(1 for x in rows if x["h"] >= h * 0.035)
        if (len(rows) >= 4 and span_fraction >= 0.68
                and tall_count >= max(2, math.ceil(len(rows) * 0.25))):
            bands.append({
                "y_normalized": round(group["cy"] / h, 3),
                "y_top_normalized": round(top / h, 3),
                "y_bottom_normalized": round(bottom / h, 3),
                "x_left_normalized": round(left / w, 3),
                "x_right_normalized": round(right / w, 3),
                "component_count": len(rows),
                "tall_component_count": tall_count,
                "width_fraction": round(span_fraction, 3),
            })
    return bands[:200]


def _caption_background_text_overlaps(subtitle_signal: dict[str, Any], text_bands: list[dict[str, Any]]) -> bool:
    """Return true only when a caption-like bright band spatially overlaps a broad colored text row.

    The output is still heuristic (not OCR or source-layer comparison), but it avoids
    equating any two bright rows in a frame with a caption/background collision.
    """
    subtitle_bands = subtitle_signal.get("bands") or []
    for caption in subtitle_bands:
        cy = float(caption.get("y_normalized", -10))
        # _subtitle_signal also sees bright objects inside the frame. For a collision candidate,
        # restrict the foreground-like band to the lower caption-safe zone; text-like rows higher
        # up may themselves be parts of a disclaimer card rather than generated captions.
        if cy < 0.70:
            continue
        cx0 = float(caption.get("x_left_normalized", 0))
        cx1 = float(caption.get("x_right_normalized", 1))
        caption_width = max(0.001, cx1 - cx0)
        for background in text_bands or []:
            y0 = float(background.get("y_top_normalized", background.get("y_normalized", -10))) - 0.012
            y1 = float(background.get("y_bottom_normalized", background.get("y_normalized", -10))) + 0.012
            bx0 = float(background.get("x_left_normalized", 0))
            bx1 = float(background.get("x_right_normalized", 1))
            x_overlap = max(0.0, min(cx1, bx1) - max(cx0, bx0))
            if y0 <= cy <= y1 and (x_overlap / caption_width) >= 0.60:
                return True
    return False


def _ui_structure_signal(frame: Any) -> dict[str, Any]:
    """Heuristic for text-dense interface/screens; captions alone are not sufficient."""
    if not available() or frame is None or frame.size == 0:
        return {"ui_like": False, "confidence": 0.0, "text_components": 0, "text_bands": 0, "edge_density": 0.0}
    small = cv2.resize(frame, (320, 180), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    binary = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                   cv2.THRESH_BINARY_INV, 21, 8)
    binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN,
                              cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2)))
    count, _, stats, _ = cv2.connectedComponentsWithStats(binary, connectivity=8)
    points = []
    for i in range(1, count):
        x, y, w, h, area = [int(z) for z in stats[i]]
        # Small glyph-like pieces; ignore huge panel boundaries and background blocks.
        if 2 <= w <= 35 and 3 <= h <= 15 and 5 <= area <= 250:
            points.append((x, y + h / 2, w))
    bands = []
    for x, cy, w in sorted(points, key=lambda z: z[1]):
        band = next((b for b in bands if abs(b["cy"] - cy) <= 5), None)
        if band is None:
            bands.append({"cy": cy, "xs": [x], "rights": [x + w], "count": 1})
        else:
            band["cy"] = (band["cy"] * band["count"] + cy) / (band["count"] + 1)
            band["xs"].append(x); band["rights"].append(x + w); band["count"] += 1
    valid_bands = [b for b in bands if b["count"] >= 4 and max(b["rights"]) - min(b["xs"]) >= 28]
    edges = cv2.Canny(gray, 80, 160)
    edge_density = float(np.count_nonzero(edges)) / max(1, edges.size)
    components = len(points)
    text_bands = len(valid_bands)
    ui_like = components >= 28 and text_bands >= 4 and edge_density >= 0.045
    score = min(0.98, 0.25 + 0.28 * min(1.0, components / 70.0)
                + 0.32 * min(1.0, text_bands / 6.0) + 0.13 * min(1.0, edge_density / 0.15))
    return {"ui_like": bool(ui_like), "confidence": round(score if ui_like else score * 0.45, 3),
            "text_components": components, "text_bands": text_bands, "edge_density": round(edge_density, 4)}


def assess_interval_visuals(path: str | Path, start: float, end: float, kind: str = "long",
                            samples: int = 5) -> dict[str, Any]:
    """Inspect source interval for strong text-dense UI signatures; conservative on purpose."""
    result = {"available": available(), "ui_dominant": False, "confidence": 0.0,
              "samples_checked": 0, "ui_like_samples": [], "face_samples": 0,
              "note": "heuristic only; no OCR or semantic screen classifier is used"}
    if not available():
        result["note"] = "OpenCV/NumPy unavailable; source UI check skipped"
        return result
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        result["note"] = "source video could not be opened"
        cap.release(); return result
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
    total = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    duration = total / fps if fps > 0 else float(end)
    a, b = max(0.0, float(start)), min(float(end), duration or float(end))
    if b <= a:
        cap.release(); result["note"] = "invalid interval"; return result
    times = [a + (b-a) * (i + 0.5) / max(1, int(samples)) for i in range(max(1, int(samples)))]
    cascade = _face_cascade()
    ui_rows = []
    try:
        for t in times:
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
            ok, frame = cap.read()
            if not ok:
                continue
            result["samples_checked"] += 1
            signal = _ui_structure_signal(frame)
            faces = _faces(frame, cascade)
            if faces:
                result["face_samples"] += 1
            if signal["ui_like"]:
                ui_rows.append({"seconds": round(t, 2), **signal, "face_detected": bool(faces)})
    finally:
        cap.release()
    result["ui_like_samples"] = ui_rows
    n = max(1, result["samples_checked"])
    ui_ratio = len(ui_rows) / n
    face_ratio = result["face_samples"] / n
    result["ui_like_ratio"] = round(ui_ratio, 3)
    result["face_ratio"] = round(face_ratio, 3)
    # High threshold and multi-frame agreement reduce accidental deletion of genuine video.
    result["ui_dominant"] = result["samples_checked"] >= 4 and ui_ratio >= 0.8 and face_ratio <= 0.25
    if result["ui_dominant"]:
        result["confidence"] = round(min(0.98, 0.58 + 0.25 * ui_ratio + 0.15 * (1-face_ratio)), 3)
    result["note"] = "screen/UI heuristic; do not infer relevance, speaker identity, or truth from this score"
    return result

def _merge_times(times: list[float], gap: float = 1.5) -> list[float]:
    out = []
    for t in sorted(times):
        if not out or t - out[-1] >= gap:
            out.append(round(float(t), 2))
    return out


def detect_existing_subtitles(path: str | Path, start: float = 0.0, end: float | None = None,
                              samples: int = 5, kind: str = "long") -> dict[str, Any]:
    """Check a handful of frames in an individual source interval for subtitle-like text."""
    result = {"available": available(), "samples_checked": 0, "detected_samples": 0,
              "presence_pct": 0.0, "likely_existing_subtitles": False, "timestamps": [], "note": ""}
    if not available():
        result["note"] = "OpenCV/NumPy not installed; embedded-subtitle check skipped"
        return result
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        result["note"] = "Could not open source for subtitle inspection"
        cap.release()
        return result
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
    frames = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    duration = frames / fps if fps > 0 else 0.0
    a = max(0.0, float(start))
    b = min(float(end) if end is not None else duration, duration if duration > 0 else float(end or a + 1))
    if b <= a:
        b = a + 0.1
    times = [a + (b - a) * (i + 0.5) / max(1, int(samples)) for i in range(max(1, int(samples)))]
    found = []
    try:
        for t in times:
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
            ok, frame = cap.read()
            if not ok:
                continue
            result["samples_checked"] += 1
            signal = _subtitle_signal(frame, kind)
            if signal["detected"] and signal["confidence"] >= 0.56:
                found.append(round(t, 2))
    finally:
        cap.release()
    result["detected_samples"] = len(found)
    result["presence_pct"] = round(100 * len(found) / max(1, result["samples_checked"]), 1)
    result["timestamps"] = found
    # Conservative threshold: require repeat detection across multiple sampled frames.
    result["likely_existing_subtitles"] = result["samples_checked"] >= 3 and len(found) >= max(2, math.ceil(result["samples_checked"] * 0.5))
    result["note"] = "Heuristic detection; logos/lower-thirds can cause false positives"
    return result


def face_focus_for_interval(path: str | Path, start: float, end: float,
                            target_width: int, target_height: int, samples: int = 5) -> dict[str, Any]:
    """Return crop-window offsets that gently bias punch-in zooms toward detected faces."""
    result = {"available": available(), "detected": False, "face_samples": 0,
              "crop_x_fraction": 0.5, "crop_y_fraction": 0.5, "note": "center crop fallback"}
    if not available():
        result["note"] = "OpenCV/NumPy unavailable; centered punch-in used"
        return result
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        result["note"] = "Source could not be opened; centered punch-in used"
        cap.release(); return result
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
    total = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    duration = total / fps if fps > 0 else float(end)
    a, b = max(0.0, float(start)), min(max(float(end), float(start) + 0.1), duration or float(end))
    times = [a + (b - a) * (i + 0.5) / max(1, samples) for i in range(max(1, samples))]
    cascade = _face_cascade()
    centers = []
    try:
        for t in times:
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
            ok, frame = cap.read()
            if not ok:
                continue
            h, w = frame.shape[:2]
            faces = _faces(frame, cascade)
            if faces:
                x, y, fw, fh = max(faces, key=lambda r: r[2] * r[3])
                cx = min(1.0, max(0.0, (x + fw / 2) / max(1, w)))
                cy = min(1.0, max(0.0, (y + fh / 2) / max(1, h)))
                centers.append((cx, cy))
    finally:
        cap.release()
    if not centers:
        result["note"] = "No face confidently detected; centered punch-in used"
        return result
    cx = sum(p[0] for p in centers) / len(centers)
    cy = sum(p[1] for p in centers) / len(centers)
    # A 1.12x zoom shows 1/1.12 of the original image. Convert the desired
    # crop window's left/top positions into the crop filter's 0..1 x/y range.
    visible = 1.0 / 1.12
    margin = (1.0 - visible) / 2.0
    fx = min(1.0, max(0.0, (cx - visible / 2.0) / (1.0 - visible)))
    fy = min(1.0, max(0.0, (cy - visible / 2.0) / (1.0 - visible)))
    result.update({"detected": True, "face_samples": len(centers), "face_center": [round(cx, 3), round(cy, 3)],
                   "crop_x_fraction": round(fx, 3), "crop_y_fraction": round(fy, 3),
                   "note": "Punch-in crop biased toward recurring detected face position"})
    return result




def face_crop_track_for_interval(
    path: str | Path, start: float, end: float,
    target_width: int, target_height: int, samples: int = 9,
    min_detection_ratio: float = 0.55,
) -> dict[str, Any]:
    """Return conservative face-follow crop keyframes for an interval.

    Keyframe ``t`` values are relative to ``start`` so they align with a clip
    rendered from an input-seeked source. Fractions describe legal crop travel
    (0=left/top, 1=right/bottom), not source pixels. Low-confidence intervals
    return detected=False so the caller can use a stable crop instead.
    """
    result = {"available": available(), "detected": False, "face_samples": 0,
              "sample_count": 0, "detection_ratio": 0.0, "keyframes": [],
              "note": "centered crop fallback"}
    if not available():
        result["note"] = "OpenCV/NumPy unavailable; centered crop fallback"
        return result
    try:
        target_width, target_height = int(target_width), int(target_height)
        count = min(21, max(3, int(samples)))
        min_ratio = min(1.0, max(0.0, float(min_detection_ratio)))
        a, b = max(0.0, float(start)), max(float(start) + 0.1, float(end))
    except (TypeError, ValueError):
        result["note"] = "invalid tracking interval; centered crop fallback"
        return result
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        cap.release()
        result["note"] = "source could not be opened; centered crop fallback"
        return result
    cascade = _face_cascade()
    if cascade is None:
        cap.release()
        result["note"] = "face detector unavailable; centered crop fallback"
        return result
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
    frame_count = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    source_duration = frame_count / fps if fps > 0 else b
    if source_duration > 0:
        b = min(b, max(a + 0.05, source_duration - 0.03))
    if b <= a:
        cap.release()
        result["note"] = "interval outside source duration; centered crop fallback"
        return result
    times = [a + (b - a) * i / (count - 1) for i in range(count)]
    rows: list[dict[str, float]] = []
    previous_center: tuple[float, float] | None = None
    source_w = source_h = 0
    try:
        for t in times:
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
            ok, frame = cap.read()
            if not ok:
                continue
            h, w = frame.shape[:2]
            source_w, source_h = w, h
            faces = _faces(frame, cascade)
            if not faces:
                continue
            largest = max(faces, key=lambda r: r[2] * r[3])
            chosen = largest
            if previous_center is not None and len(faces) > 1:
                max_area = max(1, largest[2] * largest[3])
                plausible = [r for r in faces if r[2] * r[3] >= max_area * 0.28]
                if plausible:
                    chosen = min(plausible, key=lambda r: (
                        ((r[0] + r[2] / 2) / w - previous_center[0]) ** 2
                        + ((r[1] + r[3] / 2) / h - previous_center[1]) ** 2
                        + 0.10 * (1.0 - (r[2] * r[3]) / max_area)))
            x, y, fw, fh = chosen
            cx = min(1.0, max(0.0, (x + fw / 2) / max(1, w)))
            cy = min(1.0, max(0.0, (y + fh / 2) / max(1, h)))
            previous_center = (cx, cy)
            rows.append({"t": max(0.0, t - a), "cx": cx, "cy": cy})
    finally:
        cap.release()
    ratio = len(rows) / max(1, count)
    result.update({"sample_count": count, "face_samples": len(rows), "detection_ratio": round(ratio, 3)})
    if len(rows) < 3 or ratio < min_ratio:
        result["note"] = f"face detection confidence too low ({len(rows)}/{count}); static crop fallback"
        return result
    source_ar = source_w / max(1, source_h)
    target_ar = target_width / max(1, target_height)
    visible_x = min(1.0, target_ar / max(0.01, source_ar))
    visible_y = min(1.0, source_ar / max(0.01, target_ar))
    from short_reframe import crop_fraction
    keyframes = []
    for row in rows:
        keyframes.append({"t": round(row["t"], 4),
            "x": round(crop_fraction(row["cx"], visible_x, 0.5), 5),
            "y": round(crop_fraction(row["cy"], visible_y, 0.42), 5),
            "face_center": [round(row["cx"], 4), round(row["cy"], 4)]})
    # Smooth detector jitter and cap pan velocity so a single detection cannot jerk the frame.
    for axis in ("x", "y"):
        original = [float(k[axis]) for k in keyframes]
        smoothed = original[:]
        for i in range(1, len(original) - 1):
            smoothed[i] = 0.25 * original[i - 1] + 0.50 * original[i] + 0.25 * original[i + 1]
        for i in range(1, len(smoothed)):
            dt = max(0.05, keyframes[i]["t"] - keyframes[i - 1]["t"])
            max_step = 0.22 * dt
            smoothed[i] = min(smoothed[i - 1] + max_step, max(smoothed[i - 1] - max_step, smoothed[i]))
        for i, value in enumerate(smoothed):
            keyframes[i][axis] = round(min(1.0, max(0.0, value)), 5)
    result.update({"detected": True, "keyframes": keyframes,
                   "note": "repeated face detections; smoothed crop track available",
                   "source_dimensions": [source_w, source_h]})
    return result


def face_center_at(path: str | Path, timestamp: float = 0.0) -> dict[str, Any]:
    """Return the normalized center of the largest detected face at a given time."""
    result = {"available": available(), "detected": False, "center_x": 0.5, "center_y": 0.5, "width": None, "height": None}
    if not available():
        return result
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        cap.release(); return result
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
        total = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        duration = total / fps if fps > 0 else 0.0
        t = max(0.0, min(float(timestamp), max(0.0, duration - 0.05)))
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, frame = cap.read()
        if not ok:
            return result
        h, w = frame.shape[:2]
        rects = _faces(frame, _face_cascade())
        if not rects:
            return {**result, "width": w, "height": h}
        x, y, fw, fh = max(rects, key=lambda r: r[2] * r[3])
        result.update({"detected": True, "center_x": round((x + fw / 2) / max(1, w), 4),
                       "center_y": round((y + fh / 2) / max(1, h), 4), "width": w, "height": h,
                       "face_area_fraction": round((fw * fh) / max(1, w * h), 4)})
        return result
    finally:
        cap.release()

def _contact_sheets(path: Path, samples: list[dict[str, Any]], duration: float,
                    max_frames: int = 48) -> list[str]:
    if not samples:
        return []
    # Select evenly spaced timestamps rather than filling sheets with adjacent frames.
    count = min(max(1, int(max_frames)), len(samples))
    targets = [duration * (i + 0.5) / count for i in range(count)]
    chosen = []
    used = set()
    for t in targets:
        idx = min(range(len(samples)), key=lambda i: abs(samples[i]["t"] - t))
        if idx not in used:
            used.add(idx); chosen.append(samples[idx])
    cells_per_page, cols, rows = 12, 4, 3
    cell_w, image_h, label_h = 320, 180, 30
    output_paths = []
    for page_idx in range(math.ceil(len(chosen) / cells_per_page)):
        page_samples = chosen[page_idx * cells_per_page:(page_idx + 1) * cells_per_page]
        canvas = np.full((rows * (image_h + label_h), cols * cell_w, 3), 24, dtype=np.uint8)
        for j, sample in enumerate(page_samples):
            r, c = divmod(j, cols)
            x, y = c * cell_w, r * (image_h + label_h)
            im = cv2.resize(sample["frame"], (cell_w, image_h), interpolation=cv2.INTER_AREA)
            canvas[y:y + image_h, x:x + cell_w] = im
            label = f"{sample['t']:07.2f}s"
            cv2.rectangle(canvas, (x, y + image_h), (x + cell_w, y + image_h + label_h), (10, 10, 10), -1)
            cv2.putText(canvas, label, (x + 8, y + image_h + 21), cv2.FONT_HERSHEY_SIMPLEX,
                        0.55, (245, 245, 245), 1, cv2.LINE_AA)
        sheet_path = path.with_name(f"{path.stem}_contact_sheet_{page_idx + 1:02d}.jpg")
        if cv2.imwrite(str(sheet_path), canvas, [int(cv2.IMWRITE_JPEG_QUALITY), 88]):
            output_paths.append(str(sheet_path))
    return output_paths


def analyze_video(path: str | Path, kind: str = "long", sample_interval: float = 0.75,
                  make_contact_sheet: bool = True, max_contact_frames: int = 48,
                  ffmpeg_bin: str | None = None, scan_mode: str = "keyframes") -> dict[str, Any]:
    """Analyze the rendered output and create visual QA artifacts when OpenCV is available.

    FFmpeg extracts scaled sample frames first. This is substantially quicker on long
    videos than seeking/decoding them in Python one frame at a time.
    """
    p = Path(path)
    report: dict[str, Any] = {
        "available": available(), "analyzer": "ffmpeg_samples_opencv_histogram_dhash_haar_v3", "file": str(p),
        "scan_mode": str(scan_mode or "keyframes").lower(), "requested_sample_interval_seconds": float(sample_interval or 0.75),
        "scene_cut_count": None, "scene_cut_timestamps": [], "average_shot_seconds": None,
        "potential_duplicate_shots": [], "face_detection": {}, "embedded_subtitles": {},
        "ui_like_frame_samples": [], "ui_dominant_sections": [],
        "caption_collision_suspected_pct": None, "contact_sheets": [], "limitations": []
    }
    if not available():
        report["limitations"].append("Install opencv-python and numpy to enable visual analysis; FFmpeg technical QA remains available")
        return report
    if not p.exists():
        report["limitations"].append("Video file does not exist")
        return report
    cap = cv2.VideoCapture(str(p))
    if not cap.isOpened():
        report["limitations"].append("OpenCV could not read media metadata")
        cap.release(); return report
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
    frame_count = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    duration = frame_count / fps if fps > 0 else 0.0
    cap.release()
    interval = max(0.5, float(sample_interval or 0.75))
    binary = ffmpeg_bin or shutil.which("ffmpeg") or "ffmpeg"
    mode = str(scan_mode or "keyframes").lower()
    if mode not in {"keyframes", "full"}:
        mode = "keyframes"
    with tempfile.TemporaryDirectory(prefix="editorial_visual_samples_") as td:
        temp = Path(td)
        pattern = temp / "frame_%07d.jpg"
        if mode == "full":
            # Comprehensive scan samples at a regular interval and sees non-keyframe cuts too.
            vf = f"fps={1.0 / interval:.6f},scale=640:-2,showinfo"
            cmd = [binary, "-hide_banner", "-loglevel", "info", "-i", str(p), "-vf", vf,
                   "-fps_mode", "vfr", "-q:v", "4", "-frames:v", "5000", str(pattern)]
        else:
            # Fast scan decodes keyframes only. On well-encoded media these often align with edits,
            # but subtle cuts between keyframes can be missed; use scan_mode=full for deeper review.
            cmd = [binary, "-hide_banner", "-loglevel", "info", "-skip_frame", "nokey", "-i", str(p), "-vf",
                   "scale=640:-2,showinfo", "-fps_mode", "vfr", "-q:v", "4", "-frames:v", "5000", str(pattern)]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  timeout=max(180.0, (duration or 60.0) * (0.85 if mode == "full" else 0.5)))
        except Exception as exc:
            report["limitations"].append("FFmpeg sample extraction failed: " + str(exc)[:200])
            return report
        if proc.returncode != 0:
            report["limitations"].append("FFmpeg sample extraction failed: " + (proc.stderr or "unknown error")[-250:])
            return report
        paths = sorted(temp.glob("frame_*.jpg"))
        if not paths:
            report["limitations"].append("FFmpeg did not extract any keyframe samples")
            return report
        pts = [float(x) for x in re.findall(r"pts_time:\s*([0-9]+(?:\.[0-9]+)?)", proc.stderr or "")]
        if duration <= 0:
            duration = pts[-1] if pts else len(paths) * interval
        samples: list[dict[str, Any]] = []
        face_cascade = _face_cascade()
        last_face_t = -999.0
        face_checks = 0
        sampled_subtitle_times = []
        face_detections = []
        prev_hist = None
        raw_cuts = []
        for i, frame_path in enumerate(paths):
            frame = cv2.imread(str(frame_path))
            if frame is None:
                continue
            t = pts[i] if i < len(pts) else i * interval
            h, w = frame.shape[:2]
            # Keep a 320x180 comparison frame; use the 640-wide image for faces and text.
            small = cv2.resize(frame, (SAMPLE_WIDTH, SAMPLE_HEIGHT), interpolation=cv2.INTER_AREA)
            hist = _histogram(small)
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            average_luma = float(gray.mean())
            dh = _dhash(gray)
            signal = _subtitle_signal(frame, kind)
            if signal["detected"] and signal["confidence"] >= 0.56:
                sampled_subtitle_times.append(t)
            large_text_bands = _large_saturated_text_bands(frame)
            ui_signal = _ui_structure_signal(frame)
            sample = {"t": t, "frame": small, "hist": hist, "hash": dh,
                      "subtitle": signal, "large_text_bands": large_text_bands,
                      "ui_signal": ui_signal, "w": w, "h": h, "average_luma": average_luma}
            if prev_hist is not None:
                dist = float(cv2.compareHist(prev_hist, hist, cv2.HISTCMP_BHATTACHARYYA))
                if dist >= 0.43:
                    raw_cuts.append({"t": t, "histogram_distance": round(dist, 3)})
            prev_hist = hist
            if t - last_face_t >= 1.9:
                faces = _faces(frame, face_cascade)
                face_checks += 1
                last_face_t = t
                if faces:
                    sample["face_detected"] = True
                    x, y, fw, fh = max(faces, key=lambda r: r[2] * r[3])
                    fc = ((x + fw / 2) / max(1, w), (y + fh / 2) / max(1, h))
                    edge = fc[0] < 0.12 or fc[0] > 0.88 or fc[1] < 0.08 or fc[1] > 0.92
                    face_detections.append({"t": round(t, 2), "center": [round(fc[0], 3), round(fc[1], 3)],
                                            "box_normalized": [round(x / w, 3), round(y / h, 3),
                                                               round(fw / w, 3), round(fh / h, 3)],
                                            "near_edge": bool(edge)})
            samples.append(sample)
        if not samples:
            report["limitations"].append("No frames could be sampled")
            return report
        min_gap = 1.0
        cuts = []
        for candidate in raw_cuts:
            if not cuts or candidate["t"] - cuts[-1]["t"] >= min_gap:
                cuts.append(candidate)
            elif candidate["histogram_distance"] > cuts[-1]["histogram_distance"]:
                cuts[-1] = candidate
        report["scene_cut_count"] = len(cuts)
        report["scene_cut_timestamps"] = [{"seconds": x["t"], "histogram_distance": x["histogram_distance"]} for x in cuts[:500]]
        report["average_shot_seconds"] = round(duration / max(1, len(cuts) + 1), 2) if duration else None

        boundaries = [0.0] + [x["t"] for x in cuts] + ([duration] if duration else [samples[-1]["t"]])
        scene_samples = []
        for a, b in zip(boundaries[:-1], boundaries[1:]):
            if b - a < 1.1:
                continue
            target = (a + b) / 2
            sm = min(samples, key=lambda x: abs(x["t"] - target))
            scene_samples.append({"t": sm["t"], "hash": sm["hash"], "hist": sm["hist"], "duration": round(b - a, 2)})
        repeats = []
        for i, a in enumerate(scene_samples):
            for j in range(i + 3, len(scene_samples)):
                b = scene_samples[j]
                if b["t"] - a["t"] < 6.0:
                    continue
                hd = _hamming(a["hash"], b["hash"])
                hist_dist = float(cv2.compareHist(a["hist"], b["hist"], cv2.HISTCMP_BHATTACHARYYA))
                if hd <= 8 and hist_dist <= 0.16:
                    confidence = max(0.0, min(1.0, 0.65 * (1 - hd / 16) + 0.35 * (1 - hist_dist)))
                    repeats.append({"first_seconds": round(a["t"], 2), "second_seconds": round(b["t"], 2),
                                    "dhash_distance": hd, "histogram_distance": round(hist_dist, 3),
                                    "similarity_confidence": round(confidence, 2)})
                    if len(repeats) >= 50:
                        break
            if len(repeats) >= 50:
                break
        report["potential_duplicate_shots"] = repeats
        face_sample_estimate = max(1, face_checks)
        report["face_detection"] = {
            "method": "OpenCV Haar frontal-face cascade on FFmpeg keyframe samples; may miss profiles/occlusions and can produce false positives",
            "sampled_frames": face_sample_estimate, "frames_with_face": len(face_detections),
            "detection_rate_pct": round(100 * len(face_detections) / face_sample_estimate, 1),
            "near_edge_frames": sum(1 for x in face_detections if x["near_edge"]),
            "near_edge_pct_of_face_detections": round(100 * sum(1 for x in face_detections if x["near_edge"]) / max(1, len(face_detections)), 1),
            "samples": face_detections[:300]
        }
        subtitle_pct = round(100 * len(sampled_subtitle_times) / max(1, len(samples)), 1)
        black_samples = [s for s in samples if s.get("average_luma", 255) < 3.0]
        multi_band_samples = [s for s in samples if s["subtitle"].get("line_count", 0) >= 2]
        # A second bright row can be clothing, reflections, or scene texture. Only report
        # a blocking collision candidate when a caption-like band intersects a broad,
        # large-font saturated text row in both x and y.
        collision_samples = [s for s in samples if _caption_background_text_overlaps(
            s.get("subtitle") or {}, s.get("large_text_bands") or [])]
        report["black_frame_sampling"] = {
            "method": "sampled keyframe luminance only; not equivalent to full-frame blackdetect",
            "sampled_black_frames": len(black_samples),
            "sampled_black_pct": round(100 * len(black_samples) / max(1, len(samples)), 1),
            "timestamps": [round(s["t"], 2) for s in black_samples[:200]]
        }
        report["embedded_subtitles"] = {
            "method": "bright connected-component patterns in the lower frame; heuristic only",
            "collision_method": "large_saturated_background_text_overlap_v1",
            "collision_method_note": "candidate overlap between a bright caption-like band and a broad, large-font saturated text band; not OCR or source-layer ground truth",
            "sampled_frames": len(samples), "frames_with_subtitle_like_text": len(sampled_subtitle_times),
            "presence_pct": subtitle_pct,
            "likely_present": len(sampled_subtitle_times) >= max(2, math.ceil(len(samples) * 0.12)),
            "timestamps": [round(t, 2) for t in sampled_subtitle_times[:400]],
            "frames_with_multiple_text_bands": len(multi_band_samples),
            "multiple_text_bands_pct": round(100 * len(multi_band_samples) / max(1, len(samples)), 1),
            "multiple_text_band_timestamps": [round(s["t"], 2) for s in multi_band_samples[:200]],
            "frames_with_background_text_overlap_candidates": len(collision_samples),
            "background_text_overlap_candidate_pct": round(100 * len(collision_samples) / max(1, len(samples)), 1),
            "collision_timestamps": [round(s["t"], 2) for s in collision_samples[:200]]
        }
        ui_samples = []
        for sm in samples:
            sig = sm.get("ui_signal") or {}
            if sig.get("ui_like") and float(sig.get("confidence", 0)) >= 0.72:
                ui_samples.append({"seconds": round(float(sm["t"]), 2), "confidence": sig.get("confidence"),
                                   "text_components": sig.get("text_components"), "text_bands": sig.get("text_bands")})
        report["ui_like_frame_samples"] = ui_samples[:500]
        # Merge nearby UI-like samples into likely sustained screen sections. These are warnings, not ground truth.
        ui_sections = []
        merge_gap = max(2.0, interval * 2.2)
        for row in ui_samples:
            if not ui_sections or row["seconds"] - ui_sections[-1]["end"] > merge_gap:
                ui_sections.append({"start": row["seconds"], "end": row["seconds"], "samples": 1,
                                    "max_confidence": row.get("confidence", 0)})
            else:
                ui_sections[-1]["end"] = row["seconds"]
                ui_sections[-1]["samples"] += 1
                ui_sections[-1]["max_confidence"] = max(ui_sections[-1]["max_confidence"], row.get("confidence", 0))
        report["ui_dominant_sections"] = [dict(x, start=round(x["start"],2), end=round(x["end"],2),
                                                       duration=round(x["end"]-x["start"],2))
                                           for x in ui_sections if x["samples"] >= 3 and x["end"]-x["start"] >= 2.0][:100]
        if report["ui_dominant_sections"]:
            report["limitations"].append("UI-heavy segments are heuristic candidates; confirm against contact sheets and audio before treating them as irrelevant")
        report["caption_collision_suspected_pct"] = report["embedded_subtitles"]["background_text_overlap_candidate_pct"]
        if len(face_detections) == 0:
            report["limitations"].append("No confident frontal-face detections; this does not mean no people appear")
        if mode == "keyframes":
            report["limitations"].append("Fast keyframe scan may miss scene changes between encoded keyframes; set visual_scan_mode=full for comprehensive sampling")
        if repeats:
            report["limitations"].append("Potential duplicate-shot pairs require review; similar interview backgrounds can trigger matches")
        if make_contact_sheet:
            try:
                report["contact_sheets"] = _contact_sheets(p, samples, duration, max_contact_frames)
            except Exception as exc:
                report["limitations"].append("Contact sheet creation failed: " + str(exc)[:180])
    try:
        visual_path = p.with_name(p.stem + "_visual_qa.json")
        visual_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        report["visual_report_path"] = str(visual_path)
    except OSError as exc:
        report["limitations"].append("Could not write visual report: " + str(exc)[:150])
    return report

