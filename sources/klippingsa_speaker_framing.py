"""Conservative source-position framing using local face and mouth observations."""
from pathlib import Path
import hashlib
import json
import math
import os
import re
import subprocess
from collections import Counter

from newsroom.common import file_sha, write_json


FAILURE_CACHE_POLICY_FINGERPRINT = "yunet-2023mar-coarse-count-eligibility-v2"
_DETERMINISTIC_COUNT_FAILURES = {"NO_FACE_DETECTION", "EXTRA_FACE_DETECTIONS"}


def _failure_cache_paths(receipt_path, source_sha, start, end, word_edges):
    from .klippingsa_face_detection import MODEL_SHA

    timing_sha = getattr(word_edges, "timing_sha256", None)
    if not isinstance(timing_sha, str):
        timing_sha = hashlib.sha256(json.dumps(list(word_edges), separators=(",", ":")).encode()).hexdigest()
    key_data = {"source_sha256": source_sha, "start": float(start), "end": float(end),
                "word_timing_sha256": timing_sha, "word_edges": list(word_edges),
                "policy": FAILURE_CACHE_POLICY_FINGERPRINT, "model_sha256": MODEL_SHA}
    key = hashlib.sha256(json.dumps(key_data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    cache_dir = Path(receipt_path).parent / "framing_failure_cache"
    return key, cache_dir / f"{key}.json"


def _failure_cache_enabled():
    return (os.environ.get("SA_BOT_KLIPPINGSA_FRAMING_FAIL_FAST") == "1"
            and os.environ.get("SA_BOT_KLIPPINGSA_FRAMING_FAILURE_CACHE") == "1")


def read_interval_frame(camera, target, lower, upper):
    """Verify decoded PTS: OpenCV seeks may round across a camera boundary."""
    import cv2

    fps = camera.get(cv2.CAP_PROP_FPS)
    if not math.isfinite(fps) or fps <= 0 or upper <= lower:
        return False, None, None
    for _ in range(2):
        camera.set(cv2.CAP_PROP_POS_MSEC, target * 1000)
        ok, frame = camera.read()
        actual = camera.get(cv2.CAP_PROP_POS_MSEC) / 1000
        if not ok or not math.isfinite(actual):
            return False, None, actual
        if lower - .000001 <= actual < upper - .000001:
            return True, frame, actual
        target = (max(lower, upper - 1 / fps) if actual >= upper - .000001
                  else min(upper - .000001, lower + 1 / fps))
    return False, None, actual


class _SequentialFrameReader:
    """Use one verified seek, then decode toward sorted sample targets."""
    def __init__(self, camera):
        import cv2
        self.camera = camera
        self.cv2 = cv2
        self.fps = float(camera.get(cv2.CAP_PROP_FPS))
        self.last_pts = None
        self.last_frame = None
        self.stats = {"seek_requests": 0, "sequential_reads": 0, "fallback_seeks": 0,
                      "reused_pts": 0}

    def read(self, target, lower, upper):
        if (self.last_pts is None or not math.isfinite(self.fps) or self.fps <= 0
                or target < self.last_pts - 1e-6):
            self.stats["seek_requests"] += 1
            result = read_interval_frame(self.camera, target, lower, upper)
            if result[0]:
                self.last_frame, self.last_pts = result[1], result[2]
            return result
        if abs(target - self.last_pts) <= 1e-9:
            if lower - .000001 <= self.last_pts < upper - .000001:
                self.stats["reused_pts"] += 1
                return True, self.last_frame, self.last_pts
        while True:
            ok, frame = self.camera.read()
            self.stats["sequential_reads"] += 1
            actual = self.camera.get(self.cv2.CAP_PROP_POS_MSEC) / 1000
            if not ok or not math.isfinite(actual):
                break
            if actual >= target - 1e-6:
                # A sequential decode may land one frame later than a seek.
                # Larger drift or any interval-boundary crossing uses the old
                # verified seek path for this timestamp.
                if (lower - .000001 <= actual < upper - .000001
                        and actual - target <= max(1 / self.fps, .001) + 1e-6):
                    self.last_frame, self.last_pts = frame, actual
                    return True, frame, actual
                break
            if actual >= upper - .000001:
                break
        self.stats["fallback_seeks"] += 1
        self.stats["seek_requests"] += 1
        result = read_interval_frame(self.camera, target, lower, upper)
        if result[0]:
            self.last_frame, self.last_pts = result[1], result[2]
        else:
            self.last_frame, self.last_pts = None, None
        return result


def camera_intervals(start, end, word_edges, scene_cuts=()):
    duration = end - start
    edges = sorted({round(t - start, 3) for t in word_edges if start < t < end})
    breaks = [0.0]
    while duration - breaks[-1] > 3.5 and len(breaks) < 24:
        target = breaks[-1] + 2.5
        nearby = [t for t in edges if 1.5 <= t - breaks[-1] <= 3]
        breaks.append(min(nearby, key=lambda t: abs(t - target)) if nearby else target)
    breaks.append(round(duration, 3))
    cuts = sorted({round(t, 3) for t in scene_cuts if .05 <= t <= duration - .05})
    # Preserve camera cuts even when they are close to a speech-aligned boundary.
    breaks = sorted(set([t for t in breaks if t == 0 or abs(t - duration) < .001
                         or all(abs(t - cut) >= .25 for cut in cuts)] + cuts))
    return list(zip(breaks, breaks[1:]))


def detect_camera_cuts(media, start, end):
    result = subprocess.run([
        "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "info", "-ss", str(start),
        "-t", str(end - start), "-i", str(media), "-an", "-vf",
        "scale=160:90,select='gt(scene,0.25)',showinfo", "-f", "null", "-"],
        capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise RuntimeError("Automatic camera-cut analysis failed")
    return [float(value) for value in re.findall(r"pts_time:([0-9.]+)", result.stderr)]


def contains_faces(crop, faces, margin=0, *, source_width=None):
    if not crop or not faces:
        return False
    left, top, width, height = crop
    left_pad = 0 if (source_width is not None and left <= 2) else width * margin
    right_pad = 0 if (source_width is not None and left + width >= source_width - 2) else width * margin
    return all(left + left_pad <= x and x + fw <= left + width - right_pad
               and top <= y and y + fh <= top + height for x, y, fw, fh in faces)


def pair_crop(faces, width, height):
    """Show both co-seated faces when selecting one mouth would be ambiguous."""
    if len(faces) != 2:
        return None
    left = min(face[0] for face in faces)
    top = min(face[1] for face in faces)
    right = max(face[0] + face[2] for face in faces)
    bottom = max(face[1] + face[3] for face in faces)
    units = max(4, math.ceil((right - left) / (.88 * 18)), math.ceil((bottom - top) / 32))
    if units > min(width // 18, height // 32):
        return None
    cw, ch = units * 18, units * 32
    x = int(min(max(0, (left + right - cw) / 2), width - cw)) // 2 * 2
    y = int(min(max(0, top - ch * .16), height - ch)) // 2 * 2
    crop = [x, y, cw, ch]
    return crop if contains_faces(crop, faces, margin=.05) else None


def recover_intervals(observations, width, height):
    """One recovery pass, using original observations only to avoid cascading guesses."""
    original = [dict(row) for row in observations]
    for index, row in enumerate(observations):
        if row["crop_pixels"]:
            continue
        if not valid_face_samples(row["face_samples"]):
            continue
        all_faces = [face for sample in row["face_samples"] for face in sample]
        if all(len(sample) == 1 for sample in row["face_samples"]):
            crop = single_subject_crop(row["face_samples"], width, height)
            if crop:
                row.update(crop_pixels=crop, tracked_faces=all_faces, recovery="SINGLE_SUBJECT_SHOT")
                continue
        candidates = [original[i] for i in (index - 1, index + 1) if 0 <= i < len(original)]
        if row["end"] - row["start"] < 1.2 or not row["speech_observed"]:
            for adjacent in candidates:
                crop = adjacent["crop_pixels"]
                if (adjacent["scene_id"] == row["scene_id"] and crop
                        and all(row["face_samples"]) and contains_faces(crop, all_faces, margin=.05)):
                    row.update(crop_pixels=crop, tracked_faces=all_faces, recovery="ADJACENT_SAME_SHOT")
                    break
        if row["crop_pixels"] is None and all(len(faces) == 2 for faces in row["face_samples"]):
            crop = pair_crop(row["faces"], width, height)
            if contains_faces(crop, all_faces, margin=.05):
                row.update(crop_pixels=crop, tracked_faces=all_faces, recovery="BOTH_FACES_CONTAINED")
    return observations


def valid_face_samples(samples):
    return len(samples) == 5 and all(1 <= len(sample) <= 3 for sample in samples)


def framing_failure_codes(row):
    """Describe observable failures without guessing why a detector missed a face."""
    if row.get("crop_pixels") or row.get("pane_crops"):
        return []
    samples = row.get("face_samples", [])
    if len(samples) != 5:
        return ["INCOMPLETE_FRAME_SAMPLES"]
    counts = [len(sample) for sample in samples]
    codes = []
    if max(counts) > 3:
        codes.append("EXTRA_FACE_DETECTIONS")
    if min(counts) == 0:
        codes.append("NO_FACE_DETECTION")
    if min(counts) != max(counts):
        codes.append("FACE_COUNT_CHANGED")
    if codes:
        return codes
    ordered = [sorted(sample, key=lambda face: face[0] + face[2] / 2) for sample in samples]
    for index, reference in enumerate(ordered[2]):
        if any(abs(sample[index][0] - reference[0]) > reference[2] * .4
               or abs(sample[index][1] - reference[1]) > reference[3] * .4 for sample in ordered):
            return ["TRACK_POSITION_CHANGED"]
    # Track/count checks passed; the actual containment/layout computation failed.
    return ["SINGLE_CROP_CONTAINMENT" if counts[0] == 1 else "REACTION_PANE_CONTAINMENT"]


def single_subject_crop(samples, width, height, *, edge_ok=False):
    """Preserve a solo camera shot without inferring who is speaking."""
    if len(samples) != 5 or not all(len(sample) == 1 for sample in samples):
        return None
    faces = [sample[0] for sample in samples]
    reference = faces[2]
    if any(abs(face[0] - reference[0]) > reference[2] * .4
           or abs(face[1] - reference[1]) > reference[3] * .4 for face in faces):
        return None
    left = min(face[0] for face in faces)
    top = min(face[1] for face in faces)
    right = max(face[0] + face[2] for face in faces)
    bottom = max(face[1] + face[3] for face in faces)
    crop = crop_for_face((left, top, right - left, bottom - top), width, height,
                         min_height_ratio=0.55 if edge_ok else 0.0)
    return crop if contains_faces(crop, faces, margin=.1, source_width=width if edge_ok else None) else None


def reaction_panes(samples, width, height, *, edge_ok=False):
    """Track all visible people in source order, never assign speaker identities."""
    if not valid_face_samples(samples):
        return None
    count = len(samples[2])
    if count not in (2, 3) or any(len(sample) != count for sample in samples):
        return None
    ordered = [sorted(sample, key=lambda face: face[0] + face[2] / 2) for sample in samples]
    envelopes = [(min(sample[i][0] for sample in ordered),
                  max(sample[i][0] + sample[i][2] for sample in ordered)) for i in range(count)]
    if any(left[1] >= right[0] for left, right in zip(envelopes, envelopes[1:])):
        return None
    panes = []
    for index in range(count):
        track = [sample[index] for sample in ordered]
        left = min(f[0] for f in track)
        top = min(f[1] for f in track)
        right = max(f[0] + f[2] for f in track)
        bottom = max(f[1] + f[3] for f in track)
        # Exact even-pixel 9:8 or 27:16 pane aspect, with contextual headroom.
        ux, uy = (18, 16) if count == 2 else (54, 32)
        units = max(math.ceil((bottom - top) * 2.4 / uy), math.ceil(height * .65 / uy),
                    math.ceil((right - left) / (.8 * ux)))
        units = min(units, width // ux, height // uy)
        cw, ch = units * ux, units * uy
        x = int(min(max(0, (left + right - cw) / 2), width - cw)) // 2 * 2
        y = int(min(max(0, top - ch * .16), height - ch)) // 2 * 2
        crop = [x, y, cw, ch]
        if not contains_faces(crop, track, margin=.1, source_width=width if edge_ok else None):
            return None
        panes.append(crop)
    return panes


def _median(values):
    values = sorted(values)
    middle = len(values) // 2
    return values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) / 2


def _ordered_samples(row, count):
    samples = row.get("face_samples")
    if (not isinstance(samples, (list, tuple)) or len(samples) != 5
            or any(not isinstance(sample, (list, tuple)) or len(sample) != count for sample in samples)):
        return None
    return [sorted(sample, key=lambda face: face[0] + face[2] / 2) for sample in samples]


def _compatible_reaction_rows(rows, count, width):
    centers, heights = [[] for _ in range(count)], [[] for _ in range(count)]
    for row in rows:
        samples = _ordered_samples(row, count)
        if samples is None:
            return False
        for index in range(count):
            faces = [sample[index] for sample in samples]
            centers[index].append(_median([x + fw / 2 for x, _, fw, _ in faces]))
            heights[index].append(_median([fh for _, _, _, fh in faces]))
    for track_centers, track_heights in zip(centers, heights):
        if max(track_centers) - min(track_centers) > width * .08:
            return False
        if min(track_heights) <= 0 or max(track_heights) / min(track_heights) > 1.25:
            return False
    return True


def _canonical_reaction_panes(rows, count, width, height, *, edge_ok=False):
    ordered = [samples for row in rows if (samples := _ordered_samples(row, count)) is not None]
    if len(ordered) != len(rows):
        return None
    unions = []
    for index in range(count):
        faces = [sample[index] for samples in ordered for sample in samples]
        x = min(face[0] for face in faces)
        y = min(face[1] for face in faces)
        right = max(face[0] + face[2] for face in faces)
        bottom = max(face[1] + face[3] for face in faces)
        unions.append((x, y, right - x, bottom - y))
    panes = reaction_panes([unions] * 5, width, height, edge_ok=edge_ok)
    if not panes:
        return None
    if not all(contains_faces(crop, [sample[index] for samples in ordered for sample in samples],
                              margin=.1, source_width=width if edge_ok else None)
               for index, crop in enumerate(panes)):
        return None
    return panes


def lock_reaction_panes(observations, width, height, *, edge_ok=False):
    """Reuse only geometrically compatible, fully containing reaction panes."""
    groups = []
    for row in observations:
        if not row.get("pane_crops"):
            continue
        count = len(row["pane_crops"])
        if count not in (2, 3) or _ordered_samples(row, count) is None:
            continue
        for group in groups:
            if group["count"] != count:
                continue
            candidate = [*group["rows"], row]
            if (_compatible_reaction_rows(candidate, count, width)
                    and _canonical_reaction_panes(candidate, count, width, height, edge_ok=edge_ok)):
                group["rows"].append(row)
                break
        else:
            groups.append({"count": count, "rows": [row]})

    for group in groups:
        rows, count = group["rows"], group["count"]
        if len(rows) < 2:
            continue
        panes = _canonical_reaction_panes(rows, count, width, height, edge_ok=edge_ok)
        # Keep every valid per-row result if shared geometry cannot contain all
        # observations; a failed optimization must not turn a valid row into HOLD.
        if panes:
            for row in rows:
                row["pane_crops"] = panes


def _active_speaker_crop(faces, scores, detections, width, height):
    """Select an unambiguous moving speaker among up to five foreground faces."""
    if not (1 <= len(faces) <= 5) or len(detections) != 5 or not all(detections) or len(scores) != len(faces):
        return None, []
    ranked = sorted(zip(scores, faces), key=lambda row: row[0], reverse=True)
    best_score, selected = ranked[0]
    if len(faces) > 1 and (best_score < 1.2 or best_score < ranked[1][0] * 1.25):
        return None, []
    tracked = [min(sample, key=lambda f: abs(f[0] - selected[0]) + abs(f[1] - selected[1]), default=None)
               for sample in detections]
    if any(face is None or abs(face[0] - selected[0]) > selected[2] * .45
           or abs(face[1] - selected[1]) > selected[3] * .45 for face in tracked):
        return None, []
    left = min(face[0] for face in tracked)
    top = min(face[1] for face in tracked)
    right = max(face[0] + face[2] for face in tracked)
    bottom = max(face[1] + face[3] for face in tracked)
    crop = crop_for_face((left, top, right - left, bottom - top), width, height, min_height_ratio=0.55)
    if not crop or not contains_faces(crop, tracked, margin=.05, source_width=width):
        return None, []
    return crop, tracked


def _stable_tracks(samples):
    if len(samples) != 5 or not all(samples):
        return []
    tracks = []
    for ref in samples[2]:
        tracked = [min(sample, key=lambda f: abs(f[0] - ref[0]) + abs(f[1] - ref[1]), default=None)
                   for sample in samples]
        if all(face is not None and abs(face[0] - ref[0]) <= ref[2] * .45
               and abs(face[1] - ref[1]) <= ref[3] * .45 for face in tracked):
            tracks.append(tracked)
    return tracks


def _panes_severely_overlap(panes):
    """True when any two reaction panes horizontally overlap by >35% of the narrower pane."""
    for i, a in enumerate(panes):
        for b in panes[i + 1:]:
            overlap = max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
            if overlap > min(a[2], b[2]) * 0.35:
                return True
    return False


def _valid_active_stack(face_samples, height):
    """Require prominent, balanced face heights before splitting into reaction panes."""
    if not isinstance(face_samples, (list, tuple)) or len(face_samples) != 5:
        return False
    counts = {len(sample) for sample in face_samples if isinstance(sample, (list, tuple))}
    if len(counts) != 1:
        return False
    count = next(iter(counts))
    if count not in (2, 3):
        return False
    ordered = [sorted(sample, key=lambda face: face[0] + face[2] / 2) for sample in face_samples]
    med_heights = [_median([sample[i][3] for sample in ordered]) for i in range(count)]
    min_h = min(med_heights)
    if min_h <= 0 or min_h < height * 0.11:
        return False
    return max(med_heights) / min_h <= 1.55


def _replace_brief_stacks(observations, width, height, *, min_stack_duration=2.5):
    """Replace brief (<2.5s) isolated stacks with face-contained single-speaker framing."""
    if not any(row.get("crop_pixels") and not row.get("pane_crops") for row in observations):
        return
    index = 0
    total = len(observations)
    while index < total:
        panes = observations[index].get("pane_crops")
        if not panes:
            index += 1
            continue
        end_index = index + 1
        while end_index < total and observations[end_index].get("pane_crops") == panes:
            end_index += 1
        run = observations[index:end_index]
        duration = float(run[-1]["end"]) - float(run[0]["start"])
        if duration < min_stack_duration:
            repaired = []
            ok = True
            for row in run:
                tracks = _stable_tracks(row.get("face_samples") or [])
                if not tracks:
                    ok = False
                    break
                best_track = max(tracks, key=lambda tr: _median([f[3] for f in tr]))
                same_scene_crops = [
                    other["crop_pixels"] for other in observations
                    if other.get("crop_pixels") and not other.get("pane_crops")
                    and other.get("scene_id") == row.get("scene_id")
                ]
                adjacent_crops = [
                    observations[adj]["crop_pixels"]
                    for adj in (index - 1, end_index)
                    if 0 <= adj < total and observations[adj].get("crop_pixels")
                    and not observations[adj].get("pane_crops")
                ]
                reused = next(
                    (c for c in [*same_scene_crops, *adjacent_crops]
                     if contains_faces(c, best_track, margin=.05, source_width=width)),
                    None,
                )
                crop = reused or single_subject_crop([[f] for f in best_track], width, height, edge_ok=True)
                if not crop or not contains_faces(crop, best_track, margin=.05, source_width=width):
                    ok = False
                    break
                repaired.append((crop, best_track))
            if ok:
                for row, (crop, tracked) in zip(run, repaired):
                    row.pop("pane_crops", None)
                    row.update(crop_pixels=crop, tracked_faces=tracked,
                               recovery="BRIEF_STACK_REPLACED_WITH_SOLO")
        index = end_index


def _filter_static_scene_tracks(observations, width, height):
    """Strip frozen background wall-poster detections in scenes containing live moving speakers."""
    by_scene = {}
    for row in observations:
        by_scene.setdefault(row.get("scene_id"), []).append(row)

    for scene_rows in by_scene.values():
        scene_dur = sum(max(0.0, float(r["end"]) - float(r["start"])) for r in scene_rows)
        if scene_dur < 3.0 or len(scene_rows) < 2:
            continue
        clusters = []
        total_samples = 0
        for row in scene_rows:
            for sample in row.get("face_samples") or []:
                total_samples += 1
                used = set()
                for box in sample:
                    bx = box[0] + box[2] / 2
                    by = box[1] + box[3] / 2
                    best_idx, best_dist = None, float("inf")
                    for idx, cl in enumerate(clusters):
                        if idx in used:
                            continue
                        tol = max(cl["fw"], cl["fh"]) * 0.45
                        dist = abs(bx - cl["cx"]) + abs(by - cl["cy"])
                        if abs(bx - cl["cx"]) <= tol and abs(by - cl["cy"]) <= tol and dist < best_dist:
                            best_idx, best_dist = idx, dist
                    if best_idx is None:
                        clusters.append({
                            "boxes": [box], "cx": bx, "cy": by,
                            "fw": float(box[2]), "fh": float(box[3]),
                        })
                        used.add(len(clusters) - 1)
                    else:
                        cl = clusters[best_idx]
                        cl["boxes"].append(box)
                        n = len(cl["boxes"])
                        cl["cx"] = sum(b[0] + b[2] / 2 for b in cl["boxes"]) / n
                        cl["cy"] = sum(b[1] + b[3] / 2 for b in cl["boxes"]) / n
                        cl["fw"] = sum(b[2] for b in cl["boxes"]) / n
                        cl["fh"] = sum(b[3] for b in cl["boxes"]) / n
                        used.add(best_idx)

        min_hits = max(6, int(total_samples * 0.5))
        persistent = [cl for cl in clusters if len(cl["boxes"]) >= min_hits]
        live, frozen = [], []
        for cl in persistent:
            boxes = cl["boxes"]
            med_fh = max(1.0, _median([b[3] for b in boxes]))
            cx_span = max(b[0] + b[2] / 2 for b in boxes) - min(b[0] + b[2] / 2 for b in boxes)
            cy_span = max(b[1] + b[3] / 2 for b in boxes) - min(b[1] + b[3] / 2 for b in boxes)
            y_top_span = max(b[1] for b in boxes) - min(b[1] for b in boxes)
            rel_motion = (cx_span + cy_span) / med_fh
            if rel_motion >= 0.16 and cy_span >= 12.0:
                live.append(cl)
            elif rel_motion <= 0.12 and (cy_span <= max(14.0, med_fh * 0.06) or y_top_span <= 6.0):
                frozen.append(cl)
        if not (live and frozen):
            continue

        def _is_frozen(box):
            bx, by = box[0] + box[2] / 2, box[1] + box[3] / 2
            return any(
                abs(bx - cl["cx"]) <= max(cl["fw"], cl["fh"]) * 0.45
                and abs(by - cl["cy"]) <= max(cl["fw"], cl["fh"]) * 0.45
                for cl in frozen
            )

        for row in scene_rows:
            old_samples = row.get("face_samples") or []
            cleaned_samples = [[b for b in sample if not _is_frozen(b)] for sample in old_samples]
            old_faces = row.get("faces") or []
            old_scores = row.get("mouth_scores") or []
            kept_pairs = [(f, s) for f, s in zip(old_faces, old_scores) if not _is_frozen(f)]
            changed = (
                any(len(new) != len(old) for new, old in zip(cleaned_samples, old_samples))
                or len(kept_pairs) != len(old_faces)
                or any(_is_frozen(tf) for tf in (row.get("tracked_faces") or []))
            )
            if not changed:
                continue
            row["face_samples"] = cleaned_samples
            row["faces"] = [f for f, _ in kept_pairs]
            row["mouth_scores"] = [s for _, s in kept_pairs]
            row["crop_pixels"] = None
            row["tracked_faces"] = []
            faces = row["faces"]
            scores = row["mouth_scores"]
            crop = speaker_crop(faces, scores, width, height, min_height_ratio=0.55)
            if not valid_face_samples(cleaned_samples) or float(row["end"]) - float(row["start"]) < 0.12:
                crop = None
            tracked = []
            if crop and faces and scores:
                selected = faces[max(range(len(scores)), key=lambda index: scores[index])]
                tracked = [min(sample, key=lambda f: abs(f[0] - selected[0]) + abs(f[1] - selected[1]), default=None)
                           for sample in cleaned_samples]
                stable = all(face and abs(face[0] - selected[0]) <= selected[2] * .4
                             and abs(face[1] - selected[1]) <= selected[3] * .4 for face in tracked)
                if stable:
                    left = min(face[0] for face in tracked)
                    top = min(face[1] for face in tracked)
                    right = max(face[0] + face[2] for face in tracked)
                    bottom = max(face[1] + face[3] for face in tracked)
                    crop = speaker_crop([(left, top, right - left, bottom - top)], [max(scores)], width, height, min_height_ratio=0.55)
                if not stable or not contains_faces(crop, tracked, margin=.05, source_width=width):
                    crop = None
            elif float(row["end"]) - float(row["start"]) >= 0.12:
                crop, tracked = _active_speaker_crop(faces, scores, cleaned_samples, width, height)
            row["crop_pixels"] = crop
            row["tracked_faces"] = tracked if crop else []


def _apply_solo_punch_ins(shots, observations, width, height, word_edges, source_start,
                          *, max_hold=3.4, max_shots=24, max_crops=6):
    """Split long static solo shots on word edges using face-contained medium/tight punch-ins."""
    if not shots:
        return shots
    unique_crops = {
        tuple(crop) for shot in shots
        for crop in shot.get("pane_crops", [shot.get("crop_pixels")])
        if crop
    }
    rel_edges = sorted({round(float(edge) - float(source_start), 3)
                        for edge in word_edges if float(edge) > float(source_start)})
    plans = {}
    extra_shots = 0
    order = sorted(range(len(shots)),
                   key=lambda i: float(shots[i]["end"]) - float(shots[i]["start"]), reverse=True)

    def _compute_punch(faces_pool, crop):
        if not faces_pool:
            return None
        max_fh = max(f[3] for f in faces_pool)
        core = [f for f in faces_pool if f[3] >= max_fh * 0.55 and f[0] > 4 and f[0] + f[2] < width - 4]
        target_faces = core or faces_pool
        cur_units = crop[2] // 18
        tight_units = max(4, math.ceil(height * 0.40 / 32), math.floor(cur_units * 0.80))
        max_units = min(width // 18, height // 32)
        if tight_units < cur_units:
            alt_units = tight_units
            zoom_in = True
        elif cur_units + 4 <= max_units:
            alt_units = min(max_units, max(cur_units + 4, math.ceil(cur_units * 1.35)))
            zoom_in = False
        else:
            return None
        cw, ch = alt_units * 18, alt_units * 32
        f_left = min(f[0] for f in target_faces)
        f_top = min(f[1] for f in target_faces)
        f_right = max(f[0] + f[2] for f in target_faces)
        left = int(min(max(0, (f_left + f_right - cw) / 2), width - cw)) // 2 * 2
        top = int(min(max(0, f_top - ch * .16), height - ch)) // 2 * 2
        candidate = [left, top, cw, ch]
        if candidate == crop or not contains_faces(candidate, target_faces, margin=.05, source_width=width):
            return None
        cand_cx = candidate[0] + candidate[2] / 2
        reusable = [
            list(u) for u in unique_crops
            if ((u[2] < crop[2] and u[2] >= math.floor(cur_units * 0.72) * 18) if zoom_in
                else (u[2] > crop[2] and u[2] <= min(width, math.ceil(cur_units * 1.50) * 18)))
            and abs((u[0] + u[2] / 2) - cand_cx) <= width * 0.14
            and contains_faces(list(u), target_faces, margin=.05, source_width=width)
        ]
        if reusable:
            return min(reusable, key=lambda u: abs((u[0] + u[2] / 2) - cand_cx) + abs(u[2] - candidate[2]))
        if len(unique_crops) >= max_crops:
            relaxed_reusable = [
                list(u) for u in unique_crops
                if list(u) != crop
                and (crop[2] * 0.55) <= u[2] <= (crop[2] * 1.45)
                and contains_faces(list(u), target_faces, margin=.02, source_width=width)
            ]
            if relaxed_reusable:
                return min(
                    relaxed_reusable,
                    key=lambda u: abs((u[0] + u[2] / 2) - cand_cx) + abs(u[2] - candidate[2]),
                )
        return candidate

    for idx in order:
        shot = shots[idx]
        duration = float(shot["end"]) - float(shot["start"])
        crop = shot.get("crop_pixels")
        budget_left = max_shots - (len(shots) + extra_shots)
        if shot.get("pane_crops") or not crop or duration <= max_hold or budget_left < 1:
            continue
        cur_units = crop[2] // 18
        tight_units = max(4, math.ceil(height * 0.40 / 32), math.floor(cur_units * 0.80))
        max_units = min(width // 18, height // 32)
        if tight_units >= cur_units and cur_units + 4 > max_units:
            continue
        breaks = [round(float(shot["start"]), 3)]
        while (float(shot["end"]) - breaks[-1] > max_hold
               and (len(breaks) - 1) < budget_left):
            possible = [
                edge for edge in rel_edges
                if 1.8 <= edge - breaks[-1] <= 2.7 and float(shot["end"]) - edge >= 1.40
            ]
            if not possible:
                fallback = round(breaks[-1] + 2.2, 3)
                if float(shot["end"]) - fallback >= 1.40:
                    breaks.append(fallback)
                    continue
                break
            breaks.append(min(possible, key=lambda edge: abs(edge - breaks[-1] - 2.2)))
        if len(breaks) < 2:
            continue
        breaks.append(round(float(shot["end"]), 3))

        shot_faces = [
            face for row in observations
            if row["end"] > shot["start"] + 1e-3 and row["start"] < shot["end"] - 1e-3
            for face in (row.get("tracked_faces") or [])
        ]
        global_punch = _compute_punch(shot_faces, crop)
        if global_punch is not None and tuple(global_punch) not in unique_crops and len(unique_crops) >= max_crops:
            global_punch = None
        segments = []
        any_punched = False
        for seg_idx, (a, b) in enumerate(zip(breaks, breaks[1:])):
            if seg_idx % 2 == 0:
                segments.append({"start": a, "end": b, "crop_pixels": list(crop)})
                continue
            seg_crop = global_punch
            if seg_crop is None:
                seg_faces = [
                    face for row in observations
                    if row["end"] > a + 1e-3 and row["start"] < b - 1e-3
                    for face in (row.get("tracked_faces") or [])
                ]
                local_punch = _compute_punch(seg_faces, crop)
                if local_punch is not None and (tuple(local_punch) in unique_crops or len(unique_crops) < max_crops):
                    seg_crop = local_punch
                    unique_crops.add(tuple(local_punch))
            else:
                unique_crops.add(tuple(seg_crop))
            if seg_crop is not None:
                any_punched = True
                segments.append({"start": a, "end": b, "crop_pixels": list(seg_crop)})
            else:
                segments.append({"start": a, "end": b, "crop_pixels": list(crop)})
        if not any_punched:
            continue
        coalesced = _coalesce_contiguous_shots(segments)
        if len(coalesced) < 2 or len(coalesced) - 1 > budget_left:
            continue
        plans[idx] = coalesced
        extra_shots += len(coalesced) - 1

    result = []
    for idx, shot in enumerate(shots):
        if idx in plans:
            result.extend(plans[idx])
        else:
            result.append(dict(shot))
    return result


def _extract_row_candidate_faces(row, height):
    """Collect candidate foreground face boxes and aligned mouth scores from an observation row."""
    faces_out = []
    scores_out = []
    seen = set()

    def _add(box, sc=0.0):
        if not isinstance(box, (list, tuple)) or len(box) < 4:
            return
        try:
            t = tuple(int(round(float(v))) for v in box[:4])
            s_val = float(sc or 0.0)
        except (TypeError, ValueError):
            return
        if t[2] <= 0 or t[3] <= 0:
            return
        if t in seen:
            idx = faces_out.index(t)
            if s_val > scores_out[idx]:
                scores_out[idx] = s_val
            return
        seen.add(t)
        faces_out.append(t)
        scores_out.append(s_val)

    raw_faces = row.get("faces") or []
    raw_scores = row.get("mouth_scores") or []
    for idx, f in enumerate(raw_faces):
        sc = float(raw_scores[idx]) if idx < len(raw_scores) else 0.0
        _add(f, sc)

    for sample in (row.get("face_samples") or ()):
        items = (
            sample
            if isinstance(sample, (list, tuple)) and (not sample or isinstance(sample[0], (list, tuple)))
            else ([sample] if isinstance(sample, (list, tuple)) and len(sample) >= 4 else ())
        )
        for f in items:
            _add(f, 0.0)

    raw_dets = row.get("raw_detections") or []
    mid_dets = raw_dets[2] if len(raw_dets) >= 3 else (raw_dets[0] if raw_dets else [])
    min_h = max(24.0, float(height or 720) * 0.055)
    for d in (mid_dets or []):
        if not isinstance(d, dict):
            continue
        bbox = d.get("bbox")
        if not isinstance(bbox, (list, tuple)) or len(bbox) < 4:
            continue
        if float(d.get("score", 0.0) or 0.0) < 0.60:
            continue
        if float(bbox[3]) < min_h:
            continue
        _add(bbox, 0.0)

    return faces_out, scores_out


def _crop_contains_any_face(crop, faces, width):
    if not crop or not faces:
        return False
    return any(contains_faces(crop, [f], margin=0.0, source_width=width) for f in faces)


def _portrait_crop_for_box(face, width, height, *, min_height_ratio=0.45):
    crop = crop_for_face(face, width, height, min_height_ratio=min_height_ratio)
    if crop and contains_faces(crop, [face], margin=0.02, source_width=width):
        return crop
    fx, fy, fw, fh = (float(v) for v in face[:4])
    cx = fx + fw * 0.5
    cy = fy + fh * 0.5
    ch_s = int(height) - (int(height) % 2)
    cw_s = int(round(ch_s * 9.0 / 16.0))
    cw_s -= cw_s % 2
    if cw_s > width:
        cw_s = int(width) - (int(width) % 2)
        ch_s = int(round(cw_s * 16.0 / 9.0))
        ch_s -= ch_s % 2
    sx = max(0, min(int(width) - cw_s, int(round(cx - cw_s * 0.5))))
    sy = max(0, min(int(height) - ch_s, int(round(cy - ch_s * 0.4))))
    sx -= sx % 2
    sy -= sy % 2
    return [sx, sy, cw_s, ch_s]


def _pick_active_speaker_face(row, width, height):
    """Select the face with highest mouth/jaw motion over larger silent listeners."""
    faces, scores = _extract_row_candidate_faces(row, height)
    if not faces:
        return None, 0.0
    max_sc = max(scores) if scores else 0.0
    if max_sc > 0.05:
        best_i = max(range(len(faces)), key=lambda i: (float(scores[i]), float(faces[i][2]) * float(faces[i][3])))
        return faces[best_i], float(scores[best_i])
    best_i = max(range(len(faces)), key=lambda i: (float(faces[i][2]) * float(faces[i][3]), -abs((faces[i][0] + faces[i][2] * 0.5) - width * 0.5)))
    return faces[best_i], 0.0


def reject_zero_face_desk_crops(observations, width, height):
    """Reject center/desk-logo crops when >=1 face exists in the frame, and prioritize active mouth motion."""
    if not observations:
        return observations
    for row in observations:
        if row.get("pane_crops"):
            continue
        crop = row.get("crop_pixels")
        faces, scores = _extract_row_candidate_faces(row, height)
        if not faces:
            continue
        if not crop or not _crop_contains_any_face(crop, faces, width):
            best_face, _ = _pick_active_speaker_face(row, width, height)
            if best_face is not None:
                new_crop = _portrait_crop_for_box(best_face, width, height, min_height_ratio=0.45)
                row.update(crop_pixels=new_crop, tracked_faces=[best_face], recovery="REJECTED_ZERO_FACE_DESK_CROP")
                continue
        if crop and len(faces) >= 2 and scores:
            best_i = max(range(len(scores)), key=lambda i: (float(scores[i]), float(faces[i][2]) * float(faces[i][3])))
            best_score = float(scores[best_i])
            best_face = faces[best_i]
            if best_score >= 0.35 and not contains_faces(crop, [best_face], margin=0.0, source_width=width):
                in_scores = [
                    float(scores[i])
                    for i, f in enumerate(faces)
                    if contains_faces(crop, [f], margin=0.02, source_width=width)
                ]
                cur_max = max(in_scores, default=0.0)
                if best_score > cur_max * 1.35 + 0.10:
                    new_crop = _portrait_crop_for_box(best_face, width, height, min_height_ratio=0.45)
                    row.update(crop_pixels=new_crop, tracked_faces=[best_face], recovery="ACTIVE_SPEAKER_PRIORITY")
    return observations


def clamp_tail_empty_desk_crops(observations, width, height, *, tail_window_s=2.5):
    """Hold the last active speaker's crop across zero-face tail frames in the final 2.5s instead of drifting to an empty desk/bottle."""
    if not observations:
        return observations
    try:
        clip_end = max(float(row.get("end", 0.0) or 0.0) for row in observations)
    except (TypeError, ValueError):
        return observations
    if clip_end <= 0.0:
        return observations
    tail_cutoff = max(0.0, clip_end - float(tail_window_s))

    last_active_crop = None
    last_active_panes = None
    last_active_faces = []
    for row in observations:
        if float(row.get("start", 0.0) or 0.0) >= tail_cutoff:
            break
        faces, _ = _extract_row_candidate_faces(row, height)
        has_valid_crop = bool(row.get("crop_pixels") or row.get("pane_crops"))
        is_empty_recovery = row.get("recovery") in {"BROLL_CENTER_PORTRAIT", "TAIL_ACTIVE_SPEAKER_HOLD"}
        if faces and has_valid_crop and not is_empty_recovery:
            if row.get("pane_crops"):
                last_active_panes = [list(p) for p in row["pane_crops"]]
                last_active_crop = None
            else:
                last_active_crop = list(row["crop_pixels"])
                last_active_panes = None
            last_active_faces = list(row.get("tracked_faces") or [faces[0]])

    if last_active_crop is None and last_active_panes is None:
        return observations

    for row in observations:
        r_start = float(row.get("start", 0.0) or 0.0)
        r_end = float(row.get("end", 0.0) or 0.0)
        if r_end <= tail_cutoff and r_start < tail_cutoff:
            continue
        faces, _ = _extract_row_candidate_faces(row, height)
        if faces:
            if row.get("pane_crops"):
                last_active_panes = [list(p) for p in row["pane_crops"]]
                last_active_crop = None
            elif row.get("crop_pixels") and row.get("recovery") != "BROLL_CENTER_PORTRAIT":
                last_active_crop = list(row["crop_pixels"])
                last_active_panes = None
                last_active_faces = list(row.get("tracked_faces") or [faces[0]])
            continue
        # Zero faces in tail window: hold last active speaker's crop rather than empty desk/bottle
        if r_end > tail_cutoff and (not faces or row.get("recovery") == "BROLL_CENTER_PORTRAIT"):
            if last_active_panes is not None:
                row.pop("crop_pixels", None)
                row.update(pane_crops=[list(p) for p in last_active_panes], recovery="TAIL_ACTIVE_SPEAKER_HOLD")
            elif last_active_crop is not None:
                row.pop("pane_crops", None)
                row.update(crop_pixels=list(last_active_crop), tracked_faces=list(last_active_faces), recovery="TAIL_ACTIVE_SPEAKER_HOLD")
    return observations


def _recover_active_intervals(observations, width, height):
    """Opt-in recovery for multi-person studio shots without wall-poster interference."""
    for _ in range(2):
        progressed = False
        for index, row in enumerate(observations):
            if row.get("crop_pixels") or row.get("pane_crops"):
                continue
            samples = row.get("face_samples") or []
            if len(samples) != 5 or not all(samples):
                continue
            r_faces = row.get("faces") or []
            r_scores = row.get("mouth_scores") or []
            for adj_idx in (index - 1, index + 1):
                if not 0 <= adj_idx < len(observations):
                    continue
                adj = observations[adj_idx]
                adj_crop = adj.get("crop_pixels")
                if adj.get("scene_id") != row.get("scene_id") or not adj_crop:
                    continue
                # Never overwrite a shot with a clearly active speaker outside adj_crop
                if r_faces and len(r_faces) == len(r_scores):
                    best_ri = max(range(len(r_scores)), key=lambda i: float(r_scores[i]))
                    best_rsc = float(r_scores[best_ri])
                    in_adj_sc = max(
                        (float(r_scores[i]) for i, f in enumerate(r_faces) if contains_faces(adj_crop, [f], margin=.05, source_width=width)),
                        default=0.0,
                    )
                    if best_rsc >= 0.35 and not contains_faces(adj_crop, [r_faces[best_ri]], margin=.02, source_width=width) and best_rsc > in_adj_sc * 1.35 + 0.10:
                        continue
                matched = []
                crop_cx = adj_crop[0] + adj_crop[2] / 2
                for sample in samples:
                    inside = [face for face in sample if contains_faces(adj_crop, [face], margin=.05, source_width=width)]
                    if not inside:
                        matched = []
                        break
                    matched.append(min(inside, key=lambda face: abs((face[0] + face[2] / 2) - crop_cx)))
                if matched:
                    row.update(crop_pixels=adj_crop, tracked_faces=matched, recovery="ADJACENT_ACTIVE_SPEAKER")
                    progressed = True
                    break
        if not progressed:
            break
    for index, row in enumerate(observations):
        if row.get("crop_pixels") or row.get("pane_crops"):
            continue
        samples = row.get("face_samples") or []
        if len(samples) != 5 or not all(samples):
            continue
        tracks = _stable_tracks(samples)
        if float(row["start"]) >= 4.0 and 2 <= len(tracks) <= 3:
            ordered_tracks = sorted(tracks, key=lambda tr: tr[2][0] + tr[2][2] / 2)
            clean_samples = [[track[i] for track in ordered_tracks] for i in range(5)]
            panes = reaction_panes(clean_samples, width, height, edge_ok=True)
            if panes and not _panes_severely_overlap(panes) and _valid_active_stack(clean_samples, height):
                row.update(pane_crops=panes, recovery="STABLE_CORE_REACTION_PANES")
                continue
        if tracks:
            r_faces = row.get("faces") or []
            r_scores = row.get("mouth_scores") or []

            def _track_priority(tr):
                med_h = _median([f[3] for f in tr])
                m_sc = 0.0
                if r_faces and len(r_faces) == len(r_scores):
                    ref_f = tr[2]
                    best_fi = min(range(len(r_faces)), key=lambda i: abs(r_faces[i][0] - ref_f[0]) + abs(r_faces[i][1] - ref_f[1]))
                    if abs(r_faces[best_fi][0] - ref_f[0]) <= max(20.0, ref_f[2] * 0.45):
                        m_sc = float(r_scores[best_fi])
                return (m_sc if m_sc >= 0.15 else 0.0, med_h)

            best_track = max(tracks, key=_track_priority)
            same_scene_crops = [other["crop_pixels"] for other in observations
                                if other.get("crop_pixels") and other.get("scene_id") == row.get("scene_id")]
            reused = next((c for c in same_scene_crops if contains_faces(c, best_track, margin=.05, source_width=width)), None)
            crop = reused or single_subject_crop([[f] for f in best_track], width, height, edge_ok=True)
            if crop:
                row.update(crop_pixels=crop, tracked_faces=best_track, recovery="STABLE_PRIMARY_SPEAKER")
    return observations


def _retarget_long_silent_locks(observations, width, height, *, max_silent_s=2.4):
    """Break up contiguous silent-listener locks when another detected face shows clear mouth activity."""
    if not observations:
        return
    def _face_center(box):
        return float(box[0]) + float(box[2]) * 0.5, float(box[1]) + float(box[3]) * 0.5

    def _active_face_for_row(row):
        faces = row.get("faces") or []
        scores = row.get("mouth_scores") or []
        if not faces or len(faces) != len(scores):
            return None
        best_i = max(range(len(scores)), key=lambda i: float(scores[i]))
        return faces[best_i], float(scores[best_i]), scores

    run_start = 0
    while run_start < len(observations):
        cur_crop = observations[run_start].get("crop_pixels")
        if not cur_crop or observations[run_start].get("pane_crops"):
            run_start += 1
            continue
        run_end = run_start + 1
        while (
            run_end < len(observations)
            and not observations[run_end].get("pane_crops")
            and observations[run_end].get("crop_pixels") == cur_crop
        ):
            run_end += 1
        run_dur = float(observations[run_end - 1]["end"]) - float(observations[run_start]["start"])
        if run_dur > max_silent_s:
            for row in observations[run_start:run_end]:
                act = _active_face_for_row(row)
                if act is None:
                    continue
                best_face, best_score, all_scores = act
                if best_score <= 0.02:
                    continue
                faces = row.get("faces") or []
                in_cur = [
                    float(all_scores[i])
                    for i, f in enumerate(faces)
                    if contains_faces(cur_crop, [f], margin=.05, source_width=width)
                ]
                cur_max = max(in_cur, default=0.0)
                if not contains_faces(cur_crop, [best_face], margin=.05, source_width=width) and best_score > cur_max * 1.35 + 0.02:
                    new_crop = crop_for_face(best_face, width, height, min_height_ratio=0.45)
                    if new_crop and contains_faces(new_crop, [best_face], margin=.05, source_width=width):
                        row.update(crop_pixels=new_crop, tracked_faces=[best_face], recovery="ACTIVE_SPEAKER_OVERRIDE")
        run_start = run_end


def _consolidate_crops_to_limit(observations, width, height, *, max_crops=6, min_height_ratio=0.55, headroom_ratio=0.16):
    """Merge geometrically closest active-speaker crops when unique count exceeds max_crops."""
    def _grouped():
        groups = {}
        for row in observations:
            crop = row.get("crop_pixels")
            if crop and not row.get("pane_crops"):
                groups.setdefault(tuple(crop), []).append(row)
        return groups

    while True:
        groups = _grouped()
        if len(groups) <= max_crops:
            break
        keys = list(groups.keys())
        pairs = sorted(
            ((abs((a[0] + a[2] / 2) - (b[0] + b[2] / 2)) + abs((a[1] + a[3] / 2) - (b[1] + b[3] / 2)), a, b)
             for idx, a in enumerate(keys) for b in keys[idx + 1:]),
            key=lambda item: item[0],
        )
        merged_any = False
        for _, key_a, key_b in pairs:
            combined_rows = [*groups[key_a], *groups[key_b]]
            faces = [face for row in combined_rows for face in row.get("tracked_faces", [])]
            if not faces:
                continue
            left = min(f[0] for f in faces)
            top = min(f[1] for f in faces)
            right = max(f[0] + f[2] for f in faces)
            bottom = max(f[1] + f[3] for f in faces)
            merged_crop = None
            if headroom_ratio >= 0.24:
                med_cx = _median([f[0] + f[2] / 2 for f in faces])
                med_cy = _median([f[1] + f[3] / 2 for f in faces])
                med_w = _median([f[2] for f in faces])
                med_h = _median([f[3] for f in faces])
                tight_cand = crop_for_face(
                    (med_cx - med_w / 2, med_cy - med_h / 2, med_w, med_h), width, height,
                    min_height_ratio=min_height_ratio, headroom_ratio=headroom_ratio,
                )
                if tight_cand and contains_faces(tight_cand, faces, margin=.05, source_width=width):
                    merged_crop = tight_cand
            if merged_crop is None:
                merged_crop = crop_for_face(
                    (left, top, right - left, bottom - top), width, height,
                    min_height_ratio=min_height_ratio, headroom_ratio=headroom_ratio,
                )
            if merged_crop and contains_faces(merged_crop, faces, margin=.05, source_width=width):
                for row in combined_rows:
                    row["crop_pixels"] = merged_crop
                merged_any = True
                break
        if not merged_any:
            break


def _coalesce_contiguous_shots(shots):
    """Merge contiguous shots with identical solo crops or stacked pane compositions."""
    merged = []
    for shot in shots:
        prev = merged[-1] if merged else None
        same_comp = False
        if prev is not None and abs(prev["end"] - shot["start"]) <= 0.001:
            if "pane_crops" in prev or "pane_crops" in shot:
                same_comp = prev.get("pane_crops") == shot.get("pane_crops")
            else:
                same_comp = prev.get("crop_pixels") is not None and prev.get("crop_pixels") == shot.get("crop_pixels")
        if same_comp:
            merged[-1] = {**prev, "end": shot["end"]}
        else:
            merged.append(dict(shot))
    return merged


def _cap_shots_to_limit(shots, *, max_shots=24):
    """Absorb shortest shots into longer adjacent neighbors until len(shots) <= max_shots."""
    result = _coalesce_contiguous_shots(shots)
    while len(result) > max_shots:
        shortest_idx = min(range(len(result)), key=lambda idx: result[idx]["end"] - result[idx]["start"])
        cur = result[shortest_idx]
        left = result[shortest_idx - 1] if shortest_idx > 0 else None
        right = result[shortest_idx + 1] if shortest_idx + 1 < len(result) else None
        if left is not None and (right is None or (left["end"] - left["start"]) >= (right["end"] - right["start"])):
            result[shortest_idx - 1] = {**left, "end": cur["end"]}
        elif right is not None:
            result[shortest_idx + 1] = {**right, "start": cur["start"]}
        else:
            break
        result.pop(shortest_idx)
        result = _coalesce_contiguous_shots(result)
    return result


def _smooth_micro_shots(shots, *, min_duration=1.4):
    """Absorb <1.4s non-stack micro-flicker shots into the longer adjacent neighbor."""
    result = _coalesce_contiguous_shots(shots)
    while len(result) > 1:
        micro = [
            (float(s["end"]) - float(s["start"]), idx)
            for idx, s in enumerate(result)
            if not s.get("pane_crops") and (float(s["end"]) - float(s["start"])) < min_duration
        ]
        if not micro:
            break
        _, shortest_idx = min(micro)
        cur = result[shortest_idx]
        left = result[shortest_idx - 1] if shortest_idx > 0 else None
        right = result[shortest_idx + 1] if shortest_idx + 1 < len(result) else None
        if left is not None and (right is None or (left["end"] - left["start"]) >= (right["end"] - right["start"])):
            result[shortest_idx - 1] = {**left, "end": cur["end"]}
        elif right is not None:
            result[shortest_idx + 1] = {**right, "start": cur["start"]}
        else:
            break
        result.pop(shortest_idx)
        result = _coalesce_contiguous_shots(result)
    return result


def _lead_speaker_switch_cuts(shots, width, *, lead_s=0.20, min_duration=1.4):
    """Lead solo active-speaker switch cuts by 0.20s so cuts feel anticipated without shrinking below min_duration."""
    if not shots or len(shots) < 2 or lead_s <= 0:
        return shots
    adjusted = [dict(s) for s in shots]
    for idx in range(1, len(adjusted)):
        prev_s = adjusted[idx - 1]
        cur_s = adjusted[idx]
        if prev_s.get("pane_crops") or cur_s.get("pane_crops"):
            continue
        pc = prev_s.get("crop_pixels")
        cc = cur_s.get("crop_pixels")
        if not pc or not cc or abs(float(prev_s["end"]) - float(cur_s["start"])) > 0.002:
            continue
        prev_cx = float(pc[0]) + float(pc[2]) * 0.5
        cur_cx = float(cc[0]) + float(cc[2]) * 0.5
        if abs(cur_cx - prev_cx) < float(width) * 0.12:
            continue
        new_boundary = round(float(cur_s["start"]) - float(lead_s), 3)
        if (
            new_boundary > float(prev_s["start"]) + float(min_duration)
            and float(cur_s["end"]) - new_boundary >= float(min_duration)
        ):
            prev_s["end"] = new_boundary
            cur_s["start"] = new_boundary
    return adjusted


def _coalesce_solo_shots(shots):
    """Backward-compatible solo coalescer alias."""
    return _coalesce_contiguous_shots(shots)


def _recover_active_broll_and_gaps(observations, width, height):
    """Opt-in recovery for brief cutaways and zero-face B-roll inserts in mostly face-tracked clips."""
    total_dur = sum(max(0.0, o["end"] - o["start"]) for o in observations)
    resolved_dur = sum(
        max(0.0, o["end"] - o["start"])
        for o in observations
        if o.get("crop_pixels") or o.get("pane_crops")
    )
    if total_dur <= 0 or (resolved_dur / total_dur) < 0.65:
        return observations
    units = min(width // 18, height // 32)
    cw, ch = units * 18, units * 32
    center_crop = [int((width - cw) / 2) // 2 * 2, int((height - ch) / 2) // 2 * 2, cw, ch]

    def _copy_composition(dst, src, reason):
        if src.get("pane_crops"):
            dst.update(pane_crops=src["pane_crops"], recovery=reason)
        elif src.get("crop_pixels"):
            dst.update(crop_pixels=src["crop_pixels"], tracked_faces=src.get("tracked_faces", []), recovery=reason)

    for index, row in enumerate(observations):
        if row.get("crop_pixels") or row.get("pane_crops"):
            continue
        samples = row.get("face_samples") or []
        frame_faces, _ = _extract_row_candidate_faces(row, height)
        tracks = _stable_tracks(samples)
        if tracks:
            r_faces = row.get("faces") or []
            r_scores = row.get("mouth_scores") or []

            def _trk_key(tr):
                med_h = _median([f[3] for f in tr])
                m_sc = 0.0
                if r_faces and len(r_faces) == len(r_scores):
                    ref_f = tr[2]
                    best_fi = min(range(len(r_faces)), key=lambda i: abs(r_faces[i][0] - ref_f[0]) + abs(r_faces[i][1] - ref_f[1]))
                    if abs(r_faces[best_fi][0] - ref_f[0]) <= max(20.0, ref_f[2] * 0.45):
                        m_sc = float(r_scores[best_fi])
                return (m_sc if m_sc >= 0.15 else 0.0, med_h)

            best_track = max(tracks, key=_trk_key)
            left = min(f[0] for f in best_track)
            top = min(f[1] for f in best_track)
            right = max(f[0] + f[2] for f in best_track)
            bottom = max(f[1] + f[3] for f in best_track)
            crop = crop_for_face((left, top, right - left, bottom - top), width, height, min_height_ratio=0.55)
            if crop and contains_faces(crop, best_track, margin=.05, source_width=width):
                row.update(crop_pixels=crop, tracked_faces=best_track, recovery="STABLE_SINGLE_FALLBACK")
                continue
        if frame_faces:
            best_face, _ = _pick_active_speaker_face(row, width, height)
            if best_face is not None:
                crop = _portrait_crop_for_box(best_face, width, height, min_height_ratio=0.42)
                if crop and contains_faces(crop, [best_face], margin=.02, source_width=width):
                    row.update(crop_pixels=crop, tracked_faces=[best_face], recovery="WIDE_RAW_FACE_RECOVERY")
                    continue
        same_scene = [
            (abs(other_idx - index), other_idx > index, observations[other_idx])
            for other_idx in range(len(observations))
            if other_idx != index
            and observations[other_idx].get("scene_id") == row.get("scene_id")
            and (observations[other_idx].get("crop_pixels") or observations[other_idx].get("pane_crops"))
        ]
        if same_scene:
            same_scene.sort(key=lambda item: (item[0], item[1]))
            cand_src = same_scene[0][2]
            cand_crop = cand_src.get("crop_pixels")
            skip_bad_neighbor = bool(
                frame_faces and cand_crop and not cand_src.get("pane_crops")
                and not _crop_contains_any_face(cand_crop, frame_faces, width)
            )
            if not skip_bad_neighbor:
                _copy_composition(row, cand_src, "SAME_SCENE_CONTINUITY")
                continue
        if row["end"] - row["start"] < 1.0:
            adjacent = [
                observations[adj_idx]
                for adj_idx in (index - 1, index + 1)
                if 0 <= adj_idx < len(observations)
                and (observations[adj_idx].get("crop_pixels") or observations[adj_idx].get("pane_crops"))
            ]
            if adjacent:
                cand_adj = adjacent[0]
                if not (frame_faces and cand_adj.get("crop_pixels") and not cand_adj.get("pane_crops") and not _crop_contains_any_face(cand_adj["crop_pixels"], frame_faces, width)):
                    _copy_composition(row, cand_adj, "BRIEF_TRANSITION_CONTINUITY")
                    continue
        if frame_faces:
            best_face, _ = _pick_active_speaker_face(row, width, height)
            if best_face is not None:
                row.update(
                    crop_pixels=_portrait_crop_for_box(best_face, width, height, min_height_ratio=0.45),
                    tracked_faces=[best_face],
                    recovery="ACTIVE_FACE_GAP_RECOVERY",
                )
                continue
        row.update(crop_pixels=center_crop, recovery="BROLL_CENTER_PORTRAIT")
    return observations


def _filter_relative_prominence(boxes, excluded, source_height):
    if not boxes:
        return boxes, excluded
    max_fh = max(b[3] for b in boxes)
    minimum = max(source_height * .055, max_fh * .42)
    kept = [box for box in boxes if box[3] >= minimum]
    extra = [box for box in boxes if box[3] < minimum]
    if len(kept) >= 2:
        normal_headroom = [box for box in kept if box[1] >= source_height * .04]
        top_border = [box for box in kept if box[1] < source_height * .04]
        if normal_headroom and top_border:
            kept = normal_headroom
            extra = [*extra, *top_border]
    return kept, [*excluded, *extra]


def speaker_crop(faces, scores, width, height, *, min_height_ratio=0.0):
    """Require a distinct moving mouth and keep its entire face in the crop."""
    ranked = sorted(zip(scores, faces), key=lambda row: row[0], reverse=True)
    if not 1 <= len(faces) <= 3:
        return None
    if not ranked or ranked[0][0] < 1.5:
        return None
    score, face = ranked[0]
    if len(ranked) > 1 and score < max(1.5, ranked[1][0]) * 1.35:
        return None
    return crop_for_face(face, width, height, min_height_ratio=min_height_ratio)


def crop_for_face(face, width, height, *, min_height_ratio=0.0, headroom_ratio=0.16):
    x, y, fw, fh = face
    min_units = math.ceil(height * min_height_ratio / 32) if min_height_ratio > 0 else 4
    units = max(4, min_units, math.ceil(fh * 3 / 32), math.ceil(fw / (.88 * 18)))
    units = min(units, width // 18, height // 32)
    cw, ch = units * 18, units * 32
    left = int(min(max(0, x + fw / 2 - cw / 2), width - cw)) // 2 * 2
    top = int(min(max(0, y - ch * headroom_ratio), height - ch)) // 2 * 2
    if not (left <= x and x + fw <= left + cw and top <= y and y + fh <= top + ch):
        return None
    return [left, top, cw, ch]


def _canonical_shot_crop(rows, width, height, *, min_height_ratio=0.0, headroom_ratio=0.16):
    faces = [face for row in rows for face in row.get("tracked_faces", [])]
    if not faces:
        return None
    if headroom_ratio >= 0.24 and len(faces) > 1:
        med_face = (
            int(_median([f[0] for f in faces])),
            int(_median([f[1] for f in faces])),
            int(_median([f[2] for f in faces])),
            int(_median([f[3] for f in faces])),
        )
        med_crop = crop_for_face(med_face, width, height,
                                 min_height_ratio=min_height_ratio, headroom_ratio=headroom_ratio)
        if med_crop and contains_faces(med_crop, faces, margin=.05):
            return med_crop
    left = min(face[0] for face in faces)
    top = min(face[1] for face in faces)
    right = max(face[0] + face[2] for face in faces)
    bottom = max(face[1] + face[3] for face in faces)
    crop = crop_for_face((left, top, right - left, bottom - top), width, height,
                         min_height_ratio=min_height_ratio, headroom_ratio=headroom_ratio)
    return crop if contains_faces(crop, faces, margin=.05) else None


def _compatible_shot_rows(rows, width):
    if not rows:
        return False
    track_counts = {len(row.get("tracked_faces", [])) for row in rows}
    if len(track_counts) != 1 or 0 in track_counts:
        return False
    centers, heights = [], []
    for row in rows:
        faces = row["tracked_faces"]
        centers.append(_median([x + fw / 2 for x, _, fw, _ in faces]))
        heights.extend(fh for _, _, _, fh in faces)
    return (max(centers) - min(centers) <= width * .08
            and min(heights) > 0 and max(heights) / min(heights) <= 1.25)


def lock_shot_crops(observations, width, height, *, min_height_ratio=0.0, headroom_ratio=0.16):
    """Reuse a fully containing crop for geometrically returning camera views."""
    groups = []
    for row in observations:
        if not row["crop_pixels"] or not row.get("tracked_faces"):
            continue
        faces = row["tracked_faces"]
        center = sum(x + fw / 2 for x, _, fw, _ in faces) / len(faces)
        tolerance = min(width * .12, min(face[2] for face in faces))
        group = next((g for g in groups if g["scene_id"] == row["scene_id"]
                      and abs(g["center"] - center) <= tolerance), None)
        if group is None:
            group = {"scene_id": row["scene_id"], "center": center, "rows": [], "faces": []}
            groups.append(group)
        group["rows"].append(row)
        group["faces"].extend(faces)

    # Merge groups from different scene IDs only when their source-space
    # composition matches and one crop contains every sampled face.
    merged = []
    for group in groups:
        placed = False
        for candidate in merged:
            if candidate["scene_id"] == group["scene_id"]:
                continue
            combined_rows = [*candidate["rows"], *group["rows"]]
            if (_compatible_shot_rows(combined_rows, width)
                    and _canonical_shot_crop(combined_rows, width, height,
                                             min_height_ratio=min_height_ratio, headroom_ratio=headroom_ratio)):
                candidate["rows"] = combined_rows
                candidate["faces"].extend(group["faces"])
                candidate["scene_ids"].add(group["scene_id"])
                placed = True
                break
        if not placed:
            group["scene_ids"] = {group["scene_id"]}
            merged.append(group)

    for group in merged:
        crop = _canonical_shot_crop(group["rows"], width, height,
                                    min_height_ratio=min_height_ratio, headroom_ratio=headroom_ratio)
        if crop:
            for row in group["rows"]:
                row["crop_pixels"] = crop
                row["canonical_track_center"] = group["center"]


def _is_frontal_face(box, pts):
    """True when YuNet 5-point landmarks indicate eyes & nose are facing camera (or landmarks absent)."""
    if not pts or len(pts) < 10:
        return True
    fw = float(box[2]) if len(box) >= 4 else 0.0
    if fw <= 0:
        return False
    rx, lx, nx = float(pts[0]), float(pts[2]), float(pts[4])
    eye_span = abs(lx - rx)
    lo, hi = min(rx, lx), max(rx, lx)
    return eye_span >= fw * 0.26 and (lo - fw * 0.10) <= nx <= (hi + fw * 0.10)


def _native_portrait_wide_target(row, width, height):
    """Zoom into the active frontal speaker when a native portrait clip cuts to a wide shot."""
    upper_y = height * 0.58
    raw_all = [
        [d for d in (sample or []) if int(d["bbox"][1]) < upper_y]
        for sample in (row.get("raw_detections") or [])
    ]
    raw = [sample for sample in raw_all if sample]
    max_fh = max((int(d["bbox"][3]) for sample in raw for d in sample), default=0)
    if max_fh == 0 or max_fh >= height * 0.16:
        return None, []
    mid_raw = raw_all[2] if len(raw_all) >= 3 and raw_all[2] else raw[0]
    fg_mid = [d for d in mid_raw if int(d["bbox"][3]) >= height * 0.05]
    best = None
    raw_faces = row.get("faces") or []
    raw_scores = row.get("mouth_scores") or []
    raw_lms = row.get("face_landmarks") or []
    kept_idx = [i for i, f in enumerate(raw_faces) if int(f[1]) < upper_y]
    faces = [raw_faces[i] for i in kept_idx]
    scores = [raw_scores[i] for i in kept_idx] if len(raw_scores) == len(raw_faces) else []
    face_lms = [raw_lms[i] for i in kept_idx] if len(raw_lms) == len(raw_faces) else []

    def _pts_for_face(box, idx=None):
        if idx is not None and idx < len(face_lms) and face_lms[idx]:
            return face_lms[idx]
        tbox = tuple(int(v) for v in box)
        for d in mid_raw:
            if tuple(int(v) for v in d.get("bbox", ())) == tbox and d.get("landmarks"):
                return d["landmarks"]
        return None

    frontal_faces = [
        (i, tuple(int(v) for v in f), scores[i] if i < len(scores) else 0.0)
        for i, f in enumerate(faces)
        if _is_frontal_face(f, _pts_for_face(f, i))
    ]
    all_faces_indexed = [
        (i, tuple(int(v) for v in f), scores[i] if i < len(scores) else 0.0)
        for i, f in enumerate(faces)
    ]
    cand_faces = frontal_faces or all_faces_indexed

    if len(fg_mid) >= 4:
        if cand_faces and len(faces) == len(scores):
            ranked = sorted(cand_faces, key=lambda item: item[2], reverse=True)
            if ranked[0][2] >= 3.0 and (len(ranked) == 1 or ranked[0][2] >= max(3.0, ranked[1][2]) * 1.5):
                cand_box = ranked[0][1]
                if cand_box[1] >= height * 0.20:
                    best = cand_box
        if best is None:
            return None, []
    else:
        if cand_faces and len(faces) == len(scores):
            ranked = sorted(cand_faces, key=lambda item: item[2], reverse=True)
            if ranked[0][2] >= 1.5 and (len(ranked) == 1 or ranked[0][2] >= max(1.5, ranked[1][2]) * 1.35):
                best = ranked[0][1]
        if best is None and cand_faces:
            live_boxes = [box for _, box, _ in cand_faces]
            upper_live = [b for b in live_boxes if b[1] < height * 0.62]
            best = max(upper_live or live_boxes, key=lambda b: b[3])
        if best is None:
            pool = fg_mid or mid_raw
            frontal_pool = [d for d in pool if _is_frontal_face(d["bbox"], d.get("landmarks"))]
            pool_to_use = frontal_pool or pool
            upper_pool = [d for d in pool_to_use if int(d["bbox"][1]) < height * 0.62]
            best_det = max(
                upper_pool or pool_to_use,
                key=lambda d: (float(d.get("score", 0.0)), int(d["bbox"][3])),
            )
            best = tuple(int(v) for v in best_det["bbox"])
    crop = crop_for_face(best, width, height, min_height_ratio=0.32, headroom_ratio=0.20)
    if crop is None:
        return None, []
    matched = [
        tuple(int(v) for v in min(
            sample,
            key=lambda d: abs(d["bbox"][0] - best[0]) + abs(d["bbox"][1] - best[1]),
        )["bbox"])
        for sample in raw
    ]
    contained = [face for face in matched if contains_faces(crop, [face], margin=.05, source_width=width)]
    return crop, (contained or [best])


def _native_portrait_desk_free_crop(row, width, height):
    """Trim the bottom studio desk-prop strip on native portrait close-ups when opted in."""
    upper = [
        tuple(int(v) for v in face)
        for sample in (row.get("face_samples") or [])
        for face in sample
        if int(face[1]) < height * 0.55 and int(face[3]) >= height * 0.15
    ]
    if not upper:
        return None, []
    min_x1 = min(f[0] for f in upper)
    min_y1 = min(f[1] for f in upper)
    max_x2 = max(f[0] + f[2] for f in upper)
    max_fh = max(f[3] for f in upper)
    if max_x2 - min_x1 > width * 0.72 or max_fh > height * 0.40:
        return None, []
    units = min(width // 18, height // 32, max(4, math.floor(height * 0.62 / 32)))
    cw, ch = units * 18, units * 32
    if cw >= width or ch >= height:
        return None, []
    cx = (min_x1 + max_x2) / 2
    left = int(min(max(0, cx - cw / 2), width - cw)) // 2 * 2
    max_top = max(0, int(height * 0.62) - ch) if ch <= int(height * 0.62) else 0
    top = int(min(max(0, min_y1 - ch * 0.16), max_top)) // 2 * 2
    crop = [left, top, cw, ch]
    if not contains_faces(crop, upper, margin=.05, source_width=width):
        units = min(width // 18, height // 32, max(4, math.floor(height * 0.68 / 32)))
        cw, ch = units * 18, units * 32
        if cw >= width or ch >= height:
            return None, []
        left = int(min(max(0, cx - cw / 2), width - cw)) // 2 * 2
        max_top = max(0, int(height * 0.68) - ch) if ch <= int(height * 0.68) else 0
        top = int(min(max(0, min_y1 - ch * 0.16), max_top)) // 2 * 2
        crop = [left, top, cw, ch]
        if not contains_faces(crop, upper, margin=.05, source_width=width):
            return None, []
    return crop, upper


def _consolidate_desk_free_rows(rows, width, height, *, max_crops=2):
    """Consolidate desk-free close-up intervals without re-exposing the bottom desk shelf."""
    if not rows:
        return
    groups = []
    for row in rows:
        crop = row.get("crop_pixels")
        faces = row.get("tracked_faces") or []
        if not crop or not faces:
            continue
        cx = crop[0] + crop[2] / 2
        match = next(
            (g for g in groups if abs((g["crop"][0] + g["crop"][2] / 2) - cx) <= width * 0.12),
            None,
        )
        if match is not None:
            match["rows"].append(row)
            match["faces"].extend(faces)
        else:
            groups.append({"crop": list(crop), "rows": [row], "faces": list(faces)})
    while len(groups) > max_crops:
        groups.sort(key=lambda g: len(g["rows"]))
        smallest = groups.pop(0)
        scx = smallest["crop"][0] + smallest["crop"][2] / 2
        target = min(groups, key=lambda g: abs((g["crop"][0] + g["crop"][2] / 2) - scx))
        target["rows"].extend(smallest["rows"])
        target["faces"].extend(smallest["faces"])
    base_units = min(width // 18, height // 32, max(4, math.floor(height * 0.62 / 32)))
    mid_units = min(width // 18, height // 32, max(4, math.floor(height * 0.68 / 32)))
    max_units = min(width // 18, height // 32)
    unit_steps = sorted({u for u in (base_units, mid_units, *range(mid_units, max_units, 2), max_units)})
    for group in groups:
        faces = group["faces"]
        min_x1 = min(f[0] for f in faces)
        min_y1 = min(f[1] for f in faces)
        max_x2 = max(f[0] + f[2] for f in faces)
        cx = (min_x1 + max_x2) / 2
        chosen = None
        for units in unit_steps:
            cw, ch = units * 18, units * 32
            left = int(min(max(0, cx - cw / 2), width - cw)) // 2 * 2
            max_top = (
                max(0, int(height * 0.62) - ch) if ch <= int(height * 0.62)
                else max(0, int(height * 0.68) - ch) if ch <= int(height * 0.68)
                else (0 if ch <= int(height * 0.74) else max(0, height - ch))
            )
            top = int(min(max(0, min_y1 - ch * 0.16), max_top)) // 2 * 2
            cand = [left, top, cw, ch]
            if contains_faces(cand, faces, margin=.05, source_width=width):
                chosen = cand
                break
        if chosen is None:
            chosen = [0, 0, width, height]
        for row in group["rows"]:
            row["crop_pixels"] = chosen


def _compute_caption_safe_y_ratio(observations):
    """Compute a face-safe caption vertical anchor ratio (0.61..0.73) from cropped face bottoms."""
    bottoms = []
    for row in observations:
        crop = row.get("crop_pixels")
        faces = row.get("tracked_faces") or []
        if not crop or len(crop) < 4 or crop[3] <= 0 or not faces:
            continue
        cy, ch = float(crop[1]), float(crop[3])
        for face in faces:
            if len(face) >= 4 and face[3] > 0:
                rel_bottom = (float(face[1]) + float(face[3]) - cy) / ch
                if 0.15 <= rel_bottom <= 0.95:
                    bottoms.append(rel_bottom)
    if not bottoms:
        return None
    bottoms.sort()
    p75 = bottoms[int((len(bottoms) - 1) * 0.75)]
    return round(min(0.73, max(0.61, p75 + 0.08)), 3)


def detect_native_portrait_vertical_tile_band(frame_bgr):
    """Return (y1, y2) of the cleanest middle tile when a portrait frame 3x-stacks wide panels."""
    import cv2
    import numpy as np

    if frame_bgr is None or not hasattr(frame_bgr, "shape") or len(frame_bgr.shape) < 2:
        return None
    h, w = int(frame_bgr.shape[0]), int(frame_bgr.shape[1])
    if h <= w or h < 200 or w < 100:
        return None
    dw, dh = 135, 240
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY) if len(frame_bgr.shape) == 3 else frame_bgr
    small = cv2.resize(gray, (dw, dh), interpolation=cv2.INTER_AREA).astype(np.float32)

    row_std = small.std(axis=1)
    row_mean = small.mean(axis=1)
    min_div_run = max(4, int(round(0.02 * dh)))
    interior_lo = int(round(0.15 * dh))
    interior_hi = int(round(0.85 * dh))

    def _find_runs(mask):
        runs = []
        run_s = None
        for idx in range(dh):
            if mask[idx]:
                if run_s is None:
                    run_s = idx
            elif run_s is not None:
                if (idx - run_s) >= min_div_run:
                    runs.append((run_s, idx - 1))
                run_s = None
        if run_s is not None and (dh - run_s) >= min_div_run:
            runs.append((run_s, dh - 1))
        return runs

    white_runs = _find_runs((row_std < 12.0) & (row_mean > 232.0))
    black_runs = _find_runs((row_std < 12.0) & (row_mean < 16.0))
    if sum(1 for ds, de in white_runs if de >= interior_lo and ds <= interior_hi) >= 2:
        div_runs = white_runs
    elif sum(1 for ds, de in black_runs if de >= interior_lo and ds <= interior_hi) >= 2:
        div_runs = black_runs
    else:
        div_runs = white_runs + black_runs

    # Build content spans strictly outside detected horizontal divider runs
    blocked = [False] * dh
    for ds, de in div_runs:
        for idx in range(ds, de + 1):
            blocked[idx] = True
    content_bands = []
    band_s = None
    min_band_h = int(round(0.18 * dh))
    max_band_h = int(round(0.55 * dh))
    for idx in range(dh):
        if not blocked[idx]:
            if band_s is None:
                band_s = idx
        elif band_s is not None:
            bh = idx - band_s
            if min_band_h <= bh <= max_band_h:
                content_bands.append((band_s, idx - 1))
            band_s = None
    if band_s is not None:
        bh = dh - band_s
        if min_band_h <= bh <= max_band_h:
            content_bands.append((band_s, dh - 1))

    interior_divs = sum(1 for ds, de in div_runs if de >= interior_lo and ds <= interior_hi)

    if len(content_bands) >= 2:
        has_dup_bands = False
        if interior_divs < 2:
            for i_a in range(len(content_bands)):
                bs_a, be_a = content_bands[i_a]
                ha = be_a - bs_a + 1
                patch_a = cv2.resize(small[bs_a : be_a + 1, :], (96, 48), interpolation=cv2.INTER_AREA)
                if float(patch_a.std()) < 8.0:
                    continue
                for i_b in range(i_a + 1, len(content_bands)):
                    bs_b, be_b = content_bands[i_b]
                    hb = be_b - bs_b + 1
                    if max(ha, hb) / float(max(1, min(ha, hb))) > 1.35:
                        continue
                    patch_b = cv2.resize(small[bs_b : be_b + 1, :], (96, 48), interpolation=cv2.INTER_AREA)
                    if float(patch_b.std()) < 8.0:
                        continue
                    res = cv2.matchTemplate(patch_b, patch_a, cv2.TM_CCOEFF_NORMED)
                    _, sim, _, _ = cv2.minMaxLoc(res)
                    if float(sim) >= 0.65:
                        has_dup_bands = True
                        break
                if has_dup_bands:
                    break
        if interior_divs >= 2 or has_dup_bands:
            if len(content_bands) >= 3:
                chosen = content_bands[len(content_bands) // 2]
            else:
                chosen = min(
                    content_bands,
                    key=lambda b: (abs(((b[0] + b[1]) * 0.5) - (dh * 0.5)), -(b[1] - b[0])),
                )
            y1 = max(0, int(round((chosen[0] / float(dh)) * h)))
            y2 = min(h, int(round(((chosen[1] + 1) / float(dh)) * h)))
            if (y2 - y1) >= int(round(0.18 * h)):
                return (y1, y2)

    # Method B: No-divider 3x vertical duplicate stack (upper third vs middle third)
    t_h = dh // 3
    top_third = small[0:t_h, :]
    mid_win = small[max(0, t_h - 4) : min(dh, 2 * t_h + 4), :]
    vdiff_std = float(np.std(np.diff(small, axis=0)))
    if (
        vdiff_std >= 2.0
        and float(top_third.std()) >= 8.0
        and float(mid_win.std()) >= 8.0
        and mid_win.shape[0] >= top_third.shape[0]
    ):
        res_dup = cv2.matchTemplate(mid_win, top_third, cv2.TM_CCOEFF_NORMED)
        _, dup_peak, _, max_loc = cv2.minMaxLoc(res_dup)
        if float(dup_peak) >= 0.78:
            matched_mid = mid_win[max_loc[1] : max_loc[1] + t_h, :]
            if matched_mid.shape == top_third.shape and float(np.mean(np.abs(matched_mid - top_third))) <= 22.0:
                return (h // 3, (2 * h) // 3)
    return None


def _detile_native_portrait_row(row, width, height):
    """If a native portrait row has a detected vertical tile band, crop 9:16 strictly inside it."""
    band = row.pop("_vertical_tile_band", None)
    if not band or len(band) != 2:
        return False
    by1, by2 = max(0, int(band[0])), min(height, int(band[1]))
    if (by2 - by1) < 64:
        return False
    filtered_samples = [
        [face for face in sample if len(face) >= 4 and by1 <= (face[1] + face[3] * 0.5) <= by2]
        for sample in (row.get("face_samples") or [])
    ]
    band_row = dict(row)
    band_row["face_samples"] = filtered_samples
    band_row["faces"] = filtered_samples[len(filtered_samples) // 2] if filtered_samples else []
    band_faces = [face for sample in filtered_samples for face in sample]
    picked_face = None
    if band_faces:
        picked_face, _ = _pick_active_speaker_face(band_row, width, height)
        if picked_face is None:
            picked_face = band_faces[0]
    ch = ((by2 - by1) // 2) * 2
    cw = (int(round(ch * 9.0 / 16.0)) // 2) * 2
    if cw > width:
        cw = (width // 2) * 2
        ch = (int(round(cw * 16.0 / 9.0)) // 2) * 2
    if cw < 64 or ch < 64 or ch > (by2 - by1):
        return False
    face_cx = (float(picked_face[0]) + float(picked_face[2]) * 0.5) if picked_face is not None else (width * 0.5)
    cx0 = int(round(min(max(0.0, face_cx - cw * 0.5), float(max(0, width - cw))))) // 2 * 2
    cy0 = (by1 // 2) * 2
    if cy0 + ch > by2:
        cy0 = max(0, ((by2 - ch) // 2) * 2)
    row.update(
        crop_pixels=[cx0, cy0, cw, ch],
        tracked_faces=[picked_face] if picked_face is not None else [],
        recovery="NATIVE_PORTRAIT_DETILED_SPEAKER",
    )
    return True


def plan_speaker_camera(media, start, end, word_edges, source_sha, receipt_path):
    import cv2
    from PIL import Image
    from .klippingsa_face_detection import create_detector, detect_faces, foreground_faces, landmark_mouth_motion

    if file_sha(Path(media)) != source_sha:
        raise ValueError("Camera planner source hash mismatch")
    duration = end - start
    if duration < .25 or start < 0:
        write_json(receipt_path, {"status": "HOLD", "source_sha256": source_sha,
                                 "reason": "Invalid source geometry or camera interval"})
        return None
    cache_key, cache_path = _failure_cache_paths(receipt_path, source_sha, start, end, word_edges)
    if _failure_cache_enabled() and cache_path.is_file():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            if (cached.get("cache_key") == cache_key
                    and cached.get("failure_code") in _DETERMINISTIC_COUNT_FAILURES
                    and isinstance(cached.get("receipt"), dict)):
                receipt = dict(cached["receipt"])
                receipt["failure_cache_hit"] = True
                receipt["failure_cache_key"] = cache_key
                write_json(receipt_path, receipt)
                return None
        except (OSError, ValueError, TypeError):
            pass
    camera = cv2.VideoCapture(str(media))
    width, height = (int(camera.get(key)) for key in (cv2.CAP_PROP_FRAME_WIDTH, cv2.CAP_PROP_FRAME_HEIGHT))
    if min(width, height) < 128:
        camera.release()
        write_json(receipt_path, {"status": "HOLD", "source_sha256": source_sha,
                                 "reason": "Invalid source geometry or camera interval"})
        return None
    try:
        scene_cuts = detect_camera_cuts(media, start, end)
        intervals = camera_intervals(start, end, word_edges, scene_cuts)
    except Exception:
        camera.release()
        raise
    try:
        detector = create_detector()
    except Exception:
        camera.release()
        raise
    observations = []
    batch_reader = (_SequentialFrameReader(camera)
                    if os.environ.get("SA_BOT_KLIPPINGSA_FRAMING_BATCH_DECODE") == "1" else None)
    active_framing = os.environ.get("SA_BOT_KLIPPINGSA_ACTIVE_SPEAKER_FRAMING") == "1"
    native_portrait = (os.environ.get("SA_BOT_KLIPPINGSA_NATIVE_PORTRAIT_PASSTHROUGH") == "1"
                       and width >= 720 and height >= 1280 and width % 2 == 0 and height % 2 == 0
                       and abs(width / height - 9 / 16) <= 0.002)
    fail_fast_failure = None
    try:
        for interval_index, (a, b) in enumerate(intervals):
            frames, detections, landmarks, raw_detections, excluded_detections, sample_pts = [], [], [], [], [], []
            motion_shift = min(.12, max(0, (b - a) / 2 - .02))
            frame_batch = {}
            if batch_reader is not None:
                targets = [start + a + (b - a) * f for f in (.05, .25, .5, .75, .95)]
                targets += [start + (a + b) / 2 + shift for shift in (-motion_shift, motion_shift)]
                for target in sorted(set(targets)):
                    frame_batch[target] = batch_reader.read(target, start + a, start + b)
            def read_sample(target):
                return (frame_batch[target] if batch_reader is not None else
                        read_interval_frame(camera, target, start + a, start + b))
            # Check both crop edges and the interior of each camera interval.
            row_tile_band = None
            for fraction in (.05, .25, .5, .75, .95):
                ok, frame, pts = read_sample(start + a + (b - a) * fraction)
                if not ok:
                    break
                if native_portrait and row_tile_band is None and abs(fraction - 0.5) < 0.01:
                    row_tile_band = detect_native_portrait_vertical_tile_band(frame)
                sample_pts.append(pts)
                boxes, points, confidences = detect_faces(detector, frame, include_scores=True)
                raw_detections.append([{"bbox": list(box), "score": confidences[box], "landmarks": points.get(box)} for box in boxes])
                boxes, excluded = foreground_faces(boxes, height)
                if active_framing and not native_portrait:
                    boxes, excluded = _filter_relative_prominence(boxes, excluded, height)
                excluded_detections.append([{"bbox": list(box), "score": confidences[box],
                    "reason": "TOO_SMALL_FOR_FOREGROUND_FRAMING"} for box in excluded])
                detections.append(boxes)
                landmarks.append(points)
                frames.append(Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)))
            scores, faces = [], detections[2] if len(detections) == 5 else []
            coarse_row = {"crop_pixels": None, "face_samples": detections}
            coarse_failures = framing_failure_codes(coarse_row)
            if (os.environ.get("SA_BOT_KLIPPINGSA_FRAMING_FAIL_FAST") == "1"
                    and not (native_portrait and active_framing)
                    and any(code in _DETERMINISTIC_COUNT_FAILURES for code in coarse_failures)):
                observation = {"start": a, "end": b, "faces": faces, "mouth_scores": [],
                    "mouth_motion_not_computed_reason": "COARSE_FACE_COUNTS_PROVE_UNUSABLE",
                    "raw_detections": raw_detections, "sample_source_pts": sample_pts,
                    "excluded_too_small": excluded_detections,
                    "raw_detection_counts": [len(sample) for sample in raw_detections],
                    "eligible_foreground_counts": [len(sample) for sample in detections],
                    "face_samples": detections, "crop_pixels": None, "tracked_faces": [],
                    "scene_id": sum(cut <= a + .001 for cut in scene_cuts),
                    "speech_observed": any(start + a <= edge <= start + b for edge in word_edges),
                    "failure_codes": coarse_failures}
                observations.append(observation)
                fail_fast_failure = next(code for code in coarse_failures
                                         if code in _DETERMINISTIC_COUNT_FAILURES)
                break
            motion_frames, motion_faces, motion_landmarks, motion_pts = [], [], [], []
            for shift in (-motion_shift, motion_shift):
                ok, frame, pts = read_sample(start + (a + b) / 2 + shift)
                if not ok:
                    break
                motion_pts.append(pts)
                boxes, points = detect_faces(detector, frame)
                boxes, excluded_m = foreground_faces(boxes, height)
                if active_framing and not native_portrait:
                    boxes, _ = _filter_relative_prominence(boxes, excluded_m, height)
                motion_faces.append(boxes)
                motion_landmarks.append(points)
                motion_frames.append(Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)))
            for face in faces:
                activity = []
                for index in range(len(motion_faces)):
                    match = min(motion_faces[index], key=lambda f: abs(f[0]-face[0]) + abs(f[1]-face[1]), default=None)
                    activity.append(landmark_mouth_motion(frames[2], face, landmarks[2].get(face),
                        motion_frames[index], match, motion_landmarks[index].get(match)) if match else 0)
                sc_val = min(activity) if len(activity) == 2 else 0
                if active_framing and sc_val <= 0.05 and len(activity) == 2 and max(activity) >= 1.8 and len(frames) >= 4 and len(detections) >= 4:
                    m1 = min(detections[1], key=lambda f: abs(f[0]-face[0]) + abs(f[1]-face[1]), default=None)
                    m3 = min(detections[3], key=lambda f: abs(f[0]-face[0]) + abs(f[1]-face[1]), default=None)
                    if m1 and m3:
                        jaw_d = landmark_mouth_motion(frames[1], m1, landmarks[1].get(m1), frames[3], m3, landmarks[3].get(m3))
                        if jaw_d >= 1.2:
                            sc_val = min(max(activity), jaw_d)
                scores.append(sc_val)
            crop = speaker_crop(faces, scores, width, height, min_height_ratio=0.55 if active_framing else 0.0)
            if not valid_face_samples(detections) or b - a < .12:
                crop = None
            tracked = []
            if crop:
                selected = faces[max(range(len(scores)), key=lambda index: scores[index])]
                tracked = [min(sample, key=lambda f: abs(f[0]-selected[0]) + abs(f[1]-selected[1]), default=None)
                           for sample in detections]
                stable = all(face and abs(face[0] - selected[0]) <= selected[2] * .4
                             and abs(face[1] - selected[1]) <= selected[3] * .4 for face in tracked)
                if stable:
                    left = min(face[0] for face in tracked)
                    top = min(face[1] for face in tracked)
                    right = max(face[0] + face[2] for face in tracked)
                    bottom = max(face[1] + face[3] for face in tracked)
                    crop = speaker_crop([(left, top, right - left, bottom - top)], [max(scores)], width, height, min_height_ratio=0.55 if active_framing else 0.0)
                if not stable or not contains_faces(crop, tracked, margin=.05):
                    crop = None
            elif active_framing and b - a >= .12:
                crop, tracked = _active_speaker_crop(faces, scores, detections, width, height)
            observations.append({"start": a, "end": b, "faces": faces, "mouth_scores": scores,
                                 "face_landmarks": [landmarks[2].get(face) for face in faces] if len(landmarks) >= 3 else [],
                                 "motion_sample_source_pts": motion_pts,
                                 "motion_face_counts": [len(v) for v in motion_faces],
                                 "raw_detections": raw_detections,
                                 "sample_source_pts": sample_pts,
                                 "excluded_too_small": excluded_detections,
                                 "raw_detection_counts": [len(sample) for sample in raw_detections],
                                 "eligible_foreground_counts": [len(sample) for sample in detections],
                                 "face_samples": detections, "crop_pixels": crop,
                                 "tracked_faces": tracked if crop else [],
                                 "scene_id": sum(cut <= a + .001 for cut in scene_cuts),
                                 "speech_observed": any(start + a <= edge <= start + b for edge in word_edges),
                                 "_vertical_tile_band": row_tile_band})
    finally:
        camera.release()
    if fail_fast_failure:
        unobserved = [{"start": a, "end": b} for a, b in intervals[len(observations):]]
        failure_counts = dict(Counter(code for row in observations for code in row.get("failure_codes", [])))
        receipt = {"status": "HOLD", "source_sha256": source_sha,
            "source_dimensions": [width, height], "reviewed_source_start": start,
            "reviewed_source_end": end, "method": "local mouth-motion cue; no speaker identity claim",
            "decode_stats": dict(batch_reader.stats) if batch_reader is not None else {"mode": "legacy_seek"},
            "face_detector": "OpenCV YuNet 2023mar, verified local model",
            "scene_cuts": scene_cuts, "observed_interval_count": len(observations),
            "total_interval_count": len(intervals), "unobserved_interval_count": len(unobserved),
            "unobserved_intervals": unobserved, "failure_counts": failure_counts,
            "reason": "COARSE_FACE_COUNTS_PROVE_UNUSABLE", "deterministic_failure_code": fail_fast_failure,
            "mouth_motion_not_computed": True, "observations": observations, "shots": []}
        if _failure_cache_enabled():
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            write_json(cache_path, {"cache_key": cache_key, "failure_code": fail_fast_failure,
                                    "receipt": receipt})
        write_json(receipt_path, receipt)
        return None
    initial_uncertain = sum(row["crop_pixels"] is None for row in observations)
    if native_portrait:
        if active_framing:
            total_dur = sum(max(0.0, float(row["end"]) - float(row["start"])) for row in observations)
            face_dur = sum(
                max(0.0, float(row["end"]) - float(row["start"]))
                for row in observations
                if any(bool(s) for s in row.get("raw_detections", []))
                or any(bool(s) for s in row.get("face_samples", []))
            )
            if total_dur > 0 and face_dur / total_dur >= 0.50:
                _filter_static_scene_tracks(observations, width, height)
                desk_free = os.environ.get("SA_BOT_KLIPPINGSA_DESK_FREE_PORTRAIT") == "1"
                for row in observations:
                    if _detile_native_portrait_row(row, width, height):
                        continue
                    wide_crop, wide_tracked = _native_portrait_wide_target(row, width, height)
                    if wide_crop is not None:
                        row.update(crop_pixels=wide_crop, tracked_faces=wide_tracked,
                                   recovery="NATIVE_PORTRAIT_WIDE_ZOOM")
                        continue
                    if desk_free:
                        desk_crop, desk_tracked = _native_portrait_desk_free_crop(row, width, height)
                        if desk_crop is not None:
                            row.update(crop_pixels=desk_crop, tracked_faces=desk_tracked,
                                       recovery="NATIVE_PORTRAIT_DESK_FREE")
                            continue
                    all_faces = [face for sample in row["face_samples"] for face in sample]
                    row.update(crop_pixels=[0, 0, width, height], tracked_faces=all_faces,
                               recovery="NATIVE_PORTRAIT_PASSTHROUGH")
                wide_rows = [row for row in observations if row.get("recovery") == "NATIVE_PORTRAIT_WIDE_ZOOM"]
                desk_rows = [row for row in observations if row.get("recovery") == "NATIVE_PORTRAIT_DESK_FREE"]
                has_passthrough = any(row.get("recovery") == "NATIVE_PORTRAIT_PASSTHROUGH" for row in observations)
                if wide_rows:
                    lock_shot_crops(wide_rows, width, height, min_height_ratio=0.32, headroom_ratio=0.30)
                    _consolidate_crops_to_limit(
                        wide_rows, width, height,
                        max_crops=2 if (desk_rows or has_passthrough) else 4,
                        min_height_ratio=0.32, headroom_ratio=0.30,
                    )
                if desk_rows:
                    _consolidate_desk_free_rows(desk_rows, width, height, max_crops=2)
                    desk_pool = list({tuple(r["crop_pixels"]) for r in desk_rows if r.get("crop_pixels")})
                    wide_count = len({tuple(r["crop_pixels"]) for r in wide_rows if r.get("crop_pixels")})
                    for row in observations:
                        if row.get("recovery") != "NATIVE_PORTRAIT_PASSTHROUGH":
                            continue
                        rfaces = row.get("tracked_faces") or []
                        if not rfaces:
                            continue
                        reused = next(
                            (list(dc) for dc in desk_pool if contains_faces(list(dc), rfaces, margin=.05, source_width=width)),
                            None,
                        )
                        if reused is None:
                            reused = next(
                                (list(dc) for dc in desk_pool if contains_faces(list(dc), rfaces, margin=0.0, source_width=width)),
                                None,
                            )
                        if reused is None and (len(desk_pool) + wide_count) < 6:
                            min_x1 = min(f[0] for f in rfaces)
                            min_y1 = min(f[1] for f in rfaces)
                            max_x2 = max(f[0] + f[2] for f in rfaces)
                            cx = (min_x1 + max_x2) / 2
                            base_u = min(width // 18, height // 32, max(4, math.floor(height * 0.62 / 32)))
                            max_u = min(width // 18, height // 32)
                            for u in list(range(base_u, max_u, 2)):
                                cw_c, ch_c = u * 18, u * 32
                                left_c = int(min(max(0, cx - cw_c / 2), width - cw_c)) // 2 * 2
                                max_top_c = max(0, int(height * 0.68) - ch_c) if ch_c <= int(height * 0.68) else max(0, int(height * 0.78) - ch_c)
                                top_c = int(min(max(0, min_y1 - ch_c * 0.16), max_top_c)) // 2 * 2
                                cand_c = [left_c, top_c, cw_c, ch_c]
                                if contains_faces(cand_c, rfaces, margin=.02, source_width=width):
                                    reused = cand_c
                                    desk_pool.append(tuple(cand_c))
                                    break
                        if reused is not None:
                            row.update(crop_pixels=reused, recovery="NATIVE_PORTRAIT_DESK_FREE_REUSED")
            else:
                for row in observations:
                    _detile_native_portrait_row(row, width, height)
        else:
            for row in observations:
                if _detile_native_portrait_row(row, width, height):
                    continue
                if valid_face_samples(row["face_samples"]):
                    all_faces = [face for sample in row["face_samples"] for face in sample]
                    row.update(crop_pixels=[0, 0, width, height], tracked_faces=all_faces,
                               recovery="NATIVE_PORTRAIT_PASSTHROUGH")
    else:
        for row in observations:
            row.pop("_vertical_tile_band", None)
        if active_framing:
            _filter_static_scene_tracks(observations, width, height)
        recover_intervals(observations, width, height)
        if active_framing:
            _recover_active_intervals(observations, width, height)
        lock_shot_crops(observations, width, height)
        if active_framing:
            _consolidate_crops_to_limit(observations, width, height, max_crops=6)
        no_stack_panes = os.environ.get("SA_BOT_KLIPPINGSA_NO_STACK_PANES") == "1"
        if not no_stack_panes:
            for row in observations:
                if row["crop_pixels"] is None and not row.get("pane_crops"):
                    if active_framing and float(row["start"]) < 4.0:
                        continue
                    panes = reaction_panes(row["face_samples"], width, height, edge_ok=active_framing)
                    if panes and not (active_framing and (
                            _panes_severely_overlap(panes) or not _valid_active_stack(row["face_samples"], height))):
                        row.update(pane_crops=panes, recovery="ALL_VISIBLE_SUBJECTS_STACK")
            lock_reaction_panes(observations, width, height, edge_ok=active_framing)
        else:
            for row in observations:
                row.pop("pane_crops", None)
                if row.get("crop_pixels") is None:
                    picked_box, _ = _pick_active_speaker_face(row, width, height)
                    if picked_box is not None:
                        sx, sy, cw_s, ch_s = _portrait_crop_for_box(picked_box, width, height, min_height_ratio=0.45)
                        row.update(crop_pixels=[sx, sy, cw_s, ch_s], tracked_faces=[picked_box], recovery="SINGLE_PORTRAIT_NO_STACK")
                    else:
                        ch_s = int(height) - (int(height) % 2)
                        cw_s = int(round(ch_s * 9.0 / 16.0))
                        cw_s -= cw_s % 2
                        if cw_s > width:
                            cw_s = int(width) - (int(width) % 2)
                            ch_s = int(round(cw_s * 16.0 / 9.0))
                            ch_s -= ch_s % 2
                        sx = max(0, min(int(width) - cw_s, int(round(width * 0.5 - cw_s * 0.5))))
                        sy = max(0, min(int(height) - ch_s, int(round(height * 0.42 - ch_s * 0.4))))
                        sx -= sx % 2
                        sy -= sy % 2
                        row.update(crop_pixels=[sx, sy, cw_s, ch_s], recovery="SINGLE_PORTRAIT_NO_STACK")
        if active_framing:
            _retarget_long_silent_locks(observations, width, height, max_silent_s=2.4)
            _replace_brief_stacks(observations, width, height)
            _recover_active_broll_and_gaps(observations, width, height)
            _consolidate_crops_to_limit(observations, width, height, max_crops=4)
            _retarget_long_silent_locks(observations, width, height, max_silent_s=2.4)
            reject_zero_face_desk_crops(observations, width, height)
            clamp_tail_empty_desk_crops(observations, width, height, tail_window_s=2.5)
    shots = [{"start": row["start"], "end": row["end"],
              **({"pane_crops": row["pane_crops"]} if row.get("pane_crops")
                 else {"crop_pixels": row["crop_pixels"]})}
             for row in observations if row["crop_pixels"] or row.get("pane_crops")]
    resolved_interval_count = len(shots)
    if (native_portrait and not active_framing and shots and resolved_interval_count == len(observations)
            and all(shot.get("crop_pixels") == [0, 0, width, height] for shot in shots)):
        shots = [{"start": shots[0]["start"], "end": shots[-1]["end"],
                  "crop_pixels": [0, 0, width, height]}]
    elif active_framing and shots:
        shots = _smooth_micro_shots(_cap_shots_to_limit(_coalesce_contiguous_shots(shots), max_shots=24), min_duration=1.4)
        shots = _lead_speaker_switch_cuts(shots, width, lead_s=0.20, min_duration=1.4)
        clip_span = max(0.0, float(shots[-1]["end"]) - float(shots[0]["start"]))
        has_desk_free = any(row.get("recovery") == "NATIVE_PORTRAIT_DESK_FREE" for row in observations)
        pre_has_stack = any(shot.get("pane_crops") for shot in shots)
        punch_max_crops = 6
        if native_portrait and has_desk_free:
            punch_max_hold = 2.4
            punch_max_shots = min(22, max(16, int(round(clip_span * 0.52))))
        elif native_portrait and 0.0 < clip_span < 38.0:
            punch_max_hold = 2.9
            punch_max_shots = 24
        elif not native_portrait:
            punch_max_hold = 2.8
            punch_max_shots = 24
            punch_max_crops = 8 if pre_has_stack else 6
        else:
            punch_max_hold = 2.6
            punch_max_shots = 24
        shots = _apply_solo_punch_ins(
            shots, observations, width, height, word_edges, start,
            max_hold=punch_max_hold, max_shots=punch_max_shots, max_crops=punch_max_crops,
        )
    unique_crops = {tuple(crop) for shot in shots
                    for crop in shot.get("pane_crops", [shot.get("crop_pixels")])}
    has_stack = any(shot.get("pane_crops") for shot in shots)
    stack_stats = {"coalesced_segments": 0, "pane_counts": [], "pane_branches": 0,
                   "unique_rectangles": len(unique_crops), "budget_failures": []}
    stack_budget_failures = []
    render_shots = shots
    if has_stack:
        from .klippingsa_stack_visuals import coalesce_stack_workload
        stack_inputs = [{"start": shot["start"], "end": shot["end"],
                         "panes": shot["pane_crops"], "crop": shot["pane_crops"][0]}
                        if shot.get("pane_crops") else
                        {"start": shot["start"], "end": shot["end"], "crop": shot["crop_pixels"]}
                        for shot in shots]
        coalesced, stack_stats, stack_issues = coalesce_stack_workload(stack_inputs)
        stack_budget_failures = list(stack_stats["budget_failures"])
        render_shots = []
        for shot in coalesced:
            render_shots.append({"start": shot["start"], "end": shot["end"],
                                 **({"pane_crops": shot["panes"]} if shot.get("panes") is not None
                                    else {"crop_pixels": shot["crop"]})})
    if len(render_shots) > 24 and not has_stack:
        stack_budget_failures.append("SHOT_LIMIT")
    if not has_stack and len(unique_crops) > 6:
        stack_budget_failures.append("UNIQUE_CROP_LIMIT")
    complete = (bool(observations) and resolved_interval_count == len(observations)
                and not stack_budget_failures)
    for row in observations:
        row["failure_codes"] = framing_failure_codes(row)
    failure_counts = dict(Counter(code for row in observations for code in row["failure_codes"]))
    final_receipt = {"status": "PASS" if complete else "HOLD", "source_sha256": source_sha,
                             "source_dimensions": [width, height],
                             "reviewed_source_start": start, "reviewed_source_end": end,
                             "minimum_foreground_face_height": height * .05,
                             "prominence_policy": "Framing eligibility only; no background identity or static-art classification",
                             "method": "local mouth-motion cue; no speaker identity claim",
            "decode_stats": dict(batch_reader.stats) if batch_reader is not None else {"mode": "legacy_seek"},
                             "face_detector": "OpenCV YuNet 2023mar, verified local model",
                             "scene_cuts": scene_cuts, "initial_uncertain": initial_uncertain,
                             "final_uncertain": len(observations) - resolved_interval_count,
                             "repair_passes": 1, "unique_crops": len(unique_crops),
                             "coalesced_segments": stack_stats["coalesced_segments"],
                             "coalesced_pane_counts": stack_stats["pane_counts"],
                             "pane_branches": stack_stats["pane_branches"],
                             "unique_rectangles": stack_stats["unique_rectangles"],
                             "failure_counts": failure_counts,
                             "budget_failures": list(dict.fromkeys(stack_budget_failures)),
                             "observations": observations, "shots": shots}
    if (not complete and os.environ.get("SA_BOT_KLIPPINGSA_FRAMING_FAILURE_CACHE") == "1"):
        deterministic = next((code for code in _DETERMINISTIC_COUNT_FAILURES if failure_counts.get(code)), None)
        if deterministic:
            final_receipt["deterministic_failure_code"] = deterministic
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            write_json(cache_path, {"cache_key": cache_key, "failure_code": deterministic,
                                    "receipt": final_receipt})
    write_json(receipt_path, final_receipt)
    if not complete:
        return None
    caption_safe_y = _compute_caption_safe_y_ratio(observations) if active_framing else None
    plan = {"enabled": True, "source_sha256": source_sha, "source_dimensions": [width, height],
            "reviewed_source_start": start, "reviewed_source_end": end, "top_label": "",
            "reviewer": "Automated local mouth-motion and face-containment checks",
            "portrait_crop_only": True, "allow_stacked_panes": (os.environ.get("SA_BOT_KLIPPINGSA_NO_STACK_PANES") != "1"), "shots": render_shots,
            "visual_evidence": {"path": str(receipt_path), "sha256": file_sha(receipt_path)}}
    if caption_safe_y is not None:
        plan["caption_safe_y_ratio"] = caption_safe_y
    return plan
