"""Translate aligned transcript words into bounded, sample-accurate audio dips."""
import math
import os
import re
from array import array
from wave import open as wave_open


DEFAULT_TERMS = frozenset({
    'fuck', 'fucks', 'fucked', 'fucking', 'fucker', 'motherfucker', 'motherfucking',
    'shit', 'shits', 'shitty', 'bullshit', 'bitch', 'bitches', 'asshole', 'assholes', 'cunt', 'dickhead',
    'poes', 'doos', 'fok', 'fokken', 'kak', 'naai', 'naaier',
    'nigger', 'niggers', 'nigga', 'niggas', 'niggaz', 'kaffir', 'kafir', 'faggot',
    'fuckin', 'motherfuckin',
})


ALWAYS_DIP_SLURS = frozenset({
    'nigger', 'niggers', 'nigga', 'niggas', 'niggaz', 'kaffir', 'kafir', 'faggot',
})

_MASKED_PROFANITY_DIP_RE = re.compile(
    r'^(?:f+[*\-_]+c?k+\w*|f+\*{2,}|s+h[*\-_]+t+\w*|b[*\-_]+t?c+h+\w*|a[*\-_]+s+h+o+l+e*|n+[*\-_]+g+[aez]+\w*)$',
    re.I,
)


def aligned_dips(words, *, source_start, duration, output_start, kind, extra_terms=(), pad: float = 0.025,
                 full_video_profanity: bool | None = None):
    """Return intervals in segment time; full-video profanity enabled when env/arg set."""
    use_full = (
        os.environ.get('SA_BOT_KLIPPINGSA_FULL_PROFANITY_DIPS') == '1'
        if full_video_profanity is None
        else bool(full_video_profanity)
    )
    limit = duration if (use_full or kind != 'long') else min(duration, 30 - output_start)
    if limit <= 0 and not words:
        return []
    terms = DEFAULT_TERMS | {str(term).casefold() for term in extra_terms}
    pad_s = max(0.0, float(pad))
    intervals = []
    for row in words:
        raw_token = str(row.get('word') or row.get('text') or '').strip()
        token = raw_token.casefold()
        word_tokens = re.findall(r'[^\W_]+', token)
        is_masked = bool(_MASKED_PROFANITY_DIP_RE.match(token.strip('.,!?;:\"\'()[]')))
        if not is_masked and not terms.intersection(word_tokens):
            continue
        word_limit = duration if (use_full or ALWAYS_DIP_SLURS.intersection(word_tokens)) else limit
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
