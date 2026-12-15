"""Create a fully synthetic, offline research/asset/eligible-tier example; never render or upload."""
from __future__ import annotations
import json
import pathlib
import sys
import unittest.mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def build_example(output):
    from sources.core import ResearchEngine, ResearchStore, scan, utcnow
    from sources.dossier import build_dossier
    from sources.assets import build_asset_handoff, process_image_bytes
    import bot
    import edit_compiler
    import editorial_formats
    import fx_library
    from PIL import Image, ImageDraw
    import io
    output = pathlib.Path(output)
    output.mkdir(parents=True, exist_ok=True)
    store = ResearchStore(output)
    item = {'source': 'synthetic', 'kind': 'news', 'url': 'https://example.com/synthetic-record',
            'title': 'SYNTHETIC South Africa council record - fixture only',
            'snippet': 'This fictional council record exists only to verify the offline development interfaces.',
            'outlet': 'Synthetic Fixture News', 'published_at': utcnow(), 'fetched_at': utcnow(),
            'entities': [{'name': 'Synthetic Council', 'type': 'organization', 'identity_verified': False}]}
    with unittest.mock.patch('socket.create_connection', side_effect=AssertionError('network forbidden')):
        result = ResearchEngine(store, fixtures={'fixture': {'items': [item]}}).search_all('synthetic council', deadline_s=10)
        topics = scan(store, result['items'])
        dossier = build_dossier(store, topics[0]['topic_id'])
        handoff = build_asset_handoff(store, dossier)
        moment = {'mid': 'fixture_moment', 'vid': 'synthetic_source', 's': 0, 'e': 35, 'imp': 9,
                  'text': 'This is a complete synthetic sentence because the offline fixture requires a natural ending.',
                  'boundary_quality': 'punctuation', 'summary': 'Synthetic complete statement.'}
        selected = editorial_formats.select_hot_moments([moment], max_count=1, max_seconds=55)
        assert selected == [moment]
        beat_id = dossier['beats'][0]['story_beat_id']
        items = [{'k': 'clip', 'vid': moment['vid'], 's': moment['s'], 'e': moment['e'],
                  'story_beat_id': beat_id, 'story_assets': handoff['beat_assets'][beat_id]}]
        eligibility = bot.validate_edit_items(items, 'short')
        state = edit_compiler.attach_story_assets({'directive': {}, 'context': {}}, items, {'story_assets_enabled': True})
        events, credits = edit_compiler.story_asset_events(state['directive'], state['context'], items, [35], [],
            root=output, kind='short', config={'story_assets_enabled': True}, style={}, fx_library_module=fx_library)
        assert len(events) == 1 and credits
        manifest = {'id': 'hot_01', 'tier': 1, 'profile': 'short', 'title': 'Synthetic development example',
                    'synthetic': True, 'rendered': False, 'upload_performed': False, 'eligible_plan_only': True,
                    'documentary_eligible': False, 'items': items, 'eligibility': eligibility,
                    'overlay_events': events, 'source_credits': credits,
                    'upload_blocker': 'No source media, rendered audio/video, or decode proof exists.'}
        (output / 'eligible_output_manifest.json').write_text(json.dumps(manifest, indent=2), 'utf-8')
        # Original abstract image provides a transparent cutout fixture without resembling a real event.
        image = Image.new('RGB', (480, 360), 'white')
        ImageDraw.Draw(image).rounded_rectangle((130, 80, 350, 290), radius=18, fill=(40, 90, 160))
        stream = io.BytesIO()
        image.save(stream, 'PNG')
        cutout = process_image_bytes(stream.getvalue(), output / 'synthetic_cutout', allow_simple_alpha=True)
        (output / 'synthetic_cutout' / 'manifest.json').write_text(json.dumps({'synthetic': True, **cutout}, indent=2), 'utf-8')
        assert cutout['alpha_applied']
    (output / 'README.md').write_text(
        '# Synthetic offline example\n\nAll names, records and media in this folder are synthetic fixtures. '
        'No external source was fetched, no real media was rendered, and no upload occurred. '
        'The tier 1 output manifest passed the existing plan-shape and full-sentence selection gates only. '
        'The missing decode proof remains an upload blocker.\n\n'
        'The source receipt PNG and abstract blue-shape cutout demonstrate attribution, immutable originals, '
        'derivative hashes and beat-level handoff into the existing overlay compiler.\n', 'utf-8')
    print(str(output.resolve()))
    return output


if __name__ == '__main__':
    build_example(ROOT / 'reports' / 'plan_v3_free_complete_20261026' / 'synthetic_example')
