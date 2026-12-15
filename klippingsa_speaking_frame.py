"""Reject thumbnail frames that only show a still portrait during dialogue."""


def mouth_motion(first, face_a, second, face_b):
    """Measure motion local to the mouth across two stable face observations."""
    import numpy as np
    from PIL import Image

    if face_a is None or face_b is None:
        return 0.0
    ax, ay, aw, ah = face_a
    bx, by, bw, bh = face_b
    if (abs(ax - bx) > aw * .12 or abs(ay - by) > ah * .12
            or abs(aw - bw) > aw * .15 or abs(ah - bh) > ah * .15):
        return 0.0

    def crop(image, face):
        x, y, width, height = face
        box = tuple(round(value * scale) for value, scale in zip(
            (x, y, x + width, y + height), (image.width, image.height, image.width, image.height)))
        return np.asarray(image.crop(box).convert('L').resize((96, 96), Image.Resampling.BILINEAR), dtype=np.float32)

    delta = np.abs(crop(first, face_a) - crop(second, face_b))
    lower = float(delta[59:86, 25:72].mean())
    upper = float(delta[25:51, 18:79].mean())
    return lower - 1.15 * upper if lower >= 4 else 0.0
