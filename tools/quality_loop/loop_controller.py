"""Bounded, deterministic, DEV-only quality-loop task-state controller.

This is a *task-state* controller: it drives one offline quality loop over
injected candidate reports, judges each one with the deterministic offline
critics in :mod:`.judges`, and stops under a fully testable stop policy.

Design goals (Stage 2, DEV-only):
  * A total state machine: every ``start()`` exits
    ``PENDING -> RUNNING -> ACCEPTED | REJECTED``. Terminal states are
    immutable and a controller can only ever enter ``RUNNING`` once.
  * Bounded by design and by test:
      - at most ``max_iterations`` (default **six**) iterations,
      - at most ``max_consecutive_non_improvements`` (default **two**)
        consecutive non-improvements -> ``stalled``,
      - at most ``stall_read_limit`` (default **eight**) total non-accepting
        reads -> ``read_stall`` (a hard anti-livelock read budget),
      - a wall-clock time budget -> ``time_budget``.
  * A persistent JSON checkpoint is written at every state transition using an
    **atomic replace** (temp file + ``os.replace``), so a crash can never leave
    a half-written checkpoint.
  * A first-class **rollback decision state**: on any ``REJECTED`` outcome the
    controller rolls the allowlisted files back to the pre-run snapshot (via
    the existing :class:`.git_guard.GitGuard`); on ``ACCEPTED`` it keeps the
    allowlisted changes and records a ``KEEP`` decision.
  * Isolation: stdlib only (``json``, ``math``, ``os``, ``time``,
    ``dataclasses``, ``enum``, ``pathlib``, ``typing``) plus the two sibling
    modules :mod:`.judges` and :mod:`.git_guard`. No network, no subprocess,
    no threads, no queues, no providers, no RunPod, no publishing. The only
    disk writer besides the checkpoint is ``GitGuard`` (read-only git, backups
    outside the repo).

Time is never real: all clock reads flow through an injectable ``clock``
(default :func:`time.monotonic`), so every controller test is deterministic.
"""
from __future__ import annotations

import json
import math
import os
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Union

from . import judges
from .git_guard import GitGuard

SCHEMA_VERSION = "1.0.0"


# -- errors -----------------------------------------------------------------

class StopPolicyError(ValueError):
    """A :class:`StopPolicy` value is out of range."""


class InvalidTransition(RuntimeError):
    """A state transition is illegal (e.g. starting an already-started loop)."""


class ReportError(RuntimeError):
    """The candidate producer failed (raised or returned a non-dict)."""


# -- states -----------------------------------------------------------------

