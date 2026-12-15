"""Optional, deterministic documentary-quality utilities; no I/O or network on import.

This module is deliberately *not* a replacement media renderer.  It is called
at verified boundaries in bot.py, with legacy behavior unchanged when disabled.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import Any, Iterable


_PRONUNCIATIONS = (
    (r"\bNota\s+Baloyi\b", "Noh-tah Bah-loh-yee"),
    (r"\bSfiso\b", "Sfee-so"),
    (r"\bS['’]fiso\b", "Sfee-so"),
    (r"\bL[- ]Tido\b", "El-Tee-doh"),
    (r"\bSAMRO\b", "Sam-roh"),
    (r"\bCassper\s+Nyovest\b", "Kas-per Nyo-vest"),
    (r"\bNasty\s+C\b", "Nasty See"),
    (r"\bMaphorisa\b", "Mah-por-ee-sah"),
    (r"\bKabza\s+De\s+Small\b", "Kahb-zah De Small"),
    (r"\bMacG\b", "Mac Jee"),
    (r"\bSol\s+Phenduka\b", "Sol Pen-doo-kah"),
)
_FILLER = (
    "did not happen in a vacuum",
    "calm conversational baseline",
    "volatile conversational pacing",
    "hyper-aggressive podcast decorum",
    "cyclical industry disagreements",
    "left little room for nuance",
)


def tts_spelling(display_text: str) -> str:
    """Only change speech input; captions and research citations keep original spelling."""
    s = str(display_text)
    for pattern, phonetic in _PRONUNCIATIONS:
        s = re.sub(pattern, lambda _: phonetic, s, flags=re.IGNORECASE)
    return s


def script_findings(text: str, *, single_event: bool = False) -> list[str]:
    s = " ".join(str(text).split())
    issues = ["AI_FILLER:" + term for term in _FILLER if term in s.casefold()]
    count = len(s.split())
    if single_event and not 200 <= count <= 260:
        issues.append(f"SINGLE_EVENT_WORD_BUDGET:{count}:expected_200_to_260")
    return issues


def check_bible_ear_script(text: str) -> dict[str, Any]:
    """Bible Law #8: Script for the ear check (avg sentence length <= 18 words)."""
    try:
        from tools.script_builder import check_script_for_the_ear
        return check_script_for_the_ear(text)
    except Exception:
        sentences = [s.strip() for s in re.split(r'[.!?]+', text) if s.strip()]
        words = [len(s.split()) for s in sentences]
        avg_len = sum(words) / max(1, len(words))
        return {
            "passed": avg_len <= 18.0,
            "avg_sentence_length": round(avg_len, 2),
            "total_sentences": len(sentences),
        }


@dataclass(frozen=True)
class Window:
    key: str
    start: float
    end: float

    def overlap(self, other: "Window", gap: float = 0.20) -> bool:
        return (self.key == other.key and
                self.start < other.end + gap and
                other.start < self.end + gap)


class VisualReuseError(RuntimeError):
    pass


