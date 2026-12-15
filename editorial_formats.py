"""Editorial helpers for sentence-complete clips, tier selection and original reaction stickers.

The sticker PNGs generated here are original simple vector-style artwork, not third-party emoji files.
"""
from __future__ import annotations

import re
from pathlib import Path
from difflib import SequenceMatcher

_SENTENCE_END = re.compile(r"[.!?…]+[\"'’”\)\]\}]*\s*$")


def sentence_ends(text: str) -> bool:
    text = str(text or "").strip()
    return bool(_SENTENCE_END.search(text))


def complete_statement_bounds(lines, start: float, end: float, max_seconds: float = 75.0,
                               max_preroll_seconds: float = 10.0):
    """Expand a transcript interval to nearby natural sentence boundaries.

    Returns (start, end, boundary_quality). Caption timing is approximate, so callers
    must still rely on source audio and the final QA report. We prefer a whole sentence
    over a fixed duration cap; when punctuation is absent, use the nearest safe caption
    boundary and report reduced confidence.
    """
    if not lines:
        return max(0.0, float(start)), max(float(end), float(start) + 0.1), "no_transcript"
    start, end = max(0.0, float(start)), max(float(end), float(start) + 0.1)
    valid = [(float(x[0]), float(x[1]), str(x[2] or "")) for x in lines
             if len(x) >= 3 and float(x[1]) > float(x[0])]
    if not valid:
        return start, end, "no_valid_lines"

    # Align to the first line that overlaps the proposed beginning.
    si = next((i for i, row in enumerate(valid) if row[1] > start), None)
    if si is None:
        return start, end, "outside_transcript"
    s = valid[si][0]

    # If this starts in the middle of a sentence, include the preceding fragments until
    # the previous transcript line ends a sentence (or the preroll bound is reached).
    j = si
    while j > 0:
        prev = valid[j - 1]
        if valid[si][0] - prev[0] > max_preroll_seconds:
            break
        if sentence_ends(prev[2]):
            break
        j -= 1
        s = valid[j][0]

    # Align the proposed ending to the last overlapping line. If that line does not
    # complete a sentence, continue until punctuation appears, rather than cutting at
    # an arbitrary target length.
    ei = max((i for i, row in enumerate(valid) if row[0] < end), default=si)
    e = max(end, valid[ei][1])
    quality = "punctuation" if sentence_ends(valid[ei][2]) else "extended_to_punctuation"
    if not sentence_ends(valid[ei][2]):
        k = ei + 1
        found = False
        while k < len(valid):
            row = valid[k]
            # Always allow at least a small extension beyond the proposed end; stop only
            # before taking an extremely long unrelated passage.
            if row[1] - s > max_seconds:
                break
            e = row[1]
            if sentence_ends(row[2]):
                quality = "extended_to_punctuation"
                found = True
                break
            k += 1
        if not found:
            quality = "caption_boundary_fallback"
    # Hard guard protects the editor from a model returning a whole several-minute answer.
    if e - s > max_seconds:
        eligible = [(i, row) for i, row in enumerate(valid) if s < row[1] <= s + max_seconds]
        endings = [(i, row) for i, row in eligible if sentence_ends(row[1][2])]
        if endings:
            _, last = endings[-1]
            e, quality = last[1], "max_window_sentence_boundary"
        elif eligible:
            _, last = eligible[-1]
            e, quality = last[1], "max_window_caption_fallback"
        else:
            # Keep one complete transcript line, even if it is long, instead of returning
            # a zero-duration clip.
            e = valid[si][1]
            quality = "long_single_line"
    return round(max(0.0, s), 3), round(max(s + 0.1, e), 3), quality


