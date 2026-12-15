"""Acquire and select an intact long-form passage around verified companion clips."""
import json

from cut_scorer import has_terminal_sentence_punctuation, starts_with_fragment
from klippingsa_daily_slots import write_checkpoint
from newsroom.common import digest, file_sha


def select_body(words, anchor_start, anchor_end, *, blocked):
    """Find complete sentence boundaries around the two existing Short windows."""
    ends = [i for i, row in enumerate(words) if has_terminal_sentence_punctuation(str(row['word']).strip())]
    spans = []
    for previous, following in zip(ends, ends[1:]):
        first = previous + 1
        start = float(words[first]['start'])
        if start > anchor_start + .1 or starts_with_fragment(str(words[first]['word']).strip())[0]:
            continue
        for last in ends:
            stop = float(words[last]['end'])
            if stop < max(anchor_end - .1, start + 485):
                continue
            if stop > start + 660:
                break
            if last < following:
                continue
            text = ' '.join(str(w['word']).strip() for w in words[first:last + 1])
            if not blocked.search(text):
                spans.append((abs((stop - start) - 510), start, stop, text))
                break
    return min(spans, default=None)


def capture(storage, source, anchor):
    from klippingsa_drama_research import CONTROL_IDS, _acquire, _audio_transcript, _source_evidence

    source_id = source['source_id']
    if source_id in CONTROL_IDS or source['url'] != f'https://www.youtube.com/watch?v={source_id}':
        raise ValueError('Extended capture requires a verified original YouTube source')
    folder = storage.output(f"research/extended_creator/{digest([source['url'], int(anchor), 600])[:20]}")
    folder.mkdir(parents=True, exist_ok=True)
    checkpoint = folder / 'best_so_far.json'
    if checkpoint.is_file():
        saved = json.loads(checkpoint.read_text(encoding='utf-8'))
        if (saved.get('url') != source['url'] or saved.get('published') != source['published']
                or file_sha(storage.input(saved['path'])) != saved['media_sha256']
                or file_sha(storage.input(saved['transcript_path'])) != saved['transcript_sha256']):
            raise ValueError('Extended capture evidence changed')
        return saved
    acquired = _acquire({'url': source['url'], 'publisher': source['publisher'], 'publisher_id': source.get('publisher_id'),
                         'extended_source_seconds': 600, 'extended_source_anchor': anchor}, folder)
    if acquired['source_id'] != source_id or acquired['published'] != source['published']:
        raise ValueError('Extended capture differs from the original verified upload')
    result = _source_evidence(acquired, storage, folder, _audio_transcript, max_seconds=603)
    write_checkpoint(checkpoint, result)
    return result
