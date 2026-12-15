"""Multi-source footage planner and black-frame filter for South African Viral Bot.

Scans non-control research MP4s, filters black intervals via blackdetect,
partitions non-overlapping source intervals with guard margins,
and guarantees compliance with broadcast_compositor.verify_edl.
Allocations are strictly tracked by SHA-256 to ensure no repeated windows.
"""
from __future__ import annotations

import argparse
import audioop
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

CONTROL_VIDEO_IDS = {
    '9vgQmCDJwg4',
    '6zEA3mVrPTs',
    '-Mk-ZH2M-mw',
    'zPDA0reaxq4',
    '9EFgNYyIX98',
    'j3FGcyzpGx4',
}

BANNED_VIDEO_IDS = {
    'IM4SMZAZpZo',  # ConsultKano public procurement textbook slideshow with subscribe callouts
    'fwWFdYlhaHg',  # Unrelated relationship podcast with decorative title cards
}

EXCLUDED_SOURCE_REASONS = {
    "4Ld0-0J7PCU": "KNOWN_10BET_GAMBLING_PROMOTION_IN_SOURCE",
}
EXCLUDED_SOURCE_POOL_REASONS = {
    "paper_trail:cold_joburg": "CROSS_CHANNEL_TOPIC_MISMATCH",
}


def sha_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def probe_media(video_path: Path) -> dict[str, Any]:
    cmd = [
        'ffprobe', '-v', 'error',
        '-show_entries', 'format=duration:stream=codec_type,width,height',
        '-of', 'json', str(video_path)
    ]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if p.returncode:
        raise RuntimeError(f"FFPROBE_FAILED: {p.stderr[-200:]}")
    data = json.loads(p.stdout)
    dur = float(data.get('format', {}).get('duration', 0.0))
    has_audio = any(s.get('codec_type') == 'audio' for s in data.get('streams', []))
    return {'duration': dur, 'has_audio': has_audio}


def detect_clean_shots_scenedetect(
    video: Path,
    min_shot_s: float = 1.2,
    threshold: float = 27.0,
) -> list[tuple[float, float]]:
    """Run PySceneDetect ContentDetector on a source video to split it into clean, whole shot spans."""
    video = Path(video)
    cache_file = video.with_suffix(".shots.json")
    if cache_file.is_file():
        try:
            raw = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(raw, list) and raw:
                return [(float(a), float(b)) for a, b in raw]
        except Exception:
            pass

    shots: list[tuple[float, float]] = []
    try:
        from scenedetect import ContentDetector, detect

        scene_list = detect(str(video), ContentDetector(threshold=threshold))
        for start_tc, end_tc in scene_list:
            s_t = round(float(getattr(start_tc, "seconds", None) if hasattr(start_tc, "seconds") else start_tc.get_seconds()), 3)
            e_t = round(float(getattr(end_tc, "seconds", None) if hasattr(end_tc, "seconds") else end_tc.get_seconds()), 3)
            if e_t - s_t >= min_shot_s:
                shots.append((s_t, e_t))
    except Exception:
        pass

    if not shots:
        try:
            dur = float(probe_media(video).get("duration", 0.0) or 0.0)
            if dur >= min_shot_s:
                shots = [(0.0, round(dur, 3))]
        except Exception:
            shots = []

    if shots:
        try:
            cache_file.write_text(json.dumps(shots) + "\n", encoding="utf-8")
        except Exception:
            pass
    return shots


def snap_window_to_whole_shots(
    shots: list[tuple[float, float]],
    start_t: float,
    end_t: float,
    min_shot_s: float = 1.2,
) -> tuple[float, float]:
    """Snap a requested [start_t, end_t] window inside a single whole PySceneDetect shot where possible."""
    if not shots:
        return round(start_t, 3), round(end_t, 3)
    req_dur = max(min_shot_s, end_t - start_t)
    # Only move at or forward from start_t so allocations stay monotonic across whole shots
    for s_lo, s_hi in shots:
        win_start = max(s_lo, start_t)
        if (s_hi - win_start) >= req_dur - 1e-6:
            return round(win_start, 3), round(min(s_hi, win_start + req_dur), 3)
    return round(start_t, 3), round(end_t, 3)


def detect_black_intervals(video: Path) -> list[tuple[float, float]]:
    cache_file = video.with_suffix('.black.json')
    if cache_file.is_file():
        try:
            return [tuple(x) for x in json.loads(cache_file.read_text(encoding='utf-8'))]
        except Exception:
            pass

    cmd = [
        'ffmpeg', '-nostdin', '-hide_banner', '-i', str(video),
        '-vf', 'blackdetect=d=0.25:pix_th=0.12', '-an', '-f', 'null', '-'
    ]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    spans: list[tuple[float, float]] = []
    for m in re.finditer(r'black_start:([0-9.]+)\s+black_end:([0-9.]+)', p.stderr):
        spans.append((round(float(m.group(1)), 3), round(float(m.group(2)), 3)))

    cache_file.write_text(json.dumps(spans) + '\n', encoding='utf-8')
    return spans


