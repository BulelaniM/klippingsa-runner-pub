"""V8.4 retry-controlled opt-in chapter-search activation for existing acquisition.

Does not contain a search engine; delegates to the already-installed V8.3
case_evidence_bridge_v8.record_leads, which uses the original SearchRouter.
Discovered source media remains review-only, never render-ready.
"""
from __future__ import annotations
import hashlib
import json
import os
import tempfile
import time
from pathlib import Path

STATE_NAME = 'v8_case_evidence_activation_v84.json'
REFRESH_SECONDS = 6 * 3600
RETRY_ERROR_SECONDS = 15 * 60


def fingerprint(dossier):
    """Invalidate the lead search on meaningful story/source/beat changes.

    Ignore runtime noise and asset/render fields so visual changes do not cause
    redundant searches or invalidate the existing narration/media cache.
    """
    data = {
        'topic_id': dossier.get('topic_id'),
        'title': dossier.get('story_identity_title') or dossier.get('title'),
        'target_channel': dossier.get('target_channel'),
        'beats': [{k: b.get(k) for k in ('beat_id','headline','chapter','source_ids','claim_ids')}
                  for b in dossier.get('beats',[]) if isinstance(b,dict)],
        'sources': [{k: s.get(k) for k in ('source_id','url','canonical_url')}
                    for s in dossier.get('sources',[]) if isinstance(s,dict)],
        'claims': [{k: c.get(k) for k in ('claim_id','source_ids','supporting_evidence_ids')}
                   for c in dossier.get('claims',[]) if isinstance(c,dict)],
    }
    return hashlib.sha256(json.dumps(data,sort_keys=True,ensure_ascii=False,
        separators=(',',':'),default=str).encode('utf-8')).hexdigest()


def _atomic_json(path, value):
    fd, tmp = tempfile.mkstemp(prefix='.v84-',suffix='.tmp',dir=str(path.parent))
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as output:
            json.dump(value,output,sort_keys=True,indent=2,ensure_ascii=False)
            output.write('\n'); output.flush(); os.fsync(output.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)


def maybe_refresh_leads(root, dossier, events, *, article_image_fetch=None, now=None):
    """Refresh leads independently of media cache, only under exact opt-in.

    No override of the original media-cache manifest, no clearing cache, no
    changes to dossier media_assets, no approval of licensing.  A failed search
    is retried on a shorter bounded schedule rather than on every acquire().
    """
    from .case_evidence_bridge_v8 import enabled, record_leads
    if not enabled(root,dossier):
        return {'status':'DISABLED_NO_CHANGE','attempted':False}
    from newsroom.common import scoped
    at = time.time() if now is None else float(now)
    directory = scoped(Path(root),'work/visual_acquisition/'+str(dossier['topic_id']))
    directory.mkdir(parents=True,exist_ok=True)
    target = directory/STATE_NAME
    identity = fingerprint(dossier)
    state = {}
    if target.is_file():
        try:
            state = json.loads(target.read_text(encoding='utf-8'))
            if not isinstance(state,dict):raise ValueError('NON_OBJECT_STATE')
        except (OSError,ValueError,UnicodeError) as exc:
            events.append({'stage':'v84_activation','status':'HOLD_CORRUPT_CACHE_STATE','reason':type(exc).__name__})
            return {'status':'HOLD_CORRUPT_CACHE_STATE','attempted':False}
    if state.get('fingerprint')==identity and at < float(state.get('next_due_at') or 0):
        events.append({'stage':'v84_activation','status':'SKIPPED_BOUNDED_CACHE',
                       'next_due_at':state['next_due_at']})
        return {'status':'SKIPPED_BOUNDED_CACHE','attempted':False,
                'next_due_at':state['next_due_at']}
    try:
        result=record_leads(root,dossier,events,article_image_fetch=article_image_fetch)
        if not isinstance(result,dict):raise ValueError('NON_OBJECT_DISCOVERY_REPORT')
        success=result.get('status') not in ('HOLD_SEARCH_ERROR','HOLD')
        reason=result.get('status','UNKNOWN')
    except Exception as exc:
        success=False;reason='HOLD_SEARCH_EXCEPTION_'+type(exc).__name__
        events.append({'stage':'v84_activation','status':reason})
    next_due=at+(REFRESH_SECONDS if success else RETRY_ERROR_SECONDS)
    record={'schema_version':1,'fingerprint':identity,'last_attempt_at':at,
        'next_due_at':next_due,'result_status':reason,'research_only':True,
        'case_identity_verified':False,'rights_approved':False,
        'eligible_for_render':False,'media_cache_mutated':False}
    _atomic_json(target,record)
    events.append({'stage':'v84_activation','status':'RESEARCH_ATTEMPTED' if success else 'HOLD_SEARCH_ERROR',
                   'next_due_at':next_due,'render_assets_promoted':0})
    return {'status':'RESEARCH_ATTEMPTED' if success else 'HOLD_SEARCH_ERROR',
            'attempted':True,'next_due_at':next_due,'result_status':reason}