def choose_reaction(moment):
    """Choose an original text-meme overlay or a loading effect only when transcript context supports it."""
    text = f"{moment.get('text', '')} {moment.get('summary', '')} {moment.get('role', '')}".lower()
    imp = int(moment.get("imp", 5) or 5)
    # Specific confusion/mix-up cues should beat generic 'shocked' styling, even when the clip is not outrage-scored.
    confusion = r"\b(confus(ed|ing)|mix.?up|mixed up|mistake|wrong name|wrong person|misunderstand(ing)?|misheard|misidentif(y|ied|ication)|misquot(ed|e)|crossed wires|talking past|wait,? what|what do you mean|who are you talking about|which one|lost me|doesn.t follow|i thought you said|are you saying|buffering|loading|huh\??)\b"
    if re.search(confusion, text):
        return "loading"
    if imp < 7:
        return None
    patterns = [
        ("laugh", r"\b(lol|laugh|laughing|funny|hilarious|joke|comedy|crack(ed)? up)\b"),
        ("mind_blown", r"\b(unbelievable|insane|no way|can't believe|cannot believe|shocking|wildest|crazy|what the hell|what the|seriously|speechless|stunned)\b"),
        ("eyes", r"\b(reveal|secret|listen|look at|watch this|wait until|exposed|finally admits|plot twist)\b"),
        ("thinking", r"\b(why would|how can|doesn't make sense|think about it|question is|make it make sense)\b"),
        ("fire", r"\b(savage|brutal|explosive|heated|wild statement|went off|destroyed him|destroyed her)\b"),
    ]
    for key, pattern in patterns:
        if re.search(pattern, text):
            return key
    if imp >= 9:
        return "shocked"
    return None


def apply_teaser_end_slate(items, label="FULL CONVERSATION SOON", pre_roll=0.45, post_roll=1.9, duration=1.65):
    """Remove repeated teaser labels and place one concise label over the final tail of the final highlight."""
    if not isinstance(items, list) or not items:
        return items
    for item in items:
        if not isinstance(item, dict):
            continue
        item.pop("overlay_text", None)
        item.pop("overlay_style", None)
        item.pop("overlay_start_seconds", None)
    last = items[-1]
    if not isinstance(last, dict) or last.get("k") != "clip":
        return items
    start = float(last.get("s", last.get("teaser_s", 0)) or 0)
    end = float(last.get("e", last.get("teaser_e", start)) or start)
    est_clip_duration = max(0.0, end - start) + max(0.0, float(pre_roll)) + max(0.0, float(post_roll))
    slate_duration = max(0.75, min(float(duration), est_clip_duration - 0.15))
    last["overlay_text"] = str(label).strip()[:40]
    last["overlay_style"] = "teaser_end"
    last["overlay_seconds"] = slate_duration
    last["overlay_start_seconds"] = max(0.12, est_clip_duration - slate_duration - 0.08)
    return items


def create_loading_sfx(folder):
    """Create a tiny original two-note loading chirp WAV; no third-party sound asset is downloaded."""
    import math, struct, wave
    from pathlib import Path
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "buffering_chirp_v1.wav"
    if path.exists() and path.stat().st_size > 1000:
        return str(path)
    sample_rate = 44100
    duration = 0.30
    count = int(sample_rate * duration)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        data = bytearray()
        for i in range(count):
            t = i / sample_rate
            # Two soft upward beeps, quick attack and exponential release.
            freq = 620 if t < 0.12 else 820
            local_t = t if t < 0.12 else t - 0.12
            segment_len = 0.12 if t < 0.12 else duration - 0.12
            attack = min(1.0, local_t / 0.012)
            release = max(0.0, min(1.0, (segment_len - local_t) / 0.035))
            envelope = min(attack, release) * 0.20
            sample = int(32767 * envelope * math.sin(2 * math.pi * freq * t))
            data.extend(struct.pack("<h", sample))
        wav.writeframes(bytes(data))
    return str(path)


def moment_similarity(a, b):
    def norm(m):
        return re.sub(r"[^a-z0-9 ]", " ", f"{m.get('text','')} {m.get('summary','')}".lower()).split()
    aa, bb = set(norm(a)), set(norm(b))
    jac = len(aa & bb) / max(1, len(aa | bb))
    seq_a = " ".join(norm(a)); seq_b = " ".join(norm(b))
    seq = SequenceMatcher(None, seq_a, seq_b, autojunk=False).ratio()
    return max(jac, seq * 0.85)