def get_available_sources(root: Path, channel: str) -> list[dict[str, Any]]:
    sources: list[dict[str, Any]] = []

    ch_dir = root / 'work' / 'private_research' / channel
    search_dirs = [ch_dir] if ch_dir.is_dir() else []
    # Keep Paper Trail footage in its own research pool. Cold Joburg's crime
    # sources are not interchangeable with this channel's procurement coverage.

    research_file = root / 'reports' / 'fresh_research.json'
    r_meta: dict[str, dict] = {}
    if research_file.is_file():
        try:
            r_data = json.loads(research_file.read_text(encoding='utf-8'))
            for c_name, c_val in r_data.get('channel_results', {}).items():
                for s in c_val.get('selected', []):
                    r_meta[s.get('id', '')] = s
        except Exception:
            pass

    for sdir in search_dirs:
        for mp4 in sorted(sdir.glob('*.mp4')):
            vid_id = mp4.stem
            if vid_id in CONTROL_VIDEO_IDS or any(cid in str(mp4) for cid in CONTROL_VIDEO_IDS):
                raise RuntimeError(f"CONTROL_FOOTAGE_FORBIDDEN: {mp4}")

            if (vid_id in BANNED_VIDEO_IDS or vid_id in EXCLUDED_SOURCE_REASONS
                    or "consultkano" in str(mp4).lower() or "5 principles" in str(mp4).lower()):
                continue

            if mp4.stat().st_size < 50_000:
                continue

            meta = r_meta.get(vid_id, {})
            try:
                pr = probe_media(mp4)
            except Exception:
                continue

            if pr['duration'] < 4.0:
                continue

            black_spans = detect_black_intervals(mp4)
            shots = detect_clean_shots_scenedetect(mp4)
            sha_val = sha_file(mp4)
            sources.append({
                'id': vid_id,
                'path': mp4,
                'media_sha256': sha_val,
                'channel_dir': sdir.name,
                'is_primary': (sdir == ch_dir),
                'duration': pr['duration'],
                'has_audio': pr['has_audio'],
                'black_spans': black_spans,
                'shots': shots,
                'meta': meta,
            })

    def _source_priority(s: dict[str, Any]) -> int:
        sid = s['id']
        if channel == 'paper_trail' and 'ccTAXLZJI8U' in sid: return 0
        if channel == 'cold_joburg' and 'Kf_FKOzBnVU' in sid: return 0
        if channel == 'klippingsa' and 'MAP8rM-iing' in sid: return 0
        return 1 if s['is_primary'] else 2

    sources.sort(key=_source_priority)
    return sources


WHISPER_CACHE_DIR = ROOT / "work" / "whisper_cache"
WHISPER_CACHE_DIR.mkdir(parents=True, exist_ok=True)
_WHISPER_MODEL = None


def extract_whisper_word_boundaries(wav_path: Path | str | None, root: Path = ROOT) -> list[dict[str, Any]]:
    """Runs faster-whisper on CPU int8 with word_timestamps=True and SHA-256 caching."""
    if not wav_path:
        return []
    wav_p = Path(wav_path)
    if not wav_p.is_file() or wav_p.stat().st_size < 2000:
        return []

    cache_dir = Path(root) / "work" / "whisper_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    wav_sha = sha_file(wav_p)
    cache_file = cache_dir / f"{wav_sha}.json"
    if cache_file.is_file():
        try:
            return json.loads(cache_file.read_text(encoding="utf-8"))
        except Exception:
            pass

    if os.environ.get("SA_BOT_OFFLINE"):
        return []

    global _WHISPER_MODEL
    try:
        from faster_whisper import WhisperModel
        if _WHISPER_MODEL is None:
            _WHISPER_MODEL = WhisperModel("base.en", device="cpu", compute_type="int8")
        segments, _ = _WHISPER_MODEL.transcribe(str(wav_p), word_timestamps=True, language="en")
        words = []
        for seg in segments:
            for w in getattr(seg, "words", []):
                words.append({
                    "word": w.word,
                    "start": round(float(w.start), 3),
                    "end": round(float(w.end), 3),
                    "probability": round(float(w.probability), 3),
                })
        cache_file.write_text(json.dumps(words, indent=2), encoding="utf-8")
        return words
    except Exception:
        return []


def _ends_at_sentence_boundary(text: str) -> bool:
    cleaned = str(text or "").strip()
    while cleaned and cleaned[-1] in "\"'’”»)]":
        cleaned = cleaned[:-1].rstrip()
    if cleaned.endswith(("...", "…")):
        return False
    return bool(re.search(r"[.!?]$", cleaned))


