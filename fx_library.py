"""Pillow-based graphic cards. Every asset is rendered once and re-used by FFmpeg."""
from __future__ import annotations
import json, os, re
from pathlib import Path
from typing import Any

DEFAULT_STYLE = {
    "gold": "#FFC857", "green": "#20C997", "charcoal": "#101217", "white": "#FFFFFF",
    "muted": "#C9CED8", "font": "Arial Black", "font_fallback": "Impact", "corner_radius": 24,
}


def load_style(path: str | Path) -> dict:
    try:
        raw = json.loads(Path(path).read_text("utf-8"))
        if not isinstance(raw, dict): raw = {}
    except (OSError, json.JSONDecodeError): raw = {}
    out = dict(DEFAULT_STYLE); out.update({k: v for k, v in raw.items() if k in DEFAULT_STYLE})
    for key in ("gold", "green", "charcoal", "white", "muted"):
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", str(out[key])): out[key] = DEFAULT_STYLE[key]
    return out


def _font(size: int, bold: bool = True):
    from PIL import ImageFont
    choices = [
        r"C:\Windows\Fonts\ariblk.ttf", r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\impact.ttf",
        "/usr/share/fonts/truetype/msttcorefonts/Arial_Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
    ]
    for p in choices:
        try:
            if Path(p).is_file(): return ImageFont.truetype(p, max(10, int(size)))
        except Exception: pass
    return ImageFont.load_default()


def _rgba(hex_colour: str, alpha: int = 255):
    return tuple(int(hex_colour[i:i+2], 16) for i in (1, 3, 5)) + (max(0, min(255, int(alpha))),)


