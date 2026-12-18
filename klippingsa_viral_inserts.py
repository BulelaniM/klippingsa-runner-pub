"""Tasteful subject/object PNG pop-up cards and subtle viral SFX inserts for KlippingSA Shorts."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import os
import random
import re
import struct
import urllib.error
import urllib.request
import wave
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont

import klippingsa_gemini_pool

SAMPLE_RATE = 48000
MAX_INSERTS = 2
MAX_SFX = 3
MIN_INSERT_START_S = 3.0
MIN_INSERT_GAP_S = 7.5
INSERT_DURATION_RANGE = (2.0, 2.5)

_IMAGE_MODELS = (
    "gemini-3.1-flash-image-preview",
    "gemini-2.5-flash-image",
)
_SFX_VOLUMES = {
    "pop": 0.24,
    "whoosh": 0.22,
    "ding": 0.20,
}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_font(size: int, *, bold: bool = False) -> ImageFont.ImageFont:
    candidates = (
        [
            "C:/Windows/Fonts/arialbd.ttf",
            "C:/Windows/Fonts/segoeuib.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
        if bold
        else [
            "C:/Windows/Fonts/arial.ttf",
            "C:/Windows/Fonts/segoeui.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
    )
    for path in candidates:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def ensure_sfx_wav(kind: str, cache_dir: Path) -> Path:
    """Synthesize and cache a clean 48 kHz stereo 16-bit PCM viral SFX WAV."""
    norm = str(kind or "pop").strip().casefold()
    if norm not in ("whoosh", "pop", "ding", "riser", "bass_drop", "bass_drop_v3"):
        norm = "pop"
    sfx_dir = Path(cache_dir) / "sfx"
    sfx_dir.mkdir(parents=True, exist_ok=True)
    out = sfx_dir / f"sfx_{norm}_v3.wav"
    if out.is_file() and out.stat().st_size > 256:
        return out

    rng = random.Random(f"klip_sfx_{norm}_v3")
    raw_samples: list[float] = []
    if norm == "bass_drop_v3":
        dur = 0.95
        total = int(SAMPLE_RATE * dur)
        phase_sub = 0.0
        lp = 0.0
        for i in range(total):
            t = i / SAMPLE_RATE
            freq = 165.0 * math.exp(-t * 14.0) + 36.0
            phase_sub += 2.0 * math.pi * freq / SAMPLE_RATE
            attack = min(1.0, t / 0.006)
            sub_env = attack * math.exp(-t * 3.1)
            rumble = 0.25 * math.sin(2.0 * math.pi * 54.0 * t) * attack * math.exp(-t * 2.4)
            noise = rng.uniform(-1.0, 1.0)
            lp = lp + 0.08 * (noise - lp)
            punch = math.exp(-t * 24.0) * (0.50 * lp + 0.50 * math.sin(2.0 * math.pi * 88.0 * t))
            raw_samples.append((0.68 * math.sin(phase_sub) * sub_env + rumble + 0.28 * punch) * 0.56)
    elif norm == "bass_drop":
        dur = 0.72
        total = int(SAMPLE_RATE * dur)
        phase_sub = 0.0
        lp = 0.0
        for i in range(total):
            t = i / SAMPLE_RATE
            freq = 138.0 * math.exp(-t * 11.0) + 42.0
            phase_sub += 2.0 * math.pi * freq / SAMPLE_RATE
            attack = min(1.0, t / 0.008)
            sub_env = attack * math.exp(-t * 4.4)
            noise = rng.uniform(-1.0, 1.0)
            lp = lp + 0.09 * (noise - lp)
            punch = math.exp(-t * 28.0) * (0.45 * lp + 0.55 * math.sin(2.0 * math.pi * 92.0 * t))
            raw_samples.append((0.78 * math.sin(phase_sub) * sub_env + 0.22 * punch) * 0.50)
    elif norm == "riser":
        dur = 0.85
        total = int(SAMPLE_RATE * dur)
        phase = 0.0
        lp1 = 0.0
        lp2 = 0.0
        for i in range(total):
            t = i / SAMPLE_RATE
            frac = min(1.0, t / dur)
            env = (frac ** 1.5) * min(1.0, (dur - t) / 0.03)
            freq = 55.0 + 110.0 * (frac ** 1.4)
            phase += 2.0 * math.pi * freq / SAMPLE_RATE
            noise = rng.uniform(-1.0, 1.0)
            lp1 = lp1 + (0.04 + 0.14 * frac) * (noise - lp1)
            lp2 = lp2 + 0.015 * (noise - lp2)
            air = lp1 - lp2
            raw_samples.append((0.55 * math.sin(phase) + 0.45 * air) * env)
        peak_val = max((abs(x) for x in raw_samples), default=1.0) or 1.0
        gain = 0.72 / peak_val
        raw_samples = [x * gain for x in raw_samples]
    elif norm == "whoosh":
        dur = 0.32
        total = int(SAMPLE_RATE * dur)
        lp1 = 0.0
        lp2 = 0.0
        for i in range(total):
            t = i / SAMPLE_RATE
            frac = min(1.0, t / dur)
            env = math.sin(math.pi * frac) ** 1.15
            a_hi = 0.05 + 0.18 * math.sin(math.pi * frac)
            a_lo = 0.012 + 0.03 * frac
            noise = rng.uniform(-1.0, 1.0)
            lp1 = lp1 + a_hi * (noise - lp1)
            lp2 = lp2 + a_lo * (noise - lp2)
            raw_samples.append((lp1 - lp2) * env)
        peak_val = max((abs(x) for x in raw_samples), default=1.0) or 1.0
        gain = 0.72 / peak_val
        raw_samples = [x * gain for x in raw_samples]
    elif norm == "ding":
        dur = 0.28
        total = int(SAMPLE_RATE * dur)
        for i in range(total):
            t = i / SAMPLE_RATE
            attack = min(1.0, t / 0.005)
            env = attack * math.exp(-t * 14.0)
            wave_v = 0.72 * math.sin(2.0 * math.pi * 1568.0 * t) + 0.28 * math.sin(2.0 * math.pi * 3136.0 * t)
            raw_samples.append(wave_v * env * 0.42)
    else:  # pop: warm wooden/bubble pop (185 -> 450 Hz)
        dur = 0.14
        total = int(SAMPLE_RATE * dur)
        phase = 0.0
        for i in range(total):
            t = i / SAMPLE_RATE
            frac = min(1.0, t / dur)
            freq = 185.0 + 265.0 * math.sin(math.pi * min(1.0, frac * 1.1))
            phase += 2.0 * math.pi * freq / SAMPLE_RATE
            env = min(1.0, t / 0.003) * math.exp(-t * 18.0)
            body = math.sin(phase) + 0.25 * math.sin(phase * 1.5)
            raw_samples.append(body * env)
        peak_val = max((abs(x) for x in raw_samples), default=1.0) or 1.0
        gain = 0.90 / peak_val
        raw_samples = [x * gain for x in raw_samples]

    buf = bytearray()
    for val in raw_samples:
        s = max(-32767, min(32767, int(val * 32767.0)))
        buf.extend(struct.pack("<hh", s, s))
    with wave.open(str(out), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(bytes(buf))
    return out


def ensure_studio_bed_wav(cache_dir: Path) -> Path:
    """Synthesize and cache a drone-free rhythmic 118 BPM Afro-lounge / podcast groove bed."""
    sfx_dir = Path(cache_dir) / "sfx"
    sfx_dir.mkdir(parents=True, exist_ok=True)
    out = sfx_dir / "studio_bed_v4.wav"
    if out.is_file() and out.stat().st_size > 1024:
        return out

    dur = 12.0
    total = int(SAMPLE_RATE * dur)
    chords = (
        (130.81, 164.81, 196.00, 220.00),  # C3 warm lounge
        (146.83, 174.61, 220.00, 246.94),  # Dm9
        (174.61, 220.00, 261.63, 293.66),  # Fmaj9
        (196.00, 246.94, 293.66, 329.63),  # G6
    )
    rng = random.Random("klip_afropop_dronefree_v4")
    buf = bytearray()
    beat_len = 60.0 / 118.0
    log_hits = (0.0, 0.375, 0.75, 1.25, 1.625)
    cell_len = beat_len * 2.0
    shaker_lp_l = 0.0
    shaker_lp_r = 0.0
    for i in range(total):
        t = i / SAMPLE_RATE
        bar_idx = min(3, int(t // 3.0))
        cell_pos = (t % cell_len) / beat_len
        beat_pos = (t % beat_len) / beat_len
        chord = chords[bar_idx]
        loop_env = min(1.0, t / 0.03) * min(1.0, (dur - t) / 0.03)

        stab_env = 0.0
        for stab_beat in (0.0, 0.50, 0.75, 1.25, 1.50):
            age_b = cell_pos - stab_beat
            if 0.0 <= age_b < 0.35:
                age_s = age_b * beat_len
                stab_env += min(1.0, age_s / 0.006) * math.exp(-age_s * 14.0)
        stab_env = 0.08 + 0.92 * min(1.0, stab_env)
        chord_l = 0.0
        chord_r = 0.0
        for c_i, freq in enumerate(chord):
            harm = math.sin(2.0 * math.pi * freq * t) + 0.16 * math.sin(2.0 * math.pi * freq * 2.0 * t)
            pan = 0.34 if (c_i % 2 == 0) else -0.34
            chord_l += harm * (1.0 - 0.30 * pan)
            chord_r += harm * (1.0 + 0.30 * pan)
        chord_l = (chord_l / len(chord)) * (0.34 * stab_env)
        chord_r = (chord_r / len(chord)) * (0.34 * stab_env)

        kick_t = beat_pos * beat_len
        kick_f = 52.0 + 72.0 * math.exp(-kick_t * 36.0)
        kick_val = 0.30 * min(1.0, kick_t / 0.005) * math.exp(-kick_t * 17.0) * math.sin(2.0 * math.pi * kick_f * kick_t)

        rim_val = 0.0
        rim_b = cell_pos - 1.0
        if 0.0 <= rim_b < 0.16:
            rim_s = rim_b * beat_len
            rim_val = 0.12 * min(1.0, rim_s / 0.002) * math.exp(-rim_s * 40.0) * (
                0.65 * rng.uniform(-1.0, 1.0) + 0.35 * math.sin(2.0 * math.pi * 420.0 * rim_s)
            )

        log_val = 0.0
        for h_beat in log_hits:
            age_b = cell_pos - h_beat
            if 0.0 <= age_b < 0.35:
                age_s = age_b * beat_len
                f_log = 58.0 + 62.0 * math.exp(-age_s * 28.0)
                env_log = min(1.0, age_s / 0.005) * math.exp(-age_s * 12.0)
                log_val += 0.34 * env_log * (math.sin(2.0 * math.pi * f_log * age_s) + 0.22 * math.sin(2.0 * math.pi * f_log * 2.0 * age_s))

        sixteenth = t % (beat_len * 0.25)
        n_l = rng.uniform(-1.0, 1.0)
        n_r = rng.uniform(-1.0, 1.0)
        shaker_lp_l = shaker_lp_l + 0.32 * (n_l - shaker_lp_l)
        shaker_lp_r = shaker_lp_r + 0.32 * (n_r - shaker_lp_r)
        sh_env = 0.11 * min(1.0, sixteenth / 0.003) * math.exp(-sixteenth * 76.0)
        sh_l = (n_l - shaker_lp_l) * sh_env
        sh_r = (n_r - shaker_lp_r) * sh_env

        out_l = max(-32767, min(32767, int((chord_l + kick_val + rim_val + log_val + sh_l) * loop_env * 0.42 * 32767.0)))
        out_r = max(-32767, min(32767, int((chord_r + kick_val + rim_val + log_val + sh_r) * loop_env * 0.42 * 32767.0)))
        buf.extend(struct.pack("<hh", out_l, out_r))
    with wave.open(str(out), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(bytes(buf))
    return out


def ensure_bumper_sting_wav(cache_dir: Path) -> Path:
    """Synthesize and cache a warm 2.0s 48kHz stereo air-whoosh + sub-bass impact bumper sting (zero high sine beep)."""
    sfx_dir = Path(cache_dir) / "sfx"
    sfx_dir.mkdir(parents=True, exist_ok=True)
    out = sfx_dir / "bumper_sting_v3.wav"
    if out.is_file() and out.stat().st_size > 1024:
        return out

    dur = 2.0
    total = int(SAMPLE_RATE * dur)
    rng = random.Random("klip_bumper_sting_sub_v3")
    lp1 = 0.0
    lp2 = 0.0
    phase_sub = 0.0
    buf = bytearray()
    for i in range(total):
        t = i / SAMPLE_RATE
        env_end = min(1.0, t / 0.008) * min(1.0, max(0.0, (1.85 - t) / 0.25))
        val = 0.0
        # 1) Smooth 2-stage lowpass filtered air-whoosh (0.00-0.28s, zero sine)
        if t < 0.28:
            frac = t / 0.28
            noise = rng.uniform(-1.0, 1.0)
            a1 = 0.04 + 0.22 * frac
            lp1 = lp1 + a1 * (noise - lp1)
            lp2 = lp2 + (0.02 + 0.08 * frac) * (lp1 - lp2)
            whoosh_env = math.sin(math.pi * frac) ** 0.9
            val += lp2 * whoosh_env * 1.35
        # 2) Cinematic sub-bass impact + soft low-mid wood/log thump (0.20-1.40s)
        if 0.20 <= t < 1.85:
            age = t - 0.20
            sub_f = 118.0 * math.exp(-age * 12.0) + 42.0
            phase_sub += 2.0 * math.pi * sub_f / SAMPLE_RATE
            sub_env = min(1.0, age / 0.008) * math.exp(-age * 2.9)
            thump_env = min(1.0, age / 0.004) * math.exp(-age * 11.0)
            wood_thump = (
                0.62 * math.sin(2.0 * math.pi * 130.8 * age)
                + 0.38 * math.sin(2.0 * math.pi * 196.0 * age)
            ) * thump_env
            val += (0.72 * math.sin(phase_sub) * sub_env + 0.36 * wood_thump)
        sample = max(-32767, min(32767, int(val * env_end * 0.68 * 32767.0)))
        buf.extend(struct.pack("<hh", sample, sample))
    with wave.open(str(out), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(bytes(buf))
    return out


_ACCOUNT_VERIFIED_RE = re.compile(
    r"\b(?:account\s+verified|verified\s+account|blue\s+tick\s+verified|verification\s+complete)\b",
    re.IGNORECASE,
)
_GENERIC_STOCK_PROTEST_RE = re.compile(
    r"\b(?:stock\s+(?:protest|crowd|march|demonstrat)|generic\s+(?:protest|crowd|march)|"
    r"protest(?:er|ing|ors)?|demonstrat(?:or|ion|ors)|picket(?:ing)?|crowd\s+holding\s+signs?|riot(?:ers|ing)?)\b",
    re.IGNORECASE,
)


def _strip_unsupported_emoji(text: Any) -> str:
    """Remove non-BMP and BMP pictograph/emoji characters that render as tofu boxes in Pillow TTF fonts."""
    cleaned: list[str] = []
    for ch in str(text or ""):
        cp = ord(ch)
        if (
            cp > 0xFFFF
            or cp in (0x200D, 0x200C, 0x20E3)
            or 0xFE00 <= cp <= 0xFE0F
            or 0x2300 <= cp <= 0x23FF
            or 0x2600 <= cp <= 0x27BF
            or 0x2B00 <= cp <= 0x2BFF
            or 0x3000 <= cp <= 0x303F
            or 0xE000 <= cp <= 0xF8FF
        ):
            continue
        cleaned.append(ch)
    return re.sub(r"\s+", " ", "".join(cleaned)).strip()


def _is_misleading_or_unverified_insert(
    cue: dict[str, Any],
    *,
    topic_context: str = "",
    transcript_text: str = "",
) -> bool:
    """Suppress hallucinated 'Account Verified' and unverified generic stock-protest inserts."""
    if not isinstance(cue, dict):
        return False
    blob = " ".join(
        str(cue.get(k) or "")
        for k in ("title", "subtitle", "visual_prompt", "display_label", "claim_summary", "badge_tag", "body")
    ).strip()
    if not blob:
        return False
    ctx_low = re.sub(r"[^a-z0-9\s]+", " ", f"{topic_context} {transcript_text}".casefold())
    if _ACCOUNT_VERIFIED_RE.search(blob):
        has_verified_backing = bool(cue.get("verified_receipt") and cue.get("source_url"))
        ent_toks = [
            t
            for t in re.findall(r"[a-z0-9]{3,}", blob.casefold())
            if t not in {"account", "verified", "blue", "tick", "badge", "alert", "notification", "verification", "complete"}
        ]
        if not (has_verified_backing and ent_toks and all(re.search(rf"\b{re.escape(t)}\b", ctx_low) for t in ent_toks)):
            return True
    if _GENERIC_STOCK_PROTEST_RE.search(blob):
        if "stock " in blob.casefold() or "generic " in blob.casefold():
            return True
        has_verified_backing = bool(cue.get("verified_receipt") or (cue.get("source_url") and cue.get("confidence", 0.0) >= 0.80))
        ctx_toks = {
            t
            for t in re.findall(r"[a-z0-9]{4,}", ctx_low)
            if t not in {"this", "that", "with", "from", "about", "they", "what", "when", "where", "podcast", "south", "africa"}
        }
        blob_toks = set(re.findall(r"[a-z0-9]{4,}", blob.casefold()))
        if not (has_verified_backing and len(ctx_toks & blob_toks) >= 2):
            return True
    return False


def _clean_text(value: Any, max_len: int) -> str:
    txt = _strip_unsupported_emoji(value)
    if len(txt) <= max_len:
        return txt
    words = txt.split()
    acc: list[str] = []
    for w in words:
        cand = " ".join([*acc, w])
        if acc and len(cand) > max_len:
            break
        acc.append(w)
    return " ".join(acc)[:max_len]


def _word_timeline(cut_words: list[dict[str, Any]], source_start: float) -> list[tuple[float, str]]:
    out: list[tuple[float, str]] = []
    for row in cut_words or []:
        word = str(row.get("word", row.get("text", ""))).strip()
        if not word:
            continue
        try:
            s = float(row["start"])
            e = float(row["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if e <= s:
            continue
        rel = round(max(0.0, s - float(source_start)), 2)
        out.append((rel, word))
    return out


def _offline_fallback_cues(timeline: list[tuple[float, str]], duration: float) -> list[dict[str, Any]]:
    """Deterministic fallback matching concrete spoken alerts/objects when Gemini is offline."""
    if not timeline or duration < 6.0:
        return []
    found: list[dict[str, Any]] = []
    joined_pairs = [
        (i, f"{timeline[i][1]} {timeline[i + 1][1]}".casefold(), timeline[i][0])
        for i in range(len(timeline) - 1)
    ]
    for _, phrase, rel_t in joined_pairs:
        norm_p = re.sub(r"[^a-z0-9\s]", "", phrase)
        if any(k in norm_p for k in ("apple billing", "bank alert", "billing")):
            found.append({
                "trigger_time_s": rel_t,
                "duration_s": 2.2,
                "card_kind": "notification",
                "title": "Apple Billing",
                "subtitle": "Monthly charge processed",
                "visual_prompt": "",
                "sfx": "pop",
            })
            break
    for i, (rel_t, raw_w) in enumerate(timeline):
        nxt = timeline[i + 1][1] if i + 1 < len(timeline) else ""
        two = re.sub(r"[^a-z0-9\s]", "", f"{raw_w} {nxt}".casefold()).strip()
        one = re.sub(r"[^a-z0-9]", "", raw_w.casefold())
        if "air fryer" in two or "airfryer" in one:
            found.append({
                "trigger_time_s": rel_t,
                "duration_s": 2.2,
                "card_kind": "object",
                "title": "Air Fryer Locked",
                "subtitle": "",
                "visual_prompt": "Sleek matte black and stainless digital air fryer with a glowing red padlock badge, studio rim lighting on clean dark charcoal background, no text",
                "sfx": "pop",
            })
            break
        if one in ("boxing", "ring", "fight"):
            found.append({
                "trigger_time_s": rel_t,
                "duration_s": 2.2,
                "card_kind": "object",
                "title": "Boxing Showdown",
                "subtitle": "",
                "visual_prompt": "Dramatic red leather boxing gloves clashing with soft golden rim light on a clean dark studio background, photorealistic, no text",
                "sfx": "pop",
            })
            break
        if one in ("brands", "brand", "sponsorship", "sponsor"):
            found.append({
                "trigger_time_s": rel_t,
                "duration_s": 2.2,
                "card_kind": "notification",
                "title": "Brand Deal Alert",
                "subtitle": "Sponsorship review active",
                "visual_prompt": "",
                "sfx": "pop",
            })
            break
        if one in ("police", "station", "bail", "arrested"):
            found.append({
                "trigger_time_s": rel_t,
                "duration_s": 2.2,
                "card_kind": "notification",
                "title": "Case Update",
                "subtitle": "Official filing mentioned",
                "visual_prompt": "",
                "sfx": "whoosh",
            })
            break
        if any(k in two for k in ("monthly subscription", "texted", "notification")):
            found.append({
                "trigger_time_s": rel_t,
                "duration_s": 2.2,
                "card_kind": "notification",
                "title": "Subscription Due",
                "subtitle": "Recurring payment alert",
                "visual_prompt": "",
                "sfx": "pop",
            })
            break
    return found


_HUMAN_FACE_PROMPT_RE = re.compile(
    r"\b(?:person|people|human|portrait|headshot|face|faces|man|woman|boy|girl|lady|"
    r"gentleman|celebrity|streamer|podcaster|youtuber|influencer|host|guest|selfie)\b",
    re.IGNORECASE,
)


def _enforce_cue_budget(
    raw_cues: list[dict[str, Any]],
    duration: float,
    *,
    max_inserts: int = MAX_INSERTS,
    min_start_s: float = MIN_INSERT_START_S,
    min_gap_s: float = MIN_INSERT_GAP_S,
    dur_range: tuple[float, float] = INSERT_DURATION_RANGE,
    topic_context: str = "",
    transcript_text: str = "",
) -> list[dict[str, Any]]:
    """Enforce bounded insert count, start margin, spacing, and valid end bounds."""
    valid: list[dict[str, Any]] = []
    candidates = sorted(raw_cues, key=lambda c: float(c.get("trigger_time_s", 0.0)))
    for cue in candidates:
        try:
            start = float(cue["trigger_time_s"])
            dur = float(cue.get("duration_s", dur_range[0]))
        except (KeyError, TypeError, ValueError):
            continue
        dur = max(dur_range[0], min(dur_range[1], dur))
        max_start = duration - dur - 0.35
        if start < min_start_s or start > max_start or max_start < min_start_s:
            continue
        if valid and start - valid[-1]["start"] < min_gap_s:
            continue
        card_kind = str(cue.get("card_kind") or "object").strip().casefold()
        if card_kind not in ("notification", "object"):
            card_kind = "object"
        sfx = str(cue.get("sfx") or "pop").strip().casefold()
        if sfx not in ("pop", "whoosh", "ding"):
            sfx = "pop"
        title = _clean_text(cue.get("title"), 22) or "Highlight"
        subtitle = _clean_text(cue.get("subtitle"), 32)
        visual_prompt = _clean_text(cue.get("visual_prompt"), 220)
        if card_kind == "object" and _HUMAN_FACE_PROMPT_RE.search(visual_prompt):
            continue
        if _is_misleading_or_unverified_insert(cue, topic_context=topic_context, transcript_text=transcript_text):
            continue
        valid.append({
            "start": round(start, 3),
            "end": round(start + dur, 3),
            "duration": round(dur, 3),
            "card_kind": card_kind,
            "title": title,
            "subtitle": subtitle,
            "visual_prompt": visual_prompt,
            "sfx": sfx,
        })
        if len(valid) >= max_inserts:
            break
    return valid


def _cue_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "inserts": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "trigger_time_s": {"type": "number"},
                        "duration_s": {"type": "number"},
                        "card_kind": {"type": "string", "enum": ["notification", "object"]},
                        "title": {"type": "string"},
                        "subtitle": {"type": "string"},
                        "visual_prompt": {"type": "string"},
                        "sfx": {"type": "string", "enum": ["pop", "whoosh", "ding"]},
                    },
                    "required": ["trigger_time_s", "duration_s", "card_kind", "title", "subtitle", "visual_prompt", "sfx"],
                },
            }
        },
        "required": ["inserts"],
    }


def plan_insert_cues(
    cut_words: list[dict[str, Any]],
    *,
    source_start: float,
    duration: float,
    headline: str = "",
    api_key: str = "",
    model: str = "gemini-3-flash-preview",
    max_inserts: int = MAX_INSERTS,
    min_start_s: float = MIN_INSERT_START_S,
    min_gap_s: float = MIN_INSERT_GAP_S,
    dur_range: tuple[float, float] = INSERT_DURATION_RANGE,
    is_long: bool = False,
) -> list[dict[str, Any]]:
    """Plan tasteful, dialogue-grounded PNG pop-up moments with subtle SFX."""
    timeline = _word_timeline(cut_words, source_start)
    if not timeline or duration < 6.0:
        return []
    if (
        os.environ.get("PYTEST_CURRENT_TEST")
        and not str(api_key or "").strip()
        and os.environ.get("KLIPPINGSA_VIRAL_INSERTS_ALLOW_ENV_IN_TEST") != "1"
    ):
        keys = []
    else:
        keys = klippingsa_gemini_pool.get_api_keys(str(api_key or "").strip())
    if keys:
        transcript_lines = " ".join(f"[{t:.2f}]{w}" for t, w in timeline)
        format_label = "16:9 KlippingSA South African creator/streamer/celeb/podcast drama video" if is_long else "viral South African creator, streamer, celebrity, or podcast YouTube Short"
        prompt = (
            f"You are editing a {format_label}. "
            f"Given the clip duration, headline, and word-level [rel_sec]word timeline, select AT MOST {max_inserts} moments "
            f"(between {min_start_s:.1f}s and {max(min_start_s + 1.0, duration - dur_range[1] - 1.0):.1f}s, spaced >= {min_gap_s:.1f}s apart) "
            "where a tasteful floating PNG overlay adds visual clarity, context, or comedic punch for a concrete alert or inanimate object mentioned right then.\n"
            "Rules:\n"
            f"- Prefer restraint: 1 to {max_inserts} crisp inserts ONLY, never clutter or distract from spoken dialogue.\n"
            "- trigger_time_s MUST match the exact spoken mention of that noun/alert in [rel_sec]word.\n"
            "- NEVER use card_kind='object' to draw or generate real people, celebrities, streamers, podcasters, or human faces — AI-generated human faces look like the wrong person. Only use card_kind='object' for inanimate objects/products/symbols (phone, cash, crown, boxing gloves, trophy, gavel, car, padlock, mic) or card_kind='notification' for bank/DM/news alerts spoken aloud.\n"
            "- Use card_kind='notification' ONLY for real spoken billing/bank/DM/message/news alerts (NEVER invent fake 'Account Verified' badges).\n"
            "- Use card_kind='object' ONLY for concrete inanimate visual objects/products/symbols spoken aloud (NEVER generic protest crowds or stock crowd scenes).\n"
            "- Never invent unmentioned items. Do NOT pick sfx='ding' if the speaker already says 'Ting!' or 'Bing!' near that timestamp — use sfx='pop' instead.\n"
            f"Clip duration: {duration:.2f}s | Hook headline: {headline}\n"
            f"Word timeline:\n{transcript_lines[:14000 if is_long else 6000]}"
        )
        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.0,
                "maxOutputTokens": 2048 if is_long else 1024,
                "responseMimeType": "application/json",
                "responseJsonSchema": _cue_schema(),
                "thinkingConfig": {"thinkingLevel": "LOW"},
            },
        }
        try:
            raw, _used_m, _used_k = klippingsa_gemini_pool.generate_content(
                body,
                primary_key=keys[0],
                timeout=40.0,
            )
            text = klippingsa_gemini_pool.extract_text(raw)
            parsed = json.loads(text) if text else {}
            cues = parsed.get("inserts") if isinstance(parsed, dict) else None
            if isinstance(cues, list):
                budgeted = _enforce_cue_budget(
                    cues,
                    duration,
                    max_inserts=max_inserts,
                    min_start_s=min_start_s,
                    min_gap_s=min_gap_s,
                    dur_range=dur_range,
                    topic_context=headline,
                    transcript_text=" ".join(w for _, w in timeline),
                )
                if budgeted:
                    return budgeted
        except (OSError, ValueError, urllib.error.URLError, TimeoutError, RuntimeError):
            pass
    return _enforce_cue_budget(
        _offline_fallback_cues(timeline, duration),
        duration,
        max_inserts=max_inserts,
        min_start_s=min_start_s,
        min_gap_s=min_gap_s,
        dur_range=dur_range,
        topic_context=headline,
        transcript_text=" ".join(w for _, w in timeline),
    )


def _generate_gemini_image(prompt: str, api_key: str) -> Image.Image | None:
    keys = klippingsa_gemini_pool.get_api_keys(api_key)
    if not keys or not prompt.strip():
        return None
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseModalities": ["IMAGE"]},
    }
    try:
        raw, _used_m, _used_k = klippingsa_gemini_pool.generate_content(
            body,
            primary_key=keys[0],
            models=_IMAGE_MODELS,
            timeout=45.0,
        )
        for cand in raw.get("candidates", []):
            for part in cand.get("content", {}).get("parts", []):
                inline = part.get("inlineData") or {}
                b64 = inline.get("data")
                if isinstance(b64, str) and b64:
                    return Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGBA")
    except (OSError, ValueError, urllib.error.URLError, TimeoutError, RuntimeError):
        return None
    return None


def _draw_rounded_card_base(w: int, h: int, pad: int, radius: int, *, border_rgba: tuple[int, int, int, int]) -> tuple[Image.Image, int, int, int, int]:
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(shadow)
    x0, y0, x1, y1 = pad, pad, w - pad - 1, h - pad - 1
    sdraw.rounded_rectangle([x0, y0 + 4, x1, y1 + 4], radius=radius, fill=(0, 0, 0, 155))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=9))
    canvas.alpha_composite(shadow)
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=(18, 20, 28, 232), outline=border_rgba, width=2)
    return canvas, x0, y0, x1, y1


def _render_notification_png(cue: dict[str, Any], out: Path) -> Path:
    w, h = 480, 154
    pad = 14
    canvas, x0, y0, x1, y1 = _draw_rounded_card_base(w, h, pad, 26, border_rgba=(255, 255, 255, 72))
    draw = ImageDraw.Draw(canvas)

    title = _clean_text(cue.get("title"), 22) or "Alert"
    subtitle = _clean_text(cue.get("subtitle"), 32) or "Update"
    low = f"{title} {subtitle}".casefold()
    badge_bg = (224, 52, 68, 255) if any(k in low for k in ("bill", "charge", "lock", "case", "police")) else (245, 178, 36, 255)

    bx, by, bs = x0 + 18, y0 + (y1 - y0 - 72) // 2, 72
    draw.rounded_rectangle([bx, by, bx + bs, by + bs], radius=18, fill=badge_bg)
    # Clean crisp geometric card/bell icon inside badge (ASCII-safe across all OS fonts)
    cx, cy = bx + bs // 2, by + bs // 2
    draw.rounded_rectangle([cx - 18, cy - 12, cx + 18, cy + 12], radius=5, fill=(255, 255, 255, 245))
    draw.rectangle([cx - 18, cy - 4, cx + 18, cy + 2], fill=badge_bg)

    font_title = _load_font(26, bold=True)
    font_sub = _load_font(21, bold=False)
    font_now = _load_font(18, bold=False)

    tx = bx + bs + 18
    draw.text((tx, by + 6), title, font=font_title, fill=(255, 255, 255, 255))
    draw.text((tx, by + 40), subtitle, font=font_sub, fill=(208, 214, 226, 245))
    draw.text((x1 - 54, y0 + 18), "now", font=font_now, fill=(165, 174, 190, 220))
    canvas.save(out, format="PNG")
    return out


_GREEN_SUBJECT_RE = re.compile(
    r"\b(?:green|cash|money|dollar|kick|grass|lime|leaf|leaves|plant|frog|avocado|emerald|weed|spinach)\b",
    re.IGNORECASE,
)


def _choose_chroma_rgb(prompt_text: str) -> tuple[int, int, int]:
    """Use pure magenta chroma if the subject itself is green; otherwise pure chroma green."""
    return (255, 0, 255) if _GREEN_SUBJECT_RE.search(str(prompt_text or "")) else (0, 255, 0)


def _build_cutout_prompt(prompt_text: str) -> tuple[str, tuple[int, int, int]]:
    chroma_rgb = _choose_chroma_rgb(prompt_text)
    hex_bg = "#FF00FF" if chroma_rgb == (255, 0, 255) else "#00FF00"
    color_name = "pure bright magenta (#FF00FF)" if chroma_rgb == (255, 0, 255) else "pure neon chroma green (#00FF00)"
    prompt = (
        f"Isolated single subject ONLY: {str(prompt_text or '').strip()}. "
        f"Centered cleanly with generous empty margin on all 4 sides against a completely flat, solid, uniform "
        f"{color_name} chroma-key background ({hex_bg}). Sharp crisp outer subject silhouette, bright studio "
        f"product lighting, ZERO cast shadows, ZERO floor or pedestal, ZERO rectangular box/card/frame, and ZERO text."
    )
    return prompt, chroma_rgb


def _extract_subject_cutout(img: Image.Image, *, chroma_rgb: tuple[int, int, int] = (0, 255, 0)) -> Image.Image:
    """Strip solid/chroma background via border-connected keying + GrabCut fallback, preserving non-square silhouette."""
    import cv2
    import numpy as np

    rgba = np.array(img.convert("RGBA"), dtype=np.uint8)
    h, w = rgba.shape[:2]
    if h < 16 or w < 16:
        return img.convert("RGBA")

    rgb = rgba[:, :, :3].astype(np.float32)
    border = np.concatenate([
        rgb[:4, :, :].reshape(-1, 3),
        rgb[-4:, :, :].reshape(-1, 3),
        rgb[:, :4, :].reshape(-1, 3),
        rgb[:, -4:, :].reshape(-1, 3),
    ], axis=0)
    bg_rgb = np.median(border, axis=0)
    chroma_vec = np.array(chroma_rgb, dtype=np.float32)

    # Check whether border actually looks near-uniform or matches chroma key
    dist_bg = np.linalg.norm(rgb - bg_rgb, axis=2)
    dist_chroma = np.linalg.norm(rgb - chroma_vec, axis=2)
    is_magenta = chroma_rgb == (255, 0, 255)

    if is_magenta:
        chroma_excess = np.minimum(rgb[:, :, 0], rgb[:, :, 2]) - rgb[:, :, 1]
    else:
        chroma_excess = rgb[:, :, 1] - np.maximum(rgb[:, :, 0], rgb[:, :, 2])

    bg_candidate = (
        (dist_bg <= 58.0)
        | (dist_chroma <= 105.0)
        | ((chroma_excess >= 42.0) & (dist_chroma <= 155.0))
    ).astype(np.uint8)

    # Keep only background regions connected to outer borders (+ strong pure interior chroma holes)
    num_labels, labels = cv2.connectedComponents(bg_candidate, connectivity=8)
    border_labels = set(np.unique(labels[0, :]).tolist()) | set(np.unique(labels[-1, :]).tolist()) | set(np.unique(labels[:, 0]).tolist()) | set(np.unique(labels[:, -1]).tolist())
    border_labels.discard(0)
    if border_labels:
        ext_bg = np.isin(labels, list(border_labels))
    else:
        ext_bg = np.zeros((h, w), dtype=bool)
    pure_holes = (dist_chroma <= 82.0) & (chroma_excess >= 55.0)
    bg_mask = ext_bg | pure_holes
    fg_mask = ~bg_mask

    fg_ratio = float(fg_mask.mean())
    if fg_ratio < 0.03 or fg_ratio > 0.92:
        # Fallback: GrabCut central foreground extraction if Gemini drew an unkeyable scene
        bgr = cv2.cvtColor(rgba[:, :, :3], cv2.COLOR_RGB2BGR)
        gc_mask = np.zeros((h, w), np.uint8)
        pad_x = max(2, int(w * 0.06))
        pad_y = max(2, int(h * 0.06))
        rect = (pad_x, pad_y, max(4, w - 2 * pad_x), max(4, h - 2 * pad_y))
        bgd_model = np.zeros((1, 65), np.float64)
        fgd_model = np.zeros((1, 65), np.float64)
        try:
            cv2.grabCut(bgr, gc_mask, rect, bgd_model, fgd_model, 5, cv2.GC_INIT_WITH_RECT)
            gc_fg = (gc_mask == cv2.GC_FGD) | (gc_mask == cv2.GC_PR_FGD)
            if 0.03 <= float(gc_fg.mean()) <= 0.90:
                fg_mask = gc_fg
        except Exception:
            pass

    alpha = (fg_mask.astype(np.uint8) * 255)
    # Remove tiny isolated specks via largest-ish component retention (> 1.5% of foreground)
    fg_num, fg_labels, fg_stats, _ = cv2.connectedComponentsWithStats((alpha > 0).astype(np.uint8), connectivity=8)
    if fg_num > 2:
        areas = fg_stats[1:, cv2.CC_STAT_AREA]
        keep_thresh = max(32, int(areas.max() * 0.04))
        keep_mask = np.zeros_like(alpha, dtype=bool)
        for lbl_idx, area in enumerate(areas, start=1):
            if int(area) >= keep_thresh:
                keep_mask |= (fg_labels == lbl_idx)
        alpha = np.where(keep_mask, alpha, 0).astype(np.uint8)

    # Anti-aliased smooth alpha edge + chroma spill suppression on rim
    alpha_f = cv2.GaussianBlur(alpha.astype(np.float32), (3, 3), 0.7)
    alpha = np.clip(alpha_f, 0, 255).astype(np.uint8)

    # Despill chroma halo inside the 4px boundary rim
    kernel_rim = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    eroded = cv2.erode((alpha > 128).astype(np.uint8), kernel_rim, iterations=1) > 0
    rim = (alpha > 0) & (~eroded)
    out_rgba = rgba.copy()
    if np.any(rim):
        r_ch = out_rgba[:, :, 0].astype(np.int16)
        g_ch = out_rgba[:, :, 1].astype(np.int16)
        b_ch = out_rgba[:, :, 2].astype(np.int16)
        if is_magenta:
            r_ch = np.where(rim, np.minimum(r_ch, g_ch + 16), r_ch)
            b_ch = np.where(rim, np.minimum(b_ch, g_ch + 16), b_ch)
        else:
            limit = np.maximum(r_ch, b_ch) + 12
            g_ch = np.where(rim, np.minimum(g_ch, limit), g_ch)
        out_rgba[:, :, 0] = np.clip(r_ch, 0, 255).astype(np.uint8)
        out_rgba[:, :, 1] = np.clip(g_ch, 0, 255).astype(np.uint8)
        out_rgba[:, :, 2] = np.clip(b_ch, 0, 255).astype(np.uint8)
    out_rgba[:, :, 3] = alpha

    ys, xs = np.where(alpha > 16)
    if len(xs) == 0 or len(ys) == 0:
        return img.convert("RGBA")
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    return Image.fromarray(out_rgba[y0:y1, x0:x1], mode="RGBA")


def _apply_subject_sticker_outline(
    cutout: Image.Image,
    *,
    max_side: int = 310,
    outline_px: int = 9,
    outline_rgba: tuple[int, int, int, int] = (255, 255, 255, 255),
) -> Image.Image:
    """Wrap an extracted RGBA subject in a crisp contour-following white sticker outline and soft shadow."""
    import cv2
    import numpy as np

    subj = cutout.convert("RGBA")
    scale = min(max_side / max(1, subj.width), max_side / max(1, subj.height))
    new_w = max(24, int(round(subj.width * scale)))
    new_h = max(24, int(round(subj.height * scale)))
    subj = subj.resize((new_w, new_h), Image.Resampling.LANCZOS)

    pad = outline_px + 20
    cw, ch = new_w + 2 * pad, new_h + 2 * pad
    padded = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    padded.paste(subj, (pad, pad), subj)

    alpha = np.array(padded.getchannel("A"), dtype=np.uint8)
    solid_mask = (alpha >= 96).astype(np.uint8) * 255
    ksize = 2 * outline_px + 1
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ksize, ksize))
    dilated = cv2.dilate(solid_mask, kernel, iterations=1)
    # Slightly soften outer silhouette anti-aliasing without losing solid outline opacity
    dilated_smooth = cv2.GaussianBlur(dilated.astype(np.float32), (3, 3), 0.75)
    outline_alpha = np.clip(dilated_smooth * 1.15, 0, 255).astype(np.uint8)
    outline_alpha = np.maximum(outline_alpha, (dilated > 128).astype(np.uint8) * 255)

    r, g, b, _ = outline_rgba
    outline_arr = np.zeros((ch, cw, 4), dtype=np.uint8)
    outline_arr[:, :, 0] = r
    outline_arr[:, :, 1] = g
    outline_arr[:, :, 2] = b
    outline_arr[:, :, 3] = (outline_alpha.astype(np.uint16) * outline_rgba[3] // 255).astype(np.uint8)
    outline_img = Image.fromarray(outline_arr, mode="RGBA")

    # Soft drop-shadow matching the irregular sticker contour
    shadow_alpha = (outline_alpha.astype(np.float32) * (135.0 / 255.0)).astype(np.uint8)
    shadow_mask = Image.fromarray(shadow_alpha, mode="L").filter(ImageFilter.GaussianBlur(radius=9))
    shadow_layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    black_shadow = Image.new("RGBA", (cw, ch), (0, 0, 0, 255))
    black_shadow.putalpha(shadow_mask)
    shadow_layer.paste(black_shadow, (0, 6), shadow_mask)

    canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    canvas.alpha_composite(shadow_layer)
    canvas.alpha_composite(outline_img)
    canvas.alpha_composite(padded)
    return canvas


def _offline_subject_silhouette(title: str) -> Image.Image:
    """Fallback non-square transparent emblem silhouette (zero rectangular box)."""
    size = 240
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    cx, cy = size // 2, size // 2
    pts = []
    for i in range(16):
        ang = i * math.pi / 8.0 - math.pi / 2.0
        rad = 104.0 if i % 2 == 0 else 80.0
        pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
    draw.polygon(pts, fill=(32, 38, 56, 255), outline=(255, 215, 0, 255), width=6)
    draw.ellipse([cx - 56, cy - 56, cx + 56, cy + 56], fill=(24, 28, 42, 255), outline=(255, 215, 0, 220), width=4)
    draw.polygon([(cx - 18, cy - 28), (cx + 28, cy), (cx - 18, cy + 28)], fill=(255, 215, 0, 255))
    return im


def _render_object_png(cue: dict[str, Any], out: Path, *, api_key: str) -> Path:
    raw_prompt = str(cue.get("visual_prompt") or cue.get("title") or "").strip()
    cutout_prompt, chroma_rgb = _build_cutout_prompt(raw_prompt)
    generated = _generate_gemini_image(cutout_prompt, api_key) if api_key else None
    if generated is not None:
        cutout = _extract_subject_cutout(generated, chroma_rgb=chroma_rgb)
    else:
        cutout = _offline_subject_silhouette(str(cue.get("title") or ""))
    sticker = _apply_subject_sticker_outline(cutout, max_side=340, outline_px=9)
    sticker.save(out, format="PNG")
    return out


def _render_long_context_banner_png(
    publisher: str,
    headline: str,
    cache_dir: Path,
    *,
    source_thumb_path: str | Path | None = None,
    source_title: str = "",
    canvas_width: int = 1280,
) -> Path:
    """Render and cache a crisp obsidian-gold broadcast SOURCE context banner for 16:9 long-form."""
    cards_dir = Path(cache_dir) / "cards"
    cards_dir.mkdir(parents=True, exist_ok=True)
    pub = _clean_text(publisher, 34) or "South African Creator"
    raw_head = headline or source_title or "Full Exchange & Context"
    raw_head = re.sub(r"\s*\|\s*[^|]{0,40}$", "", str(raw_head)).strip().rstrip(" |•—–-.,;:")
    head = (_clean_text(raw_head, 58) or "Full Exchange & Context").rstrip(" |•—–-.,;:")
    if head.casefold().startswith(f"{pub.casefold()}:"):
        head = (_clean_text(head[len(pub) + 1:], 58) or head).rstrip(" |•—–-.,;:")

    thumb_p = Path(source_thumb_path) if source_thumb_path else None
    has_thumb = bool(thumb_p and thumb_p.is_file() and thumb_p.stat().st_size > 256)
    v2_style = has_thumb or int(canvas_width or 1280) >= 1800 or os.environ.get("SA_BOT_KLIPPINGSA_LONG_RECEIPTS") == "1"
    thumb_sha = _sha256_file(thumb_p)[:12] if has_thumb and thumb_p else ""

    sig = json.dumps(
        {
            "v": 2 if v2_style else 1,
            "kind": "context_banner",
            "publisher": pub,
            "headline": head,
            "thumb_sha": thumb_sha,
            "cw": int(canvas_width or 1280),
        },
        sort_keys=True,
    )
    digest = hashlib.sha256(sig.encode("utf-8")).hexdigest()[:16]
    out = cards_dir / f"card_context_banner_{digest}.png"
    if out.is_file() and out.stat().st_size > 256:
        return out

    if v2_style:
        hi = int(canvas_width or 1280) >= 1800
        w, h, pad = (740, 124, 12) if hi else (620, 106, 10)
        canvas, x0, y0, x1, y1 = _draw_rounded_card_base(w, h, pad, 16, border_rgba=(212, 168, 67, 232))
        draw = ImageDraw.Draw(canvas)
        text_x = x0 + 24
        if has_thumb and thumb_p is not None:
            tw, th = (146, 82) if hi else (124, 70)
            ty = y0 + ((y1 - y0) - th) // 2
            tx = x0 + 14
            try:
                with Image.open(thumb_p) as im:
                    thumb = ImageOps.fit(im.convert("RGBA"), (tw, th), method=Image.Resampling.LANCZOS)
                mask = Image.new("L", (tw, th), 0)
                ImageDraw.Draw(mask).rounded_rectangle([0, 0, tw - 1, th - 1], radius=10, fill=255)
                thumb.putalpha(mask)
                canvas.alpha_composite(thumb, dest=(tx, ty))
                draw.rounded_rectangle([tx - 1, ty - 1, tx + tw, ty + th], radius=10, outline=(212, 168, 67, 230), width=2)
                text_x = tx + tw + 16
            except Exception:
                draw.rounded_rectangle([x0 + 12, y0 + 14, x0 + 18, y1 - 14], radius=3, fill=(245, 194, 66, 255))
        else:
            draw.rounded_rectangle([x0 + 12, y0 + 14, x0 + 18, y1 - 14], radius=3, fill=(245, 194, 66, 255))

        font_tag = _load_font(20 if hi else 16, bold=True)
        font_head = _load_font(25 if hi else 20, bold=True)
        draw.text((text_x, y0 + (10 if hi else 10)), f"ORIGINAL SOURCE • {pub.upper()}", font=font_tag, fill=(245, 194, 66, 255))
        max_chars = 30 if has_thumb else 40
        words = head.split()
        l1_parts: list[str] = []
        for w_tok in words:
            cand = " ".join([*l1_parts, w_tok])
            if l1_parts and len(cand) > max_chars:
                break
            l1_parts.append(w_tok)
        line1 = " ".join(l1_parts).rstrip(" |•—–-")
        rem_words = words[len(l1_parts):]
        if rem_words:
            l2_parts: list[str] = []
            for w_tok in rem_words:
                cand = " ".join([*l2_parts, w_tok])
                if l2_parts and len(cand) > max_chars:
                    break
                l2_parts.append(w_tok)
            line2 = " ".join(l2_parts).rstrip(" |•—–-")
            if len(l2_parts) < len(rem_words) and line2:
                line2 = f"{line2.rstrip('.,;:!? |•—–-')}..."
            draw.text((text_x, y0 + (38 if hi else 32)), line1, font=font_head, fill=(255, 255, 255, 255))
            draw.text((text_x, y0 + (67 if hi else 56)), line2, font=font_head, fill=(235, 240, 248, 250))
        else:
            draw.text((text_x, y0 + (46 if hi else 38)), (line1 or head).rstrip(" |•—–-"), font=font_head, fill=(255, 255, 255, 255))
        canvas.save(out, format="PNG")
        return out

    w, h, pad = 580, 96, 12
    canvas, x0, y0, x1, y1 = _draw_rounded_card_base(w, h, pad, 16, border_rgba=(212, 168, 67, 210))
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle([x0 + 12, y0 + 14, x0 + 18, y1 - 14], radius=3, fill=(245, 194, 66, 255))

    font_tag = _load_font(15, bold=True)
    font_head = _load_font(20, bold=True)
    draw.text((x0 + 30, y0 + 13), f"SOURCE: {pub.upper()}", font=font_tag, fill=(245, 194, 66, 255))
    draw.text((x0 + 30, y0 + 37), head, font=font_head, fill=(248, 250, 252, 255))
    canvas.save(out, format="PNG")
    return out


def render_insert_card_png(cue: dict[str, Any], cache_dir: Path, *, api_key: str = "") -> Path:
    """Render and content-hash cache an RGBA PNG insert card."""
    cards_dir = Path(cache_dir) / "cards"
    cards_dir.mkdir(parents=True, exist_ok=True)
    card_kind = str(cue.get("card_kind") or "object").strip().casefold()
    sig = json.dumps({
        "v": 2,
        "kind": card_kind,
        "title": cue.get("title", ""),
        "subtitle": cue.get("subtitle", ""),
        "prompt": cue.get("visual_prompt", "") if card_kind == "object" else "",
        "has_key": bool(api_key) if card_kind == "object" else False,
    }, sort_keys=True)
    digest = hashlib.sha256(sig.encode("utf-8")).hexdigest()[:16]
    out = cards_dir / f"card_{card_kind}_{digest}.png"
    if out.is_file() and out.stat().st_size > 256:
        return out
    if card_kind == "notification":
        return _render_notification_png(cue, out)
    return _render_object_png(cue, out, api_key=api_key)


def _overlaps_dip(t: float, audio_dips: list[tuple[float, float]] | list[list[float]], margin: float = 0.30) -> bool:
    for span in audio_dips or ():
        if len(span) >= 2 and (float(span[0]) - margin) <= t <= (float(span[1]) + margin):
            return True
    return False


def prepare_viral_inserts(
    project: dict[str, Any],
    *,
    cache_dir: Path,
    width: int,
    height: int,
    api_key: str = "",
    audio_dips: list[tuple[float, float]] | list[list[float]] = (),
    is_long: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Plan and synthesize tasteful PNG overlay cards and subtle SFX for Shorts or 16:9 Long-Form."""
    segs = project.get("segments") or []
    if not segs or (not is_long and len(segs) != 1):
        return [], []
    seg = max(segs, key=lambda s: float(s.get("source_end", 0)) - float(s.get("source_start", 0))) if is_long else segs[0]
    try:
        src_start = float(seg["source_start"])
        src_end = float(seg["source_end"])
    except (KeyError, TypeError, ValueError):
        return [], []
    duration = src_end - src_start
    if duration < 6.0:
        return [], []

    body_offset = float(seg.get("output_start", 0.0)) if is_long else 0.0
    max_ins = 7 if is_long else MAX_INSERTS
    min_start = 10.0 if is_long else MIN_INSERT_START_S
    min_gap = max(28.0, duration / 9.0) if is_long else MIN_INSERT_GAP_S
    dur_rng = (3.0, 3.5) if is_long else INSERT_DURATION_RANGE
    use_real_cutouts_only = is_long and (
        os.environ.get("SA_BOT_KLIPPINGSA_LONG_REAL_CUTOUTS") == "1"
        or project.get("verified_person_cutouts") is not None
    )
    use_bass_drops = is_long and os.environ.get("SA_BOT_KLIPPINGSA_LONG_BASS_DROPS") == "1"

    cues = [] if use_real_cutouts_only else plan_insert_cues(
        seg.get("cut_words") or [],
        source_start=src_start,
        duration=duration,
        headline=str(project.get("clip_headline") or ""),
        api_key=api_key,
        max_inserts=max_ins,
        min_start_s=min_start,
        min_gap_s=min_gap,
        dur_range=dur_rng,
        is_long=is_long,
    )
    inserts: list[dict[str, Any]] = []
    sfx_list: list[dict[str, Any]] = []
    max_sfx = 14 if is_long else MAX_SFX

    if is_long:
        v3_mode = os.environ.get("SA_BOT_KLIPPINGSA_LONG_V3") == "1"
        banner_start = round(body_offset + 0.4, 3)
        banner_span_end = 3.8 if v3_mode else 7.4
        banner_end = round(min(body_offset + duration - 1.0, body_offset + banner_span_end), 3)
        if banner_end > banner_start + 1.0:
            raw_ev = str(project.get("evidence_attribution") or "").strip()
            pub_label = str(
                (raw_ev if raw_ev and raw_ev.casefold() != "south african podcast" else "")
                or project.get("source_channel")
                or project.get("publisher")
                or raw_ev
                or "Podcast"
            )
            head_label = str(project.get("clip_headline") or project.get("source_title") or "Full Exchange & Context")
            banner_path = _render_long_context_banner_png(
                pub_label,
                head_label,
                cache_dir,
                source_thumb_path=project.get("source_thumb_path"),
                source_title=str(project.get("source_title") or ""),
                canvas_width=int(width),
            )
            with Image.open(banner_path) as bim:
                _, banner_h = bim.size
            v2_banner = (
                os.environ.get("SA_BOT_KLIPPINGSA_LONG_SUBTITLES") == "1"
                or os.environ.get("SA_BOT_KLIPPINGSA_LONG_RECEIPTS") == "1"
            )
            banner_x = 128 if v2_banner else 36
            banner_y = 32 if v2_banner else max(40, int(height) - 118)
            inserts.append({
                "path": str(banner_path),
                "sha256": _sha256_file(banner_path),
                "start": banner_start,
                "end": banner_end,
                "x": banner_x,
                "y": banner_y,
                "title": _clean_text(head_label, 42) or pub_label,
                "card_kind": "context_banner",
            })
        v3_mode = os.environ.get("SA_BOT_KLIPPINGSA_LONG_V3") == "1"
        cutout_cap = 6 if v3_mode else 3
        seg_source_path = Path(str(seg.get("source_path") or "")) if seg.get("source_path") else None
        if seg_source_path is not None and not seg_source_path.is_file():
            seg_source_path = None
        from klippingsa_web_receipts import pick_face_safe_card_slot

        whoosh_path = None
        pop_path = None
        riser_path = None
        for idx_pc, pc in enumerate((project.get("verified_person_cutouts") or [])[:cutout_cap]):
            c_path = Path(str(pc.get("cutout_path") or ""))
            if not c_path.is_file():
                continue
            with Image.open(c_path) as cim:
                cw, ch = cim.size
            trig_body = float(pc.get("trigger_time_s", 0.0) or 0.0)
            probe_trig = float(pc.get("orig_trigger_time_s", trig_body) or trig_body)
            dur_s = max(2.4, min(4.2, float(pc.get("duration_s", 3.2) or 3.2)))
            tl_start = round(body_offset + trig_body, 3)
            tl_end = round(min(body_offset + duration - 0.8, tl_start + dur_s), 3)
            if tl_end <= tl_start + 0.8:
                continue
            slot = pick_face_safe_card_slot(
                seg_source_path,
                src_start + probe_trig,
                dur_s,
                cw,
                ch,
                canvas_w=int(width),
                canvas_h=int(height),
                allow_center=(not v3_mode),
                prefer_order=("right", "left") if v3_mode else None,
                fallback_min_overlap=False,
            )
            if slot is None:
                if seg_source_path is not None:
                    print(
                        f"[viral_inserts] drop_cutout_face_collision person={pc.get('person_name')!r}",
                        flush=True,
                    )
                    continue
                cx = 48 if (idx_pc % 2 == 1) else max(24, int(width) - cw - 48)
                cy = max(90, int(height) - ch - int(height * 0.19))
                slide_side = "left" if cx < int(width) // 2 else "right"
                use_cpath = c_path
            else:
                use_cpath = c_path
                if float(slot.get("scale", 1.0)) < 0.99:
                    compact_c = c_path.with_name(c_path.stem + "_compact.png")
                    new_cw = max(80, int(round(cw * float(slot["scale"]))))
                    new_ch = max(80, int(round(ch * float(slot["scale"]))))
                    with Image.open(c_path) as cim_r:
                        cim_r.resize((new_cw, new_ch), Image.Resampling.LANCZOS).save(compact_c, "PNG")
                    use_cpath = compact_c
                cx, cy = int(slot["x"]), int(slot["y"])
                slide_side = str(slot.get("side") or "right")
            inserts.append({
                "path": str(use_cpath),
                "sha256": _sha256_file(use_cpath),
                "start": tl_start,
                "end": tl_end,
                "x": cx,
                "y": cy,
                "slide_side": slide_side,
                "title": _clean_text(pc.get("person_name") or "Subject", 36),
                "card_kind": "person_receipt" if v3_mode else "subject",
                "verified_person": True,
            })
            if v3_mode and len(sfx_list) < max_sfx and not _overlaps_dip(tl_start, audio_dips):
                if pop_path is None:
                    pop_path = ensure_sfx_wav("pop", cache_dir)
                sfx_list.append({
                    "path": str(pop_path),
                    "sha256": _sha256_file(pop_path),
                    "time": tl_start,
                    "volume": 0.46,
                    "kind": "pop",
                })
        topic_ctx_str = " ".join(str(project.get(k) or "") for k in ("clip_headline", "topic_anchor", "source_title"))
        transcript_str = " ".join(str(w.get("word") or w.get("text") or "") for w in (seg.get("cut_words") or []))
        social_cards = project.get("verified_social_cards") or []
        if social_cards:
            for sc in social_cards[:6]:
                if _is_misleading_or_unverified_insert(sc, topic_context=topic_ctx_str, transcript_text=transcript_str):
                    continue
                sc_path = Path(str(sc.get("card_path") or ""))
                if not sc_path.is_file():
                    continue
                with Image.open(sc_path) as sim:
                    sw, sh = sim.size
                trig_body = float(sc.get("trigger_time_s", 0.0) or 0.0)
                probe_trig = float(sc.get("orig_trigger_time_s", trig_body) or trig_body)
                c_kind = str(sc.get("card_kind") or "tweet_receipt")
                max_dur = 5.8 if c_kind == "context_callout" else 4.8
                dur_s = max(3.2, min(max_dur, float(sc.get("duration_s", 4.2) or 4.2)))
                tl_start = round(body_offset + trig_body, 3)
                tl_end = round(min(body_offset + duration - 0.8, tl_start + dur_s), 3)
                if tl_end <= tl_start + 0.8:
                    continue
                slot = pick_face_safe_card_slot(
                    seg_source_path,
                    src_start + probe_trig,
                    dur_s,
                    sw,
                    sh,
                    canvas_w=int(width),
                    canvas_h=int(height),
                    allow_center=True,
                    prefer_order=(
                        ("left", "right", "center")
                        if c_kind == "context_callout"
                        else (("right", "left", "center") if c_kind == "tweet_receipt" else None)
                    ),
                    fallback_min_overlap=(c_kind in ("context_callout", "tweet_receipt")),
                )
                if slot is None:
                    print(
                        f"[viral_inserts] drop_social_face_collision title={sc.get('author') or sc.get('badge_tag')!r}",
                        flush=True,
                    )
                    continue
                use_path = sc_path
                if float(slot.get("scale", 1.0)) < 0.99:
                    compact_path = sc_path.with_name(sc_path.stem + "_compact.png")
                    new_w = max(120, int(round(sw * float(slot["scale"]))))
                    new_h = max(48, int(round(sh * float(slot["scale"]))))
                    with Image.open(sc_path) as sim_c:
                        sim_c.resize((new_w, new_h), Image.Resampling.LANCZOS).save(compact_path, "PNG")
                    use_path = compact_path
                slot_y = int(slot["y"])
                if c_kind == "context_callout" and tl_start < 12.0 and slot.get("side") == "left":
                    slot_y = max(slot_y, 126)
                inserts.append({
                    "path": str(use_path),
                    "sha256": _sha256_file(use_path),
                    "start": tl_start,
                    "end": tl_end,
                    "x": int(slot["x"]),
                    "y": slot_y,
                    "slide_side": str(slot.get("side") or "right"),
                    "title": _clean_text(sc.get("author") or sc.get("badge_tag") or "Social Receipt", 36),
                    "card_kind": c_kind,
                })
                if len(sfx_list) < max_sfx and not _overlaps_dip(tl_start, audio_dips):
                    if pop_path is None:
                        pop_path = ensure_sfx_wav("pop", cache_dir)
                    sfx_list.append({
                        "path": str(pop_path),
                        "sha256": _sha256_file(pop_path),
                        "time": tl_start,
                        "volume": 0.46 if v3_mode else 0.26,
                        "kind": "pop",
                    })
        for vr in (project.get("video_receipts") or []):
            vr_t = round(
                float(vr["start"]) if vr.get("start") is not None else (body_offset + float(vr.get("trigger_time_s", 0.0) or 0.0)),
                3,
            )
            vr_end_raw = vr.get("end")
            vr_end = round(
                float(vr_end_raw) if vr_end_raw is not None else (vr_t + float(vr.get("duration_s", 4.5) or 4.5)),
                3,
            )
            if vr_t > body_offset + 0.5 and len(sfx_list) < max_sfx and not _overlaps_dip(vr_t, audio_dips):
                if v3_mode:
                    if pop_path is None:
                        pop_path = ensure_sfx_wav("pop", cache_dir)
                    sfx_list.append({
                        "path": str(pop_path),
                        "sha256": _sha256_file(pop_path),
                        "time": vr_t,
                        "volume": 0.46,
                        "kind": "pop",
                    })
                    exit_t = round(vr_end - 0.18, 3)
                    if exit_t > vr_t + 0.4 and len(sfx_list) < max_sfx and not _overlaps_dip(exit_t, audio_dips):
                        if whoosh_path is None:
                            whoosh_path = ensure_sfx_wav("whoosh", cache_dir)
                        sfx_list.append({
                            "path": str(whoosh_path),
                            "sha256": _sha256_file(whoosh_path),
                            "time": exit_t,
                            "volume": 0.22,
                            "kind": "whoosh",
                        })
                else:
                    if whoosh_path is None:
                        whoosh_path = ensure_sfx_wav("whoosh", cache_dir)
                    sfx_list.append({
                        "path": str(whoosh_path),
                        "sha256": _sha256_file(whoosh_path),
                        "time": vr_t,
                        "volume": 0.24,
                        "kind": "whoosh",
                    })
        if use_bass_drops:
            bass_path = None
            bass_kind = "bass_drop_v3" if v3_mode else "bass_drop"
            last_bass_t = -999.0
            bass_count = 0
            for sm in (project.get("shock_moments") or []):
                trig_t = round(body_offset + float(sm.get("trigger_time_s", -999.0) or -999.0), 3)
                if trig_t <= body_offset + 2.0 or trig_t >= body_offset + duration - 2.0:
                    continue
                if (trig_t - last_bass_t) < 90.0:
                    continue
                if bass_path is None:
                    bass_path = ensure_sfx_wav(bass_kind, cache_dir)
                sfx_list.append({
                    "path": str(bass_path),
                    "sha256": _sha256_file(bass_path),
                    "time": trig_t,
                    "volume": 0.44 if v3_mode else 0.32,
                    "kind": "bass_drop",
                })
                last_bass_t = trig_t
                bass_count += 1
                if bass_count >= 2:
                    break
        added_bumper_exit = False
        hook_segs = [
            co_seg for co_seg in segs
            if co_seg is not seg and (co_seg.get("beat_type") == "hook" or str(co_seg.get("id") or "").startswith("cold_open_"))
        ]
        for co_seg in hook_segs[-1:]:
            raw_end = co_seg.get("output_end")
            if raw_end is None:
                raw_end = float(co_seg.get("output_start", 0.0)) + max(
                    0.0, float(co_seg.get("source_end", 0.0)) - float(co_seg.get("source_start", 0.0))
                )
            cut_t = round(float(raw_end), 3)
            if 0.5 <= cut_t < body_offset and len(sfx_list) < max_sfx and not _overlaps_dip(cut_t, audio_dips):
                if riser_path is None:
                    riser_path = ensure_sfx_wav("riser", cache_dir)
                sfx_list.append({
                    "path": str(riser_path),
                    "sha256": _sha256_file(riser_path),
                    "time": round(max(0.0, cut_t - 0.85), 3),
                    "volume": 0.34 if v3_mode else 0.20,
                    "kind": "riser",
                })
                if not added_bumper_exit and len(sfx_list) < max_sfx and body_offset > 0.5:
                    if whoosh_path is None:
                        whoosh_path = ensure_sfx_wav("whoosh", cache_dir)
                    sfx_list.append({
                        "path": str(whoosh_path),
                        "sha256": _sha256_file(whoosh_path),
                        "time": round(max(0.0, body_offset - 0.05), 3) if v3_mode else cut_t,
                        "volume": 0.20,
                        "kind": "whoosh",
                    })
                    added_bumper_exit = True

    if not is_long and not _overlaps_dip(0.05, audio_dips):
        whoosh_path = ensure_sfx_wav("whoosh", cache_dir)
        sfx_list.append({
            "path": str(whoosh_path),
            "sha256": _sha256_file(whoosh_path),
            "time": 0.05,
            "volume": 0.20,
            "kind": "whoosh",
        })

    no_short_obj = (not is_long) and os.environ.get("SA_BOT_KLIPPINGSA_NO_SHORT_OBJECT_STICKERS") == "1"
    seg_src_path = Path(str(seg.get("source_path") or "")) if (not is_long and seg.get("source_path")) else None
    if seg_src_path is not None and not seg_src_path.is_file():
        seg_src_path = None
    topic_ctx_short = " ".join(str(project.get(k) or "") for k in ("clip_headline", "topic_anchor", "source_title"))
    transcript_short = " ".join(str(w.get("word") or w.get("text") or "") for w in (seg.get("cut_words") or []))
    for cue in cues[:max_ins]:
        kind = cue["card_kind"]
        if no_short_obj and kind == "object":
            continue
        if _is_misleading_or_unverified_insert(cue, topic_context=topic_ctx_short, transcript_text=transcript_short):
            continue
        card_path = render_insert_card_png(cue, cache_dir, api_key=api_key)
        with Image.open(card_path) as im:
            card_w, card_h = im.size
        tl_start = round(cue["start"] + body_offset, 3)
        tl_end = round(cue["end"] + body_offset, 3)
        if is_long:
            x = max(24, int(width) - card_w - 44)
            y = max(56, int(height * 0.085))
        elif kind == "notification":
            x = max(16, (int(width) - card_w) // 2)
            y = max(165, int(height * 0.095))
            if seg_src_path is not None:
                try:
                    from klippingsa_web_receipts import pick_face_safe_card_slot
                    slot = pick_face_safe_card_slot(
                        seg_src_path,
                        src_start + float(cue["start"]),
                        max(1.8, tl_end - tl_start),
                        card_w,
                        card_h,
                        canvas_w=int(width),
                        canvas_h=int(height),
                        allow_center=False,
                        fallback_min_overlap=False,
                    )
                    if slot is None:
                        continue
                    x, y = int(slot["x"]), max(165, min(int(height * 0.24), int(slot["y"])))
                except Exception:
                    pass
        else:
            x = max(24, int(width) - card_w - 36)
            y = max(215, int(height * 0.125))
        inserts.append({
            "path": str(card_path),
            "sha256": _sha256_file(card_path),
            "start": tl_start,
            "end": tl_end,
            "x": x,
            "y": y,
            "title": cue["title"],
            "card_kind": kind,
        })
        if len(sfx_list) < max_sfx and not _overlaps_dip(tl_start, audio_dips):
            sfx_kind = cue["sfx"]
            wav_path = ensure_sfx_wav(sfx_kind, cache_dir)
            sfx_list.append({
                "path": str(wav_path),
                "sha256": _sha256_file(wav_path),
                "time": tl_start,
                "volume": 0.24 if is_long else _SFX_VOLUMES.get(sfx_kind, 0.22),
                "kind": sfx_kind,
            })

    if not is_long and no_short_obj and not inserts and duration >= 8.0:
        safe_head = _clean_text(project.get("clip_headline") or project.get("short_editorial_thesis") or "Mzansi Reaction", 42)
        safe_sub = _clean_text(project.get("source_context_label") or "Studio Claim Breakdown", 52)
        fb_cue = {
            "card_kind": "notification",
            "title": safe_head,
            "subtitle": safe_sub,
            "visual_prompt": "",
        }
        fb_path = render_insert_card_png(fb_cue, cache_dir, api_key="")
        with Image.open(fb_path) as fim:
            fw, _ = fim.size
        fb_start = round(min(max(4.5, duration * 0.22), max(4.5, duration - 4.0)), 3)
        fb_end = round(min(duration - 0.6, fb_start + 2.6), 3)
        if fb_end > fb_start + 1.2:
            inserts.append({
                "path": str(fb_path),
                "sha256": _sha256_file(fb_path),
                "start": fb_start,
                "end": fb_end,
                "x": max(16, (int(width) - fw) // 2),
                "y": max(168, int(height * 0.095)),
                "title": safe_head,
                "card_kind": "notification",
            })

    print(f"[viral_inserts] is_long={is_long} cues={len(cues)} inserts={len(inserts)} sfx={len(sfx_list)}", flush=True)
    return inserts, sfx_list[:max_sfx]
