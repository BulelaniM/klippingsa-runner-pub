"""GPU voice job executable. Runs only on the user's existing RunPod pod.

Input manifest is text + fixed approved Paper Trail voice profile, not arbitrary code.
No network serving, uploads, production access, or model installs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import wave

REF = Path('/workspace/frozen_20261105_conditioning.wav')
REF_SHA = 'b53fffe43de8818a321f67795e16e164f4dd860c599ba401a4dfea509d18a118'
JOBS = Path('/workspace/sa_voice_worker/jobs')
HF = '/workspace/chatterbox_hf'


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()


def split_text(text: str, chunk_limit: int = 240) -> list[str]:
    # Preserve natural punctuation pauses. Hard-limit unusual unpunctuated input.
    import re
    sentences = re.split(r'(?<=[.!?])\s+', text.strip())
    chunks = []
    for sentence in sentences:
        words = sentence.split()
        if not words:
            continue
        pending = ''
        for word in words:
            if len(word) > chunk_limit:
                raise ValueError('OVERLONG_UNBROKEN_WORD')
            if len(pending) + len(word) + 1 > chunk_limit:
                chunks.append(pending.strip())
                pending = ''
            pending += (' ' if pending else '') + word
        if pending:
            chunks.append(pending)
    return chunks


def run(job_id: str):
    import fcntl
    import numpy as np
    import torch
    import soundfile as sf
    from chatterbox.tts import ChatterboxTTS

    if len(job_id) != 32 or any(x not in '0123456789abcdef' for x in job_id):
        raise ValueError('INVALID_JOB_ID')
    work = JOBS / job_id
    manifest = work / 'request.json'
    if not manifest.is_file() or manifest.stat().st_size > 20_000:
        raise ValueError('REQUEST_MISSING_OR_TOO_LARGE')
    req = json.loads(manifest.read_text(encoding='utf-8'))
    text = req.get('text')
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 3500:
        raise ValueError('TEXT_LENGTH_INVALID')
    if req.get('channel') != 'the_paper_trail':
        raise ValueError('CHANNEL_NOT_APPROVED_FOR_THIS_REFERENCE')
    if req.get('cfg_weight') != .72 or req.get('exaggeration') != .35:
        raise ValueError('VOICE_PARAMETERS_NOT_APPROVED')
    if not REF.is_file() or sha(REF) != REF_SHA:
        raise ValueError('CONDITIONING_HASH_MISMATCH')
    if not torch.cuda.is_available():
        raise ValueError('GPU_NOT_AVAILABLE')
    os.environ['HF_HOME'] = HF
    chunks = split_text(text)
    if not chunks or len(chunks) > 24:
        raise ValueError('CHUNK_COUNT_INVALID')
    JOBS.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    with (JOBS / 'gpu.lock').open('a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        model = ChatterboxTTS.from_pretrained(device='cuda')
        clips = []
        with torch.inference_mode():
            for part in chunks:
                signal = model.generate(part, audio_prompt_path=str(REF),
                                        cfg_weight=.72, exaggeration=.35)
                if signal.numel() == 0 or not torch.isfinite(signal).all():
                    raise ValueError('AUDIO_GENERATION_INVALID')
                clips.append(signal.detach().flatten().cpu().numpy().astype('float32'))
        silence = np.zeros(round(model.sr*.12), dtype='float32')
        wave_samples = np.concatenate([clip for i, x in enumerate(clips)
                                       for clip in ([silence, x] if i else [x])])
        out = work/'output.wav'
        sf.write(str(out), wave_samples, model.sr, subtype='PCM_16')
        with wave.open(str(out),'rb') as w:
            assert w.getnchannels() == 1 and w.getnframes() > 0 and w.getframerate() == model.sr
        receipt = {'status':'GPU_TTS_PASS', 'channel':'the_paper_trail',
                   'reference_sha256':REF_SHA, 'settings':{'cfg_weight':.72,'exaggeration':.35},
                   'text_sha256': hashlib.sha256(text.encode('utf-8')).hexdigest(),
                   'output_sha256':sha(out), 'duration_seconds': round(len(wave_samples)/model.sr,3),
                   'sample_rate':model.sr, 'chunks':len(clips), 'device':'cuda',
                   'gpu': torch.cuda.get_device_name(0), 'elapsed_seconds':round(time.monotonic()-start,2)}
        (work/'receipt.json').write_text(json.dumps(receipt,indent=2),encoding='utf-8')
        print('REMOTE_GPU_TTS=PASS',flush=True)
        print('REMOTE_AUDIO_SHA256='+receipt['output_sha256'],flush=True)
        print('REMOTE_AUDIO_DURATION='+str(receipt['duration_seconds']),flush=True)

if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--job-id',required=True)
    run(parser.parse_args().job_id)
