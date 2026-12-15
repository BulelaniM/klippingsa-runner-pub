"""Clean, phone-readable editorial thumbnails for Editorial Pro.

Uses only locally extracted source frames and Pillow; no stock images are invented.
Each thumbnail is a separate 1280x720 image with a restrained title band.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

W, H = 1280, 720
ACCENT = (255, 181, 58)
WHITE = (250, 250, 246)
INK = (12, 14, 18)


def clean_headline(text: str, max_words: int = 4) -> str:
    """Normalize thumbnail text to at most four words, retaining meaning when possible."""
    text = re.sub(r"https?://\S+", "", str(text or ""))
    text = re.sub(r"[#@][\w-]+", "", text)
    text = re.sub(r"[^A-Za-z0-9À-ž'’!? -]", " ", text)
    words = re.sub(r"\s+", " ", text).strip(" -!?.").split()
    if not words:
        return "THE FULL STORY"
    # Drop low-information framing words first, rather than blindly retaining them.
    low_value = {"the", "a", "an", "full", "episode", "video", "story", "explained", "what", "about"}
    while len(words) > max_words:
        drop = next((i for i, word in enumerate(words[:-1]) if word.lower().strip(".,!? ") in low_value), None)
        if drop is not None:
            words.pop(drop)
        else:
            words.pop()
    return " ".join(words).upper()


def _font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        "C:/Windows/Fonts/Arialbd.ttf" if bold else "C:/Windows/Fonts/Arial.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/impact.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    )
    for item in candidates:
        try:
            return ImageFont.truetype(item, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _fit_crop(im: Image.Image, size: tuple[int, int], focus: tuple[float, float] = (0.5, 0.5)) -> Image.Image:
    im = im.convert("RGB")
    tw, th = size
    scale = max(tw / im.width, th / im.height)
    nw, nh = max(tw, round(im.width * scale)), max(th, round(im.height * scale))
    im = im.resize((nw, nh), Image.Resampling.LANCZOS)
    fx, fy = min(1.0, max(0.0, focus[0])), min(1.0, max(0.0, focus[1]))
    x = int(fx * nw - tw / 2); y = int(fy * nh - th / 2)
    x = min(max(0, x), nw - tw); y = min(max(0, y), nh - th)
    return im.crop((x, y, x + tw, y + th))


def _wrap_two_lines(draw: ImageDraw.ImageDraw, words: list[str], font: Any, max_width: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = (current + " " + word).strip()
        if not current or draw.textbbox((0, 0), candidate, font=font, stroke_width=0)[2] <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def compose_thumbnail(primary_path: str | Path, output_path: str | Path, headline: str,
                      secondary_path: str | Path | None = None,
                      primary_focus: tuple[float, float] = (0.5, 0.5),
                      secondary_focus: tuple[float, float] = (0.5, 0.5),
                      max_words: int = 4) -> dict[str, Any]:
    """Create a split-frame thumbnail (when a distinct second frame exists) with restrained type."""
    primary = Path(primary_path)
    if not primary.is_file():
        raise FileNotFoundError(primary)
    text = clean_headline(headline, max_words=max(2, min(4, int(max_words))))
    with Image.open(primary) as im:
        primary_im = im.convert("RGB")
    secondary_im = None
    if secondary_path and Path(secondary_path).is_file() and Path(secondary_path).resolve() != primary.resolve():
        try:
            with Image.open(secondary_path) as im:
                secondary_im = im.convert("RGB")
        except OSError:
            secondary_im = None

    # Images dominate the top 72%; typography stays in its own lower band instead of
    # covering the main subject or repeating a huge headline across three lines.
    image_h = 515
    canvas = Image.new("RGB", (W, H), INK)
    if secondary_im is not None:
        left_w = 720
        right_w = W - left_w
        left = _fit_crop(primary_im, (left_w, image_h), primary_focus)
        right = _fit_crop(secondary_im, (right_w, image_h), secondary_focus)
        canvas.paste(left, (0, 0)); canvas.paste(right, (left_w, 0))
        # Thin divider, no gratuitous frame/glow.
        draw = ImageDraw.Draw(canvas)
        draw.rectangle((left_w - 3, 0, left_w + 2, image_h), fill=ACCENT)
    else:
        canvas.paste(_fit_crop(primary_im, (W, image_h), primary_focus), (0, 0))

    # Mild contrast and edge-darkening help the lower headline band feel connected.
    img_top = canvas.crop((0, 0, W, image_h))
    img_top = ImageEnhance.Contrast(img_top).enhance(1.06)
    img_top = ImageEnhance.Color(img_top).enhance(0.94)
    img_top = ImageEnhance.Sharpness(img_top).enhance(1.08)
    canvas.paste(img_top, (0, 0))

    # Solid lower panel is deliberately clean: prevents subtitle/news-banner clutter.
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, image_h, W, H), fill=(12, 14, 18))
    draw.rectangle((0, image_h, W, image_h + 7), fill=ACCENT)
    draw.rounded_rectangle((52, 557, 65, 682), radius=5, fill=ACCENT)

    words = text.split()
    font_size = 78
    lines: list[str] = []
    while font_size >= 44:
        font = _font(font_size, True)
        lines = _wrap_two_lines(draw, words, font, 1130)
        if len(lines) <= 2 and all(draw.textbbox((0, 0), line, font=font, stroke_width=2)[2] <= 1130 for line in lines):
            break
        font_size -= 2
    if len(lines) > 2:
        # Always preserve the four-word cap; force the two-line layout by narrowing type.
        words = words[:4]
        for font_size in range(min(font_size, 42), 33, -1):
            font = _font(font_size, True)
            lines = _wrap_two_lines(draw, words, font, 1130)
            if len(lines) <= 2:
                break
    font = _font(max(34, font_size), True)
    line_h = max(42, int(font_size * 1.05))
    total_h = line_h * len(lines)
    y = image_h + (H - image_h - total_h) // 2 - 1
    for idx, line in enumerate(lines):
        # One accent line at most; no giant black outline on every letter.
        fill = ACCENT if (len(lines) > 1 and idx == 1) else WHITE
        draw.text((94, y + idx * line_h), line, font=font, fill=fill,
                  stroke_width=2, stroke_fill=(0, 0, 0))
    # A very subtle edge vignette on the source image only; don't add filters to text.
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output, format="JPEG", quality=93, optimize=True, progressive=True, subsampling=0)
    with Image.open(output) as check:
        if check.size != (1280, 720):
            raise RuntimeError(f"Thumbnail has unexpected dimensions: {check.size}")
    return {"path": str(output), "width": W, "height": H, "headline": text,
            "word_count": len(text.split()), "layout": "split" if secondary_im is not None else "single-frame",
            "file_bytes": output.stat().st_size}
