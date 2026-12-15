"""Conservative evidence dossiers. Heuristics never manufacture narration or receipts."""
from __future__ import annotations
import datetime as dt
import hashlib
import json
import ipaddress
import pathlib
import re
import urllib.parse

CLAIM_STATES = {'confirmed', 'reported', 'alleged', 'unverified'}
CREDIBLE_NEWS_DOMAINS = ('news24.com', 'iol.co.za', 'timeslive.co.za', 'dailymaverick.co.za',
                         'ewn.co.za', 'sabcnews.com')
WRITING_RULES = [
    'Attribute each claim to its linked source; a headline or social post is a lead, not proof.',
    'A police statement confirms what police said; arrest or charge does not establish guilt.',
    'Preserve allegation qualifiers, contradictions, denials and unresolved right of reply.',
    'Use only verified verbatim quotes of at most 25 words with the original source URL.',
    'Do not invent events, timestamps, quotations, people, visuals or missing context.',
    'Narration and documentary eligibility require the existing documentary evidence gates.',
]


def _utc():
    return dt.datetime.now(dt.timezone.utc).isoformat().replace('+00:00', 'Z')


def _id(value):
    if not re.fullmatch(r'[A-Za-z0-9_.-]{1,160}', str(value)) or value in {'.', '..'}:
        raise ValueError('invalid_topic_id')
    return str(value)


def _public_url(value):
    try:
        parsed = urllib.parse.urlsplit(str(value or ''))
        if parsed.scheme not in {'http', 'https'} or not parsed.hostname or parsed.username or parsed.password:
            return False
        if parsed.hostname in {'localhost'} or parsed.hostname.endswith(('.local', '.internal', '.localhost')):
            return False
        try:
            if not ipaddress.ip_address(parsed.hostname).is_global:
                return False
        except ValueError:
            pass
        if any(re.search(r'token|secret|password|api.?key|signature|authorization|credential|^auth$|^key$', key, re.I)
               for key, _ in urllib.parse.parse_qsl(parsed.query)):
            return False
        return not any(char in str(value) for char in ('\r', '\n', '\x00'))
    except ValueError:
        return False


def _clean(value, cap=2000):
    return ' '.join(value.split())[:cap] if isinstance(value,str) else ''


def _rows(value):
    return value if isinstance(value,list) else []


def _domain_in(url, domains):
    host = (urllib.parse.urlsplit(url).hostname or '').lower()
    return any(host == domain.lower() or host.endswith('.' + domain.lower()) for domain in domains)


def _family(item):
    text = ' '.join(str(item.get(key, '')) for key in ('syndication', 'wire_service', 'outlet', 'snippet')).lower()
    for wire in ('reuters', 'associated press', 'afp', 'bloomberg', 'sapa'):
        if wire in text:
            return 'wire:' + wire
    return str(item.get('corroboration_family') or item.get('independent_family') or
               urllib.parse.urlsplit(item.get('canonical_url') or item.get('url') or '').hostname or item.get('source') or 'unknown')


def _published(value):
    if not value:
        return None
    try:
        timestamp = dt.datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        if timestamp.tzinfo is None:
            return None
        return timestamp.astimezone(dt.timezone.utc).isoformat().replace('+00:00', 'Z')
    except (ValueError, TypeError):
        return None


