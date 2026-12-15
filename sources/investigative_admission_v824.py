"""V8.24 Paper Trail investigative evidence-admission candidate.

This pure, *unwired*, opt-in evaluator accepts a documented unlicensed
editorial-exception candidate instead of mandating paid licences. It never
authorizes a runtime render or publication, and it never decides legal fair use.
No networking, files, project engine import, or global configuration changes.
"""
from __future__ import annotations
import re
from collections import defaultdict
from urllib.parse import urlsplit

MAX_ENTRIES=1000
SHA=re.compile(r'\A[a-f0-9]{64}\Z')
ID=re.compile(r'\A[A-Za-z0-9_:-]{1,120}\Z')
APPROVAL='VERIFIED_FOR_EDITORIAL_REVIEW'
RIGHTS={'EXPLICIT_GRANTED','PUBLIC_DOMAIN_VERIFIED','ORIGINAL_CREATED_VERIFIED'}
EDITORIAL_PURPOSES={'CRITICISM','COMMENTARY','REVIEW','INVESTIGATIVE_ANALYSIS','QUOTATION'}
POLICY='OWNER_OPT_IN_DOCUMENTED_EDITORIAL_EXCEPTION_NO_LICENCE_REQUIRED'


def _valid_id(value):
    return isinstance(value,str) and bool(ID.fullmatch(value))


def _hash(value):
    return isinstance(value,str) and bool(SHA.fullmatch(value))


def _url(value):
    if not isinstance(value,str) or len(value)>2048 or any(ord(c)<32 for c in value):return False
    try:
        p=urlsplit(value)
        return p.scheme=='https' and bool(p.hostname) and not p.username and not p.password and p.port in (None,443)
    except (ValueError,TypeError):return False


