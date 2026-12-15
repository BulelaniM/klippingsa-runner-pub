"""Pure helpers for conservative, time-varying Shorts crop positioning.

The crop fractions are normalized 0..1 positions across the legal crop travel. The
motion expression is intended for FFmpeg crop x/y expressions and uses escaped
commas so it can safely live inside a filtergraph argument.
"""
from __future__ import annotations

import math
from typing import Iterable, Mapping, Any


def _finite(value: Any, fallback: float) -> float:
    try:
        v = float(value)
        return v if math.isfinite(v) else fallback
    except (TypeError, ValueError):
        return fallback


def crop_fraction(center_fraction: float, visible_fraction: float, target_position: float = 0.5) -> float:
    """Map a normalized subject center to the legal crop offset (0..1)."""
    c = min(1.0, max(0.0, _finite(center_fraction, 0.5)))
    visible = min(1.0, max(0.0, _finite(visible_fraction, 1.0)))
    target = min(1.0, max(0.0, _finite(target_position, 0.5)))
    travel = 1.0 - visible
    if travel < 1e-4:
        return 0.5
    return min(1.0, max(0.0, (c - visible * target) / travel))


def normalize_keyframes(keyframes: Iterable[Mapping[str, Any]], duration: float, axis: str) -> list[tuple[float, float]]:
    """Validate, sort, clamp and extend keyframes to the full clip duration."""
    duration = max(0.0, _finite(duration, 0.0))
    if axis not in {"x", "y"} or duration <= 0:
        return [(0.0, 0.5)]
    points: list[tuple[float, float]] = []
    for item in keyframes or []:
        if not isinstance(item, Mapping):
            continue
        if "t" not in item or axis not in item:
            continue
        t = min(duration, max(0.0, _finite(item.get("t"), 0.0)))
        val = min(1.0, max(0.0, _finite(item.get(axis), 0.5)))
        points.append((t, val))
    if not points:
        return [(0.0, 0.5), (duration, 0.5)]
    points.sort(key=lambda p: p[0])
    dedup: list[tuple[float, float]] = []
    for p in points:
        if dedup and abs(p[0] - dedup[-1][0]) < 1e-4:
            dedup[-1] = p
        else:
            dedup.append(p)
    if dedup[0][0] > 0:
        dedup.insert(0, (0.0, dedup[0][1]))
    else:
        dedup[0] = (0.0, dedup[0][1])
    if dedup[-1][0] < duration:
        dedup.append((duration, dedup[-1][1]))
    else:
        dedup[-1] = (duration, dedup[-1][1])
    if len(dedup) == 1:
        dedup.append((duration, dedup[0][1]))
    return dedup