def _entities(items):
    result = {}
    for item in items:
        for row in _rows(item.get('entities')):
            if not isinstance(row, dict) or not row.get('name'):
                continue
            name = _clean(row['name'], 120)
            key = name.casefold()
            result[key] = {'entity_id': 'E' + hashlib.sha256(key.encode()).hexdigest()[:10],
                           'name': name, 'type': row.get('type', 'object'),
                           'context': _clean(row.get('context'), 300),
                           'wikidata_id': row.get('wikidata_id'), 'context_id': row.get('context_id'),
                           'event_date': row.get('event_date'),
                           'public_status': row.get('public_status','unknown'),
                           'minor': row.get('minor') is True, 'identifiable_victim': row.get('identifiable_victim') is True,
                           'identity_verified': row.get('identity_verified') is True,
                           'source_url': item.get('canonical_url') or item.get('url'),
                           'discovery': 'source_metadata'}
        text = _clean(item.get('title')) + ' ' + _clean(item.get('snippet'))
        # Candidate extraction only. Capitalization cannot establish a person's identity.
        for name in re.findall(r'\b[A-Z][A-Za-zÀ-ÿ]+(?:\s+[A-Z][A-Za-zÀ-ÿ]+){1,3}\b', text):
            if name.casefold() in result:
                continue
            entity_type = 'organization' if any(word in name for word in ('Police', 'Department', 'Court', 'University', 'Council')) else 'subject'
            result[name.casefold()] = {'entity_id': 'E' + hashlib.sha256(name.casefold().encode()).hexdigest()[:10],
                                      'name': name, 'type': entity_type, 'identity_verified': False,
                                      'context': _clean(item.get('title'), 240),
                                      'source_url': item.get('canonical_url') or item.get('url'),
                                      'discovery': 'heuristic_candidate_needs_review'}
        patterns = {
            'organization': r'\b(?:SAPS|NPA|SANRAL|SABC|ANC|EFF|SARS|IEC)\b',
            'place': r'\b(?:Johannesburg|Pretoria|Durban|Cape Town|Soweto|Gauteng|Limpopo|Mpumalanga|KwaZulu-Natal|South Africa)\b',
            'sign': r'\b(?:road(?:side)? (?:sign|board)|street sign|billboard)\b',
            'building': r'\b(?:courthouse|police station|municipal building|event venue)\b',
            'vehicle': r'\b(?:minibus taxi|police vehicle|ambulance|truck|bus)\b',
            'device': r'\b(?:iPhone\s*\d+|smartphone|laptop|camera)\b',
            'document': r'\b(?:court (?:order|judgment|filing)|official statement|budget record|audit report)\b',
            'map': r'\b(?:route map|site map|map)\b', 'timeline': r'\b(?:timeline|chronology)\b',
        }
        for entity_type, pattern in patterns.items():
            for match in re.finditer(pattern, text, re.I if entity_type not in {'organization', 'place'} else 0):
                name = match.group(0)
                result.setdefault(name.casefold(), {'entity_id': 'E' + hashlib.sha256(name.casefold().encode()).hexdigest()[:10],
                                                    'name': name, 'type': entity_type, 'identity_verified': False,
                                                    'context': _clean(item.get('title'), 240),
                                                    'source_url': item.get('canonical_url') or item.get('url'),
                                                    'discovery': 'literal_source_term_needs_context_review'})
    priorities = {'person': 100, 'organization': 90, 'place': 85, 'landmark': 85, 'sign': 80,
                  'building': 80, 'vehicle': 75, 'device': 75, 'object': 70, 'document': 90,
                  'map': 65, 'timeline': 65, 'subject': 60}
    for row in result.values():
        row['visual_priority'] = priorities.get(row['type'], 60) + (10 if row['identity_verified'] else 0)
        row['usage_rule'] = 'Verify identity, context, date and rights before selecting an authentic subject image.'
    return sorted(result.values(), key=lambda row: (-row['visual_priority'], row['name'].casefold()))[:80]