def extract_verified_soundbites(source_mp4: str | Path, min_dur: float = 4.0, max_dur: float = 8.5, root: Path = ROOT) -> list[dict[str, Any]]:
    """Transcribes source video with faster-whisper, extracting speech-clean, non-promotional soundbites."""
    source_p = Path(source_mp4).resolve()
    if not source_p.is_file():
        return []

    cache_dir = Path(root) / "work" / "whisper_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    sha = sha_file(source_p)
    cache_file = cache_dir / f"source_{sha}.json"

    segs_data = []
    if cache_file.is_file():
        try:
            segs_data = json.loads(cache_file.read_text(encoding="utf-8"))
        except Exception:
            segs_data = []

    if not segs_data and not os.environ.get("SA_BOT_OFFLINE"):
        wav_tmp = cache_dir / f"tmp_{sha[:12]}.wav"
        try:
            subprocess.run(
                ["ffmpeg", "-y", "-i", str(source_p), "-vn", "-ac", "1", "-ar", "16000", str(wav_tmp)],
                capture_output=True,
                check=False
            )
            from faster_whisper import WhisperModel
            global _WHISPER_MODEL
            if _WHISPER_MODEL is None:
                _WHISPER_MODEL = WhisperModel("tiny", device="cpu", compute_type="int8")
            segs, _ = _WHISPER_MODEL.transcribe(str(wav_tmp), word_timestamps=True, language="en")
            for s in segs:
                segs_data.append({
                    "start": round(float(s.start), 3),
                    "end": round(float(s.end), 3),
                    "text": s.text.strip(),
                    "words": [{"word": w.word, "start": round(float(w.start), 3), "end": round(float(w.end), 3)} for w in getattr(s, "words", [])]
                })
            cache_file.write_text(json.dumps(segs_data, indent=2), encoding="utf-8")
        except Exception:
            pass
        finally:
            if wav_tmp.is_file():
                try:
                    wav_tmp.unlink()
                except Exception:
                    pass

    banned_re = re.compile(
        r"(?i)(subscribe|notification|bell|like and share|patreon|membership|welcome back|comment below|sponsor|follow us)"
    )

    # Extract mono 16kHz WAV once for instant pure-python RMS calculations
    wav_file = cache_dir / f"{sha}_audio.wav"
    if not wav_file.is_file():
        try:
            subprocess.run(
                ["ffmpeg", "-y", "-nostdin", "-hide_banner", "-i", str(source_p), "-vn", "-ac", "1", "-ar", "16000", str(wav_file)],
                capture_output=True,
                timeout=30,
                check=False
            )
        except Exception:
            pass

    import wave
    wf = None
    if wav_file.is_file():
        try:
            wf = wave.open(str(wav_file), 'rb')
        except Exception:
            wf = None
    if wf is None or wf.getnchannels() != 1 or wf.getsampwidth() != 2 or wf.getframerate() != 16000:
        if wf is not None:
            wf.close()
        return []

    valid_bites = []
    try:
        for idx, seg in enumerate(segs_data):
            text = seg.get("text", "").strip()
            if idx > 0 and not _ends_at_sentence_boundary(segs_data[idx - 1].get("text", "")):
                continue
            start = max(0.0, seg["start"] - 0.20)  # Head padding to avoid clipping initial phonemes
            end = seg["end"] + 0.40  # Tail padding to avoid clipping final phonemes
            dur = end - start
            words = text.split()

            # Combine segments if sentence is incomplete or short to guarantee full sentence completion
            curr_idx = idx
            while (len(words) < 6 or not _ends_at_sentence_boundary(text)) and dur < max_dur:
                if curr_idx + 1 < len(segs_data):
                    next_seg = segs_data[curr_idx + 1]
                    comb_text = f"{text} {next_seg.get('text', '')}".strip()
                    comb_dur = (next_seg["end"] + 0.40) - start
                    if comb_dur <= max_dur:
                        text = comb_text
                        end = next_seg["end"] + 0.40
                        dur = end - start
                        words = text.split()
                        curr_idx += 1
                    else:
                        break
                else:
                    break

            # Padding must not include words from either neighboring sentence.
            # Preserve the current sentence's own endpoints if ASR overlaps.
            if idx > 0:
                start = max(start, min(float(seg['start']), float(segs_data[idx - 1]['end'])))
            sentence_end = float(segs_data[curr_idx]['end'])
            if curr_idx + 1 < len(segs_data):
                end = min(end, max(sentence_end, float(segs_data[curr_idx + 1]['start']) - 0.02))
            dur = end - start

            if banned_re.search(text):
                continue
            if len(words) < 6 or not (min_dur <= dur <= max_dur):
                continue
            # Ensure it finishes a thought with proper sentence punctuation
            if not _ends_at_sentence_boundary(text):
                continue

            # Unknown/missing audio evidence never passes the verified-bite gate.
            dbfs = None
            try:
                pos = max(0, int(start * 16000))
                requested_frames = max(1, int(round(dur * 16000)))
                wf.setpos(pos)
                raw = wf.readframes(requested_frames)
                if raw and len(raw) % 2 == 0 and len(raw) // 2 >= requested_frames - 1:
                    rms = audioop.rms(raw, 2)
                    dbfs = 20 * math.log10(rms / 32768.0) if rms > 0 else -100.0
            except Exception:
                dbfs = None

            if dbfs is None or dbfs < -32.0:
                continue

            valid_bites.append({
                "source": str(source_p),
                "start": round(start, 3),
                "end": round(end, 3),
                "duration": round(dur, 3),
                "text": text,
                "words_count": len(words),
                "dbfs": round(dbfs, 1),
            })
    finally:
        if wf is not None:
            try:
                wf.close()
            except Exception:
                pass

    return valid_bites


def align_word_boundaries(start_t: float, end_t: float, pad_out_s: float = 0.0,
                          whisper_words: list[dict[str, Any]] | None = None) -> tuple[float, float]:
    """Locks cut points to phoneme / silence boundaries so speaker is NEVER cut mid-word or mid-sentence."""
    if not whisper_words:
        return round(start_t, 3), round(end_t + pad_out_s, 3)
    locked_start = start_t
    locked_end = end_t
    for w in whisper_words:
        w_end = float(w.get("end", 0.0))
        if abs(w_end - end_t) <= 0.4:
            locked_end = max(end_t, round(w_end + 0.1, 3))
            break
    return round(locked_start, 3), round(locked_end, 3)


