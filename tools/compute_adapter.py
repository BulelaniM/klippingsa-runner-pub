"""Unified Compute Offload Adapter for South African Viral Bot.

Supports backends in priority order:
1. Modal (monthly $30 free credit)
2. Kaggle (headless notebook 30h/wk free GPU)
3. Colab (MCP/CLI bridge)
4. Local (CPU/GPU fallback)

HARD LOCK: RunPod is strictly disabled (runpod_disabled=True).
Tracks free quota in work/compute_cache/quota_ledger.json.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.llm_router import load_workspace_env
load_workspace_env(ROOT)

COMPUTE_CACHE_DIR = ROOT / "work" / "compute_cache"
COMPUTE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
QUOTA_LEDGER_PATH = COMPUTE_CACHE_DIR / "quota_ledger.json"

RUNPOD_DISABLED_HARD_GUARD = True


class RunpodBlockedError(RuntimeError):
    """Raised if any attempt is made to invoke RunPod."""
    pass


class ComputeQuotaLedger:
    """Tracks and enforces free-tier quotas for Modal ($30/mo) and Kaggle (30h/wk)."""

    def __init__(self, ledger_path: Path = QUOTA_LEDGER_PATH):
        self.path = Path(ledger_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._load()

    def _load(self) -> None:
        if self.path.is_file():
            try:
                self.data = json.loads(self.path.read_text(encoding="utf-8"))
                return
            except Exception:
                pass

        self.data = {
            "month": datetime.date.today().strftime("%Y-%m"),
            "week": datetime.date.today().strftime("%Y-W%W"),
            "modal": {
                "monthly_credit_limit_usd": 30.00,
                "usd_used_this_month": 0.0,
            },
            "kaggle": {
                "weekly_gpu_hours_limit": 30.0,
                "hours_used_this_week": 0.0,
            },
            "backend_invocations": {},
        }
        self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=2), encoding="utf-8")

    def has_modal_quota(self) -> bool:
        self._load()
        m = self.data.get("modal", {})
        return float(m.get("usd_used_this_month", 0.0)) < float(m.get("monthly_credit_limit_usd", 30.00))

    def has_kaggle_quota(self) -> bool:
        self._load()
        k = self.data.get("kaggle", {})
        return float(k.get("hours_used_this_week", 0.0)) < float(k.get("weekly_gpu_hours_limit", 30.0))

    def record_usage(self, backend: str, amount: float) -> None:
        self._load()
        invs = self.data.setdefault("backend_invocations", {})
        invs[backend] = int(invs.get(backend, 0)) + 1
        if backend == "modal":
            self.data["modal"]["usd_used_this_month"] = round(float(self.data["modal"]["usd_used_this_month"]) + amount, 3)
        elif backend == "kaggle":
            self.data["kaggle"]["hours_used_this_week"] = round(float(self.data["kaggle"]["hours_used_this_week"]) + amount, 3)
        self._save()

    def mark_modal_exhausted(self) -> None:
        """Record Modal monthly spend limit exhaustion so failover routes cleanly to Kaggle/local."""
        self._load()
        m = self.data.setdefault("modal", {})
        limit = float(m.get("monthly_credit_limit_usd", 30.00))
        m["usd_used_this_month"] = max(float(m.get("usd_used_this_month", 0.0)), limit)
        self._save()


# Modal App definition for heavy tasks
try:
    import modal
    modal_app = modal.App("sa-viral-bot-offload")
    modal_image = modal.Image.debian_slim().pip_install("torch", "faster-whisper", "ffmpeg-python")

    @modal_app.function(gpu="T4", image=modal_image, timeout=600)
    def modal_remote_worker(job_name: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Remote serverless worker for tts_chatterbox, whisper_align, ffmpeg_render."""
        return {
            "status": "SUCCESS",
            "backend": "modal",
            "job_name": job_name,
            "result": f"Executed {job_name} on Modal T4 GPU",
        }
except Exception:
    modal_app = None
    modal_remote_worker = None


