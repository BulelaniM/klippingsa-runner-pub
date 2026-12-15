"""Opt-in bridge from research topics into existing producer and upload contracts."""
import json
import pathlib
import re
from .core import ResearchStore, ResearchEngine, scan, family, utcnow, canonical_url

def pick_topic(root, avoid):
    store=ResearchStore(root)
    result=ResearchEngine(store).search_all(store.config['query'],limit=store.config['max_items'])
    avoided={str(x).lower() for x in (avoid or [])}
    topics=scan(store,result['items'])
    topic=next((x for x in topics if not x['skip_covered'] and x['title'].lower() not in avoided),None)
    if topic is None:
        raise RuntimeError('Free research has no eligible topic; no billable fallback attempted')
    rows=store.items_for_topic(topic['topic_id'])
    return {'topic':topic['title'], 'summary':'Discovery leads requiring editorial verification: '+rows[0]['title'],
            'queries':[topic['title']+' South Africa',topic['title']+' response'],
            'research_topic_id':topic['topic_id'], 'research_source_urls':[x['url'] for x in rows],
            'research_evidence_snapshot':[{'canonical_url':row['canonical_url'],'title':row['title'],
                                           'corroboration_family':family(row)} for row in rows]}


def _research_context(value):
    if not isinstance(value, dict):
        return {}
    topic_id=value.get('research_topic_id')
    if not isinstance(topic_id,str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,160}',topic_id) or topic_id in {'.','..'}:
        return {}
    context={'research_topic_id':topic_id}
    urls=value.get('research_source_urls')
    if isinstance(urls,list):
        try:
            context['research_source_urls']=list(dict.fromkeys(canonical_url(url) for url in urls))
        except (ValueError,TypeError):
            # Invalid capture context cannot be silently expanded to every current source.
            context['research_source_urls']=[]
    snapshot=value.get('research_evidence_snapshot')
    if isinstance(snapshot,list):
        try:
            context['research_evidence_snapshot']=[{'canonical_url':canonical_url(row['canonical_url']),
                'title':str(row['title'])[:500], 'corroboration_family':str(row['corroboration_family'])[:300]}
                for row in snapshot if isinstance(row,dict) and row.get('title') and row.get('corroboration_family')]
            if len(context['research_evidence_snapshot'])!=len(snapshot):
                context['research_evidence_snapshot']=[]
        except (ValueError,TypeError,KeyError):
            context['research_evidence_snapshot']=[]
    return context


def _topic_title(value):
    if not isinstance(value,dict):
        return ''
    title=value.get('topic')
    if isinstance(title,dict):
        title=title.get('topic')
    return ' '.join(str(title or '').split()).casefold()


def retain_research_context(plan, run_dir=None, *, topic=None):
    """Retain opt-in research identity without changing any legacy plan shape.

    Older cached plans can recover matching capture metadata from sources.json.
    A different topic's cache is never used. Caller owns the run-directory path.
    """
    if not isinstance(plan,dict):
        return plan
    context=_research_context(plan)
    source_topic=topic
    if source_topic is None and isinstance(plan.get('topic'),dict):
        source_topic=plan['topic']
    if source_topic is None and run_dir is not None:
        path=pathlib.Path(run_dir)/'sources.json'
        try:
            if path.stat().st_size<=4_000_000:
                data=json.loads(path.read_text(encoding='utf-8-sig'))
                source_topic=data.get('topic') if isinstance(data,dict) else None
        except (OSError,UnicodeError,ValueError):
            source_topic=None
    source_context=_research_context(source_topic)
    if source_context:
        same_title=bool(_topic_title(plan) and _topic_title(plan)==_topic_title(source_topic))
        same_id=context.get('research_topic_id')==source_context['research_topic_id']
        if same_title and (not context or same_id):
            context={**source_context,**context}
    if not context or all(plan.get(key)==value for key,value in context.items()):
        return plan
    return {**plan,**context}