def select_hot_moments(moments, max_count=2, max_seconds=58.0):
    """Pick independent, standalone clips (not a montage)."""
    ranked = []
    for m in moments:
        duration = float(m.get("e", 0)) - float(m.get("s", 0))
        text = (m.get("text") or "").strip()
        if not (4.0 <= duration <= max_seconds) or len(text.split()) < 8:
            continue
        if int(m.get("imp", 0) or 0) < 7:
            continue
        # Standalone clips must have a punctuation-backed end or a caption-boundary
        # decision that explicitly reached punctuation. Do not publish a high-score
        # sentence fragment merely because the words sounded dramatic.
        quality = str(m.get("boundary_quality", "unknown"))
        complete = sentence_ends(text) or quality in {
            "punctuation", "extended_to_punctuation", "max_window_sentence_boundary"
        }
        if not complete:
            continue
        # Complete thought, speaker/point, and the ability to understand it independently.
        context = 1.0 if re.search(r"\b(because|but|however|the reason|what happened|my point|i said|he said|she said)\b", text.lower()) else 0.0
        ends_cleanly = 1.5 if sentence_ends(text) or quality in {"punctuation", "extended_to_punctuation", "max_window_sentence_boundary"} else 0.0
        score = int(m.get("imp", 5) or 5) + context + ends_cleanly + (1.4 if choose_reaction(m) else 0.0)
        ranked.append((score, m))
    chosen = []
    sources = set()
    for _, m in sorted(ranked, key=lambda x: (x[0], float(x[1].get("imp", 5))), reverse=True):
        if any(moment_similarity(m, old) >= 0.68 for old in chosen):
            continue
        # Source diversity is preferred, but a second exceptional moment from a source is OK.
        if m.get("vid") in sources and len(sources) < max_count:
            continue
        chosen.append(m); sources.add(m.get("vid"))
        if len(chosen) >= max_count:
            break
    return chosen


def teaser_sentence_ends(text: str) -> bool:
    """Return True only for a visibly completed sentence, not a trailing ellipsis/false start.

    Ellipses are often used by captions for cut-off speech (e.g. "Personally, I think a...").
    They must not satisfy the completeness gate for a teaser's final thought.
    """
    value = str(text or "").strip()
    if not value:
        return False
    # Standalone ellipsis (three dots or the Unicode glyph) is an unfinished thought.
    if re.search(r"(?:\.{3,}|…+)\s*[\"'’”\)\]\}]*\s*$", value):
        return False
    return bool(re.search(r"[.!?][\"'’”\)\]\}]*\s*$", value))


def extract_teaser_sentence(lines, start, end, max_seconds=13.0):
    """Find one self-contained sentence inside a moment, suitable for a no-VO teaser."""
    rows = [(float(x[0]), float(x[1]), str(x[2] or "")) for x in lines
            if len(x) >= 3 and float(x[1]) > start and float(x[0]) < end]
    if not rows:
        return None
    sentence_start = 0
    candidates = []
    for i, row in enumerate(rows):
        duration = row[1] - rows[sentence_start][0]
        if teaser_sentence_ends(row[2]):
            s = rows[sentence_start][0]; e = row[1]
            words = " ".join(x[2] for x in rows[sentence_start:i+1]).strip()
            wc = len(words.split())
            if 3.0 <= e - s <= max_seconds and wc >= 6:
                # Prefer complete, punchy statements without rewarding allegations as fact.
                cue = 1 if re.search(r"\b(never|always|because|truth|wrong|right|money|million|love|hate|respect|believe|said|know|listen|imagine|secret)\b", words.lower()) else 0
                candidates.append((cue, min(wc, 24), s, e, words))
            sentence_start = i + 1
        elif duration > max_seconds and i > sentence_start:
            sentence_start = i
    if not candidates:
        return None
    _, _, s, e, _ = max(candidates, key=lambda x: (x[0], x[1]))
    return round(s, 3), round(e, 3)


