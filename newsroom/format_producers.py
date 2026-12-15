"""Small opt-in EDL producers for the existing five-tier renderer.

No discovery, model, TTS, download or upload occurs here. Source verification and
reuse permission are inputs, never inferred from a public URL or an edit effect.
"""
import copy
import pathlib
import re
from newsroom.common import file_sha, scoped, write_json, digest, finite


def _sentences(rows):
    """Caption rows are [start, end, text]. Keep whole punctuation-ended thoughts."""
    result, group, previous, recovering = [], [], None, False
    for row in rows:
        start, end = finite(row[0]), finite(row[1])
        text = str(row[2]).strip()
        if end <= start or not text or (previous is not None and start < previous):
            raise ValueError('ORDERED_NONOVERLAPPING_TRANSCRIPT_REQUIRED')
        if group and start - group[-1][1] > 2:
            group = []  # an unfinished thought cannot cross an unexplained gap
            recovering = True
        ends = bool(re.search(r'[.!?][\"\u201d\u2019\']?$', text)) and not re.search(r'(?:\.{3,}|…+)[\"\u201d\u2019\']?$',text)
        if recovering:
            if ends:recovering=False
            previous=end
            continue
        group.append((start, end, text))
        if ends:
            result.append((group[0][0], end, ' '.join(r[2] for r in group)))
            group = []
        previous = end
    return result


def _hook_score(sentence):
    """Rank clear, self-contained opening lines for a source-audio excerpt."""
    text=str(sentence).strip()
    words=re.findall(r"[\w']+",text.casefold())
    if not words:return -100
    score=0
    if text.endswith('?'):score+=2
    if re.search(r'\b(?:today|now|here|listen|look|watch|remember|imagine|finally|first)\b',text,re.I):score+=1
    if re.search(r'\b(?:because|but|however|actually|the truth|what happened|the reason|i was|i am|we were|we are)\b',text,re.I):score+=2
    if re.search(r'\b\d+(?:\.\d+)?\b',text):score+=1
    if len(words)>=7:score+=1
    if len(words)>34:score-=2
    # Do not open on a dangling reference that assumes a preceding sentence.
    if words[0] in {'and','but','so','because','then','this','that','it','they','he','she','which','who'}:score-=4
    if re.match(r'^(?:um+|uh+|you know|like)\b',text,re.I):score-=2
    return score


_PROMOTIONAL_AUDIO = re.compile(
    r"\b(?:subscrib\w*|notification bell|turn on notifications|hit the bell|like and subscribe|"
    r"follow (?:us|me)|sponsored (?:by|content)|paid promotion|promo code|discount code|"
    r"limited[- ]time offer|use (?:my )?(?:code|link)|brought to you by|partnered with)\b", re.I)