def resolve_research_topic_id(plan, run_dir=None):
    """Read a valid direct or matching cached research topic ID, without mutation."""
    restored=retain_research_context(plan,run_dir)
    return _research_context(restored).get('research_topic_id')


def record_uploaded_topic(root, plan, video_id):
    """Snapshot covered evidence after a private upload returned an actual video ID.

    The caller must first persist its successful upload receipt with _record_upload.
    Private visibility read-back may still be pending: suppressing a duplicate upload
    does not falsely label that verification complete. This helper never calls YouTube.
    """
    context=_research_context(plan)
    if not context:
        return {'status':'legacy_topic_untracked','recorded':False}
    if not isinstance(video_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{11}',video_id):
        return {'status':'valid_upload_id_required','recorded':False}
    root=pathlib.Path(root)
    try:
        path=root/'state.json'
        if path.stat().st_size>10_000_000:
            return {'status':'upload_receipt_unavailable','recorded':False}
        state=json.loads(path.read_text(encoding='utf-8-sig'))
        receipt=next((row for row in state.get('uploads',[]) if isinstance(row,dict)
                      and row.get('id')==video_id and row.get('privacy_requested')=='private'),None)
    except (OSError,UnicodeError,ValueError,AttributeError,TypeError):
        return {'status':'upload_receipt_unavailable','recorded':False}
    if receipt is None:
        return {'status':'successful_private_upload_receipt_required','recorded':False}
    topic_id=context['research_topic_id']
    store=ResearchStore(root)
    with store.connect() as connection:
        connection.execute('BEGIN IMMEDIATE')
        existing=connection.execute("SELECT detail FROM operation_ledger WHERE operation='private_upload_topic' AND scope=? LIMIT 1",(video_id,)).fetchone()
        if existing:
            recorded=json.loads(existing['detail'])
            if recorded.get('topic_id')!=topic_id:
                return {'status':'upload_id_already_bound_to_other_topic','recorded':False}
            return {'status':'already_recorded','recorded':False,'topic_id':topic_id,'video_id':video_id}
        if not connection.execute('SELECT 1 FROM topics WHERE topic_id=?',(topic_id,)).fetchone():
            return {'status':'research_topic_missing','recorded':False}
        rows=[json.loads(row['item_json']) for row in connection.execute('SELECT item_json FROM topic_items WHERE topic_id=?',(topic_id,))]
        captured=context.get('research_source_urls')
        if captured is not None:
            by_url={row['canonical_url']:row for row in rows}
            if not captured or any(url not in by_url for url in captured):
                return {'status':'captured_source_evidence_missing','recorded':False}
            rows=[by_url[url] for url in captured]
        if not rows:
            return {'status':'research_evidence_missing','recorded':False}
        snapshot=context.get('research_evidence_snapshot')
        if snapshot is not None:
            expected={row['canonical_url'] for row in rows}
            if not snapshot or {row['canonical_url'] for row in snapshot}!=expected:
                return {'status':'captured_evidence_snapshot_mismatch','recorded':False}
            # URL content may have changed while a long render ran. Preserve the discovery snapshot.
            rows=snapshot
        families=sorted({family(row) for row in rows})
        claims=sorted({row['title'].lower() for row in rows})
        at=utcnow()
        connection.execute('INSERT OR REPLACE INTO covered_topics VALUES(?,?,?,?)',
                           (topic_id,at,json.dumps(families),json.dumps(claims)))
        verification=receipt.get('privacy_verification')
        verification=verification if isinstance(verification,dict) else {}
        detail={'topic_id':topic_id,'video_id':video_id,'privacy_requested':'private',
                'visibility_verified':verification.get('verified') is True,
                'captured_source_count':len(rows),'corroboration_families':families,
                'basis':'successful_upload_receipt; pending_visibility_does_not_allow_duplicate_upload'}
        connection.execute('INSERT INTO operation_ledger(at,operation,scope,detail) VALUES(?,?,?,?)',
                           (at,'private_upload_topic',video_id,json.dumps(detail)))
    return {'status':'recorded','recorded':True,'topic_id':topic_id,'video_id':video_id}
