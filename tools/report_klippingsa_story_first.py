"""Assemble actual DEV-only implementation evidence without reading credentials."""
from pathlib import Path
import hashlib
import json

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'reports/klippingsa_story_first'


def main():
    result=json.loads((OUT/'bot_run.log').read_text(encoding='utf-8-sig'))
    config=json.loads((ROOT/'config/klippingsa_story_first.json').read_text(encoding='utf-8'))
    verification=json.loads((OUT/'latest_verification.json').read_text(encoding='utf-8'))
    paths=['bot.py','klippingsa_story_entry.py','klippingsa_model_policy.py','klippingsa_story_first.py',
           'flow_check.py','klippingsa_story_overlays.py','klippingsa_story_visuals.py',
           'config/klippingsa_story_first.json','dossiers/klippingsa_story_first.json',
           'tools/prepare_klippingsa_story_demo.py','tools/verify_klippingsa_story_result.py',
           'tools/report_klippingsa_story_first.py','tools/master_klippingsa_story_result.py',
           'reports/klippingsa_story_first/README.md']
    paths+=['tests/'+name for name in ['test_klippingsa_story_entry.py','test_klippingsa_model_policy.py',
             'test_klippingsa_story_first.py','test_klippingsa_flow_check.py',
             'test_klippingsa_story_overlays.py','test_klippingsa_story_visuals.py']]
    files=[]
    for name in paths:
        path=ROOT/name
        files.append({'path':str(path),'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
                      'change':'small opt-in hook; preexisting edits preserved' if name=='bot.py' else 'new KlippingSA-specific file'})
    report={'workspace':str(ROOT),'status':verification.get('status'),'done_criteria_met':verification.get('status')=='PASS',
        'default_enabled':config['enabled'],
        'publication_enabled':False,'upload_enabled':False,'paid_api_calls':0,'runpod_actions':0,
        'production_repository_accessed':False,'original_shared_config_modified':False,
        'files_changed':files,'actual_bot_run':result,'verification':verification,
        'test_logs':{name:(OUT/name).read_text(encoding='utf-8-sig') for name in ['new_regression.log','legacy_regression.log']},
        'test_scope':'Targeted new offline tests plus related legacy cut/style/compiler/scheduler regressions; not full concurrent working-tree suite.',
        'commands':['py -3.11 -B tools/prepare_klippingsa_story_demo.py',
                    'py -3.11 -B bot.py run (story-first and historical cached-voice environment switches enabled only for the command)',
                    'py -3.11 -B -m pytest -q (six new suites with unique DEV basetemp)',
                    'py -3.11 -B -m pytest -q test_cut_scorer.py test_style_fingerprint.py test_edit_compiler_batched_zoompan.py test_edit_compiler_timeout.py test_gemini_request_scheduler.py',
                    'py -3.11 -B tools/verify_klippingsa_story_result.py',
                    'Actual FFmpeg visual graph smoke; argv recorded in visual_graph_smoke.json'],
        'reused_existing_modules':['cut_scorer.snap_cut','edit_compiler.map_clip_output_starts',
                                  'edit_compiler.intersects','style_fingerprint.fingerprint_video',
                                  'style_fingerprint.style_distance'],
        'voice_execution':{'mode':'Local replay of historical receipt-bound Chatterbox raw WAVs',
                           'historical_reference_not_current_channel_profile':True,
                           'new_synthesis_performed':False,'azure_executed':False,'kokoro_executed':False,
                           'cloned_voice_stored_default':False,'explicit_replay_opt_in_used':True},
        'model_execution':{'mode':'Grounded prepared story script, no network model calls',
                           'policy':'Gemini Flash >=3; bounded quota fallback tested offline',
                           'live_model_fallback_verified':False},
        'remaining_weaknesses':['Actual style distances remain outside unchanged maximum .35; DONE criteria are not met',
                               'Repeated long-form inset adds little story context; attribution is small',
                               'Short composition has excessive blurred area and slow conversational pacing',
                               'Source quotations and word captions are ASR-derived and need listening verification',
                               'No independent truth finding or semantic model approval',
                               'Fresh Azure/Kokoro synthesis and live model fallback not exercised',
                               'Fresh trend discovery not exercised; demo uses attributed historical source',
                               'Optional flash transitions and SFX remain off; no flash/SFX assets were generated'],
        'prior_failed_review_evidence':str(OUT/'first_render_timing_defects.json'),
        'professional_editorial_quality_certified':False}
    resumed=OUT/'mastered_result.json'
    if resumed.is_file():
        report['resumed_audio_mastering']=json.loads(resumed.read_text(encoding='utf-8'))
        report['commands'].append('py -3.11 -B tools/master_klippingsa_story_result.py (audio-only resume; video encoding preserved)')
    path=OUT/'IMPLEMENTATION_REPORT.json';path.write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps({'report':str(path),'status':report['status'],'default_enabled':config['enabled'],
                      'media':[{'kind':m['kind'],'path':m['path'],'flow_status':m['flow_status']} for m in verification['media']]}))


if __name__=='__main__':
    main()
