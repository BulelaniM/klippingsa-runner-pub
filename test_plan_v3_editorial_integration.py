"""Offline execution of the real overlay dispatch and research-asset boundaries."""
import ast
import copy
import hashlib
import importlib.util
import json
import subprocess
import re
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

import edit_compiler
import fx_library
import shorts_effects
import longform_pacing

ROOT = Path(__file__).resolve().parent
V3 = ROOT / 'work' / 'experiments' / 'plan_v3_editing_director'


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RealDispatchTests(unittest.TestCase):
    def dispatch(self, filename, rows, kind='short', fail_probe=False, fail_log=False):
        tree = ast.parse((ROOT / filename).read_text(encoding='utf-8-sig'))
        render = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'render')
        block = next(n for n in render.body if isinstance(n, ast.Try) and any(
            isinstance(a, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'have_base_graphics'
                                             for t in a.targets) for a in n.body))
        code = compile(ast.fix_missing_locations(ast.Module(body=[block], type_ignores=[])), filename, 'exec')
        captured = []
        logs = []

        def log(*args):
            line = ' '.join(map(str, args))
            if fail_log and line.startswith('Plan V3 camera adapter mapped'):
                raise RuntimeError('synthetic reporting failure after assignment')
            logs.append(line)

        def overlay(path, events, **kwargs):
            captured.extend(events)
            return {'applied': len(events), 'skipped': 0, 'status': 'synthetic', 'credits': []}

        compiler = types.SimpleNamespace(events_from_directive=lambda *a, **k: (copy.deepcopy(rows), []),
                                         overlay_events=overlay)
        env = dict(ROOT=ROOT, OUT=ROOT, CFG={}, kind=kind, edit_state={'directive': {'beats': [{}]}, 'context': {}, 'level': 'off'},
                   part_items=[], part_durations=[], short_visual_events=[], longform_pacing_on=False,
                   smooth_enabled=False, join_specs=[], edit_compiler=compiler, entity_assets=None, fx_library=None,
                   longform_pacing=None, temp_final='SYNTHETIC_NOT_A_REAL_VIDEO.mp4', name='synthetic',
                   log=log, _planv3_copy=copy, exe=lambda x: x)
        probe = subprocess.CompletedProcess([], 1 if fail_probe else 0, stdout='20', stderr='')
        with mock.patch.object(subprocess, 'run', return_value=probe):
            exec(code, env)
        return captured, env, logs

    def candidate(self, start=3.0):
        return {'transform': 'push', 'start': 7.0, 'end': 8.0, 'plan_v3_candidate': {
            'family': 'camera.push_in', 'event_id': 'real-canonical-id', 'start_s': start,
            'end_s': start + 1, 'reason': 'supported transcript reveal',
            'timing_basis': 'output_timeline_seconds', 'motion_warranted': True,
            'params': {'transform': 'punch_in', 'intensity': 1}}}

    def test_real_primary_and_compatibility_dispatch_legacy_without_candidates(self):
        rows = [{'png': 'synthetic.png', 'start': 3, 'end': 5}]
        for filename in ('bot.py', 'bot_editorial_pro.py'):
            with self.subTest(filename=filename):
                captured, env, _ = self.dispatch(filename, rows)
                self.assertEqual(captured, rows)
                self.assertEqual(env['edit_overlay_info']['applied'], 1)

    def test_real_primary_and_compatibility_consume_adapted_canonical_event(self):
        for filename in ('bot.py', 'bot_editorial_pro.py'):
            with self.subTest(filename=filename):
                captured, _, _ = self.dispatch(filename, [self.candidate()])
                self.assertEqual(captured[0]['event_id'], 'real-canonical-id')
                self.assertEqual((captured[0]['start'], captured[0]['transform']), (3, 'punch_in'))
                self.assertTrue(captured[0]['plan_v3_adapter_applied'])

    def test_short_and_long_dispatch_use_distinct_hook_guards(self):
        short, _, _ = self.dispatch('bot_editorial_pro.py', [self.candidate(start=2)], kind='short')
        long, _, logs = self.dispatch('bot_editorial_pro.py', [self.candidate(start=2)], kind='long')
        self.assertTrue(short[0].get('plan_v3_adapter_applied'))
        self.assertNotIn('plan_v3_adapter_applied', long[0])
        self.assertTrue(any('protected_opening_hook' in line for line in logs))

    def test_probe_failure_preserves_original_candidates(self):
        rows = [self.candidate()]
        for filename in ('bot.py', 'bot_editorial_pro.py'):
            with self.subTest(filename=filename):
                captured, _, _ = self.dispatch(filename, rows, fail_probe=True)
                self.assertEqual(captured, rows)

    def test_post_assignment_failure_restores_original_snapshot(self):
        rows = [self.candidate()]
        for filename in ('bot.py', 'bot_editorial_pro.py'):
            with self.subTest(filename=filename):
                captured, _, _ = self.dispatch(filename, rows, fail_log=True)
                self.assertEqual(captured, rows)

    def test_actual_producers_build_camera_candidates_before_dispatch(self):
        directive = {'beats': [{'beat_id': 'b1', 'start_word': 0, 'end_word': 2,
            'entities': [{'name': 'Synthetic Speaker', 'type': 'person', 'first_mention_word': 1}],
            'effects': [{'type': 'punch_in', 'at_word': 1, 'duration': .6,
                         'intensity': 1, 'reason': 'reveal'}]}]}
        context = {'words': [{'index': 0, 'text': 'The', 'start': 1.0, 'end': 1.2},
                             {'index': 1, 'text': 'Synthetic', 'start': 4.0, 'end': 4.5},
                             {'index': 2, 'text': 'Speaker.', 'start': 5.0, 'end': 5.8}],
                   'segments': [{'beat_id': 'b1', 'vid': 'src', 'source_start': 1.0,
                                  'source_end': 11.0, 'word_start_index': 0, 'word_end_index': 2}]}
        items = [{'k': 'clip', 'vid': 'src', 's': 1.0, 'e': 11.0}]
        with tempfile.TemporaryDirectory() as td:
            short, _, _ = shorts_effects._build_events(directive, context, items, [10], [], root=td,
                run_name='synthetic', config={'edit_effects_enabled': True, 'short_auto_visual_changes': False},
                style={}, fx_library_module=fx_library, edit_compiler_module=edit_compiler)
            with mock.patch.object(longform_pacing, '_safe_face_center', return_value=(.45, .4)):
                long = longform_pacing.build_director_effect_events(directive, context, items, [10], [],
                    root=td, config={'longform_face_zoom_enabled': True}, style={}, fx_library_module=fx_library,
                    edit_compiler_module=edit_compiler, assembled_video='synthetic.mp4')
        for kind, events in [('short', short), ('long', long)]:
            with self.subTest(kind=kind):
                candidates = [e for e in events if 'plan_v3_candidate' in e]
                self.assertEqual(len(candidates), 1)
                self.assertEqual(candidates[0]['plan_v3_candidate']['start_s'], 3)
                captured, _, _ = self.dispatch('bot_editorial_pro.py', candidates, kind=kind)
                self.assertTrue(captured[0]['plan_v3_adapter_applied'])


class BeatAssetBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.path = self.root / 'assets' / 'overlays' / 'topic1' / 'derivative.png'
        self.path.parent.mkdir(parents=True)
        from PIL import Image
        Image.new('RGBA', (40, 30), (255, 30, 80, 255)).save(self.path)
        self.row = {'source_page': 'https://commons.wikimedia.org/wiki/File:Synthetic.png',
                    'attribution': 'SYNTHETIC QA IMAGE - fixture creator', 'author': 'Fixture creator',
                    'license': 'CC0', 'license_url': 'https://creativecommons.org/publicdomain/zero/1.0/',
                    'rights_status': 'cc0', 'identity_verified': True, 'match_confidence': 1.0,
                    'usage_decision': 'overlay', 'entity_id': 'synthetic-fixture', 'story_beat_id': 'B001',
                    'topic_id': 'topic1', 'derivative_path': str(self.path),
                    'derivative_sha256': hashlib.sha256(self.path.read_bytes()).hexdigest()}

    def tearDown(self):
        self.temp.cleanup()

    def events(self, row=None, items=None, durations=None, joins=None, context=None, **config):
        return edit_compiler.story_asset_events({'story_assets': [row or self.row]}, context or {},
            items or [{'k': 'clip', 'vid': 'fixture', 's': 0, 'e': 9, 'story_beat_id': 'B001'}],
            durations or [9], joins or [], root=self.root, kind='short',
            config={'story_assets_enabled': True, **config}, style={}, fx_library_module=fx_library)

    def test_off_flag_preserves_identity_and_creates_no_cards(self):
        state = {'directive': {'beats': []}, 'context': {}}
        self.assertIs(edit_compiler.attach_story_assets(state, [], {}), state)
        self.assertEqual(self.events(story_assets_enabled=False), ([], []))
        self.assertFalse((self.root / 'work').exists())

    def test_assets_follow_actual_surviving_part_timeline_and_crossfade(self):
        rows, credits = self.events(items=[{'k': 'card'}, {'k': 'clip', 'vid': 'fixture', 's': 0,
                                              'e': 9, 'story_beat_id': 'B001'}], durations=[5, 9],
                                  joins=[{'mode': 'crossfade', 'crossfade_seconds': 0.5}])
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]['start'], rows[0]['end']), (4.5, 8.5))
        self.assertTrue(Path(rows[0]['png']).is_file())
        self.assertIn(self.row['source_page'], credits[0])
        self.assertEqual(rows[0]['asset_manifest'], self.row)

    def test_timestamps_in_manifest_cannot_override_python_timing(self):
        row = {**self.row, 'start_s': 1500, 'end_s': 1800}
        events, _ = self.events(row=row)
        self.assertEqual((events[0]['start'], events[0]['end']), (1.5, 5.5))

    def test_exact_caption_word_anchors_asset_inside_matched_clip(self):
        row = {**self.row, 'renderer_beat_id': '0', 'first_mention_word': 4}
        context = {'segments': [{'beat_id': '0', 'vid': 'fixture', 'source_start': 0, 'source_end': 9}],
                   'words': [{'index': 4, 'beat_id': '0', 'start': 3.2, 'end': 3.5}]}
        events, _ = self.events(row=row, context=context)
        self.assertEqual(events[0]['start'], 3.2)

    def test_voiceover_item_binding_survives_removed_unrelated_part(self):
        item = {'k': 'voiceover', 'narration': 'Synthetic source narration', 'story_assets': [self.row]}
        state = edit_compiler.attach_story_assets({'directive': {}, 'context': {}}, [{'k': 'card'}, item],
                                                  {'story_assets_enabled': True})
        events, _ = edit_compiler.story_asset_events(state['directive'], {}, [item], [3], [], root=self.root,
            kind='short', config={'story_assets_enabled': True}, style={}, fx_library_module=fx_library)
        self.assertEqual((events[0]['start'], events[0]['end']), (1.5, 3))
        self.assertNotIn('renderer_item_key', self.row)

    def test_unknown_rights_identity_low_match_wrong_topic_and_hash_are_refused(self):
        changes = [{'rights_status': 'unknown'}, {'identity_verified': False}, {'match_confidence': .89},
                   {'topic_id': 'other-topic'}, {'derivative_sha256': '0' * 64}, {'usage_decision': 'link_only'},
                   {'source_page': 'file:///C:/private'}, {'attribution': ''},
                   {'source_page': 'https://example.com/?api_key=REDACTED_FIXTURE'},
                   {'media_url': 'https://example.com/image?token=REDACTED_FIXTURE'},
                   {'license_url': 'https://example.com/license?password=REDACTED_FIXTURE'}]
        for change in changes:
            with self.subTest(change=change):
                self.assertEqual(self.events(row={**self.row, **change}), ([], []))

    def test_paths_outside_topic_asset_root_are_refused(self):
        target = self.root / 'private.png'
        target.write_bytes(self.path.read_bytes())
        self.assertEqual(self.events(row={**self.row, 'derivative_path': str(target)}), ([], []))

    def test_full_extent_mode_preserves_source_credit_corners(self):
        from PIL import Image
        source = Image.new('RGB', (40, 40), 'white')
        source.putpixel((0, 0), (255, 0, 0))
        source.putpixel((39, 39), (0, 255, 0))
        source.save(self.path)
        fitted = fx_library._fit_image(self.path, (40, 40), preserve_extent=True)
        self.assertEqual(fitted.getpixel((0, 0)), (255, 0, 0, 255))
        self.assertEqual(fitted.getpixel((39, 39)), (0, 255, 0, 255))

    def test_composed_original_source_card_is_used_full_extent_without_photo_wrapper(self):
        card = {**self.row, 'rights_status': 'user_owned', 'asset_type': 'graphic',
                'illustrative': True, 'label': 'Source receipt'}
        events, credits = self.events(row=card)
        self.assertEqual(events[0]['png'], str(self.path))
        self.assertEqual(events[0]['label'], 'Source receipt')
        self.assertIn(card['license_url'], credits[0])
        photo, _ = self.events()
        self.assertNotEqual(photo[0]['png'], str(self.path))

    def test_missing_beat_and_ambiguous_repeated_item_are_refused(self):
        self.assertEqual(self.events(items=[{'k': 'card'}]), ([], []))
        item = {'k': 'clip', 'vid': 'fixture', 's': 0, 'e': 9, 'story_beat_id': 'B001'}
        self.assertEqual(self.events(items=[item, item], durations=[9, 9]), ([], []))


class DocumentaryGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bridge = load_module('free_complete_bridge', V3 / 'channel_director_autonomous_pipeline_v1_3' / 'autonomous_plan_bridge.py')

    def spec(self):
        items = [{'k': 'voiceover', 'narration': ' '.join(['synthetic'] * (108 if i == 7 else 106)),
                  'research_refs': ['R1', 'R3']} for i in range(8)]
        return {'id': 'documentary', 'tier': 5, 'title': 'Synthetic evidence timeline', 'items': items,
                'research_urls': ['https://example.org/primary', 'https://example.net/report', 'https://example.com/response']}

    def test_exact_850_words_eight_beats_three_urls_are_required(self):
        result, errors = self.bridge._extract_documentary({}, [self.spec()])
        self.assertEqual(errors, [])
        self.assertEqual((result['word_count'], len(result['items']), len(result['urls'])), (850, 8, 3))
        bad = self.spec()
        bad['items'][7]['narration'] = ' '.join(['synthetic'] * 107)
        self.assertIn('DOCUMENTARY_WORDS_BELOW_MINIMUM', self.bridge._extract_documentary({}, [bad])[1][0])
        bad = self.spec()
        bad['items'].pop()
        self.assertIn('DOCUMENTARY_BEATS_BELOW_MINIMUM', self.bridge._extract_documentary({}, [bad])[1][0])

    def test_invalid_url_cannot_shift_reference_indices(self):
        bad = self.spec()
        bad['research_urls'].insert(0, 'not-a-public-url')
        result, errors = self.bridge._extract_documentary({}, [bad])
        self.assertIsNone(result)
        self.assertIn('CONTAINS_INVALID_URL', errors[0])

    def test_duplicate_sources_unresolved_refs_and_placeholder_titles_block(self):
        for change in ('duplicates', 'refs', 'title'):
            with self.subTest(change=change):
                bad = self.spec()
                if change == 'duplicates': bad['research_urls'] = ['https://example.org/one'] * 3
                if change == 'refs': bad['items'][0]['research_refs'] = ['R99']
                if change == 'title': bad['title'] = 'Replace with title'
                self.assertIsNone(self.bridge._extract_documentary({}, [bad])[0])

    def test_bridge_default_targets_installed_worker(self):
        self.assertTrue((self.bridge.DEFAULT_WORKER_DIR / 'worker_core.py').is_file())