def podcast_montage(spec, sources, caption_map, *, context, root=None):
    """Select a hook-led, complete, contiguous source-audio passage.

    Shorts stay inside the source-only 20–45 second recipe contract; long outputs
    target eight minutes (420–480 seconds). Sentence bounds, source rights and
    the actual available transcript limit the result. Nothing is narrated,
    duplicated, looped, or padded.
    """
    from rights_guardian import require_permitted
    if type(spec.get('tier')) is not int or spec['tier'] not in range(1, 6):
        raise ValueError('ORIGINAL_TIER_REQUIRED')
    short = spec.get('profile') == 'short'
    target = finite(spec.get('target_seconds', 40 if short else 480), 20 if short else 240, 45 if short else 720)
    choices = []
    for source in sources:
        try:
            require_permitted(source, context, root=root)
        except ValueError:
            continue
        if not all(source.get(k) for k in ('id', 'speaker', 'source_date', 'source_page')):
            continue
        if short and source.get('whole_original_short') is True:
            duration=finite(source.get('source_duration'),20,45)
            text=' '.join(str(r[2]) for r in caption_map.get(source['id'],[]))
            if text and not _PROMOTIONAL_AUDIO.search(text):
                choices.append(((_hook_score(text), 1, duration/target, duration),str(source['id']),0,source,[(0,duration,text)]))
            continue
        rows=caption_map.get(source['id'], [])
        windows=(source.get('editorial_selection_windows') or {}).get('short' if short else 'long',[])
        exclusions=source.get('source_exclusions',[])
        rows=[r for r in rows if
              (not windows or any(float(r[0])>=float(w['start']) and float(r[1])<=float(w['end']) for w in windows))
              and not any(float(r[0])<float(w['end']) and float(r[1])>float(w['start']) for w in exclusions)]
        sentences = _sentences(rows)
        for index, first in enumerate(sentences):
            if _PROMOTIONAL_AUDIO.search(first[2]):
                continue
            selected, end = [], first[0]
            for row in sentences[index:]:
                # Advertising and creator CTAs are hard source boundaries. A
                # continuous excerpt may end before one, or start after it, but
                # it can never include or splice out the promotional segment.
                if _PROMOTIONAL_AUDIO.search(row[2]):
                    break
                if row[0] - end > 2 or row[1] - first[0] > target:
                    break
                selected.append(row)
                end = row[1]
            duration = end - first[0]
            minimum = finite(spec.get('minimum_seconds',20 if short else 240),
                             20 if short else 240,45 if short else 720)
            if selected and duration >= minimum:
                # Prefer a strong, independently understandable opening, then
                # use as much continuous source context as the target allows.
                hook=_hook_score(selected[0][2])
                context_score=min(2,len(selected))
                if spec.get('require_strong_hook') and hook<1:
                    continue
                fullness=duration/target
                score=(hook,context_score,fullness,duration)
                choices.append((score, str(source['id']), first[0], source, selected))
    if not choices:
        raise ValueError('INSUFFICIENT_PERMITTED_COMPLETE_SENTENCE_COVERAGE')
    _, _, _, source, selected = sorted(choices, key=lambda r: (-r[0][0],-r[0][1],-r[0][2],-r[0][3],r[1],r[2]))[0]
    result = copy.deepcopy(spec)
    result['opening_hook_score']=_hook_score(selected[0][2])
    result['selected_sentence_count']=len(selected)
    result.update(editorial_recipe='short_clip' if short else 'podcast_receipts', voiceover=False,
                  source_audio_only=True,narration_required=False,
                  montage_selection='hook_ranked_permitted_contiguous_transcript_spine',
                  items=[{'k': 'clip', 'vid': source['id'], 's': selected[0][0], 'e': selected[-1][1],
                          'transcript_excerpt': ' '.join(r[2] for r in selected),
                          'speaker': source['speaker'], 'source_date': source['source_date'],
                          'source_url': source['source_page'], 'sentence_boundaries_verified': True,
                          'montage_spine': True,
                          'source_permission':copy.deepcopy(source),
                          'rights_context':context,
                          'chapter': 'Source conversation', 'reaction': False, 'effect': 'none'}])
    if source.get('whole_original_short'):
        result['target_seconds']=selected[-1][1]
        result['montage_selection']='entire_original_short_upload_not_sentence_verification'
        result['items'][0].update(full_original_upload=True,sentence_boundaries_verified=False,
            transcript_basis=source.get('caption_basis','platform_captions_unverified_words'),
            overlay_text='SOURCE CLIP - CLAIMS NOT INDEPENDENTLY VERIFIED')
    return result


def verify_montage_source(item, path, *, root=None):
    from rights_guardian import require_permitted
    source=item.get('source_permission',{})
    require_permitted(source,item.get('rights_context'),root=root)
    if file_sha(path)!=source.get('sha256'):
        raise ValueError('PODCAST_SOURCE_HASH_CHANGED')


