"""Reviewed, source-bound visual filter graphs for KlippingSA story renders."""
from __future__ import annotations

import hashlib
import math
import re
import struct
from pathlib import Path
from typing import Any
from klippingsa_story_paths import Storage

def _num(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _pixel_int(value: Any) -> int | None:
    number = _num(value)
    if number is None or not number.is_integer():
        return None
    return int(number)


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _check_visual_evidence(evidence: Any, storage: Storage) -> str | None:
    if isinstance(evidence, str):
        return None if len(evidence.strip()) >= 12 else "visual_evidence review note is too short"
    if not isinstance(evidence, dict) or not evidence:
        return "reviewed framing plan has no visual_evidence record"
    if "path" in evidence:
        try:
            path = storage.input(evidence.get("path"), allow_code_refs=False)
        except (OSError, ValueError, PermissionError) as exc:
            return f"visual_evidence path is outside permitted channel data: {exc}"
        expected = str(evidence.get("sha256") or "").lower()
        if len(expected) != 64 or any(ch not in "0123456789abcdef" for ch in expected):
            return "visual_evidence asset SHA-256 is missing or malformed"
        if not path.is_file() or _sha(path) != expected:
            return "visual_evidence asset is missing or changed since review"
    if not (evidence.get("method") or evidence.get("note") or evidence.get("path")):
        return "visual_evidence must identify a review method, note, or hashed asset"
    return None


def _result(status: str, graph: str = "[0:v]null[vout]", *,
            inputs: list[dict[str, Any]] | None = None, geometry: dict[str, Any] | None = None,
            issues: list[str] | None = None, output_label: str = "vout") -> dict[str, Any]:
    return {"status": status, "filtergraph": graph, "output_label": output_label,
            "extra_inputs": inputs or [], "geometry": geometry or {}, "issues": issues or [],
            "keep_original_audio": True}


def _asset(project: dict[str, Any]) -> dict[str, Any] | None:
    visuals = project.get("visuals") if isinstance(project.get("visuals"), dict) else {}
    value = project.get("subject_inset") or visuals.get("main_inset")
    return value if isinstance(value, dict) else None


def _short_plan(project: dict[str, Any]) -> dict[str, Any] | None:
    visuals = project.get("visuals") if isinstance(project.get("visuals"), dict) else {}
    value = project.get("reviewed_source_framing") or visuals.get("short_visual_punches")
    return value if isinstance(value, dict) else None


def _windows(value: Any, *, name: str, duration: float | None) -> tuple[list[tuple[float, float]], list[str]]:
    issues: list[str] = []
    if not isinstance(value, list):
        return [], [f"{name} must be an array of [start,end] windows"]
    result = []
    for index, pair in enumerate(value):
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            issues.append(f"{name}[{index}] must contain exactly two timestamps")
            continue
        start, end = _num(pair[0]), _num(pair[1])
        if start is None or end is None or start < 0 or end <= start:
            issues.append(f"{name}[{index}] has invalid or non-finite timestamps")
            continue
        if duration is not None and end > duration + 0.02:
            issues.append(f"{name}[{index}] exceeds the rendered clip duration")
            continue
        result.append((start, end))
    result.sort()
    if any(result[i][0] < result[i - 1][1] for i in range(1, len(result))):
        issues.append(f"{name} windows overlap")
    return result, issues


def _or_expr(windows: list[tuple[float, float]]) -> str:
    if not windows:
        return "0"
    return "+".join(f"between(t,{start:.3f},{end:.3f})" for start, end in windows)


def _camera_plan_filter(plan: dict[str, Any], *, width: int, height: int, source_sha256: str,
                        source_start: float, source_end: float | None,
                        media_dimensions: tuple[int, int] | list[int] | None,
                        storage: Storage, input_label: str, output_label: str,
                        allow_source_aspect_change: bool = False) -> dict[str, Any]:
    """Validate reviewed short shot windows and build source-only video crops."""
    issues: list[str] = []
    if plan.get("enabled") is not True:
        return _result("PASS")
    if source_end is None or source_end <= source_start:
        return _result("HOLD", issues=["reviewed camera plan requires finite active source bounds"])
    for field in ("reviewed_source_start", "reviewed_source_end"):
        reviewed = _num(plan.get(field))
        actual = source_start if field.endswith("start") else source_end
        if reviewed is None or abs(reviewed - actual) > 0.001:
            issues.append(f"{field} does not match the active source clip bound")
    if str(plan.get("source_sha256") or "").lower() != str(source_sha256 or "").lower():
        issues.append("reviewed camera plan source SHA-256 does not match active source")
    if not str(plan.get("reviewer") or "").strip():
        issues.append("reviewed camera plan has no reviewer attribution")
    evidence_issue = _check_visual_evidence(plan.get("visual_evidence"), storage)
    if evidence_issue:
        issues.append(evidence_issue)
    declared_dims = plan.get("source_dimensions")
    if not isinstance(declared_dims, (list, tuple)) or len(declared_dims) != 2:
        issues.append("reviewed camera plan requires source_dimensions")
        dw = dh = None
    else:
        dw, dh = (_pixel_int(v) for v in declared_dims)
        if dw is None or dh is None or dw <= 0 or dh <= 0:
            issues.append("reviewed source dimensions must be positive integer pixels")
    if not isinstance(media_dimensions, (list, tuple)) or len(media_dimensions) != 2:
        issues.append("actual probed source dimensions are required for reviewed camera plan")
        actual_dims = None
    else:
        actual_dims = tuple(_pixel_int(v) for v in media_dimensions)
        if any(v is None or v <= 0 for v in actual_dims):
            issues.append("probed source dimensions are invalid")
        elif dw is not None and dh is not None and actual_dims != (dw, dh):
            issues.append("reviewed source_dimensions do not match probed source dimensions")
        if actual_dims and all(v is not None and v > 0 for v in actual_dims):
            if not allow_source_aspect_change and abs(actual_dims[0] / actual_dims[1] - width / height) > 0.002:
                issues.append("reviewed full-frame camera plan requires source/output aspect ratios to match")

    raw_shots = plan.get("shots")
    top_label = plan.get("top_label", "PHONE CALL")
    allowed_top_labels = {"PHONE CALL", "SOURCE RESPONSE", "SOURCE POSITION", "L-TIDO PODCAST • EP49"}
    if top_label is not None and top_label != "" and (
            not isinstance(top_label, str) or top_label not in allowed_top_labels):
        issues.append("reviewed camera plan top_label is not an approved generic label")
    duration = source_end - source_start
    if not isinstance(raw_shots, list) or not raw_shots:
        issues.append("reviewed camera plan requires nonempty shots")
        raw_shots = []
    elif len(raw_shots) > 24:
        issues.append("reviewed camera plan exceeds the 24-shot limit")
    parsed: list[dict[str, Any]] = []
    for index, shot in enumerate(raw_shots):
        if not isinstance(shot, dict):
            issues.append(f"camera shot {index} must be an object")
            continue
        start, end = _num(shot.get("start")), _num(shot.get("end"))
        if start is None or end is None or start < 0 or end <= start or end > duration + 0.001:
            issues.append(f"camera shot {index} has invalid clip-local bounds")
            continue
        panes_raw = shot.get("pane_crops")
        if panes_raw is not None:
            from sources.klippingsa_stack_visuals import validate_panes
            panes, pane_issues = validate_panes(panes_raw, dw, dh, width, height,
                                                enabled=plan.get("allow_stacked_panes") is True)
            issues.extend(pane_issues)
            if panes:
                parsed.append({"start": start, "end": end, "panes": panes, "crop": panes[0]})
            continue
        crop_raw = shot.get("crop_pixels")
        if not isinstance(crop_raw, (list, tuple)) or len(crop_raw) != 4:
            issues.append(f"camera shot {index} crop_pixels must be [x,y,width,height]")
            continue
        crop = tuple(_pixel_int(v) for v in crop_raw)
        if any(v is None for v in crop):
            issues.append(f"camera shot {index} crop must use finite integer pixels")
            continue
        x, y, cw, ch = crop
        if any(v % 2 for v in crop):
            issues.append(f"camera shot {index} crop coordinates and dimensions must be even pixels")
        if dw is not None and dh is not None and (x < 0 or y < 0 or cw <= 0 or ch <= 0 or x + cw > dw or y + ch > dh):
            issues.append(f"camera shot {index} crop lies outside reviewed source dimensions")
        full_fit = plan.get("fit_uncropped_source") is True and crop == (0, 0, dw, dh)
        if not full_fit and cw > 0 and ch > 0 and abs(cw / ch - width / height) > 0.002:
            issues.append(f"camera shot {index} crop aspect ratio does not match output canvas")
        parsed.append({"start": start, "end": end, "crop": crop})
    if parsed:
        if abs(parsed[0]["start"]) > 0.001 or abs(parsed[-1]["end"] - duration) > 0.001:
            issues.append("camera shots must cover the full intact source clip")
        for index in range(1, len(parsed)):
            delta = parsed[index]["start"] - parsed[index - 1]["end"]
            if abs(delta) > 0.001:
                issues.append("camera shot windows must be contiguous without gaps or overlaps")
                break
    crop_list = list(dict.fromkeys(crop for shot in parsed for crop in shot.get("panes", [shot["crop"]])
                                   if crop != (0, 0, dw, dh))) if dw and dh else []
    has_stack = any(shot.get("panes") for shot in parsed)
    stack_shots, stack_workload = parsed, None
    if has_stack:
        from sources.klippingsa_stack_visuals import coalesce_stack_workload
        stack_shots, stack_workload, workload_issues = coalesce_stack_workload(parsed)
        issues.extend(workload_issues)
    if len(crop_list) > 6 and not has_stack:
        issues.append("reviewed camera plan exceeds the six unique crop limit")
    if issues:
        if has_stack and stack_workload is not None:
            return _result("HOLD", issues=issues, geometry={
                "shot_count": len(parsed),
                "coalesced_segments": stack_workload["coalesced_segments"],
                "pane_counts": stack_workload["pane_counts"],
                "pane_branches": stack_workload["pane_branches"],
                "unique_rectangles": stack_workload["unique_rectangles"],
                "budget_failures": stack_workload["budget_failures"],
            })
        return _result("HOLD", issues=issues)

    if plan.get("framing_mode") == "SOURCE_FIT_PREVIEW" and (
            has_stack or plan.get("av_hold") is not True or plan.get("fit_uncropped_source") is not True
            or any(shot["crop"] != (0, 0, dw, dh) for shot in parsed)):
        return _result("HOLD", issues=["Source-fit preview must preserve full source and audiovisual hold"])
    if has_stack:
        from sources.klippingsa_stack_visuals import render_stack_graph
        try:
            graph = render_stack_graph(stack_shots, width, height, input_label, output_label)
        except ValueError as exc:
            return _result("HOLD", issues=[str(exc)])
        return _result("PASS", graph, geometry={"canvas": [width, height],
            "layout": "source_subject_stack", "source_dimensions": list(actual_dims),
            "shot_count": len(parsed), "unique_reviewed_crops": len(crop_list),
            "coalesced_segments": stack_workload["coalesced_segments"],
            "pane_counts": stack_workload["pane_counts"],
            "pane_branches": stack_workload["pane_branches"],
            "unique_rectangles": stack_workload["unique_rectangles"],
            "budget_failures": [],
            "audio": "passthrough"}, output_label=output_label)

    if plan.get("framing_mode") == "SOURCE_FIT_PREVIEW":
        if (plan.get("av_hold") is not True or plan.get("fit_uncropped_source") is not True
                or any(shot["crop"] != (0, 0, dw, dh) for shot in parsed)):
            return _result("HOLD", issues=["Source-fit preview must preserve full source and audiovisual hold"])
        out = _safe_label(output_label)
        graph = (f"[{input_label}]setpts=PTS-STARTPTS,split=2[{out}_fg][{out}_bg];"
                 f"[{out}_bg]scale={width}:{height}:force_original_aspect_ratio=increase,"
                 f"crop={width}:{height},boxblur=20:2,setsar=1[{out}_blur];"
                 f"[{out}_fg]scale={width}:{height}:force_original_aspect_ratio=decrease,"
                 f"setsar=1[{out}_fit];[{out}_blur][{out}_fit]overlay=(W-w)/2:(H-h)/2,fps=30[{out}]")
        return _result("PASS", graph, geometry={"layout": "source_fit_preview",
            "canvas": [width, height], "source_dimensions": list(actual_dims),
            "uncropped_foreground": True, "av_hold": True}, output_label=output_label)
    out = _safe_label(output_label)
    base_src = _safe_label(f"{out}_fullsrc")
    base = _safe_label(f"{out}_full")
    crop_sources = [_safe_label(f"{out}_csrc{i}") for i in range(len(crop_list))]
    crop_labels = [_safe_label(f"{out}_crop{i}") for i in range(len(crop_list))]
    pre_label = _safe_label(f"{out}_pre")
    split_labels = [base_src, *crop_sources]
    graph_parts = [f"[{input_label}]setpts=PTS-STARTPTS,split={len(split_labels)}" +
                   "".join(f"[{label}]" for label in split_labels)]
    fit = (f":force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2"
           if plan.get("fit_uncropped_source") is True else "")
    graph_parts.append(f"[{base_src}]scale={width}:{height}:flags=lanczos{fit},setsar=1[{base}]")
    for index, crop in enumerate(crop_list):
        x, y, cw, ch = crop
        graph_parts.append(f"[{crop_sources[index]}]crop={cw}:{ch}:{x}:{y},scale={width}:{height}:flags=lanczos,setsar=1[{crop_labels[index]}]")
    current = base
    for index, crop in enumerate(crop_list):
        windows = [(shot["start"], shot["end"]) for shot in parsed if shot["crop"] == crop]
        expression = "+".join(f"gte(t,{start:.3f})*lt(t,{end:.3f})" for start, end in windows)
        next_label = pre_label if index == len(crop_list) - 1 else _safe_label(f"{out}_mix{index}")
        graph_parts.append(f"[{current}][{crop_labels[index]}]overlay=0:0:shortest=1:enable='{expression}'[{next_label}]")
        current = next_label
    if not crop_list:
        pre_label = base
    if top_label:
        graph_parts.append(f"[{pre_label}]fps=30,drawtext=text='{top_label}':fontcolor=white:"
                           f"fontsize={max(20, int(height * 0.035))}:box=1:boxcolor=black@0.68:boxborderw=10:"
                           f"x=(w-text_w)/2:y={max(24, int(height * 0.06))}[{out}]")
    else:
        graph_parts.append(f"[{pre_label}]null[{out}]")
    return _result("PASS", ";".join(graph_parts),
                   geometry={"canvas": [width, height], "layout": "reviewed_camera_plan",
                             "source_dimensions": list(actual_dims), "shot_count": len(parsed),
                             "unique_reviewed_crops": len(crop_list),
                             "top_label": top_label or None,
                             "shots": [{"start": shot["start"], "end": shot["end"], "crop_pixels": list(shot["crop"])} for shot in parsed],
                             "audio": "passthrough"}, output_label=out)


def build_visual_filter(project: dict[str, Any], *, width: int, height: int,
                        source_sha256: str, root: str | Path | None = None,
                        data_root: str | Path | None = None,
                        code_root: str | Path | None = None,
                        source_start: float = 0.0, source_end: float | None = None,
                        media_dimensions: tuple[int, int] | list[int] | None = None,
                        input_label: str = "0:v", inset_label: str = "1:v",
                        camera_label: str = "vout") -> dict[str, Any]:
    """Return a source-bound per-clip visual graph; audio remains caller-mapped.

    Short punch windows are clip-local seconds. The portrait base is a blurred
    full-frame context fill; all foreground frames are contained, never cropped
    automatically. Long insets occupy a disjoint right column beside the full
    primary video and require a reviewed, hash-matched local PNG.
    """
    if not isinstance(project, dict):
        return _result("HOLD", issues=["project must be an object"])
    try:
        width, height = int(width), int(height)
    except (TypeError, ValueError, OverflowError):
        return _result("HOLD", issues=["output dimensions are invalid"])
    if width < 2 or height < 2:
        return _result("HOLD", issues=["output dimensions must be positive"])
    if (not re.fullmatch(r"[A-Za-z0-9_:]+", str(input_label)) or
            not re.fullmatch(r"[A-Za-z0-9_:]+", str(inset_label)) or
            not re.fullmatch(r"[A-Za-z0-9_:]+", str(camera_label))):
        return _result("HOLD", issues=["input labels contain unsupported filtergraph characters"])
    source_start = _num(source_start)
    source_end = _num(source_end) if source_end is not None else None
    if source_start is None or source_start < 0 or (source_end is not None and (source_end is None or source_end <= source_start)):
        return _result("HOLD", issues=["source clip bounds are invalid"])
    if root is not None and code_root is not None and Path(root).resolve() != Path(code_root).resolve():
        return _result("HOLD", issues=["root and code_root disagree"])
    selected_root = code_root or root
    if selected_root is None:
        return _result("HOLD", issues=["DEV code root is required"])
    try:
        storage = Storage(selected_root, data_root=data_root)
    except (OSError, ValueError, PermissionError) as exc:
        return _result("HOLD", issues=[f"storage policy rejected visual inputs: {exc}"])
    kind = str(project.get("kind") or "long").casefold()

    if kind == "short":
        camera_plan = project.get("reviewed_camera_plan")
        if camera_plan is not None:
            if not isinstance(camera_plan, dict):
                return _result("HOLD", issues=["reviewed_camera_plan must be an object"])
            if camera_plan.get("enabled") is True:
                return _camera_plan_filter(camera_plan, width=width, height=height,
                    source_sha256=source_sha256, source_start=source_start, source_end=source_end,
                    media_dimensions=media_dimensions, storage=storage, input_label=input_label,
                    output_label=camera_label,
                    allow_source_aspect_change=(camera_plan.get("fit_uncropped_source") is True
                                                or camera_plan.get("portrait_crop_only") is True))
        plan = _short_plan(project)
        if not plan or plan.get("enabled") is not True:
            return _result("PASS")
        issues = []
        if str(plan.get("source_sha256") or "").lower() != str(source_sha256 or "").lower():
            issues.append("reviewed framing source SHA-256 does not match the active source")
        if not str(plan.get("reviewer") or "").strip():
            issues.append("reviewed framing plan has no reviewer attribution")
        evidence = plan.get("visual_evidence")
        evidence_issue = _check_visual_evidence(evidence, storage)
        if evidence_issue:
            issues.append(evidence_issue)
        dims = plan.get("source_dimensions")
        crop = plan.get("crop_pixels")
        if not isinstance(dims, (list, tuple)) or len(dims) != 2 or not isinstance(crop, (list, tuple)) or len(crop) != 4:
            issues.append("reviewed framing requires source_dimensions and crop_pixels")
            sw = sh = cx = cy = cw = ch = None
        else:
            sw, sh = (_pixel_int(x) for x in dims)
            cx, cy, cw, ch = (_pixel_int(x) for x in crop)
            if sw is None or sh is None:
                issues.append("reviewed source dimensions must be finite integer pixels")
            if any(value is None for value in (cx, cy, cw, ch)):
                issues.append("reviewed crop rectangle must use finite integer pixels")
                cx = cy = cw = ch = None
        if (sw is not None and sh is not None and cx is not None and cy is not None and cw is not None and ch is not None and
                (sw <= 0 or sh <= 0 or cx < 0 or cy < 0 or cw <= 0 or ch <= 0 or cx + cw > sw or cy + ch > sh)):
            issues.append("reviewed crop rectangle lies outside source dimensions")
        if media_dimensions is None:
            issues.append("actual probed source dimensions are required for reviewed framing")
        elif sw is not None and sh is not None:
            actual_dims = [_pixel_int(x) for x in media_dimensions]
            if len(actual_dims) != 2 or any(value is None for value in actual_dims):
                issues.append("probed source dimensions are invalid")
            elif tuple(actual_dims) != (sw, sh):
                issues.append("reviewed source_dimensions do not match probed source dimensions")
        duration = source_end - source_start if source_end is not None else None
        punch, punch_issues = _windows(plan.get("punch_windows"), name="punch_windows", duration=duration)
        context, context_issues = _windows(plan.get("full_context_windows"), name="full_context_windows", duration=duration)
        issues.extend(punch_issues)
        issues.extend(context_issues)
        if not context:
            issues.append("reviewed framing plan must protect at least one full-context window")
        for a, b in punch:
            if any(a < d and c < b for c, d in context):
                issues.append("punch_windows overlap full_context_windows")
                break
        if issues:
            return _result("HOLD", issues=issues)
        punch_expr = _or_expr(punch)
        # Both foreground branches are transparent padded 9:16 layers. The
        # approved crop applies only during the static review windows; outside
        # them the whole wide source remains visible over the blurred fill.
        graph = (
            f"[{input_label}]split=3[bgsrc][fullsrc][punchsrc];"
            f"[bgsrc]scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={width}:{height},boxblur=28:2,setsar=1[blur];"
            f"[fullsrc]scale={width}:{height}:force_original_aspect_ratio=decrease:flags=lanczos,"
            f"format=rgba,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black@0.0[context];"
            f"[punchsrc]crop={cw}:{ch}:{cx}:{cy},scale={width}:{height}:force_original_aspect_ratio=decrease:flags=lanczos,"
            f"format=rgba,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black@0.0[punch];"
            f"[blur][context]overlay=0:0:shortest=1:enable='not({punch_expr})'[ctx];"
        f"[ctx][punch]overlay=0:0:enable='{punch_expr}',setsar=1[{_safe_label('vout')}]"
        )
        return _result("PASS", graph, geometry={"canvas": [width, height], "crop_pixels": [cx, cy, cw, ch],
                       "punch_windows": [list(x) for x in punch], "full_context_windows": [list(x) for x in context],
                       "background": "blurred full-frame", "audio": "passthrough"})

    asset = _asset(project)
    if not asset or asset.get("enabled") is not True:
        return _result("PASS")
    issues = []
    if not str(asset.get("reviewer") or "").strip():
        issues.append("subject inset has no reviewer attribution")
    if str(asset.get("source_sha256") or "").lower() != str(source_sha256 or "").lower():
        issues.append("subject inset source SHA-256 does not match active source")
    timestamp = _num(asset.get("source_timestamp"))
    if timestamp is None or timestamp < 0:
        issues.append("subject inset source timestamp is invalid")
    try:
        image = storage.input(asset.get("path"), allow_code_refs=False)
    except (OSError, ValueError, PermissionError) as exc:
        image = None
        issues.append(f"subject inset path is outside permitted channel data: {exc}")
    if image is None:
        issues.append("subject inset path is missing")
    elif image.suffix.casefold() != ".png":
        issues.append("subject inset asset must be a reviewed PNG")
    expected_hash = str(asset.get("sha256") or "").lower()
    if len(expected_hash) != 64 or any(ch not in "0123456789abcdef" for ch in expected_hash):
        issues.append("subject inset SHA-256 is missing or malformed")
    elif image is not None and image.is_file() and _sha(image) != expected_hash:
        issues.append("subject inset PNG SHA-256 does not match reviewed metadata")
    elif image is not None and not image.is_file():
        issues.append("subject inset PNG is missing")
    if issues:
        return _result("HOLD", issues=issues)

    panel_w = max(2, int(round(width * 0.80)))
    inset_w = width - panel_w
    left_rect = (0, 0, panel_w, height)
    right_rect = (panel_w, 0, inset_w, height)
    try:
        from edit_compiler import intersects
        if intersects(left_rect, right_rect):
            return _result("HOLD", issues=["primary-video and inset geometry overlaps"])
    except Exception as exc:
        return _result("HOLD", issues=[f"face-safe geometry check unavailable: {type(exc).__name__}"])
    graph = (
        f"[{input_label}]split=3[bgsrc][leftbgsrc][leftsrc];"
        f"[bgsrc]scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={width}:{height},boxblur=24:2,setsar=1[base];"
        f"[leftbgsrc]scale={panel_w}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={panel_w}:{height},boxblur=18:2[leftbg];"
        f"[leftsrc]scale={panel_w}:{height}:force_original_aspect_ratio=decrease:flags=lanczos,"
        f"format=rgba,pad={panel_w}:{height}:(ow-iw)/2:(oh-ih)/2:color=black@0.0[leftfg];"
        f"[leftbg][leftfg]overlay=0:0[left];[base][left]overlay=0:0[canvas];"
        f"[{inset_label}]scale={max(2, inset_w - 16)}:{max(2, height - 32)}:"
        f"force_original_aspect_ratio=decrease:flags=lanczos,format=rgba,"
        f"pad={inset_w}:{height}:(ow-iw)/2:(oh-ih)/2:color=black@0.0[side];"
        f"[canvas][side]overlay={panel_w}:0:eof_action=repeat,setsar=1,"
        f"drawtext=text='Source speaker':fontcolor=white:fontsize={max(16, int(height * 0.026))}:"
        f"box=1:boxcolor=black@0.60:boxborderw=8:x={panel_w + 12}:y=16[{_safe_label('vout')}]"
    )
    return _result("PASS", graph, inputs=[{"path": str(image), "sha256": expected_hash, "input_label": inset_label}],
                   geometry={"canvas": [width, height], "primary_video": list(left_rect),
                             "inset_column": list(right_rect), "source_timestamp": timestamp,
                             "label": "Source speaker", "face_safe_disjoint": True, "audio": "passthrough"})


def _png_dimensions(path: Path) -> tuple[int, int] | None:
    """Read PNG dimensions without decoding or modifying the reviewed asset."""
    try:
        with path.open("rb") as stream:
            header = stream.read(24)
        if len(header) < 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
            return None
        width, height = struct.unpack(">II", header[16:24])
        return (width, height) if width > 0 and height > 0 else None
    except OSError:
        return None


def _rect(value: Any, *, name: str, width: int, height: int) -> tuple[tuple[int, int, int, int] | None, str | None]:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None, f"{name} must be [x,y,width,height]"
    vals = tuple(_pixel_int(item) for item in value)
    if any(item is None for item in vals):
        return None, f"{name} must use finite integer pixels"
    x, y, w, h = vals
    if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > width or y + h > height:
        return None, f"{name} lies outside the output canvas"
    return (x, y, w, h), None


def build_segment_visual_filter(segment: dict[str, Any], *, width: int, height: int,
                                source_sha256: str, root: str | Path | None = None,
                                data_root: str | Path | None = None,
                                code_root: str | Path | None = None,
                                input_label: str = "0:v", asset_label: str = "1:v",
                                output_label: str = "vout",
                                media_dimensions: tuple[int, int] | list[int] | None = None) -> dict[str, Any]:
    """Build a verified per-segment composition before project concatenation.

    ``visual_layout`` may select ``portrait_context_panel`` or ``commentary_card``.
    Both require a reviewed full-canvas PNG (``background_path`` and
    ``background_sha256``), matching ``source_sha256``, reviewer, and
    ``visual_evidence``. The PNG is provided by the caller and is displayed as
    authored; this function does not invent article or context content.
    ``layout_rects`` contains disjoint ``source_rect`` and ``content_rect``
    rectangles in output pixels. Portrait panels normally reserve the left
    608x720 for source video and the right 672x720 for reviewed context. A
    commentary card normally uses a 432x243 source inset at [784,248]. The
    exact rectangles remain caller-supplied and are validated, not hardcoded.
    With no enabled layout, native source video is fit to the output canvas.
    Audio is never touched; narration/source-audio selection remains with the
    rendering caller.
    """
    if not isinstance(segment, dict):
        return _result("HOLD", issues=["segment must be an object"])
    try:
        width, height = int(width), int(height)
    except (TypeError, ValueError, OverflowError):
        return _result("HOLD", issues=["output dimensions are invalid"])
    if width < 2 or height < 2:
        return _result("HOLD", issues=["output dimensions must be positive"])
    if not re.fullmatch(r"[A-Za-z0-9_:]+", str(input_label)) or not re.fullmatch(r"[A-Za-z0-9_:]+", str(asset_label)):
        return _result("HOLD", issues=["input labels contain unsupported filtergraph characters"])
    if root is not None and code_root is not None and Path(root).resolve() != Path(code_root).resolve():
        return _result("HOLD", issues=["root and code_root disagree"])
    selected_root = code_root or root
    if selected_root is None:
        return _result("HOLD", issues=["DEV code root is required"])
    try:
        storage = Storage(selected_root, data_root=data_root)
    except (OSError, ValueError, PermissionError) as exc:
        return _result("HOLD", issues=[f"storage policy rejected visual inputs: {exc}"])

    out_label = _safe_label(output_label)
    layout = segment.get("visual_layout")
    if not isinstance(layout, dict) or layout.get("enabled") is not True:
        graph = (f"[{input_label}]scale={width}:{height}:force_original_aspect_ratio=decrease:flags=lanczos,"
                 f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,fps=30[{out_label}]")
        result = _result("PASS", graph, geometry={"canvas": [width, height], "layout": "native_fit"})
        result["output_label"] = out_label
        return result

    mode = str(layout.get("mode") or "").casefold()
    if mode not in {"portrait_context_panel", "commentary_card"}:
        return _result("HOLD", issues=["visual_layout mode must be portrait_context_panel or commentary_card"])
    issues: list[str] = []
    if str(layout.get("source_sha256") or "").lower() != str(source_sha256 or "").lower():
        issues.append("visual layout source SHA-256 does not match active segment media")
    if not str(layout.get("reviewer") or "").strip():
        issues.append("visual layout has no reviewer attribution")
    evidence_issue = _check_visual_evidence(layout.get("visual_evidence"), storage)
    if evidence_issue:
        issues.append(evidence_issue)
    expected_hash = str(layout.get("background_sha256") or "").lower()
    if len(expected_hash) != 64 or any(char not in "0123456789abcdef" for char in expected_hash):
        issues.append("visual layout background SHA-256 is missing or malformed")
    try:
        background = storage.input(layout.get("background_path"), allow_code_refs=False)
    except (OSError, ValueError, PermissionError) as exc:
        background = None
        issues.append(f"visual layout background path is outside permitted channel data: {exc}")
    if background is None:
        issues.append("visual layout background path is missing")
    elif background.suffix.casefold() != ".png":
        issues.append("visual layout background must be a PNG")
    elif background.is_file():
        actual_hash = _sha(background)
        if actual_hash != expected_hash:
            issues.append("visual layout background SHA-256 does not match reviewed metadata")
        if _png_dimensions(background) != (width, height):
            issues.append("visual layout PNG dimensions must match the output canvas")
    else:
        issues.append("visual layout background PNG is missing")

    dimensions = None
    if media_dimensions is not None and isinstance(media_dimensions, (list, tuple)) and len(media_dimensions) == 2:
        dimensions = tuple(_pixel_int(value) for value in media_dimensions)
    if dimensions is None or any(value is None or value <= 0 for value in dimensions):
        issues.append("actual probed source dimensions are required for reviewed segment layouts")
    elif mode == "portrait_context_panel" and dimensions[0] >= dimensions[1]:
        issues.append("portrait_context_panel requires portrait source dimensions")

    rects = layout.get("layout_rects")
    if not isinstance(rects, dict):
        issues.append("visual layout requires explicit layout_rects")
        source_rect = content_rect = None
    else:
        source_rect, issue = _rect(rects.get("source_rect"), name="source_rect", width=width, height=height)
        if issue:
            issues.append(issue)
        content_rect, issue = _rect(rects.get("content_rect"), name="content_rect", width=width, height=height)
        if issue:
            issues.append(issue)
    if source_rect is not None and content_rect is not None:
        try:
            from edit_compiler import intersects
            if intersects(source_rect, content_rect):
                issues.append("source video and card content rectangles overlap")
        except Exception as exc:
            issues.append(f"layout geometry check unavailable: {type(exc).__name__}")
    if issues:
        return _result("HOLD", issues=issues)

    sx, sy, sw, sh = source_rect
    cx, cy, cw, ch = content_rect
    prefix = ""
    crop_geometry = None
    mask_record = layout.get("reviewed_advert_mask")
    if isinstance(mask_record, dict) and mask_record.get("enabled") is True:
        from klippingsa_entertainment import advert_mask
        try:
            masked_label = _safe_label(out_label+"_admask")
            prefix = advert_mask(mask_record, storage=storage, source_sha=source_sha256,
                dimensions=dimensions, input_label=input_label, output_label=masked_label)+";"
            input_label = masked_label
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return _result("HOLD", issues=[str(exc)])
    crop_plan = layout.get("source_crop_plan")
    if isinstance(crop_plan, dict) and crop_plan.get("enabled") is True:
        # Optional reviewed video-only crop before placing the live picture.
        # Evidence is inherited from this already hash-verified layout, keeping
        # the existing bundle's explicit evidence allowlist sufficient.
        plan = {**crop_plan, "visual_evidence": layout.get("visual_evidence")}
        camera = _camera_plan_filter(plan,
            width=sw, height=sh, source_sha256=source_sha256,
            storage=storage, allow_source_aspect_change=True,
            source_start=segment.get("render_source_start", segment.get("source_start")),
            source_end=segment.get("render_source_end", segment.get("source_end")),
            input_label=input_label, output_label=_safe_label(out_label+"_livecrop"),
            media_dimensions=dimensions)
        if camera.get("status")!="PASS" or camera.get("extra_inputs"):
            return _result("HOLD", issues=camera.get("issues") or ["live source crop failed validation"])
        prefix+=str(camera["filtergraph"])+";"
        input_label=str(camera["output_label"])
        crop_geometry=camera.get("geometry")
    card_label = _safe_label(f"{out_label}_cardbg")
    source_label = _safe_label(f"{out_label}_sourcefit")
    alternate = layout.get("alternate_full_frame_seconds")
    if alternate is not None:
        if isinstance(alternate, bool) or not isinstance(alternate, (float, int)) or not 4 <= alternate <= 12:
            return _result("HOLD", issues=["Full-frame interval must be between four and twelve seconds"])
        card_source, full_source = _safe_label(out_label+"_cardinput"), _safe_label(out_label+"_fullinput")
        prefix += f"[{input_label}]split=2[{card_source}][{full_source}];"
        input_label = card_source
    composite_label = _safe_label(out_label+"_composite") if alternate is not None else out_label
    graph = prefix + (
        f"[{asset_label}]setpts=PTS-STARTPTS,scale={width}:{height}:flags=lanczos,setsar=1[{card_label}];"
        f"[{input_label}]setpts=PTS-STARTPTS,scale={sw}:{sh}:force_original_aspect_ratio=decrease:flags=lanczos,"
        f"format=rgba,pad={sw}:{sh}:(ow-iw)/2:(oh-ih)/2:color=black@0.0[{source_label}];"
        f"[{card_label}][{source_label}]overlay={sx}:{sy}:eof_action=repeat:shortest=1,setsar=1,fps=30[{composite_label}]"
    )
    if alternate is not None:
        full_fit = _safe_label(out_label+"_fullfit")
        clock = "t"
        hold = _num(layout.get("minimum_layout_hold_seconds"))
        length = _num(segment.get("duration"))
        if length is None:
            lo,hi=_num(segment.get("source_start")),_num(segment.get("source_end"))
            length=hi-lo if lo is not None and hi is not None else None
        if hold is not None and length is not None and 1 <= hold <= 3:
            clock=f"min(t,{max(0,length-hold):.6f})"
        graph += (f";[{full_source}]setpts=PTS-STARTPTS,scale={width}:{height}:force_original_aspect_ratio=decrease,"
                  f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,fps=30[{full_fit}];"
                  f"[{composite_label}][{full_fit}]overlay=0:0:shortest=1:"
                  f"enable='gte(mod({clock},{alternate*2}),{alternate})'[{out_label}]")
    result = _result("PASS", graph,
                     inputs=[{"path": str(background), "sha256": expected_hash, "input_label": asset_label}],
                     geometry={"canvas": [width, height], "layout": mode,
                               "source_video": list(source_rect), "content": list(content_rect),
                               "rectangles_disjoint": True, "source_dimensions": list(dimensions),
                               "background_dimensions": [width, height], "audio": "passthrough"})
    if crop_geometry is not None:
        result["geometry"]["reviewed_source_crop"]=crop_geometry
    supporting = layout.get("supporting_video")
    if isinstance(supporting, dict) and supporting.get("enabled") is True:
        from klippingsa_entertainment import social_cutaway
        try:
            next_asset = str(int(asset_label.split(":")[0]) + 1) + ":v"
            extra = social_cutaway(segment, supporting, storage=storage, source_rect=source_rect,
                input_label=out_label, asset_label=next_asset, output_label=out_label+"_social")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return _result("HOLD", issues=[str(exc)])
        result["filtergraph"] += ";" + extra["filtergraph"]
        result["extra_inputs"].append(extra["extra_input"])
        result["geometry"]["supporting_cutaway"] = extra["geometry"]
        out_label += "_social"
    result["output_label"] = out_label
    return result


def _safe_label(value: str) -> str:
    return "".join(char for char in value if char.isalnum() or char == "_") or "vout"
