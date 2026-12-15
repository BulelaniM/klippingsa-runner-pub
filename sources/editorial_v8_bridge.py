"""V8 opt-in, fail-closed storyboard policy for *native* source_story voiceover EDLs.

Pure functions; never fetches media, makes rights assertions, starts a renderer or
changes production. Expects the caller to apply existing rights_guardian checks.
The policy only chooses existing source-linked media with positive case provenance.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import hashlib
import json
import math
from typing import Mapping


class EditorialV8Hold(ValueError):
    """Do not emit a documentary EDL when the evidence picture track is inadequate."""


# Only explicit reviewed provenance can establish that a shot depicts the case.
# V7's generic Ferrari SF90 model images do NOT satisfy this evidence tier.
CASE_BASIS = frozenset({
    'case_specific_verified', 'specific_case_photo_verified',
    'original_document_verified', 'case_specific_video_verified',
    'source_document_verified', 'court_record_verified',
})
ILLUSTRATIVE_BASIS = frozenset({
    'licensed_model_context_not_specific_seized_vehicle',
    'related_article_context', 'illustrative_stock', 'generic_context',
})
ALLOWED_DOCUMENT_ASSET_TYPES = frozenset({'source_document', 'verified_document', 'court_record', 'source_image'})


def _id(shot):
    asset = shot.get('original_asset') or {}
    return str(asset.get('sha256') or shot.get('asset_sha256') or '').strip().lower()


def _linked(beat,asset):
    source_match = bool(set(beat.get('source_ids') or ()) & set(asset.get('source_ids') or ()))
    claim_match = bool(set(beat.get('claim_ids') or ()) & set(asset.get('claim_ids') or ()))
    return source_match or claim_match


def _eligible(beat,shot):
    a = shot.get('original_asset') or {}
    if not _id(shot) or not a.get('sha256'):
        return False
    if a.get('kind') != 'video' and a.get('asset_type') not in ('source_image',*ALLOWED_DOCUMENT_ASSET_TYPES):
        return False
    # For a documentary, each shot must be connected to a reviewed story source/claim.
    return _linked(beat,a)


def _category(shot):
    a = shot['original_asset']
    basis = str(a.get('visual_basis') or '').lower()
    if basis in ILLUSTRATIVE_BASIS:
        return 'illustrative'
    if basis in CASE_BASIS and a.get('source_page') and a.get('sha256') and (a.get('source_ids') or a.get('claim_ids')):
        if a.get('asset_type') in ('source_document','verified_document','court_record'):
            return 'document'
        return 'case_evidence'
    # A case photo is NEVER inferred from a generic source_image/video type.
    return 'unverified_context'


def _score(beat,shot,used,last,beat_index):
    a = shot['original_asset']
    source_hits = len(set(beat.get('source_ids') or ()) & set(a.get('source_ids') or ()))
    claim_hits = len(set(beat.get('claim_ids') or ()) & set(a.get('claim_ids') or ()))
    category = _category(shot)
    kind_weight = {'case_evidence':400,'document':360,'illustrative':40,'unverified_context':0}[category]
    key = _id(shot)
    return (kind_weight + 80*min(claim_hits,3) + 65*min(source_hits,3)
            - 120*used[key] - (180 if key == last else 0))


@dataclass
class V8StoryPolicy:
    dossier: Mapping
    max_diagram_chapters: int = field(init=False)
    usage: Counter = field(default_factory=Counter)
    last_hash: str | None = None
    previous_beat_index: dict = field(default_factory=dict)
    diagrams_used: int = 0
    receipts: list = field(default_factory=list)

    def __post_init__(self):
        beats = self.dossier.get('beats') or []
        if not self.dossier.get('narrative_version') or len(beats) < 4:
            raise EditorialV8Hold('V8_REQUIRES_REVIEWED_LONGFORM_NARRATIVE_WITH_FOUR_BEATS')
        if not self.dossier.get('editorial_v8_native_enabled') is True:
            raise EditorialV8Hold('V8_NOT_EXPLICITLY_ENABLED_FOR_THIS_DOSSIER')
        # Opt-in diagrams per beat, with an absolute story-wide reveal budget.
        self.max_diagram_chapters = min(2, max(1, len(beats)//4))

    def select(self,beat,visuals,beat_index):
        real = []
        seen = set()
        for shot in visuals:
            if not _eligible(beat,shot):
                continue
            key = _id(shot)
            if key not in seen:
                real.append(shot);seen.add(key)
        verified = [x for x in real if _category(x) in ('document','case_evidence')]
        # One evidence asset + two further genuinely distinct source-bound assets
        # per beat; never invent a document, photograph, transcript or license.
        if not verified:
            raise EditorialV8Hold('V8_CASE_SPECIFIC_SOURCE_EVIDENCE_MISSING beat='+str(beat.get('beat_id')))
        if len(real) < 3:
            raise EditorialV8Hold('V8_THREE_DISTINCT_SOURCE_LINKED_MEDIA_REQUIRED beat='+str(beat.get('beat_id')))
        ranked = sorted(real,key=lambda x:(-_score(beat,x,self.usage,self.last_hash,beat_index),_id(x)))
        chosen = []
        for shot in ranked:
            key=_id(shot)
            cat=_category(shot)
            # Avoid repeating contextual images within the same 90-second
            # approximate chapter window, and never >2 times story-wide.
            if self.usage[key] >= (1 if cat in ('illustrative','unverified_context') else 2):
                continue
            if key in self.previous_beat_index and beat_index-self.previous_beat_index[key]<5:
                continue
            chosen.append(shot)
            if len(chosen)==3:
                break
        if len(chosen)<3:
            raise EditorialV8Hold('V8_SOURCE_MEDIA_DIVERSITY_HOLD beat='+str(beat.get('beat_id')))
        if not any(_category(x) in ('document','case_evidence') for x in chosen):
            raise EditorialV8Hold('V8_CASE_EVIDENCE_REUSED_TOO_SOON beat='+str(beat.get('beat_id')))

        diagram = [v for v in visuals if (v.get('original_asset') or {}).get('graphic_metadata',{}).get('explanatory_diagram') is True]
        diagram_requested = beat.get('v8_reviewed_diagram_needed') is True
        if diagram_requested:
            if self.diagrams_used >= self.max_diagram_chapters:
                raise EditorialV8Hold('V8_REVIEWED_DIAGRAM_BUDGET_EXCEEDED')
            if len(diagram)!=3 or len({_id(x) for x in diagram})!=3:
                raise EditorialV8Hold('V8_THREE_DISTINCT_REVIEWED_DIAGRAM_STAGES_REQUIRED')
            self.diagrams_used+=1
        # EDL shot fields reflect what the existing renderer already consumes.
        # Extra receipt data is for offline audit and makes no motion claim.
        new=[]
        for shot in chosen:
            clone=dict(shot)
            key=_id(shot)
            clone['framing_variant'] = self.usage[key]%3
            new.append(clone)
            self.usage[key]+=1
            self.previous_beat_index[key]=beat_index
        self.last_hash=_id(chosen[-1])
        if diagram_requested:
            new.extend(dict(x) for x in diagram)
        self.receipts.append({
            'beat_id':beat.get('beat_id'),'chosen_sha256':[_id(x) for x in chosen],
            'evidence_sha256':[_id(x) for x in chosen if _category(x) in ('document','case_evidence')],
            'diagram_stage_count':3 if diagram_requested else 0,
            'media_categories':[_category(x) for x in chosen],
            'requires_motion_consumption_proof':True,
        })
        return new,self.last_hash

    def finalize(self):
        n=len(self.dossier.get('beats') or ())
        if len(self.receipts)!=n:
            raise EditorialV8Hold('V8_INCOMPLETE_STORYBOARD')
        if self.diagrams_used>self.max_diagram_chapters:
            raise EditorialV8Hold('V8_DIAGRAM_STORY_BUDGET_EXCEEDED')
        if any(not row['evidence_sha256'] for row in self.receipts):
            raise EditorialV8Hold('V8_NO_EVIDENCE_IN_CHAPTER')
        return {
            'version':'V8','status':'NATIVE_STORYBOARD_POLICY_ONLY_NOT_RENDER_APPROVAL',
            'beats':self.receipts,'diagram_chapters':self.diagrams_used,
            'unique_media':len(self.usage),'usage':dict(sorted(self.usage.items())),
            'motion_verified':False,'case_rights_verified_by_v8':False,
            'native_controller_render_verified':False,
        }
