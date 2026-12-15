"""Fix advisor for the quality loop (quality_loop).

Proposes ONLY allowlisted fixes, mapped from the failed deterministic gates
and/or weak consensus dimensions. Gemini is OPTIONAL and OFF by default
(``auto_calls_enabled: false``); when enabled it still enforces the shared
scheduler + ``quota_runtime.gemini_admission()`` (429 → 3 retries with
``backoff_delay`` base 2.0 ×2), a per-session cap of 2, and treats every
admission refusal / ``Deferred`` as an offline fallback — never a network
attempt. Proposals always require explicit owner approval before
:mod:`.git_guard` applies them.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from .git_guard import AllowlistViolation
from .judges import DIMENSIONS
from .metrics import failed_gates

# Allowlisted fixes: each maps to an allowlisted file (see git_guard.DEFAULT_ALLOWLIST).
ALLOWLISTED_FIXES: Dict[str, Dict[str, Any]] = {
    "loudness_lufs": {"file": "config.editorial_pro_v2.json",
                      "action": "re-run deterministic master_audio to hit -14 LUFS target (owner-approved)"},
    "true_peak_dbtp_max": {"file": "config.editorial_pro_v2.json",
                           "action": "lower render loudness / apply limiter ceiling at -1.5 dBTP"},
    "jitter_px_max": {"file": "tools/render.py",
                      "action": "disable subpixel/float positioning in render pass (snap to integer px)"},
    "caption_overflow_max": {"file": "tools/caption_render.py",
                             "action": "shrink caption font size / wrap longer lines within safe area"},
    "mid_word_cuts_max": {"file": "tools/ass.py",
                          "action": "shift cut points to nearest word boundary in ASS timing"},
    "cuts_per_minute": {"file": "tools/editorial_pro_v2_render.py",
                        "action": "adjust shot pacing to land inside 2..10 cuts/min"},
    "repeated_visuals_max": {"file": "tools/editorial_pro_v2_render.py",
                             "action": "swap repeated broll segment for a distinct cutaway asset"},
    "black_or_frozen_frames_max": {"file": "bot_editorial_pro.py",
                                   "action": "drop/replace black or frozen source segment in shot list"},
    "regression_check_coverage": {"file": "tools/quality_loop/loop_config.json",
                                  "action": "restore deterministic gate coverage (no gate may be removed)"},
    "story_flow_weak": {"file": "tools/editorial_pro_v2_render.py",
                        "action": "re-order shots to strengthen narrative progression"},
    "visual_variety_weak": {"file": "tools/editorial_pro_v2_render.py",
                            "action": "increase distinct broll assets to raise visual variety"},
    "contextual_broll_weak": {"file": "tools/editorial_pro_v2_render.py",
                              "action": "add a contextual broll cutaway adjacent to the weak segment"},
}


@dataclass
class Proposal:
    fix_id: str
    reason: str
    file: str
    action: str
    requires_owner_approval: bool = True


@dataclass
class GeminiOutcome:
    status: str
    detail: str = ""
    calls_used: int = 0
    payload: Optional[Dict[str, Any]] = None


class GeminiDisabled(Exception):
    """Raised when auto Gemini calls are not enabled (default)."""


class _Session:
    def __init__(self, cap: int) -> None:
        self.cap = cap
        self.calls = 0

    def can_call(self) -> bool:
        return self.calls < self.cap

    def use(self) -> None:
        self.calls += 1


class FixAdvisor:
    def __init__(self, *, session_cap: int = 2,
                 auto_calls_enabled: bool = False,
                 gemini_fn: Optional[Callable[..., Dict[str, Any]]] = None,
                 scheduler=None,
                 admission: Optional[Callable] = None,
                 backoff: Optional[Callable[[int], float]] = None,
                 sleep: Optional[Callable[[float], None]] = None,
                 classifier: Optional[Callable[[Any], str]] = None) -> None:
        self._session = _Session(session_cap)
        self.auto_calls_enabled = bool(auto_calls_enabled)
        self._gemini_fn = gemini_fn
        self._scheduler = scheduler
        self._admission = admission or self._default_admission
        self._backoff = backoff or self._default_backoff
        self._sleep = sleep or (lambda s: None)
        self._classifier = classifier or self._default_classifier
        self.outcomes: List[GeminiOutcome] = []

    # -- default adapters (lazily resolved, never force a network path) --------
    @staticmethod
    def _default_admission(*args: Any, **kwargs: Any) -> Any:
        try:
            from quota_runtime import gemini_admission
        except Exception:
            return None
        try:
            return gemini_admission(*args, **kwargs)
        except Exception:
            return None

    @staticmethod
    def _default_backoff(attempt: int) -> float:
        try:
            from gemini_request_scheduler import backoff_delay
            return float(backoff_delay(attempt, base=2.0, factor=2.0, cap=60.0))
        except Exception:
            return 2.0 * (2.0 ** max(0, attempt))

    @staticmethod
    def _default_classifier(resp: Any) -> str:
        try:
            from gemini_request_scheduler import classify_http_response
            return str(classify_http_response(resp))
        except Exception:
            return "error"

    # -- proposal generation (always deterministic, no network) ----------------
    def propose(self, report: Dict[str, Any], ass_text: str = "") -> List[Proposal]:
        out: List[Proposal] = []
        seen: set = set()
        for gate in failed_gates(report):
            fix_id = gate if gate in ALLOWLISTED_FIXES else "regression_check_coverage"
            spec = ALLOWLISTED_FIXES[fix_id]
            if fix_id in seen:
                continue
            seen.add(fix_id)
            out.append(Proposal(fix_id, f"deterministic gate failed: {gate}",
                                spec["file"], spec["action"]))
        # Weak dimensions (below per-dim floor) get a narrative fix proposal.
        cons = report.get("consensus") or {}
        for dim in ("story_flow", "visual_variety", "contextual_broll"):
            key = f"{dim}_weak"
            if key in ALLOWLISTED_FIXES and cons.get(dim, 5.0) < 4.0 and key not in seen:
                seen.add(key)
                spec = ALLOWLISTED_FIXES[key]
                out.append(Proposal(key, f"consensus {dim}={cons.get(dim)} below 4.0",
                                    spec["file"], spec["action"]))
        return out

    # -- optional Gemini consult (OFF by default) ------------------------------
    def consult_gemini(self, report: Dict[str, Any],
                       project: str = "sa-viral-bot",
                       model: str = "gemini",
                       request_type: str = "quality_loop",
                       content: str = "") -> GeminiOutcome:
        if not self.auto_calls_enabled:
            return GeminiOutcome("disabled",
                                 "auto Gemini calls disabled by default; offline proposals only", 0)
        if not self._session.can_call():
            return GeminiOutcome("budget_exhausted", f"session cap {self._session.cap} reached",
                                 self._session.calls)
        adm = self._admission(project, model, request_type, content)
        if adm is None:
            return GeminiOutcome("unavailable",
                                 "gemini_admission unavailable (no shared quota root); offline fallback",
                                 self._session.calls)
        decision = getattr(adm, "decision", None)
        if decision == "deferred":
            return GeminiOutcome("deferred", getattr(adm, "code", "Deferred"), self._session.calls)
        if decision != "allow":
            return GeminiOutcome("refused", getattr(adm, "reason", "admission refused"),
                                 self._session.calls)
        if self._scheduler is None:
            try:
                from gemini_request_scheduler import get_shared_scheduler
                self._scheduler = get_shared_scheduler()
            except Exception:
                return GeminiOutcome("unavailable", "scheduler unavailable; offline fallback",
                                     self._session.calls)
        if self._gemini_fn is None:
            return GeminiOutcome("unavailable",
                                 "no gemini callable configured; offline fallback", self._session.calls)
        max_attempts = 3
        for attempt in range(1, max_attempts + 1):
            self._session.use()
            try:
                with self._scheduler:
                    resp = self._gemini_fn(report=report, project=project, model=model)
            except Exception as exc:
                label = self._classifier(exc)
                if label == "retryable" and attempt < max_attempts:
                    self._sleep(self._backoff(attempt))
                    continue
                return GeminiOutcome("error", f"{label}: {exc}", self._session.calls)
            label = self._classifier(resp)
            if label == "retryable" and attempt < max_attempts:
                self._sleep(self._backoff(attempt))
                continue
            if label == "refused":
                return GeminiOutcome("refused", "gemini request refused by backend",
                                     self._session.calls)
            if isinstance(resp, dict):
                outcome = GeminiOutcome("ok", "gemini consult ok", self._session.calls, resp)
            else:
                outcome = GeminiOutcome("ok", "gemini consult ok", self._session.calls)
            self.outcomes.append(outcome)
            return outcome
        return GeminiOutcome("error", "max attempts reached", self._session.calls)

    # -- safety: never allow a proposal outside the allowlist ------------------
    def validate_proposal(self, proposal: Proposal) -> None:
        from .git_guard import GitGuard
        GitGuard().check_write(proposal.file)
        # Guard against accidental protected paths via malformed specs.
        if proposal.file not in {s["file"] for s in ALLOWLISTED_FIXES.values()}:
            raise AllowlistViolation(proposal.file)