def stabilize_keyframes(keyframes: Iterable[Mapping[str, Any]], duration: float, *,
                        max_velocity_per_second: float = 0.18,
                        smoothing_strength: float = 0.35,
                        min_time_gap: float = 0.08) -> list[dict[str, Any]]:
    """Dampen crop-track jitter and cap frame movement without inventing face detections.

    Input positions are normalized crop-travel fractions. This is a render-planning helper,
    not a face detector: only supplied observations are used. Endpoints are held when the
    track is missing; invalid and near-duplicate timestamps are normalized deterministically.
    """
    duration = max(0.05, _finite(duration, 0.05))
    max_velocity = max(0.01, min(1.0, _finite(max_velocity_per_second, 0.18)))
    strength = min(0.9, max(0.0, _finite(smoothing_strength, 0.35)))
    min_gap = max(0.0, min(1.0, _finite(min_time_gap, 0.08)))
    parsed: list[dict[str, Any]] = []
    for item in keyframes or []:
        if not isinstance(item, Mapping) or "t" not in item:
            continue
        t = min(duration, max(0.0, _finite(item.get("t"), 0.0)))
        row: dict[str, Any] = {"t": t}
        for axis in ("x", "y"):
            row[axis] = min(1.0, max(0.0, _finite(item.get(axis), 0.5)))
        if isinstance(item.get("face_center"), (tuple, list)) and len(item["face_center"]) == 2:
            row["face_center"] = [min(1.0, max(0.0, _finite(v, 0.5))) for v in item["face_center"]]
        parsed.append(row)
    parsed.sort(key=lambda row: row["t"])
    if not parsed:
        return [{"t": 0.0, "x": 0.5, "y": 0.5}, {"t": duration, "x": 0.5, "y": 0.5}]
    dedup: list[dict[str, Any]] = []
    for row in parsed:
        if dedup and row["t"] - dedup[-1]["t"] < min_gap:
            # Blend near-simultaneous detector samples; retain the earlier time anchor.
            for axis in ("x", "y"):
                dedup[-1][axis] = (dedup[-1][axis] + row[axis]) / 2.0
            if row.get("face_center"):
                dedup[-1]["face_center"] = row["face_center"]
        else:
            dedup.append(row)
    if dedup[0]["t"] > 0.0:
        dedup.insert(0, {"t": 0.0, "x": dedup[0]["x"], "y": dedup[0]["y"]})
    if dedup[-1]["t"] < duration:
        dedup.append({"t": duration, "x": dedup[-1]["x"], "y": dedup[-1]["y"]})
    if len(dedup) == 1:
        dedup.append({"t": duration, "x": dedup[0]["x"], "y": dedup[0]["y"]})

    output = [dict(row) for row in dedup]
    for axis in ("x", "y"):
        original = [float(row[axis]) for row in dedup]
        smoothed = original[:]
        for i in range(1, len(original) - 1):
            local = (original[i - 1] + 2.0 * original[i] + original[i + 1]) / 4.0
            smoothed[i] = original[i] * (1.0 - strength) + local * strength
        # Limit pan velocity between samples. Any tracking jump is eased across time rather
        # than being emitted as a sudden crop relocation.
        velocity_limited = [smoothed[0]]
        for i in range(1, len(smoothed)):
            dt = max(0.001, float(dedup[i]["t"]) - float(dedup[i - 1]["t"]))
            limit = max_velocity * dt
            previous, desired = velocity_limited[-1], smoothed[i]
            velocity_limited.append(min(previous + limit, max(previous - limit, desired)))
        for i, value in enumerate(velocity_limited):
            output[i][axis] = round(min(1.0, max(0.0, value)), 5)
    return output


def motion_expression(keyframes: Iterable[Mapping[str, Any]], axis: str, duration: float, *,
                      interpolation: str = "linear") -> str:
    """Build a bounded FFmpeg crop expression using linear or eased interpolation."""
    points = normalize_keyframes(keyframes, duration, axis)
    easing = str(interpolation or "linear").lower().strip()
    if easing not in {"linear", "smoothstep"}:
        easing = "linear"
    if len(points) < 2 or points[-1][0] <= 0:
        return f"{points[0][1]:.5f}"
    expr = f"{points[-1][1]:.5f}"
    # Nested ifs select the segment for t; escaped commas are required in filter args.
    for i in range(len(points) - 2, -1, -1):
        t0, v0 = points[i]
        t1, v1 = points[i + 1]
        dt = max(1e-4, t1 - t0)
        if easing == "linear":
            # Keep byte-for-byte expression shape of the established path when the new
            # continuity feature is off, so legacy renders remain reproducible.
            segment = f"({v0:.5f}+({v1-v0:.5f})*(t-{t0:.4f})/{dt:.4f})"
        else:
            u = f"((t-{t0:.4f})/{dt:.4f})"
            progress = f"(({u})*({u})*(3-2*({u})))"
            segment = f"({v0:.5f}+({v1-v0:.5f})*{progress})"
        expr = f"if(lt(t\\,{t1:.4f})\\,{segment}\\,{expr})"
    return expr


def use_dynamic_track(keyframes: Iterable[Mapping[str, Any]], axis: str = "x", minimum_motion: float = 0.025) -> bool:
    """Only use live pan if reliable keyframes demonstrate meaningful movement."""
    values = [_finite(p.get(axis), 0.5) for p in (keyframes or []) if isinstance(p, Mapping) and axis in p]
    return len(values) >= 3 and (max(values) - min(values)) >= max(0.0, float(minimum_motion))