def validate_dossier(dossier):
    required = {'topic_id', 'summary', 'sources', 'claims', 'timeline', 'entities', 'beats', 'risk_flags',
                'contradictions', 'quotes', 'writing_rules', 'degraded', 'version', 'corrections'}
    if not isinstance(dossier, dict) or not required.issubset(dossier):
        raise ValueError('invalid_dossier_schema')
    _id(dossier['topic_id'])
    if type(dossier['degraded']) is not bool or type(dossier['version']) is not int or dossier['version'] < 1:
        raise ValueError('invalid_dossier_version_or_status')
    if any(not isinstance(dossier[key], list) for key in ('sources', 'claims', 'timeline', 'entities', 'beats', 'quotes',
                                                         'risk_flags', 'contradictions', 'writing_rules', 'corrections')):
        raise ValueError('invalid_dossier_array')
    if any(not isinstance(row, dict) or not row.get('source_id') or not _public_url(row.get('url'))
           for row in dossier['sources']):
        raise ValueError('invalid_dossier_source')
    source_ids = {row['source_id'] for row in dossier['sources']}
    if len(source_ids) != len(dossier['sources']):
        raise ValueError('duplicate_source_reference')
    source_map = {row['source_id']: row for row in dossier['sources']}
    for claim in dossier['claims']:
        if claim.get('state') not in CLAIM_STATES or not claim.get('text') or not claim.get('source_ids'):
            raise ValueError('invalid_claim')
        if not set(claim['source_ids']) <= source_ids:
            raise ValueError('unresolved_claim_reference')
        if claim['state'] == 'confirmed' and not claim.get('confirmation_basis'):
            raise ValueError('confirmation_basis_required')
        if claim['state'] == 'confirmed':
            supported=False
            for sid in claim['source_ids']:
                source=source_map[sid]
                statement=source.get('primary_statement')
                expected=f"{source.get('outlet') or 'The linked primary source'} stated: {statement}"
                if (source.get('primary_source_verified') is True and source.get('verified_article_body') is True
                        and source.get('trust_basis')=='authoritative_exact_fetched_statement'
                        and isinstance(statement,str) and statement and statement in source.get('article_excerpt','')
                        and claim['text']==expected):
                    supported=True
            if not supported:
                raise ValueError('confirmed_statement_primary_proof_required')
    quote_words = {}
    for quote in dossier['quotes']:
        source = source_map.get(quote.get('source_id'), {})
        if len(quote.get('text', '').split()) > 25 or not quote.get('text'):
            raise ValueError('quote_word_limit')
        if not _public_url(quote.get('url')) or quote.get('url') != source.get('url') or quote['text'] not in source.get('article_excerpt', ''):
            raise ValueError('quote_not_verbatim')
        quote_words[quote['source_id']] = quote_words.get(quote['source_id'], 0) + len(quote['text'].split())
        if quote_words[quote['source_id']] > 25:
            raise ValueError('quote_source_word_limit')
    for entry in dossier['timeline']:
        if not _published(entry.get('at')) or not str(entry['at']).endswith('Z') or not set(entry.get('source_ids', [])) <= source_ids:
            raise ValueError('invalid_timeline_reference_or_timestamp')
    for beat in dossier['beats']:
        if not set(beat['source_ids']) <= source_ids:
            raise ValueError('unresolved_beat_reference')
    return dossier


