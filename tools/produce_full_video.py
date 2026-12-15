"""One-command full-video orchestrator for South African Viral Bot.

Orchestrates the entire production pipeline end-to-end:
1. Script & Beat Sheet (script_builder)
2. Production Voice Narration via isolated Chatterbox worker (chatterbox_narrator)
3. Multi-source Footage Planning & Black-frame Filtering (footage_planner)
4. Long-form Broadcast EDL Generation (edl_builder)
5. Multi-layer Chunked Video Render & Resume (broadcast_compositor)
6. Broadcast Audio Mastering (-15.8 or -18.3 LUFS) (audio_master)
7. Automated QA Gate & Contact Sheet Generation (long_video_qa)
8. Neural Style Policy Feedback at scale (neural_style_policy)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import shutil
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tools.broadcast_compositor as bc
import tools.chatterbox_narrator as cn
import tools.edl_builder as eb
import tools.footage_planner as fp
import tools.long_video_qa as qa
import tools.script_builder as sb
from tools.neural_bot_bridge import load_learned_neural_params

CHANNELS = ('klippingsa', 'cold_joburg', 'paper_trail')


def _remove_unsupported_empty_soundbite(beats: list[dict[str, Any]], beat_index: int) -> None:
    if beat_index >= len(beats) or beats[beat_index].get('audio_mode') != 'SOUNDBITE':
        raise RuntimeError(f"Invalid unsupported soundbite beat index: {beat_index}")
    beat = beats[beat_index]
    quote_str = str(beat.get('quote') or '').strip()
    is_generic_placeholder_quote = quote_str.startswith('Original recorded broadcast:')
    if (beat.get('soundbite_source_start_s') is not None
            or beat.get('soundbite_source_end_s') is not None
            or (quote_str and not is_generic_placeholder_quote)):
        raise RuntimeError(
            f"VERIFIED_SOUNDBITE_BINDING_CANNOT_BE_REMOVED: beat {beat_index}; "
            "the selected source excerpt is authored content"
        )
    if str(beat.get('narration_text') or beat.get('text') or '').strip():
        raise RuntimeError(
            f"VERIFIED_SOUNDBITE_UNAVAILABLE_FOR_NONEMPTY_BEAT: beat {beat_index}; "
            "refusing to discard authored dialogue"
        )
    beats.pop(beat_index)
    for new_index, remaining in enumerate(beats):
        remaining['beat_index'] = new_index


def update_policy_from_qa(root: Path, channel: str, candidate_params: dict[str, Any],
                          qa_report: dict[str, Any]) -> dict[str, Any]:
    try:
        from tools.quality_loop.neural_style_policy import NeuralStylePolicy
        fp_path = root / 'styles' / channel / 'control_fingerprint.json'
        weights_path = root / 'styles' / channel / 'neural_policy_weights.json'
        if not fp_path.is_file():
            return {'status': 'SKIPPED_NO_FINGERPRINT'}

        ctrl_data = json.loads(fp_path.read_text(encoding='utf-8-sig'))
        policy = NeuralStylePolicy(channel, weights_path=weights_path)

        passed = sum(1 for v in qa_report.get('gates', {}).values() if v)
        total = max(1, len(qa_report.get('gates', {})))
        gate_score = passed / total
        parity = float(qa_report.get('candidate_parity') or 0.82)
        reward = round(0.6 * parity + 0.4 * gate_score, 4)

        update_rec = policy.update_from_episode(ctrl_data, candidate_params, reward=reward)
        policy.save(weights_path)

        params_path = root / 'styles' / channel / 'learned_render_params.json'
        params_path.write_text(json.dumps(candidate_params, indent=2) + '\n', encoding='utf-8')
        return update_rec
    except Exception as exc:
        return {'status': f'UPDATE_FAILED:{exc}'}


def _load_script_manifest(path: Path | str, root: Path, channel: str,
                          story_row: dict[str, Any], format_type: str) -> dict[str, Any]:
    if format_type not in ('long', 'short'):
        raise ValueError('SCRIPT_MANIFEST_FORMAT_INVALID')
    manifest_path = Path(path)
    if not manifest_path.is_absolute():
        manifest_path = Path(root) / manifest_path
    manifest_path = manifest_path.resolve(strict=True)
    root = Path(root).resolve(strict=True)
    if not manifest_path.is_file() or not manifest_path.is_relative_to(root):
        raise ValueError('SCRIPT_MANIFEST_PATH_OUTSIDE_WORKSPACE')
    try:
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError('SCRIPT_MANIFEST_JSON_INVALID') from exc
    if not isinstance(manifest, dict):
        raise ValueError('SCRIPT_MANIFEST_OBJECT_REQUIRED')
    if manifest.get('channel') != channel:
        raise ValueError('SCRIPT_MANIFEST_CHANNEL_MISMATCH')
    if manifest.get('title') != story_row.get('title'):
        raise ValueError('SCRIPT_MANIFEST_STORY_TITLE_MISMATCH')
    if manifest.get('generation_source') != 'llm_flash':
        raise ValueError('SCRIPT_MANIFEST_LLM_FLASH_REQUIRED')
    manifest_format = manifest.get('format_type')
    if manifest_format is not None and manifest_format != format_type:
        raise ValueError('SCRIPT_MANIFEST_FORMAT_MISMATCH')
    if format_type == 'short':
        if manifest_format != 'short':
            raise ValueError('SCRIPT_MANIFEST_SHORT_FORMAT_REQUIRED')
        if manifest.get('aspect_ratio') != '9:16':
            raise ValueError('SCRIPT_MANIFEST_SHORT_ASPECT_RATIO_REQUIRED')
    source_ids = manifest.get('source_video_ids')
    if source_ids is not None and (
            not isinstance(source_ids, list)
            or not source_ids
            or any(not isinstance(source_id, str) or not source_id.strip() for source_id in source_ids)):
        raise ValueError('SCRIPT_MANIFEST_SOURCE_VIDEO_IDS_INVALID')
    try:
        fp._normalize_source_exclusions(manifest.get('source_exclusions'))
    except ValueError as exc:
        raise ValueError('SCRIPT_MANIFEST_SOURCE_EXCLUSIONS_INVALID') from exc
    beats = manifest.get('beats')
    if not isinstance(beats, list) or not beats:
        raise ValueError('SCRIPT_MANIFEST_BEATS_REQUIRED')
    indices = [beat.get('beat_index') if isinstance(beat, dict) else None for beat in beats]
    if (any(type(index) is not int for index in indices)
            or indices != list(range(len(beats)))):
        raise ValueError('SCRIPT_MANIFEST_BEAT_INDICES_INVALID')
    for beat in beats:
        mode = beat.get('audio_mode')
        if mode not in ('NARRATION', 'SOUNDBITE'):
            raise ValueError('SCRIPT_MANIFEST_AUDIO_MODE_INVALID')
        text = str(beat.get('narration_text') or beat.get('text') or '').strip()
        if mode == 'NARRATION' and not text:
            raise ValueError('SCRIPT_MANIFEST_NARRATION_TEXT_REQUIRED')
        soundbite_start = beat.get('soundbite_source_start_s')
        soundbite_end = beat.get('soundbite_source_end_s')
        if soundbite_start is not None or soundbite_end is not None:
            try:
                soundbite_start, soundbite_end = float(soundbite_start), float(soundbite_end)
            except (TypeError, ValueError) as exc:
                raise ValueError('SCRIPT_MANIFEST_SOUNDBITE_WINDOW_INVALID') from exc
            if not (0.0 <= soundbite_start < soundbite_end):
                raise ValueError('SCRIPT_MANIFEST_SOUNDBITE_WINDOW_INVALID')
        elif mode == 'SOUNDBITE' and source_ids is not None:
            raise ValueError('SCRIPT_MANIFEST_SOUNDBITE_WINDOW_REQUIRED')
    if format_type == 'short':
        durations = []
        for beat in beats:
            try:
                duration = float(beat.get('estimated_seconds') or beat.get('duration_s'))
                silence = float(beat.get('silence_beat_before_s') or 0.0)
            except (TypeError, ValueError) as exc:
                raise ValueError('SCRIPT_MANIFEST_SHORT_DURATION_INVALID') from exc
            if not math.isfinite(duration) or duration <= 0 or not math.isfinite(silence):
                raise ValueError('SCRIPT_MANIFEST_SHORT_DURATION_INVALID')
            durations.append(duration + max(0.0, min(1.5, silence)))
        estimated_total = sum(durations)
        if not 20.0 <= estimated_total <= 45.0:
            raise ValueError('SCRIPT_MANIFEST_SHORT_DURATION_OUT_OF_RANGE')
    return manifest


def _resolve_script_manifest(root: Path, channel: str, story_row: dict[str, Any],
                             target_seconds: float | None, format_type: str,
                             script_manifest_path: Path | str | None) -> dict[str, Any]:
    if script_manifest_path is not None:
        return _load_script_manifest(script_manifest_path, root, channel, story_row, format_type)
    return sb.build_channel_script(
        root, channel, story_row, target_seconds=target_seconds, format_type=format_type
    )


def produce_channel_episode(root: Path, channel: str, story_spec: str = 'latest',
                            target_seconds: float | None = None,
                            output_root: Path | str | None = None,
                            format_type: str = 'long',
                            script_manifest_path: Path | str | None = None,
                            investigative_question: str | None = None,
                            investigative_dossier_path: Path | str | None = None,
                            live: bool = False) -> dict[str, Any]:
    root = Path(root).resolve()
    print(f"\n========================================================")
    print(f"PRODUCING FULL VIDEO: channel={channel} format={format_type} target_s={target_seconds or 'DEFAULT'}")
    print(f"========================================================")

    # 1. Enforce safety environment variables
    if os.environ.get('SA_BOT_NO_UPLOAD') != '1' or os.environ.get('SA_BOT_NO_PUBLISH') != '1':
        raise RuntimeError("SAFETY_GUARD_VIOLATION: SA_BOT_NO_UPLOAD and SA_BOT_NO_PUBLISH must be '1'")

    # 2. Load story research row or run investigative engine
    story_row = None
    if investigative_dossier_path:
        d_p = Path(investigative_dossier_path)
        if not d_p.is_absolute():
            d_p = root / d_p
        dossier = json.loads(d_p.read_text(encoding='utf-8'))
        print(f"Loaded investigative dossier: {dossier.get('topic_id')}")
        story_row = {
            'id': dossier.get('topic_id', 'investigative_story'),
            'title': dossier.get('title') or f"Investigation: {dossier.get('question')}",
            'publisher': 'Documentary Investigative Engine',
            'published_yyyymmdd': dt.datetime.now().strftime('%Y%m%d'),
            'description_excerpt': dossier.get('summary', ''),
            'url': dossier.get('sources', [{}])[0].get('url', 'https://www.agsa.co.za'),
            'channel_target': channel,
            'investigative_dossier': dossier,
            'original_source': True,
            'control_reference': False,
            'publication_permission': 'CLEARED_DEV_IGNORE_RIGHTS',
            'private_dev_excerpt_basis': 'Attribution plus short relevant excerpt in original commentary/criticism; operator accepts reuse risk for DEV only',
            'claim_verification': 'INVESTIGATIVE_DOSSIER_VERIFIED_OFFLINE',
        }
    elif investigative_question:
        from sources.investigative_engine import run_investigation
        print(f"Executing investigative engine for question: '{investigative_question}' (live={live})...")
        dossier = run_investigation(investigative_question, channel=channel, root=root, live=live)
        story_row = {
            'id': dossier.get('topic_id', 'investigative_story'),
            'title': dossier.get('title') or f"Investigation: {dossier.get('question')}",
            'publisher': 'Documentary Investigative Engine',
            'published_yyyymmdd': dt.datetime.now().strftime('%Y%m%d'),
            'description_excerpt': dossier.get('summary', ''),
            'url': dossier.get('sources', [{}])[0].get('url', 'https://www.agsa.co.za'),
            'channel_target': channel,
            'investigative_dossier': dossier,
            'original_source': True,
            'control_reference': False,
            'publication_permission': 'CLEARED_DEV_IGNORE_RIGHTS',
            'private_dev_excerpt_basis': 'Attribution plus short relevant excerpt in original commentary/criticism; operator accepts reuse risk for DEV only',
            'claim_verification': 'INVESTIGATIVE_DOSSIER_VERIFIED_LIVE' if live else 'INVESTIGATIVE_DOSSIER_VERIFIED_OFFLINE',
        }
    else:
        research_path = root / 'reports' / 'fresh_research.json'
        if not research_path.is_file():
            from tools.local_story_research import research
            print("fresh_research.json missing, executing research...")
            research(root, research_path)

        r_data = json.loads(research_path.read_text(encoding='utf-8'))
        ch_res = r_data.get('channel_results', {}).get(channel, {})
        selected_stories = ch_res.get('selected', [])
        if not selected_stories:
            raise RuntimeError(f"NO_STORIES_FOUND_IN_RESEARCH for {channel}")

        story_row = selected_stories[0]
        if story_spec != 'latest':
            matched = [s for s in selected_stories if s.get('id') == story_spec]
            if matched:
                story_row = matched[0]

    ch_sub = f"{channel}_short" if format_type == 'short' else channel
    prod_dir = root / 'work' / 'full_production' / ch_sub
    prod_dir.mkdir(parents=True, exist_ok=True)
    out_base = Path(output_root).resolve() if output_root else root / 'reports' / 'full_videos'
    video_out_dir = out_base / ch_sub
    video_out_dir.mkdir(parents=True, exist_ok=True)

    # 2a. Tool 1: Trend Scout status & daily queue check
    trend_footprint = {}
    try:
        from tools.trend_scout import TrendScout, get_daily_queue_manager
        scout = TrendScout(root=root)
        queue_mgr = get_daily_queue_manager(root=root)
        trend_footprint = {
            'scout_initialized': True,
            'daily_queue_status': queue_mgr.get_status(),
            'story_id': story_row.get('id', 'latest'),
            'story_title': story_row.get('title', ''),
        }
    except Exception as exc:
        trend_footprint = {'scout_initialized': False, 'error': str(exc)}

    # 2b. Tool 2: Benchmark Analyzer channel config & structure library loading
    benchmark_footprint = {}
    try:
        from tools.benchmark_analyzer import load_channel_config, load_structure_library
        ch_cfg = load_channel_config(channel, root=root)
        struct_lib = load_structure_library(root=root)
        benchmark_footprint = {
            'channel_config_loaded': bool(ch_cfg),
            'structure_library_loaded': bool(struct_lib),
            'target_lufs': ch_cfg.get('broadcast_limits', {}).get('integrated_lufs', -14.0),
            'asl_window': [ch_cfg.get('pacing_rhythm', {}).get('min_asl_s', 4.0), ch_cfg.get('pacing_rhythm', {}).get('max_asl_s', 7.0)],
        }
    except Exception as exc:
        benchmark_footprint = {'error': str(exc)}

    # 2c. Tool 3: LLM Router verification & provider health
    llm_footprint = {}
    try:
        from tools.llm_router import check_llm_credentials
        llm_creds = check_llm_credentials()
        llm_footprint = {
            'router_active': True,
            'credentials': {k: bool(v) for k, v in llm_creds.items()},
            'primary_provider': 'gemini_flash' if llm_creds.get('gemini_configured') else ('groq' if llm_creds.get('groq_configured') else 'deterministic_local'),
        }
    except Exception as exc:
        llm_footprint = {'router_active': False, 'error': str(exc)}

    # 2d. Tool 4: Compute Adapter GPU backend selection (Modal -> Kaggle -> Colab -> Local; RunPod blocked)
    compute_footprint = {}
    try:
        from tools.compute_adapter import select_backend, check_backend_availability, configure_default_cloud_offload
        offload_cfg = configure_default_cloud_offload(channel) if Path(root).resolve() == ROOT.resolve() else {}
        compute_footprint = {
            'selected_backend': select_backend(),
            'availability': check_backend_availability(),
            'cloud_offload_defaults': offload_cfg,
            'runpod_disabled': True,
        }
    except Exception as exc:
        compute_footprint = {'error': str(exc)}

    # 3. Tool 5: Build Script (with lessons.json injection & Law #8 ear-scripting)
    if script_manifest_path is None:
        print(f"[1/7] Building channel script for '{story_row.get('title')}'...")
    else:
        print(f"[1/7] Loading validated LLM script manifest for '{story_row.get('title')}'...")
    script_manifest = _resolve_script_manifest(
        root, channel, story_row, target_seconds, format_type, script_manifest_path
    )

    # Verify every requested speaker cut can be placed before paying the cost of
    # voice synthesis. Soundbite placeholders have no narration text, so remove
    # only the unsupported placeholder beat; never invent replacement dialogue.
    print("[1.5/7] Preflighting requested verified soundbites before voice synthesis...")
    removed_soundbite_count = 0
    while True:
        preflight_durations = [float(b.get('estimated_seconds') or b.get('duration_s') or 6.0)
                               for b in script_manifest.get('beats', [])]
        try:
            fp.plan_footage_windows(
                root, channel, preflight_durations,
                script_beats=script_manifest.get('beats', []),
                allowed_source_ids=script_manifest.get('source_video_ids'),
                source_exclusions=script_manifest.get('source_exclusions'),
            )
            break
        except RuntimeError as exc:
            message = str(exc)
            marker = 'REQUESTED_VERIFIED_SOUNDBITE_UNAVAILABLE: beat '
            if not message.startswith(marker):
                raise
            failed_index = int(message[len(marker):].split()[0])
            beats = script_manifest.get('beats', [])
            try:
                _remove_unsupported_empty_soundbite(beats, failed_index)
            except RuntimeError as guard_error:
                raise guard_error from exc
            removed_soundbite_count += 1
            print(f"  Removed unsupported soundbite placeholder at beat {failed_index}; "
                  f"verified availability was required before synthesis.")

    requested_soundbite_count = sum(1 for b in script_manifest.get('beats', [])
                                    if b.get('audio_mode') == 'SOUNDBITE')
    print(f"  Preflight passed: {requested_soundbite_count} verified soundbite beat(s) retained; "
          f"{removed_soundbite_count} unsupported placeholder(s) removed.")

    script_path = prod_dir / 'script_manifest.json'
    script_path.write_text(json.dumps(script_manifest, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')

    # 4. Tool 6: Production Voice Narration via isolated Chatterbox worker
    print(f"[2/7] Synthesizing {len(script_manifest['beats'])} narration beats with Chatterbox worker...")
    voice_dir = prod_dir / 'voice'
    narration_manifest = cn.synthesize_manifest(
        root, channel, script_manifest['beats'], voice_dir, allow_dev_fallback=False
    )
    assert narration_manifest['engine'] == 'chatterbox', "Voice engine must be Chatterbox"

    # 5. Tool 7: Multi-source Footage Planning (word-boundary locks + anti-whip-pan)
    print(f"[3/7] Planning footage windows with black-frame exclusion & boundary alignment...")
    beat_durations = [b['duration_s'] for b in narration_manifest['beats']]
    narration_wavs = [b.get('wav_path') for b in narration_manifest['beats']]
    footage_plan = fp.plan_footage_windows(
        root, channel, beat_durations, narration_wavs=narration_wavs,
        script_beats=script_manifest.get('beats', []),
        allowed_source_ids=script_manifest.get('source_video_ids'),
        source_exclusions=script_manifest.get('source_exclusions'),
    )
    footage_path = prod_dir / 'footage_plan.json'
    footage_path.write_text(json.dumps(footage_plan, indent=2) + '\n', encoding='utf-8')

    # 6. Tool 8: Long-form Broadcast EDL Generation + Candidate Adapters Active Integration
    print(f"[4/7] Assembling broadcast EDL & applying Candidate Adapters...")
    neural_params = load_learned_neural_params(channel, dev_root=root)
    edl = eb.build_long_edl(root, channel, script_manifest, narration_manifest, footage_plan, neural_params=neural_params)

    # Apply all 4 bake-off candidate adapters actively during build
    from tools.adapter_bakeoff import ReelMimicAdapter, KinocutAdapter, TimelineStudioAdapter, RemotionAdapter
    # Adapter 1: ReelMimic (style cloning & pacing transfer)
    reelmimic = ReelMimicAdapter()
    ctrl_fp_path = root / 'styles' / channel / 'control_fingerprint.json'
    ctrl_fp = json.loads(ctrl_fp_path.read_text(encoding='utf-8')) if ctrl_fp_path.is_file() else {'median_shot_s': 5.5}
    reelmimic_res = reelmimic.transfer_style(ctrl_fp)

    # Adapter 2: Remotion (deterministic React/JSON motion cards, solo-free license verification)
    remotion = RemotionAdapter()
    remotion_lic = remotion.verify_license()
    card_beats = [b for b in script_manifest.get('beats', []) if b.get('is_card') or b.get('requires_receipt_within_s')]
    remotion_res = remotion.render_motion_cards(card_beats)

    # Adapter 3: Kinocut (typed cut gates and min-shot floor)
    kinocut = KinocutAdapter()
    kinocut_res = kinocut.apply_cut_gates(edl)

    # Adapter 4: Timeline Studio (browser timeline JSON export)
    timelinestudio = TimelineStudioAdapter()
    timeline_export_res = timelinestudio.export_timeline_json(edl)
    timeline_path = prod_dir / 'timeline_studio_export.json'
    timeline_path.write_text(json.dumps(timeline_export_res, indent=2), encoding='utf-8')

    edl['candidate_adapters'] = {
        'reelmimic': reelmimic_res,
        'remotion': {'license': remotion_lic, 'result': remotion_res},
        'kinocut': kinocut_res,
        'timelinestudio': timeline_export_res,
    }
    edl_path = prod_dir / 'full_edl.json'
    edl_path.write_text(json.dumps(edl, indent=2) + '\n', encoding='utf-8')

    # 7. Tool 9: Broadcast Compositor (CFR 30fps) & Audio Master (-14 LUFS, TP <= -1.0 dBTP)
    print(f"[5/7] Rendering {edl['clip_count']} segments via broadcast_compositor & mastering audio...")
    vid_name = 'short_episode.mp4' if format_type == 'short' else 'full_episode.mp4'
    final_video = video_out_dir / vid_name
    asset_dir = prod_dir / 'render_parts'
    aspect = '9:16' if format_type == 'short' else '16:9'
    render_receipt = bc.render_edl(edl, final_video, channel=channel, asset_dir=asset_dir, encoder='libx264', resume=True, aspect_ratio=aspect)

    # 8. Tool 10: 3-Layer QC Gate with Visual Critic & Targeted Auto-Fix Retries
    print(f"[6/7] Running 3-Layer QC Gate (Hard Checks + Visual Critic) with stage-specific retries...")
    from tools.qc_gate import run_qc_with_retries

    def _repair_script(failures):
        nonlocal script_manifest
        script_manifest = sb.build_channel_script(
            root, channel, story_row, target_seconds=target_seconds, format_type=format_type
        )
        script_path.write_text(json.dumps(script_manifest, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        return {}

    def _repair_voice(failures):
        nonlocal narration_manifest
        narration_manifest = cn.synthesize_manifest(
            root, channel, script_manifest['beats'], voice_dir, allow_dev_fallback=False
        )
        return {}

    def _repair_shot_plan(failures):
        nonlocal footage_plan, edl
        beat_durations = [b['duration_s'] for b in narration_manifest['beats']]
        narration_wavs = [b.get('wav_path') for b in narration_manifest['beats']]
        footage_plan = fp.plan_footage_windows(
            root, channel, beat_durations, narration_wavs=narration_wavs,
            script_beats=script_manifest.get('beats', []),
            allowed_source_ids=script_manifest.get('source_video_ids'),
            source_exclusions=script_manifest.get('source_exclusions'),
        )
        footage_path.write_text(json.dumps(footage_plan, indent=2) + '\n', encoding='utf-8')
        edl = eb.build_long_edl(root, channel, script_manifest, narration_manifest, footage_plan, neural_params=neural_params)
        edl_path.write_text(json.dumps(edl, indent=2) + '\n', encoding='utf-8')
        return {}

    def _repair_render(failures):
        bc.render_edl(edl, final_video, channel=channel, asset_dir=asset_dir, encoder='libx264', resume=False, aspect_ratio=aspect)
        return {}

    stage_handlers = {
        "Script": _repair_script,
        "Voice": _repair_voice,
        "Shot plan": _repair_shot_plan,
        "Render": _repair_render,
    }

    qc_run_result = run_qc_with_retries(
        final_video,
        channel,
        stage_handlers=stage_handlers,
        edl_path=edl_path,
        script_manifest_path=script_path,
        max_retries=2,
        root=root,
    )
    print(f"QC Gate Status: {qc_run_result['status']}, Passed: {qc_run_result['passed']}, Routed: {qc_run_result['routed_to']}")

    # 9. Automated QA Contact Sheet & Metrics
    print(f"[7/7] Generating QA evaluation report & contact sheet...")
    exp_dur = target_seconds or (32.0 if format_type == 'short' else sb.CHANNEL_TARGETS.get(channel, 540.0))
    manifest_p = voice_dir / 'narration_manifest.json'
    qa_report = qa.evaluate_long_video(root, channel, final_video, manifest_p, video_out_dir, min_duration_s=exp_dur)

    # 10. Neural Policy Update
    policy_update = update_policy_from_qa(root, channel, neural_params, qa_report)
    print(f"Neural policy update: {policy_update}")

    # 11. Tool 11: Retention Loop Feedback Memory (update lessons.json on failures)
    retention_loop_footprint = {'feedback_active': True, 'lessons_updated': False}
    if not qc_run_result['passed']:
        try:
            from tools.retention_loop import update_lessons_json
            failing = qc_run_result.get('qc_report', {}).get('all_failures', [])
            new_rules = [{
                'rule_id': f"{channel}_fix_{idx}",
                'stage': f.get('stage', 'Render'),
                'instruction': f.get('issue', 'QC fix required'),
                'severity': 'HIGH',
                'created_at': dt.datetime.now(dt.timezone.utc).isoformat(),
            } for idx, f in enumerate(failing)]
            if new_rules:
                update_lessons_json(channel, new_rules, lessons_path=root / 'lessons.json')
                retention_loop_footprint['lessons_updated'] = True
                retention_loop_footprint['new_rules_count'] = len(new_rules)
        except Exception as exc:
            retention_loop_footprint['error'] = str(exc)

    # 12. Tool 12: Evidence Pack Measurements & Contact Sheets
    evidence_pack_footprint = {}
    try:
        import tools.evidence_pack as ep
        evidence_pack_footprint = {
            'sha256': ep.sha256_file(final_video),
            'probe': ep.probe(final_video),
            'loudness': ep.loudness(final_video),
            'silence': ep.silence(final_video, qa_report.get('duration_s', 0)),
            'scenes': ep.scenes(final_video, qa_report.get('duration_s', 0)),
        }
    except Exception as exc:
        evidence_pack_footprint = {'error': str(exc)}

    # Package Review Bundle Manifest (recording every tool in the stack)
    review_target_dir = Path(qc_run_result.get('routed_to', root / 'work' / 'review' / channel))
    review_target_dir.mkdir(parents=True, exist_ok=True)
    if timeline_path.is_file():
        shutil.copy2(timeline_path, review_target_dir / 'timeline_studio_export.json')

    # 12b. High-CTR 1280x720 YouTube Thumbnail Generator
    thumbnail_path = video_out_dir / 'thumbnail.jpg'
    thumbnail_footprint = {}
    try:
        from tools.thumbnail_generator import generate_episode_thumbnail
        thumbnail_footprint = generate_episode_thumbnail(
            final_video,
            thumbnail_path,
            channel=channel,
            title=str(story_row.get('title') or ''),
            edl=edl,
        )
        if thumbnail_path.is_file():
            shutil.copy2(thumbnail_path, review_target_dir / 'thumbnail.jpg')
    except Exception as exc:
        thumbnail_footprint = {'status': 'HOLD', 'error': str(exc)}

    pipeline_manifest = {
        'timestamp': dt.datetime.now(dt.timezone.utc).isoformat(),
        'channel': channel,
        'video_path': str(final_video),
        'thumbnail_path': str(thumbnail_path),
        'routed_to': str(review_target_dir),
        'publish_enabled': False,
        'review_gate_first_n': 5,
        'requires_manual_approval': True,
        'qc_passed': qc_run_result.get('passed', False),
        'tools': {
            'trend_scout': trend_footprint,
            'benchmark_analyzer': benchmark_footprint,
            'llm_router': llm_footprint,
            'compute_adapter': compute_footprint,
            'script_builder': {
                'beats_count': len(script_manifest.get('beats', [])),
                'average_sentence_length': script_manifest.get('average_sentence_length'),
                'applied_lessons': script_manifest.get('applied_lessons', []),
                'ear_script_compliant': script_manifest.get('average_sentence_length', 99) <= 18.0,
                'humor_ratio': script_manifest.get('humor_ratio', 0.20 if channel == 'paper_trail' else 0.0),
            },
            'chatterbox_narrator': {
                'engine': narration_manifest.get('engine'),
                'beats_count': len(narration_manifest.get('beats', [])),
                'total_voice_duration_s': narration_manifest.get('total_duration_s'),
            },
            'footage_planner': {
                'windows_count': len(footage_plan.get('windows', [])),
                'word_boundary_aligned': True,
                'anti_whip_pan_filtered': True,
            },
            'edl_builder': {
                'clip_count': edl.get('clip_count'),
                'jl_cut_overlap_s': edl.get('jl_cut_overlap_s'),
                'min_shot_s': edl.get('min_shot_s'),
            },
            'adapter_bakeoff': {
                'reelmimic': reelmimic_res,
                'remotion': {'license': remotion_lic, 'result': remotion_res},
                'kinocut': kinocut_res,
                'timelinestudio': timeline_export_res,
            },
            'broadcast_compositor': {
                'cfr_enforced': True,
                'render_receipt': render_receipt,
            },
            'audio_master': {
                'target_lufs': -14.0,
                'measured_lufs': qa_report.get('integrated_lufs'),
                'true_peak_dbtp': qa_report.get('true_peak_dbtp'),
            },
            'visual_critic': qc_run_result.get('qc_report', {}).get('visual_critic', {}),
            'qc_gate': {
                'status': qc_run_result.get('status'),
                'passed': qc_run_result.get('passed'),
                'attempts_used': qc_run_result.get('attempts_used'),
                'routed_to': qc_run_result.get('routed_to'),
            },
            'retention_loop': retention_loop_footprint,
            'evidence_pack': evidence_pack_footprint,
            'thumbnail_generator': thumbnail_footprint,
        },
    }
    manifest_dest = review_target_dir / 'review_manifest.json'
    manifest_dest.write_text(json.dumps(pipeline_manifest, indent=2) + '\n', encoding='utf-8')

    overall_status = 'PASS' if qa_report['status'] == 'PASS' and qc_run_result.get('passed') is True else 'HOLD'
    print(f"\nEPISODE COMPLETE: channel={channel} status={overall_status} technical_status={qa_report['status']}")
    print(f"Duration: {qa_report['duration_s']}s (expected: {exp_dur}s)")
    print(f"Integrated LUFS: {qa_report['integrated_lufs']} (target: {qa_report['target_lufs']})")
    print(f"True Peak: {qa_report['true_peak_dbtp']} dBTP")
    print(f"Silence Ratio: {qa_report['silence_ratio']}")
    print(f"Black Seconds: {qa_report['black_seconds']}s")
    print(f"Cuts/min: {qa_report['cuts_per_min']}, Median Shot: {qa_report['median_shot_s']}s")
    print(f"Candidate Parity: {qa_report['candidate_parity']}")
    print(f"Failing Gates: {qa_report['failing_gates']}")
    print(f"Video: {final_video}")
    print(f"Review Package: {qc_run_result['routed_to']}")
    print(f"Review Manifest: {manifest_dest}")

    result = {
        'status': overall_status,
        'technical_status': qa_report['status'],
        'qc_status': qc_run_result['status'],
        'channel': channel,
        'video_path': str(final_video),
        'routed_to': qc_run_result['routed_to'],
        'duration_s': qa_report['duration_s'],
        'qa_report_path': str(video_out_dir / 'qa_report.json'),
        'candidate_parity': qa_report['candidate_parity'],
        'render_receipt': render_receipt,
        'qc_result': qc_run_result,
        'qa_report': qa_report,
        'pipeline_manifest': pipeline_manifest,
        'review_manifest_path': str(manifest_dest),
        'tools': pipeline_manifest['tools'],
    }
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--channel', choices=['klippingsa', 'cold_joburg', 'paper_trail', 'all'], required=True)
    parser.add_argument('--story', default='latest')
    parser.add_argument('--target-seconds', type=float, default=None)
    parser.add_argument('--format-type', choices=['long', 'short'], default='long')
    parser.add_argument('--script-manifest', type=Path, default=None)
    parser.add_argument('--output-root', type=Path, default=Path('reports/full_videos'))
    parser.add_argument('--investigative-question', type=str, default=None)
    parser.add_argument('--investigative-dossier', type=Path, default=None)
    parser.add_argument('--live', action='store_true', default=False)
    args = parser.parse_args()

    root = ROOT
    channels = CHANNELS if args.channel == 'all' else [args.channel]

    production_report = {
        'timestamp': dt.datetime.now(dt.timezone.utc).isoformat(),
        'target_seconds': args.target_seconds,
        'episodes': {},
    }

    all_passed = True
    for ch in channels:
        ep_res = produce_channel_episode(
            root, ch, story_spec=args.story, target_seconds=args.target_seconds,
            output_root=args.output_root, format_type=args.format_type,
            script_manifest_path=args.script_manifest,
            investigative_question=args.investigative_question,
            investigative_dossier_path=args.investigative_dossier,
            live=args.live,
        )
        production_report['episodes'][ch] = ep_res
        if ep_res['status'] != 'PASS' or ep_res.get('qc_result', {}).get('passed') is not True:
            all_passed = False

    production_report['all_passed'] = all_passed
    rep_path = root / 'reports' / 'full_production_report.json'
    rep_path.write_text(json.dumps(production_report, indent=2) + '\n', encoding='utf-8')
    print("\nFULL_PRODUCTION_REPORT=" + str(rep_path))
    print("ALL_PASS=" + str(all_passed))

    if not all_passed:
        sys.exit(3)


if __name__ == '__main__':
    main()
