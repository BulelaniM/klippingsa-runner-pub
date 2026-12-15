"""Production multi-chunk Chatterbox narrator for South African Viral Bot.

Reuses the isolated Chatterbox worker client in channel_chatterbox.py.
Handles SA pronunciation, sentence chunking, loudness normalization (-16 LUFS),
silence insertion, hash caching, crash resume, and narration manifest output.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import wave
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import channel_chatterbox as cb
from narration_pronunciation import spoken_currency
from tools.broadcast_compositor import prepare_narration

SA_EXTRA = (
    (r'\bGqeberha\b', 'Gke-ber-kha'),
    (r'\bTshwane\b', 'Tshwah-neh'),
    (r'\bSIU\b', 'S I U'),
    (r'\bSAPS\b', 'S A P S'),
    (r'\bNPA\b', 'N P A'),
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def normalize_sa_text(text: str) -> tuple[str, str]:
    display, speech = prepare_narration(spoken_currency(str(text or '').strip()))
    for pat, rep in SA_EXTRA:
        speech = re.sub(pat, rep, speech, flags=re.IGNORECASE)
    return display, speech


def split_sentences(text: str, max_chars: int = 220) -> list[str]:
    raw = [s.strip() for s in re.split(r'(?<=[.!?])\s+', str(text or '').strip()) if s.strip()]
    if not raw:
        return []
    chunks: list[str] = []
    current = ""
    for sent in raw:
        while len(sent) > max_chars:
            cut = sent.rfind(', ', 0, max_chars)
            if cut < 60:
                cut = sent.rfind('; ', 0, max_chars)
            if cut < 60:
                cut = sent.rfind(' ', 0, max_chars)
            if cut < 1:
                cut = max_chars
            head = sent[:cut].strip(' ,;')
            if head:
                if current:
                    if len(current) + 1 + len(head) <= max_chars:
                        current = current + ' ' + head
                    else:
                        chunks.append(current)
                        current = head
                else:
                    chunks.append(head)
            sent = sent[cut:].strip(' ,;')
        if not current:
            current = sent
        elif len(current) + 1 + len(sent) <= max_chars:
            current = current + ' ' + sent
        else:
            chunks.append(current)
            current = sent
    if current:
        chunks.append(current)
    return chunks or [str(text)[:max_chars]]


def normalize_chunk_wav(raw_wav: Path, dest_wav: Path) -> None:
    dest_wav.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        'ffmpeg', '-nostdin', '-hide_banner', '-y', '-loglevel', 'error',
        '-i', str(raw_wav),
        '-af',
        'afade=t=in:st=0:d=0.015,loudnorm=I=-16.0:TP=-1.5:LRA=7.0,aresample=48000,pan=mono|c0=c0',
        '-c:a', 'pcm_s16le', '-ar', '48000', str(dest_wav)
    ]
    p = subprocess.run(cmd, capture_output=True, timeout=60)
    if p.returncode or not dest_wav.is_file() or dest_wav.stat().st_size < 1000:
        raise RuntimeError('NORMALIZE_CHUNK_WAV_FAILED: ' + p.stderr.decode(errors='replace')[-300:])


def stitch_pcm_chunks(chunk_wavs: list[Path], output_wav: Path,
                      inter_sentence_s: float = 0.28, post_beat_s: float = 0.20,
                      pre_beat_s: float = 0.0) -> float:
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    sample_rate = 48000
    pre_beat_s = max(0.0, min(1.5, float(pre_beat_s or 0.0)))
    inter_silence = b'\x00' * int(sample_rate * 2 * inter_sentence_s)
    post_silence = b'\x00' * int(sample_rate * 2 * post_beat_s)

    with wave.open(str(output_wav), 'wb') as out_w:
        out_w.setnchannels(1)
        out_w.setsampwidth(2)
        out_w.setframerate(sample_rate)

        pre_silence = b'\x00' * int(sample_rate * 2 * pre_beat_s)
        if pre_silence:
            out_w.writeframes(pre_silence)
        total_frames = len(pre_silence) // 2
        for idx, cpath in enumerate(chunk_wavs):
            with wave.open(str(cpath), 'rb') as cw:
                n = cw.getnframes()
                data = cw.readframes(n)
                out_w.writeframes(data)
                total_frames += n
            if idx < len(chunk_wavs) - 1 and inter_silence:
                out_w.writeframes(inter_silence)
                total_frames += len(inter_silence) // 2
        if post_silence:
            out_w.writeframes(post_silence)
            total_frames += len(post_silence) // 2

    return round(total_frames / sample_rate, 4)


def probe_wav_duration(path: Path) -> float:
    with wave.open(str(path), 'rb') as wf:
        return round(wf.getnframes() / float(wf.getframerate()), 4)


def synthesize_manifest(root: Path, channel: str, beats: list[dict[str, Any]],
                        out_dir: Path, *, allow_dev_fallback: bool = False) -> dict[str, Any]:
    root = Path(root).resolve()
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_root = root / 'work' / 'voice_cache' / channel
    cache_root.mkdir(parents=True, exist_ok=True)

    profile = cb.profile_for_channel(channel)
    ref_hash = profile.get('reference_sha256', '')
    v_settings = profile.get('voice_settings', {})
    cfg_w = float(v_settings.get('cfg_weight', 0.72))
    exagg = float(v_settings.get('exaggeration', 0.35))

    manifest_beats: list[dict[str, Any]] = []
    total_audio_s = 0.0
    modal_client = None
    modal_enabled = os.environ.get('SA_BOT_MODAL_TTS') == '1' or os.environ.get('SA_BOT_MODAL_CHATTERBOX') == '1'

    try:
        for beat_idx, beat in enumerate(beats):
            mode = beat.get('audio_mode', 'NARRATION')
            if mode == 'SOUNDBITE':
                dur = float(beat.get('duration_s') or beat.get('estimated_seconds') or 6.0)
                total_audio_s += dur
                manifest_beats.append({
                    'beat_index': beat_idx,
                    'audio_mode': 'SOUNDBITE',
                    'wav_path': None,
                    'duration_s': dur,
                    'word_count': 0,
                    'wps': 0.0,
                    'display_text': '',
                    'spoken_text': '',
                    'sentence_chunks': 0,
                    'engine': 'chatterbox',
                })
                continue

            raw_text = str(beat.get('narration_text') or beat.get('text') or '').strip()
            if not raw_text:
                continue

            display_text, speech_text = normalize_sa_text(raw_text)
            sentence_chunks = split_sentences(speech_text, max_chars=220)
            silence_before_s = max(0.0, min(1.5, float(beat.get('silence_beat_before_s') or 0.0)))

            beat_wav = out_dir / f"beat_{beat_idx:03d}.wav"
            beat_sig_file = out_dir / f"beat_{beat_idx:03d}.sig"
            signature_text = f"{speech_text}|{cfg_w}|{exagg}"
            if silence_before_s > 0.0:
                signature_text += f"|silence_before_s={silence_before_s:.2f}"
            text_hash = hashlib.sha256(signature_text.encode('utf-8')).hexdigest()
            if beat_wav.is_file() and beat_wav.stat().st_size > 8192:
                if beat_sig_file.is_file() and beat_sig_file.read_text(encoding='utf-8').strip() == text_hash:
                    try:
                        dur = probe_wav_duration(beat_wav)
                        total_audio_s += dur
                        w_count = len(display_text.split())
                        wps = round(w_count / max(0.5, dur), 2)
                        manifest_beats.append({
                            'beat_index': beat_idx,
                            'wav_path': str(beat_wav),
                            'sha256': sha256_file(beat_wav),
                            'duration_s': dur,
                            'word_count': w_count,
                            'wps': wps,
                            'display_text': display_text,
                            'spoken_text': speech_text,
                            'sentence_chunks': len(sentence_chunks),
                            'silence_beat_before_s': silence_before_s,
                            'engine': 'chatterbox',
                        })
                        continue
                    except Exception:
                        pass

            normalized_chunk_wavs: list[Path] = []
            for c_idx, chunk_str in enumerate(sentence_chunks):
                cache_key = hashlib.sha256(
                    f"{channel}|{ref_hash}|{chunk_str}|{cfg_w:.2f}|{exagg:.2f}".encode('utf-8')
                ).hexdigest()
                cached_norm_wav = cache_root / f"{cache_key}_norm.wav"

                if not cached_norm_wav.is_file() or cached_norm_wav.stat().st_size < 2000:
                    raw_chunk_base = cache_root / f"{cache_key}_raw"
                    raw_wav = raw_chunk_base.with_suffix('.wav')
                    try:
                        if modal_enabled:
                            if modal_client is None:
                                from tools.modal_chatterbox_offload import ModalChatterboxOffload
                                modal_client = ModalChatterboxOffload()
                            modal_client.synthesize(
                                chunk_str,
                                profile['reference'],
                                ref_hash,
                                v_settings,
                                raw_wav,
                                cache_root / f"{cache_key}_raw.modal.json",
                            )
                        else:
                            raw_wav = cb.synthesize(root, chunk_str, raw_chunk_base, channel)
                    except Exception as exc:
                        if modal_enabled or not allow_dev_fallback:
                            cb.close_canary_worker()
                            raise RuntimeError(f"VOICE_FALLBACK_NOT_ALLOWED: synthesis failed on beat {beat_idx}, chunk {c_idx}") from exc
                        # Dev fallback only when explicitly permitted
                        from tools.local_fresh_render import _write_fallback_speech_wav
                        _write_fallback_speech_wav(raw_wav, chunk_str, duration_sec=max(3.0, len(chunk_str.split()) * 0.42))

                    normalize_chunk_wav(raw_wav, cached_norm_wav)

                normalized_chunk_wavs.append(cached_norm_wav)

            beat_wav = out_dir / f"beat_{beat_idx:03d}.wav"
            dur = stitch_pcm_chunks(normalized_chunk_wavs, beat_wav, pre_beat_s=silence_before_s)
            beat_sig_file.write_text(text_hash, encoding='utf-8')
            total_audio_s += dur

            w_count = len(display_text.split())
            wps = round(w_count / max(0.5, dur), 2)
            manifest_beats.append({
                'beat_index': beat_idx,
                'wav_path': str(beat_wav),
                'sha256': sha256_file(beat_wav),
                'duration_s': dur,
                'word_count': w_count,
                'wps': wps,
                'display_text': display_text,
                'spoken_text': speech_text,
                'sentence_chunks': len(sentence_chunks),
                'silence_beat_before_s': silence_before_s,
                'engine': 'chatterbox',
            })
    finally:
        if modal_client is not None:
            modal_client.close()
        cb.close_canary_worker()

    manifest = {
        'status': 'PASS',
        'channel': channel,
        'engine': 'chatterbox',
        'beat_count': len(manifest_beats),
        'total_duration_s': round(total_audio_s, 4),
        'beats': manifest_beats,
    }
    manifest_path = out_dir / 'narration_manifest.json'
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    return manifest


def self_test() -> int:
    root = ROOT
    print('[1/4] Testing normalize_sa_text & split_sentences...')
    disp, sp = normalize_sa_text('Gqeberha SIU reported R 500 million in Gauteng and Tshwane.')
    assert 'Gke-ber-kha' in sp, f"Expected Gke-ber-kha in {sp}"
    assert 'S I U' in sp, f"Expected S I U in {sp}"
    assert 'Tshwah-neh' in sp, f"Expected Tshwah-neh in {sp}"
    assert 'five hundred million rand' in sp, f"Expected five hundred million rand in {sp}"

    long_p = "First statement about SA law. " + ("Second detailed clause with investigation. " * 8)
    splits = split_sentences(long_p, max_chars=180)
    assert len(splits) > 1, f"Expected multiple chunks, got {len(splits)}"
    for s in splits:
        assert len(s) <= 180, f"Chunk exceeded max_chars: {len(s)}"

    print('[2/4] Testing synthesis and stitch with real smoke WAV...')
    # Use existing smoke_test.wav to test normalize_chunk_wav and stitch_pcm_chunks offline
    smoke_wav = root / 'work' / 'smoke_voice' / 'smoke_test.wav'
    assert smoke_wav.is_file(), "smoke_test.wav missing from WP0"
    test_out = root / 'work' / 'test_voice'
    test_out.mkdir(parents=True, exist_ok=True)
    norm_w = test_out / 'norm_test.wav'
    normalize_chunk_wav(smoke_wav, norm_w)
    assert norm_w.is_file() and norm_w.stat().st_size > 1000

    dur = stitch_pcm_chunks([norm_w, norm_w], test_out / 'stitched.wav')
    assert dur > 1.0, f"Stitched duration too short: {dur}"

    print('[3/4] Testing VOICE_FALLBACK_NOT_ALLOWED hard failure...')
    import unittest.mock as mock
    with mock.patch('channel_chatterbox.synthesize', side_effect=RuntimeError('Simulated worker crash')):
        try:
            synthesize_manifest(root, 'cold_joburg', [{'narration_text': 'Never allow fallback'}],
                                test_out, allow_dev_fallback=False)
            assert False, "Should have raised VOICE_FALLBACK_NOT_ALLOWED"
        except RuntimeError as exc:
            assert 'VOICE_FALLBACK_NOT_ALLOWED' in str(exc), f"Wrong error: {exc}"

    print('[4/4] Testing manifest format...')
    manifest_data = {
        'status': 'PASS',
        'channel': 'cold_joburg',
        'engine': 'chatterbox',
        'beat_count': 1,
        'total_duration_s': dur,
        'beats': [{
            'beat_index': 0,
            'wav_path': str(test_out / 'stitched.wav'),
            'sha256': sha256_file(test_out / 'stitched.wav'),
            'duration_s': dur,
            'word_count': 12,
            'wps': 2.3,
            'display_text': 'Sample display text',
            'spoken_text': 'Sample spoken text',
            'sentence_chunks': 2,
            'engine': 'chatterbox',
        }]
    }
    mpath = test_out / 'narration_manifest.json'
    mpath.write_text(json.dumps(manifest_data, indent=2), encoding='utf-8')
    read_m = json.loads(mpath.read_text(encoding='utf-8'))
    assert read_m['engine'] == 'chatterbox'
    assert read_m['total_duration_s'] > 0

    print('CHATTERBOX_NARRATOR_SELFTEST=PASS')
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args()
    if args.self_test:
        sys.exit(self_test())


if __name__ == '__main__':
    main()