def build_dossier(store, topic_id, *, items=None, fetch_articles=False, fetcher=None):
    """Save an auditable degraded dossier. No language-model request is made.

    Explicit article fetching additionally requires config article_fetch_enabled=true.
    Supplied source claims are faithfully scoped; heuristic grouping is not fact checking.
    """
    topic_id = _id(topic_id)
    topic = store.topic(topic_id) if hasattr(store, 'topic') else None
    items = list(store.items_for_topic(topic_id) if items is None else items)
    if not topic and not items:
        raise ValueError('topic_not_found')
    root = pathlib.Path(store.root)
    config = getattr(store, 'config', {})
    sources, claims, quotes, timeline, contradictions = [], [], [], [], []
    risk_flags = set()
    article_limit = min(8, max(0, int(config.get('max_articles', 8))))
    can_fetch = bool(fetch_articles and config.get('article_fetch_enabled', False))
    if can_fetch and fetcher is None:
        from .http_safe import SafeFetcher
        fetcher = SafeFetcher(root / 'work' / 'research_cache')
    valid_items = []
    seen = set()
    fetched = 0
    for item in items:
        url = item.get('canonical_url') or item.get('url')
        if not _public_url(url) or url in seen:
            continue
        seen.add(url)
        sid = f'R{len(sources)+1}'
        social = item.get('kind') in {'social', 'trend'}
        article = None
        if can_fetch and fetched < article_limit and not social:
            try:
                article = fetcher.fetch_article(url)
            except Exception as exc:
                article = {'status': 'unavailable', 'reason': type(exc).__name__, 'excerpt': ''}
            fetched += 1
        excerpt = (article or {}).get('excerpt', '')[:2000] if (article or {}).get('status')=='ok' else ''
        row = {'source_id': sid, 'url': url, 'title': _clean(item.get('title'), 500),
               'outlet': _clean(item.get('outlet') or item.get('source'), 160),
               'author': _clean(item.get('author'), 160), 'kind': item.get('kind', 'news'),
               'published_at': _published(item.get('published_at')), 'captured_at': item.get('fetched_at') or _utc(),
               'snippet': _clean(item.get('snippet')), 'article_excerpt': excerpt,
               'article_status': (article or {}).get('status', 'not_fetched'),
               'article_reason': (article or {}).get('reason'), 'corroboration_family': _family(item),
               'og_image_lead': (article or {}).get('og_image') if _public_url((article or {}).get('og_image')) else None,
               'rights_status': 'unknown', 'access': 'public_link', 'verified_article_body': bool(excerpt)}
        sources.append(row)
        valid_items.append(item)
        text = _clean(item.get('snippet') or item.get('title'), 1000)
        if not text:
            continue
        lower = text.casefold()
        alleged = any(token in lower for token in ('alleg', 'accus', 'claims that', 'claimed that'))
        named_accuser = _clean(item.get('named_accuser'), 160)
        authoritative = _domain_in(url, config.get('authoritative_primary_domains', ['gov.za']))
        credible = _domain_in(url, config.get('credible_news_domains', CREDIBLE_NEWS_DOMAINS))
        primary = (not social and item.get('kind', 'news') == 'news' and authoritative
                   and item.get('primary_source') is True and item.get('primary_scope') == 'source_statement'
                   and bool(excerpt) and text in excerpt)
        row['trust_basis'] = 'authoritative_exact_fetched_statement' if primary else ('configured_credible_news_domain' if credible else 'unverified_source')
        row['primary_source_verified']=primary
        row['primary_statement']=text if primary else None
        if primary:
            state = 'confirmed'
            claim_text = f"{row['outlet'] or 'The linked primary source'} stated: {text}"
            basis = 'Precisely scoped source statement, not proof of the underlying allegation.'
        elif alleged and named_accuser:
            state, claim_text, basis = 'alleged', text, None
        elif social or not credible:
            state, claim_text, basis = 'unverified', text, None
        else:
            state, claim_text, basis = 'reported', text, None
        claim = {'claim_id': f'C{len(claims)+1}', 'text': claim_text, 'state': state,
                 'source_ids': [sid], 'attribution': row['outlet'], 'named_accuser': named_accuser or None,
                 'confirmation_basis': basis, 'independent_families': [row['corroboration_family']],
                 'right_of_reply': {'status': ('response_recorded' if item.get('right_of_reply') else 'not_documented') if alleged else 'not_applicable',
                                    'response': _clean(item.get('right_of_reply'), 1000) or None}}
        claims.append(claim)
        if row['published_at']:
            timeline.append({'at': row['published_at'], 'event': claim_text, 'claim_id': claim['claim_id'],
                             'source_ids': [sid], 'timestamp_basis': 'source_publication_time'})
        used_quote_words = 0
        for quote_value in _rows(item.get('quotes')):
            quoted = quote_value.get('text', '') if isinstance(quote_value, dict) else str(quote_value)
            # Do not truncate a longer quotation and present the edit as verbatim.
            if quoted and used_quote_words + len(quoted.split()) <= 25 and quoted in excerpt:
                quotes.append({'text': quoted, 'url': url, 'source_id': sid, 'verified_substring': True})
                used_quote_words += len(quoted.split())
        for contradiction in _rows(item.get('contradictions')):
            contradictions.append({'text': _clean(contradiction), 'source_ids': [sid], 'status': 'reported_requires_review'})
        for token, flag in [('minor', 'minors'), ('child', 'minors'), ('victim', 'identifiable_victims'),
                            ('graphic', 'graphic'), ('court', 'pending_court'), ('alleg', 'allegations'),
                            ('accus', 'allegations'), ('arrest', 'arrest_not_guilt')]:
            if token in lower:
                risk_flags.add(flag)
        risk_flags.update(str(flag) for flag in _rows(item.get('risk_flags'))
                          if str(flag) in {'minors', 'identifiable_victims', 'graphic', 'pending_court', 'single_source'})
        if alleged:
            risk_flags.add('right_of_reply_required')
        if social:
            risk_flags.add('social_lead_unverified')
    if len({row['corroboration_family'] for row in sources}) < 2:
        risk_flags.add('single_source')
    if not sources:
        risk_flags.add('no_sources')
    entities = _entities(valid_items)
    beats = []
    for index, claim in enumerate(claims):
        entity_ids = [entity['entity_id'] for entity in entities if entity['name'].casefold() in claim['text'].casefold()]
        beats.append({'story_beat_id': f'B{index+1:03d}', 'beat_id': f'B{index+1:03d}',
                      'claim_ids': [claim['claim_id']], 'source_ids': claim['source_ids'], 'text': claim['text'],
                      'entity_ids': entity_ids, 'visual_needs': ['authentic_subject', 'source_receipt'],
                      'timing': 'assigned_by_existing_audio_pipeline'})
    title = _clean((topic or {}).get('title') or (sources[0]['title'] if sources else topic_id), 500)
    dossier = {'schema_version': '1.0', 'topic_id': topic_id, 'title': title, 'generated_at': _utc(),
               'summary': title, 'summary_basis': 'source headline; heuristic research requires editorial verification',
               'sources': sources, 'claims': claims, 'timeline': sorted(timeline, key=lambda row: row['at']),
               'entities': entities, 'beats': beats, 'quotes': quotes, 'contradictions': contradictions,
               'attributions': [{'source_id': row['source_id'], 'outlet': row['outlet'], 'url': row['url']} for row in sources],
               'denials': [{'claim_id': row['claim_id'], 'response': row['right_of_reply']['response']} for row in claims
                          if row['right_of_reply']['response']],
               'angles': ['What the linked sources say', 'What remains unverified', 'Responses and missing context'],
               'visual_leads': [{'source_id': row['source_id'], 'url': row['url'], 'media_url': row.get('og_image_lead'),
                                 'rights_status': 'unknown', 'use': 'link_only'} for row in sources],
               'risk_flags': sorted(risk_flags), 'writing_rules': WRITING_RULES, 'degraded': True,
               'degraded_reason': 'deterministic_heuristic_no_model_verification', 'provider_requests': 0,
               'documentary_eligible': False, 'documentary_blockers': ['existing_850_word_8_beat_3_grounded_url_gate_required',
                                                                     'not_a_validated_narrated_documentary_spec'],
               'version': 1, 'corrections': []}
    directory = root / 'dossiers'
    from .story_config import load as story_configuration
    if story_configuration(root)['ENABLE_PROVENANCE_GRAPH']:
        from .provenance import build_graph,claim_independence
        dossier['provenance_graph']=build_graph(sources)
        dossier['independent_claim_verification'],dossier['independent_claim_verification_explanation']=claim_independence(dossier,dossier['provenance_graph'])
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f'{topic_id}.json'
    if path.exists():
        previous = json.loads(path.read_text('utf-8'))
        comparable = lambda value: {key: val for key, val in value.items() if key not in {'version', 'corrections', 'generated_at', 'content_sha256'}}
        if comparable(previous) != comparable(dossier):
            dossier['version'] = int(previous.get('version', 1)) + 1
            dossier['corrections'] = previous.get('corrections', []) + [{'at': dossier['generated_at'],
                                                                      'previous_version': previous.get('version', 1),
                                                                      'reason': 'source_evidence_snapshot_changed'}]
        else:
            dossier['version'] = previous.get('version', 1)
            dossier['corrections'] = previous.get('corrections', [])
    validate_dossier(dossier)
    canonical = json.dumps(dossier, ensure_ascii=True, sort_keys=True, separators=(',', ':'))
    dossier['content_sha256'] = hashlib.sha256(canonical.encode()).hexdigest()
    snapshot = directory / f'{topic_id}.v{dossier["version"]}.{dossier["content_sha256"][:12]}.json'
    snapshot.write_text(json.dumps(dossier, ensure_ascii=False, indent=2), 'utf-8')
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(dossier, ensure_ascii=False, indent=2), 'utf-8')
    temporary.replace(path)
    return dossier
