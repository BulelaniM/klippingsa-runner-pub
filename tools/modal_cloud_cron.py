"""Standalone Modal Cloud Cron & GPU TTS App for The Paper Trail.

Deploys an isolated, twice-weekly serverless production & public-publishing
pipeline for Paper Trail ONLY (Tuesday & Friday 17:00 SAST, >10 min longform).
Never mounts or touches any other channel pipeline or secrets on disk.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

import modal

ROOT = Path(__file__).resolve().parents[1]
APP_NAME = "paper-trail-autonomous-cron"
CHATTERBOX_MODEL_REPO = "ResembleAI/chatterbox"
CHATTERBOX_MODEL_REVISION = "5bb1f6ee58e50c3b8d408bc82a6d3740c2db6e18"
APPROVED_VOICE_REL = Path("styles/voice_references/bulel_new_20261118_conditioning.wav")
APPROVED_VOICE_SHA256 = "136874458af759b3bb9939b87dded079011358c94b5476cdb8d41d1039b73282"

app = modal.App(APP_NAME, include_source=False)

volume = modal.Volume.from_name("paper-trail-data", create_if_missing=True)
hf_volume = modal.Volume.from_name("paper-trail-hf-cache", create_if_missing=True)

gpu_tts_image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("ffmpeg")
    .pip_install(
        "chatterbox-tts==0.1.7",
        "torch==2.6.0",
        "torchaudio==2.6.0",
        "transformers==5.2.0",
        "diffusers==0.29.0",
        "numpy==1.26.4",
        "huggingface-hub",
    )
    .env({"PYTHONPATH": "/app:/app/tools", "PYTHONDONTWRITEBYTECODE": "1"})
)
if modal.is_local():
    gpu_tts_image = (
        gpu_tts_image
        .add_local_file(
            ROOT / APPROVED_VOICE_REL,
            f"/app/{APPROVED_VOICE_REL.as_posix()}",
        )
        .add_local_file(
            ROOT / "tools" / "modal_cloud_cron.py",
            "/app/tools/modal_cloud_cron.py",
        )
    )

cron_image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install(
        "ffmpeg",
        "fonts-dejavu-core",
        "fonts-liberation",
        "libgl1",
        "libglib2.0-0",
    )
    .pip_install(
        "Pillow",
        "pyyaml",
        "google-genai",
        "google-api-python-client",
        "google-auth-oauthlib",
        "google-auth-httplib2",
        "requests",
        "playwright",
        "numpy",
        "opencv-python-headless",
        "pypdfium2",
        "rembg",
        "onnxruntime",
        "pydantic",
        "rapidfuzz",
        "beautifulsoup4",
        "lxml",
        "pypdf",
        "pymupdf",
        "yt-dlp",
        "feedparser",
        "edge-tts",
        "faster-whisper",
        "scipy",
        "httpx",
    )
    .run_commands("playwright install chromium --with-deps")
    .pip_install("google-genai==2.29.0")
    .pip_install("trafilatura")
    .env({"PYTHONPATH": "/app:/app/tools", "PYTHONDONTWRITEBYTECODE": "1"})
)
if modal.is_local():
    cron_image = (
        cron_image
        .add_local_file(ROOT / "structure_library.json", "/app/structure_library.json")
        .add_local_file(ROOT / "channels" / "paper_trail.yaml", "/app/channels/paper_trail.yaml")
        .add_local_file(ROOT / APPROVED_VOICE_REL, f"/app/{APPROVED_VOICE_REL.as_posix()}")
        .add_local_dir(
            ROOT / "v2_bravos_engine",
            "/app/v2_bravos_engine",
            ignore=["cache", "cache/**", "__pycache__", "**/__pycache__", "*.pyc", "tests", "tests/**"],
        )
        .add_local_dir(ROOT / "tools", "/app/tools", ignore=["__pycache__", "**/__pycache__", "*.pyc"])
        .add_local_dir(
            ROOT / "sources",
            "/app/sources",
            ignore=["klippingsa_*.py", "__pycache__", "**/__pycache__", "*.pyc"],
        )
        .add_local_dir(ROOT / "newsroom", "/app/newsroom", ignore=["__pycache__", "**/__pycache__", "*.pyc"])
        .add_local_dir(ROOT / "cloud_production", "/app/cloud_production", ignore=["__pycache__", "**/__pycache__", "*.pyc"])
        .add_local_dir(ROOT / "assets", "/app/assets")
        .add_local_dir(
            ROOT / "config",
            "/app/config",
            ignore=[
                "oauth/klippingsa",
                "oauth/klippingsa/**",
                "**/token*.json",
                "**/client_secret*.json",
                "**/*.local.json",
                "**/*secret*",
                "__pycache__",
                "**/__pycache__",
            ],
        )
    )
    covered_seed = ROOT / "dossiers" / "paper_trail_covered_stories.json"
    if covered_seed.is_file():
        cron_image = cron_image.add_local_file(covered_seed, "/app/seed_state/paper_trail_covered_stories.json")

    learning_seed = ROOT / "work" / "paper_trail_review_loop" / "learning"
    if learning_seed.is_dir():
        cron_image = cron_image.add_local_dir(
            learning_seed,
            "/app/seed_state/learning",
            ignore=["__pycache__", "**/__pycache__"],
        )

    for py_file in sorted(ROOT.glob("*.py")):
        if py_file.is_file():
            cron_image = cron_image.add_local_file(py_file, f"/app/{py_file.name}")


@app.cls(
    image=gpu_tts_image,
    gpu=["L4", "T4", "A10"],
    cpu=2,
    memory=8192,
    timeout=1800,
    scaledown_window=120,
    max_containers=1,
    volumes={"/root/.cache/huggingface": hf_volume},
)
class PaperTrailChatterboxGPU:
    """Persistent GPU worker synthesizing batched narration chunks with Paper Trail's approved voice."""

    @modal.enter()
    def load_model(self) -> None:
        import torch
        from chatterbox.tts import ChatterboxTTS
        from huggingface_hub import hf_hub_download

        if not torch.cuda.is_available():
            raise RuntimeError("PAPER_TRAIL_GPU_TTS_REQUIRES_CUDA")

        self.gpu_name = str(torch.cuda.get_device_name(0) or "")
        self.ref_path = Path("/app") / APPROVED_VOICE_REL
        if not self.ref_path.is_file():
            raise FileNotFoundError(f"PAPER_TRAIL_VOICE_REF_MISSING:{self.ref_path}")
        actual_sha = hashlib.sha256(self.ref_path.read_bytes()).hexdigest()
        if actual_sha != APPROVED_VOICE_SHA256:
            raise ValueError(f"PAPER_TRAIL_VOICE_SHA_MISMATCH:{actual_sha}")
        self.ref_sha256 = actual_sha

        try:
            hf_volume.reload()
        except Exception:
            pass

        model_files = ("ve.safetensors", "t3_cfg.safetensors", "s3gen.safetensors", "tokenizer.json", "conds.pt")
        paths = [
            hf_hub_download(repo_id=CHATTERBOX_MODEL_REPO, filename=fn, revision=CHATTERBOX_MODEL_REVISION)
            for fn in model_files
        ]
        snapshot = Path(paths[0]).parent
        if any(Path(p).parent != snapshot for p in paths):
            raise RuntimeError("CHATTERBOX_MODEL_SNAPSHOT_MISMATCH")
        try:
            hf_volume.commit()
        except Exception:
            pass

        self.model = ChatterboxTTS.from_local(snapshot, device="cuda")

    @modal.method()
    def synthesize_batch(
        self,
        items: list[dict[str, str]],
        reference_sha256: str,
        voice_settings: dict[str, float] | None = None,
    ) -> list[dict[str, Any]]:
        import torch
        import torchaudio

        if str(reference_sha256 or "") != self.ref_sha256:
            raise ValueError("PAPER_TRAIL_BATCH_REFERENCE_SHA_MISMATCH")
        if not isinstance(items, list) or len(items) > 32:
            raise ValueError("PAPER_TRAIL_BATCH_SIZE_EXCEEDS_32")

        vs = voice_settings or {}
        ex = min(1.0, max(0.0, float(vs.get("exaggeration", 0.42))))
        cfg = min(1.0, max(0.0, float(vs.get("cfg_weight", 0.65))))

        out_rows: list[dict[str, Any]] = []
        with tempfile.TemporaryDirectory(prefix="pt-tts-") as tmp_dir:
            for idx, item in enumerate(items):
                key = str(item.get("key") or f"item_{idx}")
                text = str(item.get("text") or "").strip()[:1500]
                if not text:
                    continue
                audio = self.model.generate(
                    text,
                    audio_prompt_path=str(self.ref_path),
                    exaggeration=ex,
                    cfg_weight=cfg,
                )
                if not isinstance(audio, torch.Tensor) or audio.numel() == 0:
                    raise RuntimeError(f"CHATTERBOX_EMPTY_AUDIO:{key}")
                audio = audio.detach()
                if not torch.isfinite(audio).all():
                    raise RuntimeError(f"CHATTERBOX_NONFINITE_AUDIO:{key}")
                if audio.ndim == 1:
                    audio = audio.unsqueeze(0)
                out_wav = Path(tmp_dir) / f"{idx:03d}.wav"
                torchaudio.save(
                    str(out_wav),
                    audio.cpu(),
                    int(self.model.sr),
                    format="wav",
                    encoding="PCM_S",
                    bits_per_sample=16,
                )
                wav_bytes = out_wav.read_bytes()
                if len(wav_bytes) <= 44:
                    raise RuntimeError(f"CHATTERBOX_WAV_TOO_SMALL:{key}")
                out_rows.append(
                    {
                        "key": key,
                        "wav_bytes": wav_bytes,
                        "receipt": {
                            "status": "PASS",
                            "engine": "ChatterboxTTS",
                            "channel": "paper_trail",
                            "gpu_name": self.gpu_name,
                            "reference_sha256": self.ref_sha256,
                            "voice_settings": {"exaggeration": ex, "cfg_weight": cfg},
                            "wav_sha256": hashlib.sha256(wav_bytes).hexdigest(),
                        },
                    }
                )
        return out_rows

    @modal.method()
    def voice_convert_batch(
        self,
        items: list[dict[str, Any]],
        reference_sha256: str,
    ) -> list[dict[str, Any]]:
        """Convert South African guide speech WAVs into the approved Paper Trail voice via ChatterboxVC."""
        import torch
        import torchaudio
        from chatterbox.vc import ChatterboxVC

        if str(reference_sha256 or "") != self.ref_sha256:
            raise ValueError("PAPER_TRAIL_VC_REFERENCE_SHA_MISMATCH")
        if not isinstance(items, list) or len(items) > 32:
            raise ValueError("PAPER_TRAIL_VC_BATCH_SIZE_EXCEEDS_32")

        vc_model = getattr(self, "vc_model", None)
        if vc_model is None:
            try:
                vc_model = ChatterboxVC.from_pretrained(device="cuda")
            except TypeError:
                vc_model = ChatterboxVC.from_pretrained("cuda")
            self.vc_model = vc_model

        out_rows: list[dict[str, Any]] = []
        with tempfile.TemporaryDirectory(prefix="pt-vc-") as tmp_dir:
            for idx, item in enumerate(items):
                key = str(item.get("key") or f"item_{idx}")
                src_wav = item.get("src_wav")
                if not isinstance(src_wav, (bytes, bytearray)) or len(src_wav) <= 44:
                    raise ValueError(f"CHATTERBOX_VC_SOURCE_WAV_INVALID:{key}")
                src_p = Path(tmp_dir) / f"src_{idx:03d}.wav"
                src_p.write_bytes(bytes(src_wav))
                audio = vc_model.generate(str(src_p), target_voice_path=str(self.ref_path))
                if not isinstance(audio, torch.Tensor) or audio.numel() == 0:
                    raise RuntimeError(f"CHATTERBOX_VC_EMPTY_AUDIO:{key}")
                audio = audio.detach()
                if not torch.isfinite(audio).all():
                    raise RuntimeError(f"CHATTERBOX_VC_NONFINITE_AUDIO:{key}")
                if audio.ndim == 1:
                    audio = audio.unsqueeze(0)
                out_wav = Path(tmp_dir) / f"vc_{idx:03d}.wav"
                sr_vc = int(getattr(vc_model, "sr", 24000) or 24000)
                torchaudio.save(
                    str(out_wav),
                    audio.cpu(),
                    sr_vc,
                    format="wav",
                    encoding="PCM_S",
                    bits_per_sample=16,
                )
                wav_bytes = out_wav.read_bytes()
                if len(wav_bytes) <= 44:
                    raise RuntimeError(f"CHATTERBOX_VC_WAV_TOO_SMALL:{key}")
                out_rows.append(
                    {
                        "key": key,
                        "wav_bytes": wav_bytes,
                        "receipt": {
                            "status": "PASS",
                            "engine": "chatterbox_vc_modal",
                            "channel": "paper_trail",
                            "gpu_name": self.gpu_name,
                            "reference_sha256": self.ref_sha256,
                            "wav_sha256": hashlib.sha256(wav_bytes).hexdigest(),
                        },
                    }
                )
        return out_rows