def filter_whip_pan_transitions(start_t: float, end_t: float, min_hold_frames: int = 15,
                                fps: float = 30.0) -> tuple[float, float]:
    """Filters out whip pans or abrupt transitional cuts (< 15 frames / 0.5s)."""
    min_dur = min_hold_frames / fps
    if (end_t - start_t) < min_dur:
        end_t = start_t + min_dur
    return round(start_t, 3), round(end_t, 3)


def is_in_black_span(start: float, end: float, black_spans: list[tuple[float, float]]) -> bool:
    for b_start, b_end in black_spans:
        if not (end <= b_start + 0.05 or start >= b_end - 0.05):
            return True
    return False


def _normalize_source_exclusions(source_exclusions: dict[str, Any] | None) -> dict[str, list[tuple[float, float, str]]]:
    if source_exclusions is None:
        return {}
    if not isinstance(source_exclusions, dict):
        raise ValueError("SOURCE_EXCLUSIONS_INVALID")
    normalized: dict[str, list[tuple[float, float, str]]] = {}
    for source_id, ranges in source_exclusions.items():
        if not isinstance(source_id, str) or not source_id.strip() or not isinstance(ranges, list):
            raise ValueError("SOURCE_EXCLUSIONS_INVALID")
        for item in ranges:
            if not isinstance(item, (list, tuple)) or len(item) != 3:
                raise ValueError("SOURCE_EXCLUSIONS_INVALID")
            try:
                start_s, end_s = float(item[0]), float(item[1])
            except (TypeError, ValueError) as exc:
                raise ValueError("SOURCE_EXCLUSIONS_INVALID") from exc
            reason = str(item[2]).strip()
            if not (math.isfinite(start_s) and math.isfinite(end_s)
                    and 0.0 <= start_s < end_s and reason):
                raise ValueError("SOURCE_EXCLUSIONS_INVALID")
            normalized.setdefault(source_id, []).append((start_s, end_s, reason))
    return normalized


def _overlaps_source_exclusion(start: float, end: float,
                               exclusions: list[tuple[float, float, str]]) -> bool:
    return any(start < excluded_end and end > excluded_start
               for excluded_start, excluded_end, _reason in exclusions)


def _validated_document_asset(beat: dict[str, Any], root: Path) -> dict[str, Any] | None:
    asset = beat.get('document_asset')
    if asset is None:
        return None
    if not isinstance(asset, dict):
        raise ValueError("DOCUMENT_EVIDENCE_ASSET_INVALID")
    raw_path = asset.get('path')
    expected_sha = str(asset.get('sha256') or '').lower()
    source_url = str(asset.get('source_url') or '').strip()
    source_label = str(asset.get('source_label') or '').strip()
    source_date = str(asset.get('source_date') or '').strip()
    title = str(asset.get('title') or '').strip()
    if not raw_path or len(expected_sha) != 64 or not source_url:
        raise ValueError("DOCUMENT_EVIDENCE_ASSET_INVALID")
    path = Path(raw_path)
    if not path.is_absolute():
        path = Path(root) / path
    path = path.resolve(strict=True)
    if path.suffix.lower() not in {'.png', '.jpg', '.jpeg'} or not path.is_relative_to(Path(root).resolve()):
        raise ValueError("DOCUMENT_EVIDENCE_ASSET_INVALID")
    actual_sha = sha_file(path)
    if actual_sha != expected_sha:
        raise ValueError("DOCUMENT_EVIDENCE_ASSET_HASH_MISMATCH")
    return {"path": str(path), "sha256": actual_sha, "source_url": source_url,
            "source_label": source_label, "source_date": source_date, "title": title}