def _receipt(value):
    return isinstance(value,dict) and _hash(value.get('receipt_sha256')) and _valid_id(value.get('reviewer_id')) and isinstance(value.get('reviewed_at'),str) and bool(re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z', value['reviewed_at']))


def _entry_list(value):
    return isinstance(value,list) and len(value)<=MAX_ENTRIES and all(isinstance(v,dict) for v in value)


def evaluate(dossier, review, *, channel='the_paper_trail'):
    """Return mechanical *review-readiness* only; never runtime admission.

    Review data is untrusted upstream assertions. No proof is authenticated by
    this module; a REVIEW_READY result is not a fact-check, rights licence,
    render permission or publication approval.
    """
    reasons=[]
    def hold(code):
        if code not in reasons:reasons.append(code)
    result={'schema':'V824_INVESTIGATIVE_ADMISSION_CANDIDATE','mode':'OPT_IN_UNWIRED',
            'status':'HOLD','review_ready':False,'render_admission':False,
            'release_admission':False,'media_promoted':0,
            'upstream_evidence_authenticated':False,'rights_independently_verified':False,
            'licence_mandatory':False,'editorial_exception_candidates':[],
            'legal_fair_use_determined':False,'editorial_exception_policy':POLICY,
            'reasons':reasons}
    if channel!='the_paper_trail':
        hold('CHANNEL_NOT_ENABLED');return result
    if not isinstance(dossier,dict) or not isinstance(review,dict):
        hold('DOSSIER_OR_REVIEW_INVALID');return result
    sources=dossier.get('sources');claims=dossier.get('claims');beats=dossier.get('beats')
    if isinstance(claims,dict):
        claims=list(claims.values()) if len(claims)<=MAX_ENTRIES else None
    if not all(_entry_list(x) for x in (sources,claims,beats)):
        hold('DOSSIER_SHAPE_INVALID');return result
    if not sources or not claims or not beats:
        hold('EMPTY_EVIDENCE_OR_BEATS');return result
    sources_by_id={}
    for s in sources:
        sid=s.get('source_id')
        if not _valid_id(sid) or sid in sources_by_id:
            hold('SOURCE_IDS_INVALID_OR_DUPLICATE');continue
        sources_by_id[sid]=s
    claims_by_id={}
    for c in claims:
        cid=c.get('claim_id') or c.get('id')
        if not _valid_id(cid) or cid in claims_by_id:hold('CLAIM_IDS_INVALID_OR_DUPLICATE');continue
        claims_by_id[cid]=c
    source_reviews=review.get('source_reviews',{})
    claim_reviews=review.get('claim_reviews',{})
    asset_reviews=review.get('asset_reviews',{})
    if not all(isinstance(x,dict) and len(x)<=MAX_ENTRIES for x in (source_reviews,claim_reviews,asset_reviews)):
        hold('REVIEW_MAPS_INVALID');return result
    for sid,s in sources_by_id.items():
        sr=source_reviews.get(sid)
        if (not isinstance(sr,dict) or not _receipt(sr) or sr.get('status')!='PROVENANCE_REVIEWED'
            or not _valid_id(sr.get('independence_group')) or not _url(sr.get('canonical_url'))):
            hold('SOURCE_PROVENANCE_REVIEW_MISSING')
        elif _url(s.get('url')) and s['url']!=sr['canonical_url']:
            hold('SOURCE_URL_CONFLICT')
    for cid,c in claims_by_id.items():
        cr=claim_reviews.get(cid)
        if not isinstance(cr,dict) or not _receipt(cr) or cr.get('status')!=APPROVAL:
            hold('CLAIM_REVIEW_MISSING');continue
        support=cr.get('supporting_source_ids')
        if not isinstance(support,list) or not (2<=len(support)<=MAX_ENTRIES) or any(not _valid_id(v) for v in support):
            hold('CLAIM_SUPPORT_INVALID');continue
        if not set(support).issubset(sources_by_id):
            hold('CLAIM_SUPPORT_UNKNOWN_SOURCE');continue
        groups=set()
        for sid in support:
            sr=source_reviews.get(sid)
            if isinstance(sr,dict) and sr.get('status')=='PROVENANCE_REVIEWED' and _receipt(sr) and _valid_id(sr.get('independence_group')):
                groups.add(sr['independence_group'])
        if len(groups)<2:hold('CLAIM_INDEPENDENT_SUPPORT_NOT_ESTABLISHED')
    identity=review.get('identity_review')
    if (not isinstance(identity,dict) or not _receipt(identity) or identity.get('status')!='FULL_IDENTITY_REVIEWED'
        or not isinstance(identity.get('full_name'),str) or len(identity['full_name'].split())<2
        or not _valid_id(identity.get('subject_id'))):
        hold('SUBJECT_IDENTITY_UNVERIFIED')
    else:
        expected=review.get('expected_full_name')
        if not isinstance(expected,str) or expected.strip().casefold()!=identity['full_name'].strip().casefold():
            hold('SUBJECT_IDENTITY_AMBIGUOUS')
    reply=review.get('right_of_reply')
    if not isinstance(reply,dict) or not _receipt(reply) or reply.get('status') not in ('DOCUMENTED','NOT_APPLICABLE_REVIEWED'):
        hold('RIGHT_OF_REPLY_NOT_VERIFIED')
    counter=review.get('counterevidence_review')
    if not isinstance(counter,dict) or not _receipt(counter) or counter.get('status')!='COMPLETE':
        hold('COUNTEREVIDENCE_REVIEW_MISSING')
    # A recorded owner opt-in is not a legal ruling and does not override factual review.
    # Only assets actually referenced by documentary beats are evaluated.
    for beat in beats:
        ids=beat.get('source_ids');cids=beat.get('claim_ids');assets=beat.get('asset_ids')
        if not all(isinstance(v,list) and 0<len(v)<=MAX_ENTRIES for v in (ids,cids,assets)):
            hold('BEAT_REFERENCES_OR_ASSETS_MISSING');continue
        if not set(ids).issubset(sources_by_id) or not set(cids).issubset(claims_by_id):
            hold('BEAT_REFERENCES_UNRESOLVED')
        for asset_id in assets:
            if not _valid_id(asset_id):hold('ASSET_ID_INVALID');continue
            proof=asset_reviews.get(asset_id)
            if not isinstance(proof,dict) or not _receipt(proof):
                hold('ASSET_EDITORIAL_REVIEW_MISSING');continue
            if proof.get('status')=='RIGHTS_REVIEWED' and proof.get('permission') in RIGHTS and _hash(proof.get('rights_document_sha256')):
                continue  # Existing licensed/public-domain/original-created path still works.
            if proof.get('status')=='EDITORIAL_EXCEPTION_REVIEWED':
                # No licence, permission, ownership or rights document required here.
                # The owner knowingly elects this pathway; its merits remain legally unverified.
                text_fields=('source_url','attribution','transformative_context',
                             'amount_justification','market_effect_considered','jurisdiction_considered')
                if (proof.get('owner_opt_in') is True
                    and proof.get('legal_risk_acknowledged') is True
                    and proof.get('purpose') in EDITORIAL_PURPOSES
                    and _url(proof.get('source_url'))
                    and all(isinstance(proof.get(k),str) and 8<=len(proof[k].strip())<=2000 for k in text_fields[1:])
                    and proof.get('not_a_license_claim') is True
                    and proof.get('no_drm_bypass') is True):
                    result['editorial_exception_candidates'].append(asset_id)
                    continue
                hold('ASSET_EDITORIAL_EXCEPTION_RECORD_INCOMPLETE');continue
            hold('ASSET_EDITORIAL_REVIEW_MISSING')
    if not reasons:
        result['status']='REVIEW_READY_ONLY_NOT_RUNTIME_AUTHORIZED'
        result['review_ready']=True
    result['editorial_exception_candidates']=sorted(set(result['editorial_exception_candidates']))
    return result
