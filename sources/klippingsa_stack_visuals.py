"""Validated portrait reaction panes for source-bound camera plans."""

import math


def coalesce_stack_workload(shots, *, max_raw_shots=24, max_segments=24,
                            max_panes_per_segment=3, max_pane_branches=48):
    """Coalesce contiguous identical compositions and report render budgets.

    Geometry is exact and layout-sensitive: a solo crop and a one-pane layout
    are distinct, as are stack pane orderings. Every raw interval is checked on
    the shared 30 fps grid before coalescing so merging cannot hide a zero-frame
    shot.
    """
    issues = []
    if not isinstance(shots, (list, tuple)) or not shots:
        return [], {"raw_shots": 0, "coalesced_segments": 0, "pane_counts": [],
                    "pane_branches": 0, "unique_rectangles": 0,
                    "budget_failures": ["STACK_INVALID_SHOTS"]}, [
                        "HOLD: STACK_INVALID_SHOTS: expected a nonempty shot list"]

    raw_count = len(shots)
    if raw_count > max_raw_shots:
        issues.append(f"HOLD: STACK_SHOT_LIMIT: {raw_count} raw shots exceeds {max_raw_shots}")
    normalized = []
    for index, shot in enumerate(shots):
        if not isinstance(shot, dict):
            issues.append(f"HOLD: STACK_INVALID_SHOT: shot {index} must be an object")
            continue
        try:
            start, end = float(shot["start"]), float(shot["end"])
        except (KeyError, TypeError, ValueError, OverflowError):
            issues.append(f"HOLD: STACK_INVALID_SHOT: shot {index} has invalid bounds")
            continue
        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start:
            issues.append(f"HOLD: STACK_INVALID_SHOT: shot {index} has invalid bounds")
            continue
        start_frame = math.ceil(start * 30 - 1e-9)
        end_frame = math.ceil(end * 30 - 1e-9)
        if end_frame <= start_frame:
            issues.append(f"HOLD: camera shot {index} spans zero frames on the 30 fps grid "
                          "[STACK_ZERO_FRAME_INTERVAL]")

        is_stack = "panes" in shot and shot["panes"] is not None
        raw_geometry = shot.get("panes") if is_stack else [shot.get("crop")]
        if (not isinstance(raw_geometry, (list, tuple)) or not raw_geometry
                or len(raw_geometry) > max_panes_per_segment):
            issues.append(f"HOLD: STACK_PANE_LIMIT: shot {index} has invalid pane count")
            continue
        crops = []
        malformed = False
        for crop in raw_geometry:
            if (not isinstance(crop, (list, tuple)) or len(crop) != 4
                    or any(type(value) is not int for value in crop)
                    or crop[2] <= 0 or crop[3] <= 0):
                malformed = True
                break
            crops.append(tuple(crop))
        if malformed:
            issues.append(f"HOLD: STACK_INVALID_GEOMETRY: shot {index} has malformed crop geometry")
            continue
        signature = ("stack" if is_stack else "solo", tuple(crops))
        normalized.append({"start": start, "end": end, "shot": dict(shot),
                           "signature": signature, "crops": crops})

    coalesced = []
    signatures = []
    for item in normalized:
        if (coalesced and signatures[-1] == item["signature"]
                and coalesced[-1]["end"] == item["start"]):
            coalesced[-1]["end"] = item["end"]
        else:
            coalesced.append({**item["shot"], "start": item["start"], "end": item["end"]})
            signatures.append(item["signature"])

    if len(coalesced) > max_segments:
        issues.append(f"HOLD: STACK_SEGMENT_LIMIT: {len(coalesced)} segments exceeds {max_segments}")
    pane_counts = [len(signature[1]) for signature in signatures]
    if any(count > max_panes_per_segment for count in pane_counts):
        issues.append(f"HOLD: STACK_PANE_LIMIT: a segment exceeds {max_panes_per_segment} panes")
    pane_branches = sum(pane_counts)
    if pane_branches > max_pane_branches:
        issues.append(f"HOLD: STACK_BRANCH_LIMIT: {pane_branches} pane branches exceeds {max_pane_branches}")
    unique_rectangles = {crop for item in normalized for crop in item["crops"]}
    budget_failures = []
    for issue in issues:
        if "[STACK_" in issue:
            budget_failures.append(issue.split("[", 1)[1].split("]", 1)[0])
        elif issue.startswith("HOLD: STACK_"):
            budget_failures.append(issue.split(":", 2)[1].strip())
    stats = {"raw_shots": raw_count, "coalesced_segments": len(coalesced),
             "pane_counts": pane_counts, "pane_branches": pane_branches,
             "unique_rectangles": len(unique_rectangles),
             "budget_failures": list(dict.fromkeys(budget_failures))}
    return coalesced, stats, issues


