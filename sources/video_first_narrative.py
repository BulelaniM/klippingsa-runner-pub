"""Narrative chapters grounded in multiple independently captured article bodies.

Each evidence chunk generates a small voice-friendly sequence, so there is no
single giant model call or arbitrary total-script word limit. An interrupted
run can resume its content-addressed completed chapters.
"""
import hashlib
import json
import pathlib
import re
from newsroom.common import digest,write_json


def evidence_chunks(text, max_chars=2400):
    """Chunk real article bodies into bounded provider inputs, not story-length caps."""
    if not isinstance(text,str) or len(text.strip())<80:
        raise ValueError('INSUFFICIENT_CAPTURED_ARTICLE_CONTEXT')
    from .story_identity import sentences as split_sentences
    sentences=split_sentences(' '.join(text.split()))
    chunks=[];cur=[];size=0
    for sentence in sentences:
        # Long poorly punctuated lines get grouped by words, not clipped away.
        words=sentence.split()
        pieces=[];piece=[];n=0
        for word in words:
            if piece and n+len(word)+1>max_chars:
                pieces.append(' '.join(piece));piece=[];n=0
            piece.append(word);n+=len(word)+1
        if piece:pieces.append(' '.join(piece))
        for bit in pieces:
            if cur and size+len(bit)>max_chars:
                chunks.append(' '.join(cur));cur=[];size=0
            cur.append(bit);size+=len(bit)+1
    if cur:chunks.append(' '.join(cur))
    return [c for c in chunks if c.strip()]


def review_context(beat, payload):
    """Return only verifiable cited source windows for a single beat.

    Full original source text remains available for numerical integrity checks.
    Missing or changed verbatim locators are an editorial HOLD.
    """
    contexts={}
    locators=beat.get('supports',[])
    for sid in beat.get('source_ids',[]):
        if sid not in payload:raise ValueError('NARRATIVE_UNKNOWN_SOURCE_ID')
        original=payload[sid]
        full=' '.join(original['text'].split())
        windows=[]
        for citation in locators:
            if citation.get('source_id')!=sid:continue
            phrase=' '.join(str(citation.get('text','')).split())
            if len(phrase)<8:raise ValueError('NARRATIVE_SOURCE_LOCATOR_TOO_SHORT')
            index=full.lower().find(phrase.lower())
            if index<0 and '...' in phrase:
                parts = [p.strip() for p in phrase.split('...') if len(p.strip()) >= 8]
                if parts and all(full.lower().find(p.lower()) >= 0 for p in parts):
                    p = max(parts, key=len)
                    index = full.lower().find(p.lower())
                    phrase = p
            if index<0:raise ValueError('NARRATIVE_SOURCE_LOCATOR_NOT_IN_CAPTURE')
            windows.append(full[max(0,index-650):min(len(full),index+len(phrase)+650)])
        if not windows:raise ValueError('NARRATIVE_SOURCE_LOCATOR_REQUIRED')
        contexts[sid]={**original,'text':' [Source window] '.join(windows)[:4500]}
    return contexts


def make_compact_story(root, identity, payload, model_json, schema):
    """Write one arc from a bounded selection of verbatim captured evidence."""
    if len(payload) < 2:
        raise ValueError('NARRATIVE_MULTISOURCE_RESEARCH_REQUIRED')
    evidence = {}
    for sid, source in list(payload.items())[:3]:
        windows = evidence_chunks(source['text'], max_chars=600)
        evidence[sid] = {'title': source['title'], 'publisher': source['publisher'],
                         'windows': windows[:1] + (windows[-1:] if len(windows) > 1 else [])}
    result = model_json(root, 'openai/gpt-oss-120b', {'case': identity, 'sources': evidence},
        'Write one compact documentary arc in 3 or 4 distinct beats. Each narration must be 35 to 60 spoken words. '
        'Cover the documented event and its stakes once, then explain different evidence or context, then close on the documented status and limits. '
        'Do not restate the headline event in later beats. Separate allegations from court actions and outcomes. '
        'Use only the supplied source windows. Each beat must cite a verbatim locator in each referenced source. '
        'Do not invent facts, legal next steps, or a conclusion. Do not pad thin evidence. No URLs or production labels.',
        maximum=1500, schema=schema)
    beats = result.get('beats', [])
    if not 3 <= len(beats) <= 4:
        raise ValueError('COMPACT_NARRATIVE_DISTINCT_BEATS_REQUIRED')
    for beat in beats:
        review_context(beat, payload)
    if len({sid for beat in beats for sid in beat['source_ids']}) < 2:
        raise ValueError('COMPACT_NARRATIVE_MULTISOURCE_CITATIONS_REQUIRED')
    return result