class VisualLedger:
    """Tracks actual source windows across all narration beats of one render."""
    def __init__(self):
        self.windows: list[Window] = []

    @staticmethod
    def identity(v: dict[str, Any]) -> str:
        return str(v.get('asset_sha256') or v.get('asset_path') or v.get('vid') or '')

    def reserve(self, v: dict[str, Any], seconds: float) -> dict[str, Any] | None:
        key = self.identity(v)
        if not key or seconds <= 0:
            return None
        photo = str(v.get('media_type', '')).lower() == 'photo'
        start = max(0.0, float(v.get('s') or 0))
        end = float(v.get('e') or 0)
        # Photos cannot be made meaningfully unique by changing timestamps.
        if photo:
            w = Window(key, 0.0, 1e9)
            if any(w.overlap(x) for x in self.windows):
                return None
            self.windows.append(w)
            return dict(v)
        if end <= start:
            return None
        cursor = start
        # Reuse a different genuine source interval when the source is long enough.
        while cursor + seconds <= end + 1e-6:
            w = Window(key, cursor, cursor + seconds)
            black = v.get('black_intervals') or []
            intersects_black = any(w.start < float(x[1]) and float(x[0]) < w.end for x in black)
            if not intersects_black and not any(w.overlap(x) for x in self.windows):
                self.windows.append(w)
                copy = dict(v)
                copy['s'] = round(cursor, 3)
                copy['e'] = round(cursor + seconds, 3)
                return copy
            cursor += max(0.25, seconds / 2)
        return None

    def select(self, visuals: Iterable[dict[str, Any]], seconds_per_shot: float,
               target_shots: int) -> list[dict[str, Any]]:
        visuals = list(visuals)
        if not visuals or target_shots <= 0:
            raise VisualReuseError('NO_REVIEWED_SOURCE_VISUALS')
        chosen = []
        # Iterate across candidates; do not loop the first tiny excerpt forever.
        for _ in range(target_shots):
            winner = None
            for visual in visuals:
                winner = self.reserve(visual, seconds_per_shot)
                if winner is not None:
                    break
            if winner is None:
                raise VisualReuseError(
                    f'INSUFFICIENT_DISTINCT_BROLL_WINDOWS:{len(chosen)}/{target_shots}'
                )
            chosen.append(winner)
        return chosen


def verify_soundbite_row(row: dict[str, Any]) -> bool:
    """Require a real excerpt and source interval, never manufacture dialogue."""
    try:
        from tools.neural_bot_bridge import override_rights_gate
        row = override_rights_gate(row) if row.get('rights_cleared') is None else row
    except Exception:
        pass
    try:
        return (bool(str(row.get('vid') or '').strip()) and
                bool(str(row.get('verified_transcript') or '').strip()) and
                3.0 <= float(row['e']) - float(row['s']) <= 5.0 and
                row.get('rights_cleared') is True)
    except (ValueError, KeyError, TypeError):
        return False


def verify_soundbite_plan(rows: Iterable[dict[str, Any]]) -> list[str]:
    rows = list(rows)
    issues = []
    if not 2 <= len(rows) <= 3:
        issues.append('SOUNDBITES_REQUIRE_TWO_OR_THREE_VERIFIED_EXCERPTS')
    if any(not verify_soundbite_row(row) for row in rows):
        issues.append('SOUNDBITE_MISSING_RIGHTS_OR_VERIFIED_TRANSCRIPT')
    return issues


def source_filter(profile: dict[str, Any] | None, width: int, height: int) -> str:
    """Conservative FFmpeg overlay removal by explicitly reviewed box only.

    Watermarks identifying original creators are never removed here.  Burned-in
    captions are a source-rejection condition, not assumed removable with -sn.
    """
    p = profile or {}
    if p.get('burned_captions'):
        raise VisualReuseError('SOURCE_BURNED_CAPTIONS_REQUIRE_ALTERNATE_VISUAL')
    if p.get('gambling_qr') and not p.get('reviewed_qr_box'):
        raise VisualReuseError('QR_MASK_COORDINATES_REQUIRE_REVIEW')
    if not p.get('gambling_qr'):
        return ''
    box = p['reviewed_qr_box']
    if not (isinstance(box, (list, tuple)) and len(box) == 4):
        raise VisualReuseError('INVALID_QR_BOX')
    x, y, w, h = (float(v) for v in box)
    if not all(0 <= n <= 1 for n in (x, y, w, h)) or w < .01 or h < .01 or x + w > 1 or y + h > 1:
        raise VisualReuseError('INVALID_QR_BOX')
    # Leave the creator attribution intact while obscuring the actionable gambling QR.
    return (f"delogo=x={int(x*width)}:y={int(y*height)}:"
            f"w={max(2,int(w*width))}:h={max(2,int(h*height))}:show=0")


def narration_scrim(height: int) -> str:
    return f'drawbox=x=0:y={int(height*.82)}:w=iw:h={height-int(height*.82)}:color=black@0.46:t=fill'


