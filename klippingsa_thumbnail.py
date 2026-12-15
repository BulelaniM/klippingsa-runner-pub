"""Source-bound thumbnail composition for KlippingSA."""
from io import BytesIO
import math
import os
from pathlib import Path
import re
import subprocess
from xml.etree import ElementTree

from newsroom.common import file_sha

FILLER = ("what really happened", "the whole story", "in this episode", "let me explain",
          "the situation", "perspective at home", "what do you think")
TRIGGERS = {"crashing", "destroy", "lied", "lying", "denied", "never", "shocked", "crazy",
            "bigger", "wrong", "beefing", "disrespectful", "traitor", "unbelievable", "deleted", "exposed",
            "removed", "backlash", "ugly"}
MASKS = {"fuck": "F*CK", "fucking": "F*CKING", "bitch": "B*TCH", "horny": "H*RNY",
         "shit": "SH*T", "asshole": "A*SHOLE", "bullshit": "BULLSH*T"}


def words(text):
    return re.findall(r"[^\W_]+(?:'[^\W_]+)?", str(text).casefold().replace("’", "'"))


def _speech(segment):
    return [w for w in segment.get("cut_words", []) if w.get("word") and
            segment["source_start"] <= w.get("start", -1) <= w.get("end", -1) <= segment["source_end"]]


def _rms(segment, start, end, ffmpeg):
    from array import array

    audio = subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-ss", str(start), "-t", str(end - start),
                            "-i", segment["source_path"], "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                           capture_output=True, timeout=15, check=True)
    samples = array("h", audio.stdout)
    return math.sqrt(sum(sample * sample for sample in samples) / len(samples)) / 32768 if samples else 0


def select_quote(project, ffmpeg):
    requested = project.get("thumbnail_quote")
    requested_words = words(requested) if requested else None
    if requested and (not 3 <= len(requested_words) <= 6
                      or any(phrase in " ".join(requested_words) for phrase in FILLER)):
        raise ValueError("Thumbnail quote must contain three to six consecutive words from the cut and omit filler")
    matches = []
    for segment in project["segments"]:
        if segment.get("narration_path") or segment.get("cold_open_rms"):
            continue
        aligned = _speech(segment)
        for index in range(len(aligned)):
            for count in range(3, 7):
                phrase = aligned[index:index + count]
                if len(phrase) != count:
                    break
                raw = " ".join(w["word"].strip() for w in phrase)
                tokens = words(raw)
                if not 3 <= len(tokens) <= 6 or any(x in " ".join(tokens) for x in FILLER):
                    continue
                if requested_words is not None:
                    if tokens == requested_words:
                        if (os.environ.get("SA_BOT_KLIPPINGSA_LONG_V3") == "1"
                                and str(requested).strip().endswith(("?!", "!", "?"))
                                and not raw.rstrip().endswith(("!", "?"))):
                            m_punc = re.search(r"(\?!|[!?]+)$", str(requested).strip())
                            if m_punc:
                                raw = raw.rstrip(".,;: ") + m_punc.group(1)
                        return segment, raw, phrase[0]["start"], phrase[-1]["end"], None
                    continue
                if any(str(w["word"]).strip().endswith((".", "!", "?")) for w in phrase[:-1]):
                    continue
                if tokens[0] in {"or", "and", "but", "so", "because", "that", "which", "with", "of", "to", "for", "in", "on", "at", "from", "by", "as", "than", "then", "if"}:
                    continue
                if tokens[-1] in {"a", "the", "and", "or", "to", "for", "is", "i", "because", "like", "right", "okay", "anyway"}:
                    continue
                clause_bonus = 2.0 if (index == 0 or str(aligned[index - 1]["word"]).strip().endswith((".", "!", "?", ","))) else 0.0
                score = 3 * len(TRIGGERS & set(tokens)) + 2 * raw.endswith(("?", "!")) + raw.endswith(".") + clause_bonus
                if score:
                    matches.append((score, segment, raw, phrase[0]["start"], phrase[-1]["end"]))
    if requested:
        raise ValueError("Thumbnail quote must contain three to six consecutive words from the cut")
    ranked = []
    for score, segment, raw, start, end in sorted(matches, key=lambda item: item[0], reverse=True)[:7]:
        rms = _rms(segment, start, end, ffmpeg)
        ranked.append((score + 6 * rms, segment, raw, start, end, rms))
    if not ranked:
        raise ValueError("No transcript-bound thumbnail hook")
    return max(ranked, key=lambda row: row[0])[1:]


def _frame(segment, timestamp, ffmpeg):
    from PIL import Image

    raw = subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-ss", str(timestamp), "-i",
                          segment["source_path"], "-frames:v", "1", "-vcodec", "png", "-f", "image2pipe", "-"],
                         capture_output=True, check=True, timeout=20)
    with Image.open(BytesIO(raw.stdout)) as picture:
        return picture.convert("RGB")


def _normalize_box(left, top, width, height, x, y, w, h, sw, sh, right, bottom):
    bx1 = max(left, left + width * x / sw)
    by1 = max(top, top + height * y / sh)
    bx2 = min(right, left + width * (x + w) / sw)
    by2 = min(bottom, top + height * (y + h) / sh)
    if bx2 <= bx1 or by2 <= by1:
        return None
    return (bx1, by1, bx2 - bx1, by2 - by1)