def _fit_image(image_path: str | Path, size: tuple[int, int], *, preserve_extent: bool = False):
    from PIL import Image, ImageOps, ImageDraw
    with Image.open(image_path) as im:
        im = im.convert("RGBA")
        # Preserve curated transparent cutouts. Opaque photos become a deliberate framed insert.
        alpha = im.getchannel("A")
        if alpha.getextrema() == (255, 255) and not preserve_extent:
            im = ImageOps.fit(im, size, method=Image.Resampling.LANCZOS, centering=(0.5, 0.36))
        else:
            im.thumbnail(size, Image.Resampling.LANCZOS)
            canvas = Image.new("RGBA", size, (0, 0, 0, 0))
            canvas.alpha_composite(im, ((size[0]-im.width)//2, (size[1]-im.height)//2))
            im = canvas
        if preserve_extent:
            return im  # Source corners (including credits/watermarks) stay visible.
        mask = Image.new("L", size, 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, size[0]-1, size[1]-1), radius=max(8, size[0]//20), fill=255)
        im.putalpha(Image.composite(im.getchannel("A"), Image.new("L", size, 0), mask))
        return im


def render_pullup_card(output: str | Path, *, label: str, role: str = "", image_path: str | Path | None = None,
                       width: int = 520, height: int = 330, style: dict | None = None,
                       preserve_image_extent: bool = False) -> str:
    from PIL import Image, ImageDraw
    style = {**DEFAULT_STYLE, **(style or {})}; w, h = max(160, int(width)), max(100, int(height))
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0)); d = ImageDraw.Draw(canvas)
    radius = min(26, h//7)
    d.rounded_rectangle((2, 2, w-3, h-3), radius=radius, fill=_rgba(style["charcoal"], 238),
                         outline=_rgba(style["gold"], 250), width=max(3, w//180))
    pad = max(12, w//24); image_w = int(w * 0.36) if image_path else 0
    if image_path:
        try:
            pic = _fit_image(image_path, (image_w, h - pad*2), preserve_extent=preserve_image_extent)
            canvas.alpha_composite(pic, (pad, pad))
        except Exception:
            image_w = 0
    text_x = pad*2 + image_w if image_w else pad
    text_w = w - text_x - pad
    label_text = str(label or "").strip()[:72]
    role_text = str(role or "").strip()[:70]
    fs = max(16, min(34, int(h * 0.16)))
    d = ImageDraw.Draw(canvas)
    label_font = _font(fs); role_font = _font(max(12, int(fs*0.56)), False)
    # At most two title lines and one neutral role line.
    tokens, lines, line = label_text.split(), [], ""
    for token in tokens:
        test = (line + " " + token).strip()
        if d.textbbox((0, 0), test, font=label_font)[2] <= text_w: line = test
        else:
            if line: lines.append(line)
            line = token
        if len(lines) >= 2: break
    if line and len(lines) < 2: lines.append(line)
    y = int(h*0.25) if len(lines) == 1 else int(h*0.13)
    for txt in lines[:2]:
        d.text((text_x, y), txt, font=label_font, fill=_rgba(style["white"]), stroke_width=1, stroke_fill=(0,0,0,190))
        y += int(fs*1.12)
    if role_text:
        role_text = role_text[:50]
        d.text((text_x, min(h- int(h*.25), y + h*0.04)), role_text, font=role_font, fill=_rgba(style["muted"]))
    d.rounded_rectangle((text_x, h-int(h*.19), min(w-pad, text_x+max(45, int(text_w*.48))), h-int(h*.19)+5), radius=2,
                         fill=_rgba(style["green"]))
    out = Path(output); out.parent.mkdir(parents=True, exist_ok=True); canvas.save(out, "PNG")
    return str(out)


def render_lower_third(output: str | Path, *, label: str, role: str = "", width: int = 1000,
                       height: int = 210, style: dict | None = None) -> str:
    return render_pullup_card(output, label=label, role=role, image_path=None,
                              width=width, height=height, style=style)


def render_chapter_tag(output: str | Path, *, text: str, width: int = 900,
                       height: int = 150, style: dict | None = None) -> str:
    from PIL import Image, ImageDraw
    style = {**DEFAULT_STYLE, **(style or {})}; w, h = max(180, int(width)), max(70, int(height))
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    d.rounded_rectangle((2,2,w-3,h-3), radius=h//4, fill=_rgba(style["charcoal"], 228), outline=_rgba(style["gold"]), width=3)
    d.rounded_rectangle((2,2,12,h-3), radius=4, fill=_rgba(style["green"]))
    text = " ".join(str(text or "").split()[:7]); font = _font(max(20, int(h*.36)))
    d.text((w*.055, (h-d.textbbox((0,0), text, font=font)[3])//2), text, font=font, fill=_rgba(style["white"]))
    out = Path(output); out.parent.mkdir(parents=True, exist_ok=True); im.save(out, "PNG"); return str(out)



def render_timeline_card(output: str | Path, *, text: str, width: int = 1200,
                         height: int = 260, style: dict | None = None) -> str:
    """Render a timeline strip using only dates/events explicitly present in the text.

    Separate milestones with |, ;, or →. If no separators are supplied, render a single
    labelled event rather than inventing missing dates or milestones.
    """
    from PIL import Image, ImageDraw
    style = {**DEFAULT_STYLE, **(style or {})}
    w, h = max(320, int(width)), max(110, int(height))
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    gold, green = _rgba(style["gold"], 250), _rgba(style["green"], 250)
    dark = _rgba(style["charcoal"], 238); white = _rgba(style["white"], 255); muted = _rgba(style["muted"], 255)
    d.rounded_rectangle((2, 2, w-3, h-3), radius=max(14, h//10), fill=dark, outline=gold, width=3)
    raw = str(text or "").strip()[:300]
    pieces = [" ".join(x.split()) for x in __import__("re").split(r"\s*(?:\||;|→|->)\s*", raw) if x.strip()]
    pieces = pieces[:3] or ["Timeline"]
    pad = int(w*.055); left = pad; right = w-pad
    line_y = int(h*.58)
    if len(pieces) == 1:
        font = _font(max(20, int(h*.22)))
        label = pieces[0][:72]
        bbox = d.textbbox((0,0), label, font=font)
        d.text(((w-(bbox[2]-bbox[0]))//2, int(h*.18)), label, font=font, fill=white)
        d.line((left, line_y, right, line_y), fill=gold, width=4)
        for x in (int(w*.25), int(w*.5), int(w*.75)):
            rr=max(6, int(h*.035)); d.ellipse((x-rr,line_y-rr,x+rr,line_y+rr), fill=green, outline=white, width=2)
    else:
        d.line((left, line_y, right, line_y), fill=gold, width=4)
        gap=(right-left)/max(1,len(pieces)-1)
        for i, label in enumerate(pieces):
            x=int(left+i*gap); rr=max(7,int(h*.04))
            d.ellipse((x-rr,line_y-rr,x+rr,line_y+rr), fill=green if i%2==0 else gold, outline=white, width=2)
            font=_font(max(15,min(24,int(h*.12))))
            words=label.split(); rows=[]; row=""
            max_width=max(80,int(gap*.92))
            for word in words:
                candidate=(row+" "+word).strip()
                if row and d.textbbox((0,0),candidate,font=font)[2] > max_width:
                    rows.append(row); row=word
                else: row=candidate
                if len(rows)>=2: break
            if row and len(rows)<2: rows.append(row)
            yy=int(h*.12) if i%2==0 else int(h*.70)
            for row_text in rows[:2]:
                bbox=d.textbbox((0,0),row_text,font=font); tw=bbox[2]-bbox[0]
                d.text((max(6,min(w-tw-6,x-tw//2)), yy),row_text,font=font,fill=white if i%2==0 else muted)
                yy+=int(font.size*1.05)
    out=Path(output); out.parent.mkdir(parents=True, exist_ok=True); im.save(out,"PNG"); return str(out)

def render_quote_card(output: str | Path, *, text: str, source: str = "", width: int = 1100,
                      height: int = 280, style: dict | None = None) -> str:
    role = ("“" + " ".join(str(text or "").split()[:7]) + "”")[:160]
    if source: role += "  ·  " + str(source)[:60]
    return render_pullup_card(output, label=role, role="SOURCE QUOTE", image_path=None,
                              width=width, height=height, style=style)


def render_short_effect_overlay(output: str | Path, *, effect_type: str, text: str = "",
                                reason: str = "emphasis", intensity: int = 1,
                                width: int = 500, height: int = 230,
                                style: dict | None = None) -> str:
    """Render a compact, transparent Shorts graphic. The compiler places it face-safely."""
    from PIL import Image, ImageDraw
    style = {**DEFAULT_STYLE, **(style or {})}
    kind = str(effect_type or "kinetic_text").lower().strip()
    allowed = {"whip", "highlight_box", "kinetic_text", "stat_pop", "date_stamp", "quote_card", "emoji_pop"}
    if kind not in allowed:
        raise ValueError(f"unsupported overlay effect: {kind}")
    w, h = max(220, min(600, int(width))), max(110, min(300, int(height)))
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    gold = _rgba(style["gold"], 248); green = _rgba(style["green"], 245)
    dark = _rgba(style["charcoal"], 228); white = _rgba(style["white"], 255)
    radius = max(16, int(h * 0.13))
    if kind == "whip":
        # Graphic speed streak; no external asset needed.
        d.rounded_rectangle((4, h//3, w-4, h*2//3), radius=radius, fill=dark, outline=gold, width=3)
        for j in range(3):
            yy = h//2 - (2-j)*12
            d.line((w*.12, yy, w*.82, yy-18), fill=gold if j == 1 else green, width=max(3, 7-j))
        label = "SWISH" if not text else " ".join(str(text).split()[:3])
    elif kind == "highlight_box":
        # A non-claim visual cue in the safe corner; it does not pretend to identify a target.
        d.rounded_rectangle((5, 5, w-6, h-6), radius=radius, fill=(16,18,23,75), outline=gold, width=max(4, w//95))
        leg = max(18, min(w,h)//5)
        for x0, y0, sx, sy in ((8,8,1,1),(w-9,8,-1,1),(8,h-9,1,-1),(w-9,h-9,-1,-1)):
            d.line((x0,y0,x0+sx*leg,y0), fill=green, width=max(4,w//80))
            d.line((x0,y0,x0,y0+sy*leg), fill=green, width=max(4,w//80))
        label = "LOOK HERE" if not text else " ".join(str(text).split()[:4])
    elif kind == "emoji_pop":
        # Draw a stylized lightning sticker, avoiding platform-dependent emoji fonts.
        points = [(w*.50,h*.08),(w*.36,h*.48),(w*.49,h*.48),(w*.42,h*.92),(w*.68,h*.37),(w*.54,h*.37)]
        d.polygon(points, fill=gold, outline=white)
        d.ellipse((w*.12,h*.22,w*.30,h*.42), fill=green, outline=white, width=3)
        d.ellipse((w*.75,h*.60,w*.88,h*.74), fill=gold, outline=white, width=2)
        label = "POP" if not text else " ".join(str(text).split()[:3])
    else:
        label = " ".join(str(text or "KEY MOMENT").split()[:7])
        d.rounded_rectangle((3, 3, w-4, h-4), radius=radius, fill=dark, outline=gold, width=max(3, w//150))
        d.rounded_rectangle((3, 3, max(12,int(w*.035)), h-4), radius=max(2,radius//3), fill=green)
        font_size = int(h * (0.38 if kind in {"kinetic_text", "stat_pop"} else 0.28))
        font = _font(max(18, min(54, font_size)))
        max_width = w - int(w*.14)
        words, lines, line = label.split(), [], ""
        for word in words:
            candidate = (line + " " + word).strip()
            if d.textbbox((0,0), candidate, font=font)[2] <= max_width:
                line = candidate
            else:
                if line: lines.append(line)
                line = word
            if len(lines) >= 2: break
        if line and len(lines) < 2: lines.append(line)
        yy = (h - len(lines)*int(font_size*1.08))//2
        for ln in lines[:2]:
            bbox = d.textbbox((0,0), ln, font=font, stroke_width=1)
            tw = bbox[2] - bbox[0]
            d.text(((w-tw)//2, yy), ln, font=font, fill=white, stroke_width=1, stroke_fill=(0,0,0,210))
            yy += int(font_size*1.08)
        # Accent notch is the same family used by pull-up cards.
        d.rounded_rectangle((int(w*.12), h-int(h*.15), int(w*.43), h-int(h*.15)+4), radius=2, fill=green)
    out = Path(output); out.parent.mkdir(parents=True, exist_ok=True); im.save(out, "PNG")
    return str(out)