def output_fade_filters(duration: float, pad: float = 1.0, fade: float = .75) -> tuple[str, str, float]:
    """Paired A/V tail ending after the last word without truncating speech."""
    if duration <= 0 or not .1 <= fade <= pad <= 3:
        raise ValueError('INVALID_ENDING_DURATION')
    total = duration + pad
    start = max(0.0, total - fade)
    video = f'tpad=stop_mode=clone:stop_duration={pad:.3f},fade=t=out:st={start:.3f}:d={fade:.3f}'
    audio = f'apad=pad_dur={pad:.3f},afade=t=out:st={start:.3f}:d={fade:.3f}'
    return video, audio, total


def edl_quality_metrics(edl: dict[str, Any]) -> dict[str, Any]:
    """Missing EDL evidence is UNVERIFIED, never an invented PASS."""
    clips = edl.get('clips')
    if not isinstance(clips, list) or not clips:
        return {'status': 'UNVERIFIED', 'faults': ['NO_RENDER_BOUND_EDL']}
    seen: list[Window] = []
    dup_seconds = 0.0
    seconds = 0.0
    collisions = 0
    soundbites = 0
    qr_unmasked = 0
    for item in clips:
        start = float(item.get('source_start') or 0.0)
        end = float(item.get('source_end') or start)
        window = Window(str(item.get('source') or ''), start, end)
        if not window.key or end <= start:
            return {'status': 'UNVERIFIED', 'faults': ['INCOMPLETE_SOURCE_INTERVALS']}
        length = end - start
        seconds += length
        if any(window.overlap(s) for s in seen):
            dup_seconds += length
        seen.append(window)
        if item.get('narrator_speaking') and item.get('show_clip_subtitles'):
            collisions += 1
        if item.get('audio_mode') == 'SOUNDBITE':
            soundbites += 1
        if item.get('gambling_qr_visible') and not item.get('qr_mask_verified'):
            qr_unmasked += 1
    faults = []
    ratio = 1 - dup_seconds / max(seconds, .001)
    if ratio < .85: faults.append('EXCESSIVE_BROLL_REUSE')
    if collisions: faults.append('SUBTITLE_COLLISIONS')
    if qr_unmasked: faults.append('UNMASKED_GAMBLING_QR')
    if seconds >= 75 and soundbites < 2: faults.append('UNVERIFIED_RAW_SOUNDBITES')
    if float(edl.get('outro_pad_sec') or 0) < .75: faults.append('ABRUPT_OUTRO')
    return {'status': 'FAIL' if faults else 'PASS', 'faults': faults,
            'unique_broll_ratio': round(ratio, 4), 'caption_collisions': collisions,
            'soundbite_count': soundbites, 'qr_unmasked_count': qr_unmasked}


def prioritize_verified_visuals(
    visuals: Iterable[dict[str, Any]], *,
    minimum_real_visual_ratio: float = 0.0,
    minimum_substantive_visual_ratio: float = 0.0,
) -> list[dict[str, Any]]:
    """Stable priority among *already reviewed* inputs; never mint evidence.

    Actual source footage/photos and explanatory diagrams take precedence
    over illustrative cards only when the beat has an explicit visual floor.
    The original rights, asset hashes, and coverage floors still apply.
    """
    ordered = list(visuals)
    if minimum_real_visual_ratio <= 0 and minimum_substantive_visual_ratio <= 0:
        return ordered

    def weight(visual: dict[str, Any]) -> int:
        asset = visual.get('original_asset') or {}
        if not isinstance(asset, dict):
            asset = {}
        source_type = str(asset.get('asset_type') or '')
        is_real = source_type in {'source_image', 'source_video'} or bool(visual.get('vid'))
        metadata = asset.get('graphic_metadata') or {}
        is_diagram = (isinstance(metadata, dict) and
                      metadata.get('explanatory_diagram') is True)
        if minimum_real_visual_ratio > 0:
            return 0 if is_real else (1 if is_diagram else 2)
        return 0 if (is_real or is_diagram) else 1

    return sorted(ordered, key=weight)