class LoopState(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"


class RollbackAction(str, Enum):
    """The rollback decision state recorded for a terminal outcome."""

    KEEP = "keep"            # ACCEPTED: keep allowlisted changes (no rollback)
    ROLLBACK = "rollback"    # REJECTED: restore allowlisted files to baseline
    NONE = "none"            # no guard configured: nothing to roll back


# -- policy -----------------------------------------------------------------

@dataclass(frozen=True)
class StopDecision:
    stop: bool
    reason: str  # "accept" | "time_budget" | "max_iterations" | "stalled" | "read_stall" | "continue"


@dataclass(frozen=True)
class StopPolicy:
    """Pure, unit-testable stop policy. All values are injected / validated."""

    max_iterations: int = 6
    min_per_dim: float = 4.0
    min_avg: float = 4.3
    max_wall_seconds: Optional[float] = None
    max_consecutive_non_improvements: int = 2
    stall_read_limit: int = 8
    clock: Callable[[], float] = field(default=time.monotonic)

    def validate(self) -> "StopPolicy":
        if isinstance(self.max_iterations, bool) or not isinstance(self.max_iterations, int) \
                or self.max_iterations < 1:
            raise StopPolicyError("max_iterations must be a positive integer")
        if not (1.0 <= float(self.min_per_dim) <= 5.0):
            raise StopPolicyError("min_per_dim must be within [1, 5]")
        if not (1.0 <= float(self.min_avg) <= 5.0):
            raise StopPolicyError("min_avg must be within [1, 5]")
        if self.max_wall_seconds is not None:
            ok = (not isinstance(self.max_wall_seconds, bool)
                  and isinstance(self.max_wall_seconds, (int, float))
                  and math.isfinite(self.max_wall_seconds)
                  and self.max_wall_seconds > 0)
            if not ok:
                raise StopPolicyError("max_wall_seconds must be a finite positive number")
        if isinstance(self.max_consecutive_non_improvements, bool) \
                or not isinstance(self.max_consecutive_non_improvements, int) \
                or self.max_consecutive_non_improvements < 1:
            raise StopPolicyError("max_consecutive_non_improvements must be >= 1")
        if isinstance(self.stall_read_limit, bool) \
                or not isinstance(self.stall_read_limit, int) \
                or self.stall_read_limit < 1:
            raise StopPolicyError("stall_read_limit must be >= 1")
        if not callable(self.clock):
            raise StopPolicyError("clock must be callable")
        return self

    def evaluate(self, *, iteration: int, elapsed_seconds: float = 0.0,
                 accepted: bool = False, consecutive_non_improvements: int = 0,
                 total_reads: int = 0) -> StopDecision:
        """Pure decision function of its inputs (order matters, no I/O)."""
        if accepted:
            return StopDecision(True, "accept")
        if self.max_wall_seconds is not None and elapsed_seconds >= self.max_wall_seconds:
            return StopDecision(True, "time_budget")
        if iteration >= self.max_iterations:
            return StopDecision(True, "max_iterations")
        if consecutive_non_improvements >= self.max_consecutive_non_improvements:
            return StopDecision(True, "stalled")
        if total_reads >= self.stall_read_limit:
            return StopDecision(True, "read_stall")
        return StopDecision(False, "continue")


# -- records / outcome ------------------------------------------------------

@dataclass
class IterationRecord:
    iteration: int
    started_at: float
    finished_at: float
    consensus: Dict[str, float]
    gate: Dict[str, Any]
    accepted: bool
    avg: float
    improved: bool
    judge_a: Optional[Dict[str, Any]] = None
    judge_b: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "iteration": self.iteration,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "consensus": self.consensus,
            "gate": self.gate,
            "accepted": self.accepted,
            "avg": self.avg,
            "improved": self.improved,
            "judge_a": self.judge_a,
            "judge_b": self.judge_b,
        }


@dataclass(frozen=True)
class RollbackDecision:
    """The recorded rollback decision state for a terminal outcome."""

    action: RollbackAction
    reason: str
    manifest: Optional[Dict[str, str]]
    executed: bool
    detail: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "action": self.action.value,
            "reason": self.reason,
            "manifest": self.manifest,
            "executed": self.executed,
            "detail": self.detail,
        }


@dataclass
class LoopOutcome:
    state: LoopState
    stop_reason: str
    iterations: List[IterationRecord]
    elapsed_seconds: float
    guard_manifest: Optional[Dict[str, str]] = None
    rollback: Optional[RollbackDecision] = None
    checkpoint_persisted: bool = True
    checkpoint_error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "state": self.state.value,
            "stop_reason": self.stop_reason,
            "elapsed_seconds": self.elapsed_seconds,
            "guard_manifest": self.guard_manifest,
            "rollback": self.rollback.to_dict() if self.rollback else None,
            "iterations": [it.to_dict() for it in self.iterations],
            "checkpoint_persisted": self.checkpoint_persisted,
            "checkpoint_error": self.checkpoint_error,
        }


ProduceCandidate = Callable[[int, Optional[IterationRecord]], Dict[str, Any]]
AssText = Union[str, Callable[[], str]]


# -- atomic persistence -----------------------------------------------------

