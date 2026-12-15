"""Beat-scoped, attribution-preserving assets for the existing overlay compiler.

No image search/download occurs unless explicitly enabled. Unknown identity or rights
produce link-only leads and an honest original source card rather than a false image.
"""
from __future__ import annotations
from collections import deque
import datetime as dt
import html
import hashlib
import io
import json
import math
import pathlib
import re
import warnings
import urllib.parse
from .dossier import _public_url

SAFE_RIGHTS = {'licensed', 'cc0', 'public_domain_verified', 'user_owned', 'permission_obtained'}


def _utc():
    return dt.datetime.now(dt.timezone.utc).isoformat().replace('+00:00', 'Z')


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _slug(value):
    value = str(value)
    if not re.fullmatch(r'[A-Za-z0-9_.-]{1,160}', value) or value in {'.', '..'}:
        raise ValueError('invalid_asset_scope')
    return value


def _plain(value):
    return ' '.join(html.unescape(re.sub(r'<[^>]*>', '', str(value or ''))).split())


def identity_match(entity, candidate):
    """Require an established entity identifier and corroborating context, never just a name."""
    if not entity or entity.get('identity_verified') is not True or candidate.get('identity_verified') is not True:
        return 0.0
    wanted = str(entity.get('wikidata_id') or entity.get('entity_id') or '')
    actual = str(candidate.get('wikidata_id') or candidate.get('identity_entity_id') or candidate.get('entity_id') or '')
    if not wanted or wanted != actual:
        return 0.0
    expected_name = _plain(entity.get('name')).casefold()
    actual_name = _plain(candidate.get('entity_name') or candidate.get('name')).casefold()
    if expected_name and actual_name != expected_name:
        return 0.0
    if entity.get('event_date') and candidate.get('event_date') != entity['event_date']:
        return 0.0
    if entity.get('context_id') and candidate.get('context_id') != entity['context_id']:
        return 0.0
    confidence=candidate.get('match_confidence', .95)
    if type(confidence) not in {int,float} or not math.isfinite(confidence):
        return 0.0
    return min(1.0, max(0.0, confidence))


def rights_decision(candidate):
    license_name = _plain(candidate.get('license')).lower()
    license_url = str(candidate.get('license_url') or '')
    try:
        parsed = urllib.parse.urlsplit(license_url)
    except ValueError:
        return 'unknown'
    credit = _plain(candidate.get('author') or candidate.get('attribution'))
    if candidate.get('rights_status') in {'user_owned', 'permission_obtained'} and candidate.get('rights_evidence'):
        return candidate['rights_status']
    if (parsed.scheme != 'https' or parsed.hostname not in {'creativecommons.org', 'www.creativecommons.org'}
            or parsed.username or parsed.password or parsed.query or parsed.fragment
            or any(ord(character) < 32 for character in license_url)):
        return 'unknown'
    if not credit:
        return 'unknown'
    if parsed.path.startswith('/publicdomain/zero/') and ('cc0' in license_name or 'zero' in license_name):
        return 'cc0'
    if parsed.path.startswith('/publicdomain/mark/') and candidate.get('public_domain_verified') is True:
        return 'public_domain_verified'
    licensed = re.fullmatch(r'/licenses/(by|by-sa)/(1\.0|2\.0|2\.5|3\.0|4\.0)/?', parsed.path)
    if licensed:
        normalized = re.sub(r'[^a-z0-9.]', '', license_name)
        expected = 'cc' + licensed[1].replace('-', '') + licensed[2]
        if normalized == expected:
            return 'licensed'
    return 'unknown'