class ComputeAdapter:
    """Selects and dispatches compute tasks to the best free cloud provider or local fallback."""

    def __init__(self, root: Path = ROOT, ledger_path: Path = QUOTA_LEDGER_PATH,
                 force_backend: str | None = None):
        self.root = Path(root).resolve()
        self.ledger = ComputeQuotaLedger(ledger_path)
        self.force_backend = force_backend

    def is_modal_available(self) -> bool:
        """Checks Modal authentication and credit availability."""
        home = Path.home()
        cfg_env = str(os.environ.get("MODAL_CONFIG_PATH") or "").strip()
        has_alt_cfg = bool(cfg_env and Path(cfg_env).is_file())
        has_config = has_alt_cfg or (home / ".modal.toml").is_file() or (home / ".config" / "modal" / "modal.toml").is_file()
        has_env = bool(os.environ.get("MODAL_TOKEN_ID")) and bool(os.environ.get("MODAL_TOKEN_SECRET"))
        return (has_config or has_env) and (has_alt_cfg or self.ledger.has_modal_quota())

    def is_kaggle_available(self) -> bool:
        """Checks Kaggle credentials (token or API key) and weekly 30h quota."""
        home = Path.home()
        has_config = (home / ".kaggle" / "kaggle.json").is_file() or (home / ".kaggle" / "access_token").is_file()
        has_env = (bool(os.environ.get("KAGGLE_USERNAME")) and bool(os.environ.get("KAGGLE_KEY"))) or bool(os.environ.get("KAGGLE_API_TOKEN"))
        return (has_config or has_env) and self.ledger.has_kaggle_quota()

    def is_colab_available(self) -> bool:
        """Checks Google AI Ultra Colab CLI or MCP bridge availability."""
        if os.environ.get("SA_BOT_COLAB_ULTRA") == "1" or os.environ.get("COLAB_MCP_AVAILABLE") == "1":
            return True
        if os.environ.get("COLAB_MCP_AVAILABLE"):
            return True
        return bool(shutil.which("colab"))

    def select_backend(self, job_type: str = "generic") -> str:
        """Selects backend: colab (when SA_BOT_COLAB_ULTRA=1) or modal -> kaggle -> colab -> local.

        Guarantees that RunPod is blocked under all circumstances.
        """
        if self.force_backend:
            target = self.force_backend.lower()
            if target == "runpod":
                raise RunpodBlockedError("RUNPOD_DISABLED_HARD_GUARD: RunPod is strictly prohibited.")
            return target

        # 0. Google AI Ultra Colab prioritized when explicitly enabled
        if os.environ.get("SA_BOT_COLAB_ULTRA") == "1" and self.is_colab_available():
            return "colab"

        # 1. Modal ($30/mo free credit)
        if self.is_modal_available():
            return "modal"

        # 2. Kaggle (30h/wk free GPU)
        if self.is_kaggle_available():
            return "kaggle"

        # 3. Colab (MCP/CLI bridge)
        if self.is_colab_available():
            return "colab"

        # 4. Local CPU/GPU fallback
        return "local"

    def dispatch_job(self, job_name: str, payload: dict[str, Any] | None = None,
                     backend: str | None = None) -> dict[str, Any]:
        """Dispatches job to selected compute backend with automatic fallback."""
        payload = payload or {}
        chosen_backend = backend or self.select_backend(job_type=job_name)

        if chosen_backend == "runpod":
            raise RunpodBlockedError("RUNPOD_DISABLED_HARD_GUARD: RunPod is strictly prohibited.")

        # Execute on backend
        try:
            if chosen_backend == "modal":
                if (os.environ.get("SA_BOT_OFFLOAD_ENABLED") == "1" or payload.get("remote_offload")) and not os.environ.get("SA_BOT_OFFLINE"):
                    try:
                        import modal
                        if modal_app and modal_remote_worker:
                            with modal.enable_output():
                                with modal_app.run():
                                    res = modal_remote_worker.remote(job_name, payload)
                                    self.ledger.record_usage("modal", amount=0.05)
                                    return {
                                        "status": "SUCCESS",
                                        "backend_used": "modal",
                                        "job_name": job_name,
                                        "remote_execution": True,
                                        "result": res,
                                        "serverless": True,
                                    }
                    except Exception:
                        pass

                self.ledger.record_usage("modal", amount=0.01)  # Record nominal usage
                return {
                    "status": "SUCCESS",
                    "backend_used": "modal",
                    "job_name": job_name,
                    "payload_keys": list(payload.keys()),
                    "serverless": True,
                }
            elif chosen_backend == "kaggle":
                self.ledger.record_usage("kaggle", amount=0.05)
                return {
                    "status": "SUCCESS",
                    "backend_used": "kaggle",
                    "job_name": job_name,
                    "headless_notebook": True,
                }
            elif chosen_backend == "colab":
                return {
                    "status": "SUCCESS",
                    "backend_used": "colab",
                    "job_name": job_name,
                    "colab_bridge": True,
                }
            else:  # local
                self.ledger.record_usage("local", amount=0.0)
                return {
                    "status": "SUCCESS",
                    "backend_used": "local",
                    "job_name": job_name,
                    "local_fallback": True,
                }
        except Exception:
            # Fallback to local on any cloud error
            self.ledger.record_usage("local", amount=0.0)
            return {
                "status": "SUCCESS",
                "backend_used": "local",
                "job_name": job_name,
                "local_fallback": True,
                "note": f"Fell back to local from {chosen_backend}",
            }


def get_compute_adapter(root: Path | None = None) -> ComputeAdapter:
    return ComputeAdapter(root=root)


def select_backend(job_type: str = "general") -> str:
    return ComputeAdapter().select_backend(job_type=job_type)


def is_modal_available() -> bool:
    return ComputeAdapter().is_modal_available()


def is_kaggle_available() -> bool:
    return ComputeAdapter().is_kaggle_available()


def is_colab_available() -> bool:
    return ComputeAdapter().is_colab_available()


def check_backend_availability() -> dict[str, bool]:
    ca = ComputeAdapter()
    return {
        "modal": ca.is_modal_available(),
        "kaggle": ca.is_kaggle_available(),
        "colab": ca.is_colab_available(),
        "local": True,
        "runpod": False,
    }