def source_card(root, directory, *, title, text, label, sources, channel, kind, anchor=''):
    """Original graphics; the full source URL and anchors remain in the sidecar."""
    from PIL import Image, ImageDraw
    from tactile_compositor import PALETTES, _text
    from visual_qa import check_graphic
    if kind not in {'long', 'short'} or channel not in PALETTES or not sources:
        raise ValueError('SOURCE_GRAPHIC_CONTEXT_REQUIRED')
    size = (1920, 1080) if kind == 'long' else (1080, 1920)
    palette = PALETTES[channel]
    image = Image.new('RGB', size, palette['paper'])
    draw = ImageDraw.Draw(image)
    width, height = size
    margin = 100 if kind == 'long' else 80
    boxes = []
    draw.rectangle((margin, 110, width-margin, 124), fill=palette['accent'])
    _text(draw, 'ORIGINAL SOURCE GRAPHIC', (margin, 150, width-2*margin, 90), 30, palette['accent'], boxes, bold=True)
    _text(draw, title, (margin, 245, width-2*margin, 155), 48, palette['ink'], boxes, bold=True)
    _text(draw, label, (margin, 410, width-2*margin, 110), 30, palette['accent'], boxes, bold=True)
    _text(draw, text, (margin, 540, width-2*margin, height-840), 44, palette['ink'], boxes)
    from urllib.parse import urlsplit
    source_label = 'SOURCE: ' + ', '.join(dict.fromkeys(urlsplit(s).netloc for s in sources))
    _text(draw, source_label + (' | ' + anchor if anchor else ''),
          (margin, height-270, width-2*margin, 100), 26, palette['ink'], boxes)
    meta = {'dimensions': list(size), 'safe_zone': [margin, 130, width-margin, height-160],
            'text_boxes': boxes, 'source_urls': sources, 'uncertainty_labels': [label],
            'anchor': anchor, 'text': text, 'not_an_article_screenshot': True, 'channel': channel}
    directory = scoped(root, directory)
    path = directory / ('source_' + digest([title, text, label, sources, channel, kind, anchor])[:24] + '.png')
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)
    qa = check_graphic(path, meta)
    if qa['status'] == 'HOLD':
        raise ValueError('SOURCE_GRAPHIC_LAYOUT_HOLD')
    meta.update(sha256=file_sha(path), qa=qa)
    write_json(path.with_suffix('.json'), meta)
    return {'asset_path': str(path), 'asset_sha256': meta['sha256'], 'media_type': 'photo',
            'visual_role': 'source_evidence', 'source_urls': sources, 'metadata_path': str(path.with_suffix('.json')),
            'metadata_sha256':file_sha(path.with_suffix('.json'))}