def _simple_alpha(image):
    """Only flood an almost-uniform border; complex photos are explicitly crop-only."""
    rgba = image.convert('RGBA')
    width, height = rgba.size
    if width < 8 or height < 8:
        return rgba, False
    pixels = rgba.load()
    border = [(x, 0) for x in range(width)] + [(x, height-1) for x in range(width)]
    border += [(0, y) for y in range(height)] + [(width-1, y) for y in range(height)]
    background = tuple(sum(pixels[x, y][channel] for x, y in border) // len(border) for channel in range(3))
    # Every border pixel must be near the common color: stricter than average variance.
    near = lambda value: max(abs(value[channel] - background[channel]) for channel in range(3)) <= 12
    if any(not near(pixels[x, y]) for x, y in border):
        return rgba, False
    visited = bytearray(width * height)
    queue = deque(border)
    count = 0
    while queue:
        x, y = queue.popleft()
        offset = y * width + x
        if visited[offset]:
            continue
        visited[offset] = 1
        if not near(pixels[x, y]):
            continue
        r, g, b, _ = pixels[x, y]
        pixels[x, y] = (r, g, b, 0)
        count += 1
        for nx, ny in ((x-1, y), (x+1, y), (x, y-1), (x, y+1)):
            if 0 <= nx < width and 0 <= ny < height and not visited[ny * width + nx]:
                queue.append((nx, ny))
    fraction = count / (width * height)
    if fraction < .05 or fraction > .95:
        return image.convert('RGBA'), False
    return rgba, True


def process_image_bytes(data, directory, *, crop_box=None, allow_simple_alpha=False):
    """Keep immutable original bytes and bounded PNG derivatives. No external dependency added."""
    from PIL import Image, ImageOps
    if not data or len(data) > 15 * 1024 * 1024:
        raise ValueError('image_byte_limit')
    directory = pathlib.Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    digest = _sha(data)
    with warnings.catch_warnings():
        warnings.simplefilter('error', Image.DecompressionBombWarning)
        with Image.open(io.BytesIO(data)) as source:
            if source.width * source.height > 20_000_000 or source.width > 12000 or source.height > 12000:
                raise ValueError('image_pixel_limit')
            source.load()
            extension = {'JPEG': '.jpg', 'PNG': '.png', 'WEBP': '.webp', 'GIF': '.gif'}.get(source.format, '.image')
            image = ImageOps.exif_transpose(source).convert('RGBA')
    original = directory / f'original_{digest}{extension}'
    if not original.exists():
        original.write_bytes(data)
    if original.read_bytes() != data:
        raise ValueError('immutable_original_collision')
    width, height = image.size
    if crop_box is not None:
        if len(crop_box) != 4:
            raise ValueError('invalid_crop_box')
        left, top, right, bottom = [int(value) for value in crop_box]
        left, top = max(0, left), max(0, top)
        right, bottom = min(width, right), min(height, bottom)
        if left >= right or top >= bottom:
            raise ValueError('empty_crop_box')
        image = image.crop((left, top, right, bottom))
    # Bounded previews also bound flood-fill memory and downstream overlay decode cost.
    image.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
    alpha_applied = False
    if allow_simple_alpha:
        image, alpha_applied = _simple_alpha(image)
    buffer = io.BytesIO()
    image.save(buffer, 'PNG', optimize=True)
    derivative_data = buffer.getvalue()
    derivative_digest = _sha(derivative_data)
    derivative = directory / f'derivative_{derivative_digest}.png'
    if not derivative.exists():
        derivative.write_bytes(derivative_data)
    return {'local_path': str(original.resolve()), 'original_path': str(original.resolve()), 'sha256': digest,
            'derivative_path': str(derivative.resolve()), 'derivative_sha256': derivative_digest,
            'dimensions': list(image.size), 'original_dimensions': [width, height],
            'processing': 'simple_border_alpha' if alpha_applied else 'crop_only',
            'alpha_applied': alpha_applied}


def _source_card(source, beat, directory):
    from PIL import Image, ImageDraw, ImageFont
    image = Image.new('RGBA', (960, 270), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((8, 8, 952, 262), radius=22, fill=(17, 25, 36, 244), outline=(100, 150, 180, 255), width=2)
    font_path = pathlib.Path('C:/Windows/Fonts/arial.ttf')
    def font(size):
        try:
            return ImageFont.truetype(str(font_path), size)
        except OSError:
            return ImageFont.load_default()
    draw.text((34, 25), 'SOURCE RECEIPT - ATTRIBUTED SOURCE LEAD', font=font(22), fill=(148, 205, 235, 255))
    text = ' '.join(str(source.get('title') or beat.get('text') or 'Source link').split()[:20])
    lines, current = [], ''
    for word in text.split():
        next_line = (current + ' ' + word).strip()
        if draw.textlength(next_line, font=font(29)) > 870:
            lines.append(current)
            current = word
        else:
            current = next_line
    if current:
        lines.append(current)
    for offset, line in enumerate(lines[:3]):
        draw.text((34, 70 + offset * 36), line, font=font(29), fill='white')
    attribution = _plain(source.get('outlet') or 'Linked source')[:90]
    host = urllib.parse.urlsplit(source.get('url', '')).hostname or ''
    draw.text((34, 204), f'{attribution} | {host}'[:100], font=font(18), fill=(180, 195, 210, 255))
    draw.text((34, 235), 'A source statement is not independent proof.', font=font(16), fill=(180, 195, 210, 255))
    stream = io.BytesIO()
    image.save(stream, 'PNG')
    paths = process_image_bytes(stream.getvalue(), directory)
    return {**paths, 'asset_id': 'receipt_' + paths['derivative_sha256'][:20], 'asset_type': 'graphic',
            'label': 'Source receipt', 'source_page': source.get('url', ''), 'media_url': None, 'author': 'SA Viral Bot',
            'attribution': attribution + ' - ' + source.get('url', ''), 'license': 'Original layout; quoted headline attributed',
            'license_url': None, 'rights_status': 'user_owned', 'rights_evidence': 'original_generated_source_card',
            'match_confidence': 1.0, 'identity_verified': True, 'entity_id': 'receipt:' + source['source_id'],
            'story_beat_id': beat['story_beat_id'], 'retrieved_at': _utc(), 'usage_decision': 'overlay',
            'illustrative': True, 'note': 'Neutral source card; no purported depiction of a person or event.'}


def discover_wikimedia(entity, fetcher):
    """Find public Commons leads, requiring same Wikidata identity before a person image is usable."""
    name = _plain(entity.get('name'))
    if not name:
        return []
    query = urllib.parse.urlencode({'action': 'query', 'format': 'json', 'generator': 'search',
                                    'gsrsearch': f'filetype:bitmap "{name}"', 'gsrnamespace': 6, 'gsrlimit': 8,
                                    'prop': 'imageinfo', 'iiprop': 'url|extmetadata', 'iiurlwidth': 1000})
    body, _, _ = fetcher.fetch_bytes('https://commons.wikimedia.org/w/api.php?' + query,
                                     content_types=('application/json', 'text/javascript'))
    payload = json.loads(body.decode('utf-8'))
    leads = []
    for page in (payload.get('query', {}).get('pages') or {}).values():
        info = next(iter(page.get('imageinfo', [])), {})
        metadata = info.get('extmetadata') or {}
        value = lambda key: _plain((metadata.get(key) or {}).get('value'))
        verified = False
        wikidata = entity.get('wikidata_id')
        if wikidata and entity.get('identity_verified') and page.get('pageid'):
            # Commons MediaInfo's depicts (P180) is a verifiable identifier, unlike a similar filename.
            identity_query = urllib.parse.urlencode({'action': 'wbgetentities', 'format': 'json',
                                                     'ids': 'M' + str(page['pageid']), 'props': 'claims'})
            identity_body, _, _ = fetcher.fetch_bytes('https://commons.wikimedia.org/w/api.php?' + identity_query,
                                                       content_types=('application/json', 'text/javascript'))
            identity_data = json.loads(identity_body.decode('utf-8'))
            media_entity = (identity_data.get('entities') or {}).get('M' + str(page['pageid']), {})
            depicted = {claim.get('mainsnak', {}).get('datavalue', {}).get('value', {}).get('id')
                        for claim in (media_entity.get('claims') or {}).get('P180', [])}
            verified = wikidata in depicted
        # File title similarity alone is never promoted to verified subject identity.
        leads.append({'entity_id': entity['entity_id'], 'entity_name': name, 'wikidata_id': wikidata if verified else None,
                      'source_page': info.get('descriptionurl'), 'media_url': info.get('url'),
                      'author': value('Artist'), 'attribution': value('Attribution') or value('Artist'),
                      'license': value('LicenseShortName'), 'license_url': value('LicenseUrl'),
                      'identity_verified': verified, 'match_confidence': .95 if verified else 0.0,
                      'rights_status': 'review_required', 'usage_decision': 'link_only',
                      'context': value('ImageDescription'), 'discovery_provider': 'wikimedia_commons'})
    return leads


def discover_wikipedia(entity, fetcher):
    """Return exact, non-disambiguation article/image leads; Wikipedia inclusion grants no image rights."""
    name = _plain(entity.get('name'))
    if not name:
        return []
    params = {'action': 'query', 'format': 'json', 'redirects': 1, 'titles': name,
              'prop': 'pageprops|info|pageimages', 'inprop': 'url', 'piprop': 'original'}
    body, _, _ = fetcher.fetch_bytes('https://en.wikipedia.org/w/api.php?' + urllib.parse.urlencode(params),
                                     content_types=('application/json', 'text/javascript'))
    data = json.loads(body.decode('utf-8'))
    pages = (data.get('query') or {}).get('pages') or {}
    leads = []
    for page in pages.values():
        if 'missing' in page or 'invalid' in page or 'disambiguation' in (page.get('pageprops') or {}):
            continue
        # Reuse existing exact-name normalization contract, without its independent unguarded HTTP path.
        try:
            from entity_assets import _norm
        except ImportError:
            _norm = lambda value: ' '.join(re.findall(r'[a-z0-9]+', str(value).lower()))
        redirects = (data.get('query') or {}).get('redirects') or []
        if _norm(page.get('title')) != _norm(name) and not any(_norm(row.get('from')) == _norm(name) for row in redirects):
            continue
        wikidata = (page.get('pageprops') or {}).get('wikibase_item')
        verified = bool(entity.get('identity_verified') and entity.get('wikidata_id') and entity['wikidata_id'] == wikidata)
        leads.append({'entity_id': entity['entity_id'], 'entity_name': name, 'wikidata_id': wikidata,
                      'identity_verified': verified, 'match_confidence': .95 if verified else 0,
                      'source_page': page.get('fullurl') or 'https://en.wikipedia.org/wiki/' + urllib.parse.quote(page['title'].replace(' ', '_')),
                      'media_url': (page.get('original') or {}).get('source'), 'license': None, 'license_url': None,
                      'author': None, 'attribution': None, 'rights_status': 'unknown', 'usage_decision': 'link_only',
                      'discovery_provider': 'wikipedia', 'note': 'Image rights require Commons or original-source verification.'})
    return leads


def story_asset_directive(handoff):
    return {'story_assets': list(handoff.get('assets', []))}


def build_asset_handoff(store, dossier, *, candidates=None, allow_download=False, fetcher=None):
    topic_id = _slug(dossier['topic_id'])
    root = pathlib.Path(store.root)
    directory = root / 'assets' / 'overlays' / topic_id
    directory.mkdir(parents=True, exist_ok=True)
    config = getattr(store, 'config', {})
    entities = {row['entity_id']: row for row in dossier.get('entities', [])}
    sources = {row['source_id']: row for row in dossier.get('sources', [])}
    leads = list(candidates or [])
    errors = []
    can_download = bool(allow_download and config.get('asset_download_enabled', False))
    can_discover = bool(allow_download and config.get('wikimedia_enabled', False))
    if (can_download or can_discover) and fetcher is None:
        from .http_safe import SafeFetcher
        fetcher = SafeFetcher(root / 'work' / 'asset_cache', max_bytes=min(10_000_000, int(config.get('max_image_bytes', 10_000_000))))
    if candidates is None and can_discover:
        for entity in list(entities.values())[:min(12, int(config.get('max_image_entities', 12)))]:
            try:
                leads.extend(discover_wikipedia(entity, fetcher))
                leads.extend(discover_wikimedia(entity, fetcher))
            except Exception as exc:
                errors.append({'entity_id': entity['entity_id'], 'reason': type(exc).__name__})
    assets, beat_assets = [], {}
    download_count = 0
    max_downloads = min(30, max(0, int(config.get('image_limit', 8))))
    max_image_bytes = min(10_000_000, max(1, int(config.get('max_image_bytes', 10_000_000))))
    for beat in dossier.get('beats', []):
        beat_id = _slug(beat['story_beat_id'])
        rows = []
        for lead in leads:
            if not isinstance(lead,dict):
                continue
            if lead.get('story_beat_id') not in {None, beat_id}:
                continue
            unsafe_url=any(value is not None and not _public_url(value)
                           for value in (lead.get('source_page'),lead.get('media_url'),lead.get('license_url')))
            unsafe_text_url=any(not _public_url(url) for key in ('author','attribution','license')
                                for url in re.findall(r'https?://[^\s<>]+',str(lead.get(key) or '')))
            if unsafe_url or unsafe_text_url:
                errors.append({'story_beat_id':beat_id,'reason':'unsafe_metadata_url_refused'})
                continue
            entity = entities.get(lead.get('entity_id'))
            if not entity or entity['entity_id'] not in beat.get('entity_ids', []):
                continue
            confidence = identity_match(entity, lead)
            rights = rights_decision(lead)
            sensitive=(entity.get('public_status')=='private' or entity.get('minor') is True
                       or entity.get('identifiable_victim') is True
                       or (entity.get('type') in {'person','subject'}
                           and bool({'minors','identifiable_victims'} & set(dossier.get('risk_flags') or []))))
            row = {key: lead.get(key) for key in ('source_page', 'media_url', 'author', 'attribution', 'license', 'license_url')}
            if row.get('license_url') and row.get('attribution'):
                row['attribution'] = str(row['attribution']) + ' | ' + str(row['license_url'])
            row.update({'asset_id': 'asset_' + _sha(json.dumps(lead, sort_keys=True, default=str).encode())[:20],
                        'entity_id': entity['entity_id'], 'story_beat_id': beat_id, 'topic_id': topic_id,
                        'retrieved_at': _utc(), 'rights_status': rights, 'match_confidence': confidence,
                        'identity_verified': confidence >= .90, 'usage_decision': 'link_only',
                        'local_path': None, 'derivative_path': None, 'sha256': None, 'derivative_sha256': None,
                        'dimensions': None, 'asset_type': 'still'})
            if sensitive:
                row['note']='Sensitive or private subject requires editorial rights/privacy review; no subject image is downloaded.'
                row['reason']='sensitive_subject_review_required'
            elif lead.get('kind') == 'video' or 'youtube.com' in str(lead.get('media_url')):
                row['note'] = 'Video footage is a credited reference; download and reuse are not authorized.'
            elif can_download and download_count < max_downloads and confidence >= .90 and rights in SAFE_RIGHTS and row['media_url'] and row['source_page'] and row['attribution']:
                try:
                    download_count += 1
                    data, _, _ = fetcher.fetch_bytes(row['media_url'], max_bytes=max_image_bytes, content_types=('image/jpeg', 'image/png', 'image/webp', 'image/gif'))
                    if len(data) > max_image_bytes:
                        raise ValueError('image_byte_limit_exceeded')
                    # Never crop a watermark or remove border content without explicit permission.
                    crop = lead.get('crop_box') if lead.get('crop_allowed') is True and lead.get('watermark_present') is False else None
                    alpha = lead.get('background_removal_allowed') is True and lead.get('watermark_present') is False
                    paths = process_image_bytes(data, directory, crop_box=crop, allow_simple_alpha=alpha)
                    row.update(paths)
                    row['usage_decision'] = 'overlay' if paths['alpha_applied'] else 'crop_only'
                except Exception as exc:
                    row['usage_decision'] = 'needs_review'
                    row['reason'] = type(exc).__name__
            else:
                row['reason'] = 'identity_or_rights_or_download_not_authorized'
            rows.append(row)
        # Every significant beat receives a truthful neutral fallback at the existing renderer interface.
        if not any(row.get('derivative_path') and row['usage_decision'] in {'overlay', 'crop_only'} for row in rows):
            source = next((sources[sid] for sid in beat.get('source_ids', []) if sid in sources), None)
            if source:
                try:
                    card = _source_card(source, beat, directory)
                    card['topic_id'] = topic_id
                    rows.append(card)
                except ImportError:
                    errors.append({'story_beat_id': beat_id, 'reason': 'Pillow_unavailable_use_existing_text_card'})
        beat_assets[beat_id] = rows
        assets.extend(rows)
    handoff = {'schema_version': '1.0', 'topic_id': topic_id, 'created_at': _utc(), 'assets': assets,
               'beat_assets': beat_assets, 'errors': errors, 'degraded': bool(errors or not can_download),
               'safe_zones': {'16:9': {'margin_fraction': .08}, '9:16': {'side_margin_fraction': .10, 'top_bottom_fraction': .18}},
               'research_degraded': bool(dossier.get('degraded')), 'provider_requests': 'explicit_only',
               'renderer_handoff': 'directive.story_assets; timings assigned by Python/audio compiler'}
    data = json.dumps(handoff, ensure_ascii=False, sort_keys=True, indent=2).encode('utf-8')
    digest = _sha(data)
    path = directory / f'manifest_{digest}.json'
    if not path.exists():
        path.write_bytes(data)
    handoff['manifest_path'] = str(path.resolve())
    (directory / 'latest_manifest.json').write_text(json.dumps({'manifest_path': str(path.resolve()), 'sha256': digest}, indent=2), 'utf-8')
    return handoff