def select_unused_compilation(moments, used_mids, target_seconds=600.0, min_seconds=390.0):
    """Choose remaining complete moments for a genuinely different extended compilation."""
    used_mids = set(used_mids)
    candidates = [m for m in moments if m.get("mid") not in used_mids
                  and float(m.get("e", 0)) > float(m.get("s", 0))
                  and float(m.get("e", 0)) - float(m.get("s", 0)) >= 7]
    candidates.sort(key=lambda m: (int(m.get("order", 0)), float(m.get("s", 0))))
    chosen, seconds, per_source = [], 0.0, {}
    for m in sorted(candidates, key=lambda x: (int(x.get("imp", 5)), float(x.get("e", 0))-float(x.get("s", 0))), reverse=True):
        if any(moment_similarity(m, old) >= 0.90 for old in chosen):
            continue
        d = float(m["e"]) - float(m["s"])
        if seconds + d > target_seconds and seconds >= min_seconds:
            continue
        if seconds >= target_seconds:
            break
        chosen.append(m); seconds += d
        per_source[m.get("vid")] = per_source.get(m.get("vid"), 0) + 1
    chosen.sort(key=lambda m: (int(m.get("order", 0)), float(m.get("s", 0))))
    if seconds < min_seconds:
        return []
    return chosen