def make_story(root, identity, payload, system, model_json, schema):
    """Assemble sequential, source-checked chapter drafts without length padding.

    Full support checks remain in document_story.review_beat, verify_narrative,
    story_production.prepare and the normal editorial/rights QC gates.
    """
    root=pathlib.Path(root)
    if len(payload)<2:
        raise ValueError('NARRATIVE_MULTISOURCE_RESEARCH_REQUIRED')
    chapters=[]
    for sid,source in payload.items():
        for number,chunk in enumerate(evidence_chunks(source['text']),1):
            chapters.append((sid,number,chunk))
    all_beats=[];receipts=[]
    folder=root/'work/editorial_drafts/video_first_chapters'
    for chapter_no,(sid,part,chunk) in enumerate(chapters,1):
        evidence={sid:{'title':payload[sid]['title'],
                       'publisher':payload[sid]['publisher'],
                       'text':chunk}}
        # Adjacent source titles help maintain a single story identity but do
        # NOT count as evidence in the chapter's claim review.
        frame={'story':identity,'chapter':chapter_no,'total_chapters':len(chapters),
               'source_id':sid,'part':part,'evidence':evidence,
               'prior_headlines':[b['headline'] for b in all_beats[-6:]]}
        token=digest(['video_first_chapter_v1',identity,frame])[:28]
        checkpoint=folder/(token+'.json')
        cached=False
        if checkpoint.is_file():
            data=json.loads(checkpoint.read_text(encoding='utf-8-sig'))
            if data.get('input_hash')!=digest(frame):
                raise ValueError('NARRATIVE_CHAPTER_CHECKPOINT_CHANGED')
            result=data['result'];cached=True
        else:
            instruction=(system+' CHAPTER MODE: This is one of several evidence-driven chapters, not the whole documentary. '
                'Write 1-3 self-contained voice-friendly beats, about 35-75 words per beat when warranted by this chapter evidence. '
                'Do not invent or stretch material. Continue logically from prior headlines without repeating earlier context. '
                'Use ONLY the supplied chapter evidence for factual claims and cite source IDs and source-text locators. '
                'Do not say this is chapter number '+str(chapter_no)+' or mention source URLs. '
                'Return structured JSON with title, angle and beats. '
                'There is no predetermined total narration length; finish when the real evidence is covered.')
            result=model_json(root,'openai/gpt-oss-120b',frame,instruction,maximum=2400,schema=schema)
            if not isinstance(result,dict) or not 1<=len(result.get('beats',[]))<=3:
                raise ValueError('NARRATIVE_CHAPTER_STRUCTURE_REQUIRED')
            # Validate source IDs and verbatim locators before caching a paid
            # result. Invented locators must never become durable receipts.
            for beat in result['beats']:
                refs=beat.get('source_ids')
                if not isinstance(refs,list) or not refs or set(refs)!={sid}:
                    raise ValueError('NARRATIVE_CHAPTER_CITATION_INVALID')
                supports=beat.get('supports',[])
                if not isinstance(supports,list) or not supports:
                    raise ValueError('NARRATIVE_CHAPTER_LOCATOR_REQUIRED')
                context=' '.join(chunk.split()).lower()
                for citation in supports:
                    if citation.get('source_id')!=sid:
                        raise ValueError('NARRATIVE_CHAPTER_LOCATOR_SOURCE_MISMATCH')
                    phrase=' '.join(str(citation.get('text','')).split()).lower()
                    if len(phrase)<8 or phrase not in context:
                        raise ValueError('NARRATIVE_CHAPTER_LOCATOR_NOT_IN_SOURCE')
            write_json(checkpoint,{'input_hash':digest(frame),'result':result})
        for beat in result.get('beats',[]):
            if set(beat.get('source_ids',[]))!={sid}:
                raise ValueError('NARRATIVE_CHAPTER_CITATION_INVALID')
            words=set(re.findall(r'[a-z]{4,}',beat.get('narration','').lower()))
            for prior in all_beats:
                old=set(re.findall(r'[a-z]{4,}',prior['narration'].lower()))
                if len(words)>=12 and len(old)>=12 and len(words&old)/len(words|old)>.76:
                    raise ValueError('REPETITIVE_NARRATIVE_CHAPTER_REVIEW_REQUIRED')
            all_beats.append(beat)
        receipts.append({'chapter':chapter_no,'source_id':sid,'source_part':part,
            'chapter_input_hash':digest(frame),'checkpoint':str(checkpoint.relative_to(root)),
            'cached':cached,'beat_count':len(result.get('beats',[]))})
    if len(all_beats)<2:raise ValueError('NARRATIVE_INSUFFICIENT_GROUNDED_BEATS')
    return {'title':identity,'angle':'Source-attributed examination of '+identity,
            'beats':all_beats,'chapter_receipts':receipts}
