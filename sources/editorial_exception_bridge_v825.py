"""Paper Trail V8.25 controlled DEV-preview alternative to licence-only asset check.

Not legal advice or a declaration of fair dealing. Explicit opt-in is required.
Never enables publishing, production, media acquisition or a DRM bypass.
Unreviewed/rejected assets always use the original require_permitted checker.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import re
from .investigative_admission_v824 import evaluate

ENV_FLAG='PAPER_TRAIL_EDITORIAL_EXCEPTION_V825'
DEV_NAME='sa_viral_bot_dev_planv2_gate_20261014_172223'
REVIEW_DIR='editorial_exception_reviews_v825'
TOPIC=re.compile(r'\A[A-Za-z0-9_-]{1,120}\Z')
ASSET=re.compile(r'\A[A-Za-z0-9_:-]{1,120}\Z')
MAX_REVIEW_BYTES=2_000_000


def dossier_sha(dossier):
    """Canonical hash ties a local review to this exact current dossier structure."""
    payload=json.dumps(dossier,sort_keys=True,ensure_ascii=True,separators=(',',':'),allow_nan=False)
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


def _in_dev_or_protected_stage(root):
    try:
        p=Path(root).resolve(strict=True)
        if p.name==DEV_NAME:
            return p.is_dir()
        return (p.name=='visual_bridge_runtime' and p.parent.name=='work'
                and p.parent.parent.name==DEV_NAME and p.is_dir())
    except (OSError,TypeError,ValueError):
        return False


def _load_local_review(root,topic):
    try:
        work=Path(root)/'work'
        folder=work/REVIEW_DIR
        f=folder/(topic+'.json')
        if not work.is_dir() or work.is_symlink() or not folder.is_dir() or folder.is_symlink():
            return None
        if not f.is_file() or f.is_symlink() or not 0<f.stat().st_size<=MAX_REVIEW_BYTES:
            return None
        obj=json.loads(f.read_text(encoding='utf-8-sig'))
        return obj if isinstance(obj,dict) else None
    except (OSError,ValueError,TypeError,UnicodeError):
        return None


def exception_candidate(asset,dossier,*,root,environ=None):
    """Only true for an explicit owner-reviewed local DEV/STAGE preview candidate.

    Upstream review claims are assertions, not independently authenticated facts.
    This eligibility decision is not a publication/release authorization.
    """
    env=os.environ if environ is None else environ
    try:
        if env.get(ENV_FLAG)!='1' or not _in_dev_or_protected_stage(root):return False
        if not isinstance(asset,dict) or not isinstance(dossier,dict):return False
        if dossier.get('channel')!='the_paper_trail':return False
        topic=dossier.get('topic_id');aid=asset.get('asset_id')
        if not isinstance(topic,str) or not TOPIC.fullmatch(topic):return False
        if not isinstance(aid,str) or not ASSET.fullmatch(aid):return False
        if asset.get('topic_id') not in (None,topic):return False
        obj=_load_local_review(root,topic)
        if obj is None:return False
        if (obj.get('schema')!='PAPER_TRAIL_V825_LOCAL_EDITORIAL_REVIEW'
            or obj.get('topic_id')!=topic or obj.get('dossier_sha256')!=dossier_sha(dossier)
            or obj.get('owner_opt_in') is not True or obj.get('legal_risk_acknowledged') is not True
            or obj.get('dev_preview_only') is not True
            or obj.get('publication_authorized') is not False):return False
        review=obj.get('review')
        decision=evaluate(dossier,review,channel='the_paper_trail')
        return (decision['review_ready'] is True and decision['status']=='REVIEW_READY_ONLY_NOT_RUNTIME_AUTHORIZED'
                and aid in decision['editorial_exception_candidates'])
    except (OSError,TypeError,ValueError,KeyError,OverflowError):
        return False


def require_permitted_or_editorial_exception(original_checker,asset,dossier,*,root):
    """Preserve the original path except for explicitly reviewed DEV preview excerpts."""
    if not callable(original_checker):raise TypeError('V825_ORIGINAL_PERMISSION_CHECKER_INVALID')
    # Preserve legacy behaviour when not opted in, including its exception type.
    if exception_candidate(asset,dossier,root=root):
        return None  # original call is a standalone statement; never releases or publishes.
    return original_checker(asset,dossier['topic_id'],root=root)
