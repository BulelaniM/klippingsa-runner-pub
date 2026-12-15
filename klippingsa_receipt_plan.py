"""Place verified receipt inserts at the sentence that refers to them."""
from cut_scorer import has_terminal_sentence_punctuation


def link_receipts(spine, cue_records):
    """Return an ordered clip plan and any mentioned receipts still missing proof.

    The caller supplies separately verified, hash-bound identities and transcript
    matches. Discovery matches alone cannot become an insert here.
    """
    words = spine.get('cut_words', [])
    candidates = []
    missing = []
    for cue in cue_records:
        if cue.get('source_id') != spine.get('source_id'):
            continue
        end = cue.get('sentence_end')
        if not isinstance(end, (int, float)) or not spine['source_start'] < end < spine['source_end']:
            continue
        boundary = next((i for i, word in enumerate(words) if abs(word['end'] - end) <= .005
                         and has_terminal_sentence_punctuation(word['word'])), None)
        if boundary is None:
            continue
        quoted = ' '.join(str(cue.get('quote', '')).casefold().split())
        prior = ' '.join(word['word'].strip().casefold() for word in words[max(0, boundary - 34):boundary + 1])
        if not quoted or quoted not in prior:
            continue
        clip, proof = cue.get('receipt') or {}, cue.get('proof') or {}
        interval = [clip.get('source_start'), clip.get('source_end')]
        if (not clip.get('source_id') or not clip.get('source_sha256') or clip['source_id'] == spine['source_id']
                or not clip.get('evidence_ids') or not clip.get('evidence_attribution')
                or proof.get('source_sha256') != clip['source_sha256'] or proof.get('source_interval') != interval
                or proof.get('speaker_identity') != 'PASS' or proof.get('semantic_match') != 'PASS'
                or not cue.get('purpose')):
            missing.append({'source_seconds': end, 'reason': 'RECEIPT_VERIFICATION_MISSING'})
            continue
        candidates.append((end, quoted, clip, cue['purpose']))
    if not candidates:
        return [spine], missing

    result = []
    cursor = spine['source_start']

    def spine_cut(index, start, end, beat):
        cut = [word for word in words if start <= word['start'] and word['end'] <= end + .005]
        text = ' '.join(row['word'].strip() for row in cut)
        return {**spine, 'id': f"{spine['id']}-spine-{index}", 'beat_type': beat, 'source_start': start,
                'source_end': end, 'sentence_start': start, 'sentence_end': end,
                'duration': end - start, 'cut_words': cut, 'text': text, 'evidence_quote': text}

    for end, quoted, clip, purpose in sorted(candidates, key=lambda row: row[0]):
        if end - cursor < 1 or spine['source_end'] - end < 1:
            continue
        cue = spine_cut(len(result), cursor, end, 'context' if not result else 'escalation')
        if quoted not in ' '.join(cue['text'].casefold().split()):
            continue
        result.extend((cue, {**clip, 'beat_type': 'receipt', 'receipt_cue_segment_id': cue['id'],
                             'receipt_cue_quote': quoted, 'receipt_purpose': purpose}))
        cursor = end
        if len(result) == 8:
            break
    if not result:
        return [spine], missing
    result.append(spine_cut(len(result), cursor, spine['source_end'], 'resolution'))
    return result, missing