def documentary_format(root, spec, manifest):
    """Adapt validated incident/legal evidence to existing voiceover/photo items.

    Synthesis remains in the existing channel-specific voice path. A generated
    plan is not a completed documentary; actual audio/render/QA are still needed.
    """
    data = manifest.get('format_data')
    if not data or data.get('status') == 'HOLD':
        raise ValueError('VERIFIED_SOURCE_FORMAT_REQUIRED')
    if spec.get('tier') not in {3, 4, 5} or spec.get('profile', 'long') != 'long':
        raise ValueError('EXISTING_LONG_TIER_REQUIRED')
    channel = manifest['channel_id']
    ledger = manifest['ledger']
    kind = spec.get('profile', 'long')
    rows = []
    fmt = data['editorial_format']
    if fmt == 'incident_reconstruction':
        if channel != 'cold_joburg':
            raise ValueError('FORMAT_CHANNEL_MISMATCH')
        ids = list(dict.fromkeys(cid for act in data['acts'] for cid in act['claim_ids']))
        urls = list(dict.fromkeys(s['url'] for cid in ids for s in ledger['claims'][cid]['sources']))
        for cid in ids:
            claim = ledger['claims'][cid]
            text = claim['text']
            label = claim['display_label']
            attribution = claim.get('primary_attribution_entity') or 'the linked source'
            rows.append(('What the source reports', text, label, urls,
                         f'{label.replace("_", " ")}. According to {attribution}, the source reports: {text}', cid, ''))
        uncertainty = '; '.join(data['uncertainty_labels']) or 'Only source-verified details are shown.'
        rows.append(('Timeline and context', uncertainty, 'SOURCE LIMITS', urls, uncertainty, None, ''))
        outcome = 'Investigation or case status pending or unknown. No conviction or final outcome is inferred.'
        rows.append(('Case status', outcome, 'PENDING OR UNKNOWN', urls, outcome, None, ''))
    elif fmt in {'legal_case_explainer', 'statute_explainer'}:
        if channel != 'the_paper_trail':
            raise ValueError('FORMAT_CHANNEL_MISMATCH')
        for document in data['documents']:
            if document['verification_status'] != 'VERIFIED_OFFLINE':
                continue
            anchor = '; '.join(document.get('page_paragraph_refs', [])) or document.get('section', '')
            label = 'DOCUMENT EXTRACT: ' + document['kind'].replace('_', ' ').upper()
            if document['kind'] in {'pleading', 'filed_evidence'}:
                label += ' | ALLEGATION / EVIDENCE, NOT A FINDING'
            title = document.get('act_title') or document.get('court_or_body') or 'Primary document'
            text = '“' + document['quoted_text'] + '”'
            version = document.get('version_as_of') or document.get('judgment_date') or 'date unverified'
            rows.append((title, text, label, [document['public_primary_source_url']],
                         f'The {document["kind"].replace("_", " ")} dated {version} states: {document["quoted_text"]} '
                         'This quotation does not establish any wider claim or outcome.', document['claim_id'], anchor + ' | ' + version))
        for scenario in data['scenarios']:
            text = 'If ' + str(scenario['explicit_if_conditions']) + ': ' + scenario['what_might_happen']
            rows.append(('Conditional possibilities', text, 'POSSIBLE / UNCERTAIN — NOT A FINDING',
                         [scenario['legal_basis']], scenario['narration_hedge'] + ' ' + text, None, ''))
    else:
        raise ValueError('SOURCE_FORMAT_UNSUPPORTED')
    if not rows:
        raise ValueError('SOURCE_FORMAT_EMPTY')
    result = copy.deepcopy(spec)
    result['items'] = []
    result['research_urls'] = list(dict.fromkeys(url for row in rows for url in row[3]))
    result['description'] = '\n'.join([spec.get('description', ''), 'Source-led ' + fmt,
                                       *result['research_urls'], 'Evidence status and unresolved questions are preserved.']).strip()
    for title, text, label, urls, narration, cid, anchor in rows:
        visual = source_card(root, pathlib.Path(manifest['directory']) / 'format_cards', title=title,
                             text=text, label=label, sources=urls, channel=channel, kind=kind, anchor=anchor)
        result['items'].append({'k': 'voiceover', 'chapter': title, 'narration': narration,
                                'visuals': [visual], 'claim_ids': [cid] if cid else [],
                                'estimated_seconds': max(4, len(narration.split()) / 2.3),
                                'source_format': fmt, 'uncertainty_label': label})
    result.update(voiceover=True, source_format_adapter=fmt, editorial_recipe=None,
                  generated_source_format=True, requires_actual_voice_and_full_render_qa=True)
    return result


