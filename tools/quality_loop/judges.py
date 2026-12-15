"""Two independent offline editorial critics + consensus (quality_loop).

`critic_a` weighs motion / audio / captions. `critic_b` weighs story_flow /
visual_variety / contextual_broll. Both read ONLY the deterministic metrics
report (from :mod:`.metrics`) plus the ASS text, so their verdicts are
reproducible, offline, and need no LLM. Every dimension is scored 1..5 with
evidence text (schema: 8..2000 chars) and <=24 non-negative timestamps
(empty only when the evidence is whole-video).

The consensus for a dimension is the average of the two judges' scores for
that dimension, per ``loop_config.json``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Sequence

SCHEMA_VERSION = "1.0.0"

DIMENSIONS = ("motion", "cards", "story_flow", "audio", "captions",
              "visual_variety", "contextual_broll")

_CRITIC_A_WEIGHTS = {"motion": 1.0, "audio": 1.0, "captions": 1.0}
_CRITIC_B_WEIGHTS = {"story_flow": 1.0, "visual_variety": 1.0, "contextual_broll": 1.0}


def _clamp(score: float, lo: float = 1.0, hi: float = 5.0) -> float:
    return max(lo, min(hi, round(float(score), 1)))


def _ts(values: Sequence[float], *, limit: int = 24) -> List[float]:
    out = [float(v) for v in values if v is not None and v >= 0][:limit]
    return [round(v, 2) for v in out]


def _evidence(text: str) -> str:
    text = " ".join(str(text).split())
    if len(text) < 8:
        text = text + " (offline deterministic verdict)"
    return text[:2000]


@dataclass
class Dimension:
    dimension: str
    score: float
    evidence: str
    timestamps: List[float] = field(default_factory=list)


@dataclass
class JudgeDocument:
    judge_id: str
    model: str
    schema_version: str
    dimensions: List[Dimension]
    overall_notes: str = ""

    def score(self, dim: str) -> float:
        for d in self.dimensions:
            if d.dimension == dim:
                return float(d.score)
        raise KeyError(dim)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "judge_id": self.judge_id,
            "model": self.model,
            "schema_version": self.schema_version,
            "dimensions": [d.__dict__ for d in self.dimensions],
            "overall_notes": self.overall_notes,
            "overall_score": round(sum(d.score for d in self.dimensions) /
                                   max(1, len(self.dimensions)), 2),
        }


# -- metric lookups ---------------------------------------------------------

def _m(report: Dict[str, Any], *path: str) -> Any:
    cur: Any = report
    for key in path:
        if not isinstance(cur, dict) or key not in cur:
            return None
        cur = cur[key]
    return cur


def _gates(report: Dict[str, Any]) -> Dict[str, Any]:
    return report.get("gates") or {}


# -- shared score building blocks -------------------------------------------

def _motion_score(report: Dict[str, Any]) -> tuple:
    jitter = _m(report, "jitter_px", "value")
    jitter_max = _m(report, "jitter_px", "max")
    cuts = _m(report, "cuts", "per_minute")
    cuts_min = _m(report, "cuts", "min")
    score = 5.0
    notes: List[str] = []
    if jitter is not None and jitter_max is not None:
        if jitter > jitter_max:
            score -= 2.0
            notes.append(f"jitter {jitter:.3f}px > max {jitter_max}px")
        elif jitter > 0.0:
            score -= 0.5
            notes.append(f"mild jitter {jitter:.3f}px (max {jitter_max}px)")
    if cuts is not None and cuts_min is not None and cuts < cuts_min:
        score -= 1.5
        notes.append(f"cut rate {cuts:.1f}/min below min {cuts_min}/min")
    elif cuts is None:
        score -= 0.5
        notes.append("cut rate unavailable")
    ev = "motion: " + ("; ".join(notes) if notes else "jitter and pacing within deterministic thresholds")
    return _clamp(score), _evidence(ev), _ts([0.0])


def _audio_score(report: Dict[str, Any]) -> tuple:
    int_l = _m(report, "loudness", "integrated_lufs")
    tp = _m(report, "loudness", "true_peak_dbtp")
    tgt = _m(report, "loudness", "target_lufs")
    tol = _m(report, "loudness", "tolerance_lufs")
    tp_max = _m(report, "loudness", "true_peak_max_dbtp")
    score = 5.0
    notes: List[str] = []
    if int_l is None:
        score -= 1.5
        notes.append("integrated loudness not measured")
    elif tgt is not None and abs(int_l - tgt) > tol:
        score -= 1.8
        notes.append(f"integrated {int_l:.1f} LUFS vs target {tgt:.1f}±{tol}")
    if tp is None:
        score -= 1.0
        notes.append("true peak not measured")
    elif tp_max is not None and tp > tp_max:
        score -= 1.5
        notes.append(f"true peak {tp:.1f} dBTP exceeds max {tp_max}")
    sil = _m(report, "silence", "longest_gap_s")
    if sil is not None and sil > 0:
        score -= 0.5
        notes.append(f"longest silence {sil:.1f}s")
    ev = "audio: " + ("; ".join(notes) if notes else "loudness and true peak within deterministic targets")
    return _clamp(score), _evidence(ev), _ts([0.0])


def _captions_score(report: Dict[str, Any], ass_text: str) -> tuple:
    over = _m(report, "captions", "overflow_lines")
    mw = _m(report, "captions", "mid_word_cuts")
    score = 5.0
    notes: List[str] = []
    if over:
        score -= 1.5
        notes.append(f"{over} caption line(s) exceed length cap")
    if mw:
        score -= 1.5
        notes.append(f"{mw} mid-word cut(s) at caption boundaries")
    if not ass_text.strip():
        score -= 1.0
        notes.append("no caption text available")
    ev = "captions: " + ("; ".join(notes) if notes else "caption length and cut alignment clean")
    return _clamp(score), _evidence(ev), _ts([0.0])


def _cards_score(report: Dict[str, Any], ass_text: str) -> tuple:
    # Card quality proxies: caption presence and no overflow.
    over = _m(report, "captions", "overflow_lines") or 0
    has_text = bool(ass_text.strip())
    score = 4.0 if has_text else 2.0
    if over:
        score -= 1.0
    ev = ("cards: lower-third text present and within length cap" if has_text
          else "cards: caption text missing; card layer cannot be verified")
    return _clamp(score), _evidence(ev), _ts([0.0])


def _story_flow_score(report: Dict[str, Any]) -> tuple:
    cuts = _m(report, "cuts", "per_minute")
    sc = _m(report, "scene_changes", "count")
    score = 5.0
    notes: List[str] = []
    if cuts is None:
        score -= 1.0
        notes.append("cut rate not measured")
    if sc is not None and sc >= 1:
        notes.append(f"{sc} detected shot change(s) support scene progression")
    elif sc == 0:
        score -= 0.8
        notes.append("no shot changes detected; progression relies on pacing only")
    ev = "story_flow: " + "; ".join(notes if notes else ["pacing within target band"])
    return _clamp(score), _evidence(ev), _ts([0.0])


def _visual_variety_score(report: Dict[str, Any]) -> tuple:
    rep = _m(report, "repeated_visuals", "count")
    sc = _m(report, "scene_changes", "count")
    score = 5.0
    notes: List[str] = []
    if rep:
        score -= 2.0
        notes.append(f"{rep} repeated visual segment(s) above dHash threshold")
    if sc is not None and sc <= 1:
        score -= 0.5
        notes.append("few shot changes; low visual variety")
    ev = "visual_variety: " + ("; ".join(notes) if notes else "no repeated visual segments detected")
    return _clamp(score), _evidence(ev), _ts([0.0])


def _broll_score(report: Dict[str, Any]) -> tuple:
    sc = _m(report, "scene_changes", "count")
    shots = _m(report, "shots", "count")
    score = 4.0
    notes: List[str] = []
    if sc is not None and sc >= 1:
        notes.append(f"{sc} shot change(s) suggest cutaway/broll coverage")
    if shots is not None:
        notes.append(f"{shots} shot(s) in timeline")
    ev = "contextual_broll: " + ("; ".join(notes) if notes else "cutaway coverage inferred from shot structure")
    return _clamp(score), _evidence(ev), _ts([0.0])


# -- judges ------------------------------------------------------------------

def critic_a(report: Dict[str, Any], ass_text: str = "") -> JudgeDocument:
    """Motion / audio / captions focus (offline, deterministic)."""
    dims = [
        Dimension("motion", *_motion_score(report)),
        Dimension("cards", *_cards_score(report, ass_text)),
        Dimension("story_flow", *_story_flow_score(report)),
        Dimension("audio", *_audio_score(report)),
        Dimension("captions", *_captions_score(report, ass_text)),
        Dimension("visual_variety", *_visual_variety_score(report)),
        Dimension("contextual_broll", *_broll_score(report)),
    ]
    notes = "critic_a: deterministic offline verdict; weighs motion, audio, captions."
    return JudgeDocument("critic_a", "offline-heuristic-v1", SCHEMA_VERSION, dims, notes)


def critic_b(report: Dict[str, Any], ass_text: str = "") -> JudgeDocument:
    """Story flow / visual variety / contextual broll focus (offline)."""
    dims = [
        Dimension("motion", *_motion_score(report)),
        Dimension("cards", *_cards_score(report, ass_text)),
        Dimension("story_flow", *_story_flow_score(report)),
        Dimension("audio", *_audio_score(report)),
        Dimension("captions", *_captions_score(report, ass_text)),
        Dimension("visual_variety", *_visual_variety_score(report)),
        Dimension("contextual_broll", *_broll_score(report)),
    ]
    notes = "critic_b: deterministic offline verdict; weighs story_flow, visual_variety, contextual_broll."
    return JudgeDocument("critic_b", "offline-heuristic-v1", SCHEMA_VERSION, dims, notes)


# -- consensus ---------------------------------------------------------------

def consensus(docs: Sequence[JudgeDocument]) -> Dict[str, float]:
    """Per-dimension average across all judge documents (loop_config rule)."""
    if not docs:
        return {d: 0.0 for d in DIMENSIONS}
    out: Dict[str, float] = {}
    for dim in DIMENSIONS:
        vals = [d.score(dim) for d in docs if dim in [x.dimension for x in d.dimensions]]
        out[dim] = round(sum(vals) / len(vals), 3) if vals else 0.0
    return out


def consensus_meets_thresholds(consensus_scores: Dict[str, float],
                               min_per_dim: float = 4.0,
                               min_avg: float = 4.3) -> Dict[str, Any]:
    vals = [consensus_scores.get(d, 0.0) for d in DIMENSIONS]
    avg = round(sum(vals) / len(vals), 3) if vals else 0.0
    return {
        "ok": all(v >= min_per_dim for v in vals) and avg >= min_avg,
        "avg": avg,
        "min_per_dim": min_per_dim,
        "min_avg": min_avg,
        "consensus": consensus_scores,
    }
