"""Rights/provenance classifier; transformations never confer permission."""
import datetime as dt
import re
from newsroom.common import public_link,utc,digest

ALLOWED={'AUTHORIZED_CLIP','VERIFIED_PUBLIC_DOMAIN','LICENSED_WITH_CONDITIONS','EDITORIAL_REUSE'}

def classify(media,*,context=None,now=None,root=None):
    if root is None:
        import os
        root=os.environ.get('SA_BOT_SHARED_QUOTA_ROOT')
    now=now or dt.datetime.now(dt.timezone.utc)
    evidence=media.get('rights_evidence')
    result={'allowed_use':'LINK_ONLY','reason':'PERMISSION_UNPROVEN','source_page':media.get('source_page'),
            'source_sha256':media.get('sha256'),'attribution':media.get('attribution'),
            'jurisdiction':media.get('jurisdiction','unknown'),'checked_at':utc(),
            'immunity_guaranteed':False,'transformations_do_not_change_rights':True}
    if media.get('blocked') is True or media.get('revoked') is True:
        return {**result,'allowed_use':'BLOCKED','reason':'BLOCKED_OR_REVOKED'}
    if isinstance(evidence,dict) and evidence.get('basis')=='owner_generated_evidence_card':
        try:
            from sources.evidence_cards import verify
            return verify(root,media,context)
        except (OSError,ValueError,KeyError,TypeError):return {**result,'reason':'EVIDENCE_CARD_VERIFICATION_FAILED'}
    from editorial_reuse import decision as editorial_decision
    editorial=editorial_decision(root,media,context)
    if editorial:return editorial
    if isinstance(evidence,dict) and evidence.get('basis')=='owner_generated_graphic':
        if root is None:return {**result,'reason':'LOCAL_ORIGINAL_GRAPHIC_VERIFICATION_REQUIRED'}
        try:
            from original_graphics_cache import verify
            return verify(root,media,context)
        except (OSError,ValueError,KeyError,TypeError):return {**result,'reason':'ORIGINAL_GRAPHIC_VERIFICATION_FAILED'}
    if isinstance(evidence,dict) and evidence.get('basis')=='owner_generated_portrait_graphic':
        if root is None:return {**result,'reason':'LOCAL_PORTRAIT_GRAPHIC_VERIFICATION_REQUIRED'}
        try:
            from portrait_graphics import verify
            return verify(root,media,context)
        except (OSError,ValueError,KeyError,TypeError):return {**result,'reason':'PORTRAIT_GRAPHIC_VERIFICATION_FAILED'}
    if not public_link(media.get('source_page')):return {**result,'reason':'PUBLIC_SOURCE_REQUIRED'}
    if not isinstance(evidence,dict) or evidence.get('verified') is not True:return result
    if not public_link(evidence.get('url')):return {**result,'reason':'VERIFIABLE_PERMISSION_LINK_REQUIRED'}
    if not media.get('attribution') or not re.fullmatch(r'[0-9a-f]{64}',str(media.get('sha256') or '')):return {**result,'reason':'ATTRIBUTION_HASH_REQUIRED'}
    if evidence.get('expires_at'):
        try:
            expiry=dt.datetime.fromisoformat(evidence['expires_at'].replace('Z','+00:00'))
            if expiry.tzinfo is None or expiry<=now:return {**result,'reason':'PERMISSION_EXPIRED'}
        except (TypeError,ValueError):return {**result,'reason':'EXPIRY_UNVERIFIED'}
    if context and context not in evidence.get('contexts',[]):return {**result,'reason':'CONTEXT_NOT_CLEARED'}
    basis=evidence.get('basis')
    mapping={'permission':'AUTHORIZED_CLIP','public_domain':'VERIFIED_PUBLIC_DOMAIN','license':'LICENSED_WITH_CONDITIONS'}
    if basis=='exception':
        return {**result,'allowed_use':'EXCEPTION_REVIEW_REQUIRED','reason':'CASE_SPECIFIC_REVIEW_REQUIRED'}
    if basis not in mapping:return result
    if basis=='license' and (evidence.get('commercial_use') is not True or evidence.get('derivatives') is not True):
        return {**result,'reason':'LICENSE_CONDITIONS_UNSATISFIED'}
    return {**result,'allowed_use':mapping[basis],'reason':'EXPLICIT_VERIFIED_USE_BASIS',
            'permission_url':evidence['url'],'conditions':evidence.get('conditions',[]),
            'permission_sha256':digest(evidence),'expires_at':evidence.get('expires_at')}

def require_permitted(media,context=None,*,root=None):
    decision=classify(media,context=context,root=root)
    if decision['allowed_use'] not in ALLOWED:raise ValueError('MEDIA_LINK_ONLY_OR_REVIEW_REQUIRED')
    return decision


def social_asset_decision(post,kind,context=None):
    """Every asset has its own permission record; public access is insufficient."""
    if kind not in {'text','card','screenshot','thumbnail','image','video','audio'}:raise ValueError('SOCIAL_ASSET_KIND_INVALID')
    if post.get('availability') in {'deleted','unavailable'}:return {'status':'BLOCKED','reason':'POST_WITHDRAWN'}
    asset=post.get('assets',{}).get(kind,{})
    if asset.get('privacy_hold') or asset.get('revoked') or asset.get('blocked'):
        return {'status':'BLOCKED','reason':'ASSET_WITHHELD'}
    decision=classify({**asset,'source_page':asset.get('source_page') or post['source_url']},context=context)
    status='APPROVED_USE' if decision['allowed_use'] in ALLOWED else 'BLOCKED' if decision['allowed_use']=='BLOCKED' else 'REVIEW_REQUIRED' if decision['allowed_use']=='EXCEPTION_REVIEW_REQUIRED' else 'LINK_OR_QUOTE_ONLY'
    return {'status':status,'decision':decision,'asset_kind':kind,'transformations_confer_permission':False}