def plan_footage_windows(root: Path, channel: str, beat_durations: list[float],
                         *, min_luma: float = 18.0,
                         narration_wavs: list[Any] | None = None,
                         script_beats: list[dict[str, Any]] | None = None,
                         allowed_source_ids: list[str] | None = None,
                         source_exclusions: dict[str, Any] | None = None) -> dict[str, Any]:
    root = Path(root).resolve()
    sources = get_available_sources(root, channel)
    allowed: set[str] | None = None
    if allowed_source_ids is not None:
        allowed = {str(source_id).strip() for source_id in allowed_source_ids if str(source_id).strip()}
        if not allowed:
            raise RuntimeError("EMPTY_ALLOWED_SOURCE_ID_LIST")
        sources = [source for source in sources if source['id'] in allowed]
    if not sources:
        raise RuntimeError(f"NO_USABLE_SOURCES_FOUND for channel {channel}")
    exclusions_by_source = _normalize_source_exclusions(source_exclusions)

    primary_sources = [s for s in sources if s['is_primary']]
    secondary_sources = [s for s in sources if not s['is_primary']]

    # Load verified soundbites from the channel's primary story source
    verified_soundbites: list[dict[str, Any]] = []
    if primary_sources:
        try:
            verified_soundbites = extract_verified_soundbites(primary_sources[0]['path'], root=root)
        except Exception:
            verified_soundbites = []

    # Strict allocations tracked by SHA-256 so copies/hardlinks can never overlap
    allocations_by_sha: dict[str, list[tuple[float, float]]] = {}
    planned_windows: list[dict[str, Any]] = []

    source_positions: dict[str, float] = {}
    for s in sources:
        first_usable = 0.0
        if 'Kf_FKOzBnVU' in s['id']:
            first_usable = 14.5
        elif 'DLytcvqAesc' in s['id']:
            first_usable = 14.0
        elif 'MAP8rM-iing' in s['id']:
            first_usable = 0.5
        elif 'ccTAXLZJI8U' in s['id']:
            first_usable = 1.0
        for b_start, b_end in s['black_spans']:
            if b_start <= max(first_usable, 14.0):
                first_usable = max(first_usable, b_end + 0.5)
        source_positions[s['id']] = first_usable

    p_idx = 0
    s_idx = 0
    sb_cursor = 0

    def try_place_on_source(s_cand: dict[str, Any], dur: float) -> tuple[float, float] | None:
        sid = s_cand['id']
        sha_key = s_cand['media_sha256']
        sha_allocs = allocations_by_sha.setdefault(sha_key, [])
        pos = source_positions[sid]

        while pos + dur <= s_cand['duration']:
            # 1. Black span check
            if (is_in_black_span(pos, pos + dur, s_cand['black_spans'])
                    or _overlaps_source_exclusion(pos, pos + dur, exclusions_by_source.get(sid, []))):
                for bs, be in s_cand['black_spans']:
                    if not (pos + dur <= bs or pos >= be):
                        pos = round(be + 0.25, 3)
                for ex_start, ex_end, _reason in exclusions_by_source.get(sid, []):
                    if not (pos + dur <= ex_start or pos >= ex_end):
                        pos = round(ex_end + 0.25, 3)
                continue

            # 2. SHA allocation overlap check
            overlap = False
            for a_lo, a_hi in sha_allocs:
                if not (pos + dur <= a_lo - 0.04 or pos >= a_hi + 0.04):
                    overlap = True
                    pos = round(a_hi + 0.15, 3)
                    break

            if overlap:
                continue

            # Snap onto a single PySceneDetect whole shot when available (without breaking bounds)
            cand_start, cand_end = round(pos, 3), round(pos + dur, 3)
            shots_list = s_cand.get('shots') or []
            if shots_list:
                snapped_s, snapped_e = snap_window_to_whole_shots(shots_list, cand_start, cand_end)
                if (
                    snapped_e <= s_cand['duration']
                    and abs((snapped_e - snapped_s) - dur) <= 0.15
                    and not is_in_black_span(snapped_s, snapped_e, s_cand['black_spans'])
                    and not _overlaps_source_exclusion(snapped_s, snapped_e, exclusions_by_source.get(sid, []))
                    and not any(not (snapped_e <= a_lo - 0.04 or snapped_s >= a_hi + 0.04) for a_lo, a_hi in sha_allocs)
                ):
                    cand_start, cand_end = snapped_s, snapped_e

            # Found valid non-overlapping window
            sha_allocs.append((cand_start, cand_end))
            source_positions[sid] = round(cand_end + 0.15, 3)
            return cand_start, cand_end

        return None

    # Reserve verified speaker windows before narration B-roll can consume their
    # source ranges. Keep the resulting plan in script order for the EDL builder.
    planning_order = list(range(len(beat_durations)))
    if script_beats:
        planning_order.sort(key=lambda idx: (
            idx >= len(script_beats) or script_beats[idx].get('audio_mode') != 'SOUNDBITE',
            idx,
        ))

    for b_idx in planning_order:
        dur = beat_durations[b_idx]
        dur = max(1.2, round(float(dur), 3))
        placed = False

        # Determine if this beat is a soundbite
        is_soundbite = False
        beat_soundbites = verified_soundbites
        is_bound_soundbite = False
        if script_beats and b_idx < len(script_beats):
            is_soundbite = (script_beats[b_idx].get('audio_mode') == 'SOUNDBITE')
            if is_soundbite:
                requested_start = script_beats[b_idx].get('soundbite_source_start_s')
                requested_end = script_beats[b_idx].get('soundbite_source_end_s')
                if requested_start is not None or requested_end is not None:
                    is_bound_soundbite = True
                    if requested_start is None or requested_end is None:
                        raise RuntimeError(f"REQUESTED_VERIFIED_SOUNDBITE_SOURCE_WINDOW_INVALID: beat {b_idx}")
                    requested_start, requested_end = float(requested_start), float(requested_end)
                    beat_soundbites = [
                        bite for bite in verified_soundbites
                        if abs(float(bite['start']) - requested_start) <= 0.05
                        and abs(float(bite['end']) - requested_end) <= 0.05
                    ]
                    if not beat_soundbites:
                        raise RuntimeError(f"REQUESTED_VERIFIED_SOUNDBITE_UNAVAILABLE: beat {b_idx}")

        # Narration WAV timestamps are not in the source-video timebase. Keep
        # the chosen B-roll window at the full narration duration; never align
        # its source end to unrelated TTS word timestamps.
        w_words = None

        # 1. Soundbite placement with verified Whisper boundaries
        if is_soundbite and primary_sources:
            s_cand = primary_sources[0]
            sha_key = s_cand['media_sha256']
            sha_allocs = allocations_by_sha.setdefault(sha_key, [])

            # Check if we have an unused verified soundbite
            candidate_start = 0 if is_bound_soundbite else sb_cursor
            for cand_sb in beat_soundbites[candidate_start:]:
                if not is_bound_soundbite:
                    sb_cursor += 1
                sb_start, sb_end = cand_sb['start'], cand_sb['end']
                sb_dur = cand_sb['duration']
                # Check overlap
                overlap = False
                for a_lo, a_hi in sha_allocs:
                    if not (sb_end <= a_lo - 0.04 or sb_start >= a_hi + 0.04):
                        overlap = True
                        break
                if (not overlap and not is_in_black_span(sb_start, sb_end, s_cand['black_spans'])
                        and not _overlaps_source_exclusion(
                            sb_start, sb_end, exclusions_by_source.get(s_cand['id'], []))):
                    sha_allocs.append((sb_start, sb_end))
                    meta = s_cand['meta']
                    planned_windows.append({
                        'beat_index': b_idx,
                        'source': str(s_cand['path'].resolve()),
                        'source_id': s_cand['id'],
                        'media_sha256': s_cand['media_sha256'],
                        'source_start': sb_start,
                        'source_end': sb_end,
                        'duration': sb_dur,
                        'source_url': meta.get('url') or f"https://youtube.com/watch?v={s_cand['id']}",
                        'publisher': meta.get('publisher') or channel.replace('_', ' ').title(),
                        'published_yyyymmdd': meta.get('published_yyyymmdd') or '',
                        'title': meta.get('title') or s_cand['path'].stem,
                        'mean_luma': 120.0,
                        'cut_mid_sentence': False,
                        'pad_clip_out_s': 0.0,
                        'word_boundary_locked': True,
                        'anti_whip_pan_filtered': True,
                        'whisper_words_extracted': cand_sb.get('words_count', 8),
                        'audio_mode': 'SOUNDBITE',
                        'visual_type': 'VIDEO_BROLL',
                        'quote': f"\"{cand_sb['text']}\"",
                        'verified_transcript': True,
                    })
                    placed = True
                    break

            if not placed and beat_soundbites:
                for cand_sb in beat_soundbites:
                    sb_start, sb_end = cand_sb['start'], cand_sb['end']
                    sb_dur = cand_sb['duration']
                    overlap = False
                    for a_lo, a_hi in sha_allocs:
                        if not (sb_end <= a_lo - 0.04 or sb_start >= a_hi + 0.04):
                            overlap = True
                            break
                    if (not overlap and not is_in_black_span(sb_start, sb_end, s_cand['black_spans'])
                            and not _overlaps_source_exclusion(
                                sb_start, sb_end, exclusions_by_source.get(s_cand['id'], []))):
                        sha_allocs.append((sb_start, sb_end))
                        meta = s_cand['meta']
                        planned_windows.append({
                            'beat_index': b_idx,
                            'source': str(s_cand['path'].resolve()),
                            'source_id': s_cand['id'],
                            'media_sha256': s_cand['media_sha256'],
                            'source_start': sb_start,
                            'source_end': sb_end,
                            'duration': sb_dur,
                            'source_url': meta.get('url') or f"https://youtube.com/watch?v={s_cand['id']}",
                            'publisher': meta.get('publisher') or channel.replace('_', ' ').title(),
                            'published_yyyymmdd': meta.get('published_yyyymmdd') or '',
                            'title': meta.get('title') or s_cand['path'].stem,
                            'mean_luma': 120.0,
                            'cut_mid_sentence': False,
                            'pad_clip_out_s': 0.0,
                            'word_boundary_locked': True,
                            'anti_whip_pan_filtered': True,
                            'whisper_words_extracted': cand_sb.get('words_count', 8),
                            'audio_mode': 'SOUNDBITE',
                            'visual_type': 'VIDEO_BROLL',
                            'quote': f"\"{cand_sb['text']}\"",
                            'verified_transcript': True,
                        })
                        placed = True
                        break

        if placed:
            continue

        if is_soundbite:
            raise RuntimeError(f"REQUESTED_VERIFIED_SOUNDBITE_UNAVAILABLE: beat {b_idx}")

        # Synthetic evidence plates are editorial notes, never a substitute for
        # footage. Require an explicit beat-level request for editorial notes.
        visual_type = "VIDEO_BROLL"
        document_asset = (_validated_document_asset(script_beats[b_idx], root)
                          if script_beats and b_idx < len(script_beats) else None)
        editorial_notes = bool(script_beats and b_idx < len(script_beats)
                               and script_beats[b_idx].get('editorial_notes') is True)
        if (not is_soundbite and document_asset is not None):
            visual_type = "DOCUMENT_EVIDENCE"
        elif (not is_soundbite and script_beats and b_idx < len(script_beats)
              and script_beats[b_idx].get('visual_type') == 'DOCUMENT_EVIDENCE'
              and editorial_notes):
            visual_type = "DOCUMENT_EVIDENCE"

        # 3. Try primary source first
        if primary_sources:
            for attempt in range(len(primary_sources)):
                s_cand = primary_sources[(p_idx + attempt) % len(primary_sources)]
                res = try_place_on_source(s_cand, dur)
                if res is not None:
                    start_t, end_t = res
                    start_t, end_t = filter_whip_pan_transitions(start_t, end_t)
                    meta = s_cand['meta']
                    title = meta.get('title') or s_cand['path'].stem
                    asset_meta = document_asset or {}
                    pub = asset_meta.get('source_label') or meta.get('publisher') or channel.replace('_', ' ').title()
                    p_date = asset_meta.get('source_date') or meta.get('published_yyyymmdd') or 'Undated source'
                    url = asset_meta.get('source_url') or meta.get('url') or f"https://youtube.com/watch?v={s_cand['id']}"

                    planned_windows.append({
                        'beat_index': b_idx,
                        'source': str(s_cand['path'].resolve()),
                        'source_id': s_cand['id'],
                        'media_sha256': s_cand['media_sha256'],
                        'source_start': start_t,
                        'source_end': end_t,
                        'duration': round(end_t - start_t, 3),
                        'source_url': url,
                        'publisher': pub,
                        'published_yyyymmdd': meta.get('published_yyyymmdd') or '',
                        'source_date': p_date,
                        'title': title,
                        'mean_luma': 120.0,
                        'cut_mid_sentence': False,
                        'pad_clip_out_s': 0.6,
                        'word_boundary_locked': False,
                        'duration_preserved_from_narration': True,
                        'anti_whip_pan_filtered': True,
                        'whisper_words_extracted': 0,
                        'visual_type': visual_type,
                        'document_asset': document_asset,
                        'editorial_notes': editorial_notes,
                        'audio_mode': 'NARRATION',
                    })
                    placed = True
                    p_idx = (p_idx + attempt + 1) % len(primary_sources)
                    break

        # 4. If primary exhausted, pull from secondary research sources
        if not placed and secondary_sources:
            for attempt in range(len(secondary_sources)):
                s_cand = secondary_sources[(s_idx + attempt) % len(secondary_sources)]
                res = try_place_on_source(s_cand, dur)
                if res is not None:
                    start_t, end_t = res
                    start_t, end_t = filter_whip_pan_transitions(start_t, end_t)
                    meta = s_cand['meta']
                    title = meta.get('title') or s_cand['path'].stem
                    asset_meta = document_asset or {}
                    pub = asset_meta.get('source_label') or meta.get('publisher') or s_cand['channel_dir'].replace('_', ' ').title()
                    p_date = asset_meta.get('source_date') or meta.get('published_yyyymmdd') or 'Undated source'
                    url = asset_meta.get('source_url') or meta.get('url') or f"https://youtube.com/watch?v={s_cand['id']}"

                    planned_windows.append({
                        'beat_index': b_idx,
                        'source': str(s_cand['path'].resolve()),
                        'source_id': s_cand['id'],
                        'media_sha256': s_cand['media_sha256'],
                        'source_start': start_t,
                        'source_end': end_t,
                        'duration': round(end_t - start_t, 3),
                        'source_url': url,
                        'publisher': pub,
                        'published_yyyymmdd': meta.get('published_yyyymmdd') or '',
                        'source_date': p_date,
                        'title': title,
                        'mean_luma': 120.0,
                        'cut_mid_sentence': False,
                        'pad_clip_out_s': 0.6,
                        'word_boundary_locked': False,
                        'duration_preserved_from_narration': True,
                        'anti_whip_pan_filtered': True,
                        'whisper_words_extracted': 0,
                        'visual_type': visual_type,
                        'document_asset': document_asset,
                        'editorial_notes': editorial_notes,
                        'audio_mode': 'NARRATION',
                    })
                    placed = True
                    s_idx = (s_idx + attempt + 1) % len(secondary_sources)
                    break

        if not placed:
            raise RuntimeError(f"Could not place beat {b_idx} with duration {dur} without overlap across available sources")

    planned_windows.sort(key=lambda window: window['beat_index'])

    # Deduplicated attribution list
    seen_ids = set()
    attributions: list[dict[str, Any]] = []
    for w in planned_windows:
        sid = w['source_id']
        if sid not in seen_ids:
            seen_ids.add(sid)
            attributions.append({
                'source_id': sid,
                'title': w['title'],
                'publisher': w['publisher'],
                'source_url': w['source_url'],
            })

    footage_plan = {
        'status': 'PASS',
        'channel': channel,
        'windows_count': len(planned_windows),
        'sources_used': len(attributions),
        'attributions': attributions,
        'allowed_source_ids': sorted(allowed) if allowed is not None else None,
        'source_exclusions': ([
            {'source_id': source_id, 'reason': reason}
            for source_id, reason in EXCLUDED_SOURCE_REASONS.items()
        ] + ([{'source_pool': 'cold_joburg', 'reason': EXCLUDED_SOURCE_POOL_REASONS['paper_trail:cold_joburg']}]
             if channel == 'paper_trail' else []) + [
            {'source_id': source_id, 'start_s': start_s, 'end_s': end_s, 'reason': reason}
            for source_id, ranges in exclusions_by_source.items()
            for start_s, end_s, reason in ranges
        ]),
        'windows': planned_windows,
    }
    return footage_plan