def validate_panes(raw, source_width, source_height, width, height, *, enabled=False):
    issues, panes = [], []
    if not enabled or not isinstance(raw, (list, tuple)) or len(raw) not in (2, 3):
        return [], ["stack layout requires explicit permission and two or three panes"]
    if height % len(raw) or (height // len(raw)) % 2:
        issues.append("stack canvas must divide into even-height panes")
    for crop in raw:
        if (not isinstance(crop, (list, tuple)) or len(crop) != 4
                or any(type(value) is not int or value % 2 for value in crop)):
            issues.append("stack crop must contain four even integer pixels")
            continue
        x, y, cw, ch = crop
        if (not source_width or not source_height or x < 0 or y < 0 or cw <= 0 or ch <= 0
                or x + cw > source_width or y + ch > source_height):
            issues.append("stack crop exceeds source geometry")
        elif abs(cw / ch - width / (height / len(raw))) > .002:
            issues.append("stack crop aspect differs from pane canvas")
        panes.append(tuple(crop))
    return panes, issues


def render_stack_graph(shots, width, height, input_label, output_label):
    """Trim and concatenate picture on a shared 30 fps frame grid.

    The caller maps the original audio separately. Normalizing before splitting
    makes every shot boundary refer to the same frames, so concatenation cannot
    accumulate per-shot fps rounding.
    """
    fps = 30
    shots, _, issues = coalesce_stack_workload(shots)
    if issues:
        raise ValueError(issues[0])
    boundaries = [(math.ceil(float(shot["start"]) * fps - 1e-9),
                   math.ceil(float(shot["end"]) * fps - 1e-9)) for shot in shots]

    pieces = [f"[{input_label}]setpts=PTS-STARTPTS,fps={fps},split={len(shots)}" +
              "".join(f"[{output_label}_src{i}]" for i in range(len(shots)))]
    for index, shot in enumerate(shots):
        source = f"{output_label}_trim{index}"
        start_frame, end_frame = boundaries[index]
        pieces.append(f"[{output_label}_src{index}]trim=start_frame={start_frame}:"
                      f"end_frame={end_frame},setpts=PTS-STARTPTS[{source}]")
        panes = shot.get("panes", [shot["crop"]])
        if len(panes) > 1:
            pieces.append(f"[{source}]split={len(panes)}" +
                          "".join(f"[{source}_p{p}]" for p in range(len(panes))))
        for p, (x, y, cw, ch) in enumerate(panes):
            label = f"{source}_p{p}" if len(panes) > 1 else source
            pieces.append(f"[{label}]crop={cw}:{ch}:{x}:{y},scale={width}:{height // len(panes)}:"
                          f"flags=lanczos,setsar=1[{source}_view{p}]")
        views = "".join(f"[{source}_view{p}]" for p in range(len(panes)))
        if len(panes) > 1:
            dividers = "".join(f",drawbox=x=0:y={height * p // len(panes) - 2}:"
                               f"w=iw:h=4:color=0x111111:t=fill" for p in range(1, len(panes)))
            pieces.append(f"{views}vstack=inputs={len(panes)}{dividers}[{source}_out]")
        else:
            pieces.append(f"{views}null[{source}_out]")
    pieces.append("".join(f"[{output_label}_trim{i}_out]" for i in range(len(shots))) +
                  f"concat=n={len(shots)}:v=1:a=0[{output_label}]")
    return ";".join(pieces)
