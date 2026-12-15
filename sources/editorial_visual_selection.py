"""Pure, read-only editorial shot selection for original-source documentaries.

No media acquisition, no licensing inference, no network, no quota calls.
The caller MUST validate source rights and the reviewed diagram receipts.
"""
from collections import Counter
from pathlib import PurePath


class VisualSelectionHold(ValueError):
    """Existing documentary assets are inadequate; acquire/research, don't loop."""


def identity(visual):
    asset = visual.get('original_asset') or {}
    return str(asset.get('sha256') or visual.get('asset_sha256') or asset.get('id') or visual.get('asset_path') or '')


def is_actual_media(visual):
    asset = visual.get('original_asset') or {}
    return asset.get('kind') == 'video' or asset.get('asset_type') == 'source_image'


def is_reviewed_diagram(visual):
    asset = visual.get('original_asset') or {}
    return asset.get('graphic_metadata', {}).get('explanatory_diagram') is True


def _score(visual, beat, usage, last_identity):
    """Beat provenance outranks novelty. Novelty breaks equally supported ties."""
    asset = visual['original_asset']
    sources = set(asset.get('source_ids') or [])
    claims = set(asset.get('claim_ids') or [])
    hit_sources = len(sources.intersection(beat.get('source_ids') or []))
    hit_claims = len(claims.intersection(beat.get('claim_ids') or []))
    key = identity(visual)
    return (100 * bool(hit_sources) + 90 * bool(hit_claims) +
            12 * min(hit_sources, 3) + 9 * min(hit_claims, 3) -
            35 * usage[key] - (45 if key == last_identity else 0))


def select_for_beat(beat, visuals, usage, last_identity, *, narrative=True):
    """Return chosen *copies*, changed usage, and last image hash.

    Diagram-bearing chapters get three verified progressive reveal frames and
    one appropriately credited image when that image is assigned to the beat.
    An image may be a local contextual photo used only in its relevant beat;
    the compiled documentary independently enforces a global real-media floor.
    Never invent source media or count diagrams as footage.

    Without a review-bound diagram plan, require three DISTINCT media assets.
    No automatic cycling of the same three images across a documentary.
    """
    if not narrative:
        return list(visuals), last_identity
    real = [v for v in visuals if is_actual_media(v)]
    diagram = [v for v in visuals if is_reviewed_diagram(v)]
    if diagram and len(diagram) != 3:
        raise VisualSelectionHold('REVIEWED_DIAGRAM_REVEAL_SEQUENCE_REQUIRED')
    if not real and diagram:
        # A beat may be carried by its three independently reviewed,
        # source-grounded diagrams when a contextual photograph is relevant
        # only to another chapter. The documentary-level plan still requires
        # real media and measures its minimum coverage globally.
        return list(diagram), last_identity
    if not real:
        raise VisualSelectionHold('REAL_STORY_VISUALS_REQUIRED_NO_CARD_ONLY_RENDER')
    unique = {}
    for v in real:
        key = identity(v)
        if key:
            unique.setdefault(key, v)
    ordered = sorted(unique.values(), key=lambda v: (-_score(v, beat, usage, last_identity), identity(v)))
    if not ordered:
        raise VisualSelectionHold('NO_VERIFIED_MEDIA_WITH_IDENTITY')
    if diagram:
        chosen = ordered[:1]
        if not chosen:
            raise VisualSelectionHold('NO_BEAT_RELEVANT_PHOTO')
    else:
        if len(ordered) < 3:
            raise VisualSelectionHold('DOCUMENTARY_MEDIA_VARIETY_RESEARCH_REQUIRED')
        chosen = ordered[:3]
    result = []
    for i, src in enumerate(chosen):
        key = identity(src)
        clone = dict(src)
        # This field is consumed only for actual video/image framing, and does
        # not grant permission or rewrite the real asset identity.
        clone['framing_variant'] = usage[key] % 3
        if clone.get('media_type') == 'video':
            duration = float(clone.get('duration_seconds') or 28)
            clone['s'] = min((usage[key] * 6.0), max(0., duration - 10.))
            clone['e'] = duration
        result.append(clone)
        usage[key] += 1
    result.extend(diagram)
    return result, identity(chosen[-1])


def check_story_usage(dossier, usage, *, has_diagrams):
    """Explicit exposure cap; more media research is preferable to repetition.

    Three usable contextual photographs over eight beats can appear at most
    three times each (8/3 ceiling). That is NOT 'eight different images'.
    The final editorial gate must still evaluate case-specific relevance.
    """
    if not dossier.get('narrative_version'):
        return
    nbeats = len(dossier.get('beats') or [])
    if nbeats < 4 or not usage:
        return
    unique = len(usage)
    if has_diagrams:
        ceiling = max(2, (nbeats + unique - 1) // unique)
        if max(usage.values()) > ceiling:
            raise VisualSelectionHold('DOCUMENTARY_MEDIA_REPETITION_OVER_CAP')
    elif max(usage.values()) > 2:
        raise VisualSelectionHold('DOCUMENTARY_REPEATED_PHOTO_POOL_REQUIRES_NEW_MEDIA')