def create_reaction_assets(folder: Path):
    """Create a small set of original transparent PNG sticker overlays using Pillow."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return []
    folder = Path(folder); folder.mkdir(parents=True, exist_ok=True)
    made = []
    size = 256
    meme_labels = {"meme_no_way": "WAIT. WHAT?", "meme_plot_twist": "PLOT TWIST", "meme_side_eye": "SIDE EYE", "meme_laugh": "I CAN'T..."}
    for name in ("meme_no_way", "meme_plot_twist", "meme_side_eye", "meme_laugh",
                 "fire", "mind_blown", "eyes", "laugh", "shocked", "thinking", "clap", "alert", "heart"):
        p = folder / f"{name}.png"
        if p.exists() and p.stat().st_size > 1000:
            made.append(str(p)); continue
        im = Image.new("RGBA", (560, 200), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
        if name in meme_labels:
            # Original text-only meme sticker: no copied meme photo, watermark, or face emoji.
            try:
                from PIL import ImageFont
                font = None
                for fp in ("C:/Windows/Fonts/arialbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
                    if Path(fp).exists():
                        font = ImageFont.truetype(fp, 44); break
                if font is None: font = ImageFont.load_default()
            except Exception:
                font = None
            bg = {"meme_no_way": (13, 18, 30, 238), "meme_plot_twist": (87, 27, 103, 238),
                  "meme_side_eye": (34, 44, 58, 238), "meme_laugh": (111, 47, 18, 238)}[name]
            d.rounded_rectangle((9, 9, 551, 191), radius=32, fill=bg, outline=(255, 255, 255, 240), width=7)
            label = meme_labels[name]
            box = d.textbbox((0, 0), label, font=font, stroke_width=1)
            tw, th = box[2]-box[0], box[3]-box[1]
            d.text(((560-tw)/2, (200-th)/2-4), label, font=font, fill=(255, 255, 255, 255),
                   stroke_width=1, stroke_fill=(10, 10, 12, 255))
            im.save(p); made.append(str(p)); continue
        # Legacy assets retained for compatibility with existing configs/state.
        im = Image.new("RGBA", (size, size), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
        # Consistent high-contrast sticker base and white border.
        d.ellipse((25, 25, 231, 231), fill=(16, 18, 26, 235), outline=(255, 255, 255, 255), width=8)
        if name == "fire":
            d.polygon([(128,205),(78,158),(91,108),(115,128),(126,57),(157,105),(175,82),(194,148),(165,205)], fill=(255,104,28,255), outline=(255,220,90,255))
            d.polygon([(128,193),(107,158),(129,132),(143,155),(158,132),(160,173),(143,196)], fill=(255,231,118,255))
        elif name == "mind_blown":
            d.ellipse((72,64,184,192), fill=(255,207,70,255), outline=(255,255,255,255), width=5)
            d.arc((93,94,119,125), 180, 355, fill=(25,25,30,255), width=8); d.arc((137,94,163,125), 180, 355, fill=(25,25,30,255), width=8)
            d.ellipse((113,142,143,176), fill=(25,25,30,255))
            for x,y in [(67,58),(182,54),(48,125),(204,124)]: d.line((x,y,x+12,y-14), fill=(255,214,64,255), width=7)
        elif name == "eyes":
            for cx in (92,164):
                d.ellipse((cx-39,85,cx+39,166), fill=(255,255,255,255), outline=(40,75,130,255), width=5)
                d.ellipse((cx-16,106,cx+16,145), fill=(44,130,220,255))
                d.ellipse((cx-7,113,cx+7,138), fill=(12,20,35,255))
        elif name in ("laugh", "shocked", "thinking", "heart"):
            face = (255,213,72,255) if name != "heart" else (255,77,122,255)
            d.ellipse((68,62,188,188), fill=face, outline=(255,255,255,255), width=5)
            if name == "laugh":
                d.arc((86,83,116,116), 185, 350, fill=(45,35,35,255), width=7); d.arc((140,83,170,116), 185, 350, fill=(45,35,35,255), width=7)
                d.pieslice((92,113,165,174), 0, 180, fill=(80,22,36,255)); d.pieslice((110,143,148,169), 0, 180, fill=(255,110,145,255))
            elif name == "shocked":
                d.ellipse((92,90,110,116), fill=(35,30,25,255)); d.ellipse((144,90,162,116), fill=(35,30,25,255)); d.ellipse((118,127,142,161), fill=(35,30,25,255))
            elif name == "thinking":
                d.ellipse((93,92,112,115), fill=(35,30,25,255)); d.ellipse((145,92,164,115), fill=(35,30,25,255)); d.arc((103,128,154,171), 205, 335, fill=(35,30,25,255), width=7)
                d.ellipse((174,38,221,85), fill=(95,173,255,255), outline=(255,255,255,255), width=5)
                d.text((187,40), "?", fill=(20,35,75,255))
            elif name == "heart":
                d.polygon([(128,171),(85,133),(81,107),(99,89),(120,92),(128,105),(139,92),(162,89),(179,109),(171,132)], fill=(255,255,255,255))
        elif name == "clap":
            d.rounded_rectangle((77,75,118,177), radius=16, fill=(247,190,119,255), outline=(255,255,255,255), width=5)
            d.rounded_rectangle((122,63,164,174), radius=16, fill=(247,190,119,255), outline=(255,255,255,255), width=5)
            d.rounded_rectangle((169,85,196,164), radius=12, fill=(247,190,119,255), outline=(255,255,255,255), width=5)
            d.line((98,54,85,40), fill=(255,229,95,255), width=7); d.line((174,50,191,35), fill=(255,229,95,255), width=7)
        elif name == "alert":
            d.polygon([(128,49),(209,192),(47,192)], fill=(255,198,49,255), outline=(255,255,255,255))
            d.rounded_rectangle((119,94,137,148), radius=7, fill=(29,32,43,255)); d.ellipse((119,159,137,177), fill=(29,32,43,255))
        im.save(p, "PNG")
        made.append(str(p))
    return made


def classify_boundary_confidence(text: str, quality: str = "unknown") -> str:
    """Classify a candidate ending so low-confidence caption fallbacks can be reported."""
    if sentence_ends(text):
        return "high"
    if quality in {"punctuation", "extended_to_punctuation", "max_window_sentence_boundary"}:
        return "high"
    if quality in {"caption_boundary_fallback", "max_window_caption_fallback", "long_single_line"}:
        return "low"
    if quality in {"no_transcript", "no_valid_lines", "outside_transcript"}:
        return "unknown"
    return "medium"


def teaser_language(text: str) -> bool:
    """True when text belongs to teaser-only preview language."""
    return bool(re.search(r"\b(?:coming\s+soon|coming\s+up|full\s+highlights\s+coming\s+soon)\b", str(text or ""), re.I))


def ui_silence_decision(ui_confidence: float, silence_ratio: float, duration: float,
                        role: str = "", confidence_threshold: float = 0.82,
                        silence_threshold: float = 0.55, min_duration: float = 5.0) -> str:
    """Conservative policy: only act when UI and low-audio evidence independently agree.

    Returns 'keep', 'shorten_evidence', or 'reject'. Ambiguous or short intervals are kept.
    """
    if duration < min_duration or ui_confidence < confidence_threshold or silence_ratio < silence_threshold:
        return "keep"
    if str(role or "").lower() in {"evidence", "context"}:
        return "shorten_evidence"
    return "reject"
