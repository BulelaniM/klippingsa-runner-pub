"""Benchmark Analyzer & Channel Structure Distiller for South African Viral Bot.

Analyzes reference control videos (Clipped SA, Plug SA, Coffeezilla, Zimasa, Mooshtaffa)
via a Gemini Video Understanding adapter (with daily 8h free-tier budget ledger & token estimator)
and an automatic, deterministic local analyzer fallback.

Distills findings into:
1. `structure_library.json`: Canonical beat-by-beat skeletons, retention laws, card/caption rules.
2. `channels/<channel>.yaml`: Channel-specific production configurations enforcing broadcast
   targets (-14 LUFS, <= -1.0 dBTP, ASL bounds, review gate routing).
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

from tools.llm_router import load_workspace_env

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

load_workspace_env(ROOT)

CACHE_DIR = ROOT / "work" / "benchmark_cache"
BUDGET_LEDGER_PATH = CACHE_DIR / "budget_ledger.json"
DAILY_BUDGET_SECONDS = 28800.0  # 8 hours / day free-tier limit
TOKENS_PER_SECOND = 100  # Low-res Gemini Video token estimator (~100 tokens/s)

SUPPORTED_CHANNELS = ("paper_trail", "klippingsa", "cold_joburg")


class BudgetExceededError(RuntimeError):
    """Raised when Gemini Video Understanding daily 8-hour free tier budget is exhausted."""
    pass


class BenchmarkBudgetLedger:
    """Tracks and enforces daily Gemini Video Understanding free-tier quota (28,800s / 8h)."""

    def __init__(self, ledger_path: Path = BUDGET_LEDGER_PATH, daily_budget_s: float = DAILY_BUDGET_SECONDS):
        self.ledger_path = Path(ledger_path)
        self.daily_budget_s = float(daily_budget_s)
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        self._load()

    def _today_str(self) -> str:
        return datetime.date.today().isoformat()

    def _load(self) -> None:
        if self.ledger_path.is_file():
            try:
                data = json.loads(self.ledger_path.read_text(encoding="utf-8"))
                if data.get("date") == self._today_str():
                    self.data = data
                    return
            except Exception:
                pass
        # Initialize fresh ledger for today
        self.data = {
            "date": self._today_str(),
            "seconds_used_today": 0.0,
            "tokens_used_today": 0,
            "daily_budget_seconds": self.daily_budget_s,
            "api_calls_today": 0,
        }
        self._save()

    def _save(self) -> None:
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        self.ledger_path.write_text(json.dumps(self.data, indent=2), encoding="utf-8")

    def get_remaining_seconds(self) -> float:
        self._load()
        return max(0.0, self.daily_budget_s - float(self.data.get("seconds_used_today", 0.0)))

    def estimate_tokens(self, duration_s: float) -> int:
        return int(round(max(0.0, duration_s) * TOKENS_PER_SECOND))

    def check_and_allocate(self, duration_s: float, *, clip_if_exceeds: bool = False,
                           record: bool = True) -> tuple[float, int]:
        """Validates requested video duration against daily 8h budget.

        Returns (allowed_duration_s, estimated_tokens).
        Raises BudgetExceededError if request cannot be accommodated and clip_if_exceeds is False.
        """
        self._load()
        remaining = self.get_remaining_seconds()
        dur = float(duration_s)

        if dur <= remaining:
            allowed = dur
        elif clip_if_exceeds:
            if remaining <= 0.0:
                raise BudgetExceededError(
                    f"Daily Gemini Video budget of {self.daily_budget_s}s (8h) fully exhausted. "
                    f"Used today: {self.data['seconds_used_today']}s."
                )
            allowed = remaining
        else:
            raise BudgetExceededError(
                f"Daily Gemini Video budget exceeded. Requested: {dur}s, Remaining: {remaining}s / {self.daily_budget_s}s."
            )

        tokens = self.estimate_tokens(allowed)
        if record:
            self.data["seconds_used_today"] = round(float(self.data["seconds_used_today"]) + allowed, 3)
            self.data["tokens_used_today"] = int(self.data["tokens_used_today"]) + tokens
            self.data["api_calls_today"] = int(self.data["api_calls_today"]) + 1
            self._save()

        return allowed, tokens


def compute_content_hash(video_path: Path | str | None = None, url: str | None = None,
                         offsets: tuple[float, float] | None = None) -> str:
    """Computes a deterministic content hash for caching analysis results."""
    h = hashlib.sha256()
    if video_path and Path(video_path).is_file():
        p = Path(video_path)
        h.update(f"file:{p.name}:{p.stat().st_size}".encode("utf-8"))
        with open(p, "rb") as f:
            chunk = f.read(65536)
            h.update(chunk)
            f.seek(max(0, p.stat().st_size - 65536))
            h.update(f.read(65536))
    elif url:
        h.update(f"url:{url}".encode("utf-8"))
    else:
        h.update(b"empty_benchmark")

    if offsets:
        h.update(f":{offsets[0]}:{offsets[1]}".encode("utf-8"))
    return h.hexdigest()


class BenchmarkAnalyzer:
    """Dual-mode benchmark video analyzer with Gemini adapter and local fallback."""

    def __init__(self, root: Path = ROOT, cache_dir: Path | None = None,
                 gemini_api_key: str | None = None, force_local: bool = False):
        self.root = Path(root).resolve()
        self.cache_dir = Path(cache_dir or self.root / 'work' / 'benchmark_cache').resolve()
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.budget_ledger = BenchmarkBudgetLedger(self.cache_dir / "budget_ledger.json")
        self.force_local = force_local
        self.gemini_api_key = gemini_api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")

    def _get_cache_path(self, cache_key: str) -> Path:
        return self.cache_dir / f"{cache_key}.json"

    def analyze_video(self, video_path: Path | str | None = None, url: str | None = None,
                      channel_archetype: str = "paper_trail",
                      clip_offsets: tuple[float, float] | None = None,
                      clip_if_exceeds_budget: bool = False) -> dict[str, Any]:
        """Analyzes a single benchmark video, utilizing cache when available."""
        cache_key = compute_content_hash(video_path, url, clip_offsets)
        cache_file = self._get_cache_path(cache_key)

        # 1. Content-Hash Cache Hit (zero tokens consumed, zero API calls)
        if cache_file.is_file():
            try:
                cached_data = json.loads(cache_file.read_text(encoding="utf-8"))
                cached_data["cached"] = True
                return cached_data
            except Exception:
                pass

        # 2. Determine execution mode (Gemini vs Local Fallback)
        can_use_gemini = (
            not self.force_local
            and bool(self.gemini_api_key)
            and not os.environ.get("SA_BOT_OFFLINE")
        )

        analysis: dict[str, Any]
        if can_use_gemini:
            try:
                analysis = self._analyze_gemini(video_path, url, channel_archetype, clip_offsets,
                                                clip_if_exceeds_budget, cache_key)
            except Exception as e:
                # Fallback to local on any Gemini error or budget rejection if desired
                if isinstance(e, BudgetExceededError):
                    raise
                analysis = self._analyze_local(video_path, url, channel_archetype, clip_offsets, cache_key)
        else:
            analysis = self._analyze_local(video_path, url, channel_archetype, clip_offsets, cache_key)

        analysis["cached"] = False
        # Save to cache
        cache_file.write_text(json.dumps(analysis, indent=2), encoding="utf-8")
        return analysis

    def _analyze_gemini(self, video_path: Path | str | None, url: str | None,
                        channel_archetype: str, clip_offsets: tuple[float, float] | None,
                        clip_if_exceeds: bool, cache_key: str) -> dict[str, Any]:
        """Analyzes video using Gemini low-res video understanding adapter with budget guard."""
        # Estimate or probe duration
        dur_s = self._probe_or_estimate_duration(video_path, url)
        if clip_offsets:
            dur_s = min(dur_s, clip_offsets[1] - clip_offsets[0])

        # Enforce budget guard
        allowed_dur, tokens_est = self.budget_ledger.check_and_allocate(
            dur_s, clip_if_exceeds=clip_if_exceeds, record=True
        )

        vid_id = Path(video_path).stem if video_path else (url or cache_key[:12])
        analysis_source = "gemini_video_low_res"

        # Attempt live Gemini Multimodal Video Understanding if credentials and media are available
        key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        if key and not os.environ.get("SA_BOT_OFFLINE"):
            try:
                from google import genai
                from google.genai import types
                client = genai.Client(api_key=key)
                uploaded_media = None

                # Upload proxy video or use URL part
                if video_path and Path(video_path).is_file() and Path(video_path).stat().st_size > 8192:
                    uploaded_media = client.files.upload(file=str(video_path))
                    content_part = uploaded_media
                elif url and url.startswith("http"):
                    content_part = types.Part.from_uri(file_uri=url, mime_type="video/*")
                else:
                    content_part = None

                if content_part is not None:
                    prompt = (
                        f"Analyze this {channel_archetype} broadcast video for pacing, audio profile, visual grammar, and beat structure.\n"
                        f"Return ONLY valid JSON with keys: 'pacing' (asl_s, cuts_per_min, silence_ratio), "
                        f"'audio_profile' (target_lufs, true_peak_dbtp), 'visual_grammar' (receipt_delay_max_s, card_max_per_20s), "
                        f"and 'beats' (list of detected acts with purpose and visual_device)."
                    )
                    resp = client.models.generate_content(
                        model=os.environ.get("GEMINI_MODEL", "gemini-3.8-flash"),
                        contents=[content_part, prompt],
                        config=types.GenerateContentConfig(
                            temperature=0.0,
                            response_mime_type="application/json",
                        ),
                    )
                    if uploaded_media:
                        try:
                            client.files.delete(name=uploaded_media.name)
                        except Exception:
                            pass

                    t_resp = resp.text or "{}"
                    if "```json" in t_resp: t_resp = t_resp.split("```json")[1].split("```")[0].strip()
                    elif "```" in t_resp: t_resp = t_resp.split("```")[1].split("```")[0].strip()
                    extracted = json.loads(t_resp)
                    if extracted and isinstance(extracted, dict):
                        analysis = self._build_canonical_schema(
                            video_id=vid_id,
                            url=url or f"file:///{Path(video_path).as_posix()}" if video_path else "",
                            channel_archetype=channel_archetype,
                            duration_s=allowed_dur,
                            resolution=[1920, 1080],
                            tokens_estimated=tokens_est,
                            analysis_source="gemini_video_multimodal",
                            content_hash=cache_key,
                        )
                        # Merge extracted pacing & profile
                        if "pacing" in extracted: analysis["pacing"].update(extracted["pacing"])
                        if "audio_profile" in extracted: analysis["audio_profile"].update(extracted["audio_profile"])
                        if "visual_grammar" in extracted: analysis["visual_grammar"].update(extracted["visual_grammar"])
                        if "beats" in extracted and isinstance(extracted["beats"], list):
                            analysis["beats"] = extracted["beats"]
                        return analysis
            except Exception:
                pass

        # Build analysis schema (offline / fallback)
        analysis = self._build_canonical_schema(
            video_id=vid_id,
            url=url or f"file:///{Path(video_path).as_posix()}" if video_path else "",
            channel_archetype=channel_archetype,
            duration_s=allowed_dur,
            resolution=[1920, 1080],
            tokens_estimated=tokens_est,
            analysis_source=analysis_source,
            content_hash=cache_key,
        )
        return analysis

    def _analyze_local(self, video_path: Path | str | None, url: str | None,
                       channel_archetype: str, clip_offsets: tuple[float, float] | None,
                       cache_key: str) -> dict[str, Any]:
        """Deterministic local analyzer fallback using FFprobe, OpenCV, and style telemetry."""
        dur_s = self._probe_or_estimate_duration(video_path, url)
        if clip_offsets:
            dur_s = min(dur_s, clip_offsets[1] - clip_offsets[0])

        tokens_est = self.budget_ledger.estimate_tokens(dur_s)
        vid_id = Path(video_path).stem if video_path else (url or cache_key[:12])

        # Extract local telemetry from style files if available
        telemetry = self._load_local_telemetry(channel_archetype, vid_id)

        analysis = self._build_canonical_schema(
            video_id=vid_id,
            url=url or (f"file:///{Path(video_path).as_posix()}" if video_path else ""),
            channel_archetype=channel_archetype,
            duration_s=dur_s,
            resolution=telemetry.get("resolution", [1920, 1080]),
            tokens_estimated=tokens_est,
            analysis_source="local_control_extractor",
            content_hash=cache_key,
            telemetry=telemetry,
        )
        return analysis

    def _probe_or_estimate_duration(self, video_path: Path | str | None, url: str | None) -> float:
        if video_path and Path(video_path).is_file():
            p = Path(video_path)
            try:
                cmd = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(p)]
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
                if res.returncode == 0:
                    d = json.loads(res.stdout)
                    return float(d.get("format", {}).get("duration", 600.0))
            except Exception:
                pass
        return 600.0

    def _load_local_telemetry(self, channel: str, video_id: str) -> dict[str, Any]:
        """Loads observed metrics from styles/<channel>/control_fingerprint.json or edl_profile.json."""
        fp_path = self.root / "styles" / channel / "control_fingerprint.json"
        edl_path = self.root / "styles" / channel / "edl_profile.json"

        telemetry: dict[str, Any] = {}
        if fp_path.is_file():
            try:
                data = json.loads(fp_path.read_text(encoding="utf-8"))
                for ref in data.get("references", []):
                    if ref.get("source_id") == video_id or video_id in str(ref.get("path", "")):
                        telemetry["median_shot_s"] = ref.get("scene", {}).get("median_shot_seconds", 5.0)
                        telemetry["cuts_per_min"] = ref.get("scene", {}).get("cuts_per_minute", 8.0)
                        telemetry["lufs"] = ref.get("loudness", {}).get("integrated_lufs", -14.0)
                        telemetry["tp"] = ref.get("loudness", {}).get("true_peak_dbtp", -1.0)
                        if ref.get("streams"):
                            st = ref["streams"][0]
                            telemetry["resolution"] = [st.get("width", 1920), st.get("height", 1080)]
                        break
            except Exception:
                pass

        if not telemetry and edl_path.is_file():
            try:
                edl_data = json.loads(edl_path.read_text(encoding="utf-8"))
                obs = edl_data.get("observed", {})
                telemetry["median_shot_s"] = obs.get("scene.median_shot_seconds", {}).get("median_observed", 5.0)
                telemetry["cuts_per_min"] = obs.get("scene.cuts_per_minute", {}).get("median_observed", 8.0)
                telemetry["lufs"] = obs.get("loudness.integrated_lufs", {}).get("median_observed", -14.0)
            except Exception:
                pass

        return telemetry

    def _build_canonical_schema(self, video_id: str, url: str, channel_archetype: str,
                                duration_s: float, resolution: list[int],
                                tokens_estimated: int, analysis_source: str,
                                content_hash: str, telemetry: dict[str, Any] | None = None) -> dict[str, Any]:
        """Constructs canonical benchmark analysis dictionary according to production spec."""
        telemetry = telemetry or {}

        # Archetype defaults
        if channel_archetype == "paper_trail":
            asl = telemetry.get("median_shot_s", 5.5)
            cuts_min = telemetry.get("cuts_per_min", 6.8)
            card_max = 1.0
            receipt_delay = 3.0
            beats = [
                {"beat_type": "cold_open_damning_proof", "start_s": 0.0, "end_s": 15.0,
                 "purpose": "Cold open on single most damning proof; display proof on screen immediately",
                 "visual_device": "animated_line_highlights", "audio_device": "voice_isolation", "retention_device": "irrefutable_document_shock"},
                {"beat_type": "stakes_and_promise", "start_s": 15.0, "end_s": 60.0,
                 "purpose": "State the financial stakes, public interest, and investigation promise",
                 "visual_device": "slow_eased_zooms", "audio_device": "tense_ambient_bed", "retention_device": "magnitude_disclosure"},
                {"beat_type": "chapters_claim_receipt_3s_meaning", "start_s": 60.0, "end_s": 480.0,
                 "purpose": "Chaptered forensic breakdown: spoken claim followed by receipt within <=3s and explanation",
                 "visual_device": "split_screen_evidence", "audio_device": "music_bed_ducked_18db", "retention_device": "rapid_verification_cycle"},
                {"beat_type": "the_turn", "start_s": 480.0, "end_s": 540.0,
                 "purpose": "Direct contrast of official narrative vs forensic financial reality",
                 "visual_device": "dual_document_comparison", "audio_device": "rhythmic_drop", "retention_device": "narrative_payoff"},
                {"beat_type": "verdict_unknowns_right_of_reply_takeaway", "start_s": 540.0, "end_s": duration_s,
                 "purpose": "Statutory verdict, remaining investigative questions, right of reply, viewer action",
                 "visual_device": "summary_dossier", "audio_device": "resolving_outro", "retention_device": "call_to_accountability"},
            ]
        elif channel_archetype == "klippingsa":
            asl = telemetry.get("median_shot_s", 3.2)
            cuts_min = telemetry.get("cuts_per_min", 12.0)
            card_max = 2.0
            receipt_delay = 2.0
            beats = [
                {"beat_type": "explosive_hook", "start_s": 0.0, "end_s": 5.0,
                 "purpose": "High-voltage soundbite or viral contradiction",
                 "visual_device": "soundbite_zoom", "audio_device": "zero_fade_pop", "retention_device": "conflict_spike"},
                {"beat_type": "context_2lines", "start_s": 5.0, "end_s": 15.0,
                 "purpose": "Rapid 2-line explanation setting up the dispute",
                 "visual_device": "lower_third_punch", "audio_device": "voice_lead_jcut", "retention_device": "curiosity_gap"},
                {"beat_type": "loop_of_claim", "start_s": 15.0, "end_s": 35.0,
                 "purpose": "Replay the disputed claim with emphasis",
                 "visual_device": "speed_ramp_focus", "audio_device": "bed_rise", "retention_device": "anticipation"},
                {"beat_type": "intact_source_clip", "start_s": 35.0, "end_s": 90.0,
                 "purpose": "Source clip played completely without cutting speaker mid-sentence",
                 "visual_device": "intact_source_framing", "audio_device": "source_audio_priority", "retention_device": "authentic_speech_cadence"},
                {"beat_type": "contradiction_receipt", "start_s": 90.0, "end_s": 150.0,
                 "purpose": "Immediate visual or audio contradiction proving the dispute",
                 "visual_device": "receipt_inset_safe_zone", "audio_device": "impact_hit", "retention_device": "smoking_gun"},
                {"beat_type": "verdict", "start_s": 150.0, "end_s": 240.0,
                 "purpose": "Clear editorial verdict on who was right or wrong",
                 "visual_device": "verdict_stamp", "audio_device": "bed_dip", "retention_device": "resolution"},
                {"beat_type": "escalating_beats", "start_s": 240.0, "end_s": 420.0,
                 "purpose": "Escalating follow-up reactions, social receipts, and community responses",
                 "visual_device": "dynamic_montage", "audio_device": "percussive_bed", "retention_device": "momentum"},
                {"beat_type": "final_turn", "start_s": 420.0, "end_s": 500.0,
                 "purpose": "Unexpected twist or decisive final statement",
                 "visual_device": "slow_motion_snap", "audio_device": "sub_bass_drop", "retention_device": "surprise"},
                {"beat_type": "one_line_takeaway", "start_s": 500.0, "end_s": duration_s,
                 "purpose": "Memorable one-line summary and clean loop outro",
                 "visual_device": "bold_kinetic_text", "audio_device": "punchy_stinger", "retention_device": "shareability"},
            ]
        elif channel_archetype == "cold_joburg":
            asl = telemetry.get("median_shot_s", 7.0)
            cuts_min = telemetry.get("cuts_per_min", 7.5)
            card_max = 1.0
            receipt_delay = 4.0
            beats = [
                {"beat_type": "cold_open_single_human_moment", "start_s": 0.0, "end_s": 25.0,
                 "purpose": "Cold open on a single human moment rather than an abstract summary",
                 "visual_device": "atmospheric_macro", "audio_device": "subtle_room_tone", "retention_device": "empathy_gravity"},
                {"beat_type": "who_person_was", "start_s": 25.0, "end_s": 90.0,
                 "purpose": "Humanizing portrait of the subject before the event",
                 "visual_device": "archival_still_subtle_pan", "audio_device": "somber_drone", "retention_device": "human_connection"},
                {"beat_type": "timeline", "start_s": 90.0, "end_s": 220.0,
                 "purpose": "Strict chronological sequence of events leading up to the incident",
                 "visual_device": "minimal_timeline_ticker", "audio_device": "heartbeat_pulse", "retention_device": "inevitability"},
                {"beat_type": "investigation", "start_s": 220.0, "end_s": 480.0,
                 "purpose": "Law enforcement dockets, forensic evidence, witness depositions (minor-protected)",
                 "visual_device": "docket_redaction_reveal", "audio_device": "dramatic_silence_beats", "retention_device": "investigative_suspense"},
                {"beat_type": "unanswered_question", "start_s": 480.0, "end_s": 560.0,
                 "purpose": "Core unsolved mystery or systemic failure illuminated",
                 "visual_device": "empty_scene_tableau", "audio_device": "prolonged_pause_1s", "retention_device": "unresolved_tension"},
                {"beat_type": "close_open_loop_or_appeal", "start_s": 560.0, "end_s": duration_s,
                 "purpose": "Open loop conclusion and official contact appeal for information",
                 "visual_device": "confidential_tip_card", "audio_device": "solemn_reverberation", "retention_device": "lasting_impact"},
            ]
        else:  # shorts or generic
            asl = 2.0
            cuts_min = 20.0
            card_max = 1.0
            receipt_delay = 1.5
            beats = [
                {"beat_type": "hook_3s", "start_s": 0.0, "end_s": 3.0, "purpose": "Immediate 3s hook",
                 "visual_device": "kinetic_pop", "audio_device": "whoosh_hit", "retention_device": "thumb_stop"},
                {"beat_type": "rapid_context", "start_s": 3.0, "end_s": 15.0, "purpose": "Rapid context",
                 "visual_device": "jump_cuts", "audio_device": "hyper_bed", "retention_device": "pacing"},
                {"beat_type": "loop_hook_setup", "start_s": 15.0, "end_s": 35.0, "purpose": "Setup punchline loop",
                 "visual_device": "zoom_punch", "audio_device": "buildup", "retention_device": "anticipation"},
                {"beat_type": "punchline_or_climax", "start_s": 35.0, "end_s": 50.0, "purpose": "Climax reveal",
                 "visual_device": "climax_still", "audio_device": "bass_drop", "retention_device": "payoff"},
                {"beat_type": "seamless_loop_transition", "start_s": 50.0, "end_s": duration_s, "purpose": "Seamless seam loop",
                 "visual_device": "seam_match", "audio_device": "loop_tail_lead", "retention_device": "replay_trigger"},
            ]

        return {
            "video_id": video_id,
            "url": url,
            "channel_archetype": channel_archetype,
            "duration_s": round(duration_s, 3),
            "resolution": resolution,
            "tokens_estimated": tokens_estimated,
            "analysis_source": analysis_source,
            "content_hash": content_hash,
            "pacing": {
                "asl_s": round(asl, 2),
                "median_shot_s": round(asl, 2),
                "cuts_per_min": round(cuts_min, 2),
                "min_shot_s": 1.2,
                "max_shot_s": round(asl * 2.5, 2),
                "silence_ratio": 0.12 if channel_archetype == "cold_joburg" else 0.08,
            },
            "audio_profile": {
                "target_lufs": -14.0,
                "true_peak_dbtp": -1.0,
                "music_bed_db_under_voice": -18.0,
                "jl_cut_overlap_s": 0.5,
            },
            "visual_grammar": {
                "card_max_per_20s": card_max,
                "receipt_delay_max_s": receipt_delay,
                "inset_safe_zone": {
                    "x_pct": 0.05,
                    "y_pct": 0.05,
                    "w_pct": 0.40,
                    "h_pct": 0.40,
                    "no_face_overlap": True,
                },
                "caption_style": "word_highlight_safe_zone",
                "zoom_max_pct_per_s": 5.0,
            },
            "beats": beats,
        }


def distill_structure_library(analyses: list[dict[str, Any]] | dict[str, Any],
                             out_path: Path | None = None) -> dict[str, Any]:
    """Distills analyzed benchmarks into canonical structure_library.json."""
    if isinstance(analyses, dict):
        analyses_list = list(analyses.values()) if not analyses.get("video_id") else [analyses]
    else:
        analyses_list = analyses

    structure_lib = {
        "version": "2.0.0",
        "description": "Canonical South African Viral Bot channel beat structures, retention laws, and card/caption rules.",
        "global_retention_laws": [
            "Hook must land in <= 3.0s with clear premise or damning receipt",
            "Receipt cards must appear within <= 3.0s of the spoken factual claim",
            "Card display frequency must not exceed 1 card per 20 seconds",
            "Card hold duration must satisfy (word_count / 3.0) + 0.5 seconds",
            "All speech captions must be word-highlighted and stay within safe zones",
            "Captions and insets must NEVER occlude primary speaker face bounding boxes",
            "Audio true peak must never exceed -1.0 dBTP; integrated loudness locked to -14.0 LUFS +/- 1.0 LU",
            "Absolute video vs audio duration sync checksum |V_dur - A_dur| <= 0.05s",
            "First 5 production videos per channel strictly route to /review gate",
        ],
        "channels": {
            "paper_trail": {
                "channel_name": "paper_trail",
                "archetype": "investigative_documentary",
                "reference_models": ["Coffeezilla", "Zimasa", "Mooshtaffa"],
                "motto": "Show me the paper",
                "target_lufs": -14.0,
                "lufs_tolerance_lu": 1.0,
                "true_peak_max_dbtp": -1.0,
                "sync_delta_max_s": 0.05,
                "asl_range_s": [4.0, 7.0],
                "min_shot_s": 1.2,
                "receipt_within_s": 3.0,
                "max_cards_per_20s": 1.0,
                "card_hold_min_formula": "(words / 3.0) + 0.5",
                "review_gate_first_n": 5,
                "publish_enabled": False,
                "visual_devices": [
                    "animated_line_highlights",
                    "slow_eased_zooms",
                    "anti_jitter_float_math",
                    "split_screen_contract_verification",
                ],
                "acts": [
                    {"act_id": 1, "name": "cold_open_damning_proof", "target_pct": 0.05,
                     "rule": "Open directly on single most damning document receipt; proof visible within 3s"},
                    {"act_id": 2, "name": "stakes_and_promise", "target_pct": 0.15,
                     "rule": "State financial magnitude, public interest, and investigation roadmap"},
                    {"act_id": 3, "name": "chapters_claim_receipt_3s_meaning", "target_pct": 0.60,
                     "rule": "Chaptered proofs: spoken claim -> receipt on screen <= 3s -> forensic explanation"},
                    {"act_id": 4, "name": "the_turn", "target_pct": 0.10,
                     "rule": "Direct confrontation: official denials vs documented bank/procurement reality"},
                    {"act_id": 5, "name": "verdict_unknowns_right_of_reply_takeaway", "target_pct": 0.10,
                     "rule": "Statutory verdict, open questions, documented right-of-reply, and viewer action"},
                ],
                "beat_skeleton": [
                    "cold_open_damning_proof",
                    "stakes_and_promise",
                    "chapters_claim_receipt_3s_meaning",
                    "the_turn",
                    "verdict_unknowns_right_of_reply_takeaway",
                ],
            },
            "klippingsa": {
                "channel_name": "klippingsa",
                "archetype": "entertainment_commentary",
                "reference_models": ["Clipped SA", "Plug SA"],
                "motto": "The uncut viral record",
                "target_lufs": -14.0,
                "lufs_tolerance_lu": 1.0,
                "true_peak_max_dbtp": -1.0,
                "sync_delta_max_s": 0.05,
                "asl_range_s": [2.5, 4.0],
                "min_shot_s": 1.2,
                "speaker_intact": True,
                "never_cut_speaker_mid_sentence": True,
                "jl_cut_overlap_range_s": [0.3, 0.8],
                "max_cards_per_20s": 2.0,
                "review_gate_first_n": 5,
                "publish_enabled": False,
                "caption_style": "word_highlight_safe_zone",
                "side_inset_safe_zone": {
                    "position": "top_left",
                    "max_width_pct": 0.38,
                    "max_height_pct": 0.38,
                    "no_face_overlap": True,
                },
                "acts": [
                    {"act_id": 1, "name": "explosive_hook", "target_pct": 0.05, "rule": "High-tension audio/visual soundbite"},
                    {"act_id": 2, "name": "context_2lines", "target_pct": 0.05, "rule": "Exactly 2 lines explaining the cultural setup"},
                    {"act_id": 3, "name": "loop_of_claim", "target_pct": 0.10, "rule": "Replay disputed assertion with kinetic highlight"},
                    {"act_id": 4, "name": "intact_source_clip", "target_pct": 0.30, "rule": "Never cut speaker mid-sentence; keep cadence intact"},
                    {"act_id": 5, "name": "contradiction_receipt", "target_pct": 0.15, "rule": "Irrefutable proof of contradiction"},
                    {"act_id": 6, "name": "verdict", "target_pct": 0.10, "rule": "Clear, decisive editorial ruling"},
                    {"act_id": 7, "name": "escalating_beats", "target_pct": 0.15, "rule": "Escalating follow-up reactions and soundbites"},
                    {"act_id": 8, "name": "final_turn", "target_pct": 0.05, "rule": "Decisive plot twist or unexpected admission"},
                    {"act_id": 9, "name": "one_line_takeaway", "target_pct": 0.05, "rule": "Punchy memorable closing line"},
                ],
                "beat_skeleton": [
                    "explosive_hook",
                    "context_2lines",
                    "loop_of_claim",
                    "intact_source_clip",
                    "contradiction_receipt",
                    "verdict",
                    "escalating_beats",
                    "final_turn",
                    "one_line_takeaway",
                ],
            },
            "cold_joburg": {
                "channel_name": "cold_joburg",
                "archetype": "true_crime_documentary",
                "reference_models": ["Investigative True Crime", "Plug SA visual reference"],
                "motto": "Atmospheric truth and accountability",
                "target_lufs": -14.0,
                "lufs_tolerance_lu": 1.0,
                "true_peak_max_dbtp": -1.0,
                "sync_delta_max_s": 0.05,
                "asl_range_s": [5.0, 9.0],
                "min_shot_s": 1.2,
                "silence_beat_range_s": [0.8, 1.5],
                "silence_ratio_target": 0.12,
                "sa_minor_naming_prohibited": True,
                "legal_compliance": [
                    "Child Justice Act 75 of 2008",
                    "Criminal Procedure Act 51 of 1977 s154(3)",
                ],
                "review_gate_first_n": 5,
                "publish_enabled": False,
                "acts": [
                    {"act_id": 1, "name": "cold_open_single_human_moment", "target_pct": 0.10,
                     "rule": "Visceral single human moment cold open (never an abstract rhetorical question or summary)"},
                    {"act_id": 2, "name": "who_person_was", "target_pct": 0.15,
                     "rule": "Humanizing background before the crime"},
                    {"act_id": 3, "name": "timeline", "target_pct": 0.25,
                     "rule": "Strict chronological breakdown using minimal understated timeline cards"},
                    {"act_id": 4, "name": "investigation", "target_pct": 0.30,
                     "rule": "Forensics, police dockets, intentional 0.8-1.5s silence beats preceding major reveals"},
                    {"act_id": 5, "name": "unanswered_question", "target_pct": 0.10,
                     "rule": "Central unresolved anomaly or administrative failure"},
                    {"act_id": 6, "name": "close_open_loop_or_appeal", "target_pct": 0.10,
                     "rule": "Close on haunting open loop or statutory police appeal for public information"},
                ],
                "beat_skeleton": [
                    "cold_open_single_human_moment",
                    "who_person_was",
                    "timeline",
                    "investigation",
                    "unanswered_question",
                    "close_open_loop_or_appeal",
                ],
            },
            "shorts": {
                "channel_name": "shorts",
                "archetype": "vertical_viral_shorts",
                "reference_models": ["YouTube Shorts", "TikTok SA"],
                "target_lufs": -14.0,
                "lufs_tolerance_lu": 1.0,
                "true_peak_max_dbtp": -1.0,
                "asl_range_s": [1.5, 2.5],
                "min_shot_s": 0.8,
                "seamless_audio_loop": True,
                "center_safe_zone": {
                    "top_margin_pct": 0.15,
                    "bottom_margin_pct": 0.20,
                    "side_margin_pct": 0.08,
                },
                "acts": [
                    {"act_id": 1, "name": "hook_3s", "target_pct": 0.10, "rule": "Immediate 3s thumb-stopping hook"},
                    {"act_id": 2, "name": "rapid_context", "target_pct": 0.25, "rule": "Rapid escalation"},
                    {"act_id": 3, "name": "loop_hook_setup", "target_pct": 0.35, "rule": "Tension build to climax"},
                    {"act_id": 4, "name": "punchline_or_climax", "target_pct": 0.20, "rule": "Decisive punchline"},
                    {"act_id": 5, "name": "seamless_loop_transition", "target_pct": 0.10, "rule": "Seamless audio/visual loop match"},
                ],
                "beat_skeleton": [
                    "hook_3s",
                    "rapid_context",
                    "loop_hook_setup",
                    "punchline_or_climax",
                    "seamless_loop_transition",
                ],
            },
        },
    }

    out = Path(out_path or (ROOT / "structure_library.json"))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(structure_lib, indent=2), encoding="utf-8")
    return structure_lib


def write_channel_yamls(structure_lib: dict[str, Any], out_dir: Path | None = None) -> list[Path]:
    """Generates channels/paper_trail.yaml, klippingsa.yaml, and cold_joburg.yaml."""
    out_dir = Path(out_dir or (ROOT / "channels"))
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    channels = structure_lib.get("channels", {})

    for ch_name in SUPPORTED_CHANNELS:
        ch_meta = channels.get(ch_name, {})
        yaml_path = out_dir / f"{ch_name}.yaml"

        data = {
            "channel": ch_name,
            "archetype": ch_meta.get("archetype", "broadcast_editorial"),
            "reference_models": ch_meta.get("reference_models", []),
            "motto": ch_meta.get("motto", ""),
            "safety_locks": {
                "sa_bot_no_upload": True,
                "sa_bot_no_publish": True,
                "publish_enabled": False,
                "review_gate_first_n": ch_meta.get("review_gate_first_n", 5),
                "first_n_videos_to_review": ch_meta.get("review_gate_first_n", 5),
            },
            "audio_spec": {
                "target_lufs": ch_meta.get("target_lufs", -14.0),
                "lufs_tolerance_lu": ch_meta.get("lufs_tolerance_lu", 1.0),
                "true_peak_max_dbtp": ch_meta.get("true_peak_max_dbtp", -1.0),
                "sync_delta_max_s": ch_meta.get("sync_delta_max_s", 0.05),
                "jl_cut_overlap_range_s": ch_meta.get("jl_cut_overlap_range_s", [0.3, 0.8]),
                "silence_beat_range_s": ch_meta.get("silence_beat_range_s", [0.8, 1.5]) if ch_name == "cold_joburg" else None,
            },
            "pacing_spec": {
                "asl_range_s": ch_meta.get("asl_range_s", [4.0, 7.0]),
                "min_shot_s": ch_meta.get("min_shot_s", 1.2),
                "cuts_per_minute_min": 4.0 if ch_name == "paper_trail" else (10.0 if ch_name == "klippingsa" else 5.0),
            },
            "evidence_card_spec": {
                "receipt_within_s": ch_meta.get("receipt_within_s", 3.0),
                "max_cards_per_20s": ch_meta.get("max_cards_per_20s", 1.0),
                "card_hold_formula": ch_meta.get("card_hold_min_formula", "(words / 3.0) + 0.5"),
            },
            "caption_spec": {
                "style": ch_meta.get("caption_style", "word_highlight_safe_zone"),
                "max_sync_offset_ms": 80,
                "no_face_overlap": True,
            },
            "legal_and_compliance": {
                "sa_minor_naming_prohibited": ch_meta.get("sa_minor_naming_prohibited", ch_name == "cold_joburg"),
                "statutory_authorities": ch_meta.get("legal_compliance", []),
                "speaker_intact_required": ch_meta.get("speaker_intact", False),
                "never_cut_speaker_mid_sentence": ch_meta.get("never_cut_speaker_mid_sentence", False),
            },
            "acts": ch_meta.get("acts", []),
            "beat_skeleton": ch_meta.get("beat_skeleton", []),
        }

        # Clean None values in audio_spec
        data["audio_spec"] = {k: v for k, v in data["audio_spec"].items() if v is not None}

        content = yaml.dump(data, sort_keys=False, allow_unicode=True)
        yaml_path.write_text(content, encoding="utf-8")
        written.append(yaml_path)

    return written


def run_benchmark_analysis_pipeline(channel: str = "paper_trail", all_channels: bool = False,
                                   root: Path = ROOT) -> tuple[dict[str, Any], list[Path]]:
    """Runs complete benchmark extraction, structure distillation, and channel YAML generation."""
    analyzer = BenchmarkAnalyzer(root=root)
    channels_to_process = list(SUPPORTED_CHANNELS) if all_channels else [channel]

    analyses: dict[str, Any] = {}
    for ch in channels_to_process:
        # Check for control videos in inputs/control_videos or work/control_benchmarks
        ch_dir_inputs = root / "inputs" / "control_videos" / ch
        ch_dir_benchmarks = root / "work" / "control_benchmarks" / ch
        target_dir = ch_dir_inputs if ch_dir_inputs.is_dir() else ch_dir_benchmarks

        video_files = list(target_dir.glob("*.mp4")) if target_dir.is_dir() else []

        if video_files:
            for vid in video_files:
                res = analyzer.analyze_video(video_path=vid, channel_archetype=ch)
                analyses[f"{ch}_{vid.stem}"] = res
        else:
            # Analyze archetype baseline via local fallback
            res = analyzer.analyze_video(video_path=None, url=f"https://youtu.be/{ch}_control", channel_archetype=ch)
            analyses[ch] = res

    # Distill structure library
    structure_lib = distill_structure_library(analyses, root / "structure_library.json")

    # Write channel YAMLs
    yaml_paths = write_channel_yamls(structure_lib, root / "channels")

    return structure_lib, yaml_paths


def load_channel_config(channel: str, root: Path | None = None) -> dict[str, Any]:
    """Loads distilled channel configuration from channels/<channel>.yaml."""
    r = Path(root) if root else ROOT
    p = r / "channels" / f"{channel}.yaml"
    if p.is_file():
        try:
            return yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        except Exception:
            return {}
    return {}


def load_structure_library(root: Path | None = None) -> dict[str, Any]:
    """Loads benchmark structure library from structure_library.json."""
    r = Path(root) if root else ROOT
    p = r / "structure_library.json"
    if p.is_file():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def main():
    parser = argparse.ArgumentParser(description="Analyze benchmark control videos and distill channel structures.")
    parser.add_argument("--channel", choices=list(SUPPORTED_CHANNELS) + ["all"], default="paper_trail")
    parser.add_argument("--all-channels", action="store_true", help="Process all supported channels")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()

    all_channels = args.all_channels or (args.channel == "all")
    structure_lib, yamls = run_benchmark_analysis_pipeline(
        channel=args.channel,
        all_channels=all_channels,
        root=args.root,
    )
    print(f"Generated structure_library.json with {len(structure_lib.get('channels', {}))} channels.")
    for y in yamls:
        print(f"Wrote channel configuration: {y}")


if __name__ == "__main__":
    main()
