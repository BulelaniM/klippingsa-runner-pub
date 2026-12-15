"""Prepare a local, source-attributed research/story spine using existing verified assets.

No discovery, synthesis, API calls or uploads occur. This is a bounded historical
demo, not a claim that this source is currently trending or independently true.
"""
from pathlib import Path
import hashlib
import json
import wave

ROOT=Path(__file__).resolve().parents[1]
SOURCE_SHA='5b577f052924ffd8c12ae9aab180bfb3d85b5da7f2cabf9df8eb6e26e01d0c53'
SPINE=['hook','context','receipt','escalation','resolution']


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def main():
    source=ROOT/'work/klippingsa_live/source_refresh/MAP8rM-iing.mp4'
    transcript=ROOT/f'work/whisper_cache/source_{SOURCE_SHA}.json'
    if sha(source)!=SOURCE_SHA:
        raise ValueError('Actual source SHA does not match verified historical source')
    rows=json.loads(transcript.read_text(encoding='utf-8'))
    words=[w for row in rows for w in row['words']]
    def segment(stage,start,end,evidence,note):
        quote=' '.join(w.get('word',w.get('text','')).strip() for w in words
                       if w['end']>start and w['start']<end).strip()
        return {'id':'beat_'+stage,'beat_type':stage,'source_id':'MAP8rM-iing',
                'evidence_ids':[evidence],'evidence_quote':quote,'quote_verified':True,
                'quote_verification_basis':'EXACT_HASH_BOUND_ASR_MATCH_NOT_LISTENING_VERIFICATION',
                'quote_audio_verified':False,
                'source_start':start,'source_end':end,'sentence_start':start,'sentence_end':end,
                'text':note,'evidence_attribution':'ImStripes compilation quoting podcast discussion',
                'truth_status':'UNKNOWN','source_context_note':note}
    long=[
        segment('hook',183.92,189.14,'E_PAYMENT','Recorded podcast payment allegation; allegation is not an independent finding.'),
        segment('context',45.56,76.18,'E_BOOKING','The source describes booking the vocalist versus booking Waffles; preserve attribution.'),
        segment('receipt',123.44,153.34,'E_PAYMENT','The source attributes the fifteen-thousand-rand payment allegation to the podcast.'),
        segment('escalation',697.39,798.43,'E_PLATFORM','Podcast participants argue for giving the vocalist opportunities. These are their views.'),
        segment('resolution',940.19,947.19,'E_RESPONSE','The source quotes a response saying Waffles did nothing wrong; this is not independent verification.')]
    canonical=json.loads((ROOT/'reports/continuation_klip_script_manifest.json').read_text(encoding='utf-8'))
    for target,index,cache_key in [(long[1],20,'99c27248964526ffb7c4ed6996b7ec3668918b0333be41c39add8bd6b158869a'),
                                   (long[2],16,'37b59b008a186a0b305e1715567ab62a737152379ab7d057642c636b279b9c18')]:
        beat=next(b for b in canonical['beats'] if b['beat_index']==index)
        text=beat['narration_text']
        receipt=ROOT/f'work/voice_cache/klippingsa/{cache_key}_raw.modal.json'
        proof=json.loads(receipt.read_text(encoding='utf-8'))
        text_sha=hashlib.sha256(text.encode('utf-8')).hexdigest()
        if text_sha!=proof['text_sha256'] or proof['engine']!='ChatterboxTTS':
            raise ValueError('Historical voice receipt does not match exact script')
        raw=ROOT/f'work/voice_cache/klippingsa/{cache_key}_raw.wav'
        if not raw.exists():
            # Original receipt records the real local filename; accept only DEV-contained files.
            raw=Path(proof['wav_path_local']).resolve()
        if not raw.is_relative_to(ROOT) or sha(raw)!=proof['wav_sha256']:
            raise ValueError('Historical raw voice bytes do not match original receipt')
        target.update(narration_path=str(raw.relative_to(ROOT)),narration_sha256=sha(raw),
            narration_text=text,narration_text_sha256=text_sha,narration_engine='cached_chatterbox',
            narration_receipt_path=str(receipt.relative_to(ROOT)),narration_receipt_sha256=sha(receipt),
            voice_reference_id=proof['reference_sha256'],voice_profile_status='HISTORICAL_REFERENCE_NOT_CURRENT_PROFILE',
            narration_provenance='Existing historical Modal-generated WAV replayed locally; no Modal job or new synthesis')
        with wave.open(str(raw),'rb') as audio:
            duration=audio.getnframes()/audio.getframerate()+.2
        target.update(render_source_start=target['source_start'],
                      render_source_end=round(target['source_start']+duration,4),
                      render_duration_seconds=round(duration,4),
                      render_audio_mode='NARRATION_SOURCE_SPEECH_MUTED')
    short=segment('escalation',777.07,798.43,'E_PLATFORM','One intact source passage about sharing a platform; companion to the attributed long story.')
    manifest={'topic_id':'klippingsa_payment_platform_response_demo','channel':'klippingsa',
        'research_mode':'HISTORICAL_LOCAL_SOURCE_REVIEW_NO_NEW_TREND_CLAIM','story_spine':SPINE,
        'source':{'path':str(source.relative_to(ROOT)),'sha256':SOURCE_SHA,'source_id':'MAP8rM-iing',
                  'url':'https://www.youtube.com/watch?v=MAP8rM-iing',
                  'transcript':{'path':str(transcript.relative_to(ROOT)),'sha256':sha(transcript),'source_sha256':SOURCE_SHA}},
        'script':{'title':'The payment allegation, the platform argument, and the response quoted in the source',
                  'editorial_position':'Attributed commentary and quoted response; no independent finding or invented public reaction.',
                  'spine':[{'beat_type':s['beat_type'],'line':s.get('narration_text',s['text']),
                            'evidence_ids':s['evidence_ids'],'truth_status':'UNKNOWN'} for s in long]},
        'projects':[{'kind':'long','segments':long},{'kind':'short','segments':[short],
                     'parent_story_id':'klippingsa_payment_platform_response_demo',
                     'story_spine':SPINE,'parent_evidence_ids':['E_PAYMENT','E_BOOKING','E_PLATFORM','E_RESPONSE']}]}
    target=ROOT/'dossiers/klippingsa_story_first.json'
    if target.exists():
        raise FileExistsError('Preserve existing authored story dossier; use another filename')
    target.write_text(json.dumps(manifest,indent=2,ensure_ascii=False),encoding='utf-8')
    print(json.dumps({'manifest':str(target),'historical_cached_narration_beats':2,'network_calls':0,
                      'paid_api_calls':0,'publication_enabled':False}))


if __name__=='__main__':
    main()
