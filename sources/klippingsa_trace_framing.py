"""Frame-driven Short camera choices, without cutting the source audio."""
from statistics import median

from newsroom.common import file_sha, write_json


def _even(value):
    return int(value) // 2 * 2


def plan_short_camera(media, start, end, word_edges, source_sha, receipt_path, *, scene_aware=False):
    if scene_aware:
        from .klippingsa_speaker_framing import plan_speaker_camera
        return plan_speaker_camera(media, start, end, word_edges, source_sha, receipt_path)
    import cv2

    duration = end - start
    camera = cv2.VideoCapture(str(media))
    samples = []
    detector = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_alt2.xml")
    try:
        width = int(camera.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(camera.get(cv2.CAP_PROP_FRAME_HEIGHT))
        if detector.empty() or min(width, height) < 128 or width % 2 or height % 2:
            return None
        for index in range(9):
            seconds = start + duration * (index + .5) / 9
            camera.set(cv2.CAP_PROP_POS_MSEC, seconds * 1000)
            ok, frame = camera.read()
            if not ok:
                continue
            gray = cv2.equalizeHist(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))
            faces = detector.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=4, minSize=(28, 28))
            if len(faces):
                x, y, w, h = map(int, max(faces, key=lambda face: face[2] * face[3]))
                samples.append((round(seconds, 3), x, y, w, h))
    finally:
        camera.release()
    if len(samples) < 4:
        return None
    scale = min(width // 18, height // 32)
    center_x = median(a + w / 2 for _, a, _, w, _ in samples)
    center_y = median(b + h / 2 for _, _, b, _, h in samples)

    def crop(units):
        cw, ch = units * 18, units * 32
        x = _even(min(max(0, center_x - cw / 2), width - cw))
        y = _even(min(max(0, center_y - ch * .37), height - ch))
        visible = sum(x + 4 <= a and a + w <= x + cw - 4 and y + 4 <= b and b + h <= y + ch - 4
                      for _, a, b, w, h in samples)
        return [x, y, cw, ch], visible

    broad, broad_visible = crop(scale)
    close, visible = crop(max(3, round(scale * .72)))
    if visible * 5 < len(samples) * 4 or broad_visible * 5 < len(samples) * 4:
        return None

    # Change only picture geometry. Choose nearby speech edges for the cuts.
    edges = sorted({round(value - start, 3) for value in word_edges if start + 1 < value < end - 1})
    breaks = [0.0]
    while duration - breaks[-1] > 3.65 and len(breaks) < 23:
        possible = [edge for edge in edges if 1.3 <= edge - breaks[-1] <= 2.8]
        if not possible:
            break
        breaks.append(min(possible, key=lambda edge: abs(edge - breaks[-1] - 2.1)))
    breaks.append(round(duration, 3))
    if len(breaks) < 4:
        return None
    shots = [{"start": a, "end": b, "crop_pixels": broad if index % 2 == 0 else close}
             for index, (a, b) in enumerate(zip(breaks, breaks[1:]))]
    write_json(receipt_path, {"source_sha256": source_sha, "source_frames": samples,
                             "crop_contained_face_frames": visible, "shots": shots})
    return {"enabled": True, "source_sha256": source_sha, "source_dimensions": [width, height],
            "reviewed_source_start": start, "reviewed_source_end": end, "top_label": "",
            "reviewer": "Automated OpenCV face-box and coverage check",
            "portrait_crop_only": True, "fit_uncropped_source": False, "shots": shots,
            "visual_evidence": {"path": str(receipt_path), "sha256": file_sha(receipt_path)}}