def atomic_write_json(path: Union[str, Path], payload: Dict[str, Any]) -> Path:
    """Atomically persist ``payload`` as JSON at ``path``.

    Writes to a sibling ``<name>.tmp`` file, flushes + fsyncs, then performs an
    atomic ``os.replace`` over the destination. A crash at any point therefore
    leaves either the previous checkpoint or the new one -- never a torn file.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    data = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    with tmp.open("w", encoding="utf-8") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    return path


# -- controller -------------------------------------------------------------

class LoopController:
    """Drives one bounded offline quality loop over injected candidates."""

    def __init__(self, root: Union[str, Path], *,
                 produce_candidate: ProduceCandidate,
                 ass_text: Optional[AssText] = None,
                 policy: Optional[StopPolicy] = None,
                 guard: Optional[GitGuard] = None,
                 checkpoint_path: Optional[Union[str, Path]] = None) -> None:
        self.root = Path(root)
        self.produce_candidate = produce_candidate
        self.ass_text = ass_text
        self.policy = (policy or StopPolicy()).validate()
        self.guard = guard
        self.checkpoint_path = Path(checkpoint_path) if checkpoint_path is not None else None

        self._state = LoopState.PENDING
        self._stop_reason: Optional[str] = None
        self._iterations: List[IterationRecord] = []
        self._rollback: Optional[RollbackDecision] = None
        self._t0: Optional[float] = None
        self._best_avg: Optional[float] = None
        self._consecutive_non_improvements = 0
        self._total_reads = 0
        self._snapshot_manifest: Optional[Dict[str, str]] = None
        self._judge_error: Optional[str] = None
        self._checkpoint_persisted = True
        self._checkpoint_error: Optional[str] = None

    # -- public surface -----------------------------------------------------
    @property
    def state(self) -> LoopState:
        return self._state

    @property
    def stop_reason(self) -> Optional[str]:
        return self._stop_reason

    @property
    def rollback(self) -> Optional[RollbackDecision]:
        return self._rollback

    def start(self) -> LoopOutcome:
        if self._state is not LoopState.PENDING:
            raise InvalidTransition(
                f"cannot start loop from terminal/started state {self._state.value}")

        # Take a rollback baseline before any candidate runs.
        if self.guard is not None:
            self._snapshot_manifest = self.guard.snapshot(stamp=f"qlv{SCHEMA_VERSION}")

        self._state = LoopState.RUNNING
        self._t0 = self.policy.clock()
        self._write_checkpoint(iteration=0)

        state = LoopState.REJECTED
        reason = "max_iterations"
        prev: Optional[IterationRecord] = None
        report_error: Optional[ReportError] = None

        try:
            for i in range(1, self.policy.max_iterations + 1):
                t_start = self.policy.clock()
                report = self._produce(i, prev)
                try:
                    ass_text = self._ass()
                    a = judges.critic_a(report, ass_text)
                    b = judges.critic_b(report, ass_text)
                    cons = judges.consensus([a, b])
                    gate = judges.consensus_meets_thresholds(
                        cons, self.policy.min_per_dim, self.policy.min_avg)
                    accepted = bool(gate.get("ok"))
                    cur_avg = float(gate.get("avg", 0.0))
                except Exception as exc:
                    # F-1: an unexpected judge error (e.g. a wrong-typed metric
                    # value) must never escape and leave the loop RUNNING: end
                    # REJECTED, attempt rollback, and write a terminal
                    # checkpoint where the filesystem permits.
                    self._judge_error = (
                        f"iteration {i}: {type(exc).__name__}: {exc}")
                    state, reason = LoopState.REJECTED, "judge_error"
                    break
                t_end = self.policy.clock()

                improved = self._best_avg is None or cur_avg > self._best_avg
                if improved:
                    self._best_avg = cur_avg
                    self._consecutive_non_improvements = 0
                else:
                    self._consecutive_non_improvements += 1
                self._total_reads += 1

                rec = IterationRecord(
                    iteration=i,
                    started_at=t_start,
                    finished_at=t_end,
                    consensus=cons,
                    gate=gate,
                    accepted=accepted,
                    avg=cur_avg,
                    improved=improved,
                    judge_a=a.to_dict(),
                    judge_b=b.to_dict(),
                )
                self._iterations.append(rec)
                self._write_checkpoint(iteration=i)

                if accepted:
                    state, reason = LoopState.ACCEPTED, "accept"
                    break

                decision = self.policy.evaluate(
                    iteration=i,
                    elapsed_seconds=self.policy.clock() - self._t0,
                    accepted=False,
                    consecutive_non_improvements=self._consecutive_non_improvements,
                    total_reads=self._total_reads,
                )
                if decision.stop:
                    state, reason = LoopState.REJECTED, decision.reason
                    break

                prev = rec
            else:
                # Defensive: should be unreachable because ``evaluate`` stops at
                # iteration == max_iterations, but keep the loop total.
                state, reason = LoopState.REJECTED, "max_iterations"
        except ReportError as exc:
            report_error = exc
            state, reason = LoopState.REJECTED, "report_error"

        self._finalize(state, reason)

        if report_error is not None:
            raise report_error
        return LoopOutcome(
            state=state,
            stop_reason=reason,
            iterations=list(self._iterations),
            elapsed_seconds=(self.policy.clock() - self._t0) if self._t0 is not None else 0.0,
            guard_manifest=self._snapshot_manifest,
            rollback=self._rollback,
            checkpoint_persisted=self._checkpoint_persisted,
            checkpoint_error=self._checkpoint_error,
        )

    # -- internals ----------------------------------------------------------
    def _ass(self) -> str:
        if self.ass_text is None:
            return ""
        if callable(self.ass_text):
            return str(self.ass_text())
        return str(self.ass_text)

    def _produce(self, i: int, prev: Optional[IterationRecord]) -> Dict[str, Any]:
        try:
            report = self.produce_candidate(i, prev)
        except ReportError:
            raise
        except Exception as exc:  # total behavior: any failure is a report error
            raise ReportError(
                f"iteration {i}: producer raised {type(exc).__name__}") from exc
        if not isinstance(report, dict):
            raise ReportError(
                f"iteration {i}: candidate must be a dict, got {type(report).__name__}")
        return report

    def _finalize(self, state: LoopState, reason: str) -> None:
        self._state = state
        self._stop_reason = reason
        manifest = self._snapshot_manifest

        if self.guard is None:
            self._rollback = RollbackDecision(
                RollbackAction.NONE, reason, manifest, False, "no guard configured")
        elif state is LoopState.ACCEPTED:
            # Success: keep the loop's allowlisted changes (no rollback).
            # F-2: safe verify-on-accept -- run guard.verify() and record its
            # outcome honestly; a failure never escapes as an exception and
            # never flips the KEEP decision.
            self._rollback = RollbackDecision(
                RollbackAction.KEEP, reason, manifest, True,
                f"accepted; allowlisted changes kept (no rollback); "
                f"{self._safe_verify()}")
        else:
            # Failure: roll the allowlisted files back to the pre-run snapshot.
            try:
                restored = self.guard.restore()
                self._rollback = RollbackDecision(
                    RollbackAction.ROLLBACK, reason, manifest, True,
                    f"rolled back {len(restored)} file(s) to baseline")
            except Exception as exc:
                self._rollback = RollbackDecision(
                    RollbackAction.ROLLBACK, reason, manifest, False,
                    f"rollback_failed: {type(exc).__name__}")

        self._write_checkpoint(iteration=len(self._iterations))

    def _safe_verify(self) -> str:
        """Run ``guard.verify()`` on accept without letting an exception escape.

        Returns a short, honest detail string: ``"verify_ok"`` when every
        allowlisted file still matches the latest manifest, otherwise
        ``"verify_failed: <ExcType>"`` (expected when the loop itself modified
        allowlisted files after the pre-run snapshot, or a genuine snapshot
        inconsistency). The accept decision is never changed by verify.
        """
        if self.guard is None:
            return "no_guard"
        try:
            self.guard.verify()
        except Exception as exc:  # total behavior: never let accept escape
            return f"verify_failed: {type(exc).__name__}"
        return "verify_ok"

    def _write_checkpoint(self, iteration: int) -> bool:
        """Attempt one checkpoint write; returns True on success.

        A filesystem failure never escapes ``start()``: it is recorded in
        ``self._checkpoint_error`` and surfaced through the outcome, so the
        controller never claims a checkpoint it failed to persist.
        """
        if self.checkpoint_path is None:
            return True
        payload = {
            "schema_version": SCHEMA_VERSION,
            "state": self._state.value,
            "stop_reason": self._stop_reason,
            "iteration": iteration,
            "total_reads": self._total_reads,
            "best_avg": self._best_avg,
            "consecutive_non_improvements": self._consecutive_non_improvements,
            "elapsed_seconds": (self.policy.clock() - self._t0) if self._t0 is not None else 0.0,
            "rollback_action": self._rollback.action.value if self._rollback else None,
            "judge_error": self._judge_error,
            "checkpoint_persisted": self._checkpoint_persisted,
            "checkpoint_error": self._checkpoint_error,
            "history": [
                {
                    "iteration": r.iteration,
                    "avg": r.avg,
                    "improved": r.improved,
                    "accepted": r.accepted,
                }
                for r in self._iterations
            ],
        }
        try:
            atomic_write_json(self.checkpoint_path, payload)
        except Exception as exc:
            self._checkpoint_persisted = False
            self._checkpoint_error = f"checkpoint_failed: {type(exc).__name__}"
            return False
        self._checkpoint_persisted = True
        return True


__all__ = [
    "SCHEMA_VERSION",
    "LoopState",
    "RollbackAction",
    "StopPolicy",
    "StopDecision",
    "IterationRecord",
    "RollbackDecision",
    "LoopOutcome",
    "LoopController",
    "StopPolicyError",
    "InvalidTransition",
    "ReportError",
    "atomic_write_json",
]
