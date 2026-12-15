"""Translate aligned transcript words into bounded, sample-accurate audio dips."""
import math
import re
from array import array
from wave import open as wave_open


DEFAULT_TERMS = frozenset({
    'fuck', 'fucks', 'fucked', 'fucking', 'fucker', 'motherfucker', 'motherfucking',
    'shit', 'shitty', 'bullshit', 'bitch', 'bitches', 'asshole', 'cunt', 'dickhead',
    'poes', 'doos', 'fok', 'fokken', 'kak', 'naai', 'naaier',
    'nigger', 'niggers', 'nigga', 'niggas', 'niggaz', 'kaffir', 'kafir', 'faggot',
    'fuckin', 'motherfuckin',
})


ALWAYS_DIP_SLURS = frozenset({
    'nigger', 'niggers', 'nigga', 'niggas', 'niggaz', 'kaffir', 'kafir', 'faggot',
})


def aligned_dips(words, *, source_start, duration, output_start, kind, extra_terms=(), pad: float = 0.025):
    """Return intervals in segment time; general profanity stops at 00:30, slurs are dipped full-video."""
    limit = min(duration, 30 - output_start) if kind == 'long' else duration
    if limit <= 0 and not words:
        return []
    terms = DEFAULT_TERMS | {str(term).casefold() for term in extra_terms}
    pad_s = max(0.0, float(pad))
    intervals = []
    for row in words:
        token = str(row.get('word') or row.get('text') or '').casefold()
        word_tokens = re.findall(r'[^\W_]+', token)
        if not terms.intersection(word_tokens):
            continue
        word_limit = duration if ALWAYS_DIP_SLURS.intersection(word_tokens) else limit
        if word_limit <= 0:
            continue
        start, end = float(row['start']), float(row['end'])
        if not math.isfinite(start + end) or start >= end:
            raise ValueError('Unsafe audio dip word timestamps')
        start, end = max(0, start - source_start - pad_s), min(word_limit, end - source_start + pad_s)
        if start < end:
            intervals.append((start, end))
    merged = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def dip_filter(intervals):
    if not intervals:
        return ''
    covered = '+'.join(f'between(t,{start:.6f},{end:.6f})' for start, end in intervals)
    return f",aeval=exprs='if({covered},0,val(ch))'"


def check_rendered_dips(audio_path, intervals):
    """Measure decoded master audio inside each mute, away from AAC packet edges."""
    measurements = []
    with wave_open(str(audio_path), 'rb') as audio:
        if audio.getsampwidth() != 2:
            raise ValueError('Dip audit requires decoded 16-bit PCM')
        rate = audio.getframerate()
        for start, end in intervals:
            if not 0 <= start < end <= audio.getnframes() / rate + .05:
                raise ValueError('Dip audit interval outside the decoded master')
            edge = min(.04, (end - start) / 4)
            first, last = round((start + edge) * rate), round((end - edge) * rate)
            audio.setpos(first)
            samples = array('h', audio.readframes(last - first))
            energy = math.sqrt(sum(value * value for value in samples) / len(samples)) / 32768 if samples else 1
            measurements.append({'start': start, 'end': end, 'rms_dbfs': round(20 * math.log10(max(energy, 1e-6)), 2),
                                 'status': 'PASS' if energy <= 10 ** (-40 / 20) else 'HOLD'})
    return measurements