class WorkerGateBoundaryTests(unittest.TestCase):
    def run_gate(self, spec):
        path = V3 / 'channel_director_production_worker_v1_3' / 'worker_core.py'
        tree = ast.parse(path.read_text(encoding='utf-8-sig'))
        function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'validate_approved_render_plan')
        block = next(n for n in ast.walk(function) if isinstance(n, ast.If) and any(
            isinstance(a, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'doc_id'
                                             for t in a.targets) for a in n.body))
        code = compile(ast.fix_missing_locations(ast.Module(body=[block], type_ignores=[])), str(path), 'exec')
        with tempfile.TemporaryDirectory() as td:
            script = Path(td) / 'script.md'
            script.write_text('\n'.join(i['narration'] for i in spec['items']), encoding='utf-8')
            env = {'approval_mode': 'AUTOMATED_GATES_ONLY', 'c': {'episode_id': 'synthetic', 'specs': [spec],
                    'episode_script_path': str(script)}, 'report': {'errors': []}, 'base_dir': td,
                   're': re, 'Path': Path, 'urlsplit': urlsplit, '_resolve_path': lambda base, value: Path(value)}
            exec(code, env)
            return env['report']['errors']

    def test_worker_accepts_valid_documentary_structure(self):
        self.assertEqual(self.run_gate(DocumentaryGateTests().spec()), [])

    def test_worker_rejects_placeholder_title_independently(self):
        spec = DocumentaryGateTests().spec()
        spec['title'] = 'Template title'
        self.assertIn('AUTONOMOUS_DOCUMENTARY_TITLE_PLACEHOLDER:synthetic', self.run_gate(spec))

    def test_worker_rejects_invalid_urls_and_does_not_reindex_citations(self):
        spec = DocumentaryGateTests().spec()
        spec['research_urls'].insert(0, 'not-http')
        spec['items'][0]['research_refs'] = ['R4']
        errors = self.run_gate(spec)
        self.assertIn('AUTONOMOUS_RESEARCH_URL_LIST_INVALID:synthetic', errors)
        self.assertFalse(any('BEAT_WITHOUT_RESOLVABLE' in e for e in errors))


if __name__ == '__main__':
    unittest.main()
