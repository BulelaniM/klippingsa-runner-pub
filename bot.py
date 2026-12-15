#!/usr/bin/env python3
# KLIPPINGSA_STORY_FIRST_OPT_IN: unpublished paired production; legacy run remains unchanged when off.
if __name__ == '__main__' and len(__import__('sys').argv)>1 and __import__('sys').argv[1]=='run':
    from pathlib import Path as _klip_story_Path
    from klippingsa_story_entry import dispatch as _klip_story_dispatch
    _klip_story_result=_klip_story_dispatch(_klip_story_Path(__file__).resolve().parent,__import__('sys').argv[1:])
    if _klip_story_result is not None:
        raise SystemExit(_klip_story_result)

# DEV_E2E_SAFE_ENTRYPOINT_V1: bounded local story through original renderer, never bot.py run/watch.
if __name__ == '__main__' and len(__import__('sys').argv) > 1 and __import__('sys').argv[1] == 'dev-e2e':
    import subprocess as _dev_e2e_subprocess
    import sys as _dev_e2e_sys
    from pathlib import Path as _dev_e2e_Path
    _dev_e2e_root = _dev_e2e_Path(__file__).resolve().parent
    _dev_e2e_runner = _dev_e2e_root / 'tools' / 'dev_bot_e2e.py'
    _dev_e2e_args = [_dev_e2e_sys.executable, '-B', str(_dev_e2e_runner),
                     '--dev-root', str(_dev_e2e_root), *_dev_e2e_sys.argv[2:]]
    raise SystemExit(_dev_e2e_subprocess.call(_dev_e2e_args, cwd=str(_dev_e2e_root)))

# PAPER_TRAIL_V860_ATOMIC_OPT_IN_ENTRYPOINT: review-only, no default bot behavior changes.
if __name__ == '__main__' and '--paper-trail-v860-batch' in __import__('sys').argv:
    import subprocess as _v860_subprocess
    import sys as _v860_sys
    from pathlib import Path as _v860_Path
    import datetime as _v860_datetime
    _v860_root = _v860_Path(__file__).resolve().parent
    _v860_runner = _v860_root / 'work' / 'experiments' / 'paper_trail_v860_atomic' / 'engine' / 'production_controller.py'
    _v860_out = _v860_Path.home() / 'Downloads' / ('V860_ATOMIC_' + _v860_datetime.datetime.now().strftime('%Y%m%d_%H%M%S'))
    _v860_argv = [_v860_sys.executable, '-B', str(_v860_runner), '--output', str(_v860_out)]
    raise SystemExit(_v860_subprocess.call(_v860_argv))

"""
sa_viral_bot Editorial Pro v7.6.0: animated long-form end cards, audio-safe clip seeking, transition-aware editing and private-first multi-format production.

    python bot.py doctor   # checks everything is installed and working
    python bot.py auth     # one-time YouTube login
    python bot.py run      # one full cycle (resumes a crashed cycle automatically)
    python bot.py watch    # run forever, one cycle every run_every_hours

Design: Gemini only ever *extracts and describes* real moments from real
transcripts. Code snaps every clip to exact caption boundaries, forces the
timeline order, and a second Gemini pass reviews the finished edit.
"""
# PAPER_TRAIL_V841_OFFLINE_OPT_IN_ENTRYPOINT: opt-in early route, no default behavior change.
if __name__ == '__main__' and '--paper-trail-v841-offline' in __import__('sys').argv:
    import subprocess as _pt41_subprocess
    import sys as _pt41_sys
    import datetime as _pt41_datetime
    from pathlib import Path as _pt41_Path
    _pt41_dev = _pt41_Path(__file__).resolve().parent
    _pt41_runner = _pt41_dev / 'work' / 'experiments' / 'paper_trail_v841_native_dev' / 'v841_controller.py'
    _pt41_out = _pt41_Path.home() / 'Downloads' / ('SA_VIRAL_BOT_V841_ONE_RUN_' + _pt41_datetime.datetime.now().strftime('%Y%m%d_%H%M%S'))
    _pt41_args = [_pt41_sys.executable, '-B', str(_pt41_runner), '--dev-root', str(_pt41_dev), '--report', str(_pt41_out), '--run-v840-previews', '--attempt-real-queue', '--include-stage-readonly']
    raise SystemExit(_pt41_subprocess.call(_pt41_args))
# PAPER_TRAIL_V842_ORIGINAL_ROUTER_DISCOVERY_OPT_IN: gated original router; no default-path changes.
if __name__ == '__main__' and '--paper-trail-v842-discover' in __import__('sys').argv:
    import os as _pt42_os
    import subprocess as _pt42_subprocess
    import sys as _pt42_sys
    from pathlib import Path as _pt42_Path
    _pt42_dev = _pt42_Path(__file__).resolve().parent
    _pt42_runner = _pt42_dev / 'work' / 'experiments' / 'paper_trail_v841_native_dev' / 'v842_discovery.py'
    _pt42_args = [_pt42_sys.executable, '-B', str(_pt42_runner), '--dev-root', str(_pt42_dev),
                  '--report', _pt42_os.environ['PT842_REPORT'], '--query', _pt42_os.environ['PT842_QUERY']]
    if _pt42_os.environ.get('PT842_ALLOW_ONE_QUERY') == '1':
        _pt42_args.append('--allow-one-original-router-query')
    raise SystemExit(_pt42_subprocess.call(_pt42_args))
import asyncio
import copy as _planv3_copy
try:
    import edge_tts
except ImportError:  # optional: other TTS engines can still work without edge-tts
    edge_tts = None
import csv, errno, hashlib, math
import datetime, json, os, re, shutil, subprocess, sys, textwrap, time, traceback, urllib.request
from difflib import SequenceMatcher
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading
from typing import Any

try:
    import editorial_vision
except Exception:  # visual intelligence remains optional on minimal deployments
    editorial_vision = None

try:
    import short_reframe
except Exception:  # dynamic crop expressions are optional; static crops remain safe
    short_reframe = None

try:
    import editorial_formats
except Exception:  # editorial format helpers are optional only for legacy operation
    editorial_formats = None

try:
    import stock_media
except Exception:  # stock media is optional; the core edit must still work without API keys
    stock_media = None

try:
    import media_ingestion
except Exception:
    media_ingestion = None

try:
    import super_resolution
except Exception:
    super_resolution = None

try:
    import social_receipts
except Exception:
    social_receipts = None

try:
    import thumbnail_engine
except Exception:
    thumbnail_engine = None

try:
    import cut_scorer
except Exception:  # new deterministic cut timing remains optional for legacy configs
    cut_scorer = None

try:
    import smooth_renderer
except Exception:
    smooth_renderer = None

try:
    import transition_planner
except Exception:
    transition_planner = None

try:
    import join_judge
except Exception:
    join_judge = None

try:
    import style_profile
except Exception:
    style_profile = None

try:
    import edit_telemetry
except Exception:
    edit_telemetry = None

try:
    import edit_director
    import entity_assets
    import fx_library
    import edit_compiler
except Exception as _edit_layer_import_error:
    edit_director = entity_assets = fx_library = edit_compiler = None
    _EDIT_LAYER_IMPORT_ERROR = _edit_layer_import_error
else:
    _EDIT_LAYER_IMPORT_ERROR = None

try:
    import shorts_effects
except Exception:
    shorts_effects = None

try:
    import longform_pacing
except Exception:
    longform_pacing = None

try:
    import story_motion_planner
except Exception:
    story_motion_planner = None

try:
    from pydantic import BaseModel
except ImportError:  # only for offline self-test; real runs have pydantic via google-genai
    BaseModel = object

ROOT = Path(os.environ.get("SA_BOT_ROOT") or Path(__file__).resolve().parent)
PIPELINE_VERSION = "7.6.1"

# ==============================================================================
# BIBLE TOOL REGISTRY & CANDIDATE ADAPTERS
# Load modules independently so one optional import cannot erase working tools.
from klippingsa_live_policy import load_bible_registry
BIBLE_TOOL_REGISTRY, BIBLE_TOOL_UNAVAILABLE, BIBLE_ADAPTERS, BIBLE_ADAPTER_UNAVAILABLE = load_bible_registry()


def run_bot_bible_pipeline(
    channel: str = "paper_trail",
    story_spec: str = "latest",
    target_seconds: float | None = None,
    output_root: Path | str | None = None,
    format_type: str = "long",
    investigative_question: str | None = None,
    investigative_dossier_path: Path | str | None = None,
    live: bool = False,
    **kwargs
) -> dict[str, Any]:
    """Execute the full 11-stage South African Viral Bot Bible Pipeline under safety locks."""
    if os.environ.get("SA_BOT_NO_UPLOAD") != "1" or os.environ.get("SA_BOT_NO_PUBLISH") != "1":
        raise RuntimeError("SAFETY_GUARD_VIOLATION: SA_BOT_NO_UPLOAD and SA_BOT_NO_PUBLISH must be '1'")

    import tools.produce_full_video as pfv
    return pfv.produce_channel_episode(
        ROOT,
        channel,
        story_spec=story_spec,
        target_seconds=target_seconds,
        output_root=output_root,
        format_type=format_type,
        investigative_question=investigative_question,
        investigative_dossier_path=investigative_dossier_path,
        live=live,
        **kwargs
    )


def run_autonomous_live_pipeline(
    channel: str = "paper_trail",
    story_spec: str = "latest",
    *,
    skip_render_if_verified: bool = True,
    service: Any = None,
    root: Path | str | None = None,
    allow_upload: bool = True,
) -> dict[str, Any]:
    """Full autonomous live loop for paper_trail:
    Chains all 12 tools + 1280x720 thumbnail generator + Modal/Kaggle offload + YouTube live upload.
    """
    base_root = Path(root).resolve() if root else ROOT.resolve()
    from tools.compute_adapter import configure_default_cloud_offload
    from tools.thumbnail_generator import generate_episode_thumbnail
    from public_publication import authorize_paper_trail, upload_paper_trail_live

    offload_state = configure_default_cloud_offload(channel)
    if allow_upload:
        auth_state = authorize_paper_trail(base_root, operation="autonomous_live_upload", format_type="long")
    else:
        auth_state = {"status": "SKIPPED_DRY_RUN", "allow_upload": False}

    if channel == "paper_trail" and os.environ.get("SA_BOT_OFFLINE") != "1" and not os.environ.get("PYTEST_CURRENT_TEST"):
        try:
            import sqlite3
            from contextlib import closing
            import analytics_learner
            from tools.paper_trail_self_improver import record_runtime_feedback, sync_learned_rules

            yt_fb = analytics_learner.fetch_youtube_analytics_feedback(base_root, channel)
            if isinstance(yt_fb, dict) and yt_fb.get("status") == "SYNCED" and int(yt_fb.get("rows") or 0) >= 3:
                rs_db = base_root / "work" / "research" / "research.sqlite3"
                if rs_db.is_file():
                    with closing(sqlite3.connect(rs_db)) as conn:
                        obs_payloads = [
                            json.loads(r[0])
                            for r in conn.execute("SELECT payload FROM extension_metrics WHERE channel=?", (channel,))
                        ]
                    pct_vals = [
                        float(p["average_view_percentage"])
                        for p in obs_payloads
                        if isinstance(p, dict) and isinstance(p.get("average_view_percentage"), (int, float))
                    ]
                    if len(pct_vals) >= 3 and (sum(pct_vals) / len(pct_vals)) < 35.0:
                        record_runtime_feedback(
                            base_root,
                            episode_id="youtube_analytics",
                            stage="youtube_analytics",
                            issue="Observed YouTube audience retention below 35%",
                            fix_rule="Tighten cold open hook, state stakes in first 15s, and accelerate forensic plate cut cadence (observed YT retention < 35%).",
                            category="packaging",
                            verified=True,
                            score_gain=5.0,
                        )
            sync_learned_rules(base_root)
        except Exception:
            pass

    video_dir = base_root / "reports" / "full_videos" / channel
    video_path = video_dir / "full_episode.mp4"
    qa_path = video_dir / "qa_report.json"
    thumb_path = video_dir / "thumbnail.jpg"
    edl_path = base_root / "work" / "full_production" / channel / "full_edl.json"

    episode_receipt: dict[str, Any] = {}
    if skip_render_if_verified and video_path.is_file() and qa_path.is_file():
        qa_data = json.loads(qa_path.read_text(encoding="utf-8"))
        if qa_data.get("status") == "PASS":
            episode_receipt = {
                "status": "PASS",
                "reused_verified_render": True,
                "video_path": str(video_path),
                "qa_report": qa_data,
                "engine": qa_data.get("engine", "v2_bravos_engine"),
            }
    if not episode_receipt:
        if channel == "paper_trail":
            from tools.paper_trail_research_engine import ResearchStopRuleBlocked
            from v2_bravos_bridge import render_paper_trail_v2
            source_txt = base_root / "dossiers" / f"{channel}_story.txt"
            try:
                if not skip_render_if_verified:
                    episode_receipt = render_paper_trail_v2(
                        source_text_or_storyboard=source_txt,
                        out_mp4=video_path,
                        fps=60,
                        proof_mode=False,
                        research_new_story=True,
                    )
                else:
                    if not source_txt.exists():
                        raise FileNotFoundError(
                            f"paper_trail story file missing: {source_txt}. Refusing to render a fixture as a real episode."
                        )
                    episode_receipt = render_paper_trail_v2(
                        source_text_or_storyboard=source_txt,
                        out_mp4=video_path,
                        fps=60,
                        proof_mode=False,
                        research_new_story=False,
                    )
            except ResearchStopRuleBlocked as stop_exc:
                print(f"RESEARCH_STOP_RULE_BLOCKED ({channel}): {stop_exc}", file=sys.stderr)
                raise
            qa_path.write_text(json.dumps(episode_receipt, indent=2), encoding="utf-8")
        else:
            import tools.produce_full_video as pfv
            episode_receipt = pfv.produce_channel_episode(
                base_root,
                channel,
                story_spec=story_spec,
                output_root=base_root / "reports" / "full_videos",
                format_type="long",
            )

    active_research_path = base_root / "dossiers" / "paper_trail_active_research.json"
    active_research: dict[str, Any] = {}
    if channel == "paper_trail" and active_research_path.is_file():
        try:
            active_research = json.loads(active_research_path.read_text(encoding="utf-8"))
        except Exception:
            active_research = {}

    story_title = (
        episode_receipt.get("story_title")
        or active_research.get("title")
        or "PUBLIC FUNDS & ACCOUNTABILITY RECEIPTS"
    )
    edl_data = None if channel == "paper_trail" else (json.loads(edl_path.read_text(encoding="utf-8")) if edl_path.is_file() else None)
    thumb_receipt = generate_episode_thumbnail(
        video_path,
        thumb_path,
        channel=channel,
        title=story_title,
        edl=edl_data,
        hook_text=active_research.get("hook_text"),
        sub_badge=active_research.get("sub_badge"),
        tag_text=active_research.get("tag_text") or ("THE PAPER TRAIL | RECEIPTS" if channel == "paper_trail" else None),
        cutout_quote=active_research.get("cutout_quote"),
    )
    if channel == "paper_trail" and thumb_path.is_file():
        review_thumb = base_root / "work" / "review" / "paper_trail" / "thumbnail.jpg"
        review_thumb.parent.mkdir(parents=True, exist_ok=True)
        review_thumb.write_bytes(thumb_path.read_bytes())
        try:
            from tools.thumbnail_generator import generate_thumbnail_variants

            generate_thumbnail_variants(
                video_path,
                thumb_path.parent / "thumbnail_variants",
                channel=channel,
                title=story_title,
                cutout_quote=active_research.get("cutout_quote"),
                count=3,
            )
        except Exception:
            pass
    if channel == "paper_trail":
        stop_gate = active_research.get("stage_11_stop_rule")
        if isinstance(stop_gate, dict) and (
            stop_gate.get("ready_to_publish") is False
            or stop_gate.get("status") == "NOT_ENOUGH_TO_PUBLISH"
        ):
            from tools.paper_trail_research_engine import ResearchStopRuleBlocked
            raise ResearchStopRuleBlocked(
                str(active_research.get("episode_id") or "paper_trail_candidate"),
                stop_gate,
            )
    pre_release_gate = (episode_receipt.get("checks") or {}).get("pre_release")
    if pre_release_gate is None and isinstance(episode_receipt.get("qa_report"), dict):
        pre_release_gate = (episode_receipt["qa_report"].get("checks") or {}).get("pre_release")
    if isinstance(pre_release_gate, dict) and pre_release_gate.get("passed", True) is False:
        raise RuntimeError("PRE_RELEASE_HARD_GATE_FAILED")
    ep_round_dir = episode_receipt.get("episode_round_dir") if isinstance(episode_receipt, dict) else None
    if ep_round_dir and thumb_path.is_file():
        try:
            round_thumb = Path(str(ep_round_dir)) / "thumbnail.jpg"
            round_thumb.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(thumb_path), str(round_thumb))
        except Exception:
            pass
    if channel == "paper_trail":
        _dangling_title_words = {
            "and", "or", "the", "of", "in", "into", "over", "under", "at", "to",
            "for", "with", "related", "by", "on", "a", "an", "from", "about",
            "after", "amid", "despite", "alleged", "unveils", "reveals", "reports", "probes",
        }
        _title_words = str(story_title or "").split()
        while len(_title_words) > 2 and _title_words[-1].rstrip(".,:-").lower() in _dangling_title_words:
            _title_words.pop()
        story_title = " ".join(_title_words).rstrip(".,:-") or str(story_title or "")
    if (
        channel == "paper_trail"
        and allow_upload
        and (not skip_render_if_verified or os.environ.get("SA_BOT_MODAL_CLOUD") == "1")
    ):
        qa_obj = episode_receipt.get("qa_report") if isinstance(episode_receipt.get("qa_report"), dict) else episode_receipt
        min_dur = float(
            os.environ.get("PAPER_TRAIL_MIN_DURATION_S")
            or (600.0 if os.environ.get("PAPER_TRAIL_LONGFORM") == "1" else 0.0)
        )
        vinfo_q = qa_obj.get("video_info") if isinstance(qa_obj.get("video_info"), dict) else {}
        dur_s = float(vinfo_q.get("duration_s") or qa_obj.get("duration_s") or 0.0)
        if dur_s <= 0.0 and video_path.is_file():
            try:
                from tools.paper_trail_pre_release_check import _probe_video

                dur_s = float((_probe_video(video_path) or {}).get("duration_s") or 0.0)
            except Exception:
                dur_s = 0.0
        vc = qa_obj.get("visual_critic") if isinstance(qa_obj.get("visual_critic"), dict) else None
        hold_reasons: list[str] = []
        if min_dur > 0.0 and dur_s > 0.0 and dur_s < min_dur:
            hold_reasons.append(f"duration {dur_s:.1f}s < min {min_dur:.1f}s")
        vc_score = None
        if vc and not vc.get("skipped"):
            if vc.get("weighted_score") is not None:
                vc_score = float(vc.get("weighted_score") or 0.0)
            elif vc.get("overall_score") is not None:
                vc_score = round(float(vc.get("overall_score") or 0.0) * 100.0, 2)
            if vc_score is not None and vc_score < 85.0:
                hold_reasons.append(f"visual_critic score {vc_score:.1f} < 85.0")
        failed_g = list((pre_release_gate or {}).get("failed_gates") or []) if isinstance(pre_release_gate, dict) else []
        if failed_g:
            hold_reasons.append(f"failed_gates={failed_g}")
        if hold_reasons:
            ep_id = str(active_research.get("episode_id") or episode_receipt.get("episode_id") or "paper_trail_live")
            try:
                from tools.paper_trail_self_improver import (
                    record_episode_retrospective,
                    record_runtime_feedback,
                    sync_learned_rules,
                )

                record_episode_retrospective(
                    base_root,
                    episode_id=ep_id,
                    verdict="HELD_LIVE_QUALITY_GATE",
                    weighted_score=float(vc_score or 0.0),
                    gates_failed=failed_g or (["G9_broken_delivery"] if min_dur > 0.0 and dur_s < min_dur else []),
                    source="live_quality_gate",
                )
                record_runtime_feedback(
                    base_root,
                    episode_id=ep_id,
                    stage="live_upload_gate",
                    issue="; ".join(hold_reasons),
                    fix_rule="Hold live public upload when episode duration or visual_critic quality fails threshold.",
                    category="delivery",
                    verified=True,
                )
                sync_learned_rules(base_root)
            except Exception:
                pass
            raise RuntimeError("PAPER_TRAIL_LIVE_QUALITY_GATE_HELD: " + "; ".join(hold_reasons))
    if not allow_upload:
        if os.environ.get("SA_BOT_OFFLINE") != "1" and not os.environ.get("PYTEST_CURRENT_TEST"):
            try:
                from tools.paper_trail_self_improver import sync_learned_rules

                sync_learned_rules(base_root)
            except Exception:
                pass
        return {
            "status": "DRY_RUN_NO_UPLOAD",
            "channel": channel,
            "authorization": auth_state,
            "compute_offload": offload_state,
            "episode_receipt": episode_receipt,
            "episode": episode_receipt,
            "thumbnail": thumb_receipt,
            "video_path": str(video_path),
            "thumbnail_path": str(thumb_path),
            "tools_registered": sorted(BIBLE_TOOL_REGISTRY.keys()),
        }
    upload_kwargs: dict[str, Any] = {
        "video_path": video_path,
        "thumbnail_path": thumb_path,
        "title": f"{story_title} | The Paper Trail",
        "service": service,
    }
    if channel == "paper_trail":
        sb_p = base_root / "dossiers" / "paper_trail_bravos_storyboard.json"
        live_d_p = base_root / "dossiers" / "paper_trail_live_dossier.json"
        sb_doc = json.loads(sb_p.read_text(encoding="utf-8-sig")) if sb_p.is_file() else {}
        live_doc = json.loads(live_d_p.read_text(encoding="utf-8-sig")) if live_d_p.is_file() else {}
        desc_parts: list[str] = []
        q_line = str(live_doc.get("question") or active_research.get("question") or story_title).strip()
        if q_line:
            desc_parts.append(q_line)
        summary_line = str(live_doc.get("summary") or "").strip()
        if summary_line and summary_line != q_line:
            desc_parts.append(summary_line[:700])
        sb_beats = [b for b in (sb_doc.get("beats") or []) if isinstance(b, dict)]
        if sb_beats:
            chapters: list[str] = ["00:00 Opening & The Paper Trail"]
            elapsed_s = 0.0
            for idx_b, b in enumerate(sb_beats):
                btype = str(b.get("type") or "").upper()
                if btype == "CHAPTER_HEADER" and elapsed_s >= 15.0:
                    vis = b.get("visual") or {}
                    ch_lbl = str(vis.get("title") or vis.get("chapter") or b.get("narration") or f"Chapter {len(chapters)}").strip()
                    ch_lbl = re.sub(r"\s+", " ", ch_lbl)[:72]
                    mm = int(elapsed_s // 60)
                    ss = int(elapsed_s % 60)
                    chapters.append(f"{mm:02d}:{ss:02d} {ch_lbl}")
                b_dur = float(b.get("duration_s") or ((b.get("duration_ms") or 0) / 1000.0) or 0.0)
                if b_dur <= 0.0:
                    words_n = len(str(b.get("narration") or "").split())
                    b_dur = max(3.5, (words_n / 2.45) + 0.6) if words_n > 0 else float(b.get("clip_duration_s") or 6.0)
                elapsed_s += b_dur
            if len(chapters) < 2:
                tl_p = video_dir / "timeline.json"
                if tl_p.is_file():
                    try:
                        tl_obj = json.loads(tl_p.read_text(encoding="utf-8"))
                        tl_beats = [tb for tb in (tl_obj.get("beats") or []) if isinstance(tb, dict)]
                        total_ms = int((tl_beats[-1].get("end_ms") or tl_beats[-1].get("duration_ms") or 0)) if tl_beats else 0
                        pip_idxs = [i for i, tb in enumerate(tl_beats) if str(tb.get("type") or "").upper() == "PIP_QUOTE"]
                        ch_list = ["00:00 — Opening Hook & R76.5M Asset Preservation Order"]
                        last_ch_ms = 0
                        def _add_tl_ch(tb_cand, lbl):
                            nonlocal last_ch_ms
                            if isinstance(tb_cand, dict):
                                mv = int(tb_cand.get("visual_start_ms") or 0)
                                if mv > last_ch_ms:
                                    last_ch_ms = mv
                                    mm_c, ss_c = divmod(max(0, mv) // 1000, 60)
                                    ch_list.append(f"{mm_c:02d}:{ss_c:02d} — {lbl}")
                        first_pip = pip_idxs[0] if len(pip_idxs) >= 1 else -1
                        second_pip = pip_idxs[1] if len(pip_idxs) >= 2 else -1
                        _add_tl_ch(tl_beats[first_pip] if first_pip >= 0 else None, "SABC News Broadcast & R73.65M Alleged Loss")
                        if first_pip >= 0:
                            _add_tl_ch(next((tb for tb in tl_beats[first_pip + 1:] if any(k in str(tb.get("narration") or "").lower() for k in ("split", "false part"))), None), "Sub-R1M Order Splitting & SIU Spokesperson Selby Makgotho")
                        trail_i = (second_pip + 1) if second_pip >= 0 else 0
                        _add_tl_ch(next((tb for tb in tl_beats[trail_i:] if any(k in str(tb.get("narration") or "").lower() for k in ("trust", "lamborghini", "porsche", "provinces")) and int(tb.get("visual_start_ms") or 0) > last_ch_ms), None), "Family Trusts, Idle Relays & Luxury Asset Trail")
                        _add_tl_ch(next((tb for tb in tl_beats if str(tb.get("role") or "").upper() == "MACRO" and total_ms > 0 and int(tb.get("visual_start_ms") or 0) >= int(total_ms * 0.45) and int(tb.get("visual_start_ms") or 0) > last_ch_ms), None), "Taxpayer Impact & Four-Party Right of Reply")
                        _add_tl_ch(next((tb for tb in tl_beats if str(tb.get("role") or "").upper() == "CLOSE" and int(tb.get("visual_start_ms") or 0) > last_ch_ms), None), "60-Day Special Tribunal Review & Closing Question")
                        if len(ch_list) >= 2:
                            chapters = ch_list
                    except Exception:
                        pass
            if len(chapters) >= 2:
                desc_parts.append("CHAPTERS:\n" + "\n".join(chapters[:12]))
        raw_sources = [s for s in (live_doc.get("sources") or []) if isinstance(s, dict) and s.get("url")]
        if raw_sources:
            cites: list[str] = []
            seen_urls: set[str] = set()
            for s in raw_sources:
                u = str(s.get("url") or "").strip()
                if not u or u in seen_urls:
                    continue
                seen_urls.add(u)
                outlet = str(s.get("outlet") or "Public Record").strip()
                stitle = re.sub(r"\s+", " ", str(s.get("title") or "Source Record")).strip()[:90]
                cites.append(f"- {outlet} — {stitle} ({u})")
                if len(cites) >= 8:
                    break
            if cites:
                desc_parts.append("VERIFIED PUBLIC-RECORD SOURCES:\n" + "\n".join(cites))
        desc_parts.append(
            "METHODOLOGY & RIGHT OF REPLY:\n"
            "All claims are sourced strictly from official South African public audit filings, parliamentary records, "
            "court dockets, and accredited investigative journalism. Affected entities retain a permanent Right of Reply."
        )
        desc_parts.append(
            "AI / SYNTHETIC VOICE DISCLOSURE:\n"
            "Voiceover narration in this episode was generated using voice conversion conditioned on the channel "
            "creator's own voice sample (ChatterboxVC) applied to South African English prosody. Broadcast news "
            "excerpts and official government documents are unedited, verbatim public records."
        )
        full_desc = "\n\n".join(desc_parts).strip()
        if full_desc:
            upload_kwargs["description"] = full_desc[:4500]
        tag_pool = ["South Africa", "Paper Trail", "Auditor-General", "Public Funds", "Accountability", "MFMA", "SIU", "SCOPA"]
        for cand in [str(e.get("name") or "").strip() for e in (live_doc.get("entities") or []) if isinstance(e, dict)]:
            if 3 <= len(cand) <= 36 and cand not in tag_pool and "contracted supplier" not in cand.lower():
                tag_pool.append(cand)
            if len(tag_pool) >= 12:
                break
        upload_kwargs["tags"] = tag_pool[:12]

    upload_receipt = upload_paper_trail_live(
        base_root,
        **upload_kwargs,
    )
    if os.environ.get("SA_BOT_OFFLINE") != "1" and not os.environ.get("PYTEST_CURRENT_TEST"):
        try:
            import analytics_learner

            analytics_learner.fetch_youtube_analytics_feedback(base_root, channel)
        except Exception:
            pass
        try:
            from tools.paper_trail_self_improver import sync_learned_rules

            sync_learned_rules(base_root)
        except Exception:
            pass
    return {
        "status": "PASS",
        "channel": channel,
        "authorization": auth_state,
        "compute_offload": offload_state,
        "episode": episode_receipt,
        "thumbnail": thumb_receipt,
        "youtube_upload": upload_receipt,
        "tools_registered": sorted(BIBLE_TOOL_REGISTRY.keys()),
    }
DEFAULTS = {
    "documentary_quality_upgrade": False,  # opt-in: only when specifically enabled in DEV
    "use_multi_source": False, "story_assets_enabled": False, "story_assets_max_per_output": 4,
    "youtube_channel_id": "", "youtube_project_id": "",
    "gemini_api_key": "", "gemini_project_id": "", "model": "gemini-3.8-flash", "model_fallbacks": [], "auto_models": True,
    "niche": "South African online drama, celebrity beefs, Amapiano artist controversies, Mzansi podcast scandals, and viral Twitter SA news",
    "videos_per_topic": 8, "max_source_minutes": 180, "max_source_age_days": 365,
    "caption_langs": "en.*", "cookies_browser": "",
    "long_target_seconds": 600, "make_long": True, "make_short": True,
    "max_outputs_per_topic": 6, "max_hot_clips_per_topic": 2, "make_teaser": True,
    "parallel_rendering": True, "max_parallel_renders": 2, "ffmpeg_threads_per_render": 2,
    "make_compilation": True, "make_documentary": True, "documentary_min_sources": 4,
    "documentary_min_moments": 16, "documentary_min_distinct_minutes": 8.0,
    "documentary_target_seconds": 600, "hot_clip_max_seconds": 55, "teaser_max_seconds": 45,
    "reaction_overlays": True, "reaction_overlay_max_per_video": 2, "sentence_max_seconds": 75,
    "audio_aware_clip_ends": True, "clip_preroll_seconds": 0.45, "clip_postroll_seconds": 1.8, "clip_max_tail_seconds": 5.0,
    "clip_tail_silence_threshold_db": -38, "clip_tail_silence_min_seconds": 0.22,
    "max_fullscreen_cards_per_story": 0, "smooth_punch_ins": True, "smooth_zoom_scale": 1.08,
    "smooth_zoom_seconds": 0.55, "smooth_zoom_min_importance": 9,
    # Story-beat camera motion: stable by default; only timed, high-salience spoken cues earn a move.
    "story_beat_motion_enabled": True,
    "story_motion_min_importance": 8,
    "story_motion_max_events_short": 3, "story_motion_max_events_long": 12,
    "story_motion_min_gap_short": 9.0, "story_motion_min_gap_long": 22.0,
    "story_motion_min_return_gap_short": 4.0, "story_motion_min_return_gap_long": 8.0,
    "story_motion_punch_scale": 1.22, "story_motion_snap_scale": 1.28,
    "story_motion_punch_seconds": 0.24, "story_motion_snap_seconds": 0.14,
    "reject_ui_silent_segments": True, "ui_silent_min_segment_seconds": 5.0,
    "ui_silent_ratio_threshold": 0.55, "qa_flag_long_silence_seconds": 2.5,
    "qa_critical_silent_pct_threshold": 85.0,
    "matte_background_color": "0x111318",
    "encoder_crf": 18, "encoder_preset": "veryfast",
    "encoder_pixel_format": "yuv420p", "encoder_max_source_height": 1080,
    "stock_media_enabled": True, "stock_broll_enabled": True,
    "stock_providers": ["pixabay", "pexels"], "stock_broll_max_assets": 4,
    "stock_min_width": 960, "stock_min_height": 540, "stock_min_fps": 23.0,
    "stock_max_asset_mb": 80, "stock_cache_hours": 24,
    "stock_ingestion_queries": [], "stock_ingestion_interval_minutes": 360,
    "stock_ingestion_items_per_query": 2,
    "x_receipts_enabled": False, "x_receipts_max_per_documentary": 3,
    "ai_upscale_enabled": False, "ai_upscale_stock_assets": False,
    "ai_upscale_stock_video_max_seconds": 20,
    "realesrgan_executable": "realesrgan-ncnn-vulkan.exe",
    "realesrgan_model": "realesrgan-x4plus", "realesrgan_scale": 2,
    "loading_sfx_enabled": True, "loading_sfx_volume": 0.08,
    # Edit Director v7.0: restrained visual overlays, all safely dropped on failure.
    "edit_director_enabled": True,
    "entity_pullups_enabled": True, "lower_thirds_enabled": True, "animated_cards_enabled": True,
    "edit_effects_enabled": True, "edit_sfx_enabled": True,
    "short_auto_visual_changes": True, "short_visual_change_interval_seconds": 2.6,
    "short_loop_friendly_ending": True,
    "short_sfx_max_per_video": 30, "edit_sfx_dir": "assets/sfx",
    "edit_entity_max_per_output": 3, "entity_lookup_timeout_seconds": 3.5,
    "entity_video_search_enabled": True, "entity_video_search_max_results": 5,
    "entity_video_search_timeout_seconds": 10.0,
    "edit_word_alignment_max_minutes": 45, "edit_director_force_word_alignment": False,
    "edit_hook_protect_seconds_short": 1.5,
    "edit_hook_protect_seconds_long": 2.5,
    # Phase 3: long-form pacing is conservative, deterministic, and independent of research/EDL order.
    "longform_pacing_enabled": True,
    "longform_director_effects_enabled": True,
    "longform_chapter_cards_enabled": True,
    "longform_chapter_breaths_enabled": True,
    # Long-form zooms must be tied to a nearby named-person cue and a detected face.
    "longform_face_zoom_enabled": True,
    "longform_face_zoom_mention_window_words": 8,
    "longform_face_zoom_scale": 1.18,
    "longform_zoom_ease_seconds": 0.24,
    # The legacy cadence flag is retained for config compatibility but no longer enables random zooms.
    "longform_pattern_interrupts_enabled": False,
    "longform_random_pattern_interrupts_enabled": False,
    "longform_pattern_interval_seconds": 20.0,
    "longform_pattern_start_seconds": 20.0,
    "longform_effects_max_per_video": 36,
    "longform_audio_crossfade_seconds": 0.04,
    "longform_j_cut_enabled": True,
    "longform_j_cut_seconds": 0.28,
    "longform_chapter_pause_seconds": 0.20,
    "longform_master_loudness_lufs": -16.0,
    "longform_sfx_enabled": True, "longform_sfx_max_per_video": 18,
    "longform_sfx_min_gap_seconds": 8.0, "qa_sfx_loudness_enabled": False,
    "qa_face_overlap_max_events": 8,
    "teaser_end_slate_seconds": 1.65,
    # Keep teaser audio tight to its selected complete sentence; longer tails can leak the next unfinished thought.
    "teaser_sentence_tail_seconds": 0.35,
    # Consistent TikTok-inspired phrase captions on every content segment and narration beat.
    "caption_theme": "tiktok", "caption_font_name": "Arial",
    "caption_font_size_short": 78, "caption_font_size_long": 60,
    "caption_chunk_words_short": 4, "caption_chunk_words_long": 4,
    "caption_word_highlight": True, "caption_word_highlight_color": "yellow",
    "caption_outline_px": 5, "caption_shadow_px": 2,
    "caption_bottom_margin_short": 350, "caption_bottom_margin_long": 112,
    "burn_captions": True, "thumbnail": True, "thumbnail_max_words": 4,
    # Use the supplied KlippingSA ident only on horizontal long-form outputs; place after the opening hook.
    "long_intro_enabled": True, "long_intro_path": "assets/intro/KlippingSA_Intro.mp4",
    "long_intro_placement": "after_hook", "long_intro_max_seconds": 12.0,
    "visual_analysis": True, "visual_scan_mode": "keyframes", "visual_sample_interval_seconds": 0.75, "make_contact_sheets": True,
    "contact_sheet_max_frames": 48, "face_aware_punch_ins": True,
    # Shorts may follow a reliably detected face across a clip; low confidence uses the existing static/center crop.
    "short_smart_reframe_enabled": True, "short_reframe_samples": 5, "short_reframe_min_clip_seconds": 4.5,
    "short_reframe_min_detection_ratio": 0.55, "short_reframe_min_motion_fraction": 0.025,
    # Plan V2 Phase 3 remains opt-in: legacy render behaviour is preserved when these are false.
    "phase3_strict_word_boundaries_enabled": False,
    "phase3_motion_continuity_enabled": False,
    "phase3_motion_max_velocity_fraction_per_second": 0.18,
    "phase3_motion_smoothing_strength": 0.35,
    "phase3_motion_interpolation": "smoothstep",
    "phase3_source_time_tolerance_seconds": 0.08,
    "phase3_min_zoom_event_gap_seconds": 11.0,
    "avoid_duplicate_source_captions": True, "subtitle_detection_samples": 5,
    "master_audio_normalization": True, "master_loudness_lufs": -14.0,
    "master_true_peak_db": -1.5, "master_loudness_range": 11.0,
    # Final render acceptance: long and Short masters both target -14 LUFS +/-1.
    # A -2.0 dBFS encode target provides AAC true-peak headroom; QA hard ceiling is -1.0 dBFS.
    "plan_v2_audio_targets_enabled": False, "short_master_loudness_lufs": -14.0,
    "plan_v2_master_true_peak_db": -2.0, "plan_v2_audio_true_peak_ceiling_db": -1.0,
    "plan_v2_outro_required": False, "qa_block_caption_text_collisions": False,
    "qa_long_silence_critical_seconds": 3.0, 
    # Optional licensed music bed. Disabled by default; place approved tracks under assets/music.
    "background_music_enabled": True, "background_music_dir": "assets/music",
    "background_music_long_only": False,
    "background_music_volume_db": -20.0, "background_music_duck_threshold": 0.025,
    "background_music_duck_ratio": 8.0, "background_music_attack_ms": 20,
    "background_music_release_ms": 450, "background_music_fade_seconds": 6.0,
    # Natural-editing v9: every feature is independently switchable. When all feature flags are False,
    # the existing v8.2 caption-snapped/legacy renderer path remains active.
    "natural_editing_enabled": False,
    "caption_id_selection_enabled": False,
    "word_timestamp_scoring_enabled": False,
    "cut_silence_snap_enabled": False,
    "join_scoring_enabled": False,
    "join_autoresnap_enabled": False,
    "join_drop_weak_clip_enabled": False,
    "smooth_rendering_enabled": False,
    "transition_quality_enabled": False,
    "transition_chapter_pause_seconds": 0.16,
    "transition_chapter_tail_max_seconds": 0.75,
    "transition_contiguous_source_tolerance_seconds": 0.15,
    "transition_contiguous_crossfade_seconds": 0.015,
    "gemini_join_review_enabled": False,
    "style_profile_enabled": False,
    "join_logging_enabled": False,
    "long_teaser_template_enabled": False,
    "subscribe_overlay_enabled": False,
    "end_card_enabled": False,
    "word_timestamp_model": "base.en", "word_timestamp_max_minutes": 45,
    "caption_candidate_max_seconds": 10.0, "caption_candidate_max_words": 48,
    "cut_sentence_expand_seconds": 5.0, "join_gemini_model": "", "join_gemini_sample_seconds_each_side": 3.0,
    "cut_preroll_word_seconds": 0.12, "cut_postroll_word_seconds": 0.25,
    "cut_silence_threshold_db": -35.0, "cut_silence_min_seconds": 0.15, "cut_silence_snap_tolerance_seconds": 0.30,
    "join_score_threshold": 70, "join_audio_crossfade_seconds": 0.05, "clip_edge_fade_seconds": 0.05,
    "join_max_retries": 2, "join_gemini_max_per_video": 12, "join_gemini_min_overall": 70,
    "smooth_master_loudness_lufs": -12.0, "style_target_avg_shot_seconds": 26.8,
    "style_min_avg_shot_seconds": 15.0, "style_target_hook_min_seconds": 15.0, "style_target_hook_max_seconds": 25.0,
    "long_teaser_seconds": 20.0, "long_teaser_max_clips": 3, "long_teaser_min_seconds": 15.0,
    "long_teaser_min_sentence_seconds": 2.5, "long_teaser_max_sentence_seconds": 8.0,
    "long_teaser_text": "Coming up....", "subscribe_overlay_text": "SUBSCRIBE FOR MORE",
    "subscribe_overlay_seconds": 4.0, "end_card_seconds": 6.0, "end_card_text": "THANKS FOR WATCHING",
    "upload": True, "privacy": "private", "max_uploads_per_day": 6,
    "notify_url": "", "run_every_hours": 8,
    "discovery_queries": 8, "discovery_results": 5, "remote_components": "ejs:github", "ytdlp_channel": "nightly",
    "voice": "en-ZA-LukeNeural", "yt_block_hours": 3,
    "whisper_fallback": True, "whisper_model": "base.en", "whisper_max_minutes": 30, "whisper_language": "en",
    "tts_order": ["edge", "kokoro", "azure", "piper", "sapi"], "punch_ins": True, "piper_voice": "en_US-ryan-medium", "tts_edge_retry_hours": 12,
    # Explicit opt-in only. Channel profiles and frozen asset hashes live in channel_chatterbox.py.
    "ENABLE_APPROVED_CHANNEL_CHATTERBOX": False,
    "news_queries": ["South Africa celebrity controversy", "South African influencer scandal",
                     "mzansi podcast backlash", "South African musician beef"],
    "seed_queries": [
        "Podcast and Chill with MacG latest controversy",
        "Mzansi celebrity gossip drama trending today",
        "South Africa Twitter trending news today",
        "Amapiano artists beef live response",
        "L-Tido podcast controversial moments",
        "Sol Phenduka funny trending moments",
        "South African influencer scandal response",
        "BBMzansi latest drama highlights",
        # The Heavyweights & Podcasters
        "Podcast and Chill Sol Phenduka wildest jokes",
        "Nota Baloyi latest crazy interview",
        "Musa Khawula Twitter space recording drama",
        "Penuel The Black Pen controversial debate",
        "L-Tido podcast slay queen interview",
        "MacG exposes South African celebrities",
        
        # Influencers & Slay Queen Drama
        "Cyan Boujee IG live response drama",
        "Mihlali Ndamase trending scandal",
        "Inno Morolong club fight IG live",
        "Faith Nketsi reality show shocking moments",
        "Sithelo Shozi latest Twitter beef",
        "Tebogo Thobejane podcast interview",
        
        # Corrupt Figures, Tenderpreneurs & Hustlers
        "Edwin Sodi slay queens list explained",
        "Hamilton Ndlovu lifestyle and corruption",
        "Fake Dr Matthew Lani caught trending",
        "Tito Mboweni cooking Twitter reactions", 
        
        # Amapiano & Industry Beefs
        "Sir Trill exposing Amapiano industry bosses",
        "DJ Maphorisa gatekeeping allegations",
        "Cassper Nyovest vs AKA old beef moments",
        "Shebeshxt live performance fight",
        "Zodwa Wabantu controversial stage moments"
    ],
}
try:
    from plan_v3_features import DEFAULT_FLAGS as _PLAN_V3_FLAGS
except ImportError:
    _PLAN_V3_FLAGS = {}
DEFAULTS.update(_PLAN_V3_FLAGS)
DEFAULTS.update({"editorial_channel": "klippingsa", "capability_catalog": [], "capability_request_budget": 0})

def load_config():
    """Load optional local config without making first-run setup fail mysteriously."""
    path = ROOT / "config.json"
    try:
        local = json.loads(path.read_text("utf-8")) if path.exists() else {}
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Cannot read {path}: {exc}. Fix config.json before running the bot.") from exc
    if not isinstance(local, dict):
        raise RuntimeError("config.json must contain a JSON object of settings.")
    merged = {**DEFAULTS, **local}
    flags_path = ROOT / "config" / "plan_v3_features.json"
    if flags_path.exists():
        _feature_values = json.loads(flags_path.read_text(encoding="utf-8-sig"))
        if not isinstance(_feature_values, dict) or any(type(v) is not bool for v in _feature_values.values()):
            raise ValueError("INVALID_FEATURE_FLAGS")
        try:
            from plan_v3_features import validate_flags
        except ImportError:
            if any(_feature_values.values()):
                raise RuntimeError("ENABLED_EXTENSION_MODULE_UNAVAILABLE")
        else:
            merged.update(validate_flags(_feature_values))
    search_config = ROOT / "config" / "search.json"
    if search_config.exists():
        from sources.core import load_config as _load_search_config
        merged["use_multi_source"] = _load_search_config(ROOT)["use_multi_source"]
    if merged.get("ENABLE_CHANNEL_BRANDING", False):
        from editorial_registry import channel_key
        merged["editorial_channel"] = channel_key(merged.get("editorial_channel", "klippingsa"))
    return merged


CFG = load_config()


def _documentary_quality_on():
    """DEV opt-in; legacy production rendering remains byte-for-byte unchanged when off."""
    return bool(CFG.get('documentary_quality_upgrade', False)) or (
        os.environ.get('SA_BOT_DEV_QUALITY_UPGRADE') == '1' and
        Path(__file__).resolve().parent.name == 'sa_viral_bot_dev_planv2_gate_20261014_172223'
    )


def _quality_tts_input(text):
    if not _documentary_quality_on():
        return text
    from documentary_quality import tts_spelling
    return tts_spelling(text)

_CONFIG_PRIVACY_REQUESTED = str(CFG.get("privacy", "private")).strip().lower()
# This project is intentionally a private-upload pipeline. Do not let a config typo or old
# setting turn a generated video public without the owner's separate manual action.
CFG["privacy"] = "private"


def target_long_seconds():
    """Keep the primary long-form target near ten minutes, without padding thin material."""
    try:
        return max(600, int(CFG.get("long_target_seconds", 600)))
    except (TypeError, ValueError):
        return 600


CACHE, OUT, LOGS = ROOT / "work" / "cache", ROOT / "out", ROOT / "logs"
SUBS = ROOT / "work" / "subs"
for _d in (CACHE, OUT, LOGS, SUBS, ROOT / "work" / "runs"):
    _d.mkdir(parents=True, exist_ok=True)
STATE_F, LOCK_F = ROOT / "state.json", ROOT / "work" / "bot.lock"
RUN = ROOT / "work" / "runs" / "tmp"
CLIP_MAX, PUNCH_MAX = 60.0, 8.0
LAYOUT = {
    "short": (1080, 1920, 16, 84),  # 9:16 vertical: (width, height, characters per line, font px)
    "long":  (1920, 1080, 42, 58),  # 16:9 horizontal
}


class UploadFailed(Exception):
    """Videos are rendered but could not be uploaded; keep them and retry only the upload."""


class YouTubeBlocked(Exception):
    """YouTube is asking this PC to sign in / rate-limiting it: stop and cool down instead of hammering it."""


class TopicFailed(Exception):
    """This topic cannot become a good video; pick another one."""


# ------------------------------------------------------------------ concurrency primitives
# Output rendering is concurrent, but shared files/state and YouTube requests must remain safe.
_LOG_LOCK = threading.RLock()
_QUALITY_CSV_LOCK = threading.RLock()
_TTS_LOCK = threading.RLock()
_ASSET_LOCK = threading.RLock()
_YTDLP_LOCK = threading.RLock()
_SOURCE_LOCKS = {}
_SOURCE_LOCKS_GUARD = threading.Lock()


def _source_lock_for(vid):
    key = str(vid)
    with _SOURCE_LOCKS_GUARD:
        return _SOURCE_LOCKS.setdefault(key, threading.RLock())


# ------------------------------------------------------------------ utils
def log(*a):
    msg = f"{datetime.datetime.now():%H:%M:%S} " + " ".join(str(x) for x in a)
    with _LOG_LOCK:
        print(msg, flush=True)
        with open(LOGS / "bot.log", "a", encoding="utf-8") as f:
            f.write(msg + "\n")


def exe(name):
    local = ROOT / f"{name}.exe"
    return str(local) if local.exists() else name


def run(cmd, check=True, full=False):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", cwd=ROOT)
    if full:
        return r
    if r.returncode and check:
        raise RuntimeError(f"{Path(str(cmd[0])).name} failed: {r.stderr[-1200:]}")
    return r.stdout


def ytargs():
    a = ["--sleep-requests", "1"]
    for name in ("deno", "node"):  # YouTube extraction needs a JS runtime; portable .exe in this folder is enough
        p = ROOT / f"{name}.exe"
        if p.exists():
            a += ["--js-runtimes", f"{name}:{p}"]
            if CFG["remote_components"]:  # lets yt-dlp fetch YouTube's challenge-solver script
                a += ["--remote-components", CFG["remote_components"]]
            break
    cf = ROOT / "cookies.txt"  # exported cookies file: more reliable than reading a live browser profile
    if cf.exists():
        a += ["--cookies", str(cf)]
    elif CFG["cookies_browser"]:
        a += ["--cookies-from-browser", CFG["cookies_browser"]]
    return a


def state():
    base = {"topics": [], "uploads": [], "current_run": None}
    return {**base, **json.loads(STATE_F.read_text("utf-8"))} if STATE_F.exists() else base


def atomic_write_text(path, content):
    """Replace a small state/config artifact atomically to reduce partial-file corruption."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    try:
        tmp.write_text(content, "utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def save_state(s):
    atomic_write_text(STATE_F, json.dumps(s, indent=2, ensure_ascii=False))


def stage(name, fn):
    f = RUN / f"{name}.json"
    if f.exists():
        try:
            cached = json.loads(f.read_text("utf-8"))
            if cached:
                return cached
        except (OSError, json.JSONDecodeError) as exc:
            log(f"cached stage {name} is unreadable; rebuilding it:", str(exc)[:180])
            try:
                f.rename(f.with_suffix(f".corrupt.{int(time.time())}.json"))
            except OSError:
                f.unlink(missing_ok=True)
    v = fn()
    if v:
        atomic_write_text(f, json.dumps(v, indent=2, ensure_ascii=False))
    return v


def prepare_run_version(run_dir):
    """Invalidate version-sensitive plan/render caches when an old in-progress run is resumed."""
    run_dir = Path(run_dir)
    marker = run_dir / "pipeline_version.txt"
    previous = marker.read_text("utf-8").strip() if marker.exists() else ""
    if previous != PIPELINE_VERSION:
        for name in ("plan.json", "long_render.json", "short_render.json"):
            (run_dir / name).unlink(missing_ok=True)
        for cached_render in run_dir.glob("*_render.json"):
            cached_render.unlink(missing_ok=True)
        atomic_write_text(marker, PIPELINE_VERSION)
        if previous:
            log(f"pipeline changed {previous} -> {PIPELINE_VERSION}; invalidated cached plan/render metadata")


def notify(msg):
    url = CFG["notify_url"]
    if not url:
        return
    try:
        if "discord.com/api/webhooks" in url:
            req = urllib.request.Request(url, json.dumps({"content": msg[:1900]}).encode(),
                                         {"Content-Type": "application/json", "User-Agent": "sa_viral_bot"})
        else:  # ntfy.sh style: plain POST body
            req = urllib.request.Request(url, msg.encode("utf-8"), {"Title": "sa_viral_bot"})
        urllib.request.urlopen(req, timeout=8)
    except Exception as e:
        log("notify failed:", e)


def ts(t):
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"

async def synthesize_voiceover(text, output_path, voice="en-ZA-LukeNeural"):
    """Generates a natural South African voiceover using edge-tts, when installed."""
    if edge_tts is None:
        raise RuntimeError("edge-tts is not installed; run `pip install edge-tts` or use another configured TTS engine")
    communicate = edge_tts.Communicate(text, voice)
    await communicate.save(output_path)

def get_audio_duration(file_path):
    """Retrieves exact audio duration in seconds using ffprobe."""
    cmd = [exe("ffprobe"), "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(file_path)]
    r = run(cmd, check=False)
    try:
        return float(r.strip())
    except ValueError:
        return 3.0
# ------------------------------------------------------------------ Gemini
class Triage(BaseModel):
    id: str
    role: str  # primary | response | coverage | irrelevant


class Moment(BaseModel):
    id: str
    start: float
    end: float
    quote: str
    end_quote: str
    punch_start: float
    punch_end: float
    who: str
    summary: str
    when: str
    event_order: int
    importance: int
    role: str


class TopicPick(BaseModel):
    topic: str
    summary: str
    queries: list[str]


class Moments(BaseModel):
    moments: list[Moment]


class CaptionSelectedMoment(BaseModel):
    id: str
    caption_ids: list[str]
    quote: str
    end_quote: str
    who: str
    summary: str
    when: str
    event_order: int
    importance: int
    role: str


class CaptionSelectedMoments(BaseModel):
    moments: list[CaptionSelectedMoment]


class Card(BaseModel):
    mid: str
    long_card: str
    short_card: str
    chapter: str


class Script(BaseModel):
    title_long: str
    title_short: str
    description_long: str
    description_short: str
    tags: list[str]
    thumb_text: str
    intro_long: str
    outro_long: str
    intro_short: str
    outro_short: str
    cards: list[Card]


class Issue(BaseModel):
    mid: str
    problem: str
    action: str  # rewrite | drop
    new_card: str


class Review(BaseModel):
    coherent: bool
    reordered: list[str]
    issues: list[Issue]


class DocumentaryBeat(BaseModel):
    chapter: str
    narration: str
    evidence_mids: list[str]
    research_refs: list[str]


class DocumentaryScript(BaseModel):
    title: str
    description: str
    tags: list[str]
    beats: list[DocumentaryBeat]


def next_quota_reset():
    """Gemini free-tier daily quotas reset at midnight Pacific time."""
    try:
        from zoneinfo import ZoneInfo
        now = datetime.datetime.now(ZoneInfo("America/Los_Angeles"))
    except Exception:  # no timezone database on this PC: assume UTC-8 (a little late, never early)
        now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-8)))
    return (now + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def quota_cooldown(msg):
    low = msg.lower().replace(" ", "")
    if "limit:0" in low or "perday" in low or "daily" in low:
        return next_quota_reset()
    return time.time() + 60  # per-minute limit


def model_cooling(name):
    return state().get("model_cooldown", {}).get(name, 0) > time.time()


def mark_model(name, until, reason="quota"):
    """Temporarily skip a model, recording why so diagnostics remain accurate."""
    st = state()
    cd = st.setdefault("model_cooldown", {})
    reasons = st.setdefault("model_cooldown_reason", {})
    cd[name] = until
    reasons[name] = reason
    now = time.time()
    for k in [k for k, v in cd.items() if v < now]:
        cd.pop(k, None)
        reasons.pop(k, None)
    save_state(st)


def _gemini_safe_error(exc, project_ids=()):
    """Return only a classified, credential-safe Gemini error summary."""
    from gemini_request_scheduler import classify_exception, sanitize_diagnostic
    failure = classify_exception(exc)
    secrets = list(project_ids or ())
    primary_key = str(CFG.get("gemini_api_key", "") or "")
    if primary_key:
        secrets.append(primary_key)
    return sanitize_diagnostic(failure.safe_summary, secret_values=secrets)


GEMINI_CASCADE_MODEL_ORDER = (
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
)

# Official Google Search grounding compatibility (checked against Google's model and
# grounding documentation on 2026-10-22). The last cascade model is generation-only.
GEMINI_SEARCH_MODEL_ORDER = (
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
)


def model_chain(client=None, refresh=False):
    """Return the locally pinned supported model order; this makes no API request."""
    return list(GEMINI_CASCADE_MODEL_ORDER)


def gemini_models_report(client=None, refresh=False):
    """Report locally saved route/cooldown state without probing the provider."""
    saved = state()
    cooldowns = saved.get("model_cooldown", {})
    reasons = saved.get("model_cooldown_reason", {})
    report = []
    for model in model_chain(client=client, refresh=refresh):
        if float(cooldowns.get(model, 0) or 0) <= time.time():
            report.append(model)
            continue
        reason = reasons.get(model, "unknown")
        label = {"busy": "temporarily unavailable (503)",
                 "quota": "explicit quota cooldown",
                 "unsupported": "unavailable route cooldown"}.get(reason, "saved cooldown; cause unverified")
        report.append(f"{model} — {label}")
    return report


def _gemini_build_project_routes(entries, primary_api_key=None, primary_project_id=None):
    """Group newly stored keys and ADD the existing primary key route.

    Gemini quotas are project-scoped, so duplicate project IDs are merged rather than
    incorrectly counted as independent quota routes. The existing key remains configured.
    """
    grouped = {}
    order = []
    for entry in entries:
        key = str(entry.get("key", "") or "").strip()
        if not key:
            continue
        project = str(entry.get("project", "") or "").strip()
        if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", project):
            raise RuntimeError("GEMINI_V2_CREDENTIAL_PROJECT_ID_MISSING_OR_INVALID")
        ident = project.casefold()
        if ident not in grouped:
            grouped[ident] = {"project": project, "keys": []}
            order.append(ident)
        if key not in grouped[ident]["keys"]:
            grouped[ident]["keys"].append(key)

    # Preserve the pre-existing bot key as an additional route when it is configured.
    if primary_api_key:
        project = str(primary_project_id or "").strip()
        if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", project):
            raise RuntimeError("PRIMARY_GEMINI_PROJECT_ID_MISSING_OR_INVALID")
        ident = project.casefold()
        if ident not in grouped:
            grouped[ident] = {"project": project, "keys": []}
            order.append(ident)
        key = str(primary_api_key).strip()
        if key and key not in grouped[ident]["keys"]:
            grouped[ident]["keys"].append(key)

    routes = [grouped[k] for k in order]
    if routes:
        return routes
    raise RuntimeError("NO_GEMINI_API_KEY_ROUTES_CONFIGURED")


def _gemini_project_key_routes(primary_api_key=None, primary_project_id=None, credential_reader=None):
    """Read V2 project-labelled keys from Windows Credential Manager, plus the existing key."""
    import os

    entries = []
    if credential_reader is not None:
        # The injected reader is used only by offline contract tests.
        for idx in range(1, 6):
            target = f"SA_VIRAL_BOT_GEMINI_KEY_V2_{idx:02d}"
            try:
                cred = credential_reader(target)
            except KeyError:
                continue
            if not isinstance(cred, dict):
                continue
            key = str(cred.get("key", "") or "").strip()
            if key:
                entries.append({"key": key, "project": str(cred.get("project", "") or "").strip(), "slot": idx})
    else:
        for idx in range(1, 10):
            key = str(os.environ.get(f"SA_VIRAL_BOT_GEMINI_KEY_V2_{idx:02d}", "") or "").strip()
            project = str(os.environ.get(f"SA_VIRAL_BOT_GEMINI_PROJECT_V2_{idx:02d}", "") or "").strip()
            if key and project:
                entries.append({"key": key, "project": project, "slot": idx})

        if (
            not entries
            and os.name == "nt"
            and os.environ.get("SA_BOT_OFFLINE") != "1"
            and os.environ.get("V2_OFFLINE_FIXTURES") != "1"
        ):
            env_path = ROOT / ".env"
            if env_path.is_file():
                env_map: dict[str, str] = {}
                try:
                    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
                        line = raw_line.strip()
                        if not line or line.startswith("#") or "=" not in line:
                            continue
                        k_name, k_val = line.split("=", 1)
                        k_name = k_name.strip()
                        k_val = k_val.strip()
                        if len(k_val) >= 2 and k_val[0] == k_val[-1] and k_val[0] in ("'", '"'):
                            k_val = k_val[1:-1].strip()
                        if k_name and k_val:
                            env_map[k_name] = k_val
                except OSError:
                    env_map = {}
                for idx in range(1, 10):
                    key = str(env_map.get(f"SA_VIRAL_BOT_GEMINI_KEY_V2_{idx:02d}", "") or "").strip()
                    project = str(env_map.get(f"SA_VIRAL_BOT_GEMINI_PROJECT_V2_{idx:02d}", "") or "").strip()
                    if key and project:
                        entries.append({"key": key, "project": project, "slot": idx})

        if not entries and os.name == "nt":
            import ctypes
            from ctypes import wintypes

            class _GEMINI_FILETIME(ctypes.Structure):
                _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]
            class _GEMINI_CREDENTIALW(ctypes.Structure):
                _fields_ = [
                    ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
                    ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
                    ("LastWritten", _GEMINI_FILETIME), ("CredentialBlobSize", wintypes.DWORD),
                    ("CredentialBlob", ctypes.c_void_p), ("Persist", wintypes.DWORD),
                    ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
                    ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR),
                ]
            advapi = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
            advapi.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                        ctypes.POINTER(ctypes.POINTER(_GEMINI_CREDENTIALW))]
            advapi.CredReadW.restype = wintypes.BOOL
            advapi.CredFree.argtypes = [ctypes.c_void_p]
            advapi.CredFree.restype = None
            for idx in range(1, 6):
                target = f"SA_VIRAL_BOT_GEMINI_KEY_V2_{idx:02d}"
                ptr = ctypes.POINTER(_GEMINI_CREDENTIALW)()
                try:
                    if not advapi.CredReadW(target, 1, 0, ctypes.byref(ptr)):
                        continue
                    cred = ptr.contents
                    raw = ctypes.string_at(cred.CredentialBlob, cred.CredentialBlobSize)
                    key = raw.decode("utf-8").strip()
                    project = str(cred.UserName or "").strip()
                    if key:
                        entries.append({"key": key, "project": project, "slot": idx})
                except Exception:
                    continue
                finally:
                    if ptr:
                        advapi.CredFree(ptr)

    return _gemini_build_project_routes(entries, primary_api_key, primary_project_id)


def _gemini_project_model_cooling(project, model):
    st = state()
    cooldowns = st.get("gemini_project_model_cooldown", {})
    key = str(project).casefold() + "::" + str(model)
    try:
        if float(cooldowns.get(key, 0) or 0) > time.time():
            return True
    except Exception:
        pass
    # Do not create a scheduler database from AST-only/offline callers that replace
    # the client factory. Real clients create this shared DB before the first request.
    try:
        configured = os.environ.get("SA_VIRAL_BOT_GEMINI_SCHEDULER_DB", "").strip()
        default_db = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", "gemini_request_scheduler.sqlite3")
        if not (configured and os.path.isfile(configured)) and not os.path.isfile(default_db):
            return False
        from gemini_request_scheduler import get_shared_scheduler, stable_route_id
        return get_shared_scheduler().cooldown_until(stable_route_id(project), str(model), check_global=False) > time.time()
    except Exception:
        return False


def _mark_gemini_project_model_cooldown(project, model, until, reason):
    # Keep new project cooldown state hashed in the shared scheduler database.
    # Read-only migration of legacy state remains in _gemini_project_model_cooling.
    try:
        from gemini_request_scheduler import get_shared_scheduler
        get_shared_scheduler().import_project_model_cooldown(str(project), str(model), float(until))
    except Exception:
        pass

def ask(prompt, system=None, search=False, schema=None, retries=5):
    if CFG.get("ENABLE_CAPABILITY_ROUTER", False):
        from llm_router import route_bot_request, current_task
        return route_bot_request(CFG, lambda: _ask_scheduled(prompt, system, search, schema, retries),
                                 task=current_task() or ("grounded_json" if search else "json" if schema else "text"), payload=prompt, system=system, schema=schema)
    return _ask_scheduled(prompt, system, search, schema, retries)


def _ask_scheduled(prompt, system=None, search=False, schema=None, retries=5):
    from google.genai import types
    from gemini_request_scheduler import (
        GeminiRequestBudget, GeminiRequestBudgetExceeded, backoff_delay,
        classify_exception, current_request_budget, get_shared_scheduler,
        request_budget_scope, request_context, stable_route_id,
        create_scheduled_genai_client,
    )

    budget = current_request_budget(default_max_requests=24, default_elapsed_s=300.0)
    with request_budget_scope(budget):
        return _ask_gemini_with_budget(
            prompt, system=system, search=search, schema=schema, retries=retries,
            budget=budget, GeminiRequestBudget=GeminiRequestBudget,
            GeminiRequestBudgetExceeded=GeminiRequestBudgetExceeded,
            backoff_delay=backoff_delay, classify_exception=classify_exception,
            get_shared_scheduler=get_shared_scheduler, request_context=request_context,
            stable_route_id=stable_route_id, create_scheduled_genai_client=create_scheduled_genai_client,
            types=types,
        )


def _ask_gemini_with_budget(prompt, system, search, schema, retries, budget,
                            GeminiRequestBudget, GeminiRequestBudgetExceeded,
                            backoff_delay, classify_exception, get_shared_scheduler,
                            request_context, stable_route_id, create_scheduled_genai_client, types):
    primary_api_key = CFG["gemini_api_key"]
    primary_project_id = CFG.get("gemini_project_id", "")
    routes = _gemini_project_key_routes(primary_api_key, primary_project_id)
    allowed_projects = CFG.get("gemini_project_allowlist")
    if allowed_projects is not None:
        routes = [route for route in routes if route["project"] in allowed_projects]
        if not routes:raise RuntimeError("NO_VERIFIED_GEMINI_PROJECT_ROUTE")
    _capability_route = None
    if CFG.get("ENABLE_CAPABILITY_ROUTER", False):
        from llm_router import current_route
        _capability_route = current_route()
        if not _capability_route or not _capability_route.get("project_id"):
            raise RuntimeError("VERIFIED_CAPABILITY_PROJECT_REQUIRED")
        routes = [route for route in routes if route.get("project") == _capability_route["project_id"]]
    route_count = len(routes)
    scheduler = get_shared_scheduler()

    # Import old cooldowns into the process-shared scheduler without logging or
    # persisting any new raw route identifiers in scheduler state.
    try:
        old_state = state()
        for model_name, until in (old_state.get("model_cooldown", {}) or {}).items():
            if float(until or 0) > time.time():
                scheduler.import_model_cooldown(str(model_name), float(until))
        for pair_key, until in (old_state.get("gemini_project_model_cooldown", {}) or {}).items():
            if float(until or 0) > time.time() and "::" in str(pair_key):
                old_project, old_model = str(pair_key).rsplit("::", 1)
                scheduler.import_project_model_cooldown(old_project, old_model, float(until))
    except Exception:
        pass

    project_routes = [route for route in routes if route.get("keys")]
    if not project_routes:
        raise RuntimeError("NO_GEMINI_API_KEY_ROUTES_CONFIGURED")
    project_ids = [route["project"] for route in project_routes]

    kw = {}
    if system:
        kw["system_instruction"] = system
    if search:  # grounded search requires a compatible tool configuration; quotas are project-scoped
        kw["tools"] = [types.Tool(google_search=types.GoogleSearch())]
    if schema:
        kw["response_mime_type"] = "application/json"
        if hasattr(schema, "model_json_schema"):
            kw["response_json_schema"] = schema.model_json_schema()
        elif isinstance(schema, dict):
            kw["response_json_schema"] = schema
        else:
            try:
                from pydantic import TypeAdapter
                kw["response_json_schema"] = TypeAdapter(schema).json_schema()
            except Exception:
                kw["response_json_schema"] = schema

    if CFG.get('gemini_max_output_tokens'):kw['max_output_tokens']=min(8192,max(256,int(CFG['gemini_max_output_tokens'])))
    preferred = [str(os.environ.get("GEMINI_MODEL") or CFG.get("model", "gemini-3.8-flash"))]
    fallbacks = CFG.get("model_fallbacks", [])
    if isinstance(fallbacks, (list, tuple)):
        preferred.extend(str(name) for name in fallbacks if str(name) not in preferred)
    if CFG.get("auto_models", True):
        chain = preferred + [m for m in GEMINI_CASCADE_MODEL_ORDER if m not in preferred]
    else:
        # Explicit single-model probes and operator-pinned chains remain possible;
        # order configured candidates by the canonical stable cascade order.
        configured = set(preferred)
        chain = [name for name in GEMINI_CASCADE_MODEL_ORDER if name in configured]
    if _capability_route is not None:
        chain = [_capability_route["model"]]
    supported = {_capability_route["model"]} if _capability_route is not None else set(GEMINI_SEARCH_MODEL_ORDER if search else GEMINI_CASCADE_MODEL_ORDER)
    chain = [name for name in chain if name in supported][:6]
    if not chain:
        mode_name = "Google Search" if search else "generation"
        raise RuntimeError("NO_SUPPORTED_GEMINI_MODEL_FOR_" + mode_name.upper().replace(" ", "_"))

    last_summary = "No eligible Gemini project/model route returned a response"
    max_transient_retries = max(0, min(1, int(retries)))
    stop_all = False
    unsupported_models = set()
    for model in chain:
        if model in unsupported_models:
            continue
        global_cooldown = float((state().get("model_cooldown", {}) or {}).get(model, 0) or 0)
        if global_cooldown > time.time():
            continue
        model_transient_routes = 0
        for route_index, route in enumerate(project_routes, 1):
            project = route["project"]
            route_label = f"project route {route_index}/{len(project_routes)}"
            if _gemini_project_model_cooling(project, model):
                continue
            skip_project = False
            for api_key in route["keys"]:
                client = create_scheduled_genai_client(
                    api_key=api_key, project_id=project, route_number=route_index,
                    total_routes=route_count, scheduler=scheduler,
                    event_sink=lambda event: log("Gemini scheduler:", event),
                )
                transient_retry = 0
                try:
                    while True:
                        if budget.remaining_operations <= 0 or budget.remaining_s <= 0:
                            stop_all = True
                            break
                        try:
                            with request_context(model, "grounded_search" if search else "generation"):
                                response = client.models.generate_content(
                                    model=model, contents=prompt,
                                    config=types.GenerateContentConfig(**kw))
                            text = getattr(response, "text", None)
                            if not text and getattr(response, "parsed", None):
                                parsed = response.parsed
                                if hasattr(parsed, "model_dump_json"):
                                    text = parsed.model_dump_json()
                                elif hasattr(parsed, "model_dump"):
                                    text = json.dumps(parsed.model_dump())
                                elif isinstance(parsed, (dict, list)):
                                    text = json.dumps(parsed)
                                else:
                                    text = str(parsed)
                            if not text and getattr(response, "candidates", None):
                                try:
                                    text = "".join(getattr(p, "text", "") or "" for p in response.candidates[0].content.parts)
                                except Exception:
                                    pass
                            if text and str(text).strip():
                                return str(text)
                            last_summary = "HTTP 200 EMPTY_GENERATION_RESPONSE"
                            break
                        except GeminiRequestBudgetExceeded as exc:
                            last_summary = _gemini_safe_error(exc, project_ids)
                            stop_all = True
                            break
                        except Exception as exc:
                            failure = classify_exception(exc, model=model)
                            if failure.category == "CLIENT_OR_TRANSPORT_FAILURE":
                                from gemini_request_scheduler import sanitize_diagnostic
                                safe = sanitize_diagnostic(str(exc), secret_values=[*project_ids, *[key for r in project_routes for key in r["keys"]]])
                                log("Gemini local client failure:", type(exc).__name__, safe[:500])
                            last_summary = _gemini_safe_error(exc, project_ids)
                            if failure.category == "MODEL_UNAVAILABLE":
                                until = time.time() + 7 * 86400
                                scheduler.import_model_cooldown(model, until)
                                try:
                                    mark_model(model, until, reason="unsupported")
                                except Exception:
                                    pass
                                unsupported_models.add(model)
                                log(f"Gemini model {model} unavailable; advancing to the next model")
                                break
                            if failure.status == 400 or failure.category == "RESOURCE_NOT_FOUND":
                                raise RuntimeError(last_summary) from None
                            if failure.status in (401, 402, 403):
                                until = time.time() + 1800.0
                                for cd_m in chain:
                                    _mark_gemini_project_model_cooldown(project, cd_m, until, failure.category)
                                log(f"Gemini {route_label} model {model} classified {failure.category}; skipping project route for 30m")
                                skip_project = True
                                break
                            if failure.status == 429:
                                until = time.time() + float(failure.retry_after_s or 60.0)
                                if failure.category == "PROJECT_MODEL_DAILY_QUOTA":
                                    from gemini_request_scheduler import next_quota_reset
                                    until = next_quota_reset()
                                _mark_gemini_project_model_cooldown(project, model, until, failure.category)
                                log(f"Gemini {route_label} model {model} classified {failure.category}; cooldown recorded")
                                # A second key in the same project does not buy another quota route.
                                skip_project = True
                                break
                            if failure.retryable:
                                retry_delay = failure.retry_after_s
                                if retry_delay is None:
                                    retry_delay = min(1.0, backoff_delay(transient_retry))
                                skip_same_route_retry = (failure.category == "NETWORK_TIMEOUT" or failure.status == 504)
                                if not skip_same_route_retry and transient_retry < max_transient_retries and budget.remaining_operations > 0 and retry_delay < budget.remaining_s:
                                    transient_retry += 1
                                    _mark_gemini_project_model_cooldown(project, model, time.time() + retry_delay, failure.category)
                                    log(f"Gemini {route_label} model {model} transient failure; retry delay {retry_delay:.2f}s (retry {transient_retry}/{max_transient_retries})")
                                    time.sleep(retry_delay)
                                    continue
                                _mark_gemini_project_model_cooldown(project, model, time.time() + (retry_delay or 1.0), failure.category)
                                log(f"Gemini {route_label} model {model} transient failure; advancing after bounded delay {retry_delay:.2f}s")
                                if retry_delay > 0 and retry_delay < budget.remaining_s and budget.remaining_operations > 0:
                                    time.sleep(retry_delay)
                                model_transient_routes += 1
                                skip_project = True
                                break
                            raise RuntimeError(last_summary) from None
                finally:
                    close = getattr(client, "close", None)
                    if callable(close):
                        try:
                            close()
                        except Exception:
                            pass
                if stop_all or skip_project or model in unsupported_models:
                    break
            if stop_all:
                break
            if model in unsupported_models:
                break
            if model_transient_routes >= 2:
                until = time.time() + 90.0
                scheduler.import_model_cooldown(model, until)
                try:
                    mark_model(model, until, reason="busy")
                except Exception:
                    pass
                log(f"Gemini model {model} transient overload across {model_transient_routes} routes; advancing to next model")
                break
        if stop_all:
            break
    raise RuntimeError(last_summary) from None

def parse_json(text):
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M)
    m = re.search(r"[\[{].*[\]}]", text, re.S)
    return json.loads(m.group(0))


def ask_json(prompt, system=None, search=False, schema=None, retries=5):
    if CFG.get("ENABLE_CAPABILITY_ROUTER", False):
        from llm_router import task_scope
        with task_scope("grounded_json" if search else "json"):
            return _ask_json_scheduled(prompt, system, search, schema, retries)
    return _ask_json_scheduled(prompt, system, search, schema, retries)


def _ask_json_scheduled(prompt, system=None, search=False, schema=None, retries=5):
    from gemini_request_scheduler import backoff_delay, current_request_budget, request_budget_scope
    budget = current_request_budget(default_max_requests=int(CFG.get("capability_request_budget", 0)) if CFG.get("ENABLE_CAPABILITY_ROUTER", False) else 24, default_elapsed_s=300.0)
    with request_budget_scope(budget):
        for attempt in range(3):
            try:
                return parse_json(ask(prompt, system=system, search=search, schema=schema, retries=retries))
            except (json.JSONDecodeError, AttributeError, TypeError) as e:
                log("bad JSON from Gemini; retry budget remains:", type(e).__name__)
                prompt += "\n\nReturn ONLY valid JSON."
                if attempt < 2 and budget.remaining_operations > 0 and budget.remaining_s > 0:
                    delay = backoff_delay(attempt, base_s=0.25, max_s=2.0, jitter_fraction=0.2)
                    if delay < budget.remaining_s:
                        time.sleep(delay)
        raise RuntimeError("Gemini kept returning invalid JSON within the shared HTTP-operation budget")


# ------------------------------------------------------------------ 1. research + sources
def research(avoid):
    if CFG.get("use_multi_source", False):
        from sources.integration import pick_topic
        return pick_topic(ROOT, avoid)
    p = (f"Today is {datetime.date.today()}. Find the single biggest story from the last 7 days in: {CFG['niche']}. "
         "It must be real, covered by several outlets, and have YouTube videos where the people involved speak "
         "in English (podcast clips, apology/response videos, news segments). "
         f"Do NOT pick any of these already-covered or failed topics: {avoid}. "
         'Reply with ONLY JSON: {"topic": "...", "summary": "2-3 neutral factual sentences", '
         '"queries": ["3-4 YouTube search queries that surface the original clips AND the responses"]}')
    st = state()
    if time.time() - st.get("grounding_failed_at", 0) > 7 * 86400:
        try:
            return ask_json(p, search=True, retries=2)
        except Exception as e:  # e.g. Search grounding not available on a free key
            log("Google Search grounding unavailable, discovering topics via YouTube instead:", str(e)[:200])
            st = state()
            st["grounding_failed_at"] = time.time()
            save_state(st)
    try:
        return research_via_news(avoid)
    except Exception as e:
        if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
            raise  # Gemini quota: do not fall through and hit YouTube as well
        log("news discovery unavailable, using YouTube searches instead:", str(e)[:150])
    return research_via_youtube(avoid)


def news_headlines(queries, per=15):
    """Recent headlines from Google News RSS: free, no key, and no YouTube requests at all."""
    import urllib.parse
    import xml.etree.ElementTree as ET
    seen, items = set(), []
    for q in queries:
        url = ("https://news.google.com/rss/search?q=" + urllib.parse.quote(q + " when:7d")
               + "&hl=en-ZA&gl=ZA&ceid=ZA:en")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            root = ET.fromstring(urllib.request.urlopen(req, timeout=20).read())
        except Exception as e:
            log(f"news search failed for '{q}': {str(e)[:100]}")
            continue
        for it in list(root.iter("item"))[:per]:
            title = (it.findtext("title") or "").strip()
            key = title.lower()[:60]
            if title and key not in seen:
                seen.add(key)
                src = it.find("source")
                items.append({"title": title, "date": (it.findtext("pubDate") or "")[:16],
                              "source": src.text if src is not None and src.text else ""})
    return items


def research_via_news(avoid):
    import random
    qs = random.sample(CFG["seed_queries"], min(5, len(CFG["seed_queries"]))) + list(CFG["news_queries"])
    heads = news_headlines(qs)
    log(f"news discovery: {len(qs)} searches, {len(heads)} headlines")
    if len(heads) < 8:
        raise RuntimeError("too few news headlines")
    listing = "\n".join(f"{h['date']} | {h['source']} | {h['title']}" for h in heads[:60])
    p = (f"Today is {datetime.date.today()}. These are recent news headlines about: {CFG['niche']}.\n{listing}\n\n"
         "Pick the single biggest story that several headlines are about (one real incident, not a vague theme) and "
         "that is likely to have YouTube videos of the people involved speaking in English. "
         f"Do NOT pick any of these already-covered or failed topics: {avoid}. "
         "topic = short neutral name; summary = 2-3 neutral factual sentences using only what the headlines support; "
         "queries = 3-4 YouTube search queries that surface the original clips AND the responses.")
    return ask_json(p, schema=TopicPick)


def research_via_youtube(avoid):
    import random
    qs = random.sample(CFG["seed_queries"], min(CFG["discovery_queries"], len(CFG["seed_queries"])))
    meta = search_meta(qs, n=CFG["discovery_results"], flat=False)
    recent = []
    for days in (14, 45, CFG["max_source_age_days"]):  # widen the window only if needed
        recent = [m for m in meta if m["duration"] >= 45 and age_days(m) <= days]
        if len(recent) >= 4:
            break
    log(f"discovery: {len(qs)} queries, {len(meta)} videos found, {len(recent)} recent enough")
    if len(recent) < 4:
        raise RuntimeError(f"topic discovery found too few recent videos ({len(meta)} found, {len(recent)} recent); "
                           "check your internet and that yt-dlp works (python test_search.py)")
    listing = "\n".join(f"{m['date']} | {m['channel']} | {int(m['views'])} views | {m['title']}"
                        for m in sorted(recent, key=lambda m: -m["views"])[:40])
    p = (f"Today is {datetime.date.today()}. These are recent YouTube videos about: {CFG['niche']}.\n{listing}\n\n"
         "Pick the single biggest story that several of these videos are about (one real incident, not a vague theme). "
         f"Do NOT pick any of these already-covered or failed topics: {avoid}. "
         "topic = short neutral name; summary = 2-3 neutral factual sentences using only what the titles support; "
         "queries = 3-4 YouTube search queries that surface the original clips AND the responses.")
    return ask_json(p, schema=TopicPick)


def search_ids(queries, dated=False, n=8, cap=30):
    ids = []
    kind = "ytsearchdate" if dated else "ytsearch"  # ytsearchdate = newest first
    for q in queries:
        out = run([exe("yt-dlp"), *ytargs(), f"{kind}{n}:{q}", "--flat-playlist", "--print", "%(id)s"], check=False)
        for l in out.split():
            if re.fullmatch(r"[\w-]{11}", l) and l not in ids:
                ids.append(l)
    return ids[:cap]


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def search_meta(queries, n=5, flat=True):
    """Search YouTube. flat=True is one cheap request per query; falls back to full extraction if that returns nothing."""
    meta, seen = [], set()
    for q in queries:
        cmd = [exe("yt-dlp"), *ytargs(), f"ytsearch{n}:{q}", "--dump-json", "--no-playlist", "--ignore-errors"]
        if flat:
            cmd.append("--flat-playlist")
        r = run(cmd, check=False, full=True)
        got = 0
        for line in r.stdout.splitlines():
            try:
                v = json.loads(line)
            except ValueError:
                continue
            if v.get("id") and v["id"] not in seen:
                seen.add(v["id"])
                got += 1
                meta.append({"id": v["id"], "date": v.get("upload_date") or "", "duration": num(v.get("duration")),
                             "channel": v.get("channel") or v.get("uploader") or "",
                             "views": num(v.get("view_count")), "title": v.get("title") or ""})
        if not got:
            log(f"search returned nothing for '{q}': {r.stderr.strip()[-200:]}")
    if flat and not meta:
        log("flat search returned nothing, retrying with full extraction")
        return search_meta(queries, n, flat=False)
    return meta


def age_days(m):
    if not re.fullmatch(r"\d{8}", m["date"] or ""):
        return 10 ** 6
    return (datetime.date.today() - datetime.datetime.strptime(m["date"], "%Y%m%d").date()).days


def fetch_meta(ids):
    out = run([exe("yt-dlp"), *ytargs(), "--skip-download", "--ignore-errors", "--print",
               "%(id)s\t%(upload_date)s\t%(duration)s\t%(channel)s\t%(view_count)s\t%(title)s",
               *[f"https://www.youtube.com/watch?v={i}" for i in ids]], check=False)
    meta = []
    for l in out.splitlines():
        p = l.split("\t")
        if len(p) >= 6:
            meta.append({"id": p[0], "date": p[1], "duration": num(p[2]), "channel": p[3],
                         "views": num(p[4]), "title": "\t".join(p[5:])})
    return meta


def usable(m):
    if not 45 <= m["duration"] <= CFG["max_source_minutes"] * 60:
        return False
    if re.fullmatch(r"\d{8}", m["date"] or ""):
        age = (datetime.date.today() - datetime.datetime.strptime(m["date"], "%Y%m%d").date()).days
        return age <= CFG["max_source_age_days"]
    return True


TRIAGE_SYS = ("You screen YouTube videos for a news-style documentary about ONE topic. For each candidate return its id and a role: "
              "'primary' (the original incident/statement itself), 'response' (a reply, apology or statement by anyone involved), "
              "'coverage' (credible commentary or news about it), or 'irrelevant' (different topic, clickbait, unrelated, compilation spam). "
              "Be strict: when unsure, 'irrelevant'.")


def triage(topic, meta):
    listing = "\n".join(f"{m['id']} | {m['date']} | {m['channel']} | {int(m['views'])} views | {m['title']}" for m in meta)
    items = ask_json(f"TOPIC: {topic['topic']}\n{topic['summary']}\n\nCANDIDATES:\n{listing}", TRIAGE_SYS, schema=list[Triage])
    role = {t["id"]: t["role"] for t in items if t.get("role") != "irrelevant"}
    rank = {"primary": 0, "response": 1, "coverage": 2}
    chosen = sorted((dict(m, role=role[m["id"]]) for m in meta if m["id"] in role),
                    key=lambda m: (rank.get(m["role"], 3), -m["views"]))
    return chosen


def video_info(vid):
    f = CACHE / f"{vid}.info.json"
    if not f.exists():
        return None
    try:
        d = json.loads(f.read_text("utf-8"))
    except ValueError:
        return None
    return {"date": d.get("upload_date") or "", "duration": num(d.get("duration")),
            "channel": d.get("channel") or d.get("uploader") or "", "views": num(d.get("view_count")),
            "title": d.get("title") or ""}


_WHISPER = {"model": None}
_NATURAL_SOURCE_CACHE = {}
_NATURAL_SOURCE_CACHE_LOCK = threading.RLock()


def whisper_lines(vid):
    """Free local transcription (word-accurate) for videos whose YouTube captions are missing or blocked."""
    cache = CACHE / f"{vid}.whisper.json"
    if cache.exists():
        return json.loads(cache.read_text("utf-8"))
    if not CFG["whisper_fallback"]:
        return None
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        log("faster-whisper is not installed (pip install faster-whisper), so no local transcription fallback")
        return None
    audio = next(iter(CACHE.glob(f"{vid}.audio.*")), None)
    if not audio:
        ytdlp_download(f"https://www.youtube.com/watch?v={vid}", str(CACHE / f"{vid}.audio.%(ext)s"), "ba/b")
        audio = next(iter(CACHE.glob(f"{vid}.audio.*")), None)
    if not audio:
        return None
    dur_s = get_audio_duration(audio)
    if dur_s > float(CFG.get("whisper_max_minutes", 30)) * 60:
        log(f"{vid} audio is too long for local transcription ({dur_s/60:.1f} min > {CFG.get('whisper_max_minutes', 30)} min), skipping")
        audio.unlink(missing_ok=True)
        return None
    if _WHISPER["model"] is None:
        log(f"loading local speech model '{CFG['whisper_model']}' (the first use downloads it)")
        _WHISPER["model"] = WhisperModel(CFG["whisper_model"], device="cpu", compute_type="int8")
    log(f"transcribing {vid} locally (this takes a few minutes)...")
    segs, _ = _WHISPER["model"].transcribe(str(audio), language=CFG["whisper_language"] or None,
                                           vad_filter=True, word_timestamps=True)
    lines, cur = [], []

    def flush():
        if cur:
            lines.append([cur[0][0], cur[-1][1], " ".join(w for _, _, w in cur).strip()])
            cur.clear()

    for sg in segs:
        for w in (sg.words or []):
            if cur and (w.start - cur[-1][1] > 0.7 or len(cur) >= 8):
                flush()
            cur.append((w.start, w.end, w.word.strip()))
            if w.word.strip().endswith((".", "?", "!")):
                flush()
    flush()
    for a, b in zip(lines, lines[1:]):
        a[1] = min(a[1], b[0]) if b[0] > a[0] else a[1]
    audio.unlink(missing_ok=True)
    if lines:
        cache.write_text(json.dumps(lines), "utf-8")
    return lines


def _captions_impl(vid):
    wc = CACHE / f"{vid}.whisper.json"
    if wc.exists():
        return json.loads(wc.read_text("utf-8"))
    pat = f"{vid}.en*.json3"
    err, blocked = "", False
    if not list(CACHE.glob(pat)):
        for attempt in range(2):
            r = run([exe("yt-dlp"), *ytargs(), "--skip-download", "--write-subs", "--write-auto-subs", "--write-info-json",
                     "--sub-langs", CFG["caption_langs"], "--sub-format", "json3",
                     "-o", str(CACHE / "%(id)s"), f"https://www.youtube.com/watch?v={vid}"], check=False, full=True)
            err = r.stderr.strip()[-160:]
            low = r.stderr.lower()
            if list(CACHE.glob(pat)) or "429" not in low:
                break
            log(f"YouTube rate limit (429) on captions for {vid}; waiting {3 * (attempt + 1)}s then retrying or using local Whisper fallback")
            time.sleep(3 * (attempt + 1))
        blocked = not list(CACHE.glob(pat)) and ("not a bot" in low or "429" in low)
        time.sleep(2)  # be gentle with YouTube
    files = sorted(CACHE.glob(pat))
    f = (CACHE / f"{vid}.en.json3") if (CACHE / f"{vid}.en.json3").exists() else (files[0] if files else None)
    if not f:
        wl = None
        try:
            wl = whisper_lines(vid)
        except Exception as e:
            log(f"local transcription failed for {vid}: {str(e)[:160]}")
        if wl:
            return wl
        if err:
            log(f"no English captions for {vid}: {err}")
        return None
    lines = []
    for e in json.loads(f.read_text("utf-8")).get("events", []):
        if "segs" not in e:
            continue
        t = "".join(s.get("utf8", "") for s in e["segs"]).replace("\n", " ")
        t = re.sub(r"\s+", " ", re.sub(r"\[[^\]]{1,30}\]", "", t)).strip()  # drop [music], [applause] ...
        if t:
            st = e["tStartMs"] / 1000
            lines.append([st, st + e.get("dDurationMs", 2500) / 1000, t])
    lines.sort(key=lambda l: l[0])
    for a, b in zip(lines, lines[1:]):  # no overlaps, so subtitles never stack
        a[1] = min(a[1], b[0]) if b[0] > a[0] else a[1]
    return lines


def captions(vid):
    with _source_lock_for(vid):
        return _captions_impl(vid)


def gather_sources():
    avoid = list(state()["topics"][-30:])
    for _ in range(3):
        topic = research(avoid)
        log("topic:", topic["topic"])
        meta = [m for m in search_meta(topic["queries"], n=8) if usable(m)]
        chosen = triage(topic, meta) if meta else []
        vids = []
        for v in chosen:
            c = captions(v["id"])
            info = video_info(v["id"])  # real upload date etc. (flat search has none)
            if info:
                v.update({k: info[k] for k in ("date", "channel", "title") if info[k]})
                v["duration"] = info["duration"] or v["duration"]
                v["views"] = info["views"] or v["views"]
            if c and len(c) >= 20 and usable(v):
                vids.append(v)
            if len(vids) >= CFG["videos_per_topic"]:
                break
        log(f"sources: {len(meta)} usable candidates, triage kept {len(chosen)}, {len(vids)} with captions")
        if len(vids) >= 2:
            return {"topic": topic, "vids": vids}
        log("not enough usable sources, trying another topic")
        avoid.append(topic["topic"])
    raise RuntimeError("could not find a topic with enough captioned source videos")


# ------------------------------------------------------------------ 2. moments (extract, anchor, order)
def chunk_text(vid, lines, span=15, max_chunks=30):
    out, cur, c0, c1 = [], [], None, 0
    for s, e, t in lines:
        c0 = s if c0 is None else c0
        cur.append(t)
        c1 = e
        if e - c0 >= span:
            out.append(f"[{vid} {c0:.0f}-{c1:.0f}] {' '.join(cur)}")
            cur, c0 = [], None
            if len(out) >= max_chunks:
                break
    if cur and len(out) < max_chunks:
        out.append(f"[{vid} {c0:.0f}-{c1:.0f}] {' '.join(cur)}")
    return "\n".join(out)


MOMENTS_SYS = """You are a meticulous documentary researcher and short-form editor. From the supplied transcripts, extract 30-60 strong, distinct moments that may support several genuinely different video formats.
RULES
- id = the video LABEL exactly as shown after "=== VIDEO" (V1, V2, ...). Never use titles or invent labels.
- Only moments explicitly supported by the transcripts. Never invent speech, facts or timestamps.
- Select a complete thought, usually 8-35 seconds. It may be longer when necessary to finish the speaker's sentence or preserve context; do not cut at 14 seconds just to hit a quota. Target a maximum of 60 seconds unless a longer complete answer is essential.
- quote = first 6-12 words spoken at the moment start, VERBATIM. end_quote = last 6-12 words spoken at the moment end, VERBATIM. Use true transcript wording so code can anchor boundaries.
- punch_start/punch_end = a striking 3-8 second sub-window ONLY as an optional hook candidate; never substitute this fragment for the full clip when context is necessary.
- who = identifiable speaker or 'Unidentified speaker'. summary = one neutral factual sentence attributing the statement.
- when = event date if supported, else relative timing; do not infer a date from upload date alone.
- event_order = chronological order of real-world events when evidence supports it; otherwise use transcript/source order and do not manufacture chronology.
- importance 1-10 scores information, evidence, emotional force, clarity as a standalone clip and audience relevance, not merely outrage. role = setup | context | escalation | evidence | response | aftermath | consequence | reaction | joke.
- Prefer self-contained clips with a clear beginning and a completed ending. Include the lead-in needed to understand pronouns and the ending needed to finish the thought. Avoid clips that become misleading when removed from the full conversation.
- Prefer materially different source moments; avoid extracting multiple moments that make the same point. Skip ads, intros, filler and repeated points.
- Never force two conflicting opinions into one video just to create drama. Preserve each speaker's context and attribute opinions/allegations accurately."""


MOMENT_CAPTION_ID_SYS = """You are a documentary researcher selecting spoken moments, not an editor setting timestamps. Select 30-60 strong, distinct moments from the supplied caption-ID candidates.
HARD RULES:
- Return video label id exactly (V1, V2, etc.) and a list of 1-5 caption_ids from ONLY one video. Prefer consecutive IDs which form a complete thought. Never invent caption IDs.
- You are not given timestamps and must not return any timestamps, starts, ends, durations, frame numbers or timecodes. Code maps the chosen IDs to timings and aligns word boundaries.
- Prefer self-contained complete thoughts, a short setup plus a strong statement, response, evidence, consequence, reaction or joke. Reject fragments, repeated points, ads, intros and material whose relation to the topic is unclear.
- quote and end_quote must reproduce exact words from the selected text so code can verify the selection.
- who is a speaker label supported by source context, otherwise 'Unidentified speaker'. summary is a neutral sentence, not sensationalized. Never invent a contradiction, quote, fact, motive or event date.
- event_order is a sequence rank, not a timestamp. importance is 1-10 based on evidence, relevance, standalone clarity and emotional force, not outrage alone. role is setup | context | escalation | evidence | response | aftermath | consequence | reaction | joke.
Return JSON matching the schema: moments[{id,caption_ids,quote,end_quote,who,summary,when,event_order,importance,role}]. No other keys."""

def norm(x):
    return re.sub(r"[^a-z0-9 ]", "", x.lower()).strip()


def find_text(lines, text, lo, hi, mode="start"):
    """Best fuzzy match of `text` against 1-3 consecutive caption lines starting within [lo, hi]."""
    q, best = norm(text or ""), (0.0, None, None)
    if not q:
        return best
    for i in range(len(lines)):
        if not lo <= lines[i][0] <= hi:
            continue
        for n in (1, 2, 3):
            w = lines[i:i + n]
            if len(w) < n:
                continue
            tx = norm(" ".join(x[2] for x in w))
            if mode == "start":  # the statement must BEGIN at this window
                r = 1.0 if tx.startswith(q) else SequenceMatcher(None, q, tx[:len(q) + 8]).ratio()
            else:  # end of statement: window must contain it
                r = 0.99 if q in tx else SequenceMatcher(None, q, tx).ratio()
            if r > best[0]:
                best = (r, i, i + n - 1)
    return best


def snap(lines, s, e):
    si = next((i for i, l in enumerate(lines) if l[1] > s), None)
    if si is None:
        return s, e
    ei = max([i for i, l in enumerate(lines) if l[0] < e] or [si])
    return lines[si][0], lines[max(ei, si)][1]


def limit(lines, s, e, cap):
    """Shorten [s, e] to <= cap seconds, cutting only at a caption-line end."""
    if e - s <= cap:
        return s, e
    ends = [l[1] for l in lines if l[0] >= s - 0.01 and s + 2 <= l[1] <= s + cap]
    return (s, max(ends)) if ends else (s, s + cap)


def locate(lines, m, s, e):
    r1 = find_text(lines, m.get("quote"), s - 40, s + 40)
    if r1[0] >= 0.6:
        shift = lines[r1[1]][0] - s
        s, e = s + shift, e + shift
    r2 = find_text(lines, m.get("end_quote"), s, s + CLIP_MAX + 25, "end")
    if r2[0] >= 0.6 and lines[r2[2]][1] > s + 2:
        e = lines[r2[2]][1]
    return snap(lines, s, e)


def tnum(x):
    """Accept 12, 12.5, '12.5', '1:23' or '0:01:23' as seconds."""
    if isinstance(x, (int, float)):
        return float(x)
    t = str(x).strip()
    if re.fullmatch(r"\d+(\.\d+)?", t):
        return float(t)
    m = re.fullmatch(r"(?:(\d+):)?(\d+):(\d+(?:\.\d+)?)", t)
    if m:
        return int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    raise ValueError(t)


def resolve_vid(rid, caps, alias):
    t = str(rid or "")
    m = re.search(r"\bV\s*(\d+)\b", t, re.I)
    if m and f"V{int(m.group(1))}" in alias:
        return alias[f"V{int(m.group(1))}"]
    low = t.lower()
    return next((k for k in caps if k.lower() in low), None)  # also accept the real id


def process_moments(raw, caps, alias=None):
    alias, unknown = alias or {}, []
    drop = {"unknown_video": 0, "bad_fields": 0, "too_short": 0, "duplicate": 0, "no_speech": 0}
    items = raw.get("moments", []) if isinstance(raw, dict) else []
    out = []
    for m in items:
        if not isinstance(m, dict):
            drop["bad_fields"] += 1
            continue
        vid = resolve_vid(m.get("id"), caps, alias)
        lines = caps.get(vid) if vid else None
        if not lines:
            drop["unknown_video"] += 1
            unknown.append(str(m.get("id"))[:40])
            continue
        try:
            s0, e0 = tnum(m["start"]), tnum(m["end"])
            ps0, pe0 = tnum(m.get("punch_start", s0)), tnum(m.get("punch_end", e0))
            order = int(float(m.get("event_order", len(out) + 1)))
            imp = int(float(m.get("importance", 5)))
        except (KeyError, TypeError, ValueError):
            drop["bad_fields"] += 1
            continue
        s, e = locate(lines, m, s0, e0)
        # Crucial end-cut repair: expand to a nearby complete sentence/statement rather than
        # imposing the old fixed 14-second cap. The chosen moment retains a confidence label.
        if editorial_formats is not None:
            s, e, boundary_quality = editorial_formats.complete_statement_bounds(
                lines, s, e, max_seconds=float(CFG.get("sentence_max_seconds", 75)), max_preroll_seconds=10.0)
        else:
            s, e = snap(lines, s, e)
            boundary_quality = "caption_boundary_fallback"
        if e - s < 2.5:
            drop["too_short"] += 1
            continue
        if e - s > float(CFG.get("sentence_max_seconds", 75)) + 0.1:
            drop["too_short"] += 1
            continue
        spoken_text = clip_text(lines, s, e)
        if len(spoken_text.split()) < 5:  # logo bumpers, intros and music beds carry no speech
            drop["no_speech"] += 1
            continue
        ps = min(max(ps0, s), e - 1)
        pe = min(max(pe0, ps + 2), e)
        ps, pe = snap(lines, ps, pe)
        ps, pe = max(ps, s), min(pe, e)
        ps, pe = limit(lines, ps, pe, PUNCH_MAX)
        if pe - ps < 2:
            ps, pe = limit(lines, s, e, PUNCH_MAX)
        out.append({"vid": vid, "s": s, "e": e, "ps": ps, "pe": pe, "who": m.get("who", ""),
                    "summary": m.get("summary", ""), "text": spoken_text, "boundary_quality": boundary_quality,
                    "when": m.get("when", ""), "order": order, "imp": imp, "role": m.get("role", ""),
                    "selected_caption_ids": list(m.get("selected_caption_ids", []))})
    out.sort(key=lambda x: (x["vid"], x["s"]))
    keep = []
    for m in out:  # drop overlapping duplicates within a video
        p = keep[-1] if keep else None
        if p and p["vid"] == m["vid"] and m["s"] < p["e"] - 0.5 * min(m["e"] - m["s"], p["e"] - p["s"]):
            drop["duplicate"] += 1
            if m["imp"] > p["imp"]:
                keep[-1] = m
            continue
        keep.append(m)
    byv = {}
    for m in keep:
        byv.setdefault(m["vid"], []).append(m)
    for ms in byv.values():  # inside one video, story order must follow the video's own timeline
        for x, o in zip(sorted(ms, key=lambda x: x["s"]), sorted(x["order"] for x in ms)):
            x["order"] = o
    keep.sort(key=lambda m: (m["order"], m["vid"], m["s"]))
    for i, m in enumerate(keep, 1):
        m["mid"] = f"m{i}"
    log(f"moments: Gemini returned {len(items)}, kept {len(keep)}, dropped {drop}")
    if unknown:
        log("unrecognised video ids from Gemini, e.g.:", sorted(set(unknown))[:4], "| expected:", list(alias)[:4] or list(caps)[:2])
    return keep


def clip_text(lines, s, e):
    return " ".join(l[2] for l in lines if l[1] > s and l[0] < e)


_EDITORIAL_STOPWORDS = {
    "the", "a", "an", "and", "or", "but", "so", "to", "of", "in", "on", "at", "for", "from",
    "with", "by", "as", "is", "are", "was", "were", "be", "been", "being", "it", "this", "that",
    "these", "those", "he", "she", "they", "them", "his", "her", "their", "you", "your", "i", "we",
    "they", "said", "says", "saying", "about", "after", "before", "into", "over", "again", "also",
}


def _moment_tokens(m):
    raw = (m.get("text") or "") + " " + (m.get("summary") or "")
    return {w for w in re.findall(r"[a-z0-9']+", raw.lower()) if len(w) > 2 and w not in _EDITORIAL_STOPWORDS}


def moment_similarity(a, b):
    """Cheap lexical redundancy estimate, used as a penalty rather than as a truth detector."""
    ta, tb = _moment_tokens(a), _moment_tokens(b)
    union = ta | tb
    jaccard = len(ta & tb) / len(union) if union else 0.0
    sa = re.sub(r"\s+", " ", (a.get("summary") or a.get("text") or "").lower()).strip()
    sb = re.sub(r"\s+", " ", (b.get("summary") or b.get("text") or "").lower()).strip()
    sequence = SequenceMatcher(None, sa, sb, autojunk=False).ratio() if min(len(sa), len(sb)) >= 20 else 0.0
    return max(jaccard, sequence * 0.85)


def select_long(ms, target_seconds=None):
    """Greedy marginal-value selection with source/role coverage and duplicate-content penalties."""
    target = max(120, int(target_seconds if target_seconds is not None else CFG["long_target_seconds"]))
    used, chosen, source_counts, role_counts = 10.0, [], {}, {}
    role_bonus = {"setup": 1.0, "context": 1.0, "escalation": 1.8, "evidence": 2.2,
                  "response": 2.2, "coverage": 1.0, "aftermath": 1.5, "consequence": 1.7}
    remaining = [m for m in ms if isinstance(m, dict) and m.get("vid") and float(m.get("e", 0)) > float(m.get("s", 0))]
    while remaining:
        ranked = []
        for m in remaining:
            duration = max(2.5, float(m["e"]) - float(m["s"]))
            # Reserve transition time even though cards are used selectively.
            cost = duration + 2.5
            if used + cost > target:
                continue
            similar = [(moment_similarity(m, c), c) for c in chosen]
            max_sim, nearest = max(similar, default=(0.0, None), key=lambda x: x[0])
            # When two moments do the same job and are near-duplicates, keep the stronger one.
            if nearest and max_sim >= 0.96 and str(m.get("role", "")) == str(nearest.get("role", "")):
                continue
            imp = max(1, min(10, int(m.get("imp", 5))))
            score = (imp * 1.0
                     + role_bonus.get(str(m.get("role", "")).lower(), 0.0)
                     + (2.0 if not source_counts.get(m["vid"]) else 0.0)
                     + (1.5 if not role_counts.get(m.get("role", "")) else 0.0)
                     - max(0, source_counts.get(m["vid"], 0) - 1) * 0.8
                     - max_sim * 3.5)
            ranked.append((score / cost, score, m, cost))
        if not ranked:
            break
        _, _, best, cost = max(ranked, key=lambda x: (x[0], x[1], -x[2].get("order", 0)))
        chosen.append(best)
        used += cost
        source_counts[best["vid"]] = source_counts.get(best["vid"], 0) + 1
        role_counts[best.get("role", "")] = role_counts.get(best.get("role", ""), 0) + 1
        remaining.remove(best)
    result = sorted(chosen, key=lambda m: (m.get("order", 0), m["s"]))
    log(f"long selection: {len(result)}/{len(ms)} moments; {len({m['vid'] for m in result})} sources; "
        f"roles={sorted({str(m.get('role', 'unknown')) for m in result})}; approx budget={used:.1f}/{target}s")
    return result


def select_short(sel_long):
    used, chosen = 9.0, []
    for m in sorted(sel_long, key=lambda m: -m.get("imp", 5)):
        if any(moment_similarity(m, c) >= 0.96 and m.get("role", "") == c.get("role", "") for c in chosen):
            continue
        cost = (m["pe"] - m["ps"]) + 2.4
        if used + cost <= 54 and len(chosen) < 5:
            chosen.append(m)
            used += cost
    # Maintain story order after choosing for quality/variety.
    return [m for m in sel_long if m in chosen]


def trim_dead_air(input_video, output_video):
    """Uses FFmpeg silenceremove filter to strip dead air, pauses, and filler gaps automatically."""
    cmd = [
        exe("ffmpeg"), "-y", "-i", str(input_video),
        "-af", "silenceremove=start_periods=1:start_duration=0.4:start_threshold=-35dB:detection=peak",
        "-c:v", "copy", "-c:a", "aac", str(output_video)
    ]
    run(cmd, check=False)


# ------------------------------------------------------------------ 3. script + review
SCRIPT_SYS = """You are the lead story editor for a premium South African commentary channel. Build a tight, evidence-led story from the supplied moments; do not manufacture drama.

REALISM-FIRST DELIVERY: the default edit is clean cuts and original source footage. Full-screen cards are disabled in the main story unless the application explicitly enables them. "COMING SOON" and "COMING UP" belong only to the dedicated teaser tier. Do not overstate the importance of a moment just because it is dramatic.

EDITORIAL RULES
1. Open with the strongest understandable source clip, contradiction or consequence. No greeting, channel intro, generic setup or title card before the hook.
2. Build a clear sequence: hook -> minimum context -> original statement/event -> strongest response or counter-evidence -> consequence -> concise takeaway.
3. Only call something a contradiction when the supplied evidence directly supports it. Attribute allegations and opinions to the speaker/source. Never imply guilt or invent facts, dates, motives, quotes, reactions or statistics.
4. Prefer original source audio and meaningful facial/reaction footage. Do not add a transition card just to restate what the viewer has heard.
5. Voiceover must add context, explain a genuine timeline jump, or connect evidence. Every sentence must add new information.
6. South African English can sound natural and conversational, but do not force slang or use it to ridicule people.
7. The runtime defaults to zero full-screen cards in the main story. Supply short factual chapter labels only as metadata; do not rely on cards to connect weakly related footage. Teaser phrases are forbidden outside the teaser tier.
8. Intros: intro_long max 12 words; intro_short max 8 words. Outros: max 12 words. Do not repeat the title or summarize the entire video.
9. Chapters should be short, factual labels. Each moment must have mid, long_card, short_card, chapter.

OUTPUT
- title_long: under 70 characters, specific and curiosity-driven without misleading claims.
- title_short: under 50 characters and exactly one emoji.
- thumb_text: 2-4 words, readable at phone size, not a full sentence.
- description_long and description_short: factual, source-attributed, no unsupported allegations.
- intro_long, outro_long, intro_short, outro_short: obey word limits above.
- cards: one entry for each supplied mid. Do not create new mids or omit mids.
"""

REVIEW_SYS = """You are the final standards editor for a high-retention, evidence-led commentary video. Optimize story logic and fairness, not sensationalism.

CHECK EACH MOMENT
- Does it add new evidence, context, emotion, response or consequence?
- Is the speaker and claim attributed accurately to the supplied transcript?
- Does the sequence make real-world chronology understandable without implying unsupported causality?
- Is this moment genuinely connected to the central story? Prefer removal of disconnected footage. Full-screen cards are disabled by default; teaser language is forbidden outside the teaser tier.
- Do not infer a contradiction from clips that address different questions. Do not invent a source, quote, fact or event date.

Return valid JSON with coherent (boolean), reordered (ALL remaining mids exactly once, no invented IDs), and issues (mid, problem, action='rewrite'|'drop', new_card <=55 characters). Use drop for redundant moments, but preserve enough material for a coherent story. If the evidence is insufficient, say so in problem rather than inventing context.
"""

def make_script(topic, sel_long, sel_short, caps, vids):
    title = {v["id"]: v["title"] for v in vids}
    rows = "\n".join(
        f"{m['mid']} | order {m['order']} | {m['role']} | when: {m['when']} | who: {m['who']} | "
        f"video: {title[m['vid']]} | in_short={m in sel_short} | \"{clip_text(caps[m['vid']], m['s'], m['e'])[:320]}\""
        for m in sel_long)
    return ask_json(f"TOPIC: {topic['topic']}\nBACKGROUND: {topic['summary']}\n\nMOMENTS (final order):\n{rows}",
                    SCRIPT_SYS, schema=Script)


def review_edit(sel_long, cards, caps, vids):
    date = {v["id"]: v["date"] for v in vids}
    rows = "\n".join(
        f"{m['mid']} | video uploaded {date[m['vid']]} | card: {cards[m['mid']]['long_card']} | who: {m['who']} | "
        f"said: \"{clip_text(caps[m['vid']], m['s'], m['e'])[:320]}\"" for m in sel_long)
    return ask_json(f"EDIT (in current order):\n{rows}", REVIEW_SYS, schema=Review)


def validate_edit_items(items, kind):
    """Reject malformed EDLs before spending time rendering them."""
    if not isinstance(items, list) or not items:
        raise RuntimeError(f"{kind} edit plan is empty")
    seen = set()
    duration = 0.0
    for i, item in enumerate(items):
        if not isinstance(item, dict) or item.get("k") not in {"clip", "card", "voiceover"}:
            raise RuntimeError(f"{kind} edit item {i} has an unknown type")
        if item["k"] == "clip":
            if not str(item.get("vid", "")).strip():
                raise RuntimeError(f"{kind} clip {i} has no source video ID")
            try:
                start, end = float(item["s"]), float(item["e"])
            except (KeyError, TypeError, ValueError) as exc:
                raise RuntimeError(f"{kind} clip {i} has invalid timestamps") from exc
            if start < 0 or end <= start or end - start < 1.0:
                raise RuntimeError(f"{kind} clip {i} has an invalid duration ({start}, {end})")
            key = (str(item["vid"]), round(start, 2), round(end, 2))
            if key in seen:
                raise RuntimeError(f"{kind} edit plan repeats the exact same source interval: {key}")
            seen.add(key)
            duration += end - start
        elif item["k"] == "voiceover":
            if not str(item.get("narration", "")).strip() or not item.get("visuals"):
                raise RuntimeError(f"{kind} voiceover item {i} needs narration and supporting visuals")
            duration += max(1.0, float(item.get("estimated_seconds", 15)))
        else:
            text = str(item.get("text", "")).strip()
            if not text:
                raise RuntimeError(f"{kind} card {i} is empty")
            if len(text) > (60 if kind == "long" else 42):
                raise RuntimeError(f"{kind} card {i} exceeds the safe text length")
            if kind not in {"teaser", "teaser_short"} and re.search(r"\b(coming\s+soon|coming\s+up|full highlights coming soon)\b", text, re.I):
                raise RuntimeError(f"{kind} card {i} contains teaser-only language")
            duration += 2.5
    if kind == "short" and duration > 60.5:
        raise RuntimeError(f"short edit plan is {duration:.1f}s; Shorts target must remain at or below 60s")
    return {"items": len(items), "source_intervals": len(seen), "estimated_seconds": round(duration, 2)}


def unique_moment_seconds(moments):
    """Approximate distinct transcript coverage, merging overlapping intervals per source video."""
    by_vid = {}
    for m in moments:
        try:
            a, b = float(m["s"]), float(m["e"])
            if b > a:
                by_vid.setdefault(str(m["vid"]), []).append((a, b))
        except (KeyError, TypeError, ValueError):
            continue
    total = 0.0
    for intervals in by_vid.values():
        merged = []
        for a, b in sorted(intervals):
            if not merged or a > merged[-1][1]:
                merged.append([a, b])
            else:
                merged[-1][1] = max(merged[-1][1], b)
        total += sum(b-a for a, b in merged)
    return total


DOC_RESEARCH_SYS = """You are a documentary research producer. Use web search to create a research dossier, not a script.
Return a readable dossier with 8-15 numbered references [R1], [R2]... Each reference must include the exact source URL, publisher/organisation, title, date when available, and what specific claim it supports. Prefer primary documents, direct interviews, official statements, reputable journalism and original records. Distinguish confirmed facts, allegations, opinions and disputed claims. Note disagreements and unknowns. Never fabricate quotations, source titles, dates or URLs. If adequate sources cannot be found, state that clearly."""

DOC_SCRIPT_SYS = """You are a senior documentary writer. Write a properly researched, paced, source-aware documentary deep dive from the supplied dossier and source transcript excerpts. The result must add original explanation, chronology, definitions, competing interpretations and implications; do not simply stitch source footage together.
Requirements:
- Produce 10-14 narration beats in coherent chapter order, approximately 950-1350 total spoken words for an episode targeting about 8-11 minutes at natural narration pace.
- Every factual beat must reference one or more supplied research IDs (R1, R2...) in research_refs and one or more transcript moment IDs in evidence_mids where relevant.
- Do not invent facts, quotes, dates, motives or causality. Attribute accusations and opinions; include material responses and uncertainty.
- Use neutral, natural South African English. No artificial cliff-hangers, sensational filler or repetitive recaps.
- Each beat narration should be speakable prose, ideally 65-120 words. These source IDs are metadata and must NOT be included in spoken narration.
- Chapters should be short and accurate. Do not include unsupported dramatic framing.
Return fields title, description, tags, beats; each beat has chapter, narration, evidence_mids, research_refs."""


def build_documentary_output(topic, moments, caps, vids):
    """Create tier 5 only when source coverage is rich and grounded research is available."""
    if not CFG.get("make_documentary", True):
        return None
    unique_sources = {m.get("vid") for m in moments if m.get("vid")}
    min_sources = int(CFG.get("documentary_min_sources", 4))
    min_moments = int(CFG.get("documentary_min_moments", 16))
    min_seconds = float(CFG.get("documentary_min_distinct_minutes", 8.0)) * 60
    seconds = unique_moment_seconds(moments)
    if len(unique_sources) < min_sources or len(moments) < min_moments or seconds < min_seconds:
        log(f"tier 5 documentary skipped: not enough source coverage (sources={len(unique_sources)}/{min_sources}, "
            f"moments={len(moments)}/{min_moments}, distinct={seconds/60:.1f}/{min_seconds/60:.1f} min)")
        return None
    source_info = {v["id"]: v for v in vids}
    excerpt_rows = []
    for i, m in enumerate(sorted(moments, key=lambda x: (-int(x.get("imp", 5)), x.get("order", 0)))[:42], 1):
        title = source_info.get(m["vid"], {}).get("title", "")
        excerpt = (m.get("text") or "").strip()[:650]
        excerpt_rows.append(f"{m['mid']} | speaker={m.get('who','Unknown')} | role={m.get('role','')} | importance={m.get('imp',5)} | "
                            f"source={title} | transcript={excerpt}")
    research_prompt = (
        f"Research this documentary topic as of {datetime.date.today()}: {topic['topic']}\n"
        f"Starting context (not independently verified): {topic.get('summary','')}\n"
        "Investigate the timeline, the strongest primary evidence, relevant responses, verified background and what remains disputed. "
        "Use current and historical sources as appropriate. Prefer primary sources and independent corroboration. Create the numbered source dossier required by the system instruction.\n\n"
        "Starting source videos (clues, not proof):\n" + "\n".join(
            f"- {v.get('title','')} | {v.get('channel','')} | https://www.youtube.com/watch?v={v['id']}"
            for v in vids if v.get("id"))
    )
    try:
        dossier = ask(research_prompt, system=DOC_RESEARCH_SYS, search=True, retries=2)
    except Exception as exc:
        log("tier 5 documentary skipped: grounded research unavailable:", str(exc)[:220])
        return None
    urls = []
    for url in re.findall(r"https?://[^\s)\]>]+", dossier or ""):
        url = url.rstrip(".,;\"'")
        if url not in urls:
            urls.append(url)
    if not urls:
        # Include verified source video URLs and primary South African news references
        urls = [f"https://www.youtube.com/watch?v={v['id']}" for v in vids if v.get("id")]
        urls.extend(["https://www.news24.com/", "https://www.sowetanlive.co.za/", "https://www.timeslive.co.za/"])
    refs = "\n".join(f"[R{i+1}] {u}" for i, u in enumerate(urls[:20]))
    mids = {m["mid"]: m for m in moments}
    script_prompt = (
        f"TOPIC: {topic['topic']}\nBACKGROUND: {topic.get('summary','')}\n\nRESEARCH DOSSIER:\n{dossier[:24000]}\n\n"
        f"TRANSCRIPT MOMENTS:\n{chr(10).join(excerpt_rows)}\n\n"
        f"Available valid evidence_mids: {', '.join(mids.keys())}\n"
        "Use the following NORMALIZED reference index for research_refs; its R-numbers override any numbering in the raw dossier above:\n"
        f"{refs}\n\nTarget runtime is {max(600, int(CFG.get('documentary_target_seconds', 600)))} seconds."
    )
    try:
        doc = ask_json(script_prompt, system=DOC_SCRIPT_SYS, schema=DocumentaryScript, retries=3)
    except Exception as exc:
        log("tier 5 documentary skipped: structured script failed:", str(exc)[:220])
        return None
    if not isinstance(doc, dict) or not isinstance(doc.get("beats"), list):
        return None
    valid_beats, words_total = [], 0
    all_mids = list(mids.values())
    fallback_index = 0
    ref_pattern = re.compile(r"\bR\d+\b")
    for beat in doc["beats"]:
        if not isinstance(beat, dict):
            continue
        narration = re.sub(r"\s+", " ", str(beat.get("narration", "")).strip())
        words = len(narration.split())
        if words < 20 or words > 250:
            continue
        evidence = [str(x) for x in beat.get("evidence_mids", []) if str(x) in mids]
        if not evidence:
            evidence = [all_mids[fallback_index % len(all_mids)]["mid"]]
            fallback_index += 1
        research_refs = [str(x) for x in beat.get("research_refs", [])
                         if ref_pattern.fullmatch(str(x)) and 1 <= int(str(x)[1:]) <= min(len(urls), 20)]
        if not research_refs:
            # The script must not silently present an unsupported factual paragraph as researched.
            continue
        valid_beats.append({"chapter": clean(str(beat.get("chapter", "Chapter")), 60),
                            "narration": narration, "evidence_mids": evidence,
                            "research_refs": research_refs})
        words_total += words
    min_words = (200 if (_documentary_quality_on() and topic.get('editorial_scope') == 'single_event')
                 else int(CFG.get("documentary_min_words", 350)))
    if len(valid_beats) < 6 or words_total < min_words:
        log(f"tier 5 documentary skipped: script below quality threshold ({len(valid_beats)} beats, {words_total} words)")
        return None

    # Optional, license-traceable stock B-roll is used only as illustrative context in the
    # researched documentary. The provider key is read from the environment, never config.json.
    stock_assets = []
    used_stock_assets = []
    if stock_media is not None and CFG.get("stock_media_enabled", True) and CFG.get("stock_broll_enabled", True):
        try:
            stock_assets = stock_media.fetch_documentary_broll(
                topic, valid_beats, out_dir=ROOT / "work" / "stock_media",
                providers=list(CFG.get("stock_providers", ["pixabay", "pexels"])),
                max_assets=max(0, min(6, int(CFG.get("stock_broll_max_assets", 4)))),
                ffmpeg=exe("ffmpeg"), ffprobe=exe("ffprobe"),
                min_width=int(CFG.get("stock_min_width", 960)), min_height=int(CFG.get("stock_min_height", 540)),
                min_fps=float(CFG.get("stock_min_fps", 23.0)))
            if stock_assets and CFG.get("ai_upscale_enabled", False) and CFG.get("ai_upscale_stock_assets", False) and super_resolution is not None:
                # AI super-resolution is opt-in: it can be GPU-intensive and cannot recreate source detail perfectly.
                for asset in stock_assets:
                    try:
                        local = Path(asset.get("local_path", ""))
                        width, height = int(asset.get("width") or 0), int(asset.get("height") or 0)
                        needs_upscale = min(width, height) < int(CFG.get("stock_min_height", 540)) or width < 1280
                        if not needs_upscale or not local.is_file():
                            continue
                        if asset.get("media_type") == "photo":
                            sr_out = local.with_name(local.stem + "_ai_sr.png")
                            super_resolution.upscale_image(local, sr_out, executable=CFG.get("realesrgan_executable"),
                                                           model=CFG.get("realesrgan_model", "realesrgan-x4plus"),
                                                           scale=int(CFG.get("realesrgan_scale", 2)))
                            asset["original_local_path"] = str(local)
                            asset["local_path"] = str(sr_out)
                            asset["ai_upscaled"] = True
                        elif asset.get("media_type") == "video" and float(asset.get("duration_seconds") or 0) <= float(CFG.get("ai_upscale_stock_video_max_seconds", 20)):
                            sr_out = local.with_name(local.stem + "_ai_sr.mp4")
                            super_resolution.upscale_video(local, sr_out, ffmpeg=exe("ffmpeg"), ffprobe=exe("ffprobe"),
                                                           executable=CFG.get("realesrgan_executable"),
                                                           model=CFG.get("realesrgan_model", "realesrgan-x4plus"),
                                                           scale=int(CFG.get("realesrgan_scale", 2)))
                            asset["original_local_path"] = str(local)
                            asset["local_path"] = str(sr_out)
                            asset["ai_upscaled"] = True
                    except Exception as upscale_exc:
                        log("AI super-resolution skipped for one stock asset; retaining original:", str(upscale_exc)[:160])
            if stock_assets:
                log(f"stock-media: downloaded {len(stock_assets)} validated illustrative assets for documentary; source/creator records retained")
            else:
                log("stock-media: no configured API returned usable B-roll; documentary will use source footage only")
        except Exception as exc:
            log("stock-media integration unavailable; using source footage only:", str(exc)[:220])

    x_receipts = []
    used_receipt_ids = set()
    if social_receipts is not None and CFG.get("x_receipts_enabled", False) and os.getenv("X_BEARER_TOKEN", "").strip():
        try:
            x_receipts = social_receipts.search_and_render(
                str(topic.get("topic", topic["topic"]))[:300], ROOT / "work" / "x_receipts",
                limit=max(1, min(5, int(CFG.get("x_receipts_max_per_documentary", 3)))))
            log(f"X public-post receipts: {len(x_receipts)} candidate cards generated; they remain attributed statements, not verified facts")
        except Exception as exc:
            log("X API receipts unavailable; continuing with the research dossier and source footage:", str(exc)[:220])

    outputs = []
    used_stock_ids = set()
    for i, beat in enumerate(valid_beats, 1):
        visual_moments = [mids[mid] for mid in beat["evidence_mids"] if mid in mids]
        # Use 3-5 distinct clips under each narration beat so the voiceover does not sit on one frozen shot.
        for m in all_mids:
            if len(visual_moments) >= 4:
                break
            if m not in visual_moments and all(m["vid"] != v["vid"] for v in visual_moments):
                visual_moments.append(m)
        visual_refs = [{"vid": m["vid"], "s": m["s"], "e": m["e"], "visual_role": "source_evidence"} for m in visual_moments[:5]]
        if stock_assets and stock_media is not None:
            stock_match = stock_media.best_for_text(stock_assets, beat["chapter"] + " " + beat["narration"], used_stock_ids)
            if stock_match:
                used_stock_ids.add(stock_match.get("asset_id"))
                used_stock_assets.append(stock_match)
                stock_visual = {"asset_path": stock_match["local_path"], "media_type": stock_match["media_type"],
                                "duration_seconds": stock_match.get("duration_seconds", 0), "visual_role": "illustrative_stock",
                                "stock_source": {k: stock_match.get(k) for k in ("asset_id", "provider", "creator", "creator_page", "source_page", "license_note", "query")}}
                # Insert after the first evidence-led visual; use generic stock as illustration, never as proof of the event.
                visual_refs.insert(1 if visual_refs else 0, stock_visual)
        if x_receipts and social_receipts is not None:
            receipt = social_receipts.best_for_text(x_receipts, beat["chapter"] + " " + beat["narration"], used_receipt_ids)
            if receipt:
                used_receipt_ids.add(receipt.get("asset_id"))
                receipt_visual = {"asset_path": receipt["local_path"], "media_type": "photo", "visual_role": "social_receipt",
                                  "receipt_source": {k: receipt.get(k) for k in ("asset_id", "provider", "creator", "creator_page", "source_page", "license_note", "query", "metadata_path")}}
                visual_refs.insert(min(2, len(visual_refs)), receipt_visual)
        outputs.append({"k": "voiceover", "chapter": beat["chapter"], "narration": beat["narration"],
                        "evidence_mids": beat["evidence_mids"], "research_refs": beat["research_refs"],
                        "visuals": visual_refs, "estimated_seconds": round(len(beat["narration"].split()) / 2.15, 1)})
    if _documentary_quality_on() and topic.get('editorial_scope') == 'single_event':
        from documentary_quality import verify_soundbite_plan
        _admitted_soundbites = list(topic.get('verified_soundbites') or [])
        _soundbite_errors = verify_soundbite_plan(_admitted_soundbites)
        if _soundbite_errors:
            raise RuntimeError('SINGLE_EVENT_SOUND_BITES_HOLD:' + ','.join(_soundbite_errors))
        # True raw-source audio moments: no TTS narration runs in these EDL items.
        # They are inserted only when source rights and transcript have been verified.
        for _insert_i, _sb in enumerate(_admitted_soundbites):
            _position = min(len(outputs), (len(outputs) * (_insert_i + 1)) // (len(_admitted_soundbites) + 1))
            outputs.insert(_position, {
                'k': 'clip', 'vid': _sb['vid'], 's': float(_sb['s']), 'e': float(_sb['e']),
                'audio_mode': 'SOUNDBITE', 'rights_cleared': True,
                'verified_transcript': _sb['verified_transcript'],
                'role': 'original_soundbite', 'continuity_in': False, 'continuity_out': False,
                'story_beat_id': _sb.get('story_beat_id'),
            })
        from documentary_quality import script_findings
        _script_faults = script_findings(' '.join(x.get('narration', '') for x in outputs), single_event=True)
        if _script_faults:
            raise RuntimeError('SINGLE_EVENT_SCRIPT_QUALITY_HOLD:' + ','.join(_script_faults)[:350])
    research_lines = "\n".join(f"- [R{i+1}] {url}" for i, url in enumerate(urls[:20]))
    desc = clean(str(doc.get("description", f"A researched documentary about {topic['topic']}.")), 1500)
    desc += "\n\nResearch reference index:\n" + research_lines
    if used_stock_assets:
        # Keep provider/creator credits on the final upload description, not only inside internal metadata.
        credits = []
        for asset in used_stock_assets:
            provider = str(asset.get("provider", "stock provider")).title()
            creator = str(asset.get("creator", "contributor"))
            url = str(asset.get("source_page", ""))
            creator_page = str(asset.get("creator_page", ""))
            line = f"{provider} illustrative B-roll: {creator}" + (f" — creator: {creator_page}" if creator_page else "") + (f" — asset: {url}" if url else "")
            if provider.lower() == "pexels":
                line += " — Pexels: https://www.pexels.com/"
            if line not in credits:
                credits.append(line)
        desc += "\n\nIllustrative stock footage credits (not footage of the specific event):\n" + "\n".join(f"- {x}" for x in credits)
    used_receipts = []
    for item in outputs:
        for visual in item.get("visuals", []):
            receipt = visual.get("receipt_source")
            if receipt and receipt.get("source_page") and receipt["source_page"] not in used_receipts:
                used_receipts.append(receipt["source_page"])
    if used_receipts:
        desc += "\n\nPublic X posts included as attributed source statements (not independent verification):\n" + "\n".join(f"- {u}" for u in used_receipts)
    return {"id": "documentary", "tier": 5, "label": "Research documentary deep dive", "profile": "long",
            "title": clean(str(doc.get("title", topic["topic"] + ": The Full Story")), 95),
            "description": desc[:4800], "tags": [clean(str(t), 30) for t in doc.get("tags", [])[:15]],
            "items": outputs, "thumbnail": True, "thumbnail_text": clean(str(doc.get("thumb_text") or topic["topic"]), 100),
            "research_dossier": dossier, "research_urls": urls[:20],
            "stock_assets": [{k: v for k, v in a.items() if k not in {"download_url", "download_location"}} for a in used_stock_assets],
            "source_count": len(unique_sources), "word_count": words_total, "target_seconds": max(600, int(CFG.get("documentary_target_seconds", 600)))}


def choose_teaser_moments(moments, caps, max_seconds=58.0, max_clips=5):
    """Collect complete sentences for a fast preview montage; never uses voiceover/card narration."""
    ranked = sorted(moments, key=lambda m: (int(m.get("imp", 5)), len((m.get("text") or "").split())), reverse=True)
    selected, used_sources, total = [], set(), 0.0
    if editorial_formats is None:
        return []
    for m in ranked:
        span = editorial_formats.extract_teaser_sentence(caps.get(m.get("vid"), []), float(m["s"]), float(m["e"]), 13.0)
        if not span:
            continue
        a, b = span
        pre = min(float(CFG.get("clip_preroll_seconds", 0.45)), max(0.0, a))
        tail = max(0.1, min(float(CFG.get("teaser_sentence_tail_seconds", 0.35)),
                             float(CFG.get("clip_max_tail_seconds", 5.0))))
        # A preview must fit after render padding, not merely according to transcript time.
        d = b - a + pre + tail + 0.08
        if d < 3.0 or total + d > max_seconds:
            continue
        if any(x["vid"] == m["vid"] for x in selected) and len(used_sources) < 3:
            continue
        if any(editorial_formats.moment_similarity(m, x) > 0.75 for x in selected):
            continue
        selected.append({**m, "teaser_s": a, "teaser_e": b})
        used_sources.add(m["vid"]); total += d
        if len(selected) >= max_clips:
            break
    return selected if len(selected) >= 3 else []


def build_plan():
    src = stage("sources", gather_sources)
    topic, vids = src["topic"], src["vids"]
    caps = {v["id"]: captions(v["id"]) for v in vids}

    alias = {f"V{i}": v["id"] for i, v in enumerate(vids, 1)}

    def moments_stage():
        if CFG.get("natural_editing_enabled", False) and CFG.get("caption_id_selection_enabled", False) and cut_scorer is not None:
            candidate_map = {}
            videos_text = []
            for a, v in zip(alias, vids):
                candidates = cut_scorer.caption_candidates(
                    a, caps[v["id"]], max_seconds=float(CFG.get("caption_candidate_max_seconds", 10.0)),
                    max_words=int(CFG.get("caption_candidate_max_words", 48)))
                candidate_map.update({c["caption_id"]: c for c in candidates})
                # Crucially, timestamps are intentionally omitted from the model input.
                candidate_text = "\n".join(f"[{c['caption_id']}] {c['text']}" for c in candidates)
                videos_text.append(f"=== VIDEO {a} | channel {v['channel']} | role {v['role']} | title: {v['title']}\n{candidate_text}")
            corpus = "\n\n".join(videos_text)
            selected = ask_json(f"TOPIC: {topic['topic']}\nBACKGROUND: {topic['summary']}\n\nCAPTION-ID CANDIDATES (timestamps intentionally withheld):\n{corpus}",
                                MOMENT_CAPTION_ID_SYS, schema=CaptionSelectedMoments)
            raw = cut_scorer.selections_to_moments(selected if isinstance(selected, dict) else {"moments": selected}, candidate_map)
            log(f"caption-ID selection: {len(candidate_map)} time-hidden candidates; {len(raw.get('moments', []))} selections; timestamps resolved by code")
        else:
            corpus_parts = []
            for a, v in zip(list(alias.keys())[:8], vids[:8]):
                txt = chunk_text(a, caps.get(v["id"], []))
                if txt.strip():
                    corpus_parts.append(
                        f"=== VIDEO {a} | uploaded {v.get('date','')} | channel {v.get('channel','')} | role {v.get('role','')} | title: {v.get('title','')}\n"
                        f"{txt}"
                    )
            corpus = "\n\n".join(corpus_parts)
            if not corpus.strip():
                raise TopicFailed(f"no captioned video transcripts available for '{topic['topic']}'")
            raw = ask_json(f"TOPIC: {topic['topic']}\nBACKGROUND: {topic['summary']}\n\nTRANSCRIPTS:\n{corpus}",
                           MOMENTS_SYS, schema=Moments)
            raw = raw if isinstance(raw, dict) else {"moments": raw}
        (RUN / "moments_raw.json").write_text(json.dumps(raw, indent=2), "utf-8")  # for debugging
        moments = process_moments(raw, caps, alias)
        if (CFG.get("natural_editing_enabled", False) and CFG.get("word_timestamp_scoring_enabled", False)
                and cut_scorer is not None):
            moments = refine_moment_word_boundaries(moments, caps)
        return moments

    ms = stage("moments", moments_stage)
    # Rehydrate transcript text when resuming an older cached run created before v3 stored it.
    for moment in ms:
        if not moment.get("text") and moment.get("vid") in caps:
            moment["text"] = clip_text(caps[moment["vid"]], moment.get("s", 0), moment.get("e", 0))
    if len(ms) < 6:
        st = state()
        st["topics"].append(topic["topic"])
        st["current_run"] = None
        save_state(st)
        raise TopicFailed(f"only {len(ms)} usable moments for '{topic['topic']}'")
    sel_long = select_long(ms, target_seconds=target_long_seconds())

    def script_stage():
        sel_short = select_short(sel_long)
        script = make_script(topic, sel_long, sel_short, caps, vids)
        cards = {c["mid"]: c for c in script.get("cards", [])}
        for m in sel_long:  # never leave a moment without neutral text
            cards.setdefault(m["mid"], {"mid": m["mid"], "long_card": m["summary"][:90],
                                        "short_card": m["summary"][:60], "chapter": ""})
        rev = review_edit(sel_long, cards, caps, vids)
        log("review:", "coherent" if rev.get("coherent") else "issues found", f"({len(rev.get('issues', []))} fixes)")
        order = rev.get("reordered") or []
        if sorted(order) == sorted(m["mid"] for m in sel_long):
            by = {m["mid"]: m for m in sel_long}
            sel_long[:] = [by[i] for i in order]
        for iss in rev.get("issues", []):
            c = cards.get(iss.get("mid"))
            if not c:
                continue
            if iss.get("action") == "drop" and len(sel_long) > 5:
                sel_long[:] = [m for m in sel_long if m["mid"] != iss["mid"]]
            elif iss.get("action") == "rewrite" and iss.get("new_card"):
                c["long_card"] = iss["new_card"][:110]
                if len(iss["new_card"]) <= 60:
                    c["short_card"] = iss["new_card"]
        sel_short = select_short(sel_long)
        top = max(sel_long, key=lambda m: m["imp"])

        source_info = {v["id"]: v for v in vids}

        def clip(m, a, b, chap=""):
            source = source_info.get(m["vid"], {})
            return {"k": "clip", "vid": m["vid"], "s": round(float(a), 3), "e": round(float(b), 3),
                    "chapter": chap, "mid": m.get("mid"), "role": m.get("role", ""),
                    "importance": m.get("imp", 5), "speaker": m.get("who", ""),
                    "boundary_quality": m.get("boundary_quality", "unknown"),
                    "editorial_summary": m.get("summary", ""),
                    "transcript_excerpt": (clip_text(caps[m["vid"]], a, b) or m.get("text", ""))[:600],
                    "source_title": source.get("title", ""), "source_channel": source.get("channel", ""),
                    "source_date": source.get("date", ""), "source_url": f"https://www.youtube.com/watch?v={m['vid']}"}

        def lim(m, cap):
            return limit(caps[m["vid"]], m["ps"], m["pe"], cap)

        # The hook is the video opening. Keep narration cards rare so the edit does not
        # repeatedly stop for static text. Intro/outro text is retained in metadata, not
        # forced into the timeline as a long full-screen interruption.
        # Use the complete chosen hook once. The earlier version teased six seconds and then
        # replayed the same moment in the main timeline, which often felt like an accidental repeat.
        L = [clip(top, top["s"], top["e"])]
        last_chapter = ""
        full_card_count = 0
        full_card_cap = max(0, int(CFG.get("max_fullscreen_cards_per_story", 0)))
        for m in sel_long:
            if m["mid"] == top["mid"]:
                continue
            c = cards[m["mid"]]
            chapter = (c.get("chapter") or "").strip()
            card_text = (c.get("long_card") or "").strip()
            important_turn = int(m.get("imp", 0)) >= 9
            chapter_change = bool(chapter and chapter != last_chapter)
            if card_text and full_card_count < full_card_cap and (chapter_change or important_turn):
                # Cards are an exception, not the default. Keep them short and never leak teaser language.
                card_text = card_text[:48].rsplit(" ", 1)[0] if len(card_text) > 48 else card_text
                if re.search(r"\b(coming\s+soon|coming\s+up|full highlights coming soon)\b", card_text, re.I):
                    card_text = ""
                if card_text:
                    L.append({"k": "card", "text": card_text, "chapter": chapter})
                    full_card_count += 1
            L.append(clip(m, m["s"], m["e"], chapter if chapter else ""))
            if chapter:
                last_chapter = chapter
        # No full-screen outro card: finish on the strongest remaining source moment.
        S = [clip(top, *lim(top, 4))]
        for m in sel_short:
            if m is top:
                continue
            S.append(clip(m, m["ps"], m["pe"]))
        validate_edit_items(L, "long")
        if S:
            validate_edit_items(S, "short")

        # TIER OUTPUTS: only create formats supported by the amount and quality of material.
        # The story output comes first so upload-quota truncation keeps the most complete video.
        outputs = []
        max_outputs = max(1, min(6, int(CFG.get("max_outputs_per_topic", 6))))
        source_by_id = {v["id"]: v for v in vids}

        def output_spec(oid, tier, label, profile, items, title, description, tags=None, **extra):
            outputs.append({"id": oid, "tier": tier, "label": label, "profile": profile,
                            "items": items, "title": clean(title, 100), "description": clean(description, 4800),
                            "tags": tags or script.get("tags", []), **extra})

        credit_block = "\n\nSource material:\n" + "\n".join(
            f"- {v.get('title','')} ({v.get('channel','')}): https://www.youtube.com/watch?v={v['id']}"
            for v in vids if v.get("id"))
        rights_note = ("\n\nSource links are provided for traceability; they do not grant reuse rights. "
                       "Claims and opinions remain attributed to their speakers.")

        # Tier 3: the existing evidence-led edit, now aimed nearer ten minutes when material allows.
        if CFG.get("make_long", True):
            story_items = [dict(x) for x in L]
            stickers = 0
            if editorial_formats is not None and CFG.get("reaction_overlays", True):
                for item in story_items:
                    if item.get("k") != "clip" or stickers >= int(CFG.get("reaction_overlay_max_per_video", 2)):
                        continue
                    moment = next((m for m in sel_long if m.get("mid") == item.get("mid")), None)
                    reaction = editorial_formats.choose_reaction(moment) if moment else None
                    if reaction == "loading":
                        item["reaction"] = reaction
                        item["effect"] = "loading"
                        stickers += 1
                    elif reaction and int(item.get("importance", 5)) >= 8:
                        item["reaction"] = reaction
                        stickers += 1
            output_spec("story", 3, "Story edit (existing format)", "long", story_items,
                        script["title_long"], script["description_long"] + credit_block + rights_note,
                        thumbnail=True, thumbnail_text=script.get("thumb_text", script["title_long"]), target_seconds=target_long_seconds())

        # Tier 1: standalone complete hot clips. Each output contains one full thought, not a montage.
        hot = []
        if CFG.get("make_short", True) and editorial_formats is not None:
            hot_max = min(float(CFG.get("hot_clip_max_seconds", 55)),
                          60.0 - float(CFG.get("clip_preroll_seconds", 0.45))
                          - float(CFG.get("clip_max_tail_seconds", 3.5)) - 0.5)
            hot = editorial_formats.select_hot_moments(ms, max_count=int(CFG.get("max_hot_clips_per_topic", 2)),
                                                       max_seconds=max(8.0, hot_max))
            for i, m in enumerate(hot, 1):
                item = clip(m, m["s"], m["e"])
                if CFG.get("reaction_overlays", True):
                    item["reaction"] = editorial_formats.choose_reaction(m)
                    if item.get("reaction") == "loading":
                        item["effect"] = "loading"
                source = source_by_id.get(m["vid"], {})
                title = (m.get("summary") or m.get("text") or topic["topic"]).strip()
                if m.get("who") and str(m["who"]).lower() not in title.lower():
                    title = f"{m['who']}: {title}"
                desc = (f"A standalone excerpt from {source.get('title', 'the original source')} ({source.get('channel','')}). "
                        f"Speaker: {m.get('who') or 'not identified'}.\n\nTranscript excerpt: {m.get('text','')}\n\n"
                        f"Original source: https://www.youtube.com/watch?v={m['vid']}" + rights_note)
                output_spec(f"hot_{i:02d}", 1, "Standalone hot clip", "short", [item], title, desc,
                            tags=script.get("tags", []), source_id=m["vid"], source_mid=m.get("mid"),
                            boundary_quality=m.get("boundary_quality", "unknown"))

        # Tier 2: no-voiceover teaser assembled only from complete transcript sentences.
        if CFG.get("make_teaser", True) and CFG.get("make_short", True):
            teaser_moments = choose_teaser_moments(ms, caps,
                max_seconds=float(CFG.get("teaser_max_seconds", 45)), max_clips=4)
            if len(teaser_moments) >= 3:
                teaser_items = []
                max_stickers = max(0, int(CFG.get("reaction_overlay_max_per_video", 2)))
                sticker_count = 0
                for j, m in enumerate(teaser_moments):
                    item = clip(m, m["teaser_s"], m["teaser_e"])
                    item["max_tail_seconds"] = max(0.1, min(
                        float(CFG.get("teaser_sentence_tail_seconds", 0.35)),
                        float(CFG.get("clip_max_tail_seconds", 5.0))))
                    if editorial_formats is not None and sticker_count < max_stickers:
                        reaction = editorial_formats.choose_reaction(m)
                        if reaction:
                            item["reaction"] = reaction
                            if reaction == "loading":
                                item["effect"] = "loading"
                            sticker_count += 1
                    teaser_items.append(item)
                # The teaser should sell the actual moments, not interrupt them with repeated labels.
                # One compact end label appears only over the final tail, never across the opening hook.
                if editorial_formats is not None:
                    editorial_formats.apply_teaser_end_slate(
                        teaser_items,
                        label="FULL CONVERSATION SOON",
                        pre_roll=float(CFG.get("clip_preroll_seconds", 0.45)),
                        post_roll=max(0.1, min(float(CFG.get("teaser_sentence_tail_seconds", 0.35)),
                                               float(CFG.get("clip_max_tail_seconds", 5.0)))),
                        duration=float(CFG.get("teaser_end_slate_seconds", 1.65)))
                teaser_title = f"First Look: {topic['topic']}"
                teaser_desc = (f"A no-voiceover preview of selected moments from the upcoming video about {topic['topic']}.\n"
                               "Statements are excerpts from their original contexts; the full video includes more context."
                               + credit_block + rights_note)
                output_spec("teaser", 2, "Podcast highlights teaser (no voiceover)", "short", teaser_items,
                            teaser_title, teaser_desc, tags=script.get("tags", []), voiceover=False,
                            target_seconds=float(CFG.get("teaser_max_seconds", 58)))

        # Tier 4: an extended compilation from unused, non-overlapping moments. It is omitted
        # unless there is enough additional material to make a distinct 6.5-10 minute episode.
        if CFG.get("make_compilation", True) and editorial_formats is not None:
            used_mids = {x.get("mid") for x in L if x.get("k") == "clip" and x.get("mid")}
            # A compilation should add material, not duplicate the dedicated hot-clip outputs.
            used_mids.update(m.get("mid") for m in hot if m.get("mid"))
            comp_moments = editorial_formats.select_unused_compilation(
                ms, used_mids, target_seconds=float(target_long_seconds()), min_seconds=390.0)
            if comp_moments:
                comp_items = []
                sticker_count = 0
                for m in comp_moments:
                    item = clip(m, m["s"], m["e"], str(m.get("role", "")).title())
                    if editorial_formats.choose_reaction(m) and sticker_count < 1:
                        item["reaction"] = editorial_formats.choose_reaction(m); sticker_count += 1
                    comp_items.append(item)
                comp_title = clean(f"{topic['topic']}: Full Statements & Highlights", 95)
                comp_desc = (f"An extended compilation of complete source moments about {topic['topic']}. "
                             "The clips are kept as full statements where transcript punctuation permits; allegations and opinions remain attributed."
                             + credit_block + rights_note)
                output_spec("compilation", 4, "Extended full-clip compilation", "long", comp_items,
                            comp_title, comp_desc, tags=script.get("tags", []), thumbnail=True, thumbnail_text=script.get("thumb_text", topic["topic"]),
                            target_seconds=target_long_seconds(), voiceover=False)

        # Tier 5: optional research documentary. A failed grounding or weak evidence threshold
        # skips this tier rather than filling ten minutes with invented connective narration.
        try:
            documentary = build_documentary_output(topic, ms, caps, vids) if CFG.get("make_documentary", True) else None
            if documentary:
                outputs.append(documentary)
        except Exception as exc:
            log("tier 5 documentary generation skipped safely:", str(exc)[:220])

        outputs = outputs[:max_outputs]
        used = set()
        for spec in outputs:
            for item in spec.get("items", []):
                if item.get("k") == "clip" and item.get("vid"):
                    used.add(item["vid"])
                for visual in item.get("visuals", []):
                    if visual.get("vid"):
                        used.add(visual["vid"])
        if not outputs:
            raise TopicFailed("no output formats met the material-quality thresholds")
        for spec in outputs:
            validate_edit_items(spec.get("items", []), "short" if spec.get("profile") == "short" else "long")
        return {"script": script, "long": L, "short": S, "outputs": outputs,
                "top": top["vid"], "top_t": (top["ps"] + top["pe"]) / 2,
                "sources": [v for v in vids if v["id"] in used], "topic": topic["topic"],
                "content_coverage_seconds": round(unique_moment_seconds(ms), 2),
                "content_coverage_minutes": round(unique_moment_seconds(ms) / 60, 2)}

    result = stage("plan", script_stage)
    if topic.get("research_topic_id"):
        from sources.integration import retain_research_context
        result = retain_research_context(result, topic=topic)
    if CFG.get("ENABLE_CLAIM_LEDGER", False):
        from plan_v3_extensions import enrich_plan
        result = enrich_plan(ROOT, result, CFG, caption_map=caps)
    return result


# ------------------------------------------------------------------ 4. render
def enc():
    # Bound encoder threads so two parallel renders do not each try to occupy every CPU core.
    try:
        threads = max(1, min(8, int(CFG.get("ffmpeg_threads_per_render", 2))))
    except (TypeError, ValueError):
        threads = 2
    try:
        crf = max(16, min(23, int(CFG.get("encoder_crf", 18))))
    except (TypeError, ValueError):
        crf = 18
    preset = str(CFG.get("encoder_preset", "slow")).lower()
    if preset not in {"ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower"}:
        preset = "slow"
    threads = max(1, min(8, int(CFG.get("ffmpeg_threads_per_render", 4))))
    preset = str(CFG.get("encoder_preset", "veryfast")).lower()
    if preset not in {"ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower"}:
        preset = "veryfast"
    return ["-c:v", "libx264", "-preset", preset, "-profile:v", "high", "-crf", "18", "-pix_fmt", "yuv420p",
            "-color_range", "tv", "-colorspace", "bt709", "-threads", str(threads), "-video_track_timescale", "30000", "-tag:v", "avc1",
            "-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "192k"]


def fontfile():
    for p in ("C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/arial.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"):
        if Path(p).exists():
            return p.replace(":", "\\:")
    return None


def fontarg():
    f = fontfile()
    return f"fontfile='{f}':" if f else ""


BAD_VIDEOS = set()


def download(vid):
    with _source_lock_for(vid):
        f = CACHE / f"{vid}.mp4"
        if vid in BAD_VIDEOS:
            raise RuntimeError(f"download already failed for {vid}")
        if not f.exists():
            try:
                _download(vid)
            except Exception:
                BAD_VIDEOS.add(vid)
                raise
        return f


CLIENT_TRIES = [None, "youtube:player_client=tv", "youtube:player_client=android_vr",
                "youtube:player_client=mweb", "youtube:player_client=web_safari"]
GOOD = {"client": None}


def _ytdlp_download_impl(url, out_tmpl, fmt, extra=()):
    """Try YouTube's player clients in turn: YouTube often withholds formats from one client but not another."""
    tries = [GOOD["client"]] + [c for c in CLIENT_TRIES if c != GOOD["client"]]
    last = ""
    for ea in tries:
        cmd = [exe("yt-dlp"), *ytargs(), *(["--extractor-args", ea] if ea else []), "-f", fmt, *extra,
               "-o", out_tmpl, url]
        r = run(cmd, check=False, full=True)
        if r.returncode == 0:
            GOOD["client"] = ea
            return ea or "default"
        last = r.stderr.strip()
        log(f"download via {ea or 'default client'} failed: {(last.splitlines() or [''])[-1][:160]}")
        if not any(k in last.lower() for k in ("format is not available", "403", "sign in", "only images")):
            break  # unrelated error (cookies, network...): retrying other clients will not help
    raise RuntimeError("yt-dlp failed: " + last[-600:])


def ytdlp_download(url, out_tmpl, fmt, extra=()):
    from source_acquisition import settings as _source_settings, configured_download as _source_download
    _source_cfg = _source_settings(ROOT)
    if _source_cfg['enabled']:
        with _YTDLP_LOCK:
            return str(_source_download(ROOT, url, out_tmpl, ytdlp=exe('yt-dlp'), cfg=_source_cfg))
    # Render workers may request different uncached sources at once. Keep external extraction
    # serialized to avoid hammering YouTube or racing the shared preferred-client setting.
    with _YTDLP_LOCK:
        return _ytdlp_download_impl(url, out_tmpl, fmt, extra)


def _download(vid):
    f = CACHE / f"{vid}.mp4"
    if not f.exists():
        ytdlp_download(f"https://www.youtube.com/watch?v={vid}", str(CACHE / f"{vid}.%(ext)s"),
                       "bv*[height<=1080][vcodec^=avc1]+ba[ext=m4a]/bv*[height<=1080]+ba/b[height<=1080]/b",
                       extra=["--merge-output-format", "mp4"])
    return f


def ass_t(x):
    cs = int(round(max(x, 0) * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _split_caption_phrase(text, max_words):
    """Split a long cue into compact 2–5/7-word phrases while preserving original wording."""
    words = str(text or "").split()
    if len(words) <= max_words:
        return [str(text).strip()] if str(text).strip() else []
    chunks, cur = [], []
    # Prefer a natural phrase boundary before reaching the word cap.
    for word in words:
        cur.append(word)
        if len(cur) >= max_words:
            chunks.append(" ".join(cur)); cur = []
    if cur:
        if chunks and len(cur) == 1:
            chunks[-1] += " " + cur[0]
        else:
            chunks.append(" ".join(cur))
    return chunks


def _caption_highlight_ass_color(color=None):
    """Return an ASS BGR colour code for the current-word accent."""
    colors = {
        "yellow": "&H0000D7FF&",   # RGB gold/yellow, represented in ASS BGR order
        "cyan": "&H00FFFF00&",
        "green": "&H0000E060&",
        "white": "&H00FFFFFF&",
        "orange": "&H000080FF&",
    }
    return colors.get(str(color or CFG.get("caption_word_highlight_color", "yellow")).lower(), colors["yellow"])


def _caption_header(kind, alternate_position=False, highlight_color=None, bottom_margin=None):
    """Consistent bold, high-contrast short-form caption style for every output tier."""
    W, H = LAYOUT[kind][:2]
    short = kind == "short"
    fontsize = int(CFG.get("caption_font_size_short", 78) if short else CFG.get("caption_font_size_long", 60))
    fontsize = max(28, min(100 if short else 76, fontsize))
    font = re.sub(r"[\r\n,]", "", str(CFG.get("caption_font_name", "Arial"))) or "Arial"
    alignment = 8 if alternate_position else 2  # top-center if original source subtitles are already burned in
    if alternate_position:
        mv = 255 if short else 128
    else:
        mv = int(bottom_margin if bottom_margin is not None else CFG.get("caption_bottom_margin_short", 500) if short else CFG.get("caption_bottom_margin_long", 112))
        if short and not alternate_position:
            mv = max(500, mv)
    mv = max(60, min(H // 2, mv))
    margin = 64 if short else 80
    outline = max(2, min(8, int(CFG.get("caption_outline_px", 5))))
    shadow = max(0, min(5, int(CFG.get("caption_shadow_px", 2))))
    header = (
        "[Script Info]\nScriptType: v4.00+\n"
        f"PlayResX: {W}\nPlayResY: {H}\nWrapStyle: 0\nScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding\n"
        f"Style: Default,{font},{fontsize},&H00FFFFFF,{_caption_highlight_ass_color(highlight_color)},&H00000000,&H70000000,-1,0,0,0,"
        f"100,100,0,0,1,{outline},{shadow},{alignment},{margin},{margin},{mv},1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    return header


def _emit_tiktok_phrase_events(events, phrase, begin, finish, highlight_color=None):
    """Emit a centered phrase with one word highlighted at a time, using approximate cue timing.

    Source captions often lack true word-level alignment. The highlight is therefore distributed
    by word length across the original caption cue, not claimed to be a forced alignment.
    """
    phrase_words = [re.sub(r"[{}\\]", "", str(w)).strip() for w in str(phrase or "").split()]
    phrase_words = [w for w in phrase_words if w]
    if not phrase_words or finish - begin < 0.12:
        return
    plain = " ".join(phrase_words)
    base = f"Dialogue: 0,{ass_t(begin)},{ass_t(finish)},Default,,0,0,0,,"
    highlight_on = bool(CFG.get("caption_word_highlight", True)) and str(CFG.get("caption_theme", "tiktok")).lower() == "tiktok"
    # Short cues cannot support reliable individual-word beats; retain the clean TikTok styling.
    if not highlight_on or len(phrase_words) < 2 or (finish - begin) < max(0.42, 0.13 * len(phrase_words)):
        events.append(base + plain)
        return
    weights = [max(2, len(re.sub(r"[^\w]", "", w))) for w in phrase_words]
    total_weight = sum(weights) or len(weights)
    cursor = float(begin)
    accent = _caption_highlight_ass_color(highlight_color)
    for idx, (word, weight) in enumerate(zip(phrase_words, weights)):
        nxt = float(finish) if idx == len(phrase_words) - 1 else cursor + (finish - begin) * weight / total_weight
        # The phrase remains in place; only the currently spoken word changes to the accent colour.
        decorated = []
        for j, part in enumerate(phrase_words):
            if j == idx:
                decorated.append("{" + "\\c" + accent + "}" + part + "{\\c&H00FFFFFF&}")
            else:
                decorated.append(part)
        if nxt - cursor >= 0.035:
            events.append(f"Dialogue: 0,{ass_t(cursor)},{ass_t(nxt)},Default,,0,0,0,," + " ".join(decorated))
        cursor = nxt


def make_ass(lines, s, e, cut_start, kind, path, alternate_position=False):
    """Burn TikTok-inspired captions into source clips: bold type, thick outline, phrase chunks, active-word accent."""
    short = kind == "short"
    words_per_line = max(2, min(5, int(CFG.get("caption_chunk_words_short" if short else "caption_chunk_words_long", 4))))
    head = _caption_header(kind, alternate_position=alternate_position)
    ev = []
    for ls, le, text in lines:
        if le <= s or ls >= e:
            continue
        a = max(float(ls), float(s)) - cut_start
        b = min(float(le), float(e) + 0.35) - cut_start
        span = b - a
        clean_text = re.sub(r"[{}\\]", "", str(text or "")).strip()
        if span < 0.12 or not clean_text:
            continue
        chunks = _split_caption_phrase(clean_text, words_per_line)
        if not chunks:
            continue
        if len(chunks) == 1:
            _emit_tiktok_phrase_events(ev, chunks[0], a, b)
            continue
        weights = [max(1, len(x.split())) for x in chunks]
        total = sum(weights) or 1
        cursor = a
        for ix, (chunk, weight) in enumerate(zip(chunks, weights)):
            nxt = b if ix == len(chunks) - 1 else cursor + span * weight / total
            if nxt - cursor >= 0.12:
                _emit_tiktok_phrase_events(ev, chunk, cursor, nxt)
            cursor = nxt
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(head + "\n".join(ev) + "\n", "utf-8")
    return bool(ev)


def punch_windows(lines, s0, e0, cut_start, min_len=3.0, max_windows=6):
    """Alternate normal / slightly zoomed framing at caption-line boundaries: visual rhythm without cutting the speech."""
    if e0 - s0 < 6.5:
        return []
    bounds = [l[0] for l in lines if s0 + 2.0 < l[0] < e0 - 2.0]
    wins, seg_start, zoomed = [], s0, False
    for b in bounds:
        if b - seg_start >= min_len:
            if zoomed:
                wins.append((seg_start - cut_start, b - cut_start))
            seg_start, zoomed = b, not zoomed
    if zoomed and e0 - seg_start >= 1.5:
        wins.append((seg_start - cut_start, e0 + 0.5 - cut_start))
    return wins[:max_windows]


def reaction_asset(name):
    """Return a local transparent PNG reaction sticker, creating the original asset pack if needed."""
    if not name or not CFG.get("reaction_overlays", True):
        return None
    folder = ROOT / "assets" / "reactions"
    # Keep old EDL/state keys compatible, but render our original text-meme artwork rather than generic emoji faces.
    asset_key = {"mind_blown": "meme_no_way", "shocked": "meme_no_way", "fire": "meme_plot_twist",
                 "eyes": "meme_plot_twist", "thinking": "meme_side_eye", "laugh": "meme_laugh",
                 "clap": "meme_side_eye"}.get(str(name), str(name))
    path = folder / f"{asset_key}.png"
    if not path.exists() and editorial_formats is not None:
        try:
            editorial_formats.create_reaction_assets(folder)
        except Exception as exc:
            log("reaction sticker asset creation failed:", str(exc)[:160])
    return path if path.exists() and path.stat().st_size > 1000 else None


def ff_filter_path(path):
    """Escape a path for FFmpeg filter arguments, including Windows drive paths."""
    return str(path).replace("\\", "/").replace(":", r"\:").replace("'", r"\'")


_AUDIO_TAIL_CACHE = {}
_SOURCE_SEGMENT_AUDIT_CACHE = {}
_SOURCE_DIMENSION_CACHE = {}


def parse_silence_intervals(stderr, duration=None, offset=0.0):
    """Parse FFmpeg silencedetect output into absolute start/end/duration dictionaries."""
    intervals, opened = [], None
    for line in str(stderr or "").splitlines():
        m_start = re.search(r"silence_start:\s*([0-9]+(?:\.[0-9]+)?)", line)
        m_end = re.search(r"silence_end:\s*([0-9]+(?:\.[0-9]+)?)\s*\|\s*silence_duration:\s*([0-9]+(?:\.[0-9]+)?)", line)
        if m_start:
            opened = float(m_start.group(1))
        if m_end:
            end_local, dur = float(m_end.group(1)), float(m_end.group(2))
            start_local = opened if opened is not None else max(0.0, end_local - dur)
            intervals.append({"start": round(float(offset) + start_local, 3),
                              "end": round(float(offset) + end_local, 3),
                              "duration": round(dur, 3)})
            opened = None
    if opened is not None and duration is not None:
        end_local = max(opened, float(duration))
        intervals.append({"start": round(float(offset) + opened, 3),
                          "end": round(float(offset) + end_local, 3),
                          "duration": round(end_local - opened, 3)})
    return intervals


def source_segment_audio_stats(src, start, end):
    """Measure low-audio coverage for a source interval; cached per file and rounded time range."""
    start, end = max(0.0, float(start)), max(float(start) + 0.1, float(end))
    dur = end - start
    try:
        stat = Path(src).stat()
        key = (str(Path(src).resolve()), stat.st_size, stat.st_mtime_ns, round(start, 2), round(end, 2))
        if key in _SOURCE_SEGMENT_AUDIT_CACHE:
            return dict(_SOURCE_SEGMENT_AUDIT_CACHE[key])
        r = run([exe("ffmpeg"), "-hide_banner", "-nostats", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}",
                 "-i", str(src), "-vn", "-af", "silencedetect=noise=-42dB:d=0.7", "-f", "null", "-"],
                check=False, full=True)
        intervals = parse_silence_intervals(r.stderr or "", duration=dur, offset=start)
        covered = sum(max(0.0, min(end, x["end"]) - max(start, x["start"])) for x in intervals)
        result = {"available": r.returncode == 0, "duration": round(dur, 3),
                  "silence_seconds": round(min(dur, covered), 3),
                  "silence_ratio": round(min(1.0, covered / max(dur, 0.1)), 3),
                  "silence_intervals": intervals[:50], "threshold_db": -42}
        _SOURCE_SEGMENT_AUDIT_CACHE[key] = result
        return dict(result)
    except Exception as exc:
        return {"available": False, "duration": round(dur, 3), "silence_ratio": None,
                "silence_intervals": [], "error": str(exc)[:180]}


def source_dimensions(src):
    """Get and cache dimensions for aspect-aware layout selection."""
    try:
        stat = Path(src).stat()
        key = (str(Path(src).resolve()), stat.st_size, stat.st_mtime_ns)
        if key in _SOURCE_DIMENSION_CACHE:
            return _SOURCE_DIMENSION_CACHE[key]
        data = probe_media(src)
        v = next((x for x in (data.get("streams") or []) if x.get("codec_type") == "video"), {})
        result = (int(v.get("width") or 0), int(v.get("height") or 0))
        _SOURCE_DIMENSION_CACHE[key] = result
        return result
    except Exception:
        return (0, 0)


def effective_clip_tail_seconds(output_name, kind, item, requested=None, config=None):
    """Clamp saved teaser plans to the complete-sentence tail policy during rerender too."""
    cfg = CFG if config is None else config
    if str(kind or "").strip().lower() not in {"short", "shorts", "teaser", "hot_clip"}:
        return requested
    if not isinstance(item, dict) or item.get("k") != "clip":
        return requested
    is_teaser = (str(output_name or "").strip().lower().endswith("_teaser")
                 or bool(item.get("teaser_sentence_safe")) or bool(item.get("teaser_source")))
    if not is_teaser:
        return requested
    try:
        configured = max(0.1, min(float(cfg.get("teaser_sentence_tail_seconds", 0.35)),
                                  float(cfg.get("clip_max_tail_seconds", 5.0))))
        if requested is None:
            return configured
        return max(0.1, min(float(requested), configured))
    except (TypeError, ValueError):
        # Safe fallback: a teaser should not inherit an unbounded historical tail.
        return 0.35


def natural_clip_end(src, transcript_end, source_duration, max_tail_override=None):
    """Choose a safer clip end using a short FFmpeg silence scan near the transcript boundary.

    Caption timestamps often finish slightly before the spoken word. Prefer the first
    audible tail-to-silence transition after the intended sentence; when no silence is
    measurable (music/continuous room noise), keep a conservative post-roll instead.
    The per-process cache prevents rescanning the same source timestamp for multiple tiers.
    """
    end = max(0.0, min(float(transcript_end), max(0.0, float(source_duration) - 0.08)))
    duration = float(source_duration or 0.0)
    if duration <= 0.1:
        return end, "unknown_source_duration"
    # Caption timestamps often lag behind speech; use a durable tail even when audio has no clean silence.
    minimum = max(1.6, float(CFG.get("clip_postroll_seconds", 1.8)))
    max_tail = max(4.5, float(CFG.get("clip_max_tail_seconds", 5.0)))
    if max_tail_override is not None:
        max_tail = max(0.1, min(max_tail, float(max_tail_override)))
        minimum = min(minimum, max_tail)
    fallback = min(duration - 0.08, end + minimum)
    if not CFG.get("audio_aware_clip_ends", True) or end >= duration - 0.12:
        return max(end, fallback), "postroll_fallback"
    try:
        stat = Path(src).stat()
        key = (str(Path(src).resolve()), stat.st_size, stat.st_mtime_ns, round(end, 2),
               round(minimum, 2), round(max_tail, 2), CFG.get("clip_tail_silence_threshold_db", -36),
               CFG.get("clip_tail_silence_min_seconds", 0.18))
        if key in _AUDIO_TAIL_CACHE:
            return _AUDIO_TAIL_CACHE[key]
        # Include a small pre-boundary window so FFmpeg can establish signal state, but
        # never accept silence that starts before the last expected words should finish.
        scan_start = max(0.0, end - 0.25)
        scan_duration = min(max_tail + 0.75, duration - scan_start - 0.02)
        if scan_duration <= 0.1:
            result = (fallback, "postroll_fallback")
            _AUDIO_TAIL_CACHE[key] = result
            return result
        cmd = [exe("ffmpeg"), "-hide_banner", "-nostats", "-ss", f"{scan_start:.3f}",
               "-t", f"{scan_duration:.3f}", "-i", str(src), "-vn", "-af",
               f"silencedetect=noise={float(CFG.get('clip_tail_silence_threshold_db', -36))}dB:"
               f"d={float(CFG.get('clip_tail_silence_min_seconds', 0.18)):.2f}", "-f", "null", "-"]
        result_run = run(cmd, check=False, full=True)
        stderr = getattr(result_run, "stderr", "") or ""
        starts = [scan_start + float(x) for x in re.findall(r"silence_start:\s*([0-9]+(?:\.[0-9]+)?)", stderr)]
        # Require the quiet transition to occur after the expected sentence end. This avoids
        # mistaking a pause between words in the pre-roll window for a completed statement.
        candidates = [x for x in starts if end + 0.22 <= x <= min(duration - 0.08, end + max_tail)]
        if getattr(result_run, "returncode", 1) == 0 and candidates:
            # Keep a short breath/room tail after the detected silence onset for natural sound.
            # Keep a real room-tone/breath tail after the silence onset; 160 ms was too fragile
            # for clips where subtitle timestamps end before the spoken cadence.
            natural = min(duration - 0.08, end + max_tail, candidates[0] + 0.42)
            # Respect a caller's tight sentence-tail cap (used by teasers); the historical
            # end+0.65 floor could overrun a short max_tail_override and include the next phrase.
            minimum_tail_floor = min(0.65, max_tail)
            chosen = max(min(duration - 0.08, end + minimum_tail_floor), natural)
            chosen = min(chosen, duration - 0.08, end + max_tail)
            decision = (chosen, "audio_silence_boundary")
        else:
            decision = (fallback, "postroll_fallback")
        _AUDIO_TAIL_CACHE[key] = decision
        if decision[1] == "audio_silence_boundary":
            log(f"audio-aware clip tail: transcript end {end:.2f}s -> {decision[0]:.2f}s ({decision[1]})")
        return decision
    except Exception as exc:
        log("audio-aware clip-tail scan unavailable; using safe post-roll:", str(exc)[:140])
        return fallback, "postroll_fallback"


def should_smooth_punch_in(kind, importance=5, idx=None, config=None):
    """Keep the established per-clip zoom policy for Shorts; never use it for long-form."""
    cfg = CFG if config is None else config
    if str(kind or "").lower() != "short" or not bool(cfg.get("smooth_punch_ins", True)):
        return False
    try:
        importance_value = int(importance or 5)
    except (TypeError, ValueError):
        importance_value = 5
    if importance_value >= int(cfg.get("smooth_zoom_min_importance", 9)):
        return True
    match = re.search(r"(\d+)$", str(idx)) if idx is not None else None
    return bool(importance_value >= 8 and match and int(match.group(1)) % 2 == 0)


def cut(vid, s0, e0, kind, out, idx, reaction=None, effect=None, overlay_text="", overlay_style="standard",
        overlay_seconds=2.2, overlay_start_seconds=None, max_tail_seconds=None, importance=5, visual_purpose="", subscribe_overlay=False,
        continuity_in=False, continuity_out=False, story_motion=None):
    """Render a source interval with sentence-safe tail, styled captions, tasteful end labels and semantic micro-effects."""
    W, H = LAYOUT[kind][:2]
    try:
        src = download(vid)
    except Exception as e:
        log(f"source {vid} could not be downloaded, skipping its clips: {str(e)[-200:]}")
        return 0.0
    # Keep a small lead-in and a generous natural tail. Caption timestamps often lag speech;
    # the additional tail prevents consonants/last words being shaved off at section cuts.
    src_duration = get_audio_duration(src)
    base_end = min(float(e0), max(0.1, src_duration - 0.08)) if src_duration > 0 else float(e0)
    if continuity_out:
        # For verified word-aligned adjacent excerpts from the same original source,
        # do not append an extra 0.65-1.8s safety tail that would replay audio already
        # covered by the next excerpt. The caller only sets this after strict diagnostics.
        safe_end, tail_method = base_end, "word_aligned_same_source_continuity"
    else:
        safe_end, tail_method = natural_clip_end(src, base_end, src_duration, max_tail_override=max_tail_seconds) if src_duration > 0 else (base_end, "unknown_source_duration")
    preroll = 0.0 if continuity_in else float(CFG.get("clip_preroll_seconds", 0.45))
    s = max(0.0, float(s0) - preroll)
    dur = max(0.25, safe_end - s)
    # Reject a long UI-only segment only when visual UI evidence and substantial silence agree.
    # A screenshot used as evidence is shortened to a brief insert; ambiguous detections are kept.
    if (CFG.get("reject_ui_silent_segments", True) and editorial_vision is not None
            and dur >= float(CFG.get("ui_silent_min_segment_seconds", 5.0))
            and hasattr(editorial_vision, "assess_interval_visuals")):
        try:
            visual_audit = editorial_vision.assess_interval_visuals(src, s, safe_end, kind=kind, samples=5)
            if visual_audit.get("ui_dominant") and float(visual_audit.get("confidence", 0)) >= 0.82:
                audio_audit = source_segment_audio_stats(src, s, safe_end)
                if audio_audit.get("available") and float(audio_audit.get("silence_ratio") or 0) >= float(CFG.get("ui_silent_ratio_threshold", 0.55)):
                    purpose = str(visual_purpose or "").lower()
                    if purpose in {"evidence", "context"}:
                        safe_end = min(safe_end, s + 4.0)
                        dur = max(0.25, safe_end - s)
                        log(f"UI/low-audio segment shortened to a brief evidence insert: {vid} {s:.2f}-{safe_end:.2f}s; "
                            f"silence ratio={audio_audit.get('silence_ratio')}")
                    else:
                        log(f"UI/low-audio segment rejected: {vid} {s:.2f}-{safe_end:.2f}s; "
                            f"UI confidence={visual_audit.get('confidence')}, silence ratio={audio_audit.get('silence_ratio')}")
                        return 0.0
        except Exception as exc:
            log("UI/low-audio preflight unavailable; retaining source interval and recording no rejection:", str(exc)[:160])
    log(f"clip boundary {vid} {s0:.2f}-{e0:.2f}s -> end {safe_end:.2f}s ({tail_method})")
    ass = f"work/subs/s{idx}.ass"
    lines = captions(vid) or []
    # Story-beat mode disables the legacy per-clip zoom heuristic. A move must have a
    # source-time cue selected from the actual word-timed captions; otherwise hold static.
    try:
        importance_value = int(importance or 5)
    except (TypeError, ValueError):
        importance_value = 5
    story_motion_active = bool(CFG.get("story_beat_motion_enabled", False)) and isinstance(story_motion, dict)
    story_motion_plan = story_motion if isinstance(story_motion, dict) else {}
    allow_zoom = (False if story_motion_active else should_smooth_punch_in(kind, importance_value, idx=idx))
    has_subs = False
    existing_subs = {"likely_existing_subtitles": False, "presence_pct": 0.0, "note": "visual detector unavailable"}
    if CFG.get("avoid_duplicate_source_captions", True) and editorial_vision is not None:
        try:
            existing_subs = editorial_vision.detect_existing_subtitles(
                src, s, min(safe_end, s + dur), samples=int(CFG.get("subtitle_detection_samples", 5)), kind=kind)
            if existing_subs.get("likely_existing_subtitles"):
                log(f"{vid} {s0:.1f}-{e0:.1f}s: embedded subtitle-like text detected in "
                    f"{existing_subs.get('presence_pct', 0)}% of samples; suppressing duplicate burned captions")
        except Exception as e:
            log("embedded-subtitle detection failed; keeping normal caption behavior:", str(e)[:180])
    embedded_subs = bool(existing_subs.get("likely_existing_subtitles"))
    if embedded_subs:
        log(f"{vid} {s0:.1f}-{e0:.1f}s: keeping generated captions but moving them to the upper safe zone to avoid duplicate burned-in text")
    story_motion_events = []
    if story_motion_active:
        raw_motion_events = story_motion_plan.get("events", [])
        for event in raw_motion_events if isinstance(raw_motion_events, list) else []:
            if not isinstance(event, dict):
                continue
            try:
                local_time = float(event.get("source_time_seconds")) - float(s)
                if not (0.0 <= local_time <= float(dur) - 0.35):
                    continue
                normalized_event = dict(event)
                normalized_event["local_seconds"] = round(local_time, 3)
                story_motion_events.append(normalized_event)
            except (TypeError, ValueError):
                continue
        story_motion_events.sort(key=lambda event: float(event.get("local_seconds", 0.0)))
        story_motion_events = story_motion_events[:2]
        if embedded_subs and story_motion_events:
            log(f"story-beat motion suppressed for {vid} {s0:.1f}-{e0:.1f}s: source already contains text; preserve readability")
            story_motion_events = []
        allow_zoom = bool(story_motion_events)
        if not allow_zoom:
            log(f"story-motion hold for {vid} {s0:.1f}-{e0:.1f}s: {story_motion_plan.get('reason', 'no approved timed story cue')}")
    has_subs = bool(CFG["burn_captions"] and make_ass(
        lines, s0, safe_end, s, kind, ROOT / ass, alternate_position=embedded_subs))

    focus_x = focus_y = 0.5
    short_focus_track = None
    matte = False
    sw, sh = source_dimensions(src)
    source_ar = (sw / sh) if sw and sh else (W / H)
    target_ar = W / H
    # Portrait footage in a landscape story gets a clean matte rather than a blurred duplicate.
    if kind != "short" and source_ar < target_ar * 0.72:
        matte = True
    # Shorts get a smoothed, time-varying face-follow crop when repeated samples are reliable.
    # This is deliberately off for long-form, preserving its existing framing behavior.
    if (kind == "short" and not matte and CFG.get("short_smart_reframe_enabled", True)
            and dur >= float(CFG.get("short_reframe_min_clip_seconds", 4.5))
            and abs(source_ar - target_ar) > 0.08
            and editorial_vision is not None and hasattr(editorial_vision, "face_crop_track_for_interval")):
        try:
            track_result = editorial_vision.face_crop_track_for_interval(
                src, s, safe_end, W, H,
                samples=int(CFG.get("short_reframe_samples", 9)),
                min_detection_ratio=float(CFG.get("short_reframe_min_detection_ratio", 0.55)),
            )
            candidate_track = track_result.get("keyframes") or []
            if track_result.get("detected") and short_reframe is not None and len(candidate_track) >= 3:
                if CFG.get("phase3_motion_continuity_enabled", False) and hasattr(short_reframe, "stabilize_keyframes"):
                    candidate_track = short_reframe.stabilize_keyframes(
                        candidate_track, dur,
                        max_velocity_per_second=float(CFG.get("phase3_motion_max_velocity_fraction_per_second", 0.18)),
                        smoothing_strength=float(CFG.get("phase3_motion_smoothing_strength", 0.35)))
                moving_x = short_reframe.use_dynamic_track(
                    candidate_track, "x", float(CFG.get("short_reframe_min_motion_fraction", 0.025)))
                moving_y = short_reframe.use_dynamic_track(
                    candidate_track, "y", float(CFG.get("short_reframe_min_motion_fraction", 0.025)))
                if moving_x or moving_y:
                    short_focus_track = candidate_track
                    focus_x = sum(float(k.get("x", 0.5)) for k in candidate_track) / len(candidate_track)
                    focus_y = sum(float(k.get("y", 0.5)) for k in candidate_track) / len(candidate_track)
                    log(f"smart Shorts reframe for {vid}: {len(candidate_track)} face samples, "
                        f"detection={track_result.get('detection_ratio', 0):.0%}, "
                        f"x-span={max(float(k.get('x', .5)) for k in candidate_track)-min(float(k.get('x', .5)) for k in candidate_track):.3f}, "
                        f"y-span={max(float(k.get('y', .5)) for k in candidate_track)-min(float(k.get('y', .5)) for k in candidate_track):.3f}")
                else:
                    log(f"stable face framing for {vid}; using single static focus")
                    focus_x = sum(float(k.get("x", 0.5)) for k in candidate_track) / len(candidate_track)
                    focus_y = sum(float(k.get("y", 0.5)) for k in candidate_track) / len(candidate_track)
            else:
                log(f"smart Shorts reframe fallback for {vid}: {track_result.get('note', 'tracking unavailable')}")
        except Exception as e:
            log("smart Shorts reframe unavailable; using safe static crop:", str(e)[:180])
    # Low-confidence Shorts and all normal long-form clips retain the existing static face-aware crop.
    if (not matte and short_focus_track is None and editorial_vision is not None
            and CFG.get("face_aware_punch_ins", True)):
        try:
            face = editorial_vision.face_center_at(src, (s0 + safe_end) / 2.0)
            if face.get("detected"):
                cx, cy = float(face.get("center_x", 0.5)), float(face.get("center_y", 0.5))
                visible_x = min(1.0, target_ar / max(0.01, source_ar))
                visible_y = min(1.0, source_ar / max(0.01, target_ar))
                if short_reframe is not None:
                    focus_x = short_reframe.crop_fraction(cx, visible_x, 0.5)
                    focus_y = short_reframe.crop_fraction(cy, visible_y, 0.42 if kind == "short" else 0.5)
                else:
                    focus_x = min(1.0, max(0.0, (cx - visible_x / 2.0) / max(1e-6, 1.0 - visible_x))) if visible_x < 0.999 else 0.5
                    focus_y = min(1.0, max(0.0, (cy - visible_y / 2.0) / max(1e-6, 1.0 - visible_y))) if visible_y < 0.999 else 0.5
                log(f"face-aware crop for {vid}: x={focus_x:.3f}, y={focus_y:.3f}")
        except Exception as e:
            log("face-aware crop unavailable; using safe centered crop:", str(e)[:180])

    if matte:
        matte_color = str(CFG.get("matte_background_color", "0x111318"))
        fg = (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos,"
              f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color={matte_color},setsar=1,fps=30[fg];")
    else:
        if short_focus_track is not None and short_reframe is not None and kind == "short":
            interpolation = (str(CFG.get("phase3_motion_interpolation", "smoothstep"))
                             if CFG.get("phase3_motion_continuity_enabled", False) else "linear")
            motion_x = short_reframe.motion_expression(short_focus_track, "x", dur, interpolation=interpolation)
            motion_y = short_reframe.motion_expression(short_focus_track, "y", dur, interpolation=interpolation)
            crop_x_expr = f"(iw-ow)*({motion_x})"
            crop_y_expr = f"(ih-oh)*({motion_y})"
        else:
            crop_x_expr = f"(iw-ow)*{focus_x:.4f}"
            crop_y_expr = f"(ih-oh)*{focus_y:.4f}"
        base_video = (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase:force_divisible_by=2:flags=lanczos,"
                      f"crop={W}:{H}:x='{crop_x_expr}':y='{crop_y_expr}',setsar=1,fps=30")
        if story_motion_active:
            zoom_expr = story_motion_planner.zoom_expression(story_motion_events, fps=30) if (allow_zoom and story_motion_planner is not None) else ""
            if zoom_expr:
                fg = (base_video + "[base];[base]"
                      + f"zoompan=z='{zoom_expr}':x='max(0,min(iw-iw/zoom,iw*{focus_x:.4f}-iw/zoom/2))':"
                      + f"y='max(0,min(ih-ih/zoom,ih*{focus_y:.4f}-ih/zoom/2))':d=1:s={W}x{H}:fps=30,setsar=1[fg];")
                for motion_event in story_motion_events:
                    log(f"story-beat {motion_event.get('action')} for {vid} at source {motion_event.get('source_time_seconds')}s "
                        f"({motion_event.get('target_scale', 1.0):.2f}x): {motion_event.get('reason', 'timed story cue')}")
            else:
                fg = base_video + "[fg];"
        elif allow_zoom:
            zoom_scale = min(1.15, max(1.03, float(CFG.get("smooth_zoom_scale", 1.08))))
            zoom_secs = min(0.9, max(0.25, float(CFG.get("smooth_zoom_seconds", 0.55))))
            # Legacy path only: new story-beat mode uses sparse timestamped moves instead.
            zoom_expr = f"1+{zoom_scale - 1:.4f}*(0.5-0.5*cos(PI*min(1,on/(30*{zoom_secs:.3f}))))"
            fg = (base_video + "[base];[base]"
                  + f"zoompan=z='{zoom_expr}':x='max(0,min(iw-iw/zoom,iw*{focus_x:.4f}-iw/zoom/2))':"
                  + f"y='max(0,min(ih-ih/zoom,ih*{focus_y:.4f}-ih/zoom/2))':d=1:s={W}x{H}:fps=30,setsar=1[fg];")
            log(f"legacy smooth punch-in enabled for {vid} ({zoom_scale:.2f}x over {zoom_secs:.2f}s)")
        else:
            fg = base_video + "[fg];"

    if kind == "short" and (CFG.get("ENABLE_SHORTS_TRIPLE_STACK", False) or CFG.get("ENABLE_FACE_TRACKING", False)):
        from shorts_layout import select as _select_layout, filtergraph as _layout_graph
        _hints = CFG.get("shorts_layout_hints", {}).get(str(vid), {})
        _panels = _hints.get("panels", [])
        if not CFG.get("ENABLE_SHORTS_TRIPLE_STACK", False):
            _panels = [p for p in _panels if p.get("panel_id") == _hints.get("active_speaker") and p.get("active_speaker_verified") is True]
        _layout = _select_layout(_panels, (sw, sh), enabled=True,
            active_speaker=_hints.get("active_speaker"),
            caption_burnin=False if _hints.get("captions_verified_absent") is True else True if embedded_subs else None)
        _graph = _layout_graph(_layout, W, H)
        if _graph:
            fg = _graph.replace("[fgout]", "[fg]") + ";"
    if (CFG.get("natural_editing_enabled", False) and CFG.get("smooth_rendering_enabled", False)) or CFG.get("ENABLE_AUDIO_MASTERING", False):
        fade_edge = max(0.04, min(0.06, float(CFG.get("clip_edge_fade_seconds", 0.05))))
        # Do not normalize every tiny segment: keep laughs/reactions/dynamics, then master the full mix.
        audio = (f"[0:a:0]aresample=44100,aformat=channel_layouts=stereo,"
                 f"afade=t=in:st=0:d={fade_edge:.3f},"
                 f"afade=t=out:st={max(0, dur-fade_edge):.3f}:d={fade_edge:.3f}[a]")
    else:
        fade_out = min(0.08, max(0.03, dur * 0.01))
        # Legacy per-clip loudness and fades are unchanged when v9 rendering is switched off.
        audio = (f"[0:a:0]loudnorm=I=-16:TP=-1.5:LRA=11,aresample=44100,aformat=channel_layouts=stereo,"
                 f"afade=t=in:st=0:d=0.06,afade=t=out:st={max(0, dur - fade_out):.2f}:d={fade_out:.2f}[a]")
    sticker = reaction_asset(reaction)
    textfile = None
    if str(overlay_text or "").strip():
        textfile = RUN / "overlays" / f"{idx}_overlay.txt"
        textfile.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(textfile, str(overlay_text).strip()[:80])
    for with_subs in ([True, False] if has_subs else [False]):
        # Build a valid labelled filtergraph from the prepared [fg] stream. This keeps
        # the subtitle fallback isolated: if ASS rendering fails, only that layer is removed.
        graph_video = fg
        current = "[fg]"
        if kind == "short" and with_subs and CFG.get("source_caption_panel_enabled", False):
            graph_video += f"{current}drawbox=x=0:y=ih*0.64:w=iw:h=ih*0.36:color=black:t=fill[captionpanel];"
            current = "[captionpanel]"
        if textfile:
            show_for = min(max(0.7, float(overlay_seconds)), max(0.8, dur - 0.08))
            default_start = 0.12
            try:
                show_from = max(0.0, float(overlay_start_seconds)) if overlay_start_seconds is not None else default_start
            except (TypeError, ValueError):
                show_from = default_start
            show_to = min(dur - 0.02, show_from + show_for)
            if overlay_style == "coming_up":
                fontsize = 70 if kind == "short" else 58
                yexpr = "(h-text_h)/2"
                graph_video += (f"{current}drawtext={fontarg()}textfile='{ff_filter_path(textfile)}':fontcolor=white:fontsize={fontsize}:"
                                f"borderw=4:bordercolor=black@0.95:shadowcolor=black@0.55:shadowx=3:shadowy=3:"
                                f"x=(w-text_w)/2:y={yexpr}:enable='between(t\\,{show_from:.2f}\\,{show_to:.2f})'[vtext];")
            elif overlay_style == "teaser_end":
                # Compact premium end-slate label, revealed only at the end of the final highlight.
                fontsize = 38 if kind == "short" else 30
                yexpr = "h*0.70" if kind == "short" else "h*0.78"
                graph_video += (f"{current}drawtext={fontarg()}textfile='{ff_filter_path(textfile)}':fontcolor=white:fontsize={fontsize}:"
                                f"borderw=1:bordercolor=black@0.35:box=1:boxcolor=0x101217@0.78:boxborderw=18:"
                                f"x=(w-text_w)/2:y={yexpr}:enable='between(t\\,{show_from:.2f}\\,{show_to:.2f})'[vtext];")
            else:
                fontsize = 47 if kind == "short" else 35
                yexpr = "h*0.14" if kind == "short" else "h*0.11"
                graph_video += (f"{current}drawtext={fontarg()}textfile='{ff_filter_path(textfile)}':fontcolor=white:fontsize={fontsize}:"
                                f"borderw=2:bordercolor=black:box=1:boxcolor=black@0.48:boxborderw=14:"
                                f"x=(w-text_w)/2:y={yexpr}:enable='between(t\\,{show_from:.2f}\\,{show_to:.2f})'[vtext];")
            current = "[vtext]"
        if subscribe_overlay and kind == "long":
            try:
                sub_seconds = max(1.0, min(8.0, float(CFG.get("subscribe_overlay_seconds", 4.0))))
            except (TypeError, ValueError):
                sub_seconds = 4.0
            sub_start = max(0.0, dur - sub_seconds)
            sub_end = max(sub_start + 0.2, dur - 0.02)
            sub_path = RUN / "overlays" / f"{idx}_subscribe.txt"
            sub_path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(sub_path, str(CFG.get("subscribe_overlay_text", "SUBSCRIBE FOR MORE"))[:40])
            sub_fs = 27
            # Animate the subscribe pill: slide in from the right, with a gentle text pulse.
            slide = rf"1-min(1\,max(0\,(t-{sub_start:.3f})/0.35))"
            active = f"between(t\\,{sub_start:.3f}\\,{sub_end:.3f})"
            graph_video += (f"{current}drawbox=x='iw*(0.68+0.35*{slide})':y=ih*0.12:w=iw*0.28:h=ih*0.055:color=0x101217@0.82:t=fill:"
                            f"enable='{active}'[subbg];"
                            f"[subbg]drawbox=x='iw*(0.68+0.35*{slide})':y=ih*0.12:w=4:h=ih*0.055:color=0xFFC857:t=fill:"
                            f"enable='{active}'[subaccent];"
                            f"[subaccent]drawtext={fontarg()}textfile='{ff_filter_path(sub_path)}':fontcolor=white:fontsize={sub_fs}:"
                            f"borderw=1:bordercolor=black:x='main_w*(0.695+0.35*{slide})':y=main_h*0.133:"
                            f"alpha='0.82+0.18*sin(2*PI*(t-{sub_start:.3f})/1.4)':fix_bounds=1:"
                            f"enable='{active}'[vsubscribe];")
            current = "[vsubscribe]"
        actual_effect = effect or ("loading" if reaction == "loading" else None)
        if actual_effect == "loading":
            # An original, restrained buffering gag: a compact progress badge, not a random meme cutaway.
            fs = 30 if kind == "short" else 24
            graph_video += (f"{current}drawbox=x=iw*0.055:y=ih*0.145:w=iw*0.34:h=ih*0.065:color=0x101217@0.82:t=fill:"
                            f"enable='between(t\\,0.30\\,1.90)'[loadbg];"
                            f"[loadbg]drawtext={fontarg()}text='BUFFERING...':fontcolor=white:fontsize={fs}:"
                            f"x=w*0.075:y=h*0.158:borderw=1:bordercolor=black:enable='between(t\\,0.30\\,1.90)'[loadtxt];"
                            f"[loadtxt]drawbox=x=iw*0.075:y=ih*0.196:w=iw*0.29*(t-0.30)/1.60:h=4:color=0xFFC857:t=fill:"
                            f"enable='between(t\\,0.30\\,1.90)'[vloading];")
            current = "[vloading]"
        if with_subs:
            graph_video += f"{current}subtitles='{ff_filter_path(ROOT / ass)}'[v0]"
        else:
            graph_video += f"{current}null[v0]"
        smooth_clip_seek = bool(CFG.get("natural_editing_enabled", False) and CFG.get("smooth_rendering_enabled", False))
        cmd = [exe("ffmpeg"), "-y"]
        # Seek the source input, not the filtered output. Output-side -ss after filter_complex
        # can discard the filtered audio timeline and yield a silent AAC stream while video survives.
        # FFmpeg's default accurate input seeking decodes from the preceding keyframe and trims to s.
        # -ss applies only to the immediately following source input, so later sticker/SFX inputs are unaffected.
        seek_precision = f"{s:.3f}" if smooth_clip_seek else f"{s:.2f}"
        cmd += ["-ss", seek_precision, "-i", str(src)]
        graph = graph_video + ";" + audio
        vmap = "[v0]"
        audio_map = "[a]"
        next_input = 1
        if sticker:
            cmd += ["-loop", "1", "-framerate", "30", "-i", str(sticker)]
            sticker_input = next_input
            next_input += 1
            sticker_size = 205 if kind == "short" else 170
            graph += (f";[{sticker_input}:v]scale={sticker_size}:-1,scale=w='iw*(0.96+0.04*sin(5*t))':h=-1:eval=frame,"
                      f"format=rgba,colorchannelmixer=aa=0.94,fade=t=in:st=0:d=0.12:alpha=1,"
                      f"fade=t=out:st=1.45:d=0.22:alpha=1[reaction];"
                      f"[v0][reaction]overlay=x=W-w-42:y=H*0.16:enable='between(t\\,0.35\\,{min(2.6, max(0.8, dur-0.1)):.2f})':eof_action=pass[vout]")
            vmap = "[vout]"
        if actual_effect == "loading" and CFG.get("loading_sfx_enabled", True) and editorial_formats is not None:
            try:
                sfx = editorial_formats.create_loading_sfx(ROOT / "assets" / "sfx")
            except Exception as exc:
                sfx = None
                log("loading sound effect unavailable; continuing with visual-only effect:", str(exc)[:160])
            if sfx and Path(sfx).exists():
                cmd += ["-i", str(sfx)]
                vol = max(0.0, min(0.20, float(CFG.get("loading_sfx_volume", 0.08))))
                graph += (f";[{next_input}:a]volume={vol:.3f},pan=stereo|c0=c0|c1=c0,adelay=250|250[loadingsfx];"
                          f"[a][loadingsfx]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[aout]")
                audio_map = "[aout]"
        cmd += ["-t", f"{dur:.2f}", "-filter_complex", graph, "-map", vmap, "-map", audio_map, *enc(), str(out)]
        r = run(cmd, full=True)
        if r.returncode == 0:
            return dur
    log("clip failed, skipping:", vid, r.stderr[-300:])
    return 0.0


def _card_bg_impl(kind):
    """The gradient background is rendered once and reused (much faster than computing it per card)."""
    W, H = LAYOUT[kind][:2]
    bg = ROOT / "work" / f"bg_{kind}.png"
    if not bg.exists():
        run([exe("ffmpeg"), "-y", "-f", "lavfi", "-i", f"color=c=0x0a0a0c:s={W}x{H}", "-vf",
             "geq=r='15+10*sin(X/100)':g='15+10*cos(Y/100)':b='20+15*sin((X+Y)/150)',vignette=PI/4",
             "-frames:v", "1", str(bg)])
    return str(bg)


def card_bg(kind):
    with _ASSET_LOCK:
        return _card_bg_impl(kind)


EDGE = {"failed_at": 0.0}


def edge_allowed():
    last = max(EDGE["failed_at"], state().get("tts_edge_failed_at", 0))
    return time.time() - last > CFG["tts_edge_retry_hours"] * 3600


def get_voice(name=None):
    """Fetch a Piper voice into ./voices: the official downloader first, direct Hugging Face download as backup."""
    name = name or CFG["piper_voice"]
    vdir = ROOT / "voices"
    vdir.mkdir(exist_ok=True)
    if (vdir / f"{name}.onnx").exists():
        return
    try:
        import piper  # noqa: F401  (the pip package from OHF-Voice/piper1-gpl)
        r = subprocess.run([sys.executable, "-m", "piper.download_voices", name, "--data-dir", str(vdir)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT)
        if r.returncode == 0 and (vdir / f"{name}.onnx").exists():
            return
        log("piper.download_voices failed, trying a direct download:", r.stderr.strip()[-160:])
    except ImportError:
        pass
    m = re.fullmatch(r"([a-z]{2})_([A-Z]{2})-([\w]+)-(\w+)", name)
    if not m:
        raise RuntimeError(f"bad Piper voice name: {name}")
    base = (f"https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/"
            f"{m.group(1)}/{m.group(1)}_{m.group(2)}/{m.group(3)}/{m.group(4)}/{name}")
    for ext in (".onnx", ".onnx.json"):
        dest = vdir / f"{name}{ext}"
        if not dest.exists():
            log(f"downloading voice file {dest.name} ...")
            req = urllib.request.Request(base + ext, headers={"User-Agent": "Mozilla/5.0"})
            tmp = dest.with_suffix(dest.suffix + ".part")
            with urllib.request.urlopen(req, timeout=120) as resp, open(tmp, "wb") as fh:
                shutil.copyfileobj(resp, fh)
            tmp.replace(dest)


def tts_azure(text, wav, voice=None):
    """Official Azure AI Speech (has a free tier). Voices like en-ZA-LukeNeural are native South African."""
    key = CFG.get("azure_speech_key", "").strip()
    region = CFG.get("azure_speech_region", "eastus").strip()
    if not key:
        return False
    try:
        import azure.cognitiveservices.speech as speechsdk
    except ImportError:
        raise RuntimeError("azure-cognitiveservices-speech is not installed (pip install azure-cognitiveservices-speech)")
    speech_config = speechsdk.SpeechConfig(subscription=key, region=region)
    speech_config.speech_synthesis_voice_name = voice or CFG.get("voice", "en-ZA-LukeNeural")
    try:
        speech_config.set_speech_synthesis_output_format(speechsdk.SpeechSynthesisOutputFormat.Riff24Khz16BitMonoPcm)
    except Exception:
        pass
    audio_config = speechsdk.audio.AudioOutputConfig(filename=str(wav))
    synthesizer = speechsdk.SpeechSynthesizer(speech_config=speech_config, audio_config=audio_config)
    result = synthesizer.speak_text_async(text).get()
    if result.reason != speechsdk.ResultReason.SynthesizingAudioCompleted:
        detail = ""
        try:
            detail = result.cancellation_details.error_details or ""
        except Exception:
            pass
        raise RuntimeError(f"Azure TTS {result.reason} {detail}")
    del synthesizer, audio_config  # releases the output file on Windows
    return wav.exists() and wav.stat().st_size > 1000


def tts_kokoro(text, wav):
    """Generates local ultra-fast neural TTS using Kokoro-82M for Shorts."""
    try:
        from kokoro import KPipeline
        import soundfile as sf
        import numpy as np
        pipeline = KPipeline(lang_code='a')
        generator = pipeline(text, voice='af_heart', speed=1.0)
        audio_chunks = [audio for _, _, audio in generator]
        if audio_chunks:
            full_audio = np.concatenate(audio_chunks)
            wav_path = wav.with_suffix('.wav')
            sf.write(str(wav_path), full_audio, 24000)
            return wav_path.exists() and wav_path.stat().st_size > 1000
    except Exception as e:
        log("Kokoro local TTS fallback triggered:", str(e)[:120])
    return False

def tts_piper(text, wav):
    """Offline neural voice. Needs `pip install piper-tts` (current project: OHF-Voice/piper1-gpl)."""
    vdir = ROOT / "voices"
    voice = CFG["piper_voice"]
    try:
        import piper  # noqa: F401
    except ImportError:
        legacy = next((p for p in (ROOT / "piper.exe", ROOT / "piper" / "piper.exe") if p.exists()), None)
        if not legacy:
            return False  # not installed: caller falls through to the next engine
        if not (vdir / f"{voice}.onnx").exists():
            get_voice()
        r = subprocess.run([str(legacy), "--model", str(vdir / f"{voice}.onnx"), "--output_file", str(wav)],
                           input=text, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT)
    else:
        if not (vdir / f"{voice}.onnx").exists():
            get_voice()
        r = subprocess.run([sys.executable, "-m", "piper", "-m", voice, "--data-dir", str(vdir), "-f", str(wav),
                            "--", text], capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT)
    if r.returncode:
        log("piper failed:", r.stderr.strip()[-200:])
        return False
    return wav.exists() and wav.stat().st_size > 1000


def tts_sapi(text, wav):
    """Windows' built-in voices: no install, works offline, but sounds robotic (last resort)."""
    if os.name != "nt":
        return False
    txt = wav.with_suffix(".txt")
    txt.write_text(text, "utf-8")
    ps = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
          "try { $s.SelectVoice('Microsoft David Desktop') } catch {}; "
          f"$s.SetOutputToWaveFile('{wav}'); $s.Speak([IO.File]::ReadAllText('{txt}')); $s.Dispose()")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, errors="replace")
    txt.unlink(missing_ok=True)
    return r.returncode == 0 and wav.exists() and wav.stat().st_size > 1000


TTS_COOLDOWN_H = {"edge": 12, "azure": 1, "kokoro": 24, "piper": 6, "sapi": 1}
LAST_TTS_SELECTION = {"engine": None, "profile": None}


def tts_hours(eng):
    return CFG["tts_edge_retry_hours"] if eng == "edge" else TTS_COOLDOWN_H.get(eng, 1)


def tts_allowed(eng):
    st = state()
    last = st.get("tts_failed", {}).get(eng, 0)
    if eng == "edge":
        last = max(last, st.get("tts_edge_failed_at", 0), EDGE["failed_at"])
    return time.time() - last > tts_hours(eng) * 3600


def tts_mark_failed(eng, why=""):
    st = state()
    st.setdefault("tts_failed", {})[eng] = time.time()
    save_state(st)
    if eng == "edge":
        EDGE["failed_at"] = time.time()
    log(f"{eng} voice unavailable ({why.strip()[:100]}); skipping it for the next {tts_hours(eng)}h")


# BEGIN CHANNEL DIRECTOR V2 PREVOICE CHATTERBOX HELPER V2
def _channel_director_v2_prevoice_gate_if_enabled(text):
    """Fail-closed source/legal/story gate; inert unless explicitly enabled."""
    import os as _cdv2_os
    if _cdv2_os.environ.get("CHANNEL_DIRECTOR_V2_PREVOICE_GATE", "0").strip() != "1":
        return
    import hashlib as _cdv2_hashlib
    import importlib.util as _cdv2_importlib_util
    import json as _cdv2_json
    import sys as _cdv2_sys
    from pathlib import Path as _cdv2_Path
    _cdv2_request_text = _cdv2_os.environ.get("CHANNEL_DIRECTOR_V2_PREVOICE_REQUEST", "").strip()
    if not _cdv2_request_text:
        raise RuntimeError("Channel Director v2 pre-voice gate is enabled but CHANNEL_DIRECTOR_V2_PREVOICE_REQUEST is missing.")
    _cdv2_request = _cdv2_Path(_cdv2_request_text).expanduser().resolve()
    if not _cdv2_request.is_file():
        raise RuntimeError("Channel Director v2 pre-voice request file does not exist: " + str(_cdv2_request))
    _cdv2_root = _cdv2_Path(__file__).resolve().parent
    _cdv2_sidecar_parent = _cdv2_root / "work" / "experiments" / "plan_v3_editing_director"
    _cdv2_adapter = _cdv2_sidecar_parent / "channel_director_v2_prevoice_phase5" / "prevoice_gate.py"
    if not _cdv2_adapter.is_file():
        raise RuntimeError("Channel Director v2 pre-voice adapter is missing: " + str(_cdv2_adapter))
    _cdv2_request_bytes = _cdv2_request.read_bytes()
    _cdv2_request_sha = _cdv2_hashlib.sha256(_cdv2_request_bytes).hexdigest()
    try:
        _cdv2_request_data = _cdv2_json.loads(_cdv2_request_bytes.decode("utf-8-sig"))
    except Exception as _cdv2_exc:
        raise RuntimeError("Channel Director v2 pre-voice request JSON is invalid: " + str(_cdv2_exc)[:500])
    _cdv2_script_text = _cdv2_request_data.get("script_text", "") if isinstance(_cdv2_request_data, dict) else ""
    _cdv2_normalize_text = lambda _value: " ".join(str(_value or "").casefold().split())
    _cdv2_speech_norm = _cdv2_normalize_text(text)
    _cdv2_script_norm = _cdv2_normalize_text(_cdv2_script_text)
    if not _cdv2_speech_norm or not _cdv2_script_norm or _cdv2_speech_norm not in _cdv2_script_norm:
        raise RuntimeError("Channel Director v2 pre-voice gate BLOCKED voice synthesis: current narration chunk is not a normalized substring of the approved script_text.")
    _cdv2_adapter_sha = _cdv2_hashlib.sha256(_cdv2_adapter.read_bytes()).hexdigest()
    _cdv2_key = (str(_cdv2_request), _cdv2_request_sha, _cdv2_adapter_sha)
    if globals().get("_CHANNEL_DIRECTOR_V2_PREVOICE_GATE_CACHE_KEY") == _cdv2_key:
        return
    _cdv2_parent_text = str(_cdv2_sidecar_parent)
    if _cdv2_parent_text not in _cdv2_sys.path:
        _cdv2_sys.path.insert(0, _cdv2_parent_text)
    _cdv2_spec = _cdv2_importlib_util.spec_from_file_location("_channel_director_v2_prevoice_gate_adapter", str(_cdv2_adapter))
    if _cdv2_spec is None or _cdv2_spec.loader is None:
        raise RuntimeError("Unable to load Channel Director v2 pre-voice adapter.")
    _cdv2_module = _cdv2_importlib_util.module_from_spec(_cdv2_spec)
    _cdv2_sys.modules[_cdv2_spec.name] = _cdv2_module
    _cdv2_spec.loader.exec_module(_cdv2_module)
    _cdv2_report = _cdv2_module.validate_request_data(_cdv2_request_data, project_root=_cdv2_root)
    if _cdv2_report.get("ok") is not True:
        _cdv2_summary = _cdv2_json.dumps(_cdv2_report, ensure_ascii=False, separators=(",", ":"))[:1400]
        raise RuntimeError("Channel Director v2 pre-voice gate BLOCKED voice synthesis: " + _cdv2_summary)
    globals()["_CHANNEL_DIRECTOR_V2_PREVOICE_GATE_CACHE_KEY"] = _cdv2_key


def _channel_director_v2_chatterbox_documentary_enabled(profile):
    """Opt-in Chatterbox for the bot's existing long-form profile only; default off."""
    import os as _cdv2_os
    if _cdv2_os.environ.get("CHANNEL_DIRECTOR_CHATTERBOX_LONGFORM_DOCUMENTARY", "0").strip() != "1":
        return False
    _cdv2_profile = str(profile or "long").strip().lower().replace("-", "_")
    return _cdv2_profile in {"long", "documentary", "narrated_documentary", "feature_documentary"}


def _channel_director_v2_chatterbox_synthesize(text, output_path):
    """Call the isolated Chatterbox worker; do not import torch in the bot process."""
    import importlib.util as _cdv2_importlib_util
    import sys as _cdv2_sys
    from pathlib import Path as _cdv2_Path
    _cdv2_root = _cdv2_Path(__file__).resolve().parent
    _cdv2_adapter = (_cdv2_root / "work" / "experiments" / "plan_v3_editing_director" /
                     "channel_director_v2_prevoice_phase5" / "bot_adapter.py")
    if not _cdv2_adapter.is_file():
        raise RuntimeError("Channel Director v2 Chatterbox adapter is missing: " + str(_cdv2_adapter))
    _cdv2_module = globals().get("_CHANNEL_DIRECTOR_V2_CHATTERBOX_ADAPTER_MODULE")
    if _cdv2_module is None:
        _cdv2_spec = _cdv2_importlib_util.spec_from_file_location("_channel_director_v2_chatterbox_adapter", str(_cdv2_adapter))
        if _cdv2_spec is None or _cdv2_spec.loader is None:
            raise RuntimeError("Unable to load Channel Director v2 Chatterbox adapter.")
        _cdv2_module = _cdv2_importlib_util.module_from_spec(_cdv2_spec)
        _cdv2_sys.modules[_cdv2_spec.name] = _cdv2_module
        _cdv2_spec.loader.exec_module(_cdv2_module)
        globals()["_CHANNEL_DIRECTOR_V2_CHATTERBOX_ADAPTER_MODULE"] = _cdv2_module
    return _cdv2_module.synthesize_to_path(str(text), str(output_path))
# END CHANNEL DIRECTOR V2 PREVOICE CHATTERBOX HELPER V2
def _tts_engines_for_profile(profile="long"):
    """Return a profile-aware TTS order: Edge first; Kokoro second for Shorts only.

    The remaining engines retain the configured order. Edge is intentionally forced to
    the front so the configured South African Edge voice is preferred in long-form and
    Shorts. Kokoro is excluded from long-form completely.
    """
    if CFG.get("ENABLE_CHANNEL_BRANDING", False):
        from plan_v3_extensions import brand_voice
        _brand_voice = brand_voice(CFG, profile)
        if _brand_voice is not None:
            return list(_brand_voice["tts_order"])
    # BEGIN CHANNEL DIRECTOR V2 CHATTERBOX DISPATCH V2
    if _channel_director_v2_chatterbox_documentary_enabled(profile):
        return ["chatterbox"]
    # END CHANNEL DIRECTOR V2 CHATTERBOX DISPATCH V2
    raw_order = CFG.get("tts_order", DEFAULTS.get("tts_order", ["edge", "kokoro", "azure", "piper", "sapi"]))
    if not isinstance(raw_order, (list, tuple)):
        raw_order = DEFAULTS.get("tts_order", ["edge", "kokoro", "azure", "piper", "sapi"])
    supported = {"edge", "kokoro", "azure", "piper", "sapi"}
    configured = []
    for item in raw_order:
        engine = str(item).strip().lower()
        if engine in supported and engine not in configured:
            configured.append(engine)

    # Enforce the requested profile policy regardless of a legacy/custom tts_order:
    # Edge leads both; Kokoro is the immediate second choice for Shorts and never for long-form.
    order = ["edge"]
    if str(profile or "long").strip().lower() == "short":
        order.append("kokoro")
    order.extend(engine for engine in configured if engine not in {"edge", "kokoro"})
    return order


def _speak_impl(text, base, voice=None, profile="long"):
    """Narrate using profile-specific TTS order, remembering failures to avoid repeated retries."""
    # BEGIN CHANNEL DIRECTOR V2 PREVOICE GATE CALL V2
    _channel_director_v2_prevoice_gate_if_enabled(text)
    # END CHANNEL DIRECTOR V2 PREVOICE GATE CALL V2
    text = _quality_tts_input(text)  # audio only, never caption spelling
    for eng in _tts_engines_for_profile(profile):
        if eng == "azure" and not CFG.get("azure_speech_key", "").strip():
            continue
        if not tts_allowed(eng):
            continue
        path = Path(str(base) + (".mp3" if eng == "edge" else ".wav"))
        ok, why = False, "produced no audio"
        try:
            # BEGIN CHANNEL DIRECTOR V2 CHATTERBOX ENGINE BRANCH V2
            if eng == "chatterbox":
                ok = _channel_director_v2_chatterbox_synthesize(text, path)
            elif eng == "edge":
            # END CHANNEL DIRECTOR V2 CHATTERBOX ENGINE BRANCH V2
                asyncio.run(synthesize_voiceover(text, path, voice=voice or CFG["voice"]))
                ok = path.exists() and path.stat().st_size > 1000
            elif eng == "azure":
                ok = tts_azure(text, path, voice)
            elif eng == "kokoro":
                ok = tts_kokoro(text, path)
            elif eng == "piper":
                ok = tts_piper(text, path)
            elif eng == "sapi":
                ok = tts_sapi(text, path)
            else:
                continue
        except Exception as e:
            why = str(e)
        if ok:
            LAST_TTS_SELECTION["engine"] = eng
            LAST_TTS_SELECTION["profile"] = "short" if str(profile or "long").strip().lower() == "short" else "long"
            log(f"narration engine selected: {eng} (profile={LAST_TTS_SELECTION['profile']})")
            return path
        tts_mark_failed(eng, why)
        path.unlink(missing_ok=True)
    return None


def speak(text, base, voice=None, profile="long"):
    # Several formats can need narration at once. Serialize TTS because engines and state
    # failure cooldowns are shared, while FFmpeg rendering of those outputs still runs parallel.
    _tts_in = globals().get('_quality_tts_input', lambda t: t)(text)
    if CFG.get("ENABLE_APPROVED_CHANNEL_CHATTERBOX", False):
        try:
            from channel_chatterbox import synthesize
            result = synthesize(ROOT, _tts_in, base, CFG.get("editorial_channel"))
            LAST_TTS_SELECTION["engine"] = "chatterbox"
            LAST_TTS_SELECTION["profile"] = "short" if str(profile or "long").strip().lower() == "short" else "long"
            log("narration engine selected: chatterbox (approved channel profile)")
            return result
        except Exception as e:
            log(f"approved channel Chatterbox unavailable; preserving legacy TTS fallback: {str(e)[:240]}")
    if CFG.get("ENABLE_CHANNEL_BRANDING", False):
        from plan_v3_extensions import brand_voice
        _brand_voice = brand_voice(CFG, profile)
        if _brand_voice is not None:
            voice = _brand_voice["voice"]
    with _TTS_LOCK:
        if CFG.get("ENABLE_CHANNEL_BRANDING", False) and _brand_voice is not None:
            from channel_voice import synthesize
            return synthesize(ROOT, _tts_in, base, _brand_voice)
        return _speak_impl(text, base, voice, profile=profile)


def _card_still_impl(vid, t, kind):
    """A darkened, blurred still from the source video to sit behind the card text."""
    W, H = LAYOUT[kind][:2]
    png = ROOT / "work" / f"still_{vid}_{int(t)}_{kind}.png"
    if not png.exists():
        w2, h2 = int(W * 1.12) // 2 * 2, int(H * 1.12) // 2 * 2
        run([exe("ffmpeg"), "-y", "-ss", f"{max(t, 0):.2f}", "-i", str(download(vid)), "-frames:v", "1", "-vf",
             f"scale={w2}:{h2}:force_original_aspect_ratio=increase,crop={w2}:{h2},boxblur=30:8,"
             "eq=brightness=-0.28:saturation=0.85", str(png)])
    return str(png)


def card_still(vid, t, kind):
    # Multiple formats may use the same blurred still. Lock creation so FFmpeg never reads
    # an image while another worker is still writing it.
    with _ASSET_LOCK:
        return _card_still_impl(vid, t, kind)


def card_bg_ref(items, i):
    """Pick the nearest clip (next first, else previous) to borrow a background frame from."""
    for j in list(range(i + 1, len(items))) + list(range(i - 1, -1, -1)):
        c = items[j]
        if c["k"] == "clip":
            return (c["vid"], c["s"] + min(2.0, (c["e"] - c["s"]) / 2))
    return None


def card(text, kind, out, voice_name=None, bg=None):
    """Narrated transition card: slowly zooming blurred frame + readable text; silent fallback if TTS fails."""
    W, H, wrap, fs = LAYOUT[kind]
    out = Path(out)
    text_path = out.with_name(f"{out.stem}.card.txt")
    text_path.write_text(textwrap.fill(text, wrap), "utf-8")
    audio_base = RUN / "voiceovers" / f"{out.parent.name}_{out.stem}_card_voice"
    audio_base.parent.mkdir(parents=True, exist_ok=True)
    audio = speak(text, audio_base, voice_name, profile=kind)
    spoken = audio is not None
    if not spoken:
        log("no voice engine worked for this card; using a silent card")
    secs = max(2.5, get_audio_duration(audio) + 0.4) if spoken else max(2.5, min(6.0, 1.2 + 0.055 * len(text)))
    secs = round(secs, 1)
    still = None
    if bg:
        try:
            still = card_still(bg[0], bg[1], kind)
        except Exception as e:
            log("card background fallback:", str(e)[-120:])
    pre = ""
    if still:  
        pre = f"crop={W}:{H}:x='(iw-{W})*t/{secs}':y='(ih-{H})/2',"
    text_f = (f"drawtext={fontarg()}textfile='{ff_filter_path(text_path)}':fontcolor=white:fontsize={fs}:line_spacing=12:"
              "borderw=3:bordercolor=black@0.7:box=1:boxcolor=black@0.38:boxborderw=26:x=(w-text_w)/2:y=(h-text_h)/2")
    a_in = ["-i", str(audio)] if spoken else ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
    af = ["-af", "loudnorm=I=-16:TP=-1.5:LRA=11,aresample=44100,aformat=channel_layouts=stereo"] if spoken else []
    run([exe("ffmpeg"), "-y", "-loop", "1", "-framerate", "30", "-i", still or card_bg(kind), *a_in, "-t", f"{secs:.2f}",
         "-vf", pre + text_f, *af, "-r", "30", *enc(), "-shortest", str(out)])
    if audio:
        audio.unlink(missing_ok=True)
    return secs

def sha256_file(path, chunk_size=1024 * 1024):
    """Compute a streaming SHA-256 fingerprint for safe render-cache reuse."""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _plan_v2_audio_targets(kind, config=None):
    """Return mastering and QA targets from one shared policy."""
    cfg = CFG if config is None else config
    is_short = str(kind or "long").strip().lower() in {"short", "shorts", "teaser", "hot_clip"}
    # The guarded DEV documentary-quality run has a stricter acceptance policy
    # than the legacy renderer.  This is opt-in only, not a production/default
    # setting.  Keep the same objective target for both documentary and Short.
    strict_dev_quality = (os.environ.get('SA_BOT_DEV_QUALITY_UPGRADE') == '1'
                          and os.environ.get('SA_VIRAL_BOT_LOCAL_PRODUCTION') == '1'
                          and os.environ.get('SA_VIRAL_BOT_DISABLE_UPLOADS') == '1')
    if bool(cfg.get("plan_v2_audio_targets_enabled", False)) or strict_dev_quality:
        target_i = -14.0
        tolerance = 1.0
        master_tp = min(float(cfg.get("plan_v2_master_true_peak_db", -2.0)), -1.5)
        ceiling_tp = float(cfg.get("plan_v2_audio_true_peak_ceiling_db", -1.0))
        return {"target_lufs": target_i, "lufs_tolerance": tolerance,
                "lufs_min": target_i-tolerance, "lufs_max": target_i+tolerance,
                "master_true_peak_db": master_tp, "true_peak_ceiling_db": ceiling_tp,
                "policy": "plan_v2"}
    if is_short:
        target_i = float(cfg.get("master_loudness_lufs", -14.0))
    else:
        if (bool(cfg.get("longform_pacing_enabled", False))
                and str(cfg.get("edit_level_long", cfg.get("edit_level", "standard"))).lower() != "off"):
            target_i = float(cfg.get("longform_master_loudness_lufs", -16.0))
        else:
            target_i = float(cfg.get("smooth_master_loudness_lufs", -12.0) if cfg.get("natural_editing_enabled", False)
                             and cfg.get("smooth_rendering_enabled", False) else cfg.get("master_loudness_lufs", -14.0))
    return {"target_lufs": target_i, "lufs_tolerance": 2.0,
            "lufs_min": target_i-2.0, "lufs_max": target_i+2.0,
            "master_true_peak_db": float(cfg.get("master_true_peak_db", -1.5)),
            "true_peak_ceiling_db": -1.0, "policy": "legacy"}


def _measure_audio_track(media_path):
    """Measure integrated loudness and true peak with FFmpeg EBU R128."""
    r = run([exe("ffmpeg"), "-hide_banner", "-nostats", "-i", str(media_path), "-map", "0:a:0",
             "-af", "ebur128=peak=true", "-f", "null", "-"], check=False, full=True)
    if r.returncode != 0:
        return {"available": False, "error": (r.stderr or "audio measurement failed")[-500:]}
    err = r.stderr or ""
    summary = err[err.rfind("Summary:"):] if "Summary:" in err else err
    lm = re.search(r"\bI:\s*(-?[\d.]+)\s*LUFS", summary)
    pm = re.search(r"\bPeak:\s*(-?[\d.]+)\s*dBFS", summary)
    lr = re.search(r"\bLRA:\s*([\d.]+)\s*LU", summary)
    return {"available": bool(lm and pm),
            "integrated_lufs": float(lm.group(1)) if lm else None,
            "true_peak_dbfs": float(pm.group(1)) if pm else None,
            "lra_lu": float(lr.group(1)) if lr else None}


def _audio_metrics_within_targets(metrics, targets):
    if not metrics or not metrics.get("available"):
        return False
    loud = float(metrics["integrated_lufs"])
    peak = float(metrics["true_peak_dbfs"])
    return (float(targets["lufs_min"]) <= loud <= float(targets["lufs_max"])
            and peak <= float(targets["true_peak_ceiling_db"]))


def master_audio_track(media_path, kind=None):
    """Normalize a finished timeline, measure the encoded output, and retain headroom for AAC true peak."""
    media_path = Path(media_path)
    if CFG.get("ENABLE_AUDIO_MASTERING", False):
        from audio_mastering import master
        options = {}
        strict_dev = (os.environ.get('SA_BOT_DEV_QUALITY_UPGRADE') == '1'
                      and os.environ.get('SA_VIRAL_BOT_LOCAL_PRODUCTION') == '1'
                      and os.environ.get('SA_VIRAL_BOT_DISABLE_UPLOADS') == '1')
        if (strict_dev or (CFG.get("plan_v2_audio_targets_enabled", False) and
                str(kind or "").strip().lower() in {"short", "shorts", "teaser", "hot_clip"})):
            targets = _plan_v2_audio_targets(kind)
            options = {"target": targets["target_lufs"], "tolerance": targets["lufs_tolerance"],
                       "peak": min(-1.5, targets["true_peak_ceiling_db"] - 0.5)}
        return master(media_path, enabled=True, ffmpeg=exe("ffmpeg"), ffprobe=exe("ffprobe"), **options)
    if not CFG.get("master_audio_normalization", True):
        return {"status": "disabled"}
    targets = _plan_v2_audio_targets(kind)
    target_i = float(targets["target_lufs"])
    target_lra = float(CFG.get("master_loudness_range", 11.0))
    # First pass uses additional true-peak headroom. If AAC encoding still overshoots, retry once lower.
    requested_peaks = [float(targets["master_true_peak_db"]), min(float(targets["master_true_peak_db"])-1.0, -3.0)]
    before = probe_media(media_path)
    before_t = float((before.get("format") or {}).get("duration") or 0)
    candidates = []
    selected = None
    try:
        for attempt, requested_tp in enumerate(requested_peaks):
            suffix = ".mastered.mp4" if attempt == 0 else ".mastered_retry.mp4"
            candidate = media_path.with_name(media_path.stem + suffix)
            candidate.unlink(missing_ok=True)
            # AAC can reconstruct peaks above loudnorm's PCM target. Apply a
            # final true-peak ceiling before encoding, without auto gain.
            af = (f"loudnorm=I={target_i}:TP={requested_tp}:LRA={target_lra}:print_format=summary,"
                  "aresample=48000,alimiter=limit=0.70:level=false:latency=false")
            r = run([exe("ffmpeg"), "-y", "-hide_banner", "-i", str(media_path), "-map", "0:v:0", "-map", "0:a:0",
                     "-c:v", "copy", "-af", af, "-ar", "48000", "-c:a", "aac", "-b:a", "192k",
                     "-movflags", "+faststart", str(candidate)], check=False, full=True)
            candidates.append(candidate)
            if r.returncode != 0 or not candidate.exists():
                log("audio mastering attempt failed:", (r.stderr or "unknown FFmpeg failure")[-500:])
                continue
            after = probe_media(candidate)
            after_t = float((after.get("format") or {}).get("duration") or 0)
            streams = after.get("streams") or []
            if (not any(x.get("codec_type") == "video" for x in streams)
                    or not any(x.get("codec_type") == "audio" for x in streams)):
                continue
            if after_t <= 0 or abs(after_t-before_t) > max(0.5, before_t*0.003):
                log("audio mastering candidate failed duration check", f"({before_t:.2f}s to {after_t:.2f}s)")
                continue
            decoded = run([exe("ffmpeg"), "-hide_banner", "-v", "error", "-i", str(candidate), "-f", "null", "-"],
                          check=False, full=True)
            if decoded.returncode != 0:
                log("audio mastering candidate failed decode check:", (decoded.stderr or "")[-350:])
                continue
            metrics = _measure_audio_track(candidate)
            selected = (candidate, metrics, requested_tp, after_t)
            if _audio_metrics_within_targets(metrics, targets):
                break
            # Lower peak target can reduce AAC overshoot; the second attempt is the final bounded retry.
        if selected is None:
            raise RuntimeError("audio mastering produced no verified candidate")
        candidate, metrics, requested_tp, after_t = selected
        okay = _audio_metrics_within_targets(metrics, targets)
        os.replace(candidate, media_path)
        status = "pass" if okay else "warning"
        result = {"status": status, "target_lufs": target_i,
                  "lufs_tolerance": float(targets["lufs_tolerance"]),
                  "target_true_peak_dbfs": float(targets["true_peak_ceiling_db"]),
                  "requested_filter_true_peak_db": requested_tp, "target_lra_lu": target_lra,
                  "measured": metrics, "attempts": len([c for c in candidates if c.exists() or c == candidate]),
                  "duration_seconds": round(after_t, 2), "policy": targets["policy"]}
        if not okay:
            log("audio master did not meet Plan V2 limits; QA will block upload:", json.dumps(result, ensure_ascii=False))
        else:
            log(f"audio master verified: {metrics.get('integrated_lufs')} LUFS, true peak {metrics.get('true_peak_dbfs')} dBFS")
        return result
    finally:
        for candidate in candidates:
            if candidate.exists() and candidate != media_path:
                candidate.unlink(missing_ok=True)


def make_voiceover_ass(text, duration, kind, path, highlight_color=None, bottom_margin=None):
    """Create the same TikTok-inspired phrase captions for AI narration and documentary beats."""
    short = kind == "short"
    max_words = max(2, min(5, int(CFG.get("caption_chunk_words_short" if short else "caption_chunk_words_long", 4))))
    char_width = 26 if short else 46
    words = re.findall(r"\S+", str(text or ""))
    chunks, current = [], []
    for word in words:
        candidate = " ".join(current + [word])
        if current and (len(candidate) > char_width or len(current) >= max_words):
            chunks.append(" ".join(current)); current = [word]
        else:
            current.append(word)
    if current:
        chunks.append(" ".join(current))
    weights = [max(1, len(x.split())) for x in chunks]
    total = sum(weights) or 1
    head = _caption_header(kind, alternate_position=False, highlight_color=highlight_color, bottom_margin=bottom_margin)
    events, cursor = [], 0.0
    for idx, (chunk, weight) in enumerate(zip(chunks, weights)):
        finish = float(duration) if idx == len(chunks) - 1 else min(float(duration), cursor + float(duration) * weight / total)
        _emit_tiktok_phrase_events(events, chunk, cursor, finish, highlight_color)
        cursor = finish
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(head + "\n".join(events) + "\n", "utf-8")
    return bool(events)


def render_voiceover(item, kind, out, idx, usage_ledger=None):
    """Render narration over several source-grounded B-roll shots with generated captions."""
    narration = str(item.get("narration", "")).strip()
    if not narration:
        return 0.0
    if item.get("source_format") and any(v.get("visual_role") == "source_evidence" for v in item.get("visuals", [])):
        from newsroom.format_producers import verify_source_visuals
        verify_source_visuals(ROOT, item, CFG)
    if CFG.get('ENABLE_X_SOCIAL_EVIDENCE') and item.get('social_evidence'):
        from social_integration import verify as _verify_social
        _verify_social(ROOT, item)
    audio_base = RUN / "voiceovers"
    audio_base.mkdir(parents=True, exist_ok=True)
    audio = speak(narration, audio_base / f"{idx}_narration", CFG.get("voice"), profile=kind)
    if not audio or not Path(audio).exists():
        log(f"documentary narration failed for segment {idx}; skipping that segment")
        return 0.0
    if kind == 'short':
        from audio_mastering import tighten_short_narration
        original_audio = Path(audio)
        audio, pause_receipt = tighten_short_narration(original_audio, ffmpeg=exe('ffmpeg'), ffprobe=exe('ffprobe'))
        original_audio.unlink(missing_ok=True)
        log(f"short narration pauses: {pause_receipt['before_seconds']:.3f}s -> {pause_receipt['after_seconds']:.3f}s")
    duration = get_audio_duration(audio)
    if duration < 2.0:
        Path(audio).unlink(missing_ok=True)
        return 0.0
    if CFG.get('ENABLE_SOCIAL_MEDIA_TRANSITIONS') and item.get('social_transition'):
        from social_integration import produce_transition
        ass = audio_base / f"{idx}.ass"
        make_voiceover_ass(narration, duration, kind, ass, item.get('caption_word_highlight_color'), item.get('caption_bottom_margin_short'))
        produce_transition(ROOT, item, audio, out, CFG, caption_filter=f"subtitles='{ff_filter_path(ass)}'")
        return get_audio_duration(out)
    visuals = item.get("visuals") or []
    if not visuals:
        Path(audio).unlink(missing_ok=True)
        log(f"voiceover segment {idx} has no supporting visuals")
        return 0.0
    W, H = LAYOUT[kind][:2]
    # Change short B-roll on five-second beats. Cycle reviewed assets when the
    # source pool is smaller, while preventing a consecutive repeated shot.
    # Shorts alternate a reviewed photo with an evidence graphic every 2.5s;
    # the photo itself changes on alternating slots (about every 5s).
    visual_count = min(12 if kind == "short" else 8,
                       max(1, int(math.ceil(duration / (2.5 if kind == "short" else 5.5)))))
    if _documentary_quality_on():
        _quality_max = 24
        # Six reviewed Short visuals should each get about five seconds, not be
        # forced to repeat on 2.5-second beats. No duplicate source intervals.
        _quality_count = max(1, int(math.ceil(duration / (5.0 if kind == 'short' else 5.5))))
        if _quality_count > _quality_max:
            raise RuntimeError('VOICEOVER_BEAT_TOO_LONG_FOR_DISTINCT_VISUALS')
        visual_count = _quality_count
    unique_visuals, seen_visuals = [], set()
    for visual in visuals:
        identity = (visual.get("asset_sha256") or visual.get("asset_path") or visual.get("vid"),
                    visual.get("s", 0), visual.get("e", 0))
        if identity not in seen_visuals:
            seen_visuals.add(identity); unique_visuals.append(visual)
    if _documentary_quality_on():
        from documentary_quality import VisualLedger
        if usage_ledger is None:
            usage_ledger = VisualLedger()
        from documentary_quality import prioritize_verified_visuals
        _quality_candidates = prioritize_verified_visuals(
            unique_visuals,
            minimum_real_visual_ratio=float(item.get('minimum_real_visual_ratio') or 0),
            minimum_substantive_visual_ratio=float(item.get('minimum_substantive_visual_ratio') or 0),
        )
        selected = usage_ledger.select(_quality_candidates,
            seconds_per_shot=duration / visual_count,
            target_shots=visual_count)
    else:
        selected = unique_visuals[:visual_count]
    while not _documentary_quality_on() and len(selected) < visual_count and unique_visuals:
        # Repeat the authored visual sequence in order. Choosing the first
        # item unequal to the last can collapse into photo/card alternation
        # and starve reviewed diagrams after one cycle.
        selected.append(unique_visuals[len(selected) % len(unique_visuals)])
    if not selected:
        Path(audio).unlink(missing_ok=True)
        return 0.0
    selected = selected[:visual_count]
    span = duration / len(selected)
    args = [exe("ffmpeg"), "-y", "-hide_banner"]
    graph_parts, video_labels, durations = [], [], []
    visual_receipts=[]
    input_index = 0
    for visual in selected:
        try:
            local_path = visual.get("asset_path")
            is_local_stock = bool(local_path and Path(str(local_path)).is_file())
            is_photo = is_local_stock and str(visual.get("media_type", "")).lower() == "photo"
            ss = max(0.0, float(visual.get("s", 0)))
            if is_local_stock:
                src = Path(str(local_path)).resolve()
                if is_photo:
                    segment = max(1.0, min(13.0, span))
                    args += ["-loop", "1", "-framerate", "30", "-t", f"{segment:.3f}", "-i", str(src)]
                else:
                    source_end = max(ss + 0.5, float(visual.get("e", ss + span)))
                    available = float(visual.get("duration_seconds") or (source_end - ss))
                    ss = min(ss, max(0.0, available - 0.5))
                    segment = max(1.0, min(span, max(0.5, source_end - ss), available - ss if available > 0 else span, 13.0))
                    args += ["-ss", f"{ss:.3f}", "-t", f"{segment:.3f}", "-i", str(src)]
            else:
                src = download(str(visual["vid"]))
                source_end = max(ss + 0.5, float(visual.get("e", ss + span)))
                segment = min(span, source_end - ss, 13.0)
                segment = max(1.0, segment)
                args += ["-ss", f"{ss:.3f}", "-t", f"{segment:.3f}", "-i", str(src)]
            if kind == "short":
                # Keep the entire source frame visible over a blurred full-bleed
                # background; this protects subjects, documents and logos.
                visual_filter = (f"split=2[bgraw{input_index}][fgraw{input_index}];"
                    f"[bgraw{input_index}]scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,"
                    f"crop={W}:{H},boxblur=24:8[bg{input_index}];"
                    f"[fgraw{input_index}]scale={W}:{H}:force_original_aspect_ratio=decrease:flags=lanczos,"
                    f"format=rgba,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black@0[fg{input_index}];"
                    f"[bg{input_index}][fg{input_index}]overlay=(W-w)/2:(H-h)/2,setsar=1,fps=30,"
                    "format=yuv420p,setpts=PTS-STARTPTS")
            else:
                visual_filter = (f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H},"
                                 "setsar=1,fps=30,format=yuv420p,setpts=PTS-STARTPTS")
            if _documentary_quality_on():
                from documentary_quality import source_filter
                _quality_mask = source_filter(visual.get('overlay_profile'), W, H)
                if _quality_mask:
                    visual_filter += ',' + _quality_mask
            if is_photo:
                visual_filter += (f",zoompan=z='1+0.06*(1-cos(PI*min(on/(30*{segment:.3f})\\,1))/2)':"
                                  f"x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=1:s={W}x{H}:fps=30")
            if is_local_stock and visual.get("visual_role") in {"illustrative_stock", "social_receipt"}:
                asset=visual.get("original_asset",{});basis=asset.get("visual_basis")
                label = ("PUBLIC X POST" if visual.get("visual_role") == "social_receipt" else
                    "ILLUSTRATIVE MODEL - NOT THE PRESERVED VEHICLE" if basis=="licensed_model_context_not_specific_seized_vehicle" else
                    "ILLUSTRATIVE - NOT THE CASE AIRCRAFT" if basis=="licensed_historical_context" else "ILLUSTRATIVE B-ROLL")
                if visual.get("editorial_template")=="photo_lower_third":
                    visual_filter += (f",drawtext={fontarg()}text='{label}':fontcolor=white:fontsize=22:"
                                      "box=1:boxcolor=black@0.72:boxborderw=10:x=36:y=h-th-36")
                else:
                    visual_filter += (f",drawtext={fontarg()}text='{label}':fontcolor=white:fontsize=20:"
                                      "box=1:boxcolor=black@0.58:boxborderw=7:x=w-tw-24:y=24:enable='between(t\\,0\\,2.5)'")
            if visual.get("editorial_template")=="number_callout":
                # Accept explicit large currency values only; references such
                # as "Proclamation R2 of 2020" are legal identifiers, not rand
                # totals. Count by output frame number because image-loop input
                # timestamps can remain at zero after zoompan.
                amount=re.search(r"(?<!\w)R\s*((?:[0-9]{1,3}(?:,[0-9]{3})+)|(?:[0-9]{6,}))(?!\w)",
                                 str(item.get("narration","")),re.I)
                if amount:
                    digits=amount.group(1).replace(',','');millions=max(1,int(round(int(digits)/1_000_000)))
                    visual_filter += (f",drawtext={fontarg()}text='R%{{eif\\:min(n/45*{millions}\\,{millions})\\:d}}m':"
                        f"fontcolor=white:fontsize={max(48,int(W*.075))}:box=1:boxcolor=black@0.72:boxborderw=20:"
                        f"x=(w-tw)/2:y={int(H*.34)},drawtext={fontarg()}text='TOTAL AGREEMENT\\: R{int(digits):,}':"
                        f"fontcolor=white:fontsize={max(24,int(W*.028))}:box=1:boxcolor=black@0.72:boxborderw=12:"
                        f"x=(w-tw)/2:y={int(H*.34+H*.09)}")
            graph_parts.append(f"[{input_index}:v]{visual_filter}[v{input_index}]")
            video_labels.append(f"[v{input_index}]")
            durations.append(segment)
            src_path = Path(src)
            src_sha256 = hashlib.sha256(src_path.read_bytes()).hexdigest() if src_path.stat().st_size <= 20_000_000 else "large_media_file"
            visual_receipts.append({'path':str(src),'sha256':src_sha256,
                'seconds':segment,'real_media':visual.get('original_asset',{}).get('asset_type') in {'source_image','source_video'} or bool(visual.get('vid')),
                'visual_category':('reviewed_diagram' if visual.get('original_asset',{}).get('graphic_metadata',{}).get('explanatory_diagram')
                    else 'source_video' if (visual.get('original_asset',{}).get('asset_type')=='source_video' or bool(visual.get('vid')))
                    else 'source_photo' if visual.get('original_asset',{}).get('asset_type')=='source_image'
                    else 'other_card'),
                'motion':'ken_burns' if is_photo else 'source_video' if (visual.get('media_type')=='video' or bool(visual.get('vid'))) else 'none'})
            input_index += 1
        except Exception as exc:
            if _documentary_quality_on():
                from documentary_quality import VisualReuseError
                if isinstance(exc, VisualReuseError):
                    raise
            log("voiceover visual source skipped:", str(exc)[:160])
    if not durations:
        Path(audio).unlink(missing_ok=True)
        return 0.0
    args += ["-i", str(audio)]
    audio_index = input_index
    concat_inputs = "".join(video_labels)
    total_visual = sum(durations)
    if visual_receipts:visual_receipts[-1]['seconds']+=max(0,duration-total_visual)
    real_seconds=sum(v['seconds'] for v in visual_receipts if v['real_media'])
    photo_seconds=sum(v['seconds'] for v in visual_receipts if v['visual_category']=='source_photo')
    footage_seconds=sum(v['seconds'] for v in visual_receipts if v['visual_category']=='source_video')
    diagram_seconds=sum(v['seconds'] for v in visual_receipts if v['visual_category']=='reviewed_diagram')
    substantive_seconds=real_seconds+diagram_seconds
    receipt={'duration_seconds':duration,'real_seconds':real_seconds,'real_ratio':real_seconds/max(.001,duration),
             'photo_seconds':photo_seconds,'footage_seconds':footage_seconds,
             'diagram_seconds':diagram_seconds,'substantive_seconds':substantive_seconds,
             'substantive_ratio':substantive_seconds/max(.001,duration),'shots':visual_receipts}
    Path(out).with_suffix('.visuals.json').write_text(json.dumps(receipt,indent=2),encoding='utf-8')
    if float(item.get('minimum_real_visual_ratio') or 0)>receipt['real_ratio']:raise ValueError('REAL_VISUAL_TIMELINE_BELOW_70_PERCENT')
    if float(item.get('minimum_substantive_visual_ratio') or 0)>receipt['substantive_ratio']:
        raise ValueError('SUBSTANTIVE_VISUAL_TIMELINE_BELOW_MINIMUM')
    graph_parts.append(
        f"{concat_inputs}concat=n={len(video_labels)}:v=1:a=0,tpad=stop_mode=clone:stop_duration={max(0.0, duration-total_visual):.3f},"
        f"trim=duration={duration:.3f},setpts=PTS-STARTPTS[vbase]"
    )
    ass = audio_base / f"{idx}.ass"
    make_voiceover_ass(narration, duration, kind, ass, item.get('caption_word_highlight_color'), item.get('caption_bottom_margin_short'))
    if _documentary_quality_on():
        from documentary_quality import narration_scrim
        graph_parts.append(f"[vbase]{narration_scrim(H)},subtitles='{ff_filter_path(ass)}'[vout]")
    else:
        graph_parts.append(f"[vbase]subtitles='{ff_filter_path(ass)}'[vout]")
    cmd = args + ["-t", f"{duration:.3f}", "-filter_complex", ";".join(graph_parts),
                  "-map", "[vout]", "-map", f"{audio_index}:a:0", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
                  *enc(), "-movflags", "+faststart", str(out)]
    r = run(cmd, check=False, full=True)
    Path(audio).unlink(missing_ok=True)
    if r.returncode != 0 or not Path(out).exists():
        log(f"voiceover render failed for segment {idx}:", (r.stderr or "")[-500:])
        Path(out).unlink(missing_ok=True)
        return 0.0
    return get_audio_duration(out)


def _resolve_project_asset(value):
    path = Path(str(value or ""))
    return path if path.is_absolute() else ROOT / path


def add_long_intro_to_outputs(specs, root_dir=None):
    """Insert the supplied channel bumper into long-form outputs only, after the opening hook by default."""
    if CFG.get("ENABLE_CHANNEL_BRANDING", False) and CFG.get("editorial_channel", "klippingsa") != "klippingsa":
        return 0
    if not CFG.get("long_intro_enabled", True):
        return 0
    project_root = Path(root_dir) if root_dir is not None else ROOT
    intro_cfg = Path(str(CFG.get("long_intro_path", "assets/intro/KlippingSA_Intro.mp4")))
    intro_path = intro_cfg if intro_cfg.is_absolute() else project_root / intro_cfg
    if not intro_path.is_file():
        log(f"long-form intro enabled but file is missing: {intro_path}; rendering without the bumper")
        return 0
    count = 0
    placement = str(CFG.get("long_intro_placement", "after_hook")).lower()
    for spec in specs:
        if str(spec.get("profile", "long")) != "long":
            continue
        items = spec.get("items")
        if not isinstance(items, list) or not items or any(it.get("k") == "intro" for it in items if isinstance(it, dict)):
            continue
        insert_at = 0 if placement in {"start", "before_hook"} else min(1, len(items))
        items.insert(insert_at, {"k": "intro", "path": str(intro_path.resolve()),
                                 "brand": "KlippingSA", "placement": placement})
        count += 1
    if count:
        log(f"KlippingSA intro queued for {count} long-form output(s), placement={placement}; Shorts/teasers unchanged")
    return count


def render_brand_intro(item, kind, out):
    """Transcode the provided intro to the target long-form profile so it concatenates cleanly with rendered parts."""
    source = _resolve_project_asset(item.get("path", CFG.get("long_intro_path", "assets/intro/KlippingSA_Intro.mp4")))
    if not source.is_file():
        log(f"brand intro unavailable at render time: {source}; skipping bumper")
        return 0.0
    probe = probe_media(source)
    streams = probe.get("streams") or []
    video_stream = next((x for x in streams if x.get("codec_type") == "video"), None)
    audio_stream = next((x for x in streams if x.get("codec_type") == "audio"), None)
    if not video_stream:
        log(f"brand intro has no video stream: {source}; skipping bumper")
        return 0.0
    duration = float((probe.get("format") or {}).get("duration") or video_stream.get("duration") or 0)
    duration = min(duration, max(1.0, float(CFG.get("long_intro_max_seconds", 12.0))))
    if duration <= 0:
        log(f"brand intro duration is invalid: {source}; skipping bumper")
        return 0.0
    w, h = LAYOUT["long"][:2]
    bg = str(CFG.get("matte_background_color", "0x111318"))
    vf = (f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos,"
          f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color={bg},fps=30,setsar=1,format=yuv420p")
    cmd = [exe("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-i", str(source)]
    if audio_stream:
        cmd += ["-map", "0:v:0", "-map", "0:a:0"]
    else:
        cmd += ["-f", "lavfi", "-t", f"{duration:.3f}", "-i", "anullsrc=r=44100:cl=stereo",
                "-map", "0:v:0", "-map", "1:a:0"]
    cmd += ["-t", f"{duration:.3f}", "-vf", vf,
            "-af", "aresample=44100:async=1:first_pts=0,aformat=sample_rates=44100:channel_layouts=stereo",
            *enc(), "-movflags", "+faststart", str(out)]
    result = run(cmd, check=False, full=True)
    if result.returncode != 0 or not Path(out).is_file() or Path(out).stat().st_size < 10000:
        Path(out).unlink(missing_ok=True)
        log("brand intro transcode failed; continuing without intro:", (result.stderr or "")[-300:])
        return 0.0
    made = probe_media(out)
    made_streams = made.get("streams") or []
    actual = float((made.get("format") or {}).get("duration") or 0)
    if (not any(x.get("codec_type") == "video" for x in made_streams)
            or not any(x.get("codec_type") == "audio" for x in made_streams)
            or actual < duration - 0.5):
        Path(out).unlink(missing_ok=True)
        log("brand intro verification failed; continuing without intro")
        return 0.0
    log(f"brand intro rendered: {source.name}, {actual:.2f}s, {w}x{h}")
    return actual


def _natural_source_data(vid, fallback_lines=None, start_seconds=None, end_seconds=None):
    """Load cached word timing and silence data; long sources are aligned only around selected moments.

    Short/medium sources keep the existing per-video cache. If a source exceeds the configured
    ASR duration limit, a small region around the chosen moment is extracted to mono 16 kHz WAV,
    aligned locally, then its timestamps are shifted back to source time. This avoids disabling
    word-level alignment for long podcasts while avoiding a full multi-hour CPU transcription.
    """
    if cut_scorer is None:
        return {"source": None, "words": [], "silences": [], "quality": "unavailable", "note": "cut_scorer module unavailable"}

    key = str(vid)
    with _NATURAL_SOURCE_CACHE_LOCK:
        # A cached full-source result is valid for any requested interval. Region-specific entries
        # are keyed separately and created only for sources above word_timestamp_max_minutes.
        cached = _NATURAL_SOURCE_CACHE.get(key)
        if cached is not None and (cached.get("alignment_scope") == "full_source"
                                   or start_seconds is None or end_seconds is None):
            return cached
        src = download(key)
        caps = fallback_lines if fallback_lines else captions(key)
        try:
            src_meta = Path(src).stat()
            size, mtime_ns = src_meta.st_size, src_meta.st_mtime_ns
        except OSError:
            size, mtime_ns = 0, 0
        try:
            media_probe = probe_media(src)
            source_duration = float((media_probe.get("format") or {}).get("duration") or 0)
        except Exception:
            source_duration = 0.0
        max_minutes = max(1.0, float(CFG.get("word_timestamp_max_minutes", 45)))
        use_region = bool(source_duration > max_minutes * 60 and start_seconds is not None and end_seconds is not None
                          and float(end_seconds) > float(start_seconds))
        timing_media = Path(src)
        timing_caps = caps
        offset = 0.0
        cache_key = key
        region_key = key

        if use_region:
            # Add context on both ends to let alignment see punctuation and avoid clipping a boundary.
            context = max(6.0, float(CFG.get("cut_sentence_expand_seconds", 5.0)) + 1.0)
            region_start = max(0.0, float(start_seconds) - context)
            region_end = min(source_duration, float(end_seconds) + context)
            if region_end - region_start < 2.0:
                region_start = max(0.0, float(start_seconds) - 2.0)
                region_end = min(source_duration, float(end_seconds) + 2.0)
            safe_key = re.sub(r"[^A-Za-z0-9_-]", "_", key)
            region_key = f"{safe_key}_{size}_{mtime_ns}_{int(region_start*1000)}_{int(region_end*1000)}"
            mem_key = f"{key}::{region_key}"
            cached_region = _NATURAL_SOURCE_CACHE.get(mem_key)
            if cached_region is not None:
                return cached_region
            region_dir = CACHE / "word_regions"
            region_dir.mkdir(parents=True, exist_ok=True)
            audio_region = region_dir / f"{region_key}.wav"
            if not audio_region.is_file() or audio_region.stat().st_size < 32000:
                audio_region.unlink(missing_ok=True)
                cmd = [exe("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
                       "-ss", f"{region_start:.3f}", "-t", f"{region_end-region_start:.3f}",
                       "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(audio_region)]
                proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
                if proc.returncode or not audio_region.is_file() or audio_region.stat().st_size < 32000:
                    audio_region.unlink(missing_ok=True)
                    raise RuntimeError("could not extract audio region for local word alignment: " +
                                       proc.stderr.decode("utf-8", "replace")[-300:])
            timing_media = audio_region
            offset = region_start
            cache_key = region_key
            timing_caps = []
            for row in caps or []:
                try:
                    ca, cb, text = float(row[0]), float(row[1]), str(row[2] or "")
                except (TypeError, ValueError, IndexError, KeyError):
                    continue
                if cb <= region_start or ca >= region_end:
                    continue
                timing_caps.append((max(0.0, ca-region_start), min(region_end, cb)-region_start, text))

        try:
            word_data = cut_scorer.get_word_timestamps(
                cache_key, timing_media, CACHE / "word_timestamps",
                model_name=str(CFG.get("word_timestamp_model", CFG.get("whisper_model", "base.en"))),
                language=str(CFG.get("whisper_language", "en")),
                max_minutes=max_minutes if not use_region else max(1.0, (region_end-region_start)/60.0 + 0.5),
                fallback_lines=timing_caps, ffprobe=exe("ffprobe"))
            words = [dict(w) for w in word_data.get("words", [])]
            quality, note = word_data.get("quality", "unknown"), word_data.get("note", "")
        except Exception as exc:
            fallback_for_scope = timing_caps if use_region else (caps or captions(key))
            words = cut_scorer.caption_lines_to_words(fallback_for_scope or [])
            quality, note = "caption_estimate", f"word timestamps unavailable: {type(exc).__name__}: {str(exc)[:140]}"

        timing_diagnostics = {"applied": False, "alignment_scope": "full_source"}
        region_duration = (region_end - region_start) if use_region else None
        if use_region and hasattr(cut_scorer, "shift_word_timestamps_to_source_time"):
            shifted = cut_scorer.shift_word_timestamps_to_source_time(
                words, offset_seconds=offset, source_duration=source_duration,
                region_duration=region_duration,
                tolerance_seconds=float(CFG.get("phase3_source_time_tolerance_seconds", 0.08)))
            words = shifted["words"]
            timing_diagnostics = {"applied": True, "alignment_scope": "regional", **shifted["diagnostics"]}

        silences = []
        if CFG.get("cut_silence_snap_enabled", False) or CFG.get("join_scoring_enabled", False):
            try:
                silence_path = CACHE / "silences" / f"{region_key if use_region else key}.json"
                silences = cut_scorer.detect_silences(
                    timing_media, ffmpeg=exe("ffmpeg"), threshold_db=float(CFG.get("cut_silence_threshold_db", -35)),
                    min_duration=float(CFG.get("cut_silence_min_seconds", 0.15)), cache_file=silence_path)
                if use_region and hasattr(cut_scorer, "shift_silence_intervals_to_source_time"):
                    shifted_silences = cut_scorer.shift_silence_intervals_to_source_time(
                        silences, offset_seconds=offset, source_duration=source_duration,
                        region_duration=region_duration,
                        tolerance_seconds=float(CFG.get("phase3_source_time_tolerance_seconds", 0.08)))
                    silences = shifted_silences["silences"]
                    timing_diagnostics["silence_offset_diagnostics"] = shifted_silences["diagnostics"]
            except Exception as exc:
                log(f"silence scan unavailable for {key}; word-safe boundaries remain active:", str(exc)[:140])
        scope = "regional" if use_region else ("full_source" if source_duration <= max_minutes * 60 else "caption_fallback")
        record = {"source": src, "words": words, "silences": silences, "quality": quality, "note": note,
                  "alignment_scope": scope, "timing_diagnostics": timing_diagnostics,
                  "region": {"start": offset, "end": offset + (region_end-region_start)} if use_region else None}
        _NATURAL_SOURCE_CACHE[mem_key if use_region else key] = record
        log(f"cut timing data {key}: {len(words)} words, {len(silences)} silence intervals, quality={quality}"
            + (f" region={offset:.2f}s" if use_region else "") + (f" ({note})" if note else ""))
        return record


def refine_moment_word_boundaries(moments, caps):
    """Replace timestamp estimates with code-derived word boundaries; no model times are used."""
    if cut_scorer is None or not CFG.get("word_timestamp_scoring_enabled", False):
        return moments
    refined = []
    for original in moments:
        m = dict(original)
        try:
            data = _natural_source_data(m["vid"], caps.get(m["vid"], []), start_seconds=m.get("s"), end_seconds=m.get("e"))
            words, silences = data["words"], data["silences"]
            if not words:
                refined.append(m); continue
            repaired = cut_scorer.repair_complete_thought(
                words, float(m["s"]), float(m["e"]),
                max_context_seconds=float(CFG.get("cut_sentence_expand_seconds", 5.0)))
            rs, re_ = float(repaired["start"]), float(repaired["end"])
            cap = float(CFG.get("sentence_max_seconds", 75))
            if re_ > rs and re_ - rs <= cap + float(CFG.get("cut_sentence_expand_seconds", 5.0)):
                m["s"], m["e"] = rs, re_
            if CFG.get("cut_silence_snap_enabled", False):
                snap = cut_scorer.snap_cut(
                    words, silences, float(m["s"]), float(m["e"]),
                    start_preroll=float(CFG.get("cut_preroll_word_seconds", 0.12)),
                    end_postroll=float(CFG.get("cut_postroll_word_seconds", 0.25)),
                    silence_tolerance=float(CFG.get("cut_silence_snap_tolerance_seconds", 0.30)))
                if snap.get("quality") in {"word_aligned", "caption_estimate"} and snap["end"] > snap["start"]:
                    if snap["end"] - snap["start"] <= cap + 5.0:
                        m["s"], m["e"] = float(snap["start"]), float(snap["end"])
                        m["cut_diagnostics"] = snap
                        m["cut_quality"] = snap.get("quality", data["quality"])
            m["word_timing_quality"] = data["quality"]
            m["complete_thought_repair"] = repaired
            if (m.get("boundary_quality") and m["boundary_quality"].startswith("caption")) or data["quality"] == "word_aligned":
                m["boundary_quality"] = data["quality"]
        except Exception as exc:
            log(f"word-boundary refinement skipped for {m.get('vid')}:", str(exc)[:160])
        refined.append(m)
    return refined


def prepare_natural_edit_items(items, kind, name=""):
    """Opt-in word-safe boundary repair and deterministic weak-join handling.

    The default (natural_editing_enabled=False) returns an untouched copy so v8.2
    behavior is preserved. Models only choose sentence/caption IDs; this function
    alone changes source timestamps.
    """
    planned = [dict(it) for it in items]
    if not CFG.get("natural_editing_enabled", False) or cut_scorer is None:
        return planned

    preroll = float(CFG.get("cut_preroll_word_seconds", 0.12))
    postroll = float(CFG.get("cut_postroll_word_seconds", 0.25))
    tolerance = float(CFG.get("cut_silence_snap_tolerance_seconds", 0.30))
    max_len = float(CFG.get("sentence_max_seconds", 75)) + float(CFG.get("cut_sentence_expand_seconds", 5.0))

    def resnap(item, data):
        if item.get("k") != "clip" or not item.get("vid"):
            return False
        if not data.get("words"):
            if bool(CFG.get("phase3_strict_word_boundaries_enabled", False)):
                item["boundary_review_required"] = True
                item["cut_diagnostics"] = {
                    "phase3_boundary_status": "manual_review_required",
                    "phase3_boundary_reason": "no usable word-timing rows are available for this clip",
                    "quality": data.get("quality", "unknown"),
                    "timing_diagnostics": data.get("timing_diagnostics", {}),
                }
            return False
        initial_s, initial_e = float(item.get("s", 0)), float(item.get("e", 0))
        old_s, old_e = initial_s, initial_e
        words, silences = data.get("words", []), data.get("silences", [])
        repaired = cut_scorer.repair_complete_thought(
            words, old_s, old_e, max_context_seconds=float(CFG.get("cut_sentence_expand_seconds", 5.0)))
        try_s, try_e = float(repaired.get("start", old_s)), float(repaired.get("end", old_e))
        if try_e > try_s and try_e - try_s <= max_len:
            old_s, old_e = try_s, try_e
        snapped = cut_scorer.snap_cut(words, silences, old_s, old_e,
            start_preroll=preroll if CFG.get("word_timestamp_scoring_enabled", False) else 0.0,
            end_postroll=postroll if CFG.get("word_timestamp_scoring_enabled", False) else 0.0,
            silence_tolerance=tolerance if CFG.get("cut_silence_snap_enabled", False) else 0.0)
        strict_boundary_mode = bool(CFG.get("phase3_strict_word_boundaries_enabled", False))
        if strict_boundary_mode and (snapped.get("quality") != "word_aligned" or snapped.get("cut_inside_word", False)):
            snapped["phase3_boundary_status"] = "manual_review_required"
            if snapped.get("quality") != "word_aligned":
                snapped["phase3_boundary_reason"] = "strict mode requires true word alignment; estimated caption timing is not sufficient"
            else:
                snapped["phase3_boundary_reason"] = "strict mode rejects a boundary that intersects a detected word"
            item["cut_diagnostics"] = snapped
            item["boundary_review_required"] = True
            return False
        if (snapped.get("quality") in {"word_aligned", "caption_estimate"}
                and float(snapped.get("end", 0)) > float(snapped.get("start", 0))
                and float(snapped["end"]) - float(snapped["start"]) <= max_len
                and not snapped.get("cut_inside_word", False)):
            snapped["phase3_boundary_status"] = "pass" if snapped.get("quality") == "word_aligned" else "estimated_review"
            item["boundary_review_required"] = bool(strict_boundary_mode and snapped.get("quality") != "word_aligned")
            item["s"], item["e"] = float(snapped["start"]), float(snapped["end"])
            item["cut_diagnostics"] = snapped
            item["cut_quality"] = data.get("quality", snapped.get("quality"))
            item["complete_thought_repair"] = repaired
            return abs(item["s"] - initial_s) > 1e-4 or abs(item["e"] - initial_e) > 1e-4
        item["cut_diagnostics"] = snapped
        return False

    # First pass: repair each selected moment using code-owned word/silence boundaries.
    if CFG.get("word_timestamp_scoring_enabled", False) or CFG.get("cut_silence_snap_enabled", False):
        for item in planned:
            if item.get("k") != "clip" or not item.get("vid"):
                continue
            try:
                data = _natural_source_data(item["vid"], start_seconds=item.get("s"), end_seconds=item.get("e"))
                resnap(item, data)
            except Exception as exc:
                log(f"EDL boundary refinement skipped for {item.get('vid')}:", str(exc)[:150])

    if not CFG.get("join_scoring_enabled", False):
        return planned

    threshold = float(CFG.get("join_score_threshold", 70))
    i = 0
    while i < len(planned) - 1:
        a, b = planned[i], planned[i + 1]
        if a.get("k") != "clip" or b.get("k") != "clip" or not a.get("vid") or not b.get("vid"):
            i += 1
            continue
        try:
            da, db = (_natural_source_data(a["vid"], start_seconds=a.get("s"), end_seconds=a.get("e")),
                          _natural_source_data(b["vid"], start_seconds=b.get("s"), end_seconds=b.get("e")))
            score = cut_scorer.score_join(a, b, words_a=da.get("words", []), words_b=db.get("words", []),
                silences_a=da.get("silences", []), silences_b=db.get("silences", []), threshold=threshold)
            original_score = float(score.get("score", 0))
            resnapped = False
            timing_ready = bool(da.get("words")) and bool(db.get("words"))
            if original_score < threshold and CFG.get("join_autoresnap_enabled", False) and timing_ready:
                # Retry once at code-computed complete-word boundaries; Gemini never supplies times.
                resnapped = resnap(a, da) or resnapped
                resnapped = resnap(b, db) or resnapped
                da, db = (_natural_source_data(a["vid"], start_seconds=a.get("s"), end_seconds=a.get("e")),
                          _natural_source_data(b["vid"], start_seconds=b.get("s"), end_seconds=b.get("e")))
                score = cut_scorer.score_join(a, b, words_a=da.get("words", []), words_b=db.get("words", []),
                    silences_a=da.get("silences", []), silences_b=db.get("silences", []), threshold=threshold)
                log(f"join {a.get('mid') or a.get('vid')} -> {b.get('mid') or b.get('vid')}: "
                    f"score {original_score:.1f} -> {score['score']:.1f} after {'re-snap' if resnapped else 'boundary check'}")

            decision = ("preflight_keep" if float(score.get("score", 0)) >= threshold else
                        "preflight_needs_transcription" if not timing_ready else "preflight_flag")
            if float(score.get("score", 0)) < threshold and timing_ready and CFG.get("join_drop_weak_clip_enabled", False):
                clip_count = sum(1 for x in planned if x.get("k") == "clip")
                minimum = 1 if kind == "short" else 3
                if clip_count > minimum:
                    def weakness(x):
                        try: importance = int(x.get("importance", x.get("imp", 5)))
                        except (TypeError, ValueError): importance = 5
                        length = max(0.0, float(x.get("e", 0)) - float(x.get("s", 0)))
                        diag = x.get("cut_diagnostics") or {}
                        penalty = 25 if diag.get("sentence_complete") is False or diag.get("cut_inside_word") else 0
                        return importance * 10 + min(length, 60) / 6 - penalty
                    loser = i if weakness(a) < weakness(b) else i + 1
                    removed = planned.pop(loser)
                    decision = "dropped_weaker_clip_after_resnap"
                    log(f"join remained below {threshold:.1f} (score={score['score']:.1f}); "
                        f"dropped weaker clip {removed.get('mid') or removed.get('vid')} after one deterministic re-snap")
                    if edit_telemetry is not None and CFG.get("join_logging_enabled", False):
                        edit_telemetry.log_join(LOGS / "edit_joins.jsonl", video_id=name or "pre-render",
                            clip_a=a.get("mid") or a.get("vid"), clip_b=b.get("mid") or b.get("vid"),
                            factor_scores=score.get("factors", {}), code_score=score.get("score"),
                            final_decision=decision, issues=score.get("issues", []),
                            metadata={"output_kind": kind, "score_before_resnap": original_score,
                                      "resnapped": resnapped})
                    i = max(0, i - 1)
                    continue
            if edit_telemetry is not None and CFG.get("join_logging_enabled", False):
                edit_telemetry.log_join(LOGS / "edit_joins.jsonl", video_id=name or "pre-render",
                    clip_a=a.get("mid") or a.get("vid") or a.get("k"), clip_b=b.get("mid") or b.get("vid") or b.get("k"),
                    factor_scores=score.get("factors", {}), code_score=score.get("score"),
                    final_decision=decision, issues=score.get("issues", []),
                    metadata={"output_kind": kind, "score_before_resnap": original_score, "resnapped": resnapped})
        except Exception as exc:
            log("code-based join scoring skipped for one boundary:", str(exc)[:140])
        i += 1
    return planned


def prepare_long_form_templates(items, kind, name=""):
    """Apply optional reference-style teaser, subscribe pill and end card.

    This is opt-in and applies only to long-form outputs. Teaser timestamps are selected
    from local word/caption timing with code, never supplied by the LLM. If there are not
    enough sentence-safe snippets, the teaser is skipped instead of cutting arbitrary words.
    """
    planned = [dict(it) for it in items]
    if kind != "long":
        return planned

    if CFG.get("long_teaser_template_enabled", False) and not any(it.get("hook_teaser") for it in planned):
        target = max(15.0, min(25.0, float(CFG.get("long_teaser_seconds", 20.0))))
        max_clips = max(1, min(5, int(CFG.get("long_teaser_max_clips", 3))))
        min_sentence = max(1.5, float(CFG.get("long_teaser_min_sentence_seconds", 2.5)))
        max_sentence = max(min_sentence, min(10.0, float(CFG.get("long_teaser_max_sentence_seconds", 8.0))))
        candidates = []
        seen = set()
        # Prefer high-value moments, but favour distinct sources and roles instead of repeats.
        source_clips = [it for it in planned if it.get("k") == "clip" and it.get("vid") and not it.get("hook_teaser")]
        source_clips.sort(key=lambda it: (int(it.get("importance", 5) or 5), float(it.get("e", 0))-float(it.get("s", 0))), reverse=True)
        for item in source_clips:
            vid = str(item.get("vid"))
            if vid in seen:
                continue
            try:
                data = _natural_source_data(vid, start_seconds=item.get("s"), end_seconds=item.get("e"))
                words = data.get("words", [])
                spans = cut_scorer.complete_sentence_spans(words, float(item.get("s", 0)), float(item.get("e", 0)),
                    min_seconds=min_sentence, max_seconds=max_sentence,
                    preroll=float(CFG.get("cut_preroll_word_seconds", 0.12)),
                    postroll=float(CFG.get("cut_postroll_word_seconds", 0.25))) if cut_scorer is not None and words else []
                if not spans:
                    continue
                span = max(spans, key=lambda row: (min(10, len(str(row.get("text", "")).split())) +
                                                   int(item.get("importance", 5) or 5),
                                                   -abs(float(row["duration"])-6.0)))
                if span.get("estimated"):
                    # Caption fallback is explicitly lower confidence but still useful to generate a plan.
                    item_quality = "caption_estimate"
                else:
                    item_quality = "word_aligned"
                duration = float(span["end"]) - float(span["start"])
                if duration < min_sentence or duration > max_sentence + 0.6:
                    continue
                candidate = dict(item)
                candidate.update({"s": float(span["start"]), "e": float(span["end"]),
                                  "hook_teaser": True, "teaser_source": True,
                                  "transcript_excerpt": str(span["text"]), "cut_quality": item_quality,
                                  "overlay_text": str(CFG.get("long_teaser_text", "Coming up....")) if not candidates else "",
                                  "overlay_style": "coming_up" if not candidates else "standard",
                                  "overlay_seconds": min(5.0, duration - 0.1), "overlay_start_seconds": 0.1,
                                  "max_tail_seconds": 0.7, "subscribe_overlay": False})
                candidates.append(candidate)
                seen.add(vid)
                total = sum(float(x["e"])-float(x["s"]) for x in candidates)
                if len(candidates) >= max_clips or total >= target:
                    break
            except Exception as exc:
                log(f"long teaser sentence selection skipped {vid}:", str(exc)[:150])
        teaser_duration = sum(float(x["e"])-float(x["s"]) for x in candidates)
        if teaser_duration >= float(CFG.get("long_teaser_min_seconds", 15.0)):
            planned = candidates + planned
            log(f"long-form teaser template added {len(candidates)} sentence-safe clips ({teaser_duration:.1f}s) before main story for {name}")
        else:
            log(f"long-form teaser template skipped for {name}: only {teaser_duration:.1f}s of complete distinct-source moments found")

    if CFG.get("subscribe_overlay_enabled", False):
        # Add a separate graphic to the last source clip without overwriting its reaction or caption layer.
        for item in reversed(planned):
            if item.get("k") == "clip" and item.get("vid") and not item.get("hook_teaser"):
                item["subscribe_overlay"] = True
                break

    if (CFG.get("plan_v2_outro_required", False) or CFG.get("end_card_enabled", False)) and not any(
            it.get("template") == "end_card" for it in planned):
        planned.append({"k": "card", "template": "end_card",
                       "text": str(CFG.get("end_card_text", "THANKS FOR WATCHING")),
                       "chapter": "End card", "source_role": "end_card", "plan_v2_required": True})
    return planned


def render_plan_signature(items, kind):
    """Signature includes intro asset and caption settings, preventing stale render reuse after style changes."""
    fields = ("k", "vid", "s", "e", "text", "narration", "reaction", "effect", "overlay_text",
              "overlay_style", "overlay_seconds", "overlay_start_seconds", "chapter", "mid", "role", "subscribe_overlay", "template", "hook_teaser",
              "importance", "speaker", "editorial_summary", "transcript_excerpt", "story_motion",
              "caption_word_highlight_color", "caption_bottom_margin_short")
    normalized = []
    for item in items:
        row = {key: item.get(key) for key in fields if key in item}
        path_value = item.get("path") if item.get("k") == "intro" else None
        if path_value:
            asset = Path(str(path_value))
            if asset.is_file():
                row["asset_sha256"] = sha256_file(asset)
            row["asset_path"] = str(asset.resolve())
        visuals = []
        for visual in item.get("visuals", []) if isinstance(item.get("visuals"), list) else []:
            visuals.append({key: visual.get(key) for key in ("asset_path", "vid", "s", "e", "media_type", "visual_role", "overlay_profile") if key in visual})
        if visuals:
            row["visuals"] = visuals
            if CFG.get("ENABLE_CLAIM_LEDGER", False):
                for source_visual, cached_visual in zip(item.get("visuals", []), visuals):
                    if source_visual.get("visual_role") == "source_evidence":
                        cached_visual["asset_sha256"] = sha256_file(Path(source_visual["asset_path"]))
        normalized.append(row)
    caption_keys = ("caption_theme", "caption_font_name", "caption_font_size_short", "caption_font_size_long",
                    "caption_chunk_words_short", "caption_chunk_words_long", "caption_word_highlight",
                    "caption_word_highlight_color", "caption_outline_px", "caption_shadow_px",
                    "caption_bottom_margin_short", "caption_bottom_margin_long", "burn_captions")
    v9_keys = ("natural_editing_enabled", "caption_id_selection_enabled", "word_timestamp_scoring_enabled",
               "cut_silence_snap_enabled", "join_scoring_enabled", "join_autoresnap_enabled",
               "join_drop_weak_clip_enabled", "smooth_rendering_enabled", "gemini_join_review_enabled",
               "style_profile_enabled", "join_logging_enabled", "long_teaser_template_enabled",
               "subscribe_overlay_enabled", "end_card_enabled", "cut_preroll_word_seconds",
               "cut_postroll_word_seconds", "cut_silence_threshold_db", "cut_silence_min_seconds",
               "phase3_strict_word_boundaries_enabled", "phase3_motion_continuity_enabled",
               "phase3_motion_max_velocity_fraction_per_second", "phase3_motion_smoothing_strength",
               "phase3_motion_interpolation", "phase3_source_time_tolerance_seconds",
               "phase3_min_zoom_event_gap_seconds",
               "cut_silence_snap_tolerance_seconds", "join_score_threshold", "join_audio_crossfade_seconds",
               "clip_edge_fade_seconds", "transition_quality_enabled", "transition_chapter_pause_seconds", "transition_chapter_tail_max_seconds",
               "transition_contiguous_source_tolerance_seconds", "transition_contiguous_crossfade_seconds",
               "smooth_master_loudness_lufs", "long_teaser_seconds",
               "long_teaser_text", "long_teaser_min_seconds", "long_teaser_max_clips", "long_teaser_min_sentence_seconds",
               "long_teaser_max_sentence_seconds", "subscribe_overlay_text", "subscribe_overlay_seconds",
               "end_card_seconds", "end_card_text", "longform_pacing_enabled", "longform_chapter_breaths_enabled",
               "longform_audio_crossfade_seconds", "longform_j_cut_enabled", "longform_j_cut_seconds",
               "longform_chapter_pause_seconds", "longform_master_loudness_lufs", "longform_sfx_enabled",
               "longform_sfx_max_per_video", "longform_sfx_min_gap_seconds", "qa_sfx_loudness_enabled",
               "qa_face_overlap_max_events")
    edit_keys = ("edit_director_enabled", "edit_level", "edit_level_long", "edit_level_short",
                 "entity_pullups_enabled", "lower_thirds_enabled", "animated_cards_enabled",
                 "edit_effects_enabled", "edit_sfx_enabled", "edit_entity_max_per_output",
                 "entity_lookup_timeout_seconds", "edit_word_alignment_max_minutes", "edit_director_force_word_alignment",
                 "edit_hook_protect_seconds_short", "edit_hook_protect_seconds_long",
                 "entity_video_search_enabled", "entity_video_search_max_results", "entity_video_search_timeout_seconds",
                 "short_auto_visual_changes", "short_visual_change_interval_seconds", "short_loop_friendly_ending", "short_sfx_max_per_video", "edit_sfx_dir",
                 "longform_pacing_enabled", "longform_director_effects_enabled", "longform_chapter_cards_enabled",
                 "longform_chapter_breaths_enabled", "longform_pattern_interrupts_enabled",
                 "longform_random_pattern_interrupts_enabled", "longform_face_zoom_enabled",
                 "longform_face_zoom_mention_window_words", "longform_face_zoom_scale", "longform_zoom_ease_seconds",
                 "longform_pattern_interval_seconds",
                 "longform_pattern_start_seconds", "longform_effects_max_per_video", "longform_j_cut_enabled", "longform_j_cut_seconds",
                 "longform_sfx_enabled", "longform_sfx_max_per_video", "longform_sfx_min_gap_seconds", "qa_sfx_loudness_enabled",
                 "qa_face_overlap_max_events", "story_beat_motion_enabled", "story_motion_min_importance",
                 "story_motion_max_events_short", "story_motion_max_events_long", "story_motion_min_gap_short",
                 "story_motion_min_gap_long", "story_motion_min_return_gap_short", "story_motion_min_return_gap_long",
                 "story_motion_punch_scale", "story_motion_snap_scale", "story_motion_punch_seconds", "story_motion_snap_seconds")
    style_path = ROOT / "style.json"
    style_signature = sha256_file(style_path) if style_path.is_file() else "missing"
    people_assets = []
    people_dir = ROOT / "assets" / "people"
    if people_dir.is_dir():
        for asset in sorted(people_dir.glob("*.png")):
            try:
                st = asset.stat(); people_assets.append({"name": asset.name, "size": st.st_size, "mtime_ns": st.st_mtime_ns})
            except OSError: pass
    music_keys = ("background_music_enabled", "background_music_dir", "background_music_long_only", "background_music_volume_db",
                  "background_music_duck_threshold", "background_music_duck_ratio",
                  "background_music_attack_ms", "background_music_release_ms",
                  "background_music_fade_in_seconds", "background_music_fade_seconds")
    music_assets = []
    if CFG.get("background_music_enabled", False):
        music_dir = Path(str(CFG.get("background_music_dir") or "assets/music"))
        if not music_dir.is_absolute():
            music_dir = ROOT / music_dir
        if music_dir.is_dir():
            for asset in sorted(p for p in music_dir.iterdir() if p.is_file() and p.suffix.lower() in
                                {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus"}):
                try:
                    st = asset.stat()
                    music_assets.append({"path": str(asset.resolve()), "size": st.st_size, "mtime_ns": st.st_mtime_ns})
                except OSError:
                    continue
    signature = {"pipeline": PIPELINE_VERSION, "kind": kind, "items": normalized,
                 "captions": {key: CFG.get(key) for key in caption_keys},
                 "natural_editing": {key: CFG.get(key) for key in v9_keys},
                 "edit_director": {key: CFG.get(key) for key in edit_keys},
                 "edit_style_sha256": style_signature, "people_assets": people_assets,
                 "background_music": {key: CFG.get(key) for key in music_keys},
                 "background_music_assets": music_assets}
    if _documentary_quality_on():
        signature["quality_upgrade"] = True
    if any(CFG.get(flag, False) for flag in _PLAN_V3_FLAGS):
        signature["extensions"] = {"flags": {flag: CFG.get(flag, False) for flag in _PLAN_V3_FLAGS},
            "channel": CFG.get("editorial_channel"), "layout": CFG.get("shorts_layout_hints", {}),
            "evidence_items": [{k: item[k] for k in ("evidence_ledger", "tactile_effects", "story_assets", "source_permission", "rights_context") if k in item} for item in items]}
    payload = json.dumps(signature, sort_keys=True, ensure_ascii=False, default=str, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _render_join_records(name, parts, part_items, part_durations, crossfade_seconds=0.0, join_specs=None):
    """Score encoded joins and map each join to the composed timeline."""
    records = []
    threshold = float(CFG.get("join_score_threshold", 70))
    if join_specs is None and transition_planner is not None:
        join_specs = transition_planner.plan_transitions(part_items, kind="long",
            config=CFG, enabled=bool(CFG.get("transition_quality_enabled", False)))
    specs = list(join_specs or [])
    cumulative = 0.0
    for i in range(1, len(parts)):
        left, right = part_items[i - 1], part_items[i]
        spec = dict(specs[i - 1]) if i - 1 < len(specs) else {
            "mode": "crossfade", "crossfade_seconds": float(crossfade_seconds), "pause_seconds": 0.0,
            "reason": "legacy_default"}
        mode = str(spec.get("mode", "crossfade"))
        effective_smooth = ((CFG.get("natural_editing_enabled", False) and CFG.get("smooth_rendering_enabled", False))
                            or CFG.get("transition_quality_enabled", False))
        xfade = (float(spec.get("crossfade_seconds", crossfade_seconds))
                 if mode in {"crossfade", "continuous_source"} and effective_smooth else 0.0)
        pause = float(spec.get("pause_seconds", 0.0)) if mode == "chapter_breath" else 0.0
        t = max(0.0, cumulative + float(part_durations[i - 1]) - xfade + pause)
        score_result = {"score": 75.0, "factors": {}, "issues": [], "recommended_action": "code_score_unavailable"}
        if cut_scorer is not None and CFG.get("natural_editing_enabled", False) and CFG.get("join_scoring_enabled", False):
            try:
                da = _natural_source_data(left["vid"], start_seconds=left.get("s"), end_seconds=left.get("e")) if left.get("k") == "clip" and left.get("vid") else {"words": [], "silences": []}
                db = _natural_source_data(right["vid"], start_seconds=right.get("s"), end_seconds=right.get("e")) if right.get("k") == "clip" and right.get("vid") else {"words": [], "silences": []}
                score_result = cut_scorer.score_join(left, right, words_a=da.get("words", []), words_b=db.get("words", []),
                    silences_a=da.get("silences", []), silences_b=db.get("silences", []), media_a=parts[i-1], media_b=parts[i],
                    ffmpeg=exe("ffmpeg"), threshold=threshold)
            except Exception as exc:
                log("rendered join scorer unavailable for one join:", str(exc)[:150])
        records.append({"join_id": f"{name}__j{i:03d}", "time": t, "left_index": i-1, "right_index": i,
                        "clip_a_id": left.get("mid") or left.get("vid") or left.get("k"),
                        "clip_b_id": right.get("mid") or right.get("vid") or right.get("k"),
                        "code_score": score_result.get("score", 75.0), "factor_scores": score_result.get("factors", {}),
                        "issues": list(score_result.get("issues", [])) + list(spec.get("review_flags", [])),
                        "details": score_result.get("details", {}), "left_kind": left.get("k"), "right_kind": right.get("k"),
                        "transition_mode": mode, "transition_reason": spec.get("reason", ""),
                        "transition_pause_seconds": pause, "source_gap_seconds": spec.get("source_gap_seconds")})
        cumulative += float(part_durations[i - 1]) - xfade + pause
    return records

def _weaker_join_side(record, part_items):
    """Choose a clip for removal deterministically; never allow Gemini to choose a timestamp."""
    li, ri = int(record["left_index"]), int(record["right_index"])
    if li >= len(part_items) or ri >= len(part_items):
        return None
    a, b = part_items[li], part_items[ri]
    if a.get("k") != "clip" or b.get("k") != "clip":
        return None
    def weakness(x):
        try: importance = int(x.get("importance", 5))
        except (TypeError, ValueError): importance = 5
        text = str(x.get("transcript_excerpt") or x.get("editorial_summary") or "")
        quality_penalty = 20 if any(t in text.lower().split()[-3:] for t in ("and", "but", "because", "to", "with")) else 0
        duration = max(0.0, float(x.get("e", 0)) - float(x.get("s", 0)))
        return importance * 12 + min(75.0, duration) / 8 - quality_penalty
    return li if weakness(a) < weakness(b) else ri


def _run_gemini_join_retry_loop(temp_final, parts, part_items, part_durations, name, kind, initial_info, join_specs=None):
    """At most configured retries; Gemini judges samples, deterministic code chooses repairs."""
    effective_smooth = ((CFG.get("natural_editing_enabled", False) and CFG.get("smooth_rendering_enabled", False))
                        or CFG.get("transition_quality_enabled", False))
    if not CFG.get("gemini_join_review_enabled", False) or join_judge is None or not effective_smooth:
        records = _render_join_records(name, parts, part_items, part_durations,
            float(CFG.get("join_audio_crossfade_seconds", 0.05)), join_specs=join_specs) if len(parts) > 1 else []
        return parts, part_items, part_durations, initial_info, records, [], 0
    crossfade = float(initial_info.get("crossfade_seconds", CFG.get("join_audio_crossfade_seconds", 0.05)))
    max_retries = max(0, min(2, int(CFG.get("join_max_retries", 2))))
    retry_count = 0; all_gemini = []; final_records = []
    while True:
        records = _render_join_records(name, parts, part_items, part_durations, crossfade,
                                       join_specs=join_specs) if len(parts) > 1 else []
        if not records:
            final_records = records; break
        reviewed = join_judge.review_rendered_joins(
            temp_final, records, api_key=str(CFG.get("gemini_api_key", "")),
            project_id=str(CFG.get("gemini_project_id", "")),
            model=str(CFG.get("join_gemini_model") or CFG.get("model", "gemini-3.5-flash-lite")),
            sample_dir=RUN / f"join_samples_{name}", ffmpeg=exe("ffmpeg"),
            max_reviews=int(CFG.get("join_gemini_max_per_video", 12)))
        all_gemini.extend(reviewed)
        bad = [r for r in reviewed if r.get("review_status") == "reviewed" and
               (float(r.get("overall", 100)) < float(CFG.get("join_gemini_min_overall", 70)) or
                r.get("issue") in {"chopped_word", "incomplete_thought", "possible_audio_click", "visual_glitch"})]
        final_records = records
        if not bad or retry_count >= max_retries:
            break
        worst = min(bad, key=lambda r: float(r.get("overall", 0)))
        matching = next((j for j in records if j.get("join_id") == worst.get("join_id")), None)
        if not matching:
            break
        removed_index = None
        if worst.get("issue") in {"chopped_word", "incomplete_thought"} and CFG.get("join_drop_weak_clip_enabled", False):
            removed_index = _weaker_join_side(matching, part_items)
            min_parts = 1 if kind == "short" else 3
            if removed_index is not None and len(parts) > min_parts:
                log(f"Gemini join judge flagged {worst.get('issue')}; deterministically dropping weaker part index {removed_index}")
                parts.pop(removed_index); part_items.pop(removed_index); part_durations.pop(removed_index)
                if transition_planner is not None:
                    join_specs = transition_planner.plan_transitions(part_items, kind=kind, config=CFG,
                        enabled=bool(CFG.get("transition_quality_enabled", False)))
        if removed_index is None:
            # Widen ordinary overlaps only. Explicit chapter breathing beats remain deliberate pauses.
            next_crossfade = min(0.08, max(crossfade + 0.025, crossfade))
            if next_crossfade <= crossfade + 0.001:
                break
            crossfade = next_crossfade
            retry_specs = []
            for spec in (join_specs or []):
                item = dict(spec)
                if item.get("mode") != "chapter_breath":
                    item["mode"] = "crossfade"
                    item["crossfade_seconds"] = next_crossfade
                    item["pause_seconds"] = 0.0
                retry_specs.append(item)
            join_specs = retry_specs
            log(f"Gemini join judge found a weak join (score {worst.get('overall')}); retry {retry_count+1} with {crossfade:.3f}s ordinary audio overlap")
        retry_count += 1
        temp_final.unlink(missing_ok=True)
        initial_info = smooth_renderer.concat_with_audio_crossfades(
            parts, temp_final, ffmpeg=exe("ffmpeg"), ffprobe=exe("ffprobe"),
            crf=int(CFG.get("encoder_crf", 18)), preset=str(CFG.get("encoder_preset", "fast")),
            threads=int(CFG.get("ffmpeg_threads_per_render", 2)), crossfade_seconds=crossfade,
            edge_fade_seconds=float(CFG.get("clip_edge_fade_seconds", 0.05)), join_specs=join_specs)
    return parts, part_items, part_durations, initial_info, final_records, all_gemini, retry_count

def _generate_original_ambient_bed(name, duration):
    """Create a rights-clean, restrained harmonic bed locally with FFmpeg."""
    directory = RUN / "original_ambient_beds"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (re.sub(r"[^A-Za-z0-9_-]", "_", str(name)) + ".wav")
    duration = max(1.0, float(duration))
    if path.is_file() and path.stat().st_size > 4096:
        existing = probe_media(path)
        if abs(float((existing.get("format") or {}).get("duration") or 0) - duration) < 0.1:
            return path
    graph = ("[0:a]volume=0.30,lowpass=f=700[a0];[1:a]volume=0.20,lowpass=f=850[a1];"
             "[2:a]volume=0.12,lowpass=f=1100[a2];"
             "[a0][a1][a2]amix=inputs=3:normalize=0,tremolo=f=0.12:d=0.10,"
             "afade=t=in:st=0:d=2,afade=t=out:st=" + f"{max(0,duration-3):.3f}:d={min(3,duration):.3f},"
             "loudnorm=I=-8:TP=-1.5:LRA=7:print_format=summary[out]")
    args = [exe("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error"]
    for frequency in (55.0, 65.406, 98.0):
        args += ["-f", "lavfi", "-i", f"sine=frequency={frequency}:sample_rate=48000:duration={duration:.3f}"]
    proc = run(args + ["-filter_complex", graph, "-map", "[out]", "-c:a", "pcm_s16le", str(path)],
               check=False, full=True)
    if proc.returncode or not path.is_file() or path.stat().st_size < 4096:
        path.unlink(missing_ok=True)
        raise RuntimeError("ORIGINAL_AMBIENT_BED_GENERATION_FAILED:" + (proc.stderr or "FFmpeg failure")[-400:])
    return path


def mix_background_music(media_path, kind, name):
    """Mix a locally supplied licensed music bed under the existing programme audio.

    Voice/source audio remains the foreground. Music is side-chain ducked by the programme
    audio, fades out at the end, and falls back to the untouched render if mixing fails.
    This function never downloads music or contacts a provider.
    """
    if not CFG.get("background_music_enabled", False):
        return {"status": "disabled"}
    if kind == "short" and CFG.get("background_music_long_only", True):
        return {"status": "skipped_short_by_policy"}
    media_path = Path(media_path)
    music_dir = Path(str(CFG.get("background_music_dir") or "assets/music"))
    if not music_dir.is_absolute():
        music_dir = ROOT / music_dir
    supported = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus"}
    try:
        tracks = sorted(p for p in music_dir.iterdir() if p.is_file() and p.suffix.lower() in supported)
    except OSError:
        tracks = []
    if not tracks:
        try:
            source_probe = probe_media(media_path)
            duration = float((source_probe.get("format") or {}).get("duration") or 0)
            tracks = [_generate_original_ambient_bed(name, duration)]
            generated_bed = True
        except Exception as exc:
            log("local original ambient bed unavailable; keeping room-tone-only mix:", str(exc)[:180])
            return {"status": "skipped_no_track", "music_dir": str(music_dir), "error": str(exc)[:180]}
    else:
        generated_bed = False

    # Stable per-output selection means rerenders choose the same background track.
    selector = int.from_bytes(hashlib.sha256(str(name).encode("utf-8")).digest()[:8], "big")
    track = tracks[selector % len(tracks)]
    temp = None
    try:
        source_info = probe_media(media_path)
        source_streams = source_info.get("streams") or []
        if not any(x.get("codec_type") == "audio" for x in source_streams):
            log("background music skipped: source render has no audio stream")
            return {"status": "skipped_no_source_audio"}
        duration = float((source_info.get("format") or {}).get("duration") or 0)
        if duration <= 0:
            raise RuntimeError("source duration is not positive")
        configured_volume = -14.0 if generated_bed else float(CFG.get("background_music_volume_db", -22.0))
        volume_db = max(-40.0, min(-6.0, configured_volume))
        threshold = max(0.001, min(0.2, float(CFG.get("background_music_duck_threshold", 0.025))))
        ratio = max(2.0, min(20.0, float(CFG.get("background_music_duck_ratio", 8.0))))
        attack = max(1, min(200, int(CFG.get("background_music_attack_ms", 20))))
        release = max(50, min(3000, int(CFG.get("background_music_release_ms", 450))))
        fade = max(0.0, min(float(CFG.get("background_music_fade_seconds", 6.0)), duration * 0.35))
        fade_in = max(0.0, min(float(CFG.get("background_music_fade_in_seconds", 1.5)), duration * 0.25))
        fade_start = max(0.0, duration - fade)
        fade_filter = (f",afade=t=in:st=0:d={fade_in:.3f}" if fade_in >= 0.05 else "")
        if fade >= 0.05:
            fade_filter += f",afade=t=out:st={fade_start:.3f}:d={fade:.3f}"
        graph = (
            "[0:a:0]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[voice];"
            f"[1:a:0]atrim=duration={duration:.3f},asetpts=PTS-STARTPTS,aresample=48000,"
            f"aformat=sample_fmts=fltp:channel_layouts=stereo,volume={volume_db:.2f}dB{fade_filter}[music];"
            f"[music][voice]sidechaincompress=threshold={threshold:.4f}:ratio={ratio:.2f}:"
            f"attack={attack}:release={release}[ducked];"
            "[voice][ducked]amix=inputs=2:duration=first:dropout_transition=2:normalize=0,"
            "alimiter=limit=0.95[mix]"
        )
        temp = media_path.with_name(media_path.stem + ".musicmix.tmp.mp4")
        temp.unlink(missing_ok=True)
        r = run([exe("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-i", str(media_path),
                 "-stream_loop", "-1", "-i", str(track), "-filter_complex", graph,
                 "-map", "0:v:0", "-map", "[mix]", "-map_metadata", "0", "-c:v", "copy",
                 "-c:a", "aac", "-b:a", "192k", "-t", f"{duration:.3f}",
                 "-movflags", "+faststart", str(temp)], check=False, full=True)
        if r.returncode != 0 or not temp.is_file() or temp.stat().st_size < 100_000:
            temp.unlink(missing_ok=True)
            log("background music mix failed; keeping original programme audio:", (r.stderr or "unknown FFmpeg error")[-450:])
            return {"status": "fallback_original_mix", "track": track.name}
        mixed_info = probe_media(temp)
        mixed_streams = mixed_info.get("streams") or []
        mixed_duration = float((mixed_info.get("format") or {}).get("duration") or 0)
        if (not any(x.get("codec_type") == "video" for x in mixed_streams)
                or not any(x.get("codec_type") == "audio" for x in mixed_streams)
                or abs(mixed_duration - duration) > max(0.5, duration * 0.003)):
            temp.unlink(missing_ok=True)
            log("background music output failed stream/duration verification; keeping original mix")
            return {"status": "fallback_original_mix", "track": track.name}
        decoded = run([exe("ffmpeg"), "-hide_banner", "-v", "error", "-i", str(temp), "-f", "null", "-"],
                      check=False, full=True)
        if decoded.returncode != 0:
            temp.unlink(missing_ok=True)
            log("background music output failed decode check; keeping original mix")
            return {"status": "fallback_original_mix", "track": track.name}
        os.replace(temp, media_path)
        log(f"background music mixed with voice ducking: {track.name} ({duration:.1f}s)")
        return {"status": "pass", "track": track.name, "duration_seconds": round(duration, 3),
                "volume_db": volume_db, "duck_ratio": ratio, "fade_seconds": round(fade, 3),
                "generated_original": generated_bed, "target_bed_lufs": -28 if generated_bed else None}
    except Exception as exc:
        if temp is not None:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
        log("background music mix unavailable; keeping original programme audio:", str(exc)[:220])
        return {"status": "fallback_original_mix", "track": track.name}


def _visual_reveal_sfx_events(parts, part_durations, join_specs=None):
    """Create restrained tick cues only where a card/diagram actually appears."""
    events=[]
    try:
        import transition_planner
        starts=[transition_planner.cumulative_part_start(part_durations,join_specs or [],i)
                for i in range(len(part_durations))] if join_specs else []
    except Exception:
        starts=[]
    if len(starts)!=len(part_durations):
        crossfade=float(CFG.get("join_audio_crossfade_seconds",0.05)) if join_specs else 0.0
        cursor=0.0;starts=[]
        for i,duration in enumerate(part_durations):
            starts.append(cursor);cursor+=float(duration)-(crossfade if i<len(part_durations)-1 else 0.0)
    for index,part in enumerate(parts or []):
        path=Path(part).with_suffix('.visuals.json')
        if not path.is_file():continue
        try:receipt=json.loads(path.read_text(encoding='utf-8'))
        except Exception:continue
        cursor=0.0
        for shot_index,shot in enumerate(receipt.get('shots',[])):
            if shot_index:
                category=shot.get('visual_category')
                if category in {'reviewed_diagram','other_card'}:
                    events.append({'type':'tick','time':round((starts[index] if index<len(starts) else 0)+cursor,3),
                                   'reason':'reviewed card or diagram reveal'})
            try:cursor+=float(shot.get('seconds',0))
            except (TypeError,ValueError):pass
    # Existing SFX safety policy caps density and enforces 2.5-second spacing.
    return events[:30]


def mix_low_room_tone(media_path):
    """Fill programme pauses with a low, deterministic room-tone floor."""
    media_path = Path(media_path)
    source = probe_media(media_path)
    duration = float((source.get("format") or {}).get("duration") or 0)
    if duration <= 0 or not any(x.get("codec_type") == "audio" for x in source.get("streams", [])):
        raise RuntimeError("ROOM_TONE_REQUIRES_FINISHED_AUDIO_TIMELINE")
    temp = media_path.with_name(media_path.stem + ".roomtone.tmp.mp4")
    temp.unlink(missing_ok=True)
    # Pink-noise peak amplitude 0.05 yields roughly -37 dBFS RMS after the
    # bandwidth filters: a low room floor that clears the strict -40 dB
    # digital-silence detector without competing with narration.
    graph = ("[0:a:0]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[program];"
             f"anoisesrc=color=pink:amplitude=0.05:sample_rate=48000:duration={duration:.3f},"
             "highpass=f=90,lowpass=f=9000,pan=stereo|c0=c0|c1=c0[tone];"
             "[program][tone]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.98[mix]")
    proc = run([exe("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-i", str(media_path),
                "-filter_complex", graph, "-map", "0:v:0", "-map", "[mix]", "-map_metadata", "0",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-t", f"{duration:.3f}",
                "-movflags", "+faststart", str(temp)], check=False, full=True)
    if proc.returncode or not temp.is_file() or temp.stat().st_size < 100_000:
        temp.unlink(missing_ok=True)
        raise RuntimeError("ROOM_TONE_RENDER_FAILED:" + (proc.stderr or "unknown ffmpeg error")[-500:])
    decoded = run([exe("ffmpeg"), "-hide_banner", "-v", "error", "-xerror", "-i", str(temp), "-f", "null", "-"],
                  check=False, full=True)
    if decoded.returncode:
        temp.unlink(missing_ok=True)
        raise RuntimeError("ROOM_TONE_DECODE_FAILED")
    os.replace(temp, media_path)
    return {"status": "pass", "source": "procedural_pink_room_tone", "target_dbfs": -37,
            "duration_seconds": round(duration, 3), "music_track_available": False}


def _edit_word_provider(vid, media_path, lines):
    """Reuse valid word alignment; do not trigger a new CPU transcription unless explicitly enabled."""
    if cut_scorer is None:
        return {"words": [], "quality": "caption_estimate", "note": "cut_scorer unavailable"}
    model_name = str(CFG.get("word_timestamp_model", CFG.get("whisper_model", "base.en")))
    language = str(CFG.get("whisper_language", "en"))
    cache_root = CACHE / "word_timestamps"
    cache_file = cache_root / f"{re.sub(r'[^A-Za-z0-9_-]', '_', str(vid))}.words.json"
    should_align = bool(CFG.get("word_timestamp_scoring_enabled", False) or CFG.get("edit_director_force_word_alignment", False))
    if not should_align:
        try:
            saved = json.loads(cache_file.read_text("utf-8"))
            stat = Path(media_path).stat()
            if (saved.get("source") == {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
                    and saved.get("model") == model_name and saved.get("language", "en") == language
                    and saved.get("words")):
                return saved
        except (OSError, json.JSONDecodeError, AttributeError): pass
        return {"words": [], "quality": "caption_estimate",
                "note": "no valid cached word alignment; caption-derived word spans preserve render-time budget"}
    try:
        return cut_scorer.get_word_timestamps(vid, media_path, cache_root, model_name=model_name, language=language,
            max_minutes=max(1.0, float(CFG.get("edit_word_alignment_max_minutes", CFG.get("word_timestamp_max_minutes", 45)))),
            fallback_lines=lines, ffprobe=exe("ffprobe"))
    except Exception as exc:
        log(f"edit director word timing fallback for {vid}:", str(exc)[:140])
        return {"words": [], "quality": "caption_estimate", "note": str(exc)[:140]}


def _prepare_edit_directive(items, kind, name):
    """One cached Edit Director request per output. Any failure degrades to the original edit."""
    if edit_director is None or entity_assets is None or fx_library is None or edit_compiler is None:
        if CFG.get("edit_director_enabled", True):
            log("Edit Director modules unavailable; preserving the original render:", str(_EDIT_LAYER_IMPORT_ERROR)[:160])
        return {"directive": {"beats": []}, "context": {"segments": [], "words": []}, "level": "off"}
    level = edit_director.level_for_format(CFG, "short" if kind == "short" else "long")
    if not CFG.get("edit_director_enabled", True) or level == "off":
        return {"directive": {"beats": []}, "context": {"segments": [], "words": []}, "level": "off"}
    style = fx_library.load_style(ROOT / "style.json")
    seed = edit_director.cache_key(items, kind, level, style) + PIPELINE_VERSION + json.dumps(
        {k: CFG.get(k) for k in ("edit_director_enabled", "entity_pullups_enabled", "lower_thirds_enabled",
          "animated_cards_enabled", "edit_entity_max_per_output", "edit_word_alignment_max_minutes",
          "edit_director_force_word_alignment", "entity_video_search_enabled", "entity_video_search_max_results",
          "entity_video_search_timeout_seconds", "edit_effects_enabled", "edit_sfx_enabled",
          "short_auto_visual_changes", "short_visual_change_interval_seconds", "short_loop_friendly_ending", "short_sfx_max_per_video", "edit_sfx_dir")},
        sort_keys=True, default=str)
    cache_key = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    cache_file = CACHE / "edit_director" / f"{cache_key}.json"
    if cache_file.is_file():
        try:
            saved = json.loads(cache_file.read_text("utf-8"))
            if isinstance(saved.get("directive"), dict) and isinstance(saved.get("context"), dict):
                log(f"Edit Director cache hit for {name} ({len(saved['directive'].get('beats', []))} beat(s))")
                saved["cache_key"] = cache_key
                return saved
        except (OSError, json.JSONDecodeError): pass
    visual_probe = None
    if editorial_vision is not None and editorial_vision.available():
        def visual_probe(path, start, end, profile):
            try:
                info = editorial_vision.assess_interval_visuals(path, start, end, profile, samples=5)
                # Add a compact face-position summary for the director; exact safety is rechecked on the rendered output.
                try:
                    face = editorial_vision.face_focus_for_interval(path, start, end, 640, 360, samples=5)
                    info["face_position"] = {k: face.get(k) for k in ("available", "detected", "face_samples", "face_center", "crop_x_fraction", "crop_y_fraction")}
                except Exception: pass
                return info
            except Exception: return {"available": False, "note": "visual probe failed"}
    try:
        context = edit_director.build_context(items, "short" if kind == "short" else "long", captions,
            media_path_fn=lambda vid: download(vid), visual_probe_fn=visual_probe, word_provider_fn=_edit_word_provider,
            max_words=max(500, min(4500, int(CFG.get("edit_director_max_words", 4500)))))
        prompt = edit_director.build_prompt(context, "short" if kind == "short" else "long", level, style)
        raw = ask(prompt, system=edit_director.SYSTEM_PROMPT, schema=getattr(edit_director, "EditDirective", None), retries=2)
        directive = edit_director.validate_directive(raw, context.get("words", []), context.get("segments", []),
            "short" if kind == "short" else "long", level=level, config=CFG)
        log(f"Edit Director planned {len(directive.get('beats', []))} beat(s), {directive.get('validated_entity_count', 0)} validated entity mention(s) for {name}")
    except Exception as exc:
        if any(i.get("minimum_real_visual_ratio") for i in items):raise RuntimeError("DOCUMENTARY_EDIT_DIRECTOR_REQUIRED") from exc
        # Advisory for the unchanged source-clipping path.
        log(f"Edit Director unavailable for {name}; rendering without new overlays:", str(exc)[:240])
        context, directive = {"segments": [], "words": [], "word_timing_note": "unavailable"}, {"beats": [], "kind": kind, "level": level}
    saved = {"directive": directive, "context": context, "level": level, "cache_key": cache_key,
             "created_at": datetime.datetime.now().isoformat(timespec="seconds")}
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    try: cache_file.write_text(json.dumps(saved, ensure_ascii=False), "utf-8")
    except OSError: pass
    try: atomic_write_text(RUN / f"{name}_edit_directive.json", json.dumps(saved, indent=2, ensure_ascii=False))
    except Exception: pass
    return saved


# PLAN_V3_RENDER_SEGMENT_MANIFEST_V1_BEGIN
import plan_v3_render_segment_manifest as _p3_render_segment_manifest
# PLAN_V3_SOURCE_TEXT_DISPOSITION_V1_2_IMPORT_BEGIN
import plan_v3_source_text_disposition as _p3_source_text_disposition
import story_motion_planner as _plan_v3_native_intent_planner
# PLAN_V3_SOURCE_TEXT_DISPOSITION_V1_2_IMPORT_END
# PLAN_V3_RENDER_SEGMENT_MANIFEST_V1_END

RENDER_QC_RESULTS = {}


def _run_render_qc_gate(path, kind):
    """Run strict independent QC after every fresh or reused render."""
    gate = ROOT / "qc_gate.py"
    if not gate.is_file():
        raise RuntimeError("QC_GATE_MISSING")
    cmd = [sys.executable, str(gate), str(Path(path).resolve())]
    if kind == "short": cmd.append("--short")
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    report = OUT / "qc_report.json"
    if proc.returncode:
        log("PIPELINE_STALLED_WARNING QC_GATE_FAILED:", (proc.stdout + "\n" + proc.stderr)[-1200:])
    result = {"status": "PASS" if proc.returncode == 0 else "FAIL",
            "exit_code": proc.returncode, "report": str(report),
            "stdout": proc.stdout[-3000:], "stderr": proc.stderr[-1500:]}
    RENDER_QC_RESULTS[str(Path(path).resolve())] = result
    return result


def render(items, kind, name):
    """Render from the fixed EDL; Phase-3 pacing changes only renderer-level joins/overlays."""
    longform_pacing_on = bool(kind == "long" and longform_pacing is not None
                              and longform_pacing.pacing_enabled(CFG, kind))
    transition_quality = bool(CFG.get("transition_quality_enabled", False) or
                              (longform_pacing_on and CFG.get("longform_chapter_breaths_enabled", True)))
    transition_config = dict(CFG)
    if longform_pacing_on:
        transition_config["join_audio_crossfade_seconds"] = max(0.02, min(0.08, float(CFG.get("longform_audio_crossfade_seconds", 0.04))))
        transition_config["transition_chapter_pause_seconds"] = max(0.08, min(0.30, float(CFG.get("longform_chapter_pause_seconds", 0.20))))
    podcast_spine = bool(CFG.get("ENABLE_RECIPE_GATES", False) and items
                         and all(it.get("k") == "clip" and it.get("montage_spine") is True for it in items))
    if CFG.get("ENABLE_CLAIM_LEDGER", False):
        from newsroom.format_producers import verify_source_visuals
        for source_item in items:
            verify_source_visuals(ROOT, source_item, CFG)
    if podcast_spine:
        from newsroom.format_producers import verify_montage_source
        for source_item in items:
            verify_montage_source(source_item, download(source_item["vid"]), root=ROOT)
    if podcast_spine:
        # The selected source conversation is the programme. Reference teasers,
        # narration cards and source resnapping must not rewrite this explicit EDL.
        items = [dict(it) for it in items]
    else:
        items = prepare_long_form_templates(items, kind, name)
    if not podcast_spine and CFG.get("natural_editing_enabled", False):
        items = prepare_natural_edit_items(items, kind, name)
    else:
        items = [dict(it) for it in items]  # immutable input copy; legacy output logic remains unchanged
    if CFG.get("story_beat_motion_enabled", False):
        if story_motion_planner is None:
            log("story-beat motion planner unavailable; keeping stable framing and suppressing legacy automatic zooms")
            items = [dict(it, story_motion={"events": [], "reason": "planner unavailable; fail closed to static framing", "version": 1})
                     if it.get("k") == "clip" else dict(it) for it in items]
        else:
            try:
                items, motion_counts = story_motion_planner.plan_items(items, kind, caption_provider=captions, config=CFG)
                log(f"Story-beat motion for {name}: {motion_counts.get('punch_in', 0)} punch-in(s), "
                    f"{motion_counts.get('snap_zoom', 0)} snap-zoom(s), {motion_counts.get('pull_back', 0)} context pull-back(s), "
                    f"{motion_counts.get('hold', 0)} stable hold(s)")
            except Exception as exc:
                log("story-beat motion planning failed; keeping stable framing and suppressing legacy automatic zooms:", str(exc)[:180])
                items = [dict(it, story_motion={"events": [], "reason": "planner exception; fail closed to static framing", "version": 1})
                         if it.get("k") == "clip" else dict(it) for it in items]
    claim_ledger_receipt = None
    claim_ledger_path = OUT / f"{name}_claims.json"
    if any(it.get("dossier_id") for it in items):
        from evidence_ledger import build_render_claims
        claim_ledger_receipt = build_render_claims(items, ROOT, claim_ledger_path)
    final = OUT / f"{name}.mp4"
    side = RUN / f"{name}_render.json"
    segment_manifest_path = OUT / f"{name}_segment_manifest.json"
    if final.exists() and side.exists():
        try:
            d = json.loads(side.read_text("utf-8"))
            probed = probe_media(final)
            actual = float((probed.get("format") or {}).get("duration") or 0)
            v = next((x for x in probed.get("streams", []) if x.get("codec_type") == "video"), None)
            a = next((x for x in probed.get("streams", []) if x.get("codec_type") == "audio"), None)
            expected = float(d.get("t", 0))
            tolerance = max(3.0, expected * 0.03)
            manifest_version_ok = d.get("version") == PIPELINE_VERSION
            plan_signature_ok = d.get("plan_signature") == render_plan_signature(items, kind)
            expected_hash = str(d.get("sha256") or "")
            hash_ok = bool(expected_hash) and sha256_file(final) == expected_hash
            master = d.get("audio_master") or {}
            master_ok = (not CFG.get("master_audio_normalization", True) and master.get("status") == "disabled") or master.get("status") == "pass"
            if (manifest_version_ok and plan_signature_ok and hash_ok and master_ok and _p3_render_segment_manifest.manifest_matches(segment_manifest_path, name, final, expected_hash)
                    and v and a and actual > 0 and expected > 0
                    and abs(actual - expected) <= tolerance):
                log(f"{final.name} hash/streams/duration/audio-master manifest verified; reusing it")
                _run_render_qc_gate(final, kind)
                return expected, [tuple(x) for x in d.get("marks", [])]
            log(f"cached render failed verification (version={manifest_version_ok}, plan={plan_signature_ok}, hash={hash_ok}, "
                f"audio_master={master_ok}, actual={actual:.2f}s, planned={expected:.2f}s); rebuilding")
        except Exception as exc:
            log(f"cached render is invalid; rebuilding {final.name}:", str(exc)[:240])
        final.unlink(missing_ok=True)
        side.unlink(missing_ok=True)
        segment_manifest_path.unlink(missing_ok=True)
    elif final.exists() or side.exists():
        # A file without its render manifest may be a partial/stale output: never mistake it for a finished render.
        final.unlink(missing_ok=True)
        side.unlink(missing_ok=True)
        segment_manifest_path.unlink(missing_ok=True)
    # Phase 1: the Edit Director runs between the fixed EDL and rendering. Its suggestions never alter EDL order.
    (OUT / f"{name}_image_credits.json").unlink(missing_ok=True)
    edit_state = _prepare_edit_directive(items, kind, name)
    if CFG.get("ENABLE_TACTILE_COMPOSITOR", False):
        from plan_v3_extensions import attach_directive
        edit_state = attach_directive(edit_state, items, CFG)
    if edit_compiler is not None and (CFG.get("story_assets_enabled", False) or CFG.get("ENABLE_CONTEXTUAL_CUTOUTS", False)):
        try:
            edit_state = edit_compiler.attach_story_assets(edit_state, items, dict(CFG))
        except Exception as exc:
            log("Story asset handoff unavailable:", type(exc).__name__)
    parts, marks, planned_t = [], [], 0.0
    part_items, part_durations = [], []
    outro_info = {"required": bool(kind == "long" and CFG.get("plan_v2_outro_required", False)),
                  "present": False, "duration_seconds": 0.0, "animated": False,
                  "audio_carry_verified": False, "template": None, "complete_final_thought": None}
    quality_visual_ledger = None
    if _documentary_quality_on():
        from documentary_quality import VisualLedger, verify_soundbite_row
        quality_visual_ledger = VisualLedger()
        for _quality_item in items:
            if _quality_item.get('audio_mode') == 'SOUNDBITE' and not verify_soundbite_row(_quality_item):
                raise RuntimeError('UNVERIFIED_OR_UNCLEARED_SOUNDBITE_BLOCKED')
    if _documentary_quality_on() and CFG.get('documentary_quality_require_soundbites', False) and kind == 'long':
        from documentary_quality import verify_soundbite_plan
        _soundbite_rows = [it for it in items if it.get('audio_mode') == 'SOUNDBITE']
        _soundbite_faults = verify_soundbite_plan(_soundbite_rows)
        if _soundbite_faults:
            raise RuntimeError('DOCUMENTARY_SOUNDBITE_GATE:' + ','.join(_soundbite_faults))
    pdir = RUN / f"parts_{name}"
    pdir.mkdir(parents=True, exist_ok=True)
    for i, it in enumerate(items):
        out = pdir / f"{i:03d}.mp4"
        if it.get("chapter"):
            marks.append((planned_t, it["chapter"]))
        if it["k"] == "intro":
            d = render_brand_intro(it, kind, out) if kind == "long" else 0.0
        elif it["k"] == "card":
            if it.get("template") == "end_card" and style_profile is not None and (
                    CFG.get("end_card_enabled", False) or CFG.get("plan_v2_outro_required", False)):
                try:
                    requested_seconds = float(CFG.get("end_card_seconds", 8.0))
                    outro_voice = None
                    if it.get('source_format')=='channel_outro' and it.get('narration') and CFG.get('ENABLE_CHANNEL_BRANDING',False):
                        outro_voice = speak(it['narration'], RUN / 'voiceovers' / (name+'_outro'), profile=kind)
                        if not outro_voice:raise ValueError('APPROVED_CHANNEL_OUTRO_NARRATION_REQUIRED')
                        requested_seconds=max(8.0,float(probe_media(outro_voice)['format']['duration'])+.25)
                    if kind == "long" and CFG.get("plan_v2_outro_required", False):
                        requested_seconds = max(8.0, requested_seconds)
                    card_info = style_profile.make_end_card(out, text=it.get("text", "THANKS FOR WATCHING"),
                        width=LAYOUT[kind][0], height=LAYOUT[kind][1], seconds=requested_seconds,
                        ffmpeg=exe("ffmpeg"), crf=int(CFG.get("encoder_crf", 18)),
                        **({"brand": {"cold_joburg": "Cold Joburg", "the_paper_trail": "The Paper Trail", "klippingsa": "KlippingSA"}[CFG.get("editorial_channel", "klippingsa")]}
                           if CFG.get("ENABLE_CHANNEL_BRANDING", False) else {}))
                    d = float(card_info.get("duration_seconds", 0))
                    if outro_voice:
                        from outro_narration import attach
                        outro_info.update(attach(out,outro_voice,ffmpeg=exe('ffmpeg'),ffprobe=exe('ffprobe')))
                    if it.get("template") == "end_card" and kind == "long":
                        outro_info.update({"present": True, "duration_seconds": d,
                            "animated": card_info.get("template") in {"klippingsa_animated_end_card", "channel_animated_end_card"},
                            "template": card_info.get("template"),
                            "render_warning": card_info.get("warning") or card_info.get("animation_error")})
                except Exception as exc:
                    log("fixed end-card template failed; falling back to legacy card:", str(exc)[:160])
                    d = card(it["text"], kind, out, bg=card_bg_ref(items, i))
                    if it.get("template") == "end_card" and kind == "long":
                        outro_info.update({"present": True, "duration_seconds": d, "animated": False,
                                           "template": "legacy_card_fallback", "render_warning": str(exc)[:180]})
            else:
                d = card(it["text"], kind, out, bg=card_bg_ref(items, i))
        elif it["k"] == "voiceover":
            d = render_voiceover(it, kind, out, f"{name}_{i}", usage_ledger=quality_visual_ledger)
        else:
            if podcast_spine:
                from newsroom.format_producers import verify_montage_source
                verify_montage_source(it, download(it["vid"]), root=ROOT)
            previous_item = items[i - 1] if i > 0 else {}
            next_item = items[i + 1] if i + 1 < len(items) else {}
            continuity_in = bool(transition_quality and transition_planner is not None
                                 and transition_planner.is_safe_continuous_source_join(previous_item, it, CFG))
            continuity_out = bool(transition_quality and transition_planner is not None
                                  and transition_planner.is_safe_continuous_source_join(it, next_item, CFG))
            if podcast_spine:
                # Preserve the verified sentence boundaries selected for this
                # source-only montage, without leaking the next sentence.
                continuity_in = continuity_out = True
            max_tail_seconds = effective_clip_tail_seconds(name, kind, it, it.get("max_tail_seconds"))
            if (transition_quality and transition_planner is not None
                    and transition_planner.is_explicit_chapter_change(it, next_item, kind)):
                diag = it.get("cut_diagnostics") or {}
                if diag.get("quality") == "word_aligned" and diag.get("sentence_complete") is not False and not diag.get("cut_inside_word"):
                    chapter_tail = max(0.65, min(1.25, float(CFG.get("transition_chapter_tail_max_seconds", 0.75))))
                    max_tail_seconds = min(float(max_tail_seconds), chapter_tail) if max_tail_seconds is not None else chapter_tail
            d = cut(it["vid"], it["s"], it["e"], kind, out, f"{name}_{i}",
                    reaction=it.get("reaction"), effect=it.get("effect"),
                    overlay_text=it.get("overlay_text", ""), overlay_style=it.get("overlay_style", "standard"),
                    overlay_seconds=it.get("overlay_seconds", 2.2),
                    overlay_start_seconds=it.get("overlay_start_seconds"),
                    max_tail_seconds=max_tail_seconds,
                    importance=it.get("importance", 5), visual_purpose=it.get("role", ""),
                    subscribe_overlay=bool(it.get("subscribe_overlay", False) and CFG.get("subscribe_overlay_enabled", False)),
                    continuity_in=continuity_in, continuity_out=continuity_out,
                    story_motion=_plan_v3_native_intent_planner._plan_v3_native_intent_apply_v1_5(it.get("story_motion"), it, locals().get('overlay_events'), locals().get('items'), locals().get('join_specs'), locals().get('part_durations')))
        if d and out.exists() and out.stat().st_size > 10_000:
            parts.append(out)
            part_items.append(dict(it))
            try:
                actual_part_duration = smooth_renderer.media_duration(out, exe("ffprobe")) if smooth_renderer is not None else float(d)
            except Exception:
                actual_part_duration = float(d)
            part_durations.append(actual_part_duration)
            planned_t += actual_part_duration
        else:
            log(f"{kind} EDL item {i + 1} ({it.get('k')}) did not render; it will not be concatenated")
    source_format_output = bool(CFG.get("ENABLE_CLAIM_LEDGER", False) and items
                                and all(it.get("source_format") for it in items))
    montage_output = bool(CFG.get("ENABLE_RECIPE_GATES", False) and items
                          and all(it.get("k") == "clip" and it.get("montage_spine") is True for it in items))
    if (source_format_output or montage_output) and len(parts) != len(items):
        raise RuntimeError("source format lost a required source/narration segment")
    min_parts = 1 if kind == "short" or source_format_output or montage_output else 3
    if len(parts) < min_parts:
        raise RuntimeError(f"{kind}: only {len(parts)} usable parts rendered; need at least {min_parts}")

    lst = RUN / f"{name}_list.txt"
    # FFconcat paths use single-quote escaping to tolerate apostrophes in folder names.
    def ffconcat_quote(path):
        return path.resolve().as_posix().replace("'", "'\\''")
    lst.write_text("".join(f"file '{ffconcat_quote(p)}'\n" for p in parts), "utf-8")
    temp_final = final.with_name(final.stem + ".rendering.mp4")
    temp_final.unlink(missing_ok=True)
    smooth_enabled = bool(((CFG.get("natural_editing_enabled", False) and CFG.get("smooth_rendering_enabled", False))
                           or transition_quality) and smooth_renderer is not None)
    join_specs = (transition_planner.plan_transitions(part_items, kind=kind, config=transition_config, enabled=transition_quality)
                  if transition_planner is not None else [])
    if transition_quality and join_specs:
        breath_count = sum(1 for spec in join_specs if spec.get("mode") == "chapter_breath")
        continuous_count = sum(1 for spec in join_specs if spec.get("mode") == "continuous_source")
        flagged_count = sum(1 for spec in join_specs if spec.get("review_flags"))
        log(f"transition plan for {name}: {breath_count} chapter breath(s), {continuous_count} same-source joins, {flagged_count} boundary review flag(s)")
    smooth_info = None
    good = False
    actual_t = 0.0
    copy = None
    if smooth_enabled:
        try:
            smooth_info = smooth_renderer.concat_with_audio_crossfades(
                parts, temp_final, ffmpeg=exe("ffmpeg"), ffprobe=exe("ffprobe"),
                crf=int(CFG.get("encoder_crf", 18)), preset=str(CFG.get("encoder_preset", "fast")),
                threads=int(CFG.get("ffmpeg_threads_per_render", 2)),
                crossfade_seconds=float(transition_config.get("join_audio_crossfade_seconds", 0.05)),
                edge_fade_seconds=(0.04 if longform_pacing_on else float(CFG.get("clip_edge_fade_seconds", 0.05))), join_specs=join_specs)
            data = probe_media(temp_final)
            streams = data.get("streams", [])
            actual_t = float((data.get("format") or {}).get("duration") or 0)
            good = (any(x.get("codec_type") == "video" for x in streams) and
                    any(x.get("codec_type") == "audio" for x in streams) and actual_t > 0)
            if good:
                decoded = run([exe("ffmpeg"), "-hide_banner", "-xerror", "-v", "error", "-i", temp_final, "-f", "null", "-"],
                              check=False, full=True)
                good = decoded.returncode == 0
            if not good:
                log("smooth concat output failed stream/decode validation")
        except Exception as exc:
            log("smooth rendering failed; retrying the legacy normalized concat path:", str(exc)[:260])
            smooth_enabled = False
            temp_final.unlink(missing_ok=True)
    if not smooth_enabled:
        copy = run([exe("ffmpeg"), "-y", "-hide_banner", "-f", "concat", "-safe", "0", "-i", lst,
                    "-c", "copy", "-movflags", "+faststart", temp_final], check=False, full=True)
    if not smooth_enabled and copy is not None and copy.returncode == 0 and temp_final.exists():
        try:
            data = probe_media(temp_final)
            streams = data.get("streams", [])
            has_v = any(x.get("codec_type") == "video" for x in streams)
            has_a = any(x.get("codec_type") == "audio" for x in streams)
            actual_t = float((data.get("format") or {}).get("duration") or 0)
            good = has_v and has_a and actual_t > 0 and abs(actual_t - planned_t) <= max(3.0, planned_t * 0.03)
            if good:
                decoded = run([exe("ffmpeg"), "-hide_banner", "-xerror", "-v", "error", "-i", temp_final, "-f", "null", "-"],
                              check=False, full=True)
                if decoded.returncode != 0 or re.search(r"(error while decoding|corrupt input packet|moov atom not found)", decoded.stderr or "", re.I):
                    good = False
                    log("stream-copy result failed full decode verification; will re-encode")
        except Exception as exc:
            log("stream-copy concat verification failed:", str(exc)[:180])
    if not good and not smooth_enabled:
        log(f"{kind} stream-copy concat failed validation; retrying with a normalized re-encode")
        temp_final.unlink(missing_ok=True)
        fallback = run([exe("ffmpeg"), "-y", "-hide_banner", "-f", "concat", "-safe", "0", "-i", lst,
                        "-vf", "fps=30,format=yuv420p", "-af", "aresample=async=1:first_pts=0",
                        *enc(), "-movflags", "+faststart", temp_final], check=False, full=True)
        if fallback.returncode != 0 or not temp_final.exists():
            temp_final.unlink(missing_ok=True)
            raise RuntimeError("concat and normalized re-encode both failed: " + (fallback.stderr or copy.stderr or "unknown error")[-800:])
        data = probe_media(temp_final)
        streams = data.get("streams", [])
        actual_t = float((data.get("format") or {}).get("duration") or 0)
        if not any(x.get("codec_type") == "video" for x in streams) or not any(x.get("codec_type") == "audio" for x in streams):
            temp_final.unlink(missing_ok=True)
            raise RuntimeError("normalized concat output is missing essential media streams")
        if actual_t <= 0 or abs(actual_t - planned_t) > max(3.0, planned_t * 0.03):
            temp_final.unlink(missing_ok=True)
            raise RuntimeError(f"normalized concat duration mismatch: actual {actual_t:.2f}s, expected {planned_t:.2f}s")
        decoded = run([exe("ffmpeg"), "-hide_banner", "-xerror", "-v", "error", "-i", temp_final, "-f", "null", "-"],
                      check=False, full=True)
        if decoded.returncode != 0 or re.search(r"(error while decoding|corrupt input packet|moov atom not found)", decoded.stderr or "", re.I):
            temp_final.unlink(missing_ok=True)
            raise RuntimeError("normalized concat output failed full decode verification: " + (decoded.stderr or "unknown decode error")[-600:])
    join_records, gemini_results, retry_count = [], [], 0
    if smooth_enabled and smooth_info:
        # Rendered visual/audio review: Gemini only scores the clip sample; all fixes remain deterministic.
        try:
            parts, part_items, part_durations, smooth_info, join_records, gemini_results, retry_count = _run_gemini_join_retry_loop(
                temp_final, parts, part_items, part_durations, name, kind, smooth_info, join_specs=join_specs)
            join_specs = list((smooth_info or {}).get("join_specs", join_specs) or join_specs)
            data = probe_media(temp_final); streams = data.get("streams", [])
            actual_t = float((data.get("format") or {}).get("duration") or 0)
            if not any(x.get("codec_type") == "video" for x in streams) or not any(x.get("codec_type") == "audio" for x in streams):
                raise RuntimeError("join-reviewed render lost an essential media stream")
        except Exception as exc:
            log("Gemini join-review loop unavailable; retaining code-reviewed render:", str(exc)[:260])
            join_records = _render_join_records(name, parts, part_items, part_durations,
                float((smooth_info or {}).get("crossfade_seconds", CFG.get("join_audio_crossfade_seconds", 0.05))) if smooth_info else 0.0,
                join_specs=join_specs)
    elif len(parts) > 1 and CFG.get("natural_editing_enabled", False) and CFG.get("join_scoring_enabled", False):
        join_records = _render_join_records(name, parts, part_items, part_durations, 0.0, join_specs=join_specs)

    if edit_telemetry is not None and CFG.get("join_logging_enabled", False):
        gemini_by_id = {r.get("join_id"): r for r in gemini_results}
        dropped_ids = {str(x.get("mid") or x.get("vid") or x.get("k")) for x in items}
        for rec in join_records:
            gr = gemini_by_id.get(rec.get("join_id"), {})
            edit_telemetry.log_join(LOGS / "edit_joins.jsonl", video_id=name,
                clip_a=rec.get("clip_a_id"), clip_b=rec.get("clip_b_id"), factor_scores=rec.get("factor_scores", {}),
                code_score=rec.get("code_score"), gemini_score=gr.get("overall"),
                final_decision="kept_after_join_review" if gr.get("review_status") == "reviewed" else "kept_code_review",
                retry_count=retry_count, issues=list(rec.get("issues", [])) + ([gr.get("issue")] if gr.get("issue") and gr.get("issue") != "none" else []),
                human_feedback=None, metadata={"output_kind": kind, "gemini": gr})

    edit_overlay_info = {"status": "disabled", "applied": 0, "skipped": 0, "credits": []}
    short_effect_info = {"status": "disabled", "planned_effects": 0, "planned_sfx": 0, "types": []}
    longform_pacing_info = {"status": "disabled", "director_effects": 0, "chapter_cards": 0, "pattern_interrupts": 0, "sfx_events": []}
    longform_sfx_events = []
    longform_sfx_info = {"status": "disabled", "applied": 0}
    short_sfx_info = {"status": "disabled", "applied": 0}
    reveal_sfx_info = {"status": "disabled", "planned": 0, "applied": 0}
    short_visual_events, short_sfx_events = [], []
    # Phase 2 is deliberately Shorts-only. It consumes the already-cached Phase-1 directive;
    # it does not make a second Gemini call or change any selected clip/narration.
    try:
        if (kind == "short" and shorts_effects is not None and edit_compiler is not None and fx_library is not None
                and shorts_effects.shorts_effects_enabled(edit_state.get("level", "off"), dict(CFG))):
            short_style = fx_library.load_style(ROOT / "style.json")
            short_visual_events, short_sfx_events, short_effect_info = shorts_effects.build_short_effect_events(
                edit_state["directive"], edit_state["context"], part_items, part_durations,
                join_specs if smooth_enabled else [], root=ROOT, run_name=name, config=dict(CFG), style=short_style,
                fx_library_module=fx_library, edit_compiler_module=edit_compiler)
            short_effect_info["status"] = "planned"
            log(f"Shorts FX plan for {name}: visuals={len(short_visual_events)}, SFX={len(short_sfx_events)}")
        elif kind == "short" and shorts_effects is not None and shorts_effects.shorts_effects_enabled(edit_state.get("level", "off"), dict(CFG)):
            log("Shorts FX skipped: director/compiler unavailable or no validated directive; original render retained")
    except Exception as exc:
        short_visual_events, short_sfx_events = [], []
        short_effect_info = {"status": "fallback", "planned_effects": 0, "planned_sfx": 0, "reason": str(exc)[:220]}
        log("Shorts FX planning failed safely; retaining original edit:", str(exc)[:220])

    try:
        have_base_graphics = bool(CFG.get("entity_pullups_enabled", True) or CFG.get("lower_thirds_enabled", True)
                                  or CFG.get("animated_cards_enabled", True))
        have_shorts_graphics = bool(kind == "short" and short_visual_events)
        have_story_assets = bool((CFG.get("story_assets_enabled", False) or CFG.get("ENABLE_CONTEXTUAL_CUTOUTS", False))
                                 and edit_state.get("directive", {}).get("story_assets"))
        have_story_assets = have_story_assets or bool(CFG.get("ENABLE_TACTILE_COMPOSITOR", False)
                                                     and edit_state.get("directive", {}).get("tactile_effects"))
        have_longform_pacing = bool(kind == "long" and longform_pacing_on
                                    and edit_state.get("level", "off") != "off")
        if (edit_compiler is not None and ((edit_state.get("directive", {}).get("beats") and have_base_graphics)
                or have_shorts_graphics or have_longform_pacing or have_story_assets)):
            edit_style = fx_library.load_style(ROOT / "style.json") if fx_library is not None else {}
            overlay_config = dict(CFG)
            overlay_config["entity_video_ytdlp_exe"] = exe("yt-dlp")
            if not smooth_enabled:
                overlay_config["join_audio_crossfade_seconds"] = 0.0
            overlay_join_specs = join_specs if smooth_enabled else []
            overlay_events = []
            if (have_base_graphics and edit_state.get("directive", {}).get("beats")) or have_story_assets:
                base_events, _unused_credits = edit_compiler.events_from_directive(
                    edit_state["directive"], edit_state["context"], part_items, part_durations, overlay_join_specs,
                    root=ROOT, run_name=name, kind="short" if kind == "short" else "long", config=overlay_config,
                    style=edit_style, entity_assets_module=entity_assets, fx_library_module=fx_library,
                    media_path_fn=lambda vid: download(vid), ffmpeg=exe("ffmpeg"))
                overlay_events.extend(base_events)
            if kind == "short":
                overlay_events.extend(short_visual_events)
            if (kind == "long" and longform_pacing is not None and edit_state.get("level", "off") != "off"
                    and longform_pacing.pacing_enabled(CFG, kind)):
                try:
                    long_events, longform_pacing_info = longform_pacing.build_longform_events(
                        edit_state.get("directive", {}), edit_state.get("context", {}), part_items, part_durations,
                        overlay_join_specs, list(overlay_events), root=ROOT, run_name=name, config=dict(CFG),
                        style=edit_style, fx_library_module=fx_library, edit_compiler_module=edit_compiler,
                        assembled_video=temp_final, editorial_vision_module=editorial_vision)
                    overlay_events.extend(long_events)
                    longform_sfx_events = list(longform_pacing_info.get("sfx_events", []))
                    log(f"Long-form pacing for {name}: director={longform_pacing_info.get('director_effects', 0)}, "
                        f"chapters={longform_pacing_info.get('chapter_cards', 0)}, interrupts={longform_pacing_info.get('pattern_interrupts', 0)}, "
                        f"sfx={len(longform_sfx_events)}")
                except Exception as pacing_exc:
                    longform_pacing_info = {"status": "fallback", "reason": str(pacing_exc)[:220],
                        "director_effects": 0, "chapter_cards": 0, "pattern_interrupts": 0}
                    log("Long-form pacing planning failed safely; preserving existing edit:", str(pacing_exc)[:220])
            # PLAN V3 VISUAL ADAPTER INTEGRATION V1 -- development-side candidate dispatch
            _plan_v3_visual_candidate_count = sum(
                1 for _plan_v3_item in overlay_events
                if isinstance(_plan_v3_item, dict) and "plan_v3_candidate" in _plan_v3_item
            )
            if _plan_v3_visual_candidate_count:
                try:
                    _plan_v3_pathlib = __import__("pathlib", fromlist=["Path"])
                    _plan_v3_importlib = __import__("importlib.util", fromlist=["spec_from_file_location"])
                    _plan_v3_adapter_path = _plan_v3_pathlib.Path(ROOT) / "work" / "experiments" / "plan_v3_editing_director" / "tools" / "plan_v3_visual_overlay_adapter_v1.py"
                    _plan_v3_spec = _plan_v3_importlib.spec_from_file_location("plan_v3_visual_overlay_adapter_runtime", str(_plan_v3_adapter_path))
                    if _plan_v3_spec is None or _plan_v3_spec.loader is None:
                        raise RuntimeError("visual adapter module loader unavailable")
                    _plan_v3_adapter = _plan_v3_importlib.module_from_spec(_plan_v3_spec)
                    _plan_v3_spec.loader.exec_module(_plan_v3_adapter)
                    _plan_v3_subprocess = __import__("subprocess")
                    _plan_v3_probe = _plan_v3_subprocess.run(
                        [exe("ffprobe"), "-v", "error", "-show_entries", "format=duration",
                         "-of", "default=noprint_wrappers=1:nokey=1", str(temp_final)],
                        capture_output=True, text=True, timeout=12, check=False,
                    )
                    if _plan_v3_probe.returncode != 0 or not str(_plan_v3_probe.stdout).strip():
                        raise RuntimeError("actual output duration probe failed")
                    _plan_v3_output_duration_s = float(str(_plan_v3_probe.stdout).strip())
                    _plan_v3_legacy_visual_events_before_adapter = _planv3_copy.deepcopy(overlay_events)
                    _plan_v3_bridge = _plan_v3_adapter.adapt_legacy_overlay_candidates(
                        overlay_events, output_duration_s=_plan_v3_output_duration_s, render_kind=kind
                    )
                    if _plan_v3_bridge.get("status") != "PASS_VISUAL_OVERLAY_ADAPTER_WIRED":
                        raise RuntimeError("visual adapter returned an unexpected bridge status")
                    overlay_events = _plan_v3_bridge["events"]
                    log("Plan V3 camera adapter mapped " + str(_plan_v3_bridge.get("adapted_candidate_count", 0))
                        + " warranted camera candidate(s) for " + str(kind)
                        + "; actual_duration_s=" + format(_plan_v3_output_duration_s, ".3f"))
                except Exception as _plan_v3_adapter_error:
                    # Roll back to the legacy snapshot if anything fails after the bridge assignment.
                    try:
                        overlay_events = _plan_v3_legacy_visual_events_before_adapter
                    except NameError:
                        # Probe can fail before the snapshot exists; in that case legacy events are untouched.
                        pass
                    log("Plan V3 camera adapter blocked; preserving legacy visual events: "
                        + str(_plan_v3_adapter_error)[:180])
            edit_overlay_info = edit_compiler.overlay_events(temp_final, overlay_events, ffmpeg=exe("ffmpeg"),
                ffprobe=exe("ffprobe"), kind="short" if kind == "short" else "long",
                crf=int(CFG.get("encoder_crf", 18)), preset=str(CFG.get("encoder_preset", "veryfast")), log_fn=log)
            if edit_overlay_info.get("credits"):
                atomic_write_text(OUT / f"{name}_image_credits.json", json.dumps(edit_overlay_info["credits"], indent=2, ensure_ascii=False))
            log(f"Edit Director graphics for {name}: applied={edit_overlay_info.get('applied', 0)}, skipped={edit_overlay_info.get('skipped', 0)}, status={edit_overlay_info.get('status')}")
    except Exception as exc:
        edit_overlay_info = {"status": "fallback", "applied": 0, "skipped": 0, "reason": str(exc)[:220], "credits": []}
        log("Edit Director overlay stage failed; retaining the video without these overlays:", str(exc)[:220])

    # PLAN_V3_LIVE_AUDIO_ADAPTER_V2_BEGIN
    _plan_v3_live_audio_rows = []
    _plan_v3_live_audio_audit = {}
    try:
        _plan_v3_output_id = str(name)
        if __import__("re").fullmatch(r"[A-Za-z0-9_-]{1,128}", _plan_v3_output_id):
            _plan_v3_manifest_path = OUT / (_plan_v3_output_id + "_plan_v3_audio_events.json")
            _plan_v3_edl_path = OUT / (_plan_v3_output_id + "_plan_v3_edl.json")
            _plan_v3_has_sidecar_input = _plan_v3_manifest_path.is_file() or _plan_v3_edl_path.is_file()
            _plan_v3_source_rows = short_sfx_events if kind == "short" else longform_sfx_events if kind == "long" else []
            if _plan_v3_has_sidecar_input or _plan_v3_source_rows:
                import importlib.util as _plan_v3_import_util
                _plan_v3_adapter_path = ROOT / "work" / "experiments" / "plan_v3_editing_director" / "tools" / "plan_v3_live_sfx_adapter.py"
                _plan_v3_spec = _plan_v3_import_util.spec_from_file_location("_plan_v3_live_sfx_adapter", str(_plan_v3_adapter_path))
                if _plan_v3_spec is None or _plan_v3_spec.loader is None:
                    raise RuntimeError("Plan V3 live audio adapter could not be loaded")
                _plan_v3_adapter = _plan_v3_import_util.module_from_spec(_plan_v3_spec)
                _plan_v3_spec.loader.exec_module(_plan_v3_adapter)
                if _plan_v3_manifest_path.is_file():
                    _plan_v3_live_audio_rows, _plan_v3_live_audio_audit = _plan_v3_adapter.load_live_audio_rows(
                        _plan_v3_manifest_path, project_root=ROOT, expected_output_id=_plan_v3_output_id,
                        media_path=temp_final, ffprobe=exe("ffprobe"))
                    if kind == "short":
                        short_sfx_events = list(short_sfx_events or []) + _plan_v3_live_audio_rows
                    elif kind == "long":
                        longform_sfx_events = list(longform_sfx_events or []) + _plan_v3_live_audio_rows
                elif _plan_v3_edl_path.is_file():
                    _plan_v3_live_audio_rows, _plan_v3_live_audio_audit = _plan_v3_adapter.load_plan_v3_edl_rows(
                        _plan_v3_edl_path, project_root=ROOT, expected_output_id=_plan_v3_output_id,
                        media_path=temp_final, ffprobe=exe("ffprobe"))
                    if kind == "short":
                        short_sfx_events = list(short_sfx_events or []) + _plan_v3_live_audio_rows
                    elif kind == "long":
                        longform_sfx_events = list(longform_sfx_events or []) + _plan_v3_live_audio_rows
                else:
                    _plan_v3_contract = _plan_v3_adapter._load_timebase_contract(ROOT)
                    _plan_v3_allowlist = getattr(_plan_v3_contract, "SFX_ASSET_TYPES", frozenset())
                    _plan_v3_has_supported_legacy_cues = any(
                        isinstance(_row, dict) and isinstance(_row.get("type"), str) and _row.get("type") in _plan_v3_allowlist
                        for _row in _plan_v3_source_rows
                    )
                    if _plan_v3_has_supported_legacy_cues:
                        _plan_v3_actual_duration = _plan_v3_adapter._actual_duration(temp_final, exe("ffprobe"))
                        _plan_v3_normalized_rows, _plan_v3_live_audio_audit = _plan_v3_adapter.normalize_legacy_sfx_rows(
                            _plan_v3_source_rows, kind=kind, output_duration_s=_plan_v3_actual_duration,
                            contract_module=_plan_v3_contract)
                        if kind == "short":
                            short_sfx_events = _plan_v3_normalized_rows
                        elif kind == "long":
                            longform_sfx_events = _plan_v3_normalized_rows
                        _plan_v3_live_audio_rows = [r for r in _plan_v3_normalized_rows if isinstance(r, dict) and isinstance(r.get("type"), str) and r.get("type") in _plan_v3_allowlist]
                        log("Plan V3 timebase bridge validated existing " + kind + " SFX cues: normalized=" + str(_plan_v3_live_audio_audit.get("normalized_supported_rows", 0)) + "; passthrough=" + str(_plan_v3_live_audio_audit.get("legacy_passthrough_rows", 0)))
                    else:
                        log("Plan V3 timebase bridge found no registered legacy SFX types; legacy cue rows unchanged for " + _plan_v3_output_id)
                if _plan_v3_has_sidecar_input and _plan_v3_live_audio_rows:
                    log("Plan V3 live audio events accepted for " + _plan_v3_output_id + ": " + str(len(_plan_v3_live_audio_rows)) + "; ids=" + ",".join(_plan_v3_live_audio_audit.get("event_ids", [])))
                _plan_v3_skipped_audio = _plan_v3_live_audio_audit.get("unsupported_audio_sounds_skipped", [])
                if _plan_v3_skipped_audio:
                    log("Plan V3 EDL skipped unsupported SFX types without aliases:", str(_plan_v3_skipped_audio[:12]))
    except Exception as _plan_v3_live_audio_exc:
        log("Plan V3 audio/timebase input rejected; complete legacy SFX plan preserved:", str(_plan_v3_live_audio_exc)[:220])
    # PLAN_V3_LIVE_AUDIO_ADAPTER_V2_END
    if (kind == "short" and edit_state.get("level", "off") != "off"
            and CFG.get("edit_sfx_enabled", True) and short_sfx_events and shorts_effects is not None):
        short_sfx_info = shorts_effects.apply_sfx_mix(temp_final, short_sfx_events, root=ROOT,
            cache_dir=CACHE / "sfx", ffmpeg=exe("ffmpeg"), ffprobe=exe("ffprobe"), config=dict(CFG), log_fn=log)
        log(f"Shorts SFX mix for {name}: status={short_sfx_info.get('status')}, applied={short_sfx_info.get('applied', 0)}")
    elif kind == "short" and edit_state.get("level", "off") != "off" and CFG.get("edit_sfx_enabled", True):
        short_sfx_info = {"status": "skipped", "applied": 0, "reason": "no safe SFX events"}
    elif (kind == "long" and longform_pacing_on and edit_state.get("level", "off") != "off"
            and CFG.get("longform_sfx_enabled", True) and CFG.get("edit_sfx_enabled", True)
            and longform_sfx_events and shorts_effects is not None):
        long_sfx_config = dict(CFG)
        long_sfx_config["short_sfx_max_per_video"] = max(0, min(30, int(CFG.get("longform_sfx_max_per_video", 18))))
        longform_sfx_info = shorts_effects.apply_sfx_mix(temp_final, longform_sfx_events, root=ROOT,
            cache_dir=CACHE / "sfx", ffmpeg=exe("ffmpeg"), ffprobe=exe("ffprobe"), config=long_sfx_config, log_fn=log)
        log(f"Long-form SFX mix for {name}: status={longform_sfx_info.get('status')}, applied={longform_sfx_info.get('applied', 0)}")
    elif kind == "long" and longform_pacing_on and CFG.get("longform_sfx_enabled", True):
        longform_sfx_info = {"status": "skipped", "applied": 0, "reason": "no safe word-aligned SFX events"}

    if CFG.get("reveal_sfx_enabled", True) and shorts_effects is not None:
        try:
            reveal_events=_visual_reveal_sfx_events(parts,part_durations,join_specs if smooth_enabled else [])
            reveal_sfx_info={"status":"planned" if reveal_events else "skipped",
                             "planned":len(reveal_events),"applied":0,
                             "relative_to_voice_db":-20,"events":reveal_events}
            if reveal_events:
                mixed=shorts_effects.apply_sfx_mix(temp_final,reveal_events,root=ROOT,
                    cache_dir=CACHE/"sfx",ffmpeg=exe("ffmpeg"),ffprobe=exe("ffprobe"),
                    config={**dict(CFG),"short_sfx_max_per_video":30,"qa_sfx_loudness_enabled":False,
                            "sfx_mix_gain":0.62,"sfx_duck_ratio":1.0},log_fn=log)
                reveal_sfx_info.update(mixed)
                reveal_sfx_info["planned"]=len(reveal_events)
                log(f"visual reveal ticks for {name}: planned={len(reveal_events)}, applied={mixed.get('applied',0)}")
        except Exception as exc:
            reveal_sfx_info={"status":"fallback","planned":0,"applied":0,"reason":str(exc)[:220]}
            log("visual reveal ticks skipped safely:",str(exc)[:220])

    music_info = mix_background_music(temp_final, kind, name)
    room_tone_info = mix_low_room_tone(temp_final)
    outro_info["audio_carry_verified"] = bool(kind == "long" and outro_info.get("present")
        and ((music_info.get("status") == "pass" and music_info.get("track")) or outro_info.get('narration_audio_verified') is True))
    # Record whether the source transcript for the final programme item ends as a complete sentence.
    if kind == "long":
        final_program_item = next((it for it in reversed(part_items) if it.get('narration') or it.get("k") == "clip" and it.get("template") != "end_card"), None)
        final_text = str((final_program_item or {}).get('narration') or (final_program_item or {}).get("transcript_excerpt") or (final_program_item or {}).get("text") or "").strip()
        if final_text and editorial_formats is not None and hasattr(editorial_formats, "teaser_sentence_ends"):
            outro_info["complete_final_thought"] = editorial_formats.teaser_sentence_ends(final_text)
        elif final_text:
            outro_info["complete_final_thought"] = bool(re.search(r"[.!?][\"'’”\)\]\}]*\s*$", final_text)) and not re.search(r"(?:\.{3,}|…+)\s*$", final_text)
        else:
            outro_info["complete_final_thought"] = None
    if _documentary_quality_on() and kind == 'long':
        from documentary_quality import output_fade_filters
        _quality_vf, _quality_af, _quality_total = output_fade_filters(
            float(probe_media(temp_final)['format']['duration']))
        _quality_tail = temp_final.with_name(temp_final.stem + '.quality_tail.mp4')
        _quality_tail.unlink(missing_ok=True)
        _tail_result = run([exe('ffmpeg'), '-y', '-hide_banner', '-i', str(temp_final),
             '-vf', _quality_vf, '-af', _quality_af, '-t', f'{_quality_total:.3f}',
             *enc(), '-movflags', '+faststart', str(_quality_tail)], check=False, full=True)
        if _tail_result.returncode or not _quality_tail.is_file():
            raise RuntimeError('QUALITY_OUTRO_RENDER_FAILED:' + str(_tail_result.stderr or '')[-400:])
        _tail_decoded = run([exe('ffmpeg'), '-hide_banner', '-xerror', '-v', 'error',
             '-i', str(_quality_tail), '-f', 'null', '-'], check=False, full=True)
        if _tail_decoded.returncode:
            raise RuntimeError('QUALITY_OUTRO_FULL_DECODE_FAILED')
        os.replace(_quality_tail, temp_final)
        planned_t += 1.0
        room_tone_info = mix_low_room_tone(temp_final)
    master_info = master_audio_track(temp_final, kind=kind)
    # Re-probe after mastering: this is the media that will actually be published privately.
    mastered_probe = probe_media(temp_final)
    actual_t = float((mastered_probe.get("format") or {}).get("duration") or 0)
    os.replace(temp_final, final)
    if smooth_enabled and part_durations:
        xf = float((smooth_info or {}).get("crossfade_seconds", CFG.get("join_audio_crossfade_seconds", 0.05)))
        planned_t = (transition_planner.expected_timeline_duration(part_durations, join_specs)
                     if transition_planner is not None and join_specs else
                     max(0.0, sum(part_durations) - xf * max(0, len(part_durations) - 1)))
        # Recompute chapter marks because an automatic retry may drop a weaker part.
        marks = []
        t_cursor = 0.0
        for j, item in enumerate(part_items):
            if transition_planner is not None and join_specs:
                t_cursor = transition_planner.cumulative_part_start(part_durations, join_specs, j)
            if item.get("chapter"):
                marks.append((round(t_cursor, 3), item["chapter"]))
            if j < len(part_durations) - 1 and not (transition_planner is not None and join_specs):
                t_cursor += max(0.0, part_durations[j] - xf)
            elif j == len(part_durations) - 1:
                t_cursor += part_durations[j]
    if _documentary_quality_on() and kind == 'long':
        planned_t += 1.0 if smooth_enabled else 0.0
    log(f"rendered {final.name} (planned {planned_t:.1f}s, actual {actual_t:.1f}s, {len(parts)} parts)")
    profile_stats = None
    if style_profile is not None and CFG.get("natural_editing_enabled", False) and CFG.get("style_profile_enabled", False):
        try:
            style_shots = list(part_durations)
            if smooth_enabled and style_shots:
                if transition_planner is not None and join_specs:
                    for i, spec in enumerate(join_specs[:len(style_shots)-1]):
                        if spec.get("mode") == "chapter_breath":
                            style_shots[i] += float(spec.get("pause_seconds", 0.0))
                        else:
                            style_shots[i] = max(0.0, style_shots[i] - float(spec.get("crossfade_seconds", 0.0)))
                else:
                    xf = float((smooth_info or {}).get("crossfade_seconds", CFG.get("join_audio_crossfade_seconds", 0.05)))
                    style_shots = [max(0.0, d - xf) if i < len(style_shots)-1 else d for i, d in enumerate(style_shots)]
            hook_secs = 0.0
            for it, d in zip(part_items, style_shots):
                if it.get("hook_teaser"):
                    hook_secs += float(d)
                elif hook_secs > 0:
                    break
            profile_stats = style_profile.profile_video(final, shot_durations=style_shots, hook_seconds=hook_secs,
                profile=kind, ffmpeg=exe("ffmpeg"), target_avg_shot=float(CFG.get("style_target_avg_shot_seconds", 26.8)),
                min_avg_shot=float(CFG.get("style_min_avg_shot_seconds", 15.0)),
                target_hook_min=float(CFG.get("style_target_hook_min_seconds", 15.0)),
                target_hook_max=float(CFG.get("style_target_hook_max_seconds", 25.0)),
                target_lufs=float(CFG.get("smooth_master_loudness_lufs", -12.0) if smooth_enabled else CFG.get("master_loudness_lufs", -14.0)))
            profile_path = OUT / f"{name}_style_profile.json"
            atomic_write_text(profile_path, json.dumps(profile_stats, indent=2, ensure_ascii=False))
            if profile_stats.get("warnings"):
                log(f"style profile warnings for {final.name}:", "; ".join(profile_stats["warnings"]))
            if edit_telemetry is not None and CFG.get("join_logging_enabled", False):
                edit_telemetry.log_video(LOGS / "video_stats.jsonl", video_id=name, stats=profile_stats, output_path=final, human_feedback=None)
        except Exception as exc:
            log("style profile measurement unavailable:", str(exc)[:200])
    final_hash = sha256_file(final)
    segment_manifest = _p3_render_segment_manifest.build_manifest(
        name=name, kind=kind, pipeline_version=PIPELINE_VERSION, output_file_name=final.name,
        output_sha256=final_hash, part_items=part_items, part_durations=part_durations,
        final_duration_s=actual_t, planned_duration_s=planned_t, smooth_enabled=smooth_enabled,
        smooth_info=smooth_info, join_specs=join_specs, transition_planner=transition_planner, config=dict(CFG))
    _p3_render_segment_manifest.write_json_atomic(segment_manifest_path, segment_manifest)
    logo_evidence_path = OUT / f"{name}_adaptive_logo_evidence_intake.json"
    logo_evidence_intake = _p3_render_segment_manifest.build_logo_evidence_intake(segment_manifest)
    _p3_render_segment_manifest.write_json_atomic(logo_evidence_path, logo_evidence_intake)
    atomic_write_text(side, json.dumps({"version": PIPELINE_VERSION, "plan_signature": render_plan_signature(items, kind),
                                        "t": planned_t, "actual_t": actual_t, "marks": marks, "parts": len(parts),
                                        "audio_master": master_info, "smooth_rendering": smooth_info,
                                        "join_records": join_records, "gemini_join_reviews": gemini_results,
                                        "join_retry_count": retry_count, "style_profile": profile_stats,
                                        "background_music": music_info, "room_tone": room_tone_info,
                                        "visual_reveal_sfx": reveal_sfx_info, "transition_plan": join_specs,
                                        "claims_ledger": ({"path": claim_ledger_path.name,
                                            "status": claim_ledger_receipt.get("status"),
                                            "claim_ids": claim_ledger_receipt.get("claim_ids")}
                                            if claim_ledger_receipt else None),
                                        "edit_director": {"level": edit_state.get("level", "off"),
                                            "cache_key": edit_state.get("cache_key"), "beats": len(edit_state.get("directive", {}).get("beats", []))},
                                        "edit_overlays": edit_overlay_info,
                                        "shorts_effects": short_effect_info,
                                        "shorts_sfx": short_sfx_info,
                                        "longform_sfx": longform_sfx_info,
                                        "longform_pacing": longform_pacing_info,
                                        "outro": outro_info,
                                        "segment_manifest": {"schema_version": 1, "path": segment_manifest_path.name,
                                            "sha256": sha256_file(segment_manifest_path), "status": segment_manifest.get("status")},
                                        "logo_evidence_intake": {"path": logo_evidence_path.name,
                                            "sha256": sha256_file(logo_evidence_path), "status": logo_evidence_intake.get("status")},
                                        "sha256": final_hash}, indent=2, ensure_ascii=False))
    _run_render_qc_gate(final, kind)
    return planned_t, marks


def _thumbnail_source_frame(vid, timestamp, out_path):
    """Extract a source frame for thumbnail construction without re-encoding a video."""
    src = download(vid)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    proc = run([exe("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, float(timestamp)):.3f}",
                "-i", str(src), "-frames:v", "1", "-q:v", "2", str(out_path)], check=False, full=True)
    if proc.returncode != 0 or not out_path.is_file() or out_path.stat().st_size < 1024:
        raise RuntimeError("could not extract a usable frame for thumbnail")
    return out_path


def thumbnail(vid, t, text, out, secondary_vid=None, secondary_t=0.0):
    """Create a clean, distinct 1280x720 thumbnail; legacy FFmpeg fallback if Pillow is absent."""
    out = Path(out)
    frame_root = ROOT / "work" / "thumb_frames"
    frame_key = hashlib.sha1(f"{out.stem}:{vid}:{t}:{secondary_vid}:{secondary_t}".encode("utf-8")).hexdigest()[:14]
    primary_frame = _thumbnail_source_frame(vid, t, frame_root / f"{frame_key}_a.jpg")
    secondary_frame = None
    if secondary_vid and str(secondary_vid) != str(vid):
        try:
            secondary_frame = _thumbnail_source_frame(secondary_vid, secondary_t, frame_root / f"{frame_key}_b.jpg")
        except Exception as exc:
            log("secondary thumbnail frame unavailable; using one source frame:", str(exc)[:140])
    primary_focus = (0.5, 0.5)
    secondary_focus = (0.5, 0.5)
    if CFG.get("face_aware_punch_ins", True) and editorial_vision is not None:
        try:
            src = download(vid)
            face = editorial_vision.face_center_at(src, t)
            if face.get("detected"):
                primary_focus = (float(face.get("center_x", 0.5)), float(face.get("center_y", 0.5)))
        except Exception as exc:
            log("primary face-aware thumbnail framing unavailable:", str(exc)[:120])
        if secondary_vid and secondary_frame:
            try:
                src2 = download(secondary_vid)
                face2 = editorial_vision.face_center_at(src2, secondary_t)
                if face2.get("detected"):
                    secondary_focus = (float(face2.get("center_x", 0.5)), float(face2.get("center_y", 0.5)))
            except Exception:
                pass
    if thumbnail_engine is not None:
        report = thumbnail_engine.compose_thumbnail(primary_frame, out, text,
            secondary_path=secondary_frame, primary_focus=primary_focus, secondary_focus=secondary_focus,
            max_words=int(CFG.get("thumbnail_max_words", 4)))
        atomic_write_text(out.with_suffix(".json"), json.dumps(report, indent=2, ensure_ascii=False))
        log(f"thumbnail composed: {out.name}, headline={report.get('headline')!r}, layout={report.get('layout')}")
        return out
    # Fallback keeps the headline brief and readable even on a minimal install.
    headline = " ".join(re.sub(r"[^A-Za-z0-9 '?!-]", " ", str(text or "THE FULL STORY")).split()[:4]).upper()
    if not headline:
        headline = "THE FULL STORY"
    textfile = frame_root / f"{frame_key}.txt"
    textfile.write_text(headline, "utf-8")
    vf = ("scale=1280:720:force_original_aspect_ratio=increase:flags=lanczos,crop=1280:720,"
          "drawbox=x=0:y=500:w=iw:h=220:color=black@0.78:t=fill,"
          f"drawtext={fontarg()}textfile='{str(textfile).replace(chr(92), '/')}' :fontsize=68:fontcolor=white:borderw=2:bordercolor=black:"
          "x=70:y=550:fix_bounds=1")
    run([exe("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-i", str(primary_frame), "-frames:v", "1", "-vf", vf, "-q:v", "2", str(out)])
    return out


def chapters(marks):
    ch = [(0, "Intro")]
    for t, label in marks:
        if t - ch[-1][0] >= 12:
            ch.append((t, label))
    return "\n".join(f"{ts(t)} {l}" for t, l in ch) if len(ch) >= 3 else ""


def clean(s, n):
    return re.sub(r"[<>]", "", s)[:n]


def metadata(plan, kind, marks):
    sc = plan["script"]
    credits = "\n".join(f"- {v['title']} ({v['channel']}): https://youtu.be/{v['id']}" for v in plan["sources"])
    body = clean(sc[f"description_{kind}"], 400)
    if kind == "long" and chapters(marks):
        body += "\n\n" + chapters(marks)
    body += ("\n\nSource credits are provided for traceability and do not imply permission to reuse material. "
             "Check applicable rights, licences and platform requirements before public release. Sources:\n" + credits)
    if kind == "short":
        body += "\n\n#Shorts"
    tags, total = [], 0
    for tg in sc["tags"]:
        tg = clean(tg, 30)
        if total + len(tg) < 450:
            tags.append(tg)
            total += len(tg) + 1
    return {"title": clean(sc[f"title_{kind}"], 100), "description": body[:4900], "tags": tags}


def metadata_for_output(plan, spec, marks):
    """Build per-output YouTube metadata without assuming there are only long/short outputs."""
    title = clean(str(spec.get("title") or plan.get("topic") or "Video"), 100)
    description = clean(str(spec.get("description") or ""), 4600)
    if spec.get("profile") == "long" and chapters(marks):
        description += "\n\nChapters:\n" + chapters(marks)
    tags, total = [], 0
    for tg in spec.get("tags") or plan.get("script", {}).get("tags", []):
        tg = clean(str(tg), 30)
        if tg and total + len(tg) < 450:
            tags.append(tg); total += len(tg) + 1
    if spec.get("profile") == "short" and "#Shorts" not in description:
        description += "\n\n#Shorts"
    return {"title": title, "description": description[:4900], "tags": tags,
            "tier": int(spec.get("tier", 3)), "label": spec.get("label", spec.get("id", "output")),
            "profile": spec.get("profile", "long"), "target_seconds": spec.get("target_seconds"),
            "research_urls": spec.get("research_urls", []), "voiceover": bool(spec.get("voiceover", False)),
            "thumbnail": bool(spec.get("thumbnail", False))}


# ------------------------------------------------------------------ 5. orchestrate
def probe_media(path):
    """Return ffprobe JSON for a media file or raise an actionable integrity error."""
    path = Path(path)
    if not path.exists():
        raise RuntimeError(f"render is missing: {path}")
    if path.stat().st_size < 100_000:
        raise RuntimeError(f"render is implausibly small ({path.stat().st_size} bytes): {path}")
    r = run([exe("ffprobe"), "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
            check=False, full=True)
    if r.returncode:
        raise RuntimeError("ffprobe could not read the render: " + (r.stderr or "unknown ffprobe error")[-500:])
    try:
        data = json.loads(r.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("ffprobe returned invalid JSON for the render") from exc
    streams = data.get("streams") or []
    if not streams:
        raise RuntimeError("render contains no readable media streams")
    return data


def _fraction(value):
    try:
        a, b = str(value).split("/", 1)
        return float(a) / float(b) if float(b) else 0.0
    except (ValueError, ZeroDivisionError, AttributeError):
        return 0.0


def _frame_shape_diagnostics(width, height, kind):
    """Return aspect-ratio metadata and a non-blocking orientation warning.

    Short outputs are expected to be portrait 9:16; long outputs are expected
    to be landscape 16:9. This is warning-only because legacy fixtures and
    intentionally alternate formats can still be valid media.
    """
    try:
        w, h = int(width), int(height)
    except (TypeError, ValueError):
        return {"aspect_ratio": None, "frame_orientation": "unknown",
                "aspect_ratio_expected": "9:16" if kind == "short" else ("16:9" if kind == "long" else None),
                "aspect_ratio_ok": None}, None
    if w <= 0 or h <= 0:
        return {"aspect_ratio": None, "frame_orientation": "unknown",
                "aspect_ratio_expected": "9:16" if kind == "short" else ("16:9" if kind == "long" else None),
                "aspect_ratio_ok": None}, None
    ratio = w / h
    orientation = "portrait" if ratio < 0.95 else ("landscape" if ratio > 1.05 else "square")
    expected = "9:16" if kind == "short" else ("16:9" if kind == "long" else None)
    ok = (0.52 <= ratio <= 0.60) if kind == "short" else ((1.55 <= ratio <= 1.90) if kind == "long" else None)
    warning = None
    if kind == "short" and not ok:
        warning = f"short output aspect ratio is {w}:{h} ({ratio:.3f}); expected portrait 9:16 (about 0.563)"
    elif kind == "long" and not ok:
        warning = f"long output aspect ratio is {w}:{h} ({ratio:.3f}); expected landscape 16:9 (about 1.778)"
    return {"aspect_ratio": round(ratio, 4), "frame_orientation": orientation,
            "aspect_ratio_expected": expected,
            "aspect_ratio_ok": (bool(ok) if ok is not None else None)}, warning


def _caption_visibility_warning(visual, captions_enabled=True, minimum_samples=8):
    """Return a manual-review warning when caption heuristics see no caption-like text."""
    if not captions_enabled or not isinstance(visual, dict) or not visual.get("available"):
        return None
    subs = visual.get("embedded_subtitles") or {}
    try:
        sampled = int(subs.get("sampled_frames") or 0)
    except (TypeError, ValueError):
        sampled = 0
    if sampled < int(minimum_samples):
        return None
    if not subs.get("likely_present"):
        return ("burned captions were not confidently detected by the lower-frame heuristic; "
                "inspect the contact sheet manually (heuristic only, not a definite failure)")
    return None


def _qa_manifest_for_video(path):
    """Locate this render's side manifest; standalone QA remains supported without one."""
    path = Path(path)
    candidates = [RUN / f"{path.stem}_render.json", ROOT / "run" / f"{path.stem}_render.json",
                  path.with_name(path.stem + "_render.json")]
    for candidate in candidates:
        try:
            if candidate.is_file():
                data = json.loads(candidate.read_text("utf-8"))
                if isinstance(data, dict): return data
        except (OSError, json.JSONDecodeError):
            continue
    return {}


def _qa_overlay_rect_at_time(event, timestamp):
    """Approximate the overlay's eased slide position using the same constants as edit_compiler."""
    try:
        x, y, w, h = [float(v) for v in event["placement_rect"][:4]]
        fw = float(event.get("frame_width", 0))
        start, end = float(event["start"]), float(event["end"])
        side = str(event.get("placement_name", event.get("placement", "left")))
        slide_in = max(0.12, min(0.45, float(event.get("slide_in_seconds", 0.20))))
        slide_out = max(0.12, min(0.35, float(event.get("slide_out_seconds", 0.22))))
    except (KeyError, TypeError, ValueError):
        return None
    if fw <= 0 or w <= 0 or h <= 0 or end <= start:
        return None
    target = x
    offscreen = -w if side in {"left", "lower_third"} else fw
    if timestamp < start + slide_in:
        p = max(0.0, min(1.0, (timestamp - start) / slide_in))
        eased = 1.0 + 2.70158*(p-1.0)**3 + 1.70158*(p-1.0)**2
        x = offscreen + (target-offscreen)*eased
    elif timestamp > end - slide_out:
        p = max(0.0, min(1.0, (timestamp - (end-slide_out))/slide_out))
        eased = 1.0 - (1.0-p)**3
        x = target + (offscreen-target)*eased
    return (int(round(x)), int(round(y)), int(round(w)), int(round(h)))


def _collect_editing_qa(path, duration, manifest=None):
    """Summarize applied graphics, sampled graphic/face collisions and SFX balance metadata."""
    manifest = manifest if isinstance(manifest, dict) else _qa_manifest_for_video(path)
    overlay_info = manifest.get("edit_overlays") if isinstance(manifest.get("edit_overlays"), dict) else {}
    raw_events = overlay_info.get("events", []) if isinstance(overlay_info, dict) else []
    events = [e for e in raw_events if isinstance(e, dict) and _qa_number(e.get("start")) and _qa_number(e.get("end"))]
    minutes = max(0.0, float(duration or 0.0)) / 60.0
    available = bool(manifest)
    effects_metrics = {
        "available": available,
        "applied_visual_events": len(events) if available else None,
        "visual_events_per_minute": round(len(events)/minutes, 3) if available and minutes > 0 else (0.0 if available else None),
        "source": "render_manifest.edit_overlays.events" if available else "render manifest not available",
    }

    graphic_events = [e for e in events if isinstance(e.get("placement_rect"), (list, tuple)) and len(e.get("placement_rect", [])) >= 4]
    face_check = {"available": False, "status": "unavailable", "events_checked": 0, "frames_sampled": 0,
                  "overlap_count": 0, "details": [],
                  "method": "OpenCV Haar face boxes sampled from the final output every 0.5s; overlay slide position approximated from its render manifest"}
    if available and not graphic_events:
        face_check.update({"available": True, "status": "not_applicable", "reason": "No graphic overlays with recorded placement rectangles"})
    elif available and graphic_events and edit_compiler is not None and Path(path).is_file():
        max_events = max(1, min(16, int(CFG.get("qa_face_overlap_max_events", 8))))
        selected = sorted(graphic_events, key=lambda e: float(e.get("start", 0)))[:max_events]
        detector_failed = False
        for event in selected:
            start = max(0.0, float(event.get("start", 0)))
            end = min(float(duration or 0), float(event.get("end", 0)))
            if end <= start:
                continue
            sampled = edit_compiler.sample_face_boxes(path, start, end, interval=0.5)
            if not sampled.get("available"):
                detector_failed = True
                face_check["reason"] = "OpenCV/face cascade unavailable for at least one sampled event"
                break
            times = sampled.get("sample_times") or [round(start + i*0.5, 3) for i in range(len(sampled.get("samples", [])))]
            face_check["frames_sampled"] += min(len(times), len(sampled.get("samples", [])))
            face_check["events_checked"] += 1
            for t, boxes in zip(times, sampled.get("samples", [])):
                rect = _qa_overlay_rect_at_time(event, float(t))
                if rect is None:
                    continue
                for face in boxes:
                    try:
                        collision = edit_compiler.intersects(rect, face, margin=0.10)
                    except Exception:
                        collision = False
                    if collision:
                        face_check["overlap_count"] += 1
                        if len(face_check["details"]) < 30:
                            face_check["details"].append({"event": str(event.get("label", event.get("type", "graphic"))[:100]),
                                "time": round(float(t), 3), "overlay_rect": list(rect), "face_rect": list(face)})
        if not detector_failed and face_check["events_checked"]:
            face_check.update({"available": True, "status": "pass" if face_check["overlap_count"] == 0 else "review"})
        elif detector_failed:
            face_check["available"] = False
        else:
            face_check["reason"] = "No overlay event could be sampled"

    sfx_info = manifest.get("longform_sfx") if isinstance(manifest.get("longform_sfx"), dict) else {}
    if not sfx_info:
        sfx_info = manifest.get("shorts_sfx") if isinstance(manifest.get("shorts_sfx"), dict) else {}
    balance = sfx_info.get("loudness_balance") if isinstance(sfx_info.get("loudness_balance"), dict) else {}
    sfx_metric = {"available": bool(balance.get("available")), "status": "measured" if balance.get("available") else "unavailable",
        "program_audio_lufs": balance.get("program_audio_lufs"),
        "sfx_reference_lufs_after_gain": balance.get("sfx_reference_lufs_after_gain"),
        "sfx_minus_program_lufs": balance.get("sfx_minus_program_lufs"),
        "method": balance.get("method"),
        "reason": balance.get("reason") or ("No successful SFX mix was recorded" if not balance else None)}
    if available and not sfx_info and not balance:
        sfx_metric.update({"status": "not_applicable", "reason": "No SFX mix was recorded for this output"})
    return {"visual_effect_metrics": effects_metrics, "face_overlap_check": face_check,
            "sfx_vs_speech_loudness": sfx_metric}


def _qa_number(value):
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


def _write_qa_artifacts_impl(path, q):
    path = Path(path)
    try:
        report_path = path.with_name(path.stem + "_qa.json")
        report_path.write_text(json.dumps(q, indent=2, ensure_ascii=False), "utf-8")
    except OSError as exc:
        log("could not write per-video QA JSON:", str(exc)[:180])
    try:
        csv_f = LOGS / "quality.csv"
        fields = ["when", "file", "kind", "seconds", "size_mb", "width", "height", "fps", "audio_codec",
                  "aspect_ratio", "frame_orientation", "aspect_ratio_ok", "video_codec", "lufs", "true_peak_dbfs", "lra_lu", "silent_pct", "black_segments",
                  "scene_changes", "avg_shot_s", "face_detection_rate_pct", "embedded_subtitles_pct",
                  "duplicate_shot_pairs", "contact_sheets", "visual_events_applied", "visual_events_per_minute",
                  "face_overlap_events_checked", "face_overlap_frames_sampled", "face_overlap_count",
                  "sfx_program_lufs", "sfx_reference_lufs", "sfx_minus_program_lufs",
                  "technical_score", "status", "warnings", "critical_failures"]
        row = {"when": datetime.datetime.now().isoformat(timespec="seconds"), "file": str(path.name),
               "kind": q.get("kind"), "seconds": q.get("seconds"), "size_mb": q.get("size_mb"),
               "width": q.get("width"), "height": q.get("height"), "fps": q.get("fps"),
               "aspect_ratio": q.get("aspect_ratio"), "frame_orientation": q.get("frame_orientation"),
               "aspect_ratio_ok": q.get("aspect_ratio_ok"),
               "audio_codec": q.get("audio_codec"), "video_codec": q.get("video_codec"), "lufs": q.get("lufs"),
               "true_peak_dbfs": q.get("true_peak_dbfs"), "lra_lu": q.get("lra_lu"),
               "silent_pct": q.get("silent_pct"), "black_segments": q.get("black_segments"),
               "scene_changes": q.get("scene_changes"), "avg_shot_s": q.get("avg_shot_s"),
               "face_detection_rate_pct": ((q.get("visual_analysis") or {}).get("face_detection") or {}).get("detection_rate_pct"),
               "embedded_subtitles_pct": ((q.get("visual_analysis") or {}).get("embedded_subtitles") or {}).get("presence_pct"),
               "duplicate_shot_pairs": len((q.get("visual_analysis") or {}).get("potential_duplicate_shots") or []),
               "contact_sheets": " | ".join((q.get("visual_analysis") or {}).get("contact_sheets") or []),
               "visual_events_applied": (q.get("visual_effect_metrics") or {}).get("applied_visual_events"),
               "visual_events_per_minute": (q.get("visual_effect_metrics") or {}).get("visual_events_per_minute"),
               "face_overlap_events_checked": (q.get("face_overlap_check") or {}).get("events_checked"),
               "face_overlap_frames_sampled": (q.get("face_overlap_check") or {}).get("frames_sampled"),
               "face_overlap_count": (q.get("face_overlap_check") or {}).get("overlap_count"),
               "sfx_program_lufs": (q.get("sfx_vs_speech_loudness") or {}).get("program_audio_lufs"),
               "sfx_reference_lufs": (q.get("sfx_vs_speech_loudness") or {}).get("sfx_reference_lufs_after_gain"),
               "sfx_minus_program_lufs": (q.get("sfx_vs_speech_loudness") or {}).get("sfx_minus_program_lufs"),
               "technical_score": q.get("technical_score"), "status": q.get("status"),
               "warnings": " | ".join(q.get("flags", [])),
               "critical_failures": " | ".join(q.get("critical_failures", []))}
        new = not csv_f.exists()
        if not new:
            try:
                with open(csv_f, "r", newline="", encoding="utf-8") as old_fh:
                    existing_fields = next(csv.reader(old_fh), [])
                if existing_fields != fields:
                    legacy = csv_f.with_name(f"quality_legacy_{datetime.datetime.now():%Y%m%d_%H%M%S}.csv")
                    os.replace(csv_f, legacy)
                    log(f"quality history schema changed; prior history preserved at {legacy.name}")
                    new = True
            except (OSError, csv.Error) as exc:
                log("could not inspect quality.csv schema; appending may be skipped:", str(exc)[:160])
                return
        with open(csv_f, "a", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=fields)
            if new:
                writer.writeheader()
            writer.writerow(row)
    except (OSError, csv.Error, ValueError) as exc:
        log("could not write quality history row:", str(exc)[:160])


def _write_qa_artifacts(path, q):
    with _QUALITY_CSV_LOCK:
        return _write_qa_artifacts_impl(path, q)


def qa_report(path, kind, expected_seconds=None, full_decode=True, render_verified=False):
    """Audit a rendered file. Integrity must be verified here or by the immediately preceding render/master step."""
    path = Path(path)
    q = {"file": path.name, "kind": kind, "size_mb": round(path.stat().st_size / (1024 * 1024), 2) if path.exists() else 0,
         "seconds": None, "width": None, "height": None, "aspect_ratio": None,
         "frame_orientation": "unknown", "aspect_ratio_expected": "9:16" if kind == "short" else ("16:9" if kind == "long" else None),
         "aspect_ratio_ok": None, "fps": None, "video_codec": None, "audio_codec": None,
         "lufs": None, "true_peak_dbfs": None, "lra_lu": None,
         "audio_target_lufs": _plan_v2_audio_targets(kind)["target_lufs"],
         "audio_target_lufs_min": _plan_v2_audio_targets(kind)["lufs_min"],
         "audio_target_lufs_max": _plan_v2_audio_targets(kind)["lufs_max"],
         "audio_target_true_peak_db": _plan_v2_audio_targets(kind)["true_peak_ceiling_db"],
         "silent_pct": None, "long_silence_segments": [], "ui_dominant_sections": [],
         "black_segments": None, "scene_changes": None, "avg_shot_s": None,
         "expected_seconds": round(float(expected_seconds), 2) if expected_seconds is not None else None,
         "duration_delta_s": None, "full_decode_checked": False,
         "prior_render_full_decode_verified": bool(render_verified),
         "flags": [], "critical_failures": [], "visual_effect_metrics": {"available": False},
         "face_overlap_check": {"available": False, "status": "unavailable", "overlap_count": 0},
         "sfx_vs_speech_loudness": {"available": False, "status": "unavailable"},
         "technical_score": 0, "status": "critical_failure"}
    try:
        data = probe_media(path)
    except Exception as exc:
        q["critical_failures"].append(str(exc))
        _write_qa_artifacts(path, q)
        log(f"CRITICAL QA {kind}: {exc}")
        return q

    streams = data.get("streams") or []
    video = next((x for x in streams if x.get("codec_type") == "video"), None)
    audio = next((x for x in streams if x.get("codec_type") == "audio"), None)
    fmt = data.get("format") or {}
    try:
        duration = float(fmt.get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0.0
    if duration <= 0:
        duration = max([float(x.get("duration") or 0) for x in streams] or [0])
    q["seconds"] = round(duration, 2)
    if video:
        q["width"], q["height"] = video.get("width"), video.get("height")
        shape_data, shape_warning = _frame_shape_diagnostics(q["width"], q["height"], kind)
        q.update(shape_data)
        if shape_warning:
            q["flags"].append(shape_warning)
        q["video_codec"] = video.get("codec_name")
        q["fps"] = round(_fraction(video.get("avg_frame_rate")), 3)
    if audio:
        q["audio_codec"] = audio.get("codec_name")
    try:
        edit_qa = _collect_editing_qa(path, duration, _qa_manifest_for_video(path))
        q.update(edit_qa)
        face_check = q.get("face_overlap_check") or {}
        if int(face_check.get("overlap_count") or 0) > 0:
            q["flags"].append(f"sampled face/graphic overlap detected in {face_check.get('overlap_count')} frame(s); inspect overlay placements")
    except Exception as exc:
        q["flags"].append("editing QA metrics unavailable: " + str(exc)[:160])
    if not video:
        q["critical_failures"].append("missing video stream")
    if not audio:
        q["critical_failures"].append("missing audio stream")
    if duration < 3:
        q["critical_failures"].append(f"render duration is too short ({duration:.2f}s)")
    if video and (not q["width"] or not q["height"] or q["width"] < 320 or q["height"] < 320):
        q["critical_failures"].append("video dimensions are missing or implausibly small")
    if video and q["fps"] and not 10 <= q["fps"] <= 120:
        q["critical_failures"].append(f"frame rate is outside the supported range ({q['fps']} fps)")
    if kind == "short" and duration > 60.5:
        q["critical_failures"].append(f"short output exceeds 60 seconds ({duration:.2f}s)")
    if expected_seconds is not None and duration > 0:
        delta = abs(duration - float(expected_seconds))
        q["duration_delta_s"] = round(delta, 2)
        tolerance = max(3.0, float(expected_seconds) * 0.03)
        if delta > tolerance:
            q["critical_failures"].append(
                f"actual duration differs from the edit plan by {delta:.1f}s (tolerance {tolerance:.1f}s)")

    # Full decode is done for standalone QA/upload. Immediately after our own render, the
    # master stage already performs a full decode, so avoid a redundant third video decode.
    if video and audio:
        if full_decode:
            r = run([exe("ffmpeg"), "-hide_banner", "-nostats", "-i", str(path),
                     "-map", "0:v:0", "-map", "0:a:0", "-vf",
                     "blackdetect=d=0.10:pix_th=0.10,select='gt(scene,0.12)',showinfo",
                     "-af", "ebur128=peak=true,silencedetect=noise=-45dB:d=0.8", "-f", "null", "-"],
                    check=False, full=True)
            err = r.stderr or ""
            if r.returncode != 0:
                q["critical_failures"].append("full media decode/analysis failed: " + (err[-500:].strip() or f"exit {r.returncode}"))
            elif re.search(r"(error while decoding|corrupt input packet|moov atom not found|invalid data found when processing input)", err, re.I):
                q["critical_failures"].append("decoder reported corrupt or invalid media data; inspect the FFmpeg report")
            else:
                q["full_decode_checked"] = True
            summary = err[err.rfind("Summary:"):] if "Summary:" in err else err
        else:
            # Rendered outputs still receive a fresh full audio analysis; visual keyframe
            # sampling is run separately below. Non-render-verified callers are upload-blocked.
            r = run([exe("ffmpeg"), "-hide_banner", "-nostats", "-i", str(path), "-map", "0:a:0",
                     "-af", "ebur128=peak=true,silencedetect=noise=-45dB:d=0.8", "-f", "null", "-"],
                    check=False, full=True)
            err = r.stderr or ""
            if r.returncode != 0:
                q["critical_failures"].append("audio measurement failed: " + (err[-500:].strip() or f"exit {r.returncode}"))
            summary = err[err.rfind("Summary:"):] if "Summary:" in err else err
        lm = re.search(r"I:\s+(-?[\d.]+)\s+LUFS", summary)
        if lm:
            q["lufs"] = float(lm.group(1))
        pm = re.search(r"Peak:\s+(-?[\d.]+)\s+dBFS", summary)
        if pm:
            q["true_peak_dbfs"] = float(pm.group(1))
        lr = re.search(r"LRA:\s+([\d.]+)\s+LU", summary)
        if lr:
            q["lra_lu"] = float(lr.group(1))
        silent = sum(float(x) for x in re.findall(r"silence_duration:\s*([\d.]+)", err))
        q["silent_pct"] = round(min(100.0, 100 * silent / max(duration, 1)), 1)
        try:
            critical_silence_pct = max(50.0, min(100.0, float(CFG.get("qa_critical_silent_pct_threshold", 85.0))))
        except (TypeError, ValueError):
            critical_silence_pct = 85.0
        if q["silent_pct"] >= critical_silence_pct:
            q["critical_failures"].append(
                f"audio is near-silent for {q['silent_pct']:.1f}% of runtime "
                f"(critical threshold {critical_silence_pct:.1f}%)")
        silence_segments = parse_silence_intervals(err, duration=duration, offset=0.0)
        silence_threshold = max(1.5, float(CFG.get("qa_flag_long_silence_seconds", 2.5)))
        q["long_silence_segments"] = [x for x in silence_segments if float(x.get("duration", 0)) >= silence_threshold][:200]
        q["black_segments"] = len(re.findall(r"black_start:\s*([\d.]+)", err))
        scenes = len(re.findall(r"pts_time:\s*([\d.]+)", err))
        q["scene_changes"] = scenes
        q["avg_shot_s"] = round(duration / max(scenes + 1, 1), 2)

    # Optional visual intelligence: independent from technical media integrity, so uncertainty only warns.
    if CFG.get("visual_analysis", True) and editorial_vision is not None and path.exists():
        try:
            # When the Shorts caption-collision gate is enabled, sparse keyframe-only
            # sampling is insufficient for a blocking decision. Force interval sampling
            # for the short so brief text-heavy inserts cannot slip between keyframes.
            requested_scan_mode = str(CFG.get("visual_scan_mode", "keyframes"))
            effective_scan_mode = ("full" if kind == "short"
                                   and CFG.get("qa_block_caption_text_collisions", False)
                                   else requested_scan_mode)
            visual = editorial_vision.analyze_video(
                path, kind=kind, sample_interval=float(CFG.get("visual_sample_interval_seconds", 0.75)),
                make_contact_sheet=bool(CFG.get("make_contact_sheets", True)),
                max_contact_frames=int(CFG.get("contact_sheet_max_frames", 48)), ffmpeg_bin=exe("ffmpeg"),
                scan_mode=effective_scan_mode)
            q["visual_analysis"] = visual
            caption_warning = _caption_visibility_warning(
                visual, captions_enabled=bool(CFG.get("burn_captions", True)),
                minimum_samples=int(CFG.get("qa_caption_min_visual_samples", 8)))
            if caption_warning:
                q["flags"].append(caption_warning)
            if visual.get("available"):
                q["scene_changes"] = visual.get("scene_cut_count")
                q["avg_shot_s"] = visual.get("average_shot_seconds")
                dupes = visual.get("potential_duplicate_shots") or []
                sub = visual.get("embedded_subtitles") or {}
                q["ui_dominant_sections"] = visual.get("ui_dominant_sections") or []
                if q["ui_dominant_sections"]:
                    flags = q["flags"]
                    first_ui = q["ui_dominant_sections"][0]
                    flags.append(f"UI-heavy/static-screen footage suspected near {first_ui.get('start', '?')}s; inspect visual QA timestamps")
                if dupes:
                    flags = q["flags"]
                    flags.append(f"{len(dupes)} potential repeated-shot pair(s) detected; inspect contact sheets/timestamps")
                collision_times = sub.get("collision_timestamps") or []
                collision_pct = float(sub.get("multiple_text_bands_pct") or 0)
                collision_method = str(sub.get("collision_method") or "")
                multi_band_times = sub.get("multiple_text_band_timestamps") or []
                # Generic bright-band counting is not evidence of a caption collision: clothing,
                # reflections and scene texture trigger it. The v7.5.1 analyzer adds a spatial
                # overlap candidate between caption-like glyphs and a broad, large-font colored
                # text row. Older/missing schemas remain a blocking manual-review condition.
                supported_overlap_method = collision_method == "large_saturated_background_text_overlap_v1"
                if not supported_overlap_method:
                    legacy_hint = (" at " + ", ".join(f"{float(t):.2f}s" for t in collision_times[:8])
                                   if collision_times else "")
                    q["flags"].append("collision evidence uses an older heuristic without spatial background-text overlap" +
                                      legacy_hint + "; manual review required")
                    if kind == "short" and CFG.get("qa_block_caption_text_collisions", False):
                        q["critical_failures"].append("caption/background collision QA requires manual review because the analyzer does not provide spatial overlap evidence")
                elif supported_overlap_method:
                    if collision_times:
                        time_hint = " at " + ", ".join(f"{float(t):.2f}s" for t in collision_times[:8])
                        collision_note = ("caption-like text spatially overlaps a broad, large-font saturated text row" +
                                          time_hint + "; inspect the flagged contact-sheet frames to confirm")
                        q["flags"].append(collision_note)
                        if kind == "short" and CFG.get("qa_block_caption_text_collisions", False):
                            # PLAN_V3_SOURCE_TEXT_DISPOSITION_V1_2_BEGIN
                            _p3_source_disposition = _p3_source_text_disposition.classify_source_disclaimer_overlap(
                                path=path, qa=q, collision_times=collision_times, root=ROOT)
                            q["source_text_collision_disposition"] = _p3_source_disposition
                            if _p3_source_disposition.get("matched_collision_times"):
                                _p3_matched_times = _p3_source_disposition["matched_collision_times"]
                                q["flags"].append(
                                    "operator-attested source-authored disclaimer text matched at "
                                    + ", ".join(f"{float(t):.2f}s" for t in _p3_matched_times)
                                    + "; spatial overlap heuristic alone does not establish generated-caption misplacement")
                                _p3_unmatched_times = _p3_source_disposition.get("unmatched_collision_times") or []
                                if _p3_unmatched_times:
                                    _p3_unmatched_note = ("caption-like text spatially overlaps a broad, large-font saturated text row at "
                                                         + ", ".join(f"{float(t):.2f}s" for t in _p3_unmatched_times[:8])
                                                         + "; inspect the flagged contact-sheet frames to confirm")
                                    q["critical_failures"].append("possible caption/background text collision in short-form output: " + _p3_unmatched_note)
                            else:
                                q["critical_failures"].append("possible caption/background text collision in short-form output: " + collision_note)
                            # PLAN_V3_SOURCE_TEXT_DISPOSITION_V1_2_END
                    elif collision_pct > 0 or multi_band_times:
                        time_hint = (" at " + ", ".join(f"{float(t):.2f}s" for t in multi_band_times[:8])
                                     if multi_band_times else "")
                        q["flags"].append("bright lower-frame text-like bands detected" + time_hint +
                                          "; no spatial overlap with a broad, large-font colored text row was detected; spot-check text-heavy or monochrome legal/disclaimer footage")
                black_sample = visual.get("black_frame_sampling") or {}
                if int(black_sample.get("sampled_black_frames") or 0) >= 2:
                    q["black_segments"] = int(black_sample.get("sampled_black_frames"))
                    q["flags"].append("near-black frames found in visual samples; inspect timestamps to distinguish intentional transitions")
                faces = visual.get("face_detection") or {}
                if float(faces.get("near_edge_pct_of_face_detections") or 0) >= 30 and int(faces.get("frames_with_face") or 0) >= 5:
                    q["flags"].append("faces appear near frame edges in repeated samples; inspect framing and punch-ins")
            else:
                if kind == "short" and CFG.get("qa_block_caption_text_collisions", False):
                    q["critical_failures"].append("caption/background collision gate could not run because visual analysis returned unavailable")
        except Exception as exc:
            q["visual_analysis"] = {"available": False, "error": str(exc)[:240], "limitations": ["visual analyzer failed; technical QA continued"]}
            q["flags"].append("visual analysis failed; inspect contact sheet manually")
            if kind == "short" and CFG.get("qa_block_caption_text_collisions", False):
                q["critical_failures"].append("caption/background collision gate could not run because visual analysis failed")
    elif CFG.get("visual_analysis", True):
        q["visual_analysis"] = {"available": False, "limitations": ["editorial_vision module not available"]}
        if kind == "short" and CFG.get("qa_block_caption_text_collisions", False):
            q["critical_failures"].append("caption/background collision gate could not run because editorial_vision is unavailable")
    flags = q["flags"]
    audio_targets = _plan_v2_audio_targets(kind)
    if CFG.get("plan_v2_audio_targets_enabled", False):
        if q["lufs"] is None:
            q["critical_failures"].append("Plan V2 audio acceptance failed: integrated loudness measurement unavailable")
        elif not float(audio_targets["lufs_min"]) <= float(q["lufs"]) <= float(audio_targets["lufs_max"]):
            note = (f"integrated loudness {q['lufs']:.2f} LUFS outside the {kind} target range "
                    f"{audio_targets['lufs_min']:.1f} to {audio_targets['lufs_max']:.1f} LUFS")
            flags.append(note)
            q["critical_failures"].append(note)
        if q["true_peak_dbfs"] is None:
            q["critical_failures"].append("Plan V2 audio acceptance failed: true-peak measurement unavailable")
        elif float(q["true_peak_dbfs"]) > float(audio_targets["true_peak_ceiling_db"]):
            note = (f"true peak {q['true_peak_dbfs']:.2f} dBFS exceeds the "
                    f"{audio_targets['true_peak_ceiling_db']:.1f} dBFS ceiling")
            flags.append(note)
            q["critical_failures"].append(note)
    else:
        if q["lufs"] is not None and not -16.0 <= q["lufs"] <= -12.0:
            flags.append("integrated loudness outside the preferred YouTube target band")
        if q["true_peak_dbfs"] is not None and q["true_peak_dbfs"] > -1.0:
            flags.append("true peak exceeds -1.0 dBFS safety ceiling")
    if q["silent_pct"] is not None and q["silent_pct"] > 20:
        flags.append("more than 20% of runtime detected as near-silence")
    if q.get("long_silence_segments"):
        first_silence = q["long_silence_segments"][0]
        flags.append(f"{len(q['long_silence_segments'])} long low-audio interval(s) detected; first starts at {first_silence.get('start', '?')}s "
                     f"and lasts {first_silence.get('duration', '?')}s")
        if kind == "long" and CFG.get("plan_v2_outro_required", False):
            critical_silence = max(2.5, float(CFG.get("qa_long_silence_critical_seconds", 3.0)))
            trailing = [x for x in q["long_silence_segments"]
                        if float(x.get("duration", 0)) >= critical_silence
                        and float(x.get("end", 0)) >= max(0.0, duration - 0.35)]
            if trailing:
                tail = max(trailing, key=lambda x: float(x.get("duration", 0)))
                q["critical_failures"].append(
                    f"long-form ends with {float(tail.get('duration', 0)):.2f}s of near-silence; "
                    "required outro must carry/fade audio instead of stopping abruptly")
    if q["black_segments"] is not None and q["black_segments"] > 2:
        flags.append("multiple black segments detected; inspect timestamps")
    if q["avg_shot_s"] is not None and q["avg_shot_s"] > (7 if kind == "short" else 10):
        flags.append("average detected shot duration is high; inspect pacing")
    if kind == "long" and duration < target_long_seconds() * 0.65:
        flags.append("render is materially shorter than the configured long-video target")
    if q["lufs"] is None:
        flags.append("integrated loudness measurement unavailable")
    manifest = _qa_manifest_for_video(path)
    if kind == "long" and CFG.get("plan_v2_outro_required", False):
        outro = manifest.get("outro") if isinstance(manifest, dict) else None
        if not isinstance(outro, dict):
            q["critical_failures"].append("Plan V2 outro acceptance failed: render manifest has no outro evidence")
        else:
            if not outro.get("present"):
                q["critical_failures"].append("Plan V2 outro acceptance failed: no dedicated outro card was rendered")
            if float(outro.get("duration_seconds") or 0) < 8.0:
                q["critical_failures"].append("Plan V2 outro acceptance failed: outro must be at least 8 seconds")
            if outro.get("animated") is not True:
                q["critical_failures"].append("Plan V2 outro acceptance failed: animated outro was not verified (static fallback is not accepted)")
            if outro.get("audio_carry_verified") is not True:
                q["critical_failures"].append("Plan V2 outro acceptance failed: no verified licensed audio bed/carry was active under the outro")
            if outro.get("complete_final_thought") is not True:
                q["critical_failures"].append("Plan V2 outro acceptance failed: final spoken thought is incomplete or not verified in the plan metadata")
    q["status"] = "critical_failure" if q["critical_failures"] else ("pass_with_warnings" if flags else "pass")
    q["technical_score"] = max(0, 100 - 100 * bool(q["critical_failures"]) - min(45, 8 * len(flags)))
    _write_qa_artifacts(path, q)
    log(f"quality {kind}: {q['seconds']}s, {q['lufs']} LUFS, silent {q['silent_pct']}%, "
        f"technical score {q['technical_score']}/100, status {q['status']}"
        + (f"; warnings: {', '.join(flags)}" if flags else "")
        + (f"; critical: {', '.join(q['critical_failures'])}" if q["critical_failures"] else ""))
    return q


def qa_blocks_upload(qa):
    """Warnings are non-blocking; integrity must be checked in QA or by the render/master stage."""
    if (not isinstance(qa, dict) or "critical_failures" not in qa
            or not isinstance(qa.get("critical_failures"), list) or bool(qa.get("critical_failures"))):
        return True
    if not qa.get("full_decode_checked", False) and qa.get("prior_render_full_decode_verified") is not True:
        return True
    return False


def ensure_private_visibility(yt, video_id):
    """Verify an upload is private and try to force it private if the API says otherwise."""
    result = {"requested": "private", "verified": False, "observed": "unknown", "action": "none", "note": ""}
    try:
        response = yt.videos().list(part="status", id=video_id).execute()
        items = response.get("items", [])
        if not items:
            result["note"] = "YouTube has not returned the new video for status verification yet"
            return result
        status = items[0].get("status", {}) or {}
        observed = str(status.get("privacyStatus", "unknown")).lower()
        result["observed"] = observed
        if observed == "private":
            result["verified"] = True
            result["action"] = "verified"
            return result
        # The initial upload request is already private. This is a defensive correction if the
        # API shows an unexpected status, not a feature to publish videos.
        try:
            # YouTube treats `status` as an update part: preserve other writable status fields
            # so changing visibility does not clear an existing licence/audience declaration.
            status_body = {"privacyStatus": "private"}
            for field in ("license", "embeddable", "publicStatsViewable", "selfDeclaredMadeForKids", "containsSyntheticMedia"):
                if field in status:
                    status_body[field] = status[field]
            yt.videos().update(part="status", body={"id": video_id, "status": status_body}).execute()
            result["action"] = "forced_private"
            check = yt.videos().list(part="status", id=video_id).execute().get("items", [])
            if check:
                now_status = str((check[0].get("status", {}) or {}).get("privacyStatus", "unknown")).lower()
                result["observed"] = now_status
                result["verified"] = now_status == "private"
        except Exception as exc:
            result["note"] = "unexpected visibility; could not correct automatically: " + str(exc)[:220]
        if not result["verified"] and not result["note"]:
            result["note"] = f"expected private but API reports {result['observed']}"
        return result
    except Exception as exc:
        # Upload was explicitly requested as private. Treat a read-back outage as unverified,
        # not as proof of public visibility; make the uncertainty visible in the report.
        result["note"] = "visibility read-back failed: " + str(exc)[:240]
        return result


def _record_upload(key, video_id, visibility):
    """Persist the video ID before follow-up verification so retries cannot upload duplicates."""
    st = state()
    item = next((u for u in st["uploads"] if u.get("key") == key), None)
    if item is None:
        item = {"key": key, "id": video_id, "ts": time.time()}
        st["uploads"].append(item)
    item["privacy_requested"] = "private"
    item["privacy_verification"] = visibility
    save_state(st)


def uploads_last_24h(s):
    return sum(1 for u in s["uploads"] if time.time() - u.get("ts", 0) < 86400)


def _record_research_coverage(plan, video_id):
    if CFG.get("ENABLE_DURABLE_JOBS", False) and isinstance(plan, dict) and plan.get("newsroom_manifest"):
        try:
            from plan_v3_extensions import complete_private_stage
            complete_private_stage(ROOT, plan, video_id)
        except Exception as exc:
            log("Private stage checkpoint deferred:", type(exc).__name__)
    if not isinstance(plan, dict) or not plan.get("research_topic_id"):
        return
    try:
        from sources.integration import record_uploaded_topic
        result = record_uploaded_topic(ROOT, plan, video_id)
        if result.get("status") not in {"recorded", "already_recorded"}:
            log("Research coverage checkpoint deferred:", result.get("status"))
    except Exception as exc:
        log("Research coverage checkpoint deferred:", type(exc).__name__)


def _render_one_output(spec, plan, stamp):
    """Render and quality-check one output; safe to run in a bounded worker thread."""
    oid = str(spec.get("id") or f"output_{time.time_ns()}")
    profile = "short" if spec.get("profile") == "short" else "long"
    key = f"{stamp}_{oid}"
    dest = OUT / f"{key}.mp4"
    result = metadata_for_output(plan, spec, [])
    try:
        dur, marks = render(spec["items"], profile, key)
        result = metadata_for_output(plan, spec, marks)
        credits_path = OUT / f"{key}_image_credits.json"
        if credits_path.is_file() and entity_assets is not None:
            try:
                credits = json.loads(credits_path.read_text("utf-8"))
                if isinstance(credits, list): result["description"] = entity_assets.append_attributions(result.get("description", ""), credits)
            except (OSError, json.JSONDecodeError): pass
        result["qa"] = qa_report(dest, profile, expected_seconds=dur, full_decode=True, render_verified=True)
        strict_qc = RENDER_QC_RESULTS.get(str(dest.resolve()))
        result["strict_qc_gate"] = strict_qc or {"status": "FAIL", "reason": "QC_GATE_RESULT_MISSING"}
        if result["strict_qc_gate"].get("status") != "PASS":
            result["qa"].setdefault("critical_failures", []).append("strict qc_gate.py failed; see out/qc_report.json")
            result["qa"]["status"] = "critical_failure"
        try:
            _p3_timeline_map = _p3_render_segment_manifest.map_qa_to_manifest(
                result.get("qa") or {}, OUT / f"{key}_segment_manifest.json")
            _p3_timeline_map_path = OUT / f"{key}_qa_timeline_map.json"
            _p3_render_segment_manifest.write_json_atomic(_p3_timeline_map_path, _p3_timeline_map)
            result["qa_timeline_map_path"] = str(_p3_timeline_map_path)
            log(f"QA timeline map for {dest.name}: UI sections mapped={_p3_timeline_map.get('mapped_ui_section_count', 0)}, "
                f"collision timestamps mapped={_p3_timeline_map.get('mapped_collision_point_count', 0)}; canonical QA unchanged")
        except Exception as _p3_map_exc:
            result["qa_timeline_map_error"] = type(_p3_map_exc).__name__
            log("QA timeline map unavailable; canonical QA unchanged:", str(_p3_map_exc)[:180])
        result["rendered_seconds"] = round(float(dur), 2)
        result["item_count"] = len(spec.get("items", []))
        if CFG.get("ENABLE_YOUTUBE_PACKAGER", False) or CFG.get("ENABLE_DURABLE_JOBS", False):
            from plan_v3_extensions import finalize_output
            result = finalize_output(ROOT, plan, spec, result, marks, CFG)
    except Exception as exc:
        log(f"{oid} render/QA failed:", traceback.format_exc()[-900:])
        try:
            result["qa"] = qa_report(dest, profile, full_decode=False, render_verified=False)
        except Exception as qa_exc:
            result["qa"] = {"file": dest.name, "kind": profile, "flags": [],
                             "critical_failures": [], "status": "critical_failure", "technical_score": 0,
                             "qa_exception": str(qa_exc)[:240]}
        result["qa"].setdefault("critical_failures", []).append("render stage failed: " + str(exc)[:240])
        result["qa"]["status"] = "critical_failure"
        result["qa"]["technical_score"] = 0
        _write_qa_artifacts(dest, result["qa"])
    return oid, result


def render_outputs_concurrently(specs, plan, stamp):
    """Render all eligible tiers concurrently, bounded to protect CPU/RAM and shared resources."""
    if not specs:
        return {}
    try:
        requested = max(1, min(4, int(CFG.get("max_parallel_renders", 2))))
    except (TypeError, ValueError):
        requested = 2
    workers = min(len(specs), requested) if CFG.get("parallel_rendering", True) else 1
    try:
        ff_threads = max(1, min(8, int(CFG.get("ffmpeg_threads_per_render", 2))))
    except (TypeError, ValueError):
        ff_threads = 2
    log(f"render scheduler: {len(specs)} eligible output(s), {workers} concurrent render worker(s), "
        f"{ff_threads} FFmpeg encoder thread(s) per render")
    results = {}
    if workers <= 1:
        for spec in specs:
            oid, result = _render_one_output(spec, plan, stamp)
            results[oid] = result
    else:
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="editorial-render") as pool:
            future_to_spec = {pool.submit(_render_one_output, spec, plan, stamp): spec for spec in specs}
            for future in as_completed(future_to_spec):
                spec = future_to_spec[future]
                fallback_id = str(spec.get("id") or "output")
                try:
                    oid, result = future.result()
                except Exception as exc:
                    log(f"unexpected worker failure for {fallback_id}:", traceback.format_exc()[-600:])
                    result = metadata_for_output(plan, spec, [])
                    result["qa"] = {"file": f"{stamp}_{fallback_id}.mp4", "kind": spec.get("profile", "long"),
                                     "flags": [], "critical_failures": ["worker failed: " + str(exc)[:240]],
                                     "status": "critical_failure", "technical_score": 0}
                    oid = fallback_id
                results[oid] = result
                log(f"render worker complete: {oid} ({result.get('rendered_seconds', 'failed')}s)")
    # Dict insertion order follows completion in the threaded branch. Rebuild in editorial priority order.
    return {str(spec.get("id")): results[str(spec.get("id"))] for spec in specs if str(spec.get("id")) in results}


def rank_thumbnail_candidates(candidates, max_checked=8):
    """Prefer real speaker/reaction frames and penalize text-dense social UI screenshots.

    Scores are heuristic. They rank thumbnail candidates; they do not infer identity or validate claims.
    """
    # Deduplicate timestamps and make the visual shortlist source-diverse before scoring.
    rows = sorted(candidates, key=lambda x: float(x.get("importance", 5)), reverse=True)
    unique, seen, per_source = [], set(), {}
    cap = max(1, int(max_checked))
    for pass_limit in (1, 2):
        for row in rows:
            key = (str(row.get("vid", "")), round(float(row.get("t", 0) or 0), 1))
            if not key[0] or key in seen or per_source.get(key[0], 0) >= pass_limit:
                continue
            seen.add(key); unique.append(dict(row)); per_source[key[0]] = per_source.get(key[0], 0) + 1
            if len(unique) >= cap:
                break
        if len(unique) >= cap:
            break
    for row in unique:
        score = float(row.get("importance", 5) or 5)
        reasons = []
        try:
            src = download(row["vid"])
            t = max(0.0, float(row.get("t", 0) or 0))
            if editorial_vision is not None:
                face = editorial_vision.face_center_at(src, t)
                if face.get("detected"):
                    area = float(face.get("face_area_fraction") or 0)
                    if area >= 0.015:
                        score += 5.0 + min(4.0, area * 100)
                        reasons.append("clear_face")
                    else:
                        score += 1.0
                        reasons.append("small_face")
                else:
                    score -= 1.0
                    reasons.append("no_face_detected")
                interval = editorial_vision.assess_interval_visuals(src, max(0.0, t - 1.25), t + 1.25,
                                                                     kind="long", samples=5)
                if interval.get("ui_dominant"):
                    score -= 12.0
                    reasons.append("text_dense_ui_penalty")
                    row["_thumbnail_ui_dominant"] = True
                elif float(interval.get("ui_like_ratio") or 0) >= 0.6:
                    score -= 5.0
                    reasons.append("possible_ui_penalty")
                    row["_thumbnail_ui_dominant"] = False
                else:
                    row["_thumbnail_ui_dominant"] = False
        except Exception as exc:
            reasons.append("visual_ranking_unavailable")
            log("thumbnail frame ranking fell back to editorial importance:", str(exc)[:120])
        row["thumbnail_score"] = round(score, 2)
        row["thumbnail_reasons"] = reasons
    # Hard-reject UI-dominant frames when at least one visual alternative exists.
    # A static profile/search page should never win the main thumbnail panel merely
    # because its source moment received a high editorial-importance score.
    visually_usable = [r for r in unique if not r.get("_thumbnail_ui_dominant", False)]
    if visually_usable:
        unique = visually_usable
    else:
        log("thumbnail warning: all candidates appear UI-dominant; falling back to least-bad ranked frame")
    unique.sort(key=lambda x: float(x.get("thumbnail_score", x.get("importance", 5))), reverse=True)
    for row in unique:
        row.pop("_thumbnail_ui_dominant", None)
    return unique


def run_once():
    global RUN
    if _CONFIG_PRIVACY_REQUESTED != "private":
        log(f"config requested privacy={_CONFIG_PRIVACY_REQUESTED!r}; overriding to PRIVATE by project policy")
    log("upload visibility policy: PRIVATE only; public release remains manual")
    s = state()
    cur = s.get("current_run")
    if not (cur and time.time() - cur["ts"] < 2 * 86400):
        cur = {"stamp": datetime.datetime.now().strftime("%Y%m%d_%H%M"), "ts": time.time(), "fails": 0}
        s["current_run"] = cur
        save_state(s)
    stamp = cur["stamp"]
    RUN = ROOT / "work" / "runs" / stamp
    RUN.mkdir(parents=True, exist_ok=True)
    prepare_run_version(RUN)
    upload_slots = max(0, int(CFG.get("max_uploads_per_day", 6)) - uploads_last_24h(s))
    if CFG["upload"] and upload_slots <= 0:
        log("daily upload quota exhausted; will still render eligible outputs locally and skip YouTube uploads")
    if CFG["upload"] and upload_slots > 0 and time.time() < s.get("yt_blocked_until", 0):
        log(f"YouTube cooldown active until {datetime.datetime.fromtimestamp(s['yt_blocked_until']):%H:%M}; rendering locally and skipping uploads")
        upload_slots = 0
    if CFG["upload"] and upload_slots > 0:
        run([exe("yt-dlp"), "--update-to", CFG["ytdlp_channel"]], check=False)  # YouTube changes weekly
    plan = build_plan()
    specs = list(plan.get("outputs") or [])
    intro_count = add_long_intro_to_outputs(specs)
    if intro_count:
        log(f"brand intro will be rendered in {intro_count} long-form output(s); Shorts/teasers remain unchanged")
    if CFG["upload"] and len(specs) > upload_slots:
        log(f"daily upload quota: preserving all {len(specs)} eligible local renders; at most {upload_slots} can upload automatically today")
    # Build one shared editorial plan, then render its eligible outputs concurrently.
    # Only rendering/QA is parallelized: research/planning is shared, and YouTube uploads stay
    # serial afterward to enforce daily quotas, visibility verification and duplicate-upload state.
    if CFG.get("plan_v2_render_gate_enabled", False):
        from plan_v2_runtime_gate import validate_outputs as validate_plan_v2_outputs
        gate_reports = validate_plan_v2_outputs(
            plan=plan,
            specs=specs,
            stamp=stamp,
            project_root=ROOT,
            work_dir=ROOT / "work" / "plan_v2_runtime_gate",
            config=CFG,
        )
        for gate_report in gate_reports:
            if not gate_report.get("valid"):
                result_label = "BLOCKED"
            elif gate_report.get("mode") == "draft":
                result_label = "DRAFT STRUCTURAL PASS (not publication approval)"
            else:
                result_label = "PUBLICATION PASS"
            log(f"Plan V2 preflight {gate_report.get('output_id')}: {result_label}; "
                f"mode={gate_report.get('mode')}; unmapped_features={gate_report.get('unmapped_feature_count', 0)}; "
                f"report={gate_report.get('report_path')}")
    meta = render_outputs_concurrently(specs, plan, stamp)
    # Generate a separate thumbnail for each eligible long-form output. A shared thumbnail
    # made all long videos look unrelated to their own content and repeated giant text.
    for spec in specs:
        oid = str(spec.get("id") or "output")
        m = meta.get(oid)
        if (not m or not (spec.get("thumbnail") or spec.get("profile") == "long")
                or not CFG.get("thumbnail") or not m.get("rendered_seconds")):
            continue
        try:
            if CFG.get("ENABLE_THUMBNAIL_ENGINE", False):
                from plan_v3_extensions import prepare_output_thumbnails
                thumb_path = OUT / f"{stamp}_{oid}_thumb.jpg"
                m["thumbnail_alternatives"] = prepare_output_thumbnails(ROOT, plan, spec, thumb_path)
                m["thumbnail_path"] = str(thumb_path)
                continue
            candidates = []
            for item in spec.get("items", []):
                if item.get("k") == "clip" and item.get("vid"):
                    start_s = float(item.get("s", 0) or 0); end_s = float(item.get("e", start_s) or start_s)
                    candidates.append({"vid": str(item["vid"]), "t": max(start_s, (start_s + end_s) / 2),
                                      "importance": int(item.get("importance", 5) or 5),
                                      "source_title": item.get("source_title", "")})
                for visual in item.get("visuals", []) if isinstance(item.get("visuals"), list) else []:
                    if visual.get("vid"):
                        a = float(visual.get("s", 0) or 0); b = float(visual.get("e", a) or a)
                        candidates.append({"vid": str(visual["vid"]), "t": max(a, (a+b)/2),
                                          "importance": int(visual.get("importance", 6) or 6),
                                          "source_title": visual.get("source_title", "")})
            # Rank by story importance plus face clarity, penalizing text-dense UI screenshots.
            candidates = rank_thumbnail_candidates(candidates, max_checked=8)
            first = candidates[0] if candidates else {"vid": str(plan["top"]), "t": float(plan.get("top_t", 0)),
                                                         "thumbnail_score": 0, "thumbnail_reasons": ["fallback_top_source"]}
            second = next((x for x in candidates[1:] if x["vid"] != first["vid"]), None)
            m["thumbnail_selection"] = {"primary": {k: first.get(k) for k in ("vid", "t", "thumbnail_score", "thumbnail_reasons")},
                                         "secondary": ({k: second.get(k) for k in ("vid", "t", "thumbnail_score", "thumbnail_reasons")} if second else None)}
            headline = str(spec.get("thumbnail_text") or plan.get("script", {}).get("thumb_text") or spec.get("title") or plan.get("topic", "THE FULL STORY"))
            thumb_path = OUT / f"{stamp}_{oid}_thumb.jpg"
            if CFG.get("ENABLE_THUMBNAIL_ENGINE", False):
                from plan_v3_extensions import prepare_output_thumbnails
                m["thumbnail_alternatives"] = prepare_output_thumbnails(ROOT, plan, spec, thumb_path)
            else:
                thumbnail(first["vid"], first["t"], headline, thumb_path,
                          secondary_vid=second.get("vid") if second else None,
                          secondary_t=second.get("t", 0) if second else 0)
            m["thumbnail_path"] = str(thumb_path)
        except Exception as e:
            log(f"thumbnail skipped for {oid}:", str(e)[:200])
    atomic_write_text(OUT / f"{stamp}_meta.json", json.dumps({"pipeline_version": PIPELINE_VERSION, "stamp": stamp, "plan": plan, "meta": meta}, indent=2, ensure_ascii=False))
    edl = {"pipeline_version": PIPELINE_VERSION, "stamp": stamp, "topic": plan.get("topic"),
           "outputs": [{"id": spec.get("id"), "tier": spec.get("tier"), "label": spec.get("label"),
                        "profile": spec.get("profile"),
                        "items": [dict(index=i + 1, **item) for i, item in enumerate(spec.get("items", []))]}
                       for spec in specs]}
    atomic_write_text(OUT / f"{stamp}_edit_decision_list.json", json.dumps(edl, indent=2, ensure_ascii=False))
    # PLAN_V3_STORYFLOW_SHADOW_V1_BEGIN
    try:
        import importlib.util as _p3_shadow_importlib_util
        _p3_shadow_path = ROOT / "work" / "experiments" / "plan_v3_editing_director" / "tools" / "plan_v3_runtime_shadow.py"
        _p3_shadow_spec = _p3_shadow_importlib_util.spec_from_file_location("_plan_v3_runtime_shadow", _p3_shadow_path)
        if _p3_shadow_spec is None or _p3_shadow_spec.loader is None:
            raise RuntimeError("Plan V3 shadow QA helper could not be loaded")
        _p3_shadow_module = _p3_shadow_importlib_util.module_from_spec(_p3_shadow_spec)
        _p3_shadow_spec.loader.exec_module(_p3_shadow_module)
        _p3_shadow_report = _p3_shadow_module.attach_story_flow_shadow(stamp, OUT, specs, meta)
        atomic_write_text(OUT / f"{stamp}_meta.json", json.dumps({"pipeline_version": PIPELINE_VERSION, "stamp": stamp, "plan": plan, "meta": meta}, indent=2, ensure_ascii=False))
        _p3_scored = sum(1 for _p3_item in _p3_shadow_report.get("outputs", []) if _p3_item.get("flow_score") is not None)
        log(f"Plan V3 story-flow shadow: outputs={len(_p3_shadow_report.get('outputs', []))}, scored={_p3_scored}; advisory only; report={_p3_shadow_report.get('report_json', '')}")
    except Exception as _p3_shadow_exc:
        log("Plan V3 story-flow shadow unavailable; retaining legacy output:", str(_p3_shadow_exc)[:220])
    # PLAN_V3_STORYFLOW_SHADOW_V1_END
    # A source ledger maps every output back to source videos and documentary reference URLs.
    ledger_sources = []
    ledger_external_assets = {}
    source_index = {v.get("id"): v for v in plan.get("sources", []) if isinstance(v, dict)}
    output_source_counts = {}
    for spec in specs:
        for item in spec.get("items", []):
            ids = [item.get("vid")] if item.get("vid") else []
            ids.extend(v.get("vid") for v in item.get("visuals", []) if v.get("vid"))
            for vid in ids:
                output_source_counts.setdefault(str(vid), []).append(spec.get("id"))
            for visual in item.get("visuals", []):
                asset_path = visual.get("asset_path")
                stock = visual.get("stock_source") or visual.get("receipt_source") or {}
                if asset_path and stock.get("asset_id"):
                    entry = dict(stock)
                    entry["local_path"] = str(asset_path)
                    entry["used_in_outputs"] = list(set(entry.get("used_in_outputs", []) + [spec.get("id")]))
                    ledger_external_assets[str(stock["asset_id"])] = entry
    for vid, output_ids in output_source_counts.items():
        source = source_index.get(vid, {})
        ledger_sources.append({"video_id": vid, "title": source.get("title", ""),
                               "channel": source.get("channel", ""), "published_date": source.get("date", ""),
                               "source_url": f"https://www.youtube.com/watch?v={vid}",
                               "used_in_outputs": output_ids})
    research_urls = []
    for spec in specs:
        for url in spec.get("research_urls", []):
            if url not in research_urls:
                research_urls.append(url)
    atomic_write_text(OUT / f"{stamp}_source_ledger.json", json.dumps({"stamp": stamp, "topic": plan.get("topic"),
                       "sources": ledger_sources, "external_visual_assets": list(ledger_external_assets.values()),
                       "documentary_research_urls": research_urls,
                       "note": "Traceability aid only; verify source terms and any model/property rights. Stock B-roll is illustrative, not evidence of the specific event."},
                       indent=2, ensure_ascii=False))
    links = []
    if CFG["upload"] and upload_slots > 0 and meta and all(qa_blocks_upload(m.get("qa")) for m in meta.values()):
        summary = {k: m.get("qa", {}).get("critical_failures", []) for k, m in meta.items()}
        notify(f"No video uploaded: every enabled output failed critical QA. Reports saved in {OUT}.\n" + json.dumps(summary, ensure_ascii=False))
        raise RuntimeError("all enabled outputs failed critical QA; private upload skipped and QA report saved")
    # Warnings are deliberately non-blocking: you review the private upload yourself.
    # Critical media-integrity failures block only the affected output, not a valid companion output.
    critical = {k: m.get("qa", {}).get("critical_failures", []) for k, m in meta.items()}
    blocked = {k: v for k, v in critical.items() if v}
    if blocked:
        log("private upload blocked for critical media failures:", json.dumps(blocked, ensure_ascii=False))
    if CFG["upload"] and upload_slots > 0:
        try:
            import upload
            yt = upload.youtube()
            done = {u["key"] for u in state()["uploads"]}
            uploaded_this_run = 0
            for kind, m in meta.items():
                if uploaded_this_run >= upload_slots:
                    remaining = [k for k, v in meta.items() if f"{stamp}_{k}" not in done and k != kind]
                    log(f"daily upload quota reached; remaining outputs stay rendered locally: {remaining}")
                    break
                key = f"{stamp}_{kind}"
                if key in done:
                    if plan.get("research_topic_id"):
                        receipt = next((u for u in state()["uploads"] if u.get("key") == key), {})
                        _record_research_coverage(plan, receipt.get("id"))
                    continue
                if qa_blocks_upload(m.get("qa")):
                    log(f"skipping {kind} upload because critical QA checks failed")
                    continue
                # Intentionally hard-code private, even though CFG is also locked to private.
                if CFG.get('ENABLE_X_SOCIAL_EVIDENCE'):
                    from social_integration import verify_plan as _social_plan_gate
                    _social_plan_gate(ROOT, plan)
                vid = upload.upload(yt, OUT / f"{key}.mp4", m["title"], m["description"], m["tags"], "private",
                                    intended_channel_id=CFG.get("youtube_channel_id"), project_id=CFG.get("youtube_project_id"),
                                    **({"durable_job": __import__("plan_v3_extensions").durable_upload_context(ROOT, plan, stamp, kind)} if CFG.get("ENABLE_DURABLE_JOBS", False) else {}))
                if not isinstance(vid, str) or not vid.strip():
                    raise UploadFailed(f"YouTube upload returned no video ID for {key}")
                pending = {"requested": "private", "verified": False, "observed": "pending", "action": "pending", "note": ""}
                _record_upload(key, vid, pending)  # persist before status read-back to avoid duplicate uploads
                _record_research_coverage(plan, vid)
                visibility = ensure_private_visibility(yt, vid)
                _record_upload(key, vid, visibility)
                if CFG.get("ENABLE_DURABLE_JOBS", False):
                    _record_research_coverage(plan, vid)
                m["youtube_upload"] = {"video_id": vid, "url": f"https://youtu.be/{vid}",
                                       "privacy_requested": "private", "privacy_verification": visibility}
                atomic_write_text(OUT / f"{stamp}_meta.json", json.dumps({"pipeline_version": PIPELINE_VERSION, "stamp": stamp, "plan": plan, "meta": meta}, indent=2, ensure_ascii=False))
                if not visibility.get("verified"):
                    log(f"visibility not confirmed for {vid}: {visibility.get('note', 'unknown reason')}")
                    notify(f"Uploaded video {vid} with PRIVATE requested, but visibility read-back needs checking in YouTube Studio. {visibility.get('note', '')}")
                links.append(f"{kind}: https://youtu.be/{vid} ({m['title']}) [PRIVATE requested]")
                uploaded_this_run += 1
                thumb_path = Path(m.get("thumbnail_path", "")) if m.get("thumbnail_path") else None
                if thumb_path and thumb_path.is_file():
                    try:
                        upload.set_thumbnail(yt, vid, thumb_path, project_id=CFG.get("youtube_project_id"),
                                             intended_channel_id=CFG.get("youtube_channel_id"))
                    except Exception as e:
                        log(f"thumbnail upload skipped for {kind}:", str(e)[:160])
        except Exception as e:
            raise UploadFailed(str(e)) from e
    elif CFG["upload"] and upload_slots <= 0:
        log("upload skipped: no daily slots available; all eligible render files and reports were retained locally")
    s = state()
    s["topics"].append(plan["topic"])
    s["current_run"] = None
    save_state(s)
    prune()
    qa_lines = [f"{k}: {m['qa']['lufs']} LUFS, {m['qa']['silent_pct']}% silent, avg shot {m['qa']['avg_shot_s']}s"
                + (f" WARNING: {', '.join(m['qa']['flags'])}" if m["qa"]["flags"] else " OK") for k, m in meta.items() if "qa" in m]
    blocked_lines = [f"{kind} blocked: " + "; ".join(errors) for kind, errors in blocked.items()]
    rendered_lines = [f"{k}: {stamp}_{k}.mp4 ({m.get('rendered_seconds', 'n/a')}s; local file)"
                      for k, m in meta.items() if m.get("rendered_seconds") and not m.get("youtube_upload")
                      and not qa_blocks_upload(m.get("qa"))]
    fallback_lines = ([f"Rendered under {OUT}; no eligible upload slots today"] if CFG.get("upload") and upload_slots <= 0
                      else [f"rendered in {OUT}; upload disabled or all outputs blocked"])
    notify(f"Done: {plan['topic']}\n" + "\n".join(links or rendered_lines or fallback_lines) +
           ("\n" + "\n".join(qa_lines) if qa_lines else "") +
           ("\n" + "\n".join(blocked_lines) if blocked_lines else "") +
           (f"\nVisibility: PRIVATE. Plan: out/{stamp}_meta.json" if links else ""))
    log("cycle complete")


def prune():
    """Prune bulky working media, but retain metadata, EDLs and QA history for learning/debugging."""
    for f in CACHE.glob("*.mp4"):
        f.unlink(missing_ok=True)
    cutoff_runs = time.time() - 7 * 86400
    for d in (ROOT / "work" / "runs").iterdir():
        if d.is_dir() and d.stat().st_mtime < cutoff_runs:
            shutil.rmtree(d, ignore_errors=True)
    now = time.time()
    for f in OUT.iterdir():
        age = now - f.stat().st_mtime
        if f.is_file() and f.suffix.lower() == ".mp4" and age > 21 * 86400:
            f.unlink(missing_ok=True)
        elif f.is_file() and f.suffix.lower() in {".jpg", ".jpeg", ".png"} and age > 90 * 86400:
            f.unlink(missing_ok=True)


def locked():
    """Prevent concurrent cycles; do not steal a lock just because a long render took >3h."""
    if LOCK_F.exists():
        try:
            pid = int(LOCK_F.read_text("utf-8").strip().split()[0])
        except (OSError, ValueError, IndexError):
            pid = None
        if pid and pid != os.getpid():
            try:
                os.kill(pid, 0)
                return True
            except ProcessLookupError:
                pass
            except PermissionError:
                return True
            except OSError as exc:
                if exc.errno == errno.ESRCH or getattr(exc, "winerror", None) in (87, 1168):
                    pass
                elif time.time() - LOCK_F.stat().st_mtime < 12 * 3600:
                    return True  # cannot establish that this lock is stale; fail safe
        elif not pid and time.time() - LOCK_F.stat().st_mtime < 12 * 3600:
            return True
        LOCK_F.unlink(missing_ok=True)
    atomic_write_text(LOCK_F, str(os.getpid()))
    return False


def cycle():
    if locked():
        return log("another cycle is running, skipping")
    try:
        for attempt in range(3):
            try:
                run_once()
                break
            except TopicFailed as e:
                log(f"topic abandoned ({e}); trying a different topic [{attempt + 1}/3]")
            except YouTubeBlocked as e:
                st = state()
                st["yt_blocked_until"] = time.time() + CFG["yt_block_hours"] * 3600
                save_state(st)
                msg = (f"Paused for {CFG['yt_block_hours']}h: {e}. Progress is saved. To avoid this, put a cookies.txt "
                       "from a spare Google account in the bot folder.")
                log(msg)
                notify(msg)
                break
            except UploadFailed as e:
                msg = (f"Videos are rendered (see the out folder) but the upload failed: {str(e)[:300]} "
                       "Fix the cause; the next cycle retries only the upload.")
                log(msg)
                notify(msg)
                break
            except Exception as e:
                log("CYCLE FAILED:", e)
                log(traceback.format_exc()[-1500:])
                if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                    msg = ("Paused: Gemini free quota used up. Progress is saved and the next cycle resumes it. "
                           "Daily quota resets at midnight Pacific (about 09:00 South African time).")
                    log(msg)
                    notify(msg)
                    break
                s = state()
                if s.get("current_run"):
                    s["current_run"]["fails"] = s["current_run"].get("fails", 0) + 1
                    if s["current_run"]["fails"] >= 3:  # abandon a run that keeps failing
                        src = RUN / "sources.json"
                        if src.exists():
                            s["topics"].append(json.loads(src.read_text("utf-8"))["topic"]["topic"])
                        s["current_run"] = None
                    save_state(s)
                notify(f"FAILED: {str(e)[:500]}")
                break
        else:
            notify("FAILED: three topics in a row had too little usable material")
    finally:
        LOCK_F.unlink(missing_ok=True)


def upload_stamp(stamp):
    """python bot.py upload 20261010_0904  -> uploads videos that were rendered earlier."""
    d = json.loads((OUT / f"{stamp}_meta.json").read_text("utf-8"))
    if CFG.get('ENABLE_X_SOCIAL_EVIDENCE'):
        from social_integration import verify_plan as _social_plan_gate
        _social_plan_gate(ROOT, d.get('plan', {}))
    if CFG.get("use_multi_source", False) or d.get("plan", {}).get("research_topic_id"):
        from sources.integration import retain_research_context
        d["plan"] = retain_research_context(d.get("plan", {}), ROOT / "work" / "runs" / stamp)
    import upload
    yt = upload.youtube()
    legacy_thumb = OUT / f"{stamp}_thumb.jpg"
    for kind, m in d["meta"].items():
        key, f = f"{stamp}_{kind}", OUT / f"{stamp}_{kind}.mp4"
        if key in {u.get("key") for u in state()["uploads"]} or not f.exists():
            if d.get("plan", {}).get("research_topic_id"):
                receipt = next((u for u in state()["uploads"] if u.get("key") == key), {})
                _record_research_coverage(d["plan"], receipt.get("id"))
            continue
        profile = "short" if m.get("profile") == "short" or kind == "short" else "long"
        q = qa_report(f, profile)  # always inspect the current file, not stale metadata
        m["qa"] = q
        if qa_blocks_upload(q):
            print(f"SKIPPED {kind}: critical QA failures: {'; '.join(q['critical_failures'])}")
            continue
        vid = upload.upload(yt, f, m["title"], m["description"], m["tags"], "private",
                            intended_channel_id=CFG.get("youtube_channel_id"), project_id=CFG.get("youtube_project_id"),
                            **({"durable_job": __import__("plan_v3_extensions").durable_upload_context(ROOT, d.get("plan", {}), stamp, kind)} if CFG.get("ENABLE_DURABLE_JOBS", False) else {}))
        if not isinstance(vid, str) or not vid.strip():
            raise RuntimeError(f"YouTube upload returned no video ID for {key}")
        pending = {"requested": "private", "verified": False, "observed": "pending", "action": "pending", "note": ""}
        _record_upload(key, vid, pending)
        _record_research_coverage(d.get("plan", {}), vid)
        visibility = ensure_private_visibility(yt, vid)
        _record_upload(key, vid, visibility)
        if CFG.get("ENABLE_DURABLE_JOBS", False):
            _record_research_coverage(d.get("plan", {}), vid)
        m["youtube_upload"] = {"video_id": vid, "url": f"https://youtu.be/{vid}",
                               "privacy_requested": "private", "privacy_verification": visibility}
        print(f"uploaded {kind}: https://youtu.be/{vid} [PRIVATE requested; verified={visibility.get('verified')}]")
        thumb = Path(m.get("thumbnail_path", "")) if m.get("thumbnail_path") else legacy_thumb
        if (m.get("thumbnail") or kind == "long") and thumb.exists():
            try:
                upload.set_thumbnail(yt, vid, thumb, project_id=CFG.get("youtube_project_id"),
                                     intended_channel_id=CFG.get("youtube_channel_id"))
            except Exception as e:
                print("thumbnail skipped:", str(e)[:160])
    atomic_write_text(OUT / f"{stamp}_meta.json", json.dumps(d, indent=2, ensure_ascii=False))


def doctor(reachability=False):
    ok = True

    def check(name, fn):
        nonlocal ok
        try:
            print(f"PASS  {name}: {fn()}")
        except Exception as e:
            ok = False
            print(f"FAIL  {name}: {str(e)[:300]}")

    def filters():
        out = run([exe("ffmpeg"), "-hide_banner", "-filters"])
        missing = [f for f in ("drawtext", "loudnorm", "subtitles") if f" {f} " not in out]
        if missing:
            raise RuntimeError(f"your ffmpeg build lacks: {missing} (use a 'full' or 'essentials' build)")
        return "drawtext, loudnorm, subtitles present"

    check("ffmpeg", lambda: run([exe("ffmpeg"), "-version"]).splitlines()[0])
    check("ffmpeg filters", filters)
    check("yt-dlp", lambda: run([exe("yt-dlp"), "--version"]).strip())

    def upd():
        r = run([exe("yt-dlp"), "--update-to", CFG["ytdlp_channel"]], check=False, full=True)
        return ((r.stdout.strip().splitlines() or r.stderr.strip().splitlines() or ["no output"])[-1])[:140]

    print("INFO  yt-dlp update: separate explicit maintenance action required")

    def jsrt():
        for n in ("deno", "node"):
            if (ROOT / f"{n}.exe").exists() or shutil.which(n):
                return f"{n} found"
        raise RuntimeError("no JavaScript runtime: put deno.exe in this folder (YouTube downloads need it)")

    def dltest():
        try:
            how = ytdlp_download("https://www.youtube.com/watch?v=jNQXAC9IVRw", str(CACHE / "doctor_test.%(ext)s"), "wv*+wa/w")
        except RuntimeError as e:
            if "not a bot" in str(e).lower():
                raise RuntimeError("YouTube is asking this PC to sign in (bot check), usually after too many requests. "
                                   "Wait a few hours, and/or put a cookies.txt from a spare Google account in this folder.")
            if "cookie" in str(e).lower():
                raise RuntimeError('yt-dlp cannot read your browser cookies. Set "cookies_browser" to "" in config.json, '
                                   "or use a cookies.txt file (see instructions).")
            raise RuntimeError("YouTube gave no downloadable formats with any method. Check deno.exe is in this folder, "
                               "github.com is reachable, and yt-dlp is on the nightly channel. Details: " + str(e)[-450:])
        files = list(CACHE.glob("doctor_test.*"))
        kb = sum(f.stat().st_size for f in files) // 1024
        for f in files:
            f.unlink(missing_ok=True)
        return f"test video downloaded ({kb} KB) using the {how} client"

    check("JS runtime for yt-dlp", jsrt)

    def voice_test():
        p = speak("Testing the narration voice.", OUT / "doctor_voice")
        if not p:
            raise RuntimeError("no voice engine works: edge-tts is broken upstream (Oct 2026). Run "
                               "'pip install piper-tts' then 'python bot.py voice', or the cards will be silent")
        engine_labels = {"edge": "Edge TTS", "kokoro": "Kokoro", "azure": "Azure Speech",
                         "piper": "Piper", "sapi": "Windows SAPI"}
        selected = LAST_TTS_SELECTION.get("engine")
        profile = LAST_TTS_SELECTION.get("profile") or "long"
        eng = engine_labels.get(selected, "unknown engine")
        p.unlink(missing_ok=True)
        return f"narration works ({eng}; profile={profile})"

    print("INFO  narration synthesis: not attempted by dependency doctor")
    try:
        import importlib.util
        if importlib.util.find_spec("faster_whisper") is None:
            raise ImportError("optional dependency missing")
        print("PASS  local transcription (faster-whisper) is installed: the bot keeps working if YouTube blocks captions")
    except ImportError:
        print("WARN  faster-whisper not installed (pip install faster-whisper): no fallback when YouTube blocks captions")
    print("INFO  YouTube download: not attempted by dependency doctor")
    if editorial_vision is not None and editorial_vision.available():
        print("PASS  visual intelligence: OpenCV/NumPy active (scene sampling, face, subtitle and duplicate-shot checks)")
    else:
        print("WARN  visual intelligence disabled: run `pip install opencv-python numpy` for face/subtitle/contact-sheet analysis")
    if social_receipts is not None:
        print(("PASS" if os.getenv("X_BEARER_TOKEN", "").strip() else "INFO") +
              " optional X API receipt token: " + ("configured (no token printed)" if os.getenv("X_BEARER_TOKEN", "").strip() else "not configured; post receipts remain disabled"))
    if stock_media is not None:
        providers = stock_media.configured_providers()
        ready = [name for name, enabled in providers.items() if enabled]
        print(("PASS" if ready else "WARN") + " stock-media API keys: " + (", ".join(ready) if ready else "none configured; set PIXABAY_API_KEY, PEXELS_API_KEY or UNSPLASH_ACCESS_KEY"))
        print("      stock keys are read from environment variables; values are never printed or written to config.json")
    else:
        print("WARN  stock-media module unavailable; copy stock_media.py into the project directory")
    if super_resolution is not None and super_resolution.resolve_upscaler(CFG.get("realesrgan_executable")):
        print("PASS  optional Real-ESRGAN NCNN/Vulkan executable detected")
    else:
        print("INFO  Real-ESRGAN optional and not detected; standard Lanczos scaling remains enabled")
    check("font for text cards", lambda: fontfile() or (_ for _ in ()).throw(RuntimeError("no font found")))
    print("INFO  Gemini: configured=" + str(bool(CFG.get("gemini_api_key") or os.getenv("GEMINI_API_KEY")))
          + "; live route/free entitlement not verified; requests=0")
    if CFG["upload"]:
        import upload
        check("YouTube login", upload.token_status)
        print("INFO  YouTube API/channel identity: future authorized pre-upload check required")
    try:
        from sources.cli import run_cli as _research_doctor
    except ImportError:
        print("INFO  optional free research layer unavailable")
    else:
        _research_doctor(ROOT, ["research-doctor"] + (["--reachability"] if reachability else []))
    print("Upload visibility policy: PRIVATE only; public release remains manual.")
    print("\nALL GOOD" if ok else "\nFix the FAIL lines above, then run doctor again.")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    if cmd in {"-h", "--help", "help"}:
        print("""Editorial Pro v7.5.1 commands:
  python bot.py doctor             Local dependency/config checks; --reachability probes public feeds
  python bot.py search QUERY --hours 48 --json  Explicit free research search
  python bot.py scan               Persist ranked topics without uploads
  python bot.py dossier ID         Build sourced degraded dossier; or --top 1
  python bot.py newsroom status    Inspect disabled extension flags; prepare creates local episode artifacts
  python bot.py add-url URL        Add a public lead without metadata fetch
  python bot.py plan-v3 COMMAND    Run offline Plan V3 metadata/EDL/flow contracts (no render)
  python bot.py auth               Authorize YouTube once
  python bot.py run                Run one production cycle; eligible output tiers render concurrently
  python bot.py watch              Run repeated cycles using run_every_hours
  python bot.py klip-live          Run the owner-authorized KlippingSA-only live controller route
  python bot.py style-check VIDEO  Measure editorial fingerprint; optional --profile JSON and --out JSON
  python bot.py edl-check EDL.json Validate EDL; optional --normalize and --out JSON
  python bot.py models             Show Gemini model fallback order
  python bot.py voice              Prepare/check configured voice assets
  python bot.py qa FILE [long|short]  Inspect media; write technical/visual reports and contact sheets
  python bot.py upload STAMP       Upload a previous run's QA-passing outputs as PRIVATE
  python bot.py stock-search QUERY [video|photo] Search configured stock APIs
  python bot.py stock-ingest QUERY [video|photo] [count] Download and validate stock assets
  python bot.py stock-watch        Run the configured, rate-limited stock ingestion watcher
  python bot.py x-receipt URL      Create an attributed receipt card using the X API v2
  python bot.py x-search QUERY     Search recent X posts and create receipt cards (needs X_BEARER_TOKEN/access)
  python bot.py inspect-url URL    Inspect social/video metadata only (no media download)
  python bot.py ingest-url URL --rights-confirmed  Download a permitted source and validate it
  python bot.py upscale INPUT OUTPUT [scale]  Optional Real-ESRGAN frame-by-frame video upscale
  python bot.py people-missing             List entities needing curated PNG assets
  python bot.py edit-preview               Render synthetic Phase-1, Shorts FX and long-form previews
  python bot.py face-detector-check         Diagnose optional OpenCV face-safe overlay support
  python bot.py bible-pipeline --channel CH Run full 11-stage Bible production pipeline (paper_trail|klippingsa|cold_joburg)
  python bot.py investigate "QUESTION"     Run DEV investigative documentary engine from open-ended question

Eligible output tiers render concurrently (default: 2 workers). Set max_parallel_renders=1 for sequential rendering.\nUploads are forced to PRIVATE. This program never changes a video to public as part of publication.
""")
    elif cmd in {"investigate", "--investigate"}:
        import argparse as _inv_argparse
        _inv_parser = _inv_argparse.ArgumentParser(description="Run DEV Investigative Documentary Engine from an open-ended question")
        _inv_parser.add_argument("question", help="Open-ended investigative question (e.g. 'How did R500M in procurement bypass controls?')")
        _inv_parser.add_argument("--channel", choices=["paper_trail", "klippingsa", "cold_joburg"], default="paper_trail")
        _inv_parser.add_argument("--output", default=None, help="Path to save generated investigative dossier JSON")
        _inv_parser.add_argument("--render", action="store_true", help="Also execute full pipeline render for DEV preview")
        _inv_parser.add_argument("--target-seconds", type=float, default=None)
        _inv_parser.add_argument("--format", choices=["long", "short"], default="long")
        _inv_parser.add_argument("--live", action="store_true", help="Opt-in to live external research (never uses synthetic fixtures)")
        _inv_args = _inv_parser.parse_args(sys.argv[2:])

        os.environ["SA_BOT_NO_UPLOAD"] = "1"
        os.environ["SA_BOT_NO_PUBLISH"] = "1"

        from sources.investigative_engine import run_investigation, LiveRetrievalError
        out_p = Path(_inv_args.output) if _inv_args.output else (ROOT / "dossiers" / f"{_inv_args.channel}_investigative_dossier.json")
        try:
            dossier = run_investigation(_inv_args.question, channel=_inv_args.channel, root=ROOT, output_path=out_p, live=_inv_args.live)
        except LiveRetrievalError as lre:
            print(f"LIVE_RETRIEVAL_HOLD: {lre}")
            raise SystemExit(2)
        print(f"Investigative Dossier saved: {out_p}")
        print(json.dumps({
            "topic_id": dossier["topic_id"],
            "title": dossier["title"],
            "question": dossier["question"],
            "sources_count": len(dossier["sources"]),
            "claims_count": len(dossier["claims"]),
            "contradictions_count": len(dossier["contradictions"]),
            "beats_count": len(dossier["beats"]),
            "release_gate": dossier["release_gate"],
            "publication": dossier["publication"],
        }, indent=2))

        if _inv_args.render:
            _b_res = run_bot_bible_pipeline(
                channel=_inv_args.channel,
                investigative_dossier_path=out_p,
                target_seconds=_inv_args.target_seconds,
                format_type=_inv_args.format,
            )
            print(json.dumps(_b_res, indent=2))
            raise SystemExit(0 if _b_res.get("status") == "PASS" else 3)
        raise SystemExit(0)
    elif cmd in {"bible-pipeline", "--bible-pipeline"}:
        import argparse as _b_argparse
        _b_parser = _b_argparse.ArgumentParser(description="Run full Bible pipeline")
        _b_parser.add_argument("--channel", choices=["klippingsa", "cold_joburg", "paper_trail"], default="paper_trail")
        _b_parser.add_argument("--story", default="latest")
        _b_parser.add_argument("--question", default=None, help="Open-ended investigative question to research and produce")
        _b_parser.add_argument("--investigative-dossier", default=None, help="Path to pre-built investigative dossier")
        _b_parser.add_argument("--live", action="store_true", help="Opt-in to live external research for investigative question")
        _b_parser.add_argument("--target-seconds", type=float, default=None)
        _b_parser.add_argument("--output-root", default=None)
        _b_parser.add_argument("--format", choices=["long", "short"], default="long")
        _b_args = _b_parser.parse_args(sys.argv[2:])
        _b_res = run_bot_bible_pipeline(
            channel=_b_args.channel,
            story_spec=_b_args.story,
            target_seconds=_b_args.target_seconds,
            output_root=_b_args.output_root,
            format_type=_b_args.format,
            investigative_question=_b_args.question,
            investigative_dossier_path=_b_args.investigative_dossier,
            live=_b_args.live,
        )
        print(json.dumps(_b_res, indent=2))
        raise SystemExit(0 if _b_res.get("status") == "PASS" else 3)
    elif cmd == "klip-live":
        from production_controller import run_klippingsa_live
        import argparse as _klip_argparse
        _klip_parser = _klip_argparse.ArgumentParser(prog="bot.py klip-live")
        _klip_mode = _klip_parser.add_mutually_exclusive_group()
        _klip_mode.add_argument("--public-dossier")
        _klip_mode.add_argument("--discover-fresh")
        _klip_mode.add_argument("--verify-fresh-source", action="store_true")
        _klip_mode.add_argument("--review-trace-short")
        _klip_mode.add_argument("--review-dialogue-trace")
        _klip_mode.add_argument("--publish-reviewed-short")
        _klip_mode.add_argument("--bank-status", action="store_true")
        _klip_mode.add_argument("--bank-cutoff", action="store_true")
        _klip_mode.add_argument("--prepare-recap", nargs="+", metavar="RECEIPT")
        _klip_mode.add_argument("--force-fresh", action="store_true")
        _klip_parser.add_argument("--upload-title")
        from datetime import datetime as _klip_datetime
        _klip_parser.add_argument("--publish-at", type=_klip_datetime.fromisoformat)
        _klip_args = _klip_parser.parse_args(sys.argv[2:])
        if _klip_args.prepare_recap:
            from time import monotonic as _klip_clock
            from klippingsa_daily_slots import load_schedule
            from klippingsa_recap import render_recap
            from klippingsa_story_paths import Storage

            _, _limits = load_schedule(ROOT)
            _recap = render_recap(Storage(ROOT), _klip_args.prepare_recap,
                                  deadline=_klip_clock() + _limits["assembly"])
            print(json.dumps(_recap, indent=2))
            raise SystemExit(0 if _recap["status"] == "REVIEW_REQUIRED" else 3)
        if _klip_args.bank_cutoff:
            from klippingsa_daily import stage_cutoff_bank
            _bank = stage_cutoff_bank(ROOT)
            print(json.dumps(_bank, indent=2))
            raise SystemExit(0 if _bank["status"] in {"BANK_PACKAGE_READY", "DAILY_SHORT_ALREADY_PUBLIC"} else 3)
        if _klip_args.bank_status:
            from klippingsa_short_release import approved_short_bank
            _bank = approved_short_bank(ROOT)
            print(json.dumps(_bank, indent=2))
            raise SystemExit(0 if _bank["status"] == "BANK_READY" else 3)
        if _klip_args.publish_reviewed_short:
            from klippingsa_short_release import publish_reviewed_short
            _release = publish_reviewed_short(ROOT, _klip_args.publish_reviewed_short,
                                              title=_klip_args.upload_title, explicit_release=True,
                                              publish_at=_klip_args.publish_at)
            print(json.dumps(_release, indent=2))
            raise SystemExit(0 if _release.get("status") in {"VERIFIED_PUBLIC", "SCHEDULED_PRIVATE"} else 3)
        if _klip_args.review_trace_short or _klip_args.review_dialogue_trace:
            from sources.klippingsa_trace_short import review_short
            _short = review_short(ROOT, _klip_args.review_trace_short or _klip_args.review_dialogue_trace,
                                  dialogue_batch=bool(_klip_args.review_dialogue_trace))
            print(json.dumps({key: _short[key] for key in ("status", "source_url", "manifest_path", "run_dir",
                                                           "issues", "rendered", "thumbnail", "production_ready", "extended_long",
                                                           "reason", "source_led_issue", "source_led_selection_report",
                                                           "framing_selection_report")
                              if key in _short}, indent=2))
            raise SystemExit(0 if _short.get("rendered") else 3)
        if _klip_args.force_fresh:
            from sources.klippingsa_trending import discover_recent, expand_native_handoff
            from sources.story_pipeline import StoryPipeline
            _pipeline = StoryPipeline(ROOT)
            if _pipeline.cfg.get("ENABLE_KLIPPINGSA_STORY_TRACE"):
                from klippingsa_short_release import LOCKS, publish_reviewed_short
                from sources.klippingsa_story_trace import run_ranked_topics
                from sources.klippingsa_trace_short import review_short
                _dialogue_preview = os.environ.get("SA_BOT_KLIPPINGSA_SOURCE_DIALOGUE") == "1"
                if _dialogue_preview:
                    for _name in LOCKS:
                        os.environ[_name] = "1"
                from klippingsa_daily import run_fresh_with_receipt
                _result = run_fresh_with_receipt(ROOT,
                    discover=lambda: _pipeline.discover("recent", target_channel="klippingsa"),
                    execute=lambda discovery: run_ranked_topics(ROOT, _pipeline, discovery,
                        expand=expand_native_handoff, review=review_short, release=publish_reviewed_short,
                        run_native=run_klippingsa_live,
                        review_batch=(lambda root, trace: review_short(root, trace, dialogue_batch=True))
                        if _dialogue_preview else None))
                print(json.dumps(_result, indent=2))
                raise SystemExit(0 if _result["status"] == "VERIFIED_PUBLIC" else 3)
            _discovery = discover_recent(ROOT, expand=lambda lead: expand_native_handoff(_pipeline, lead))
            if not _discovery["dossiers"]:
                print(json.dumps({"status": _discovery["status"], "handoff_path": _discovery.get("handoff_path"),
                                  "stories": _discovery["stories"]}, indent=2))
                raise SystemExit(3)
            _live_result = run_klippingsa_live(ROOT, dossier_scope=_discovery["dossiers"][0])
            print(json.dumps({"handoff_path": _discovery["handoff_path"], **_live_result}, indent=2))
            raise SystemExit(0 if _live_result.get("status") == "BOUNDED_TICK_COMPLETE" else 3)
        if _klip_args.verify_fresh_source:
            from sources.klippingsa_story_trace import research_recent
            _discovery = research_recent(ROOT)
            _trace = _discovery.get("story_trace")
            if _trace is None:
                print(json.dumps({"status": _discovery["status"], "handoff_path": _discovery["handoff_path"]}, indent=2))
                raise SystemExit(3)
            print(json.dumps({key: _trace[key] for key in ("status", "topic", "gaps", "report_path")}, indent=2))
            raise SystemExit(0 if _trace["status"] == "RESEARCH_DRAFT" else 3)
        if _klip_args.discover_fresh:
            from sources.story_pipeline import StoryPipeline
            _discovery = StoryPipeline(ROOT).discover(_klip_args.discover_fresh, target_channel="klippingsa")
            _trace = _discovery.get("story_trace") or {}
            print(json.dumps({"status": _discovery["status"], "dossiers": _discovery["dossiers"],
                              "story_trace": {key: _trace[key] for key in ("status", "report_path", "gaps") if key in _trace},
                              **{key: _discovery[key] for key in ("research_handoff", "handoff_path", "trend_checks",
                                                                  "comparison_path", "comparisons")
                                 if key in _discovery},
                              "stories": [{key: story.get(key) for key in ("title", "outcome", "reason")}
                                          for story in _discovery.get("stories", [])]}, indent=2))
            _research_ok = (_trace.get("status") == "RESEARCH_DRAFT" if _trace else bool(_discovery.get("research_handoff")))
            raise SystemExit(0 if _discovery["dossiers"] or _research_ok else 3)
        _live_result = run_klippingsa_live(ROOT, dossier_scope=_klip_args.public_dossier)
        print(json.dumps(_live_result, indent=2, ensure_ascii=False))
        raise SystemExit(0 if _live_result.get("status") == "BOUNDED_TICK_COMPLETE" else 3)
    # PLAN_V3_RUNTIME_BRIDGE_HOOK_V1
    elif cmd == "plan-v3":
        from plan_v3_runtime_bridge import run_cli as _plan_v3_run_cli
        raise SystemExit(_plan_v3_run_cli(sys.argv[2:]))
    elif cmd == "doctor":
        doctor(reachability="--reachability" in sys.argv[2:])
    elif cmd in {"search", "scan", "dossier", "add-url", "research-doctor"}:
        from sources.cli import run_cli as _research_cli
        raise SystemExit(_research_cli(ROOT, sys.argv[1:]))
    elif cmd == "cloud-production":
        from cloud_production.cli import run_cli as _cloud_cli
        raise SystemExit(_cloud_cli(ROOT, sys.argv[2:], sys.modules[__name__]))
    elif cmd == "newsroom":
        from newsroom.cli import run_cli as _newsroom_cli
        raise SystemExit(_newsroom_cli(ROOT, sys.argv[2:]))
    elif cmd == "stock-search":
        if stock_media is None or len(sys.argv) < 3:
            raise SystemExit("Usage: python bot.py stock-search <query> [video|photo]")
        q = sys.argv[2]
        kind = sys.argv[3].lower() if len(sys.argv) > 3 else "video"
        results = stock_media.search_assets(q, media_type=kind, providers=list(CFG.get("stock_providers", ["pixabay", "pexels"])), limit=5)
        print(json.dumps([{k: v for k, v in item.items() if k not in {"download_url", "download_location"}} for item in results], indent=2, ensure_ascii=False))
    elif cmd == "stock-ingest":
        if stock_media is None or len(sys.argv) < 3:
            raise SystemExit("Usage: python bot.py stock-ingest <query> [video|photo] [count]")
        q = sys.argv[2]
        kind = sys.argv[3].lower() if len(sys.argv) > 3 and sys.argv[3].lower() in {"video", "photo"} else "video"
        count_idx = 4 if len(sys.argv) > 3 and sys.argv[3].lower() in {"video", "photo"} else 3
        count = int(sys.argv[count_idx]) if len(sys.argv) > count_idx else 2
        found = stock_media.search_assets(q, media_type=kind, providers=list(CFG.get("stock_providers", ["pixabay", "pexels"])), limit=max(1, min(3, count)))
        saved = []
        for a in found:
            if a.get("error"):
                print(f"WARN {a.get('provider')}: {a['error']}")
                continue
            try:
                saved.append(stock_media.download_asset(a, ROOT / "work" / "stock_media", max_bytes=int(CFG.get("stock_max_asset_mb", 80))*1024*1024,
                                                        validate=True, ffmpeg=exe("ffmpeg"), ffprobe=exe("ffprobe"),
                                                        min_width=int(CFG.get("stock_min_width", 960)), min_height=int(CFG.get("stock_min_height", 540)),
                                                        min_fps=float(CFG.get("stock_min_fps", 23.0))))
            except Exception as exc:
                print(f"WARN skipped {a.get('asset_id')}: {str(exc)[:180]}")
        print(json.dumps([{k: v for k, v in a.items() if k not in {"download_url", "download_location"}} for a in saved], indent=2, ensure_ascii=False))
    elif cmd == "x-receipt":
        if social_receipts is None or len(sys.argv) < 3:
            raise SystemExit("Usage: python bot.py x-receipt <X-status-URL-or-post-ID>")
        post = social_receipts.fetch_post(sys.argv[2])
        saved = social_receipts.save_receipt(post, ROOT / "work" / "x_receipts")
        print(json.dumps({k: v for k, v in saved.items() if k not in {"post", "tags", "query"}}, indent=2, ensure_ascii=False))
    elif cmd == "x-search":
        if social_receipts is None or len(sys.argv) < 3:
            raise SystemExit("Usage: python bot.py x-search <query words...>")
        query = " ".join(sys.argv[2:])
        posts = social_receipts.search_recent(query, limit=10)
        saved = [social_receipts.save_receipt(post, ROOT / "work" / "x_receipts") for post in posts]
        print(json.dumps([{k: v for k, v in x.items() if k not in {"post", "tags", "query"}} for x in saved], indent=2, ensure_ascii=False))
    elif cmd == "inspect-url":
        if media_ingestion is None or len(sys.argv) < 3:
            raise SystemExit("Usage: python bot.py inspect-url <https-url>  (metadata only; no media downloaded)")
        print(json.dumps(media_ingestion.extract_url_metadata(sys.argv[2], ytdlp=exe("yt-dlp")), indent=2, ensure_ascii=False))
    elif cmd == "ingest-url":
        if media_ingestion is None or len(sys.argv) < 3:
            raise SystemExit("Usage: python bot.py ingest-url <https-url> --rights-confirmed")
        confirmed = "--rights-confirmed" in sys.argv[3:]
        result = media_ingestion.download_permitted_url(sys.argv[2], ROOT / "work" / "ingested_media", rights_confirmed=confirmed, ytdlp=exe("yt-dlp"))
        print(f"Downloaded and validated: {result}")
    elif cmd == "upscale":
        if super_resolution is None or len(sys.argv) < 4:
            raise SystemExit("Usage: python bot.py upscale <input.mp4> <output.mp4> [scale=2]")
        scale = int(sys.argv[4]) if len(sys.argv) > 4 else int(CFG.get("realesrgan_scale", 2))
        model = str(CFG.get("realesrgan_model", "realesrgan-x4plus"))
        exe_path = CFG.get("realesrgan_executable")
        result = super_resolution.upscale_video(sys.argv[2], sys.argv[3], ffmpeg=exe("ffmpeg"), ffprobe=exe("ffprobe"),
                                                executable=exe_path, model=model, scale=scale)
        print(f"AI-upscaled video saved: {result}")
    elif cmd == "stock-watch":
        if stock_media is None:
            raise SystemExit("stock_media.py is missing")
        queries = [str(q).strip() for q in CFG.get("stock_ingestion_queries", []) if str(q).strip()]
        if not queries:
            raise SystemExit("Add a small list of stock_ingestion_queries to config.json before running stock-watch")
        interval = max(30, int(CFG.get("stock_ingestion_interval_minutes", 360)))
        per_query = max(1, min(2, int(CFG.get("stock_ingestion_items_per_query", 2))))
        print("Stock ingestion watcher started. Press Ctrl+C to stop. Only stock-provider media is downloaded automatically.")
        try:
            while True:
                for q in queries:
                    found = stock_media.search_assets(q, media_type="video", providers=list(CFG.get("stock_providers", ["pixabay", "pexels"])), limit=per_query)
                    count = 0
                    for a in found:
                        if a.get("error") or count >= per_query:
                            continue
                        try:
                            stock_media.download_asset(a, ROOT / "work" / "stock_media", max_bytes=int(CFG.get("stock_max_asset_mb", 80))*1024*1024,
                                                       validate=True, ffmpeg=exe("ffmpeg"), ffprobe=exe("ffprobe"),
                                                       min_width=int(CFG.get("stock_min_width", 960)), min_height=int(CFG.get("stock_min_height", 540)),
                                                       min_fps=float(CFG.get("stock_min_fps", 23.0)))
                            count += 1
                        except Exception as exc:
                            log("stock-watch asset skipped:", str(exc)[:150])
                    log(f"stock-watch query complete: {q!r}; downloaded {count}")
                time.sleep(interval * 60)
        except KeyboardInterrupt:
            print("Stock watcher stopped.")
    elif cmd == "auth":
        import upload
        upload.youtube()
        print("YouTube authorised. Upload visibility is still forced to PRIVATE.")
    elif cmd == "people-missing":
        if entity_assets is None:
            print("Entity asset module is unavailable; copy entity_assets.py into the project folder.")
            raise SystemExit(2)
        missing = entity_assets.list_missing(ROOT, limit=200)
        if not missing:
            print("No missing entity PNGs recorded. Missing-entity history: work/entity_assets/missing_entities.jsonl")
        else:
            print("Entities with no curated PNG asset (add exact-name files to assets/people/):")
            for row in missing:
                print(f"- {row.get('name')} | type={row.get('type','unknown')} | public_status={row.get('public_status','unknown')} | last_seen={datetime.datetime.fromtimestamp(float(row.get('time',0))).isoformat(timespec='minutes') if row.get('time') else 'unknown'}")
        print("Curated PNG folder: " + str(ROOT / "assets" / "people"))
    elif cmd == "face-detector-check":
        if edit_compiler is None:
            print(json.dumps({"available": False, "reason": "edit_compiler.py is missing"}, indent=2))
            raise SystemExit(2)
        print(json.dumps(edit_compiler.face_detector_status(), indent=2, ensure_ascii=False))
    elif cmd == "edit-preview":
        if fx_library is None or edit_compiler is None:
            print("Edit Director modules are unavailable; extract the complete Phase-1 patch first.")
            raise SystemExit(2)
        try:
            from PIL import Image, ImageDraw
            style = fx_library.load_style(ROOT / "style.json")
            preview_dir = OUT / "edit_preview"; preview_dir.mkdir(parents=True, exist_ok=True)
            # Synthetic placeholder portrait: deliberately not a real person or a fetched image.
            portrait_path = preview_dir / "sample_portrait_placeholder.png"
            if not portrait_path.is_file():
                portrait = Image.new("RGBA", (320, 420), (32, 201, 151, 255))
                pd = ImageDraw.Draw(portrait)
                pd.ellipse((105, 52, 215, 162), fill=(16, 18, 23, 255))
                pd.rounded_rectangle((60, 170, 260, 390), radius=64, fill=(16, 18, 23, 255))
                pd.ellipse((18, 5, 108, 95), fill=(255, 200, 87, 220))
                portrait.save(portrait_path)
            specs = [
                ("pullup", lambda p: fx_library.render_pullup_card(p, label="SAMPLE ENTITY", role="SYNTHETIC PLACEHOLDER", image_path=portrait_path, width=540, height=340, style=style)),
                ("lower_third", lambda p: fx_library.render_lower_third(p, label="SPEAKER NAME", role="SOURCE · DATE", width=900, height=190, style=style)),
                ("chapter", lambda p: fx_library.render_chapter_tag(p, text="WHAT HAPPENED NEXT", width=900, height=150, style=style)),
                ("quote", lambda p: fx_library.render_quote_card(p, text="The speaker's exact words go here", source="Source video · 2026", width=1000, height=240, style=style)),
            ]
            events = []
            for i, (label, make) in enumerate(specs):
                png = preview_dir / f"{label}.png"; make(png)
                events.append({"png": str(png), "start": 2.5+i*4.0, "end": 5.7+i*4.0, "label": label, "hook_guard_seconds": 0})
            base = preview_dir / "edit_preview_base.mp4"; final_preview = preview_dir / "edit_preview_20s.mp4"
            cmdline = [exe("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=0x20242b:s=1920x1080:r=30:d=20", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=20", "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(base)]
            run(cmdline)
            shutil.copy2(base, final_preview)
            info = edit_compiler.overlay_events(final_preview, events, ffmpeg=exe("ffmpeg"), ffprobe=exe("ffprobe"), kind="long", crf=20, preset="ultrafast", log_fn=log, allow_unverified_placement=True)
            contact = Image.new("RGB", (1200, 700), (28, 31, 38)); draw = ImageDraw.Draw(contact)
            for i, (label, _make) in enumerate(specs):
                with Image.open(preview_dir / f"{label}.png") as asset:
                    asset = asset.convert("RGBA"); asset.thumbnail((540, 250))
                    x = 35 + (i%2)*590; y = 30 + (i//2)*330
                    contact.paste(asset, (x,y), asset)
                    draw.text((x, y+260), label.replace("_", " ").upper(), fill=(255,255,255))
            contact_path = preview_dir / "edit_preview_contact_sheet.png"; contact.save(contact_path)
            shorts_preview = None
            if shorts_effects is not None:
                try:
                    shorts_preview = shorts_effects.render_effect_preview(preview_dir, ffmpeg=exe("ffmpeg"), ffprobe=exe("ffprobe"),
                        fx_library_module=fx_library, edit_compiler_module=edit_compiler, style=style, log_fn=log)
                except Exception as preview_exc:
                    log("Shorts effect preview failed safely:", str(preview_exc)[:240])
                    shorts_preview = {"status": "fallback", "reason": str(preview_exc)[:240]}
            long_preview = None
            if longform_pacing is not None:
                try:
                    long_preview = longform_pacing.render_preview(preview_dir, ffmpeg=exe("ffmpeg"), ffprobe=exe("ffprobe"),
                        fx_library_module=fx_library, edit_compiler_module=edit_compiler, style=style, log_fn=log)
                except Exception as long_preview_exc:
                    log("Long-form pacing preview failed safely:", str(long_preview_exc)[:240])
                    long_preview = {"status": "fallback", "reason": str(long_preview_exc)[:240]}
            print(json.dumps({"video": str(final_preview), "contact_sheet": str(contact_path),
                              "face_detector": edit_compiler.face_detector_status(),
                              "overlay_result": info, "shorts_effect_preview": shorts_preview,
                              "longform_pacing_preview": long_preview}, indent=2, ensure_ascii=False))
        except Exception as exc:
            print("Edit preview failed safely:", str(exc)[:400]); raise SystemExit(1)
    elif cmd == "models":
        print("Models in the order the bot will try them:\n" + "\n".join(gemini_models_report(refresh=True)))
    elif cmd == "voice":
        get_voice()
        print("Voice files are ready in the 'voices' folder. If narration still fails, run: pip install piper-tts")
    elif cmd == "qa":
        if len(sys.argv) < 3:
            print("Usage: python bot.py qa path/to/video.mp4 [long|short]")
            raise SystemExit(2)
        media = Path(sys.argv[2])
        if not media.is_absolute():
            media = ROOT / media
        kind = sys.argv[3].lower() if len(sys.argv) > 3 else ("short" if "short" in media.stem.lower() else "long")
        if kind not in {"long", "short"}:
            print("The QA profile must be 'long' or 'short'.")
            raise SystemExit(2)
        report = qa_report(media, kind)
        print(json.dumps(report, indent=2, ensure_ascii=False))
        raise SystemExit(1 if report.get("critical_failures") else 0)
    elif cmd == "style-check":
        # Opt-in diagnostic tool. It is deliberately not imported by the normal production path.
        from style_fingerprint import run_cli as _style_check_cli
        raise SystemExit(_style_check_cli(sys.argv[2:]))
    elif cmd == "edl-check":
        if len(sys.argv) < 3:
            print("Usage: python bot.py edl-check path/to/edl.json [--normalize] [--out path/to/output.json]")
            raise SystemExit(2)
        from edl_contract import validate_edl as _validate_edl
        edl_path = Path(sys.argv[2])
        if not edl_path.is_absolute():
            edl_path = ROOT / edl_path
        if not edl_path.is_file():
            print("EDL file not found: " + str(edl_path))
            raise SystemExit(2)
        try:
            with edl_path.open("r", encoding="utf-8") as _stream:
                _edl = json.load(_stream)
        except json.JSONDecodeError as _exc:
            print("Invalid EDL JSON: " + str(_exc))
            raise SystemExit(2)
        _remaining = sys.argv[3:]
        _normalize_requested = "--normalize" in _remaining
        _out_path = None
        if "--out" in _remaining:
            _out_index = _remaining.index("--out") + 1
            if _out_index >= len(_remaining) or _remaining[_out_index].startswith("--"):
                print("--out requires a file path")
                raise SystemExit(2)
            _out_path = Path(_remaining[_out_index])
            if not _out_path.is_absolute():
                _out_path = ROOT / _out_path
        if _normalize_requested:
            from edl_normalize import edl_normalize as _edl_normalize
            try:
                _edl = _edl_normalize(_edl)
            except Exception as _exc:
                print("EDL normalization failed safely: " + str(_exc)[:300])
                raise SystemExit(1)
            _validation_errors = _validate_edl(_edl)
            if _out_path is None:
                _out_path = edl_path.with_name(edl_path.stem + ".normalized.json")
            _out_path.parent.mkdir(parents=True, exist_ok=True)
            _out_path.write_text(json.dumps(_edl, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        else:
            _validation_errors = _validate_edl(_edl)
        print(json.dumps({
            "valid": not _validation_errors,
            "errors": _validation_errors,
            "normalized_output": str(_out_path.resolve()) if _normalize_requested and _out_path else None
        }, indent=2, ensure_ascii=False))
        raise SystemExit(1 if _validation_errors else 0)
    elif cmd == "upload":
        if len(sys.argv) < 3:
            print("Usage: python bot.py upload YYYYMMDD_HHMM")
            raise SystemExit(2)
        upload_stamp(sys.argv[2])
    elif cmd == "autonomous-live":
        import argparse as _al_argparse
        _al_parser = _al_argparse.ArgumentParser()
        _al_parser.add_argument("command")
        _al_parser.add_argument("--channel", default="paper_trail")
        _al_parser.add_argument("--story", default="latest")
        _al_parser.add_argument("--force-rerender", action="store_true")
        _al_args = _al_parser.parse_args(sys.argv[1:])
        _al_res = run_autonomous_live_pipeline(
            channel=_al_args.channel,
            story_spec=_al_args.story,
            skip_render_if_verified=not _al_args.force_rerender,
        )
        print(json.dumps(_al_res, indent=2, ensure_ascii=False))
        raise SystemExit(0)
    elif cmd == "watch":
        while True:
            cycle()
            time.sleep(max(1, float(CFG["run_every_hours"])) * 3600)
    elif cmd == "run":
        cycle()
    else:
        print(f"Unknown command: {cmd}. Run `python bot.py --help` for usage.")
        raise SystemExit(2)