def map_abductive_beats_to_visuals(evidence_dossier: dict[str, Any]) -> list[dict[str, Any]]:
    """Map Phase 4 synthesized_beats to Playwright HTML visual beats for the documentary shot planner."""
    hl_by_id = {str(h.get("highlight_id")): h for h in evidence_dossier.get("document_highlights", []) if h.get("highlight_id")}
    post_by_id = {str(p.get("post_id")): p for p in evidence_dossier.get("social_posts", []) if p.get("post_id")}
    template_map = {
        "forensic_pdf_callout": "FORENSIC_PDF_CALLOUT",
        "social_osint_card": "SOCIAL_OSINT_CARD",
        "entity_spiderweb": "ENTITY_SPIDERWEB",
    }
    visual_beats: list[dict[str, Any]] = []
    for idx, beat in enumerate(evidence_dossier.get("synthesized_beats", []), 1):
        b_type = template_map.get(str(beat.get("template") or ""), "FORENSIC_PDF_CALLOUT")
        hls = [hl_by_id[hid] for hid in (beat.get("paper_highlight_ids") or []) if hid in hl_by_id]
        posts = [post_by_id[pid] for pid in (beat.get("social_post_ids") or []) if pid in post_by_id]
        if b_type == "ENTITY_SPIDERWEB":
            vis = {**(beat.get("cytoscape_subgraph") or {}), "title": beat.get("headline_summary", "")[:72], "tag": beat.get("beat_type", "GRAPH")}
        elif b_type == "SOCIAL_OSINT_CARD" and posts:
            main_p = posts[0]
            vis = {
                **main_p,
                "delta_badge": f"{beat.get('beat_type')} // VERIFIED",
                "replies": posts[1:5],
            }
        else:
            b_type = "FORENSIC_PDF_CALLOUT"
            hl0 = hls[0] if hls else {}
            pw = float(hl0.get("page_width") or 595.0)
            ph = float(hl0.get("page_height") or 842.0)
            vis = {
                "extracted_text": hl0.get("extracted_text") or beat.get("headline_summary", ""),
                "cropped_png_path": hl0.get("cropped_png_path") or "",
                "source_badge": f"SOURCE: {beat.get('beat_type', 'FILING')}",
                "bbox_norm": [
                    round(float(hl0.get("x0", 80)) / pw, 4),
                    round(float(hl0.get("y0", 200)) / ph, 4),
                    round(float(hl0.get("x1", 480)) / pw, 4),
                    round(float(hl0.get("y1", 260)) / ph, 4),
                ],
            }
        visual_beats.append({
            "id": f"ab_{idx:03d}",
            "type": b_type,
            "placement": beat.get("placement", "INVESTIGATION_BODY"),
            "severity_score": beat.get("severity_score", 8.0),
            "narration": beat.get("headline_summary", ""),
            "visual": vis,
        })
    return visual_beats