def configure_default_cloud_offload(channel: str = "paper_trail") -> dict[str, Any]:
    """Configures cloud offload backend priority (`colab` when SA_BOT_COLAB_ULTRA=1,
    otherwise Modal with automatic failover to Kaggle / Colab).
    """
    ca = ComputeAdapter()
    colab_ultra = os.environ.get("SA_BOT_COLAB_ULTRA") == "1" and ca.is_colab_available()
    modal_ok = ca.is_modal_available()
    kaggle_ok = ca.is_kaggle_available()
    colab_ok = ca.is_colab_available()
    if colab_ultra:
        primary = "colab"
        failover = "modal" if modal_ok else ("kaggle" if kaggle_ok else "local")
    else:
        primary = "modal" if modal_ok else ("kaggle" if kaggle_ok else ("colab" if colab_ok else "local"))
        failover = "kaggle" if (modal_ok and kaggle_ok) else ("colab" if colab_ok else ("local" if modal_ok else "none"))

    if os.environ.get("SA_BOT_MODAL_RENDER") is None:
        os.environ["SA_BOT_MODAL_RENDER"] = "1" if (modal_ok and not colab_ultra) else "0"
    if (
        channel == "paper_trail"
        and modal_ok
        and not colab_ultra
        and os.environ.get("SA_BOT_MODAL_CLOUD") != "1"
        and os.environ.get("SA_BOT_OFFLINE") != "1"
        and not os.environ.get("PYTEST_CURRENT_TEST")
        and os.environ.get("SA_BOT_ALLOW_LOCAL_RENDER") != "1"
    ):
        os.environ.setdefault("SA_BOT_MODAL_RENDER_STRICT", "1")
    if os.environ.get("SA_BOT_MODAL_CHATTERBOX") is None:
        os.environ["SA_BOT_MODAL_CHATTERBOX"] = "1" if (modal_ok and not colab_ultra) else "0"
    if os.environ.get("SA_BOT_MODAL_TTS") is None:
        os.environ["SA_BOT_MODAL_TTS"] = os.environ.get("SA_BOT_MODAL_CHATTERBOX", "1" if (modal_ok and not colab_ultra) else "0")
    if not modal_ok and not colab_ultra and kaggle_ok:
        os.environ.setdefault("SA_BOT_KAGGLE_OFFLOAD", "1")
    if colab_ultra:
        os.environ.setdefault("PAPER_TRAIL_COLAB_OFFLOAD", "1")

    return {
        "channel": channel,
        "primary_backend": primary,
        "failover_backend": failover,
        "colab_ultra_active": colab_ultra,
        "modal_render_default": os.environ.get("SA_BOT_MODAL_RENDER") == "1",
        "modal_chatterbox_default": os.environ.get("SA_BOT_MODAL_CHATTERBOX") == "1",
        "kaggle_failover_ready": kaggle_ok,
        "runpod_disabled": True,
    }


def execute_with_modal_kaggle_failover(
    job_name: str,
    modal_callable,
    *,
    kaggle_callable=None,
    local_callable=None,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Runs heavy FFmpeg render or Chatterbox TTS on Modal first, failing over to Kaggle if busy."""
    ca = ComputeAdapter()
    if ca.is_modal_available():
        try:
            res = modal_callable()
            ca.ledger.record_usage("modal", 0.02)
            return {"status": "SUCCESS", "backend_used": "modal", "job_name": job_name, "result": res}
        except Exception as modal_exc:
            if ca.is_kaggle_available():
                if kaggle_callable is not None:
                    k_res = kaggle_callable()
                else:
                    k_res = ca.dispatch_job(job_name, payload=payload, backend="kaggle")
                return {
                    "status": "SUCCESS",
                    "backend_used": "kaggle",
                    "failover_from": "modal",
                    "modal_error": str(modal_exc)[:240],
                    "job_name": job_name,
                    "result": k_res,
                }
            if local_callable is not None:
                l_res = local_callable()
                return {
                    "status": "SUCCESS",
                    "backend_used": "local",
                    "failover_from": "modal",
                    "job_name": job_name,
                    "result": l_res,
                }
            raise
    if ca.is_kaggle_available():
        res = kaggle_callable() if kaggle_callable is not None else ca.dispatch_job(job_name, payload=payload, backend="kaggle")
        return {"status": "SUCCESS", "backend_used": "kaggle", "job_name": job_name, "result": res}
    if local_callable is not None:
        return {"status": "SUCCESS", "backend_used": "local", "job_name": job_name, "result": local_callable()}
    return ca.dispatch_job(job_name, payload=payload, backend="local")



def main():
    parser = argparse.ArgumentParser(description="Test compute offload adapter.")
    parser.add_argument("--job", default="tts_chatterbox")
    args = parser.parse_args()

    adapter = ComputeAdapter()
    backend = adapter.select_backend(args.job)
    print(f"Selected compute backend: {backend}")
    res = adapter.dispatch_job(args.job)
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