def _copy_tree_contents(src: Path, dst: Path) -> None:
    if not src.is_dir():
        return
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        target = dst / item.name
        if item.is_dir():
            shutil.copytree(item, target, dirs_exist_ok=True)
        elif item.is_file():
            shutil.copy2(item, target)


def _merge_jsonl_preserving_order(primary: Path, secondary: Path, dst: Path) -> None:
    """Union JSONL lines from primary and secondary preserving line order without duplicates."""
    seen: set[str] = set()
    lines: list[str] = []
    for src in (primary, secondary):
        if not src.is_file():
            continue
        for raw in src.read_text(encoding="utf-8", errors="replace").splitlines():
            s = raw.strip()
            if not s or s in seen:
                continue
            seen.add(s)
            lines.append(s)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(("\n".join(lines) + "\n") if lines else "", encoding="utf-8")


def _restore_persistent_state(app_root: Path, data_dir: Path) -> None:
    state_dir = data_dir / "state"
    oauth_dir_vol = data_dir / "oauth"
    (app_root / "dossiers").mkdir(parents=True, exist_ok=True)
    (app_root / "work" / "paper_trail_review_loop" / "learning").mkdir(parents=True, exist_ok=True)
    (app_root / "work" / "paper_trail_case").mkdir(parents=True, exist_ok=True)
    (app_root / "work" / "research").mkdir(parents=True, exist_ok=True)
    (app_root / "config" / "paper_trail_review").mkdir(parents=True, exist_ok=True)
    (app_root / "styles" / "paper_trail").mkdir(parents=True, exist_ok=True)
    (app_root / "reports" / "full_videos" / "paper_trail").mkdir(parents=True, exist_ok=True)

    # 1. Covered stories registry
    covered_dst = app_root / "dossiers" / "paper_trail_covered_stories.json"
    covered_vol = state_dir / "paper_trail_covered_stories.json"
    covered_seed_p = app_root / "seed_state" / "paper_trail_covered_stories.json"
    if covered_vol.is_file():
        shutil.copy2(covered_vol, covered_dst)
    elif covered_seed_p.is_file() and not covered_dst.is_file():
        shutil.copy2(covered_seed_p, covered_dst)

    # 2. Self-improver learning state (union seed + persistent volume logs cleanly)
    learning_dst = app_root / "work" / "paper_trail_review_loop" / "learning"
    learning_vol = state_dir / "learning"
    learning_seed_p = app_root / "seed_state" / "learning"
    if learning_seed_p.is_dir():
        _copy_tree_contents(learning_seed_p, learning_dst)
    if learning_vol.is_dir():
        for vol_item in learning_vol.iterdir():
            dst_item = learning_dst / vol_item.name
            if vol_item.is_dir():
                shutil.copytree(vol_item, dst_item, dirs_exist_ok=True)
            elif vol_item.suffix.lower() == ".jsonl" and dst_item.is_file():
                _merge_jsonl_preserving_order(dst_item, vol_item, dst_item)
            elif vol_item.is_file():
                shutil.copy2(vol_item, dst_item)

    # 3. Cross-episode SQLite intelligence DB
    case_vol = state_dir / "paper_trail_case"
    case_dst = app_root / "work" / "paper_trail_case"
    if case_vol.is_dir():
        _copy_tree_contents(case_vol, case_dst)

    # 4. Self-learned pronunciation map overrides (merge so codebase updates aren't clobbered by old volume snapshots)
    pmap_vol = state_dir / "pronounce_map.json"
    pmap_dst = app_root / "v2_bravos_engine" / "pronounce_map.json"
    if pmap_vol.is_file():
        try:
            vol_map = json.loads(pmap_vol.read_text(encoding="utf-8"))
            code_map = json.loads(pmap_dst.read_text(encoding="utf-8")) if pmap_dst.is_file() else {}
            if isinstance(vol_map, dict) and isinstance(code_map, dict):
                merged_map = {**vol_map, **code_map}
                pmap_dst.write_text(json.dumps(merged_map, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            else:
                shutil.copy2(pmap_vol, pmap_dst)
        except Exception:
            shutil.copy2(pmap_vol, pmap_dst)

    # 4b. Persistent learned rules, retention lessons, YouTube analytics DB, and render params
    extra_state_restore = (
        (state_dir / "learned_rules.json", app_root / "config" / "paper_trail_review" / "learned_rules.json"),
        (state_dir / "lessons.json", app_root / "lessons.json"),
        (state_dir / "research.sqlite3", app_root / "work" / "research" / "research.sqlite3"),
        (state_dir / "shared_quota.sqlite3", app_root / "work" / "research" / "shared_quota.sqlite3"),
        (state_dir / "public_fetch.sqlite3", app_root / "work" / "research" / "http" / "public_fetch.sqlite3"),
        (state_dir / "learned_render_params.json", app_root / "styles" / "paper_trail" / "learned_render_params.json"),
    )
    for src_f, dst_f in extra_state_restore:
        if src_f.is_file():
            dst_f.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_f, dst_f)

    try:
        if str(app_root) not in sys.path:
            sys.path.insert(0, str(app_root))
        from tools.paper_trail_self_improver import sync_learned_rules

        sync_learned_rules(app_root)
    except Exception:
        pass

    # 5. YouTube OAuth token (volume copy wins when present because refresh tokens rotate)
    vol_token = oauth_dir_vol / "token.local.json"
    token_text = vol_token.read_text(encoding="utf-8") if vol_token.is_file() else os.environ.get("YOUTUBE_OAUTH_TOKEN_JSON", "")
    if token_text.strip():
        local_oauth_dir = app_root / "config" / "oauth" / "the_paper_trail"
        local_oauth_dir.mkdir(parents=True, exist_ok=True)
        (local_oauth_dir / "token.local.json").write_text(token_text, encoding="utf-8")
        (app_root / "token.json").write_text(token_text, encoding="utf-8")


def _persist_state(app_root: Path, data_dir: Path, run_summary: dict[str, Any], *, dry_run: bool = False) -> None:
    state_dir = data_dir / "state"
    oauth_dir_vol = data_dir / "oauth"
    state_dir.mkdir(parents=True, exist_ok=True)
    oauth_dir_vol.mkdir(parents=True, exist_ok=True)

    try:
        if str(app_root) not in sys.path:
            sys.path.insert(0, str(app_root))
        from tools.paper_trail_self_improver import sync_learned_rules

        sync_learned_rules(app_root)
    except Exception:
        pass

    covered_src = app_root / "dossiers" / "paper_trail_covered_stories.json"
    if not dry_run and covered_src.is_file():
        shutil.copy2(covered_src, state_dir / "paper_trail_covered_stories.json")

    learning_src = app_root / "work" / "paper_trail_review_loop" / "learning"
    if learning_src.is_dir():
        _copy_tree_contents(learning_src, state_dir / "learning")

    case_src = app_root / "work" / "paper_trail_case"
    if case_src.is_dir():
        _copy_tree_contents(case_src, state_dir / "paper_trail_case")

    pmap_src = app_root / "v2_bravos_engine" / "pronounce_map.json"
    if pmap_src.is_file():
        shutil.copy2(pmap_src, state_dir / "pronounce_map.json")

    for src_f, vol_name in (
        (app_root / "config" / "paper_trail_review" / "learned_rules.json", "learned_rules.json"),
        (app_root / "lessons.json", "lessons.json"),
        (app_root / "work" / "research" / "research.sqlite3", "research.sqlite3"),
        (app_root / "work" / "research" / "shared_quota.sqlite3", "shared_quota.sqlite3"),
        (app_root / "work" / "research" / "http" / "public_fetch.sqlite3", "public_fetch.sqlite3"),
        (app_root / "styles" / "paper_trail" / "learned_render_params.json", "learned_render_params.json"),
    ):
        if src_f.is_file():
            shutil.copy2(src_f, state_dir / vol_name)

    tok_src = app_root / "config" / "oauth" / "the_paper_trail" / "token.local.json"
    if tok_src.is_file():
        shutil.copy2(tok_src, oauth_dir_vol / "token.local.json")

    ep_stamp = dt.datetime.now(dt.timezone.utc).strftime("ep_%Y%m%d_%H%M%S")
    episodes_root = data_dir / "episodes"
    ep_out_dir = episodes_root / ep_stamp
    ep_out_dir.mkdir(parents=True, exist_ok=True)

    vid_dir = app_root / "reports" / "full_videos" / "paper_trail"
    if vid_dir.is_dir():
        for artifact_name in ("full_episode.mp4", "thumbnail.jpg", "qa_report.json", "live_upload_receipt.json", "pre_release_check.json"):
            src_art = vid_dir / artifact_name
            if src_art.is_file():
                shutil.copy2(src_art, ep_out_dir / artifact_name)

    dossiers_dir = app_root / "dossiers"
    if dossiers_dir.is_dir():
        for dossier_name in (
            "paper_trail_bravos_storyboard.json",
            "paper_trail_live_dossier.json",
            "paper_trail_story.txt",
            "paper_trail_active_research.json",
            "paper_trail_evidence_dossier.json",
        ):
            src_doc = dossiers_dir / dossier_name
            if src_doc.is_file():
                shutil.copy2(src_doc, ep_out_dir / dossier_name)

    episodes_root.mkdir(parents=True, exist_ok=True)
    (episodes_root / "latest_episode.txt").write_text(ep_stamp, encoding="utf-8")

    (data_dir / "latest_paper_trail_run.json").write_text(
        json.dumps(run_summary, indent=2, default=str),
        encoding="utf-8",
    )


@app.function(
    image=cron_image,
    schedule=modal.Cron("0 17 * * 2,5", timezone="Africa/Johannesburg"),
    cpu=8,
    memory=16384,
    timeout=5400,
    max_containers=1,
    retries=0,
    volumes={"/app/data": volume},
    secrets=[modal.Secret.from_name("paper-trail-secrets")],
)
def run_paper_trail_scheduled_cycle(dry_run: bool = False) -> dict[str, Any]:
    """Twice-weekly serverless Paper Trail >10min production & public-publish cycle."""
    app_root = Path("/app")
    data_dir = Path("/app/data")

    volume.reload()
    _restore_persistent_state(app_root, data_dir)

    if str(app_root) not in sys.path:
        sys.path.insert(0, str(app_root))
    if str(app_root / "tools") not in sys.path:
        sys.path.insert(0, str(app_root / "tools"))

    # Cloud environment locks (isolated to Paper Trail longform)
    os.environ["SA_BOT_ROOT"] = str(app_root)
    os.environ["SA_BOT_MODAL_CLOUD"] = "1"
    os.environ["SA_BOT_EXTERNAL_MEDIA_ROOT"] = str(data_dir)
    os.environ["SA_BOT_ALLOW_LIVE_NETWORK"] = "1"
    os.environ["PAPER_TRAIL_LONGFORM"] = "1"
    os.environ["PAPER_TRAIL_MIN_DURATION_S"] = "600"
    os.environ["SA_BOT_MODAL_RENDER"] = "0"
    os.environ["SA_BOT_MODAL_TTS"] = "0"
    os.environ["SA_BOT_MODAL_CHATTERBOX"] = "0"
    os.environ["SA_BOT_NO_UPLOAD"] = "1" if dry_run else "0"
    os.environ["SA_BOT_NO_PUBLISH"] = "1" if dry_run else "0"
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    os.environ["PYTHONPATH"] = f"{app_root}:{app_root / 'tools'}"

    result: dict[str, Any] = {"status": "ERROR", "channel": "paper_trail", "dry_run": bool(dry_run)}
    try:
        import bot

        result = bot.run_autonomous_live_pipeline(
            channel="paper_trail",
            story_spec="latest",
            skip_render_if_verified=False,
            root=app_root,
            allow_upload=not dry_run,
        )
    except Exception as exc:
        result = {
            "status": "FAILED",
            "channel": "paper_trail",
            "dry_run": bool(dry_run),
            "error": f"{type(exc).__name__}: {exc}",
        }
        raise
    finally:
        _persist_state(app_root, data_dir, result, dry_run=bool(dry_run))
        volume.commit()

    yt = result.get("youtube_upload") or {}
    ep = result.get("episode_receipt") or result.get("episode") or {}
    print(
        "[MODAL_CRON_CYCLE_COMPLETE]",
        json.dumps(
            {
                "status": result.get("status"),
                "channel": result.get("channel"),
                "dry_run": bool(dry_run),
                "duration_s": (ep.get("video_info") or {}).get("duration_s") or ep.get("duration_s"),
                "video_id": yt.get("video_id"),
                "url": yt.get("url"),
            }
        ),
    )
    return result


@app.function(
    image=cron_image,
    cpu=2,
    memory=4096,
    timeout=480,
    max_containers=1,
    volumes={"/app/data": volume},
    secrets=[modal.Secret.from_name("paper-trail-secrets")],
)
def smoke_check() -> dict[str, Any]:
    """Fast CPU + GPU Chatterbox startup and environment contract check."""
    import importlib
    import subprocess

    app_root = Path("/app")
    for p in (str(app_root), str(app_root / "tools")):
        if p not in sys.path:
            sys.path.insert(0, p)

    import_results: dict[str, bool] = {}
    for mod_name in ("bot", "v2_bravos_bridge", "fitz", "yt_dlp", "playwright", "faster_whisper"):
        importlib.import_module(mod_name)
        import_results[mod_name] = True

    ff_proc = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True, timeout=15)
    if ff_proc.returncode != 0:
        raise RuntimeError(f"FFMPEG_CHECK_FAILED:{ff_proc.stderr[:200]}")

    voice_path = app_root / APPROVED_VOICE_REL
    if not voice_path.is_file():
        raise FileNotFoundError(f"VOICE_MISSING:{voice_path}")
    voice_sha_ok = hashlib.sha256(voice_path.read_bytes()).hexdigest() == APPROVED_VOICE_SHA256
    if not voice_sha_ok:
        raise ValueError("VOICE_SHA_MISMATCH")

    secret_flags = {
        "has_gemini_api_key": bool(os.environ.get("GEMINI_API_KEY", "").strip()),
        "has_youtube_oauth_token": bool(os.environ.get("YOUTUBE_OAUTH_TOKEN_JSON", "").strip()),
        "has_paper_trail_yaml": (app_root / "channels" / "paper_trail.yaml").is_file(),
        "has_live_authorization": (app_root / "config" / "paper_trail_live_authorization.json").is_file(),
    }
    if not all(secret_flags.values()):
        raise RuntimeError(f"SMOKE_CHECK_MISSING_CONFIG:{secret_flags}")

    import bot
    from v2_bravos_engine.adapters import llm_json

    gemini_routes = bot._gemini_project_key_routes(
        os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"),
        os.environ.get("GEMINI_PROJECT_ID"),
    )
    if not gemini_routes:
        raise RuntimeError("SMOKE_CHECK_NO_GEMINI_ROUTES")
    llm_res = llm_json('Return strictly valid JSON: {"ok": true, "channel": "paper_trail"}')
    if not isinstance(llm_res, dict) or not llm_res:
        raise RuntimeError(f"SMOKE_CHECK_INVALID_LLM_JSON:{llm_res}")

    gpu_cls = modal.Cls.from_name(APP_NAME, "PaperTrailChatterboxGPU")
    gpu_res = gpu_cls().synthesize_batch.remote(
        [{"key": "smoke", "text": "The Auditor General flagged irregular spending."}],
        APPROVED_VOICE_SHA256,
        {"exaggeration": 0.42, "cfg_weight": 0.65},
    )
    if not isinstance(gpu_res, list) or not gpu_res:
        raise RuntimeError("GPU_SMOKE_EMPTY_RESULT")
    row = gpu_res[0]
    wav_len = len(row.get("wav_bytes") or b"")
    receipt = row.get("receipt") or {}
    if wav_len <= 1000 or receipt.get("reference_sha256") != APPROVED_VOICE_SHA256:
        raise RuntimeError(f"GPU_SMOKE_INVALID_WAV:{wav_len}")

    return {
        "status": "PASS",
        "imports": import_results,
        "ffmpeg_ok": True,
        "voice_sha_ok": voice_sha_ok,
        "configs": secret_flags,
        "gemini_routes_count": len(gemini_routes),
        "llm_json_ok": True,
        "gpu_name": receipt.get("gpu_name"),
        "gpu_wav_bytes": wav_len,
        "reference_sha_match": receipt.get("reference_sha256") == APPROVED_VOICE_SHA256,
    }


@app.local_entrypoint()
def main(dry_run: bool = True, smoke_only: bool = False) -> None:
    """Trigger Paper Trail Modal smoke check or cloud production pipeline."""
    if smoke_only:
        print("Running Paper Trail Modal CPU+GPU smoke check...")
        smoke_res = smoke_check.remote()
        print("Smoke check summary:", json.dumps(smoke_res, indent=2))
        return
    print(f"Triggering Paper Trail Modal pipeline remotely (dry_run={dry_run})...")
    res = run_paper_trail_scheduled_cycle.remote(dry_run=dry_run)
    yt = res.get("youtube_upload") or {}
    print(
        "Cloud cycle summary:",
        json.dumps(
            {
                "status": res.get("status"),
                "channel": res.get("channel"),
                "dry_run": dry_run,
                "video_id": yt.get("video_id"),
                "url": yt.get("url"),
                "video_path": res.get("video_path"),
            },
            indent=2,
        ),
    )