def _detect_all(picture, safe):
    import cv2
    import numpy as np
    from PIL import ImageOps

    left, top, right, bottom = safe
    cropped = picture.crop((round(left * picture.width), round(top * picture.height),
                            round(right * picture.width), round(bottom * picture.height)))
    width, height = right - left, bottom - top
    results = []

    def _eye_bonus(upper_gray, sharpness: float) -> float:
        cascade_cls = getattr(cv2, "CascadeClassifier", None)
        data_mod = getattr(cv2, "data", None)
        haarcascades = getattr(data_mod, "haarcascades", None)
        if cascade_cls is None or not haarcascades or upper_gray.size == 0:
            return 0.0
        try:
            eye_det = cascade_cls(haarcascades + "haarcascade_eye.xml")
            if hasattr(eye_det, "empty") and eye_det.empty():
                return 0.0
            eq = cv2.equalizeHist(upper_gray)
            eye_count = len(eye_det.detectMultiScale(eq, scaleFactor=1.10, minNeighbors=4))
        except Exception:
            return 0.0
        if eye_count >= 2:
            return 6.5
        if eye_count == 1:
            return 1.0
        return -7.5 if sharpness > 5.0 else 0.0

    if hasattr(cv2, "CascadeClassifier"):
        gray = np.asarray(ImageOps.grayscale(cropped))
        scale = min(1, 640 / cropped.width)
        small = cv2.resize(gray, None, fx=scale, fy=scale)
        directory = cv2.data.haarcascades
        faces = ()
        is_profile = False
        for filename in ("haarcascade_frontalface_default.xml", "haarcascade_frontalface_alt2.xml"):
            classifier = cv2.CascadeClassifier(directory + filename)
            faces = classifier.detectMultiScale(small, 1.10, 5, minSize=(36, 36))
            if len(faces):
                break
        if not len(faces):
            classifier = cv2.CascadeClassifier(directory + "haarcascade_profileface.xml")
            faces = list(classifier.detectMultiScale(small, 1.10, 5, minSize=(36, 36)))
            faces.extend((small.shape[1] - x - w, y, w, h) for x, y, w, h in
                         classifier.detectMultiScale(cv2.flip(small, 1), 1.10, 5, minSize=(36, 36)))
            is_profile = bool(faces)
        for x, y, w, h in faces:
            box = _normalize_box(left, top, width, height, x, y, w, h, small.shape[1], small.shape[0], right, bottom)
            if box is None:
                continue
            is_v3_det = os.environ.get("SA_BOT_KLIPPINGSA_LONG_V3") == "1"
            face = small[y:y+h, x:x+w]
            sharpness = float(cv2.Laplacian(face, cv2.CV_64F).var())
            eye_adj = _eye_bonus(face[:max(1, h // 2)], sharpness)
            if is_v3_det:
                if eye_adj >= 6.0:
                    eye_adj += 1.5
                elif eye_adj < 0.0:
                    eye_adj = -10.0
            mouth_var = float(face[h // 2:].var()) if h >= 8 else 0.0
            if is_v3_det:
                expr_bonus = 9.0 if mouth_var >= 1100.0 else (5.5 if mouth_var >= 850.0 else (2.5 if mouth_var >= 600.0 else 0.0))
                eye_band = face[max(0, int(h * 0.16)):max(1, int(h * 0.46))]
                cheek_band = face[max(0, int(h * 0.48)):max(1, int(h * 0.74))]
                visor_pen = (
                    9.0
                    if (eye_band.size and cheek_band.size and float(eye_band.mean()) < 0.68 * max(1.0, float(cheek_band.mean())))
                    else 0.0
                )
                chin_band = face[max(0, int(h * 0.58)):]
                if chin_band.size and float(np.mean(chin_band < 45)) > 0.32:
                    mic_pen = 5.0
                    expr_bonus = min(expr_bonus, 2.5)
                else:
                    mic_pen = 0.0
            else:
                expr_bonus = 7.0 if mouth_var >= 1100.0 else (4.5 if mouth_var >= 850.0 else (2.5 if mouth_var >= 600.0 else 0.0))
                visor_pen = 0.0
                mic_pen = 0.0
            blur_pen = (-8.0 if sharpness < 25.0 else (-3.0 if sharpness < 50.0 else 0.0)) if sharpness > 5.0 else 0.0
            fh_ratio = h / max(1, small.shape[0])
            if is_v3_det:
                size_pen = 5.0 if fh_ratio >= 0.21 else (2.0 if fh_ratio >= 0.17 else (-6.0 if fh_ratio < 0.155 else 0.0))
            else:
                size_pen = -7.0 if fh_ratio < 0.13 else (-2.5 if fh_ratio < 0.155 else 0.0)
            score = (
                eye_adj + expr_bonus + blur_pen + size_pen - visor_pen - mic_pen
                + min(sharpness / 75, 4) + fh_ratio - (18.0 if is_profile else 0.0)
            )
            results.append((box, score))
        return results

    from sources.klippingsa_face_detection import create_detector, detect_faces, foreground_faces

    rgb = np.asarray(cropped.convert("RGB"))
    scale = min(1.0, 640.0 / max(1, cropped.width))
    small_bgr = cv2.resize(rgb[:, :, ::-1], None, fx=scale, fy=scale)
    detector = create_detector()
    boxes, _records, scores = detect_faces(detector, small_bgr, include_scores=True)
    if len(boxes) > 1:
        boxes, _bg = foreground_faces(boxes, small_bgr.shape[0], relative_prominence=True)
    for x, y, w, h in boxes:
        box = _normalize_box(left, top, width, height, x, y, w, h, small_bgr.shape[1], small_bgr.shape[0], right, bottom)
        if box is None:
            continue
        face_gray = cv2.cvtColor(small_bgr[y:y+h, x:x+w], cv2.COLOR_BGR2GRAY)
        sharpness = float(cv2.Laplacian(face_gray, cv2.CV_64F).var())
        eye_adj = _eye_bonus(face_gray[:max(1, h // 2)], sharpness)
        blur_pen = (-8.0 if sharpness < 25.0 else (-3.0 if sharpness < 50.0 else 0.0)) if sharpness > 5.0 else 0.0
        fh_ratio = h / max(1, small_bgr.shape[0])
        size_pen = -7.0 if fh_ratio < 0.13 else (-2.5 if fh_ratio < 0.155 else 0.0)
        score = max(0.0, min(1.0, float(scores.get((x, y, w, h), 0.8))))
        results.append((box, 6.0 * score + eye_adj + blur_pen + size_pen + min(sharpness / 75, 4) + fh_ratio))
    return results


def _detect(picture, safe):
    faces = _detect_all(picture, safe)
    if len(faces) != 1:
        return None, 0.0
    return faces[0]


def _crop_subject(picture, face, safe, width, *, facing, desired_facing, solo):
    from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageOps

    iw, ih = picture.size
    x, y, fw, fh = face
    left, top, right, bottom = safe
    if not (0 <= left <= x < x + fw <= right <= 1 and 0 <= top <= y < y + fh <= bottom <= 1):
        raise ValueError("Verified face must fit inside the logo-free crop")
    crop = picture.crop((round(left*iw), round(top*ih), round(right*iw), round(bottom*ih)))
    flipped = bool(desired_facing and facing in {"left", "right"} and facing != desired_facing)
    center = (x + fw/2 - left) * iw
    if flipped:
        crop = ImageOps.mirror(crop)
        center = crop.width - center
    is_v3_crop = os.environ.get("SA_BOT_KLIPPINGSA_LONG_V3") == "1"
    target = (336 if is_v3_crop else 320) if solo else (318 if is_v3_crop else 282)
    scale = target / (fh * ih)
    if is_v3_crop:
        scale = max(scale, width / max(1, crop.width), 720.0 / max(1, crop.height))
    layer = crop.resize((max(1, round(crop.width*scale)), max(1, round(crop.height*scale))), Image.Resampling.LANCZOS)
    if is_v3_crop:
        layer = ImageEnhance.Sharpness(
            ImageEnhance.Color(
                ImageEnhance.Contrast(ImageEnhance.Brightness(layer).enhance(1.04)).enhance(1.14)
            ).enhance(1.04)
        ).enhance(1.22)
        layer = layer.filter(ImageFilter.UnsharpMask(radius=1.2, percent=95, threshold=3))
    else:
        layer = ImageEnhance.Color(
            ImageEnhance.Contrast(ImageEnhance.Brightness(layer).enhance(1.13)).enhance(1.22)
        ).enhance(1.24)
        layer = layer.filter(ImageFilter.UnsharpMask(radius=1.2, percent=55, threshold=3))
    pane = ImageOps.fit(crop, (width, 720)).filter(ImageFilter.GaussianBlur(27))
    fx = center * scale
    fy = (y - top) * ih * scale
    left_px = round(width * (.63 if solo else .5) - fx)
    top_px = round((74 if is_v3_crop else 105) - fy)
    if layer.width >= width:
        left_px = max(width - layer.width, min(0, left_px))
    if layer.height >= 720:
        top_px = max(720 - layer.height, min(0, top_px))
    # Feather only toward a visible edge. Keep the speaker's face sharp.
    mask = Image.new("L", layer.size, 255)
    if left_px > 0 or top_px > 0 or left_px + layer.width < width or top_px + layer.height < 720:
        horizontal = Image.new("L", layer.size, 255)
        vertical = Image.new("L", layer.size, 255)
        draw_x, draw_y = ImageDraw.Draw(horizontal), ImageDraw.Draw(vertical)
        fade = max(1, min(80 if solo else 32, layer.width // 2, layer.height // 2))
        for d in range(fade):
            a = round(d * 255 / fade)
            if top_px > 0:
                draw_y.line((0, d, layer.width, d), fill=a)
            if top_px + layer.height < 720:
                draw_y.line((0, layer.height-1-d, layer.width, layer.height-1-d), fill=a)
            if left_px > 0:
                draw_x.line((d, 0, d, layer.height), fill=a)
            if left_px + layer.width < width:
                draw_x.line((layer.width-1-d, 0, layer.width-1-d, layer.height), fill=a)
        mask = ImageChops.multiply(horizontal, vertical)
    pane.paste(layer, (left_px, top_px), mask)
    return pane, {"face_height_px": target, "mirrored": flipped,
                  "face_center_x": round(left_px+fx), "face_bottom": round(top_px+fy+target)}


def _arrow(canvas, origin):
    from PIL import Image, ImageDraw, ImageFilter

    asset = Path(__file__).resolve().parent / "assets/arrow_white_curved.svg"
    node = ElementTree.parse(asset).getroot().find("{http://www.w3.org/2000/svg}path")
    points = [float(value) for value in re.findall(r"\d+", node.attrib["d"])]
    start, c1, c2, end, apex_a, a, apex_b, b = list(zip(points[::2], points[1::2]))
    curve = [tuple((1-t)**3*start[j]+3*(1-t)**2*t*c1[j]+3*(1-t)*t*t*c2[j]+t**3*end[j]
                   for j in (0, 1)) for t in (step / 60 for step in range(61))]
    overlay = Image.new("RGBA", canvas.size)
    draw = ImageDraw.Draw(overlay)
    for line in (curve, [a, apex_a, b]):
        draw.line([(origin[0]+x, origin[1]+y) for x, y in line], fill=node.attrib["stroke"],
                  width=int(node.attrib["stroke-width"]), joint="curve")
    shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 255))
    shadow.putalpha(overlay.getchannel("A").filter(ImageFilter.GaussianBlur(5)))
    canvas.alpha_composite(shadow, dest=(3, 5))
    canvas.alpha_composite(overlay)


def _frame_visual_diff(img_a, img_b) -> float:
    from PIL import ImageChops

    a_small = img_a.resize((32, 32)).convert("RGB")
    b_small = img_b.resize((32, 32)).convert("RGB")
    diff = ImageChops.difference(a_small, b_small).tobytes()
    return sum(diff) / max(1, len(diff))


def _harmonize_split_panes_wb(panes: list) -> list:
    """Subtly harmonize white balance across split-screen camera panes without flattening skin contrast."""
    if len(panes) != 2:
        return list(panes)
    import numpy as np
    from PIL import Image

    means = []
    arrs = []
    for pane in panes:
        arr = np.asarray(pane.convert("RGB"), dtype=np.float32)
        h, w = arr.shape[:2]
        roi = arr[int(h * 0.15):max(1, int(h * 0.85)), int(w * 0.15):max(1, int(w * 0.85))]
        means.append(roi.mean(axis=(0, 1)))
        arrs.append(arr)
    target = (means[0] + means[1]) * 0.5
    out = []
    for arr, m in zip(arrs, means):
        raw_gain = target / np.maximum(m, 1.0)
        gain = np.clip(1.0 + 0.45 * (raw_gain - 1.0), 0.88, 1.14)
        adj = np.clip(arr * gain.reshape((1, 1, 3)), 0, 255).astype(np.uint8)
        out.append(Image.fromarray(adj, mode="RGB"))
    return out


def _grade_v3_dramatic_pane(pane, index: int, total_panes: int):
    """Apply high-CTR studio contrast, LAB clarity, ember/cobalt rim vignette, and center-seam glow."""
    import numpy as np
    from PIL import Image, ImageEnhance

    rgb = np.asarray(pane.convert("RGB"), dtype=np.uint8)
    h, w = rgb.shape[:2]
    try:
        import cv2
        lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
        l_ch, a_ch, b_ch = cv2.split(lab)
        clahe = cv2.createCLAHE(clipLimit=1.8, tileGridSize=(8, 8))
        l_clahe = clahe.apply(l_ch)
        l_mix = np.clip(0.68 * l_ch.astype(np.float32) + 0.32 * l_clahe.astype(np.float32), 0, 255).astype(np.uint8)
        rgb = cv2.cvtColor(cv2.merge([l_mix, a_ch, b_ch]), cv2.COLOR_LAB2RGB)
    except Exception:
        pass

    saturated = ImageEnhance.Color(Image.fromarray(rgb, mode="RGB")).enhance(1.14)
    arr = np.asarray(saturated, dtype=np.float32) / 255.0
    # Gentle broadcast S-curve without crushing faces
    arr = np.clip(arr - 0.055 * np.sin(2.0 * np.pi * arr), 0.0, 1.0)

    ys = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    xs = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :]
    fx = 0.56 if (total_panes > 1 and index == 0) else (0.44 if total_panes > 1 else 0.50)
    dist = np.sqrt(((xs - fx) / 0.58) ** 2 + ((ys - 0.34) / 0.54) ** 2)
    vig = np.clip((dist - 0.62) / 0.85, 0.0, 1.0) ** 1.35 * 0.48
    if index == 0:
        tint = np.array([26.0 / 255.0, 6.0 / 255.0, 12.0 / 255.0], dtype=np.float32).reshape((1, 1, 3))
    else:
        tint = np.array([6.0 / 255.0, 14.0 / 255.0, 34.0 / 255.0], dtype=np.float32).reshape((1, 1, 3))
    arr = arr * (1.0 - vig[:, :, None]) + tint * vig[:, :, None]

    if total_panes > 1:
        seam_x = 1.0 if index == 0 else 0.0
        rim_d = np.abs(xs - seam_x)
        rim_glow = np.clip(1.0 - rim_d / 0.09, 0.0, 1.0) ** 2 * np.clip(1.0 - np.abs(ys - 0.38) / 0.55, 0.0, 1.0) * 0.22
        rim_rgb = np.array([1.0, 0.72, 0.22], dtype=np.float32).reshape((1, 1, 3))
        arr = np.clip(arr + rim_glow[:, :, None] * rim_rgb, 0.0, 1.0)

    return Image.fromarray(np.clip(arr * 255.0, 0, 255).astype(np.uint8), mode="RGB")


def _frame_pillarbox_penalty(picture) -> float:
    """Measure blurred/dark vertical sidebar pillarboxes in a PIL frame [0..1] (0 = clean 16:9)."""
    try:
        from klippingsa_neural_director import analyze_frame_cleanliness
        import numpy as np

        rgb = np.asarray(picture.convert("RGB"))
        if rgb.ndim != 3 or rgb.shape[0] < 32 or rgb.shape[1] < 32:
            return 0.0
        bgr = rgb[:, :, ::-1]
        return float(analyze_frame_cleanliness(bgr).get("pillarbox_blur_score", 0.0))
    except Exception:
        return 0.0


def render_thumbnail(project, destination, *, ffmpeg):
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    segment, raw, quote_start, quote_end, rms = select_quote(project, ffmpeg)
    fixed = segment.get("thumbnail_frame_seconds")
    if fixed is not None and not segment["source_start"] <= fixed < segment["source_end"]:
        raise ValueError("Thumbnail frame must be inside the corresponding cut")
    if file_sha(Path(segment["source_path"])) != segment["source_sha256"]:
        raise ValueError("Thumbnail speaker source has changed")
    safe = segment.get("thumbnail_safe_crop", (.12, .06, .83, .94))
    candidates = []
    sampled_frames = []
    n_steps = 22 if os.environ.get("SA_BOT_KLIPPINGSA_LONG_V3") == "1" else 12
    base_ts = [quote_start, (quote_start + quote_end) / 2, quote_end, *(
        segment["source_start"] + fraction * segment["duration"] / n_steps for fraction in range(1, n_steps))]
    if os.environ.get("SA_BOT_KLIPPINGSA_LONG_V3") == "1":
        if segment["duration"] > 12.0:
            for tail_off in (6.0, 4.0, 2.0):
                cand_t = segment["source_end"] - tail_off
                if segment["source_start"] + 0.5 < cand_t < segment["source_end"] - 0.5:
                    base_ts.append(cand_t)
        q_lo = max(segment["source_start"] + 0.25, float(quote_start) - 0.6)
        q_hi = min(segment["source_end"] - 0.25, float(quote_end) + 0.8)
        if q_hi > q_lo:
            for k_q in range(7):
                base_ts.append(round(q_lo + (q_hi - q_lo) * (k_q / 6.0), 2))
    timestamps = [fixed] if fixed is not None else base_ts
    for t in timestamps:
        picture = _frame(segment, t, ffmpeg)
        sampled_frames.append((t, picture))
        if fixed is not None and segment.get("thumbnail_face_box"):
            face, score = segment["thumbnail_face_box"], 1
        else:
            face, score = _detect(picture, safe)
            if fixed is not None and face is None:
                all_f = _detect_all(picture, safe)
                if all_f:
                    face, score = max(all_f, key=lambda item: item[1])
        if face is None:
            continue
        raw_face_score = float(score)
        motion = None
        if fixed is None:
            from klippingsa_speaking_frame import mouth_motion

            if t - .16 < segment["source_start"] or t + .16 >= segment["source_end"]:
                continue
            samples = []
            for nearby in (t - .16, t + .16):
                comparison = _frame(segment, nearby, ffmpeg)
                companion_face, _ = _detect(comparison, safe)
                samples.append(mouth_motion(picture, face, comparison, companion_face))
                if samples[-1] < 1.5:
                    break
            motion = min(samples)
            if motion < 1.5:
                continue
            score += 5.0 if 2.0 <= motion <= 9.0 else (2.0 if 1.0 <= motion < 2.0 else (-2.5 if motion < 0.8 else -4.5))
        pb_pen = _frame_pillarbox_penalty(picture)
        if pb_pen > 0.45:
            score -= 8.0 * pb_pen
        q_boost = 15.0 if os.environ.get("SA_BOT_KLIPPINGSA_LONG_V3") == "1" else 10.5
        if raw_face_score > -14.0 and (motion is None or motion >= 1.5) and quote_start - 0.60 <= t <= quote_end + 0.80:
            score += q_boost
        candidates.append((score, picture, face, t, motion))
    if not candidates and fixed is None:
        from klippingsa_speaking_frame import mouth_motion

        nearby_cache = {}
        for t, picture in sampled_frames:
            faces = _detect_all(picture, safe)
            if not faces:
                continue
            if t - .16 < segment["source_start"] or t + .16 >= segment["source_end"]:
                nearby_pics = []
            else:
                nearby_pics = []
                for nearby in (t - .16, t + .16):
                    if nearby not in nearby_cache:
                        comp_pic = _frame(segment, nearby, ffmpeg)
                        nearby_cache[nearby] = (comp_pic, _detect_all(comp_pic, safe))
                    nearby_pics.append(nearby_cache[nearby])
            for face, base_score in faces:
                fx, fy = face[0] + face[2] / 2.0, face[1] + face[3] / 2.0
                samples = []
                for comp_pic, comp_faces in nearby_pics:
                    if not comp_faces:
                        continue
                    best_comp, dist = min(
                        ((cf, math.hypot((cf[0] + cf[2] / 2.0) - fx, (cf[1] + cf[3] / 2.0) - fy))
                         for cf, _ in comp_faces),
                        key=lambda item: item[1],
                    )
                    if dist <= 0.15:
                        samples.append(mouth_motion(picture, face, comp_pic, best_comp))
                motion = max(samples, default=0.0)
                cand_score = base_score + (
                    6.5 if 2.0 <= motion <= 11.0 else (2.5 if 1.0 <= motion < 2.0 else (-8.0 if motion < 0.0 else (-5.0 if motion < 0.8 else -3.5)))
                )
                pb_pen = _frame_pillarbox_penalty(picture)
                if pb_pen > 0.45:
                    cand_score -= 8.0 * pb_pen
                if base_score > -14.0 and motion >= 1.5 and quote_start - 0.50 <= t <= quote_end + 0.50:
                    cand_score += 10.5
                candidates.append((cand_score, picture, face, t, motion))
    if not candidates:
        raise ValueError("No reliable single speaker face for the thumbnail")
    _, picture, face, timestamp, motion = max(candidates, key=lambda item: item[0])
    subjects = [{"picture": picture, "face": face, "safe": safe,
                 "facing": segment.get("thumbnail_facing"), "subject": segment.get("thumbnail_subject")}]
    frames = [{"source_id": segment["source_id"], "source_sha256": segment["source_sha256"],
               "file_seconds": timestamp, "original_seconds": timestamp + segment["source_time_offset"],
               "mouth_motion_score": round(motion, 3) if motion is not None else None}]
    primary_name = str(subjects[0]["subject"] or "").strip().casefold()
    target_name = str(project.get("thumbnail_target") or "").strip().casefold()
    seen_subjects = {primary_name}
    verified = sorted(project.get("thumbnail_verified_subjects", []),
                      key=lambda record: str(record.get("subject") or "").strip().casefold() != target_name)
    for record in verified:
        name = str(record.get("subject") or "").strip()
        if (not primary_name or not target_name or record.get("identity_verified") is not True
                or not name or name.casefold() in seen_subjects
                or not str(record.get("source_url", "")).startswith("https://")):
            continue
        if not all(record.get(key) for key in ("path", "sha256", "face_box", "safe_crop")):
            continue
        path = Path(record["path"]).resolve()
        from klippingsa_story_paths import DATA_ROOT
        if not path.is_relative_to(DATA_ROOT.resolve()) or not path.is_file() or file_sha(path) != record["sha256"]:
            continue
        with Image.open(path) as image:
            subjects.append({"picture": image.convert("RGB"), "face": record["face_box"], "safe": record["safe_crop"],
                             "facing": record.get("facing"), "subject": name})
        frames.append({key: record[key] for key in ("subject", "sha256", "source_url")})
        seen_subjects.add(name.casefold())
        if len(subjects) == 3:
            break
    if target_name not in seen_subjects:
        subjects, frames = subjects[:1], frames[:1]
    elif len(subjects) > 2 and str(subjects[-1]["subject"]).casefold() != target_name:
        subjects[1], subjects[-1] = subjects[-1], subjects[1]
        frames[1], frames[-1] = frames[-1], frames[1]
    used_auto_split = False
    alt_fixed = segment.get("thumbnail_alt_frame_seconds")
    if (
        len(subjects) == 1
        and alt_fixed is not None
        and not project.get("thumbnail_disable_dual_split")
        and segment["source_start"] <= float(alt_fixed) < segment["source_end"]
    ):
        alt_t_f = float(alt_fixed)
        alt_pic_f = _frame(segment, alt_t_f, ffmpeg)
        alt_face_f, _ = _detect(alt_pic_f, safe)
        if alt_face_f is None:
            all_alt_f = _detect_all(alt_pic_f, safe)
            if all_alt_f:
                alt_face_f, _ = max(all_alt_f, key=lambda item: item[1])
        if alt_face_f is not None:
            subjects.append({
                "picture": alt_pic_f, "face": alt_face_f, "safe": safe,
                "facing": segment.get("thumbnail_facing"), "subject": f"{segment.get('thumbnail_subject') or 'speaker'}_2",
            })
            frames.append({
                "source_id": segment["source_id"], "source_sha256": segment["source_sha256"],
                "file_seconds": alt_t_f, "original_seconds": alt_t_f + segment["source_time_offset"],
                "mouth_motion_score": None,
            })
            used_auto_split = True
    if len(subjects) == 1 and len(candidates) > 1 and not project.get("thumbnail_disable_dual_split"):
        c1_cx = face[0] + face[2] / 2.0
        c1_motion = float(motion or 0.0)
        best_alt = None
        for c_score, c_pic, c_face, c_t, c_motion in candidates:
            if c_pic is picture and c_face == face:
                continue
            c2_cx = c_face[0] + c_face[2] / 2.0
            if abs(c_t - timestamp) < 2.0 and abs(c2_cx - c1_cx) < 0.25:
                continue
            c2_motion = float(c_motion or 0.0)
            distinct_speaker = abs(c2_cx - c1_cx) >= 0.16
            distinct_scene_expr = (
                _frame_visual_diff(picture, c_pic) >= 24.0
                and abs(c2_motion - c1_motion) >= 3.5
                and abs(c_t - timestamp) >= 15.0
            )
            if distinct_speaker or distinct_scene_expr:
                if c_score < 0.5:
                    continue
                t_diff = abs(c_t - timestamp)
                cx_diff = abs(c2_cx - c1_cx)
                angle_bonus = 4.0 if (t_diff >= 3.0 and cx_diff >= 0.16) else (-3.0 if t_diff < 3.0 else 0.0)
                motion_adj = 4.0 if 1.5 <= c2_motion <= 11.0 else (-4.0 if c2_motion < 0.0 else 0.0)
                alt_rank = (
                    c_score
                    + angle_bonus
                    + motion_adj
                    + (3.0 if c_score >= 6.0 else (-2.0 if c_score < 4.5 else 0.0))
                )
                if best_alt is None or alt_rank > best_alt[0]:
                    best_alt = (alt_rank, c_pic, c_face, c_t, c_motion)
        if best_alt is not None:
            _, alt_pic, alt_face, alt_t, alt_motion = best_alt
            subjects.append({
                "picture": alt_pic, "face": alt_face, "safe": safe,
                "facing": segment.get("thumbnail_facing"), "subject": f"{segment.get('thumbnail_subject') or 'speaker'}_2",
            })
            frames.append({
                "source_id": segment["source_id"], "source_sha256": segment["source_sha256"],
                "file_seconds": alt_t, "original_seconds": alt_t + segment["source_time_offset"],
                "mouth_motion_score": round(alt_motion, 3) if alt_motion is not None else None,
            })
            used_auto_split = True
    n = len(subjects)
    x_positions = {1: [0], 2: [0, 615], 3: [0, 410, 821]}[n]
    width = {1: 1280, 2: 665, 3: 459}[n]
    canvas = Image.new("RGBA", (1280, 720), "#142344")
    cropped_panes = []
    for index, subject in enumerate(subjects):
        direction = ("right" if index == 0 else "left" if index == n - 1 else None) if n > 1 else None
        pane, geometry = _crop_subject(subject["picture"], subject["face"], subject["safe"], width,
                                       facing=subject["facing"], desired_facing=direction, solo=n == 1)
        frames[index].update(geometry)
        cropped_panes.append(pane)
    if os.environ.get("SA_BOT_KLIPPINGSA_LONG_V3") == "1":
        if n == 2:
            cropped_panes = _harmonize_split_panes_wb(cropped_panes)
        cropped_panes = [_grade_v3_dramatic_pane(p, idx_p, n) for idx_p, p in enumerate(cropped_panes)]
    for index, (pane, x) in enumerate(zip(cropped_panes, x_positions)):
        if index:
            if n == 2 and os.environ.get("SA_BOT_KLIPPINGSA_LONG_V3") == "1":
                canvas.paste(pane, (642, 0))
                glow_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
                gd = ImageDraw.Draw(glow_layer)
                gd.rectangle((624, 0, 656, 720), fill=(255, 145, 25, 130))
                gd.rectangle((632, 0, 648, 720), fill=(255, 208, 71, 220))
                canvas = Image.alpha_composite(canvas, glow_layer.filter(ImageFilter.GaussianBlur(14)))
                div_draw = ImageDraw.Draw(canvas)
                div_draw.rectangle((634, 0, 646, 720), fill="#080B12")
                div_draw.rectangle((637, 0, 643, 720), fill="#FFD047")
                div_draw.rectangle((639, 0, 641, 720), fill="#FFF5C8")
            else:
                mask = Image.new("L", pane.size, 255)
                seam = ImageDraw.Draw(mask)
                seam_w = min(12, x_positions[index-1] + width - x)
                for edge in range(seam_w):
                    seam.line((edge, 0, edge, 720), fill=round(255*edge/max(1, seam_w - 1)))
                canvas.paste(pane, (x, 0), mask)
        else:
            canvas.paste(pane, (x, 0))
    if (
        n > 1
        and (not used_auto_split or project.get("thumbnail_arrow_origin") is not None)
        and not (os.environ.get("SA_BOT_KLIPPINGSA_LONG_V3") == "1" and project.get("thumbnail_arrow_origin") is None)
    ):
        target = frames[-1]
        origin = project.get("thumbnail_arrow_origin", (
            max(20, min(1030, x_positions[-1] + target["face_center_x"] - 180)),
            max(20, min(420, target["face_bottom"] + 8) - 29)))
        if (not isinstance(origin, (list, tuple)) or len(origin) != 2
                or any(type(value) is not int for value in origin)
                or not 0 <= origin[0] <= 1050 or not 0 <= origin[1] <= 420):
            raise ValueError("Thumbnail arrow origin must keep the arrow inside the canvas")
        _arrow(canvas, origin)
    shade = Image.new("RGBA", canvas.size)
    draw = ImageDraw.Draw(shade)
    if os.environ.get("SA_BOT_KLIPPINGSA_LONG_V3") == "1":
        for y in range(440, 720):
            frac = min(1.0, (y - 440) / 230.0)
            draw.line((0, y, 1280, y), fill=(8, 10, 16, round(185 * (frac ** 1.15))))
        # Subtle warm ember spotlight behind lower typography for contrast
        import numpy as np
        hy, hx = np.mgrid[0:720, 0:1280]
        halo = np.exp(-(((hx - 640.0) / 420.0) ** 2 + ((hy - 600.0) / 140.0) ** 2))
        halo_rgba = np.zeros((720, 1280, 4), dtype=np.uint8)
        halo_rgba[:, :, 0] = 220
        halo_rgba[:, :, 1] = 85
        halo_rgba[:, :, 2] = 20
        halo_rgba[:, :, 3] = np.clip(halo * 54.0, 0, 54).astype(np.uint8)
        canvas = Image.alpha_composite(canvas, shade)
        canvas = Image.alpha_composite(canvas, Image.fromarray(halo_rgba, mode="RGBA"))
    else:
        for y in range(385, 720):
            draw.line((0, y, 1280, y), fill=(0, 0, 0, round(218 * ((y - 385) / 334) ** .85)))
        canvas = Image.alpha_composite(canvas, shade)

    font_options = [Path(__file__).resolve().parent / "assets/Montserrat-ExtraBold.ttf",
                    Path(__file__).resolve().parent / "assets/Montserrat-Black.ttf",
                    Path("C:/Windows/Fonts/ariblk.ttf"),
                    Path("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
                    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")]
    font_path = next(path for path in font_options if path.is_file())
    clean_q = raw.strip().replace('"', "").replace("“", "").replace("”", "").strip("'‘’ ")
    clean_q = re.sub(r"[.,;:'‘’]+([!?]+)$", r"\1", clean_q)
    clean_q = re.sub(r"([!?]){2,}$", lambda m: "?!" if ("?" in m.group(0) and "!" in m.group(0)) else m.group(1), clean_q)
    clean_q = re.sub(r"\s+", " ", clean_q).rstrip(".,;:'‘’ ")
    tokens = clean_q.upper().split()
    tokens = [MASKS.get(re.sub(r"[^a-z]", "", token.lower()), token) for token in tokens]
    splitter = project.get("thumbnail_line_break_after")
    if splitter is None:
        splitter = min(range(1, len(tokens)), key=lambda i: abs(len(" ".join(tokens[:i]))-len(" ".join(tokens[i:]))))
    elif type(splitter) is not int or not 1 <= splitter < len(tokens):
        raise ValueError("Thumbnail line break must be inside the verified quote")
    is_v3_thumb = os.environ.get("SA_BOT_KLIPPINGSA_LONG_V3") == "1"
    lines = (
        [" ".join(tokens[:splitter]), " ".join(tokens[splitter:])]
        if is_v3_thumb
        else ["“" + " ".join(tokens[:splitter]), " ".join(tokens[splitter:]) + "”"]
    )
    shadow = Image.new("RGBA", canvas.size)
    positions = [(640, 434), (640, 572)] if is_v3_thumb else [(68, 440), (68, 560)]
    q_anchor = "mt" if is_v3_thumb else "lt"
    max_line_w = 1150 if is_v3_thumb else 990
    max_font_sz = 148 if is_v3_thumb else 120
    styles = []
    for line in lines:
        for size in range(max_font_sz, 27, -2):
            font = ImageFont.truetype(str(font_path), size)
            if font.getlength(line) <= max_line_w:
                break
        styles.append(font)
    sh_off_x, sh_off_y, sh_blur = (8, 10, 18) if is_v3_thumb else (6, 7, 12)
    for line, (x, y), font in zip(lines, positions, styles):
        if is_v3_thumb:
            ImageDraw.Draw(shadow).text((x + 3, y + 4), line, font=font, fill=(0, 0, 0, 220), stroke_width=8, stroke_fill=(0, 0, 0, 220), anchor=q_anchor)
            ImageDraw.Draw(shadow).text((x + 6, y + 8), line, font=font, fill=(0, 0, 0, 240), stroke_width=10, stroke_fill=(0, 0, 0, 240), anchor=q_anchor)
        ImageDraw.Draw(shadow).text((x + sh_off_x, y + sh_off_y), line, font=font, fill=(0, 0, 0, 248), anchor=q_anchor)
    canvas = Image.alpha_composite(canvas, shadow.filter(ImageFilter.GaussianBlur(sh_blur)))
    line_colors = ("#FFFFFF", "#FFD047") if is_v3_thumb else ("#FFFFFF", "#FF1212")
    stroke_w = 10 if is_v3_thumb else 4
    for idx_l, (line, xy, color, font) in enumerate(zip(lines, positions, line_colors, styles)):
        ImageDraw.Draw(canvas).text(xy, line, font=font, fill=color, stroke_width=stroke_w, stroke_fill="#050505", anchor=q_anchor)
        if is_v3_thumb and idx_l == 1:
            import numpy as np
            fill_mask = Image.new("L", canvas.size, 0)
            ImageDraw.Draw(fill_mask).text(xy, line, font=font, fill=255, stroke_width=0, anchor=q_anchor)
            y_row = np.linspace(0.0, 1.0, canvas.height, dtype=np.float32)[:, None]
            t_grad = np.clip((y_row - float(xy[1])) / max(60.0, float(font.size)), 0.0, 1.0)
            grad_rgb = np.zeros((canvas.height, canvas.width, 3), dtype=np.uint8)
            grad_rgb[:, :, 0] = 255
            grad_rgb[:, :, 1] = np.clip(244.0 - 104.0 * t_grad, 140.0, 244.0).astype(np.uint8)
            grad_rgb[:, :, 2] = np.clip(160.0 * (1.0 - t_grad) ** 1.4 + 24.0 * t_grad, 24.0, 165.0).astype(np.uint8)
            canvas.paste(Image.fromarray(grad_rgb, mode="RGB"), (0, 0), fill_mask)
    ctx_tag = re.sub(r"\s+", " ", str(project.get("thumbnail_context_tag") or "").strip()).upper()[:24]
    if is_v3_thumb and ctx_tag:
        ctx_font = ImageFont.truetype(str(font_path), 44)
        for sz_c in range(44, 32, -2):
            ctx_font = ImageFont.truetype(str(font_path), sz_c)
            if ctx_font.getlength(ctx_tag) <= 1100:
                break
        ctx_w = int(round(ctx_font.getlength(ctx_tag)))
        px0 = max(40, 640 - (ctx_w // 2 + 34))
        px1 = min(1240, 640 + (ctx_w // 2 + 34))
        ctx_sh = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        ImageDraw.Draw(ctx_sh).rounded_rectangle((px0 + 2, 352, px1 + 2, 422), radius=16, fill=(0, 0, 0, 210))
        canvas = Image.alpha_composite(canvas, ctx_sh.filter(ImageFilter.GaussianBlur(10)))
        ctx_draw = ImageDraw.Draw(canvas)
        ctx_draw.rounded_rectangle((px0, 346, px1, 416), radius=16, fill="#E11D2E", outline="#FFE066", width=4)
        ctx_draw.text((640, 381), ctx_tag, font=ctx_font, fill="#FFFFFF", anchor="mm")
    if is_v3_thumb:
        brand_font = ImageFont.truetype(str(font_path), 24)
        bw = int(round(brand_font.getlength("KLIPPING SA"))) + 32
        b_sh = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        ImageDraw.Draw(b_sh).rounded_rectangle((28, 25, 28 + bw, 71), radius=11, fill=(0, 0, 0, 180))
        canvas = Image.alpha_composite(canvas, b_sh.filter(ImageFilter.GaussianBlur(6)))
        brand_draw = ImageDraw.Draw(canvas)
        brand_draw.rounded_rectangle((24, 20, 24 + bw, 66), radius=11, fill=(10, 14, 22, 236), outline="#FFD047", width=3)
        brand_draw.text((24 + bw // 2, 43), "KLIPPING SA", font=brand_font, fill="#FFD047", anchor="mm")
    top_q_raw = str(project.get("thumbnail_quote_top") or "").strip().rstrip(".")
    if n == 2 and top_q_raw and 2 <= len(top_q_raw.split()) <= 6:
        top_toks = [MASKS.get(re.sub(r"[^a-z]", "", tok.lower()), tok) for tok in top_q_raw.upper().split()]
        top_split = min(range(1, len(top_toks)), key=lambda i: abs(len(" ".join(top_toks[:i])) - len(" ".join(top_toks[i:]))))
        top_lines = ["“" + " ".join(top_toks[:top_split]), " ".join(top_toks[top_split:]) + "”"]
        top_colors = ("#FFFFFF", "#FFD047") if is_v3_thumb else ("#FFFFFF", "#FF1212")
        for t_line, t_xy, t_color in zip(top_lines, ((675, 280), (675, 345)), top_colors):
            t_font = None
            for t_size in range(72, 24, -2):
                t_font = ImageFont.truetype(str(font_path), t_size)
                if t_font.getlength(t_line) <= 565:
                    break
            if t_font is not None:
                ImageDraw.Draw(canvas).text(t_xy, t_line, font=t_font, fill=t_color, stroke_width=4 if is_v3_thumb else 3, stroke_fill="#050505", anchor="lt")
    if is_v3_thumb and project.get("thumbnail_show_top_badge") is True:
        badge_draw = ImageDraw.Draw(canvas)
        top_badge_txt = re.sub(r"\s+", " ", str(project.get("thumbnail_badge") or "").strip()).upper()[:22]
        if top_badge_txt and 2 <= len(top_badge_txt) <= 22:
            tb_font = ImageFont.truetype(str(font_path), 54)
            tb_w = int(round(tb_font.getlength(top_badge_txt))) + 48
            tx1 = 1256
            tx0 = max(580, tx1 - tb_w)
            ty0, ty1 = 20, 104
            badge_draw.rounded_rectangle((tx0, ty0, tx1, ty1), radius=16, fill=(14, 18, 28, 248), outline="#FFD047", width=6)
            badge_draw.text((tx0 + 24, ty0 + 14), top_badge_txt, font=tb_font, fill="#FFD047", anchor="lt")
    canvas.convert("RGB").save(destination, quality=91, optimize=True)
    if destination.stat().st_size > 2_000_000:
        raise ValueError("Thumbnail exceeds the byte limit")
    return {"path": str(destination), "sha256": file_sha(destination), "frames": frames, "quote": raw,
            "quote_source_interval": [quote_start, quote_end], "quote_rms": rms,
            "subjects": n, "font": font_path.name, "dimensions": [1280, 720]}
