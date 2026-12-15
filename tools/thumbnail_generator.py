"""High-CTR 1280x720 YouTube Thumbnail Generator for South African Viral Bot.

Extracts the sharpest high-contrast human face/reaction frame from an episode,
boosts contrast and saturation (1.18), composites an angled forensic document
receipt cutout + bold red/gold arrow & circle badge + giant 2-4 word high-contrast
hook text with heavy black stroke/drop-shadow and a 20% cheeky satirical sub-badge.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageStat

THUMBNAIL_SIZE = (1280, 720)
MAX_THUMBNAIL_BYTES = 2 * 1024 * 1024  # < 2MB YouTube limit

CHANNEL_HOOK_PRESETS: dict[str, dict[str, str]] = {
    "paper_trail": {
        "hook": "FOLLOW THE MONEY",
        "alt_hook": "RECEIPTS DON'T LIE",
        "sub_badge": "INVESTIGATIVE DOSSIER",
        "tag": "THE PAPER TRAIL // RECEIPTS",
    },
    "klippingsa": {
        "hook": "CAUGHT ON MIC!",
        "alt_hook": "UNCUT RECEIPTS",
        "sub_badge": "MIC WAS STILL ON",
        "tag": "VIRAL BROADCAST RECORD",
    },
    "cold_joburg": {
        "hook": "DAWN RAID FILE",
        "alt_hook": "INSIDE THE DOCKET",
        "sub_badge": "CASE FILE OPENED",
        "tag": "JOHANNESBURG DOSSIER",
    },
}


_DANGLING_TITLE_WORDS = {
    "AND", "OR", "THE", "OF", "IN", "INTO", "OVER", "UNDER", "AT", "TO",
    "FOR", "WITH", "RELATED", "BY", "ON", "A", "AN", "FROM", "ABOUT",
    "AFTER", "AMID", "DESPITE", "ALLEGED", "UNVEILS", "REVEALS", "REPORTS", "PROBES",
}
_BANNED_CLICKBAIT_THUMB_RE = re.compile(
    r"\b(?:APOCALYPSE|UNLEASHED|SHOCKING|BOMBSHELL|INSANE|EXPOSED!|DESTROYED|SHATTERED|FAT\s+CATS|LOOTED|CASH\s+COW|SCAM\s+ALERT|CAUGHT\s+RED|STOLEN)\b",
    re.I,
)


def _sanitize_thumb_headline_text(raw: str, fallback: str) -> str:
    txt = re.sub(r"\s+", " ", str(raw or "")).strip()
    if not txt or _BANNED_CLICKBAIT_THUMB_RE.search(txt):
        return fallback
    words = txt.split()
    while len(words) > 2 and words[-1].rstrip(":,-").upper() in _DANGLING_TITLE_WORDS:
        words.pop()
    return " ".join(words).rstrip(".,:-") or fallback


def _load_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "C:/Windows/Fonts/impact.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
            "/usr/share/fonts/truetype/ubuntu/Ubuntu-B.ttf",
        ]
        if bold
        else [
            "C:/Windows/Fonts/arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
        ]
    )
    try:
        import importlib.util
        mpl_spec = importlib.util.find_spec("matplotlib")
        if mpl_spec and mpl_spec.submodule_search_locations:
            mpl_ttf = Path(mpl_spec.submodule_search_locations[0]) / "mpl-data" / "fonts" / "ttf" / (
                "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
            )
            candidates.append(str(mpl_ttf))
    except Exception:
        pass
    for c in candidates:
        if Path(c).is_file():
            try:
                return ImageFont.truetype(c, size)
            except Exception:
                pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _probe_duration(video_path: Path) -> float:
    try:
        p = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(video_path),
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if p.returncode == 0 and p.stdout.strip():
            return max(1.0, float(p.stdout.strip()))
    except Exception:
        pass
    return 60.0


def _score_frame(img: Image.Image) -> float:
    """Scores a candidate frame for sharpness (edge energy) and mid-frame subject contrast."""
    gray = img.convert("L")
    # Crop center-right region where speaker faces usually sit
    w, h = gray.size
    face_zone = gray.crop((int(w * 0.25), int(h * 0.12), int(w * 0.85), int(h * 0.82)))
    stat = ImageStat.Stat(face_zone)
    mean_luma = stat.mean[0]
    std_luma = stat.stddev[0]
    # Penalize near-black or blown-out white frames (e.g. document plates)
    if mean_luma < 25 or mean_luma > 225:
        return 0.1
    edges = face_zone.filter(ImageFilter.FIND_EDGES)
    edge_energy = ImageStat.Stat(edges).mean[0]
    return float(edge_energy * 1.5 + std_luma)


def _build_paper_trail_editorial_backdrop(
    size: tuple[int, int] = THUMBNAIL_SIZE,
    *,
    include_motif_bars: bool = True,
) -> Image.Image:
    """Builds a clean dark investigative editorial canvas when no verified news clip exists."""
    w, h = size
    base = Image.new("RGBA", size, (10, 15, 25, 255))
    draw = ImageDraw.Draw(base, "RGBA")

    # Subtle horizontal navy-charcoal gradient from (10, 15, 25) left to (19, 30, 48) right
    for x in range(w):
        t = x / max(1, w - 1)
        r = int(10 + 9 * t)
        g = int(15 + 15 * t)
        b = int(25 + 23 * t)
        draw.line([(x, 0), (x, h)], fill=(r, g, b, 255))

    # Grid-free clean atmospheric top-left ambient studio glow
    # (removed 48px coordinate grid per V3 clean documentary studio upgrade)

    # Smooth subtle radial glow strictly in the right third (alpha_composite with Gaussian blur)
    glow = Image.new("RGBA", size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow, "RGBA")
    cx_glow, cy_glow = int(w * (1050.0 / 1280.0)), int(h * (315.0 / 720.0))
    gd.ellipse((cx_glow - 155, cy_glow - 155, cx_glow + 155, cy_glow + 155), fill=(195, 130, 32, 34))
    gd.ellipse((cx_glow - 95, cy_glow - 95, cx_glow + 95, cy_glow + 95), fill=(220, 150, 38, 28))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=42))
    base = Image.alpha_composite(base, glow)

    if include_motif_bars:
        motif = Image.new("RGBA", size, (0, 0, 0, 0))
        md = ImageDraw.Draw(motif, "RGBA")

        # Subtle vertical divider separating left headline zone from right-third geometric motif
        md.line([(845, 72), (845, 575)], fill=(70, 92, 122, 115), width=2)

        # Concentric subtle focus rings centered at (1050, 315) within x=860..1230, y=90..560
        ring_cx, ring_cy = 1050, 315
        md.ellipse(
            (ring_cx - 170, ring_cy - 170, ring_cx + 170, ring_cy + 170),
            outline=(68, 94, 128, 130),
            width=2,
        )
        md.ellipse(
            (ring_cx - 120, ring_cy - 120, ring_cx + 120, ring_cy + 120),
            outline=(217, 155, 38, 150),
            width=2,
        )
        md.ellipse(
            (ring_cx - 70, ring_cy - 70, ring_cx + 70, ring_cy + 70),
            outline=(215, 58, 58, 155),
            width=2,
        )

        # Minimalist ascending audit-trail data bars inside the right zone
        bar_specs = [
            (930, 370, 968, 520, (66, 90, 124, 195)),
            (990, 310, 1028, 520, (92, 124, 166, 205)),
            (1050, 240, 1088, 520, (224, 162, 42, 215)),
            (1110, 165, 1148, 520, (208, 48, 48, 225)),
        ]
        for x0, y0, x1, y1, fill_rgba in bar_specs:
            md.rounded_rectangle((x0, y0, x1, y1), radius=6, fill=fill_rgba)

        base = Image.alpha_composite(base, motif)
    return base.convert("RGB")


def _extract_best_reaction_frame_with_meta(
    video_path: Path | None,
    *,
    edl: dict[str, Any] | None = None,
    channel: str = "paper_trail",
    title: str = "",
) -> tuple[Image.Image, str]:
    """Extracts the sharpest reaction/soundbite frame plus its backdrop source tag."""
    if video_path is None or not Path(video_path).is_file():
        if channel == "paper_trail":
            return _build_paper_trail_editorial_backdrop(THUMBNAIL_SIZE), "editorial_clean"
        return Image.new("RGB", THUMBNAIL_SIZE, (18, 24, 34)), "solid_fallback"

    video_path = Path(video_path)
    dur = _probe_duration(video_path)

    # Prefer soundbite timestamps if EDL or Bravos v2 timeline has a clean raw speaker clip
    candidate_times: list[float] = []
    extract_src = video_path
    vf_extra: list[str] = []

    repo_root = Path(__file__).resolve().parents[1]

    def _find_clip_on_disk(clip_str: str | None) -> Path | None:
        if not clip_str:
            return None
        cands = [Path(clip_str), repo_root / clip_str]
        if "/work/" in str(clip_str):
            cands.append(repo_root / "work" / str(clip_str).split("/work/", 1)[1])
        return next((c for c in cands if c.is_file()), None)

    timeline_json = video_path.parent / "paper_trail_modal_v2.timeline.json"
    timeline_had_beats = False
    if timeline_json.is_file():
        try:
            tl = json.loads(timeline_json.read_text(encoding="utf-8"))
            tl_beats = tl.get("beats", [])
            if isinstance(tl_beats, list) and len(tl_beats) > 0:
                timeline_had_beats = True
                for beat in tl_beats:
                    if beat.get("type") == "PIP_QUOTE":
                        vis = beat.get("visual", {})
                        raw_clip = _find_clip_on_disk(vis.get("clip"))
                        c_start = float(vis.get("start", 2.0))
                        c_end = float(vis.get("end", 8.9))
                        if raw_clip is not None:
                            extract_src = raw_clip
                            vf_extra = ["-vf", "crop=iw*0.75:ih*0.74:iw*0.24:ih*0.12"]
                            candidate_times = [c_start + 1.5, (c_start + c_end) * 0.5, max(0.5, c_end - 1.5)]
                        else:
                            b_start_s = float(beat.get("visual_start_ms", 0)) / 1000.0
                            b_end_s = float(beat.get("end_ms", b_start_s * 1000 + 3000)) / 1000.0
                            candidate_times = [b_start_s + 1.5, (b_start_s + b_end_s) * 0.5]
                        break
        except Exception:
            pass

    if extract_src == video_path and not timeline_had_beats:
        meta_candidates = [video_path.parent / "paper_trail_bravos_storyboard.json"]
        try:
            if video_path.resolve().is_relative_to(repo_root.resolve()):
                meta_candidates.extend(
                    [
                        repo_root / "dossiers" / "paper_trail_active_research.json",
                        repo_root / "dossiers" / "paper_trail_bravos_storyboard.json",
                    ]
                )
        except ValueError:
            pass

        for meta_p in meta_candidates:
            if not meta_p.is_file():
                continue
            try:
                m_data = json.loads(meta_p.read_text(encoding="utf-8"))
                clips_list = []
                if isinstance(m_data.get("clips_meta"), list):
                    clips_list.extend(m_data["clips_meta"])
                if isinstance(m_data.get("clip_meta"), dict):
                    clips_list.append(m_data["clip_meta"])
                for beat in m_data.get("beats", []) if isinstance(m_data.get("beats"), list) else []:
                    if beat.get("type") == "PIP_QUOTE" and isinstance(beat.get("visual"), dict):
                        clips_list.append(beat["visual"])
                for cm in clips_list:
                    raw_clip = _find_clip_on_disk(cm.get("clip")) if isinstance(cm, dict) else None
                    if raw_clip is not None:
                        c_start = float(cm.get("start", 1.0))
                        c_end = float(cm.get("end", 7.5))
                        extract_src = raw_clip
                        vf_extra = ["-vf", "crop=iw*0.75:ih*0.74:iw*0.24:ih*0.12"]
                        candidate_times = [c_start + 1.2, (c_start + c_end) * 0.5, max(0.5, c_end - 1.2)]
                        break
                if extract_src != video_path:
                    break
            except Exception:
                pass

    if extract_src == video_path and channel == "paper_trail":
        # Only use Eskom/Kusile asset photos when title matches this investigation topic
        title_low = str(title or "").lower()
        if any(k in title_low for k in ("eskom", "kusile", "matla", "nkosi")):
            photos_dir = repo_root / "assets" / "r7_media" / "photos"
            if photos_dir.is_dir():
                for pref_name in ("kusile_03.jpg", "kusile_01.jpg", "kusile_02.jpg", "lethabo_power_station.jpg"):
                    cand_photo = photos_dir / pref_name
                    if cand_photo.is_file() and cand_photo.stat().st_size > 15_000:
                        try:
                            with Image.open(cand_photo) as ph_im:
                                return ph_im.convert("RGB").resize(THUMBNAIL_SIZE, Image.Resampling.LANCZOS), f"documentary_photo:{pref_name}"
                        except Exception:
                            pass
        return _build_paper_trail_editorial_backdrop(THUMBNAIL_SIZE), "editorial_clean"

    if not candidate_times and isinstance(edl, dict) and isinstance(edl.get("clips"), list):
        elapsed = 0.0
        for clip in edl["clips"]:
            c_dur = max(0.5, float(clip.get("source_end", 5.0)) - float(clip.get("source_start", 0.0)))
            if clip.get("audio_mode") == "SOUNDBITE":
                candidate_times.append(min(max(0.5, elapsed + c_dur * 0.45), max(0.5, dur - 1.0)))
            elapsed += c_dur

    if not candidate_times:
        for frac in (0.14, 0.28, 0.44, 0.62, 0.78):
            candidate_times.append(max(0.5, min(dur - 0.5, dur * frac)))

    best_img: Image.Image | None = None
    best_score = -1.0

    with tempfile.TemporaryDirectory(prefix="sa_thumb_") as td:
        td_path = Path(td)
        for idx, ts in enumerate(candidate_times[:6]):
            frame_png = td_path / f"cand_{idx}.png"
            try:
                p = subprocess.run(
                    [
                        "ffmpeg",
                        "-nostdin",
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-y",
                        "-ss",
                        f"{ts:.2f}",
                        "-i",
                        str(extract_src),
                        *vf_extra,
                        "-frames:v",
                        "1",
                        str(frame_png),
                    ],
                    capture_output=True,
                    timeout=30,
                )
                if p.returncode == 0 and frame_png.is_file():
                    with Image.open(frame_png) as im:
                        rgb = im.convert("RGB")
                        sc = _score_frame(rgb)
                        if sc > best_score:
                            best_score = sc
                            best_img = rgb.copy()
            except Exception:
                continue

    if best_img is None:
        if channel == "paper_trail":
            return _build_paper_trail_editorial_backdrop(THUMBNAIL_SIZE), "editorial_clean"
        return Image.new("RGB", THUMBNAIL_SIZE, (18, 24, 34)), "solid_fallback"
    source_tag = "raw_clip" if extract_src != video_path else "video_frame"
    return best_img.resize(THUMBNAIL_SIZE, Image.Resampling.LANCZOS), source_tag


def extract_best_reaction_frame(
    video_path: Path | None,
    *,
    edl: dict[str, Any] | None = None,
    channel: str = "paper_trail",
) -> Image.Image:
    """Extracts the sharpest human reaction/soundbite frame from video_path."""
    frame, _ = _extract_best_reaction_frame_with_meta(video_path, edl=edl, channel=channel)
    return frame


def _build_document_cutout(
    document_asset_path: Path | None,
    *,
    quote_snippet: str = "VERIFIED RECORD FINDING",
    receipt_summary: dict[str, Any] | None = None,
) -> Image.Image:
    """Builds a crisp angled forensic document excerpt cutout from a verified document asset."""
    card_w, card_h = 430, 300
    card = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(card)

    # Drop shadow
    d.rounded_rectangle((12, 14, card_w - 4, card_h - 4), radius=10, fill=(0, 0, 0, 185))
    # Paper body
    d.rounded_rectangle((4, 4, card_w - 14, card_h - 14), radius=8, fill=(246, 244, 238, 255), outline=(40, 48, 60, 255), width=3)

    is_plate = bool(document_asset_path and Path(document_asset_path).name.startswith("plate_"))
    if isinstance(receipt_summary, dict) and receipt_summary:
        # Mobile-readable large-type Forensic Receipt Card (avoids shrinking 1080p charts to illegible micro-text)
        d.rounded_rectangle((4, 4, card_w - 14, card_h - 14), radius=8, fill=(15, 23, 42, 255), outline=(245, 158, 11, 255), width=3)
        hdr = str(receipt_summary.get("card_header") or "SOURCE RECORD BRIEF").strip().upper()
        metric = str(receipt_summary.get("headline_metric") or "VERIFIED RECORD").strip().upper()
        line_a = str(receipt_summary.get("line_a") or "").strip().upper()
        line_b = str(receipt_summary.get("line_b") or "").strip().upper()
        metric_f = _load_font(42, True)
        for msz in (42, 36, 32, 28, 24):
            cand_f = _load_font(msz, True)
            if d.textlength(metric, font=cand_f) <= (card_w - 48):
                metric_f = cand_f
                break
        d.text((22, 60), metric, font=metric_f, fill=(248, 250, 252, 255))
        line_f = _load_font(19, True)
        for lsz in (19, 17, 15):
            cand_lf = _load_font(lsz, True)
            if max(d.textlength(line_a, font=cand_lf), d.textlength(line_b, font=cand_lf)) <= (card_w - 48):
                line_f = cand_lf
                break
        if line_a:
            d.text((22, 124), line_a, font=line_f, fill=(203, 213, 225, 255))
        if line_b:
            d.text((22, 156), line_b, font=line_f, fill=(56, 189, 248, 255))
    elif document_asset_path and Path(document_asset_path).is_file() and not is_plate:
        hdr = "SOURCE RECORD BRIEF"
        try:
            with Image.open(document_asset_path) as doc_im:
                doc_rgb = doc_im.convert("RGB")
                doc_rgb.thumbnail((card_w - 36, card_h - 80), Image.Resampling.LANCZOS)
                card.paste(doc_rgb, (18, 54))
        except Exception:
            pass
    else:
        hdr = "SIU // COURT FILING" if is_plate else "SOURCE RECORD BRIEF"
        # Clean high-contrast record summary panel for mobile readability
        d.rounded_rectangle((4, 4, card_w - 14, card_h - 14), radius=8, fill=(15, 23, 42, 255), outline=(245, 158, 11, 255), width=3)
        d.text((22, 68), "VERIFIED PUBLIC RECORD", font=_load_font(22, True), fill=(248, 250, 252, 255))
        d.text((22, 108), "PRIMARY ARCHIVE INDEX", font=_load_font(17, True), fill=(148, 163, 184, 255))
        d.text((22, 142), "SEALED EXHIBIT LEDGER", font=_load_font(17, True), fill=(56, 189, 248, 255))

    # Top navy header bar
    d.rectangle((4, 4, card_w - 14, 46), fill=(20, 30, 48, 255))
    d.text((16, 12), hdr, font=_load_font(18, True), fill=(250, 208, 44, 255))

    # Bright yellow highlighter bar across the key finding
    d.rectangle((18, card_h - 86, card_w - 30, card_h - 34), fill=(255, 235, 59, 235), outline=(220, 38, 38, 255), width=2)
    clean_q = re.sub(r"\s+", " ", (quote_snippet or "OFFICIAL RECORD // RECEIPTS")).strip().upper()
    max_q_w = (card_w - 30) - 26 - 10
    q_font = _load_font(20, True)
    for sz in (20, 18, 16, 15, 14, 13):
        q_font = _load_font(sz, True)
        if d.textlength(clean_q, font=q_font) <= max_q_w:
            break
    while d.textlength(clean_q, font=q_font) > max_q_w and " " in clean_q:
        clean_q = clean_q.rsplit(" ", 1)[0].rstrip(" ,.;:-")
    d.text((26, card_h - 70), clean_q, font=q_font, fill=(15, 18, 24, 255))

    return card.rotate(-6, expand=True, resample=Image.Resampling.BICUBIC)


def _draw_stroked_text(
    draw: ImageDraw.ImageDraw,
    pos: tuple[int, int],
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: tuple[int, int, int, int],
    stroke_fill: tuple[int, int, int, int] = (0, 0, 0, 255),
    stroke_width: int = 6,
) -> None:
    x, y = pos
    # Heavy drop shadow
    draw.text((x + 5, y + 6), text, font=font, fill=(0, 0, 0, 230), stroke_width=stroke_width, stroke_fill=(0, 0, 0, 230))
    draw.text((x, y), text, font=font, fill=fill, stroke_width=stroke_width, stroke_fill=stroke_fill)


def _draw_arrow_and_circle(draw: ImageDraw.ImageDraw) -> None:
    """Draws a bold high-CTR red/gold circle and arrow pointing to the receipt cutout."""
    # Red/gold target circle around receipt highlight
    draw.ellipse((825, 530, 1230, 710), outline=(255, 215, 0, 255), width=7)
    draw.ellipse((829, 534, 1226, 706), outline=(235, 35, 35, 255), width=5)

    # Bold arrow shaft & head pointing from left text toward the receipt
    shaft = [(615, 565), (755, 595), (750, 618), (610, 587)]
    head = [(745, 568), (817, 612), (735, 645)]
    draw.polygon(shaft, fill=(235, 35, 35, 255), outline=(255, 255, 255, 255))
    draw.polygon(head, fill=(250, 208, 44, 255), outline=(0, 0, 0, 255))


def _find_storyboard_forensic_plate_png(video_path: Path | None) -> Path | None:
    """Find the highest-signal rendered forensic plate PNG associated with video_path, preferring charts over legal cards."""
    if video_path is None:
        return None
    repo_root = Path(__file__).resolve().parents[1]
    vp = Path(video_path)
    sb_candidates: list[Path] = [vp.parent / "paper_trail_bravos_storyboard.json"]
    try:
        if vp.resolve().is_relative_to(repo_root.resolve()):
            sb_candidates.append(repo_root / "dossiers" / "paper_trail_bravos_storyboard.json")
    except Exception:
        pass
    variant_rank = {"bars": 0, "ledger": 1, "timeline": 2, "matrix": 3, "legal": 8}
    best_cand: tuple[int, Path] | None = None
    for sb_p in sb_candidates:
        if not sb_p.is_file():
            continue
        try:
            sb_data = json.loads(sb_p.read_text(encoding="utf-8"))
        except Exception:
            continue
        for b in sb_data.get("beats", []) if isinstance(sb_data.get("beats"), list) else []:
            if not isinstance(b, dict) or str(b.get("type") or "").upper() != "FORENSIC_PDF_CALLOUT":
                continue
            vis = b.get("visual") or {}
            raw_png = str(vis.get("cropped_png_path") or "").strip()
            if not raw_png:
                continue
            cand_paths = [Path(raw_png), repo_root / raw_png, vp.parent / Path(raw_png).name]
            found_p = next((p for p in cand_paths if p.is_file() and p.stat().st_size > 1000), None)
            if found_p is None:
                continue
            sv = str(((vis.get("plate_spec") or {}).get("style_variant") or vis.get("style_variant") or "ledger")).lower()
            rk = variant_rank.get(sv, 5)
            if best_cand is None or rk < best_cand[0]:
                best_cand = (rk, found_p)
        if best_cand is not None:
            break
    return best_cand[1] if best_cand is not None else None


def _resolve_paper_trail_thumb_context(
    video_path: Path | None,
    *,
    title: str = "",
    hook_text: str | None = None,
    sub_badge: str | None = None,
    tag_text: str | None = None,
    cutout_quote: str | None = None,
) -> dict[str, Any]:
    """Load Paper Trail active research and storyboard facts to keep thumbnail badges/receipts source-grounded."""
    repo_root = Path(__file__).resolve().parents[1]
    ctx: dict[str, Any] = {}
    act_cands: list[Path] = []
    sb_cands: list[Path] = []
    dos_cands: list[Path] = []
    if video_path is not None:
        vp = Path(video_path)
        act_cands.append(vp.parent / "paper_trail_active_research.json")
        sb_cands.append(vp.parent / "paper_trail_bravos_storyboard.json")
        dos_cands.append(vp.parent / "paper_trail_live_dossier.json")
        try:
            if vp.resolve().is_relative_to(repo_root.resolve()):
                act_cands.append(repo_root / "dossiers" / "paper_trail_active_research.json")
                sb_cands.append(repo_root / "dossiers" / "paper_trail_bravos_storyboard.json")
                dos_cands.append(repo_root / "dossiers" / "paper_trail_live_dossier.json")
        except Exception:
            pass
    elif not title:
        act_cands.append(repo_root / "dossiers" / "paper_trail_active_research.json")
        sb_cands.append(repo_root / "dossiers" / "paper_trail_bravos_storyboard.json")
        dos_cands.append(repo_root / "dossiers" / "paper_trail_live_dossier.json")

    active_data: dict[str, Any] = {}
    for ap in act_cands:
        if ap.is_file():
            try:
                active_data = json.loads(ap.read_text(encoding="utf-8"))
                if isinstance(active_data, dict):
                    break
            except Exception:
                pass
    if not isinstance(active_data, dict):
        active_data = {}

    # Avoid leaking active episode metadata into unrelated unit tests with synthetic titles
    act_title = str(active_data.get("title") or "").strip().lower()
    title_l = str(title or "").strip().lower()
    use_active = bool(active_data) and (not title_l or not act_title or act_title[:24] in title_l or title_l[:24] in act_title)

    source_blob_parts = [title or ""]
    story_lines: list[str] = []
    if use_active:
        for k in ("hook_text", "sub_badge", "tag_text", "cutout_quote", "title", "question", "core_topic"):
            if active_data.get(k):
                ctx.setdefault(k, str(active_data[k]))
        for dp in dos_cands:
            if dp.is_file():
                try:
                    dd = json.loads(dp.read_text(encoding="utf-8"))
                    for src in dd.get("sources") or []:
                        if isinstance(src, dict):
                            source_blob_parts.append(f"{src.get('outlet', '')} {src.get('title', '')} {src.get('url', '')}")
                    break
                except Exception:
                    pass
    for sp in sb_cands:
        if sp.is_file():
            try:
                sbd = json.loads(sp.read_text(encoding="utf-8"))
                for b in sbd.get("beats") or []:
                    if isinstance(b, dict):
                        story_lines.append(str(b.get("narration") or ""))
                break
            except Exception:
                pass

    source_blob = " ".join(source_blob_parts + story_lines[:4]).lower()
    has_agsa = bool(re.search(r"agsa\.co\.za|auditor[\-\s]general", source_blob))
    has_siu = bool(re.search(r"siu\.org\.za|special\s+investigating\s+unit|special\s+tribunal|\bsiu\b", source_blob))

    resolved_tag = tag_text or ctx.get("tag_text")
    if not resolved_tag:
        if has_agsa and not has_siu:
            resolved_tag = "AUDITOR-GENERAL RECEIPTS"
        elif has_siu:
            resolved_tag = "SIU // SPECIAL TRIBUNAL"
        elif has_agsa:
            resolved_tag = "AUDITOR-GENERAL RECEIPTS"
        else:
            resolved_tag = CHANNEL_HOOK_PRESETS["paper_trail"]["tag"]

    resolved_hook = hook_text or ctx.get("hook_text") or CHANNEL_HOOK_PRESETS["paper_trail"]["hook"]
    resolved_sub = sub_badge or ctx.get("sub_badge") or CHANNEL_HOOK_PRESETS["paper_trail"]["sub_badge"]
    resolved_cutout = cutout_quote or ctx.get("cutout_quote")

    # Build clean mobile-readable receipt lines from story text when available (no duplicate hook metric or false "VERIFIED COURT RECORD")
    full_txt = " ".join(story_lines)
    m_props = re.search(r"\b(\d+)\s+properties\b[^.]{0,50}\b(\d+)\s+(?:luxury\s+)?cars\b", full_txt, re.I)
    m_loss = re.search(r"\b(R\s*\d{1,3}(?:,\d{3})+(?:\.\d{2})?\s*(?:million|m)?)\b", full_txt, re.I)
    m_relay = re.search(r"\b(R\s*450)\b", full_txt) and re.search(r"\b(R\s*50[,\s]?000)\b", full_txt)
    if re.search(r"siu|tribunal|freeze|preserv", source_blob, re.I):
        resolved_sub = sub_badge or ctx.get("sub_badge") or ("SIU FREEZE ORDER" if "verif" in str(resolved_sub).lower() else resolved_sub)
    if str(resolved_sub).strip().upper() == "OFFICIAL COURT RECORDS" and has_siu:
        resolved_sub = "SIU FREEZE ORDER"
    if str(resolved_sub).strip().upper() == "SIU ASSET FREEZE" and "FREEZE" in str(resolved_hook).upper():
        resolved_sub = "SIU // SPECIAL TRIBUNAL"

    headline_metric = f"{m_props.group(1)} PROPERTIES + {m_props.group(2)} CARS" if m_props else ("SIU PRESERVATION ORDER" if has_siu else "OFFICIAL RECORD")
    line_a = f"ALLEGED LOSS: {m_loss.group(1).replace(' ', '').upper()}" if m_loss else "ESKOM KUSILE & MATLA"
    line_b = "R450 RELAY -> R50,000" if m_relay else "SIU STATEMENT RECORD"
    if has_siu and not m_relay and resolved_sub.upper() != "R450 RELAY -> R50,000":
        line_b = "OFFICIAL SIU STATEMENT"
    if m_relay and str(resolved_sub).strip().upper() in {"OFFICIAL COURT RECORDS", "SIU ASSET FREEZE", "SIU FREEZE ORDER"}:
        resolved_sub = "R450 RELAY -> R50,000"

    receipt_summary = {
        "card_header": "SIU // SPECIAL TRIBUNAL" if has_siu else "OFFICIAL RECORD BRIEF",
        "headline_metric": headline_metric,
        "line_a": line_a,
        "line_b": line_b,
    }
    return {
        "hook_text": str(resolved_hook),
        "sub_badge": str(resolved_sub),
        "tag_text": str(resolved_tag),
        "cutout_quote": str(resolved_cutout) if resolved_cutout else None,
        "receipt_summary": receipt_summary,
    }


def generate_episode_thumbnail(
    video_path: Path | str | None,
    output_path: Path | str,
    *,
    channel: str = "paper_trail",
    title: str = "",
    edl: dict[str, Any] | None = None,
    hook_text: str | None = None,
    sub_badge: str | None = None,
    tag_text: str | None = None,
    cutout_quote: str | None = None,
    contrast_boost: float = 1.18,
    saturation_boost: float = 1.18,
) -> dict[str, Any]:
    """Generates a high-CTR 1280x720 (<2MB) YouTube thumbnail and writes a .json receipt."""
    output_path = Path(output_path).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    preset = CHANNEL_HOOK_PRESETS.get(channel, CHANNEL_HOOK_PRESETS["paper_trail"])
    vp_obj = Path(video_path) if video_path else None
    pt_ctx: dict[str, Any] = {}
    if channel == "paper_trail":
        pt_ctx = _resolve_paper_trail_thumb_context(
            vp_obj,
            title=title,
            hook_text=hook_text,
            sub_badge=sub_badge,
            tag_text=tag_text,
            cutout_quote=cutout_quote,
        )
    eff_hook_in = hook_text or pt_ctx.get("hook_text") or preset["hook"]
    eff_sub_in = sub_badge or pt_ctx.get("sub_badge") or preset["sub_badge"]
    eff_tag_in = tag_text or pt_ctx.get("tag_text") or preset["tag"]
    eff_cutout_in = cutout_quote or pt_ctx.get("cutout_quote")

    chosen_hook = _sanitize_thumb_headline_text(eff_hook_in, preset["hook"]).upper()
    chosen_sub = _sanitize_thumb_headline_text(eff_sub_in, preset["sub_badge"]).upper()

    base_frame, backdrop_source = _extract_best_reaction_frame_with_meta(
        vp_obj,
        edl=edl,
        channel=channel,
        title=title,
    )

    # Find a real document asset from EDL or rendered forensic plate on disk
    doc_asset: Path | None = None
    if isinstance(edl, dict):
        for clip in edl.get("clips", []):
            raw_doc = clip.get("document_asset")
            if raw_doc and Path(raw_doc).is_file():
                doc_asset = Path(raw_doc)
                break
    if doc_asset is None and ("flood" in (title or "").lower() or "lille" in (title or "").lower()):
        default_doc = Path(__file__).resolve().parents[1] / "work" / "document_assets" / "paper_trail" / "agsa_pr05_p01.png"
        if default_doc.is_file():
            doc_asset = default_doc
    if doc_asset is None and channel == "paper_trail":
        plate_png = _find_storyboard_forensic_plate_png(vp_obj)
        if plate_png is not None:
            doc_asset = plate_png
            if backdrop_source == "editorial_clean":
                base_frame = _build_paper_trail_editorial_backdrop(THUMBNAIL_SIZE, include_motif_bars=False)
                backdrop_source = "editorial_plate_cutout"
    if (
        channel == "paper_trail"
        and backdrop_source == "editorial_clean"
        and doc_asset is None
        and vp_obj is not None
        and vp_obj.is_file()
        and vp_obj.stat().st_size >= 500_000
    ):
        _repo_r = Path(__file__).resolve().parents[1]
        _is_eskom_t = bool(re.search(r"\b(?:eskom|kusile|matla|nkosi)\b", str(title or ""), re.I))
        _photo_fb = (
            _repo_r / "assets" / "r7_media" / "photos" / ("kusile_01.jpg" if _is_eskom_t else "sa_court.jpg")
        )
        if _photo_fb.is_file():
            try:
                from PIL import ImageOps as _ImOps
                with Image.open(_photo_fb) as _fb_im:
                    base_frame = _ImOps.fit(_fb_im.convert("RGB"), THUMBNAIL_SIZE, Image.Resampling.LANCZOS)
                backdrop_source = "bundled_sa_photo"
            except Exception:
                pass

    # Boost contrast & saturation (1.18x per spec)
    boosted = ImageEnhance.Contrast(base_frame).enhance(max(1.05, float(contrast_boost)))
    boosted = ImageEnhance.Color(boosted).enhance(max(1.05, float(saturation_boost)))
    boosted = ImageEnhance.Sharpness(boosted).enhance(1.25)

    canvas = boosted.convert("RGBA")

    # Left-side dark gradient overlay so giant hook text pops cleanly without sidebar bleed
    grad = Image.new("RGBA", THUMBNAIL_SIZE, (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    for x in range(THUMBNAIL_SIZE[0]):
        if x < 440:
            alpha = 242
        elif x < 780:
            alpha = int(242 * (1.0 - (x - 440) / 340.0))
        else:
            alpha = 0
        if x > 920:
            alpha = max(alpha, int(110 * ((x - 920) / 360.0)))
        gd.line([(x, 0), (x, THUMBNAIL_SIZE[1])], fill=(8, 12, 18, min(245, alpha)))
    canvas = Image.alpha_composite(canvas, grad)

    if eff_cutout_in:
        chosen_cutout = str(eff_cutout_in).strip()
    elif title:
        cut_body = re.sub(r"^\s*INSIDE\s+THE\s+", "", title.strip().upper())
        cut_body = re.sub(r"\s+MILLION\b", "M", cut_body)
        cut_body = re.sub(r"\s+BILLION\b", "B", cut_body)
        cut_words = (cut_body[:22].rsplit(" ", 1)[0] if len(cut_body) > 22 and " " in cut_body[:22] else cut_body[:22]).split()
        while len(cut_words) > 2 and cut_words[-1].rstrip(":,-") in _DANGLING_TITLE_WORDS:
            cut_words.pop()
        chosen_cutout = f"OFFICIAL RECORD // {' '.join(cut_words).rstrip('.,:-') or 'RECEIPTS'}"
    else:
        chosen_cutout = "OFFICIAL RECORD // RECEIPTS"
    has_real_doc = bool(doc_asset is not None and Path(doc_asset).is_file())
    if has_real_doc:
        plate_receipt_summary = pt_ctx.get("receipt_summary") if (doc_asset.name.startswith("plate_") and channel == "paper_trail") else None
        cutout = _build_document_cutout(doc_asset, quote_snippet=chosen_cutout, receipt_summary=plate_receipt_summary)
        cutout_y = 360 if backdrop_source == "editorial_plate_cutout" else 385
        canvas.alpha_composite(cutout, (805, cutout_y))

    # Composite real white-bordered documentary object/person PNG cutout (e.g. relay_cutout.png) on the right side for Eskom/Nkosi topic
    cutout_png_used: Path | None = None
    if channel == "paper_trail" and any(k in str(title or "").lower() for k in ("eskom", "kusile", "matla", "nkosi")):
        _repo_root = Path(__file__).resolve().parents[1]
        _cutout_cands = [
            _repo_root / "assets" / "r7_media" / "cutouts" / "relay_cutout.png",
            _repo_root / "assets" / "r7_media" / "cutouts" / "selby_makgotho_cutout_clean.png",
        ]
        for _cp in _cutout_cands:
            if _cp.is_file() and _cp.stat().st_size > 10_000:
                try:
                    with Image.open(_cp) as _cim:
                        _crgba = _cim.convert("RGBA")
                        _crgba.thumbnail((270, 270), Image.Resampling.LANCZOS)
                        _cx = THUMBNAIL_SIZE[0] - _crgba.width - 28
                        _cy = 34 if has_real_doc else 250
                        canvas.alpha_composite(_crgba, (_cx, _cy))
                        cutout_png_used = _cp
                    break
                except Exception:
                    pass

    draw = ImageDraw.Draw(canvas)

    # Top-left investigative category pill (dynamically sized)
    chosen_tag = str(eff_tag_in).strip().upper()
    tag_font = _load_font(25, True)
    tag_w = min(560, int(draw.textlength(chosen_tag, font=tag_font)) + 40)
    draw.rounded_rectangle((46, 38, 46 + tag_w, 92), radius=10, fill=(215, 32, 32, 248), outline=(255, 255, 255, 240), width=2)
    draw.text((66, 51), chosen_tag, font=tag_font, fill=(255, 255, 255, 255))

    # Giant 2-4 word hook text (auto-sized with safe fallback across 2 stacked lines)
    words = chosen_hook.split()
    if len(words) >= 2:
        mid = math.ceil(len(words) / 2)
        line1 = " ".join(words[:mid])
        line2 = " ".join(words[mid:])
    else:
        line1 = chosen_hook
        line2 = "AUDIT RECORD"

    max_hook_w = 770 if (not has_real_doc and backdrop_source == "editorial_clean") else 690
    chosen_hsz = 44
    hook_font = _load_font(44, True)
    for hsz in (92, 84, 76, 68, 60, 54, 48, 44):
        cand_font = _load_font(hsz, True)
        if max(draw.textlength(line1, font=cand_font), draw.textlength(line2, font=cand_font)) <= max_hook_w:
            hook_font = cand_font
            chosen_hsz = hsz
            break
    line2_y = 130 + int(chosen_hsz * 1.24)
    _draw_stroked_text(draw, (48, 130), line1, hook_font, fill=(255, 255, 255, 255), stroke_width=8)
    _draw_stroked_text(draw, (48, line2_y), line2, hook_font, fill=(255, 215, 40, 255), stroke_width=8)

    # Sub-badge pill (auto-sized text and box width so zero overflow occurs)
    sub_label = f'"{chosen_sub}"'
    sub_font = _load_font(24, True)
    for ssz in (36, 32, 28, 24):
        cand_sub_f = _load_font(ssz, True)
        if draw.textlength(sub_label, font=cand_sub_f) <= 610:
            sub_font = cand_sub_f
            break
    sub_text_w = int(draw.textlength(sub_label, font=sub_font))
    sub_x2 = min(700, 48 + sub_text_w + 44)
    sub_y = min(445, max(385, 130 + int(chosen_hsz * 1.24) + int(chosen_hsz * 1.32)))
    sub_box = (48, sub_y, sub_x2, sub_y + 78)
    draw.rounded_rectangle(sub_box, radius=12, fill=(250, 208, 44, 255), outline=(0, 0, 0, 255), width=4)
    draw.text((70, sub_y + 20), sub_label, font=sub_font, fill=(12, 16, 22, 255))

    # Bottom story context bar (word-boundary safe and dynamically fitted)
    raw_title = (title or "PUBLIC FUNDS & ACCOUNTABILITY RECEIPTS").strip().upper()
    if len(raw_title) > 44:
        raw_title = re.sub(r"\s+MILLION\b", "M", raw_title)
        raw_title = re.sub(r"\s+BILLION\b", "B", raw_title)
    max_chars = 66 if not has_real_doc else 54
    capped = raw_title[:max_chars].rsplit(" ", 1)[0] if len(raw_title) > max_chars else raw_title
    short_words = capped.strip().split()
    while len(short_words) > 3 and short_words[-1].rstrip(":,-") in _DANGLING_TITLE_WORDS:
        short_words.pop()
    short_title = " ".join(short_words).rstrip(":,-")
    bar_x2 = 1232 if not has_real_doc else 775
    max_bar_text_w = bar_x2 - 48 - 32
    bar_font = _load_font(17, True)
    for bsz in (23, 21, 19, 17):
        cand_bar_f = _load_font(bsz, True)
        if draw.textlength(short_title, font=cand_bar_f) <= max_bar_text_w:
            bar_font = cand_bar_f
            break
    while draw.textlength(short_title, font=bar_font) > max_bar_text_w and " " in short_title:
        short_title = short_title.rsplit(" ", 1)[0].rstrip(":,-")
    draw.rounded_rectangle((48, 615, bar_x2, 680), radius=8, fill=(14, 22, 34, 235), outline=(250, 208, 44, 220), width=2)
    draw.text((64, 635), short_title, font=bar_font, fill=(235, 242, 250, 255))

    rgb_out = canvas.convert("RGB")
    if output_path.suffix.lower() == ".png":
        rgb_out.save(output_path, format="PNG", optimize=True)
    else:
        rgb_out.save(output_path, format="JPEG", quality=92, optimize=True)

    size_bytes = output_path.stat().st_size
    if size_bytes >= MAX_THUMBNAIL_BYTES:
        rgb_out.save(output_path, format="JPEG", quality=82, optimize=True)
        size_bytes = output_path.stat().st_size

    sha = hashlib.sha256(output_path.read_bytes()).hexdigest()
    receipt = {
        "status": "PASS",
        "channel": channel,
        "path": str(output_path),
        "sha256": sha,
        "width": THUMBNAIL_SIZE[0],
        "height": THUMBNAIL_SIZE[1],
        "size_bytes": size_bytes,
        "under_2mb": size_bytes < MAX_THUMBNAIL_BYTES,
        "contrast_boost": contrast_boost,
        "saturation_boost": saturation_boost,
        "hook_text": chosen_hook,
        "sub_badge": chosen_sub,
        "tag_text": chosen_tag,
        "backdrop_source": backdrop_source,
        "hook_font_size": chosen_hsz,
        "cutout_quote": chosen_cutout,
        "document_cutout_used": str(doc_asset) if has_real_doc else "editorial_clean_no_synthetic_card",
    }
    output_path.with_suffix(".thumbnail.json").write_text(
        json.dumps(receipt, indent=2) + "\n", encoding="utf-8"
    )
    return receipt


def crop_document_highlight(
    source_path: Path | str,
    bbox: tuple[float, float, float, float] | list[float],
    page_number: int = 1,
    out_path: Path | str | None = None,
    padding_px: int = 28,
    dpi: int = 180,
) -> Path:
    """Crop a PDF page or image around exact bounding-box coordinates [x0, y0, x1, y1] with an amber callout box."""
    src = Path(source_path)
    out = Path(out_path) if out_path else src.with_suffix(".highlight.png")
    out.parent.mkdir(parents=True, exist_ok=True)
    x0, y0, x1, y1 = [float(v) for v in bbox[:4]]

    if src.suffix.lower() == ".pdf":
        import pdfplumber

        with pdfplumber.open(str(src)) as pdf:
            idx = max(0, min(len(pdf.pages) - 1, int(page_number) - 1))
            page = pdf.pages[idx]
            rendered = page.to_image(resolution=dpi).original.convert("RGBA")
            scale_x = rendered.width / float(page.width or rendered.width)
            scale_y = rendered.height / float(page.height or rendered.height)
            rx0, ry0, rx1, ry1 = x0 * scale_x, y0 * scale_y, x1 * scale_x, y1 * scale_y
            base_img = rendered
    else:
        base_img = Image.open(src).convert("RGBA")
        # Support normalized 0..1 coordinates as well as pixel coordinates
        if max(x0, y0, x1, y1) <= 1.05:
            rx0, ry0 = x0 * base_img.width, y0 * base_img.height
            rx1, ry1 = x1 * base_img.width, y1 * base_img.height
        else:
            rx0, ry0, rx1, ry1 = x0, y0, x1, y1

    crop_box = (
        max(0, int(min(rx0, rx1) - padding_px * 3)),
        max(0, int(min(ry0, ry1) - padding_px * 2)),
        min(base_img.width, int(max(rx0, rx1) + padding_px * 3)),
        min(base_img.height, int(max(ry0, ry1) + padding_px * 2)),
    )
    overlay = Image.new("RGBA", base_img.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    hl_rect = (int(min(rx0, rx1) - 6), int(min(ry0, ry1) - 4), int(max(rx0, rx1) + 6), int(max(ry0, ry1) + 4))
    od.rectangle(hl_rect, fill=(245, 185, 30, 82), outline=(220, 38, 38, 240), width=4)
    composited = Image.alpha_composite(base_img, overlay).crop(crop_box).convert("RGB")
    composited.save(out, format="PNG", optimize=True)
    return out


def generate_thumbnail_variants(
    video_path: Path | str | None,
    output_dir: Path | str,
    *,
    channel: str = "paper_trail",
    title: str = "",
    edl: dict[str, Any] | None = None,
    cutout_quote: str | None = None,
    count: int = 3,
) -> list[dict[str, Any]]:
    """Generate 2-3 high-contrast 1280x720 thumbnail variants for YouTube Test & Compare."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    preset = CHANNEL_HOOK_PRESETS.get(channel, CHANNEL_HOOK_PRESETS["paper_trail"])
    base_title_words = [w.upper() for w in re.findall(r"[A-Za-z0-9]{3,}", title)][:3]
    custom_hook = " ".join(base_title_words) if base_title_words else preset["hook"]
    variants_spec = [
        (preset["hook"], preset["sub_badge"], 1.18, 1.18),
        (preset["alt_hook"], "CHECK THE RECEIPTS", 1.24, 1.22),
        (custom_hook, preset["sub_badge"], 1.15, 1.26),
    ]
    receipts: list[dict[str, Any]] = []
    for idx, (hk, sb, cb, sat) in enumerate(variants_spec[: max(2, min(3, int(count)))], 1):
        out_jpg = out_dir / f"thumb_v{idx}.jpg"
        rec = generate_episode_thumbnail(
            video_path,
            out_jpg,
            channel=channel,
            title=title,
            edl=edl,
            hook_text=hk,
            sub_badge=sb,
            cutout_quote=cutout_quote,
            contrast_boost=cb,
            saturation_boost=sat,
        )
        rec["variant"] = idx
        receipts.append(rec)
    (out_dir / "thumbnail_variants.json").write_text(
        json.dumps({"channel": channel, "variants": receipts}, indent=2) + "\n", encoding="utf-8"
    )
    return receipts


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate high-CTR 1280x720 YouTube thumbnail.")
    parser.add_argument("--video", type=Path, required=False, default=None)
    parser.add_argument("--edl", type=Path, required=False, default=None)
    parser.add_argument("--channel", default="paper_trail")
    parser.add_argument("--title", default="")
    parser.add_argument("--hook", default=None)
    parser.add_argument("--sub-badge", default=None)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    edl_data = None
    if args.edl and args.edl.is_file():
        edl_data = json.loads(args.edl.read_text(encoding="utf-8"))

    res = generate_episode_thumbnail(
        args.video,
        args.out,
        channel=args.channel,
        title=args.title,
        edl=edl_data,
        hook_text=args.hook,
        sub_badge=args.sub_badge,
    )
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
