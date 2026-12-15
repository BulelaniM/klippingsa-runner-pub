"""Local YuNet observations and landmark-anchored mouth-motion measurements."""
from newsroom.common import file_sha
from klippingsa_story_paths import DATA_ROOT

MODEL_SHA = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"


def foreground_faces(boxes, source_height, *, relative_prominence=False):
    """Pixel-size eligibility for framing, not a claim that excluded faces are art."""
    if relative_prominence and boxes:
        max_fh = max(b[3] for b in boxes)
        minimum = max(source_height * .08, max_fh * .35)
    else:
        minimum = source_height * .05
    return ([box for box in boxes if box[3] >= minimum],
            [box for box in boxes if box[3] < minimum])


def create_detector():
    import cv2

    path = DATA_ROOT / "cache/models/yunet/face_detection_yunet_2023mar.onnx"
    if not path.is_file() or file_sha(path) != MODEL_SHA:
        raise ValueError("Verified local YuNet model is unavailable")
    return cv2.FaceDetectorYN.create(str(path), "", (320, 320), .65, .3)


def detect_faces(detector, frame, *, include_scores=False):
    height, width = frame.shape[:2]
    detector.setInputSize((width, height))
    _, rows = detector.detect(frame)
    records = {}
    scores = {}
    for row in ([] if rows is None else rows):
        box = tuple(int(round(float(value))) for value in row[:4])
        x, y, fw, fh = box
        if fw > 0 and fh > 0 and x >= 0 and y >= 0 and x + fw <= width and y + fh <= height:
            records[box] = [float(value) for value in row[4:14]]
            scores[box] = float(row[-1])
    return (list(records), records, scores) if include_scores else (list(records), records)


def landmark_mouth_motion(first, face_a, points_a, second, face_b, points_b):
    import numpy as np
    from PIL import Image

    if not points_a or not points_b:
        return 0.0
    ax, ay, aw, ah = face_a
    bx, by, bw, bh = face_b
    if (abs(ax - bx) > aw * .2 or abs(ay - by) > ah * .2
            or abs(aw - bw) > aw * .2 or abs(ah - bh) > ah * .2):
        return 0.0

    def region(image, box, points):
        x, y, width, height = box
        mouth_x = (points[6] + points[8]) / 2
        mouth_y = (points[7] + points[9]) / 2
        bounds = (max(0, mouth_x - width * .3), max(0, mouth_y - height * .16),
                  min(image.width, mouth_x + width * .3), min(image.height, mouth_y + height * .16))
        mouth = np.asarray(image.crop(bounds).convert("L").resize((64, 32), Image.Resampling.BILINEAR), dtype=float)
        upper = np.asarray(image.crop((x, y, x + width, y + height * .45)).convert("L").resize(
            (64, 32), Image.Resampling.BILINEAR), dtype=float)
        return mouth, upper

    mouth_a, upper_a = region(first, face_a, points_a)
    mouth_b, upper_b = region(second, face_b, points_b)
    mouth_delta = float(np.abs(mouth_a - mouth_b).mean())
    return mouth_delta - 1.15 * float(np.abs(upper_a - upper_b).mean()) if mouth_delta >= 4 else 0.0