def verify_source_visuals(root, item, config):
    """Fail before TTS if an opt-in source graphic was replaced or crossed channels."""
    fmt=item.get('source_format')
    if fmt=='channel_outro':
        from outro_narration import validate
        validate(item,config)
        return
    if fmt=='original_source_graphics':
        if config.get('ENABLE_CLAIM_LEDGER') is not True or config.get('ENABLE_TACTILE_COMPOSITOR') is not True:
            raise ValueError('ORIGINAL_GRAPHICS_OPT_IN_REQUIRED')
        import json
        from rights_guardian import require_permitted
        if not item.get('visuals'):raise ValueError('ORIGINAL_GRAPHICS_REQUIRED')
        dossier_path=scoped(root,'dossiers/'+item['dossier_id']+'.json')
        dossier=json.loads(dossier_path.read_text()) if dossier_path.is_file() else {}
        story_claims=None
        if dossier.get('story_research_version')==2:
            from sources.story_production import assert_selected
            from sources.opportunities import validate_beats
            from sources.claim_assessment import channel_eligible
            assert_selected(dossier)
            story_claims={c['claim_id']:c for c in dossier['claims']}
            cut=item.get('short_cut_receipt')
            if cut:
                # Shorts may use a re-cut only when every selected sentence is
                # verbatim, complete, source-reviewed text and its claim IDs
                # match the exact source beats. This keeps the full-voiceover
                # equality rule for every ordinary documentary beat.
                from sources.story_identity import sentences as split_sentences
                from cut_scorer import sentence_completeness
                sentence_rows=list(cut.get('sentences') or [])
                beat_ids=list(item.get('source_beat_ids') or [])
                source_beats=[b for b in dossier['beats'] if b['beat_id'] in beat_ids]
                mapped={cid for b in source_beats for cid in b.get('claim_ids',[])}
                spoken=split_sentences(item.get('narration',''))
                norm=lambda value:' '.join(str(value or '').split()).casefold()
                if (cut.get('basis')!='WHOLE_SOURCE_REVIEWED_SENTENCES' or not sentence_rows or
                        not beat_ids or len(source_beats)!=len(set(beat_ids)) or
                        norm(' '.join(sentence_rows))!=norm(item.get('narration','')) or
                        [norm(x) for x in spoken]!=[norm(x) for x in sentence_rows] or
                        not set(item.get('claim_ids',[]))<=mapped):
                    raise ValueError('ORIGINAL_GRAPHIC_SHORT_CUT_RECEIPT_INVALID')
                matched=set()
                for sentence in sentence_rows:
                    if not sentence_completeness(sentence)[0]:
                        raise ValueError('ORIGINAL_GRAPHIC_SHORT_SENTENCE_INCOMPLETE')
                    found={cid for cid in item.get('claim_ids',[])
                           if norm(sentence) in norm(story_claims.get(cid,{}).get('text',''))}
                    if not found:raise ValueError('ORIGINAL_GRAPHIC_SHORT_SENTENCE_UNSUPPORTED')
                    matched.update(found)
                if matched!=set(item.get('claim_ids',[])):
                    raise ValueError('ORIGINAL_GRAPHIC_SHORT_CLAIM_MAPPING_MISMATCH')
            else:
                beat=next((b for b in dossier['beats'] if b['beat_id']==item['beat_id']),None)
                if not beat or beat['claim_ids']!=item['claim_ids']:
                    raise ValueError('ORIGINAL_GRAPHIC_STORY_LEDGER_MISMATCH')
                if item['narration']!=beat['text']:
                    raise ValueError('ORIGINAL_GRAPHIC_NARRATION_MISMATCH')
            if (dossier['target_channel']!=config.get('editorial_channel') or
                    validate_beats(dossier,dossier['beats'],dossier['media_assets'])['status']!='PASS' or
                    not channel_eligible(dossier['claims'],dossier['target_channel'])[0]):
                raise ValueError('ORIGINAL_GRAPHIC_STORY_LEDGER_MISMATCH')
        for visual in item['visuals']:
            asset=visual['original_asset'];require_permitted(asset,item['dossier_id'],root=root)
            if file_sha(scoped(root,visual['asset_path']))!=asset['sha256'] or asset['sha256']!=visual['asset_sha256']:
                raise ValueError('ORIGINAL_GRAPHIC_VISUAL_HASH_CHANGED')
            if asset.get('asset_type')=='evidence_card':
                proof=json.loads(scoped(root,asset['rights_evidence']['creation_path']).read_text())
                body=proof['body']
                if body['beat_id']!=item['beat_id'] or body['claim_ids']!=item['claim_ids'] or body['text']!=item['narration']:
                    raise ValueError('EVIDENCE_CARD_BEAT_MISMATCH')
                continue
            if asset.get('asset_type') in {'source_image','source_video'}:
                if asset.get('editorial_channel')!=config.get('editorial_channel'):raise ValueError('SOURCE_VISUAL_CHANNEL_MISMATCH')
                if asset.get('kind')=='video' or asset.get('visual_basis') in {
                        'related_article_context','licensed_model_context_not_specific_seized_vehicle','licensed_historical_context'}:
                    if visual.get('visual_role')!='illustrative_stock':raise ValueError('CONTEXT_FOOTAGE_LABEL_REQUIRED')
                elif not set(asset.get('source_ids',[])) & set(item['research_refs']):raise ValueError('SOURCE_PHOTOGRAPH_BEAT_MISMATCH')
                continue
            proof=json.loads(scoped(root,asset['rights_evidence']['creation_path']).read_text())
            ledger=json.loads(scoped(root,proof['ledger_path']).read_text())
            visual_beat=proof['effect']['beat_id']
            cut=item.get('short_cut_receipt')
            allowed_beats=set(item.get('source_beat_ids') or []) if cut else {item.get('beat_id')}
            if proof['channel']!=config.get('editorial_channel') or visual_beat not in allowed_beats:
                raise ValueError('ORIGINAL_GRAPHIC_CHANNEL_OR_BEAT_MISMATCH')
            expected=' '.join(ledger['claims'][cid]['text'] for cid in item['claim_ids'])
            if story_claims is not None:
                ledger_claim_ids=ledger['beats'][visual_beat]['claim_ids']
                dossier_beat=next((b for b in dossier['beats'] if b['beat_id']==visual_beat),None)
                claim_map_invalid=(ledger_claim_ids!=item['claim_ids'] if not cut else
                    not dossier_beat or ledger_claim_ids!=dossier_beat['claim_ids'] or
                    not set(ledger_claim_ids)<=set(item['claim_ids']))
                if claim_map_invalid or any(
                    ledger['claims'][cid]['text']!=story_claims[cid]['text'] or
                    ledger['claims'][cid]['status']!=story_claims[cid]['state'] or
                    set(ledger['claims'][cid]['source_ids'])!=set(story_claims[cid]['source_ids'])
                    for cid in ledger_claim_ids):
                    raise ValueError('ORIGINAL_GRAPHIC_STORY_LEDGER_MISMATCH')
                # Story V2 adds required attribution, allegation qualifiers and
                # responses. Validate exact narration for ordinary full beats.
                # A verified Short cut has already been checked sentence-by-
                # sentence above; its diagrams remain claim-linked to their
                # respective source beats and do not have to duplicate the
                # shortened spoken narration.
                expected=None if cut else beat['text']
            if expected is not None and expected!=item['narration']:
                raise ValueError('ORIGINAL_GRAPHIC_NARRATION_MISMATCH')
        return
    if fmt:
        flag={'incident_reconstruction':'ENABLE_INCIDENT_RECONSTRUCTION',
              'legal_case_explainer':'ENABLE_LEGAL_EXPLAINER','statute_explainer':'ENABLE_STATUTE_EXPLAINER'}.get(fmt)
        if not flag or config.get(flag) is not True or config.get('ENABLE_CLAIM_LEDGER') is not True:
            raise ValueError('SOURCE_FORMAT_OPT_IN_REQUIRED')
        if not item.get('visuals') or any(v.get('visual_role')!='source_evidence' for v in item['visuals']):
            raise ValueError('SOURCE_FORMAT_GRAPHICS_REQUIRED')
    for visual in item.get('visuals', []):
        if visual.get('visual_role') != 'source_evidence':
            continue
        fmt = item.get('source_format')
        flag = {'incident_reconstruction': 'ENABLE_INCIDENT_RECONSTRUCTION',
                'legal_case_explainer': 'ENABLE_LEGAL_EXPLAINER',
                'statute_explainer': 'ENABLE_STATUTE_EXPLAINER'}.get(fmt)
        if not flag or config.get(flag) is not True or config.get('ENABLE_CLAIM_LEDGER') is not True:
            raise ValueError('SOURCE_FORMAT_OPT_IN_REQUIRED')
        path = scoped(root, visual['asset_path'])
        if file_sha(path) != visual.get('asset_sha256'):
            raise ValueError('SOURCE_GRAPHIC_HASH_CHANGED')
        metadata_path=scoped(root,visual['metadata_path'])
        if file_sha(metadata_path)!=visual.get('metadata_sha256'):
            raise ValueError('SOURCE_GRAPHIC_METADATA_CHANGED')
        import json
        from editorial_registry import channel_key
        metadata=json.loads(metadata_path.read_text(encoding='utf-8'))
        if metadata['channel']!=channel_key(config.get('editorial_channel','klippingsa')):
            raise ValueError('SOURCE_GRAPHIC_CHANNEL_MISMATCH')