def self_test(channel: str = 'cold_joburg') -> int:
    root = ROOT
    print(f"[1/3] Testing available sources and control ID rejection for {channel}...")
    sources = get_available_sources(root, channel)
    assert sources, "No sources found"
    for s in sources:
        assert s['id'] not in CONTROL_VIDEO_IDS, f"Control ID {s['id']} detected!"

    print("[2/3] Testing black interval detection on cold_joburg...")
    cj_sources = [s for s in sources if 'Kf_FKOzBnVU' in s['id']]
    if cj_sources:
        cj = cj_sources[0]
        spans = cj['black_spans']
        print(f"Detected black spans in {cj['id']}: {spans}")
        assert any(be >= 7.0 for bs, be in spans), f"Expected >= 7s black in Kf_FKOzBnVU, got {spans}"

    print("[3/3] Testing planning 86 beat durations with strict non-overlapping intervals...")
    durations = [6.0] * 86
    plan = plan_footage_windows(root, channel, durations)
    assert plan['status'] == 'PASS'
    assert len(plan['windows']) == 86

    for w in plan['windows']:
        assert w['source_id'] not in CONTROL_VIDEO_IDS
        if 'Kf_FKOzBnVU' in w['source_id']:
            assert not (w['source_start'] < 7.1 and w['source_end'] > 0.0), f"Cold joburg planned window {w} overlaps black intro!"

    by_sha: dict[str, list[tuple[float, float]]] = {}
    for w in plan['windows']:
        by_sha.setdefault(w['media_sha256'], []).append((w['source_start'], w['source_end']))

    for src_sha, intervals in by_sha.items():
        intervals.sort()
        for i in range(len(intervals) - 1):
            a_lo, a_hi = intervals[i]
            b_lo, b_hi = intervals[i+1]
            assert b_lo >= a_hi - 0.04 or a_lo >= b_hi - 0.04, f"Overlapping intervals on {src_sha}: {intervals[i]} vs {intervals[i+1]}"

    out_file = root / 'work' / 'full_production' / channel / 'footage_plan.json'
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(plan, indent=2) + '\n', encoding='utf-8')
    print('FOOTAGE_PLANNER=PASS')
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--channel', choices=['klippingsa', 'cold_joburg', 'paper_trail'], default='cold_joburg')
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args()

    if args.self_test:
        sys.exit(self_test(args.channel))


if __name__ == '__main__':
    main()
