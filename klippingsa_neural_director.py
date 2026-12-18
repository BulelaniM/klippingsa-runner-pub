"""Self-learning Clipped SA Neural Director: source cleanliness gate, editorial actor-critic, and continuous teacher loop."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import os
import re
import statistics
from pathlib import Path
from typing import Any, Callable

import cv2
import numpy as np
from PIL import Image

APP_ROOT = Path(__file__).resolve().parent
DEFAULT_CLIPPED_SA_SEED = "kOZtjpSYaJ0"

CLIP_HUB_PUBLISHERS = frozenset({
    "sip & relax",
    "eish trends tv",
    "daily scoop",
    "sa's top ghost",
    "sa’s top ghost",
})

# Strictly bounded editorial action space (prevents unsafe extremes during exploration).
DIRECTOR_ACTION_SPECS: tuple[tuple[str, float, float, float], ...] = (
    ("cold_open_seconds", 4.5, 10.5, 7.0),
    ("zoom_cadence_per_min", 1.0, 2.6, 1.6),
    ("zoom_scale_delta", 1.05, 1.12, 1.08),
    ("pip_receipt_scale", 0.34, 0.42, 0.37),
    ("pip_receipt_max_count", 1.0, 3.0, 2.0),
    ("cutout_max_count", 1.0, 4.0, 3.0),
    ("fan_card_min_strength", 0.91, 0.97, 0.93),
    ("fan_card_scale", 1.00, 1.22, 1.06),
    ("transition_duration_s", 0.22, 0.32, 0.26),
    ("sfx_gain", 0.12, 0.22, 0.16),
    ("subtitle_font_size", 62.0, 74.0, 66.0),
    ("thumbnail_style_arm", 0.0, 2.999, 0.4),
)

THUMBNAIL_STYLE_ARMS: tuple[str, ...] = (
    "dual_reaction_quote",
    "bold_closeup_quote",
    "studio_split_quote",
)

_DEFAULT_TOP_ENTITIES: tuple[str, ...] = (
    "macg", "sol phenduka", "podcast and chill", "open chats", "ghost hlubi",
    "cyan boujee", "lasizwe", "l-tido", "slik talk", "sonwabile", "zillewizzy",
    "naledi mallela", "shebeshxt", "maphorisa", "cassper", "kabza", "mzansi",
)


def _clamp(val: float, lo: float, hi: float) -> float:
    return float(max(lo, min(hi, float(val))))


def _sigmoid(x: np.ndarray | float) -> np.ndarray | float:
    clipped = np.clip(x, -20.0, 20.0)
    return 1.0 / (1.0 + np.exp(-clipped))


def _logit_clamped(unit_val: float) -> float:
    p = _clamp(unit_val, 0.02, 0.98)
    return float(math.log(p / (1.0 - p)))


def _parse_iso_duration_seconds(raw: str) -> float:
    m = re.fullmatch(r"P(?:\d+D)?T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", str(raw or "").strip())
    if not m:
        return 0.0
    h = int(m.group(1) or 0)
    mn = int(m.group(2) or 0)
    s = int(m.group(3) or 0)
    return float(h * 3600 + mn * 60 + s)


def _default_clipped_sa_dna() -> dict[str, Any]:
    return {
        "schema": "KLIPPINGSA_CLIPPED_SA_DNA_V1",
        "source_channel_name": "Clipped SA",
        "seed_video_id": DEFAULT_CLIPPED_SA_SEED,
        "updated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "sample_count": 0,
        "median_duration_s": 390.0,
        "median_views_per_hour": 650.0,
        "median_like_ratio": 0.028,
        "target_cold_open_s": 7.0,
        "target_cuts_per_min": 6.5,
        "target_pip_scale": 0.37,
        "top_entities": list(_DEFAULT_TOP_ENTITIES),
        "title_patterns": ["EXPOSED", "REACTS", "CALLS OUT", "TRUTH ABOUT"],
        "editorial_directives": [
            "Use clean native 16:9 studio/creator footage with zero blurred vertical pillarboxes or third-party watermarks.",
            "Open immediately on the sharpest conflict, accusation, or emotional reveal within 7s.",
            "Keep screen uncluttered: mobile-legible PiP receipts only for verifiable moments and ultra-rare fan contradictions only on multi-comment consensus.",
        ],
    }


def load_clipped_sa_dna(state_dir: Path | None = None) -> dict[str, Any]:
    """Load persisted Clipped SA DNA from state_dir or workspace styles fallback."""
    candidates: list[Path] = []
    if state_dir is not None:
        candidates.append(Path(state_dir) / "clipped_sa_dna.json")
    candidates.append(APP_ROOT / "styles" / "klippingsa" / "clipped_sa_dna.json")
    for p in candidates:
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8-sig"))
                if isinstance(data, dict) and data.get("median_duration_s"):
                    return {**_default_clipped_sa_dna(), **data}
            except Exception:
                continue
    return _default_clipped_sa_dna()


def analyze_frame_cleanliness(bgr_frame: np.ndarray) -> dict[str, float]:
    """Measure native 16:9 aspect, blurred/dark pillarbox symmetry, brightness, and sharpness."""
    if bgr_frame is None or bgr_frame.size == 0 or bgr_frame.ndim != 3:
        return {
            "aspect_16_9": 0.0,
            "pillarbox_blur_score": 1.0,
            "luma_mean": 0.0,
            "luma_std": 0.0,
            "sharpness_norm": 0.0,
        }
    h, w = bgr_frame.shape[:2]
    aspect = float(w) / float(max(1, h))
    aspect_16_9 = 1.0 if aspect >= 1.65 else 0.0

    # Downsample proportionally to 320x180 equivalents for deterministic, resolution-invariant CV stats.
    target_w = 320
    target_h = max(90, int(round(target_w * h / max(1, w))))
    small = cv2.resize(bgr_frame, (target_w, target_h), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32)

    luma_mean = float(np.mean(gray) / 255.0)
    luma_std = float(np.std(gray) / 255.0)
    lap = cv2.Laplacian(gray, cv2.CV_32F)
    lap_var = float(np.var(lap))
    sharpness_norm = _clamp(math.log1p(lap_var) / 7.5, 0.0, 1.0)

    # Check side 20% strips vs center 44% strip for blurred 9:16 TikTok pillarboxes or solid black bars.
    side_w = max(8, int(target_w * 0.20))
    left_strip = gray[:, :side_w]
    right_strip = gray[:, target_w - side_w :]
    center_strip = gray[:, int(target_w * 0.28) : int(target_w * 0.72)]

    lap_left = float(np.var(cv2.Laplacian(left_strip, cv2.CV_32F)))
    lap_right = float(np.var(cv2.Laplacian(right_strip, cv2.CV_32F)))
    lap_center = max(6.0, float(np.var(cv2.Laplacian(center_strip, cv2.CV_32F))))
    side_energy = 0.5 * (lap_left + lap_right)
    edge_ratio = side_energy / lap_center

    # Also detect sharp vertical seam boundaries near x = 28% and x = 72% (9:16 inside 16:9 inset).
    seam_l = float(np.mean(np.abs(gray[:, int(target_w * 0.295)] - gray[:, int(target_w * 0.275)])))
    seam_r = float(np.mean(np.abs(gray[:, int(target_w * 0.725)] - gray[:, int(target_w * 0.705)])))
    seam_score = _clamp((0.5 * (seam_l + seam_r) - 10.0) / 30.0, 0.0, 1.0)

    dark_bars = 1.0 if (float(np.std(left_strip)) < 8.5 and float(np.std(right_strip)) < 8.5) else 0.0
    blur_bars = _clamp((0.36 - edge_ratio) / 0.30, 0.0, 1.0)
    pillarbox_blur_score = max(dark_bars, blur_bars * 0.80 + seam_score * 0.25 if blur_bars > 0.2 else blur_bars)
    if aspect < 1.65:
        pillarbox_blur_score = 1.0

    return {
        "aspect_16_9": round(aspect_16_9, 4),
        "pillarbox_blur_score": round(_clamp(pillarbox_blur_score, 0.0, 1.0), 4),
        "luma_mean": round(luma_mean, 4),
        "luma_std": round(luma_std, 4),
        "sharpness_norm": round(sharpness_norm, 4),
    }


def _compute_static_overlay_score(bgr_frames: list[np.ndarray]) -> float:
    """Detect frozen corner watermarks, TikTok HUD icons, or static side promo banners across frames."""
    if len(bgr_frames) < 2:
        return 0.0
    resized = [cv2.resize(f, (320, 180), interpolation=cv2.INTER_AREA) for f in bgr_frames if f is not None and f.size > 0]
    if len(resized) < 2:
        return 0.0
    grays = np.stack([cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(np.float32) for f in resized], axis=0)
    t_std = np.std(grays, axis=0)
    gx = cv2.Sobel(np.mean(grays, axis=0), cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(np.mean(grays, axis=0), cv2.CV_32F, 0, 1, ksize=3)
    grad = np.hypot(gx, gy)

    # Real camera footage even on a locked tripod has codec/sensor noise (t_std >= 2.8);
    # burnt-in graphics/watermarks/promo banners stay ultra-frozen (t_std < 3.0) with sharp synthetic strokes (grad > 40).
    h, w = grays.shape[1:]
    roi_mask = np.zeros((h, w), dtype=bool)
    roi_mask[: int(h * 0.16), : int(w * 0.28)] = True
    roi_mask[: int(h * 0.16), int(w * 0.72) :] = True
    roi_mask[:, : int(w * 0.18)] = True
    roi_mask[:, int(w * 0.82) :] = True

    static_edges = (grad > 40.0) & (t_std < 3.0) & roi_mask
    roi_area = max(1, int(np.count_nonzero(roi_mask)))
    density = float(np.count_nonzero(static_edges)) / float(roi_area)
    return round(_clamp(density / 0.04, 0.0, 1.0), 4)


def extract_source_cleanliness_features(
    video_path: Path | None,
    *,
    meta: dict[str, Any] | None = None,
    dna: dict[str, Any] | None = None,
    frames_override: list[np.ndarray] | None = None,
    face_detector: Callable[[Image.Image, tuple[float, float, float, float]], list[tuple[tuple[float, float, float, float], float]]] | None = None,
) -> dict[str, Any]:
    """Extract normalized 16-d source cleanliness + viral-fit vector and deterministic rejection flags."""
    frames: list[np.ndarray] = []
    if frames_override:
        frames = [f for f in frames_override if f is not None and getattr(f, "size", 0) > 0]
    elif video_path is not None and Path(video_path).is_file():
        cap = cv2.VideoCapture(str(video_path))
        if cap.isOpened():
            try:
                fc = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                if fc >= 6:
                    idxs = [max(0, min(fc - 1, int(fc * frac))) for frac in (0.10, 0.26, 0.42, 0.58, 0.74, 0.90)]
                    for idx in idxs:
                        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
                        ok, fr = cap.read()
                        if ok and fr is not None:
                            frames.append(fr)
                else:
                    for _ in range(6):
                        ok, fr = cap.read()
                        if not ok or fr is None:
                            break
                        frames.append(fr)
            finally:
                cap.release()

    if face_detector is None:
        try:
            from klippingsa_thumbnail import _detect_all as face_detector
        except Exception:
            face_detector = None

    frame_stats = [analyze_frame_cleanliness(fr) for fr in frames] if frames else [analyze_frame_cleanliness(np.empty((0, 0, 3), dtype=np.uint8))]
    aspect_16_9 = statistics.median(s["aspect_16_9"] for s in frame_stats)
    pillarbox_blur_score = statistics.median(s["pillarbox_blur_score"] for s in frame_stats)
    luma_mean = statistics.median(s["luma_mean"] for s in frame_stats)
    luma_std = statistics.median(s["luma_std"] for s in frame_stats)
    sharpness_norm = statistics.median(s["sharpness_norm"] for s in frame_stats)
    static_watermark_score = _compute_static_overlay_score(frames)

    face_hits = 0
    multi_hits = 0
    face_areas: list[float] = []
    if face_detector is not None and frames:
        for fr in frames[:4]:
            rgb = cv2.cvtColor(fr, cv2.COLOR_BGR2RGB)
            dets = face_detector(Image.fromarray(rgb), (0.0, 0.0, 1.0, 1.0)) or []
            if dets:
                face_hits += 1
                if len(dets) >= 2:
                    multi_hits += 1
                max_area = max(float(box[2]) * float(box[3]) for box, _ in dets)
                face_areas.append(max_area)
    n_face_checked = max(1, min(len(frames), 4))
    face_presence_ratio = float(face_hits) / float(n_face_checked) if frames else 0.0
    multi_face_ratio = float(multi_hits) / float(n_face_checked) if frames else 0.0
    face_area_norm = _clamp((statistics.median(face_areas) if face_areas else 0.0) / 0.08, 0.0, 1.0)

    m = meta or {}
    d = dna or _default_clipped_sa_dna()
    pub_low = str(m.get("publisher") or m.get("channel") or "").strip().lower()
    is_clip_hub = 1.0 if pub_low in CLIP_HUB_PUBLISHERS else 0.0
    creator_tier_prior = 0.15 if is_clip_hub else 1.0

    title_low = str(m.get("title") or "").lower()
    entities = [str(e).lower() for e in (d.get("top_entities") or _DEFAULT_TOP_ENTITIES)]
    hits = sum(1 for ent in entities if ent and ent in title_low)
    topic_match = _clamp(hits / 2.0, 0.0, 1.0)
    drama_prior = _clamp(float(m.get("drama_score", 70.0) or 70.0) / 100.0, 0.0, 1.0)

    dur_s = float(m.get("duration_s") or m.get("duration") or 360.0)
    med_dur = float(d.get("median_duration_s") or 390.0)
    duration_fit = _clamp(1.0 - abs(dur_s - med_dur) / max(360.0, med_dur * 2.0), 0.1, 1.0)
    resolution_hd = 1.0 if int(m.get("height") or (frames[0].shape[0] if frames else 720)) >= 720 else 0.0
    luma_balance = _clamp(1.0 - abs(luma_mean - 0.44) / 0.40, 0.0, 1.0)

    hard_reject_reason: str | None = None
    if pillarbox_blur_score >= 0.62 or aspect_16_9 < 0.5:
        hard_reject_reason = "PILLARBOXED_VERTICAL_SOURCE"
    elif (static_watermark_score >= 0.45 and creator_tier_prior < 0.5) or static_watermark_score >= 0.85:
        hard_reject_reason = "HEAVY_WATERMARK_OR_HUD"

    metrics = {
        "aspect_16_9": round(aspect_16_9, 4),
        "pillarbox_blur_score": round(pillarbox_blur_score, 4),
        "static_watermark_score": round(static_watermark_score, 4),
        "luma_mean": round(luma_mean, 4),
        "luma_std": round(luma_std, 4),
        "luma_balance": round(luma_balance, 4),
        "sharpness_norm": round(sharpness_norm, 4),
        "face_presence_ratio": round(face_presence_ratio, 4),
        "face_area_norm": round(face_area_norm, 4),
        "multi_face_ratio": round(multi_face_ratio, 4),
        "creator_tier_prior": round(creator_tier_prior, 4),
        "is_clip_hub": round(is_clip_hub, 4),
        "topic_match": round(topic_match, 4),
        "drama_prior": round(drama_prior, 4),
        "duration_fit": round(duration_fit, 4),
        "resolution_hd": round(resolution_hd, 4),
    }

    features = [
        aspect_16_9 * 2.0 - 1.0,
        1.0 - 2.0 * pillarbox_blur_score,
        1.0 - 2.0 * static_watermark_score,
        luma_balance * 2.0 - 1.0,
        _clamp((luma_std - 0.08) / 0.20, 0.0, 1.0) * 2.0 - 1.0,
        sharpness_norm * 2.0 - 1.0,
        face_presence_ratio * 2.0 - 1.0,
        face_area_norm * 2.0 - 1.0,
        multi_face_ratio * 2.0 - 1.0,
        creator_tier_prior * 2.0 - 1.0,
        -1.0 if is_clip_hub > 0.5 else 1.0,
        topic_match * 2.0 - 1.0,
        drama_prior * 2.0 - 1.0,
        duration_fit * 2.0 - 1.0,
        resolution_hd * 2.0 - 1.0,
        1.0 if hard_reject_reason is None else -1.0,
    ]
    return {"features": [round(float(x), 5) for x in features], "metrics": metrics, "hard_reject_reason": hard_reject_reason}


class SourceQualityMLP:
    """Pure-NumPy 16 -> 32 -> 1 source cleanliness & viral-fit scorer with online backpropagation."""

    in_dim = 16
    hid_dim = 32

    def __init__(self, weights: dict[str, Any] | None = None):
        rng = np.random.default_rng(20261201)
        self.w1 = rng.normal(0.0, 0.18, size=(self.in_dim, self.hid_dim))
        self.b1 = np.zeros(self.hid_dim, dtype=np.float64)
        self.w2 = rng.normal(0.0, 0.18, size=(self.hid_dim, 1))
        self.b2 = np.zeros(1, dtype=np.float64)
        self.updates = 0
        if isinstance(weights, dict):
            self.load_dict(weights)
        else:
            self.pretrain_defaults()

    def forward(self, features: list[float]) -> tuple[float, np.ndarray, np.ndarray]:
        x = np.asarray(features[: self.in_dim], dtype=np.float64).reshape(1, self.in_dim)
        h = np.tanh(x @ self.w1 + self.b1)
        out = float(_sigmoid((h @ self.w2 + self.b2)[0, 0]))
        return out, x, h

    def predict(self, features: list[float]) -> float:
        score, _, _ = self.forward(features)
        return round(score, 4)

    def update(self, features: list[float], target_score: float, lr: float = 0.04) -> float:
        target = _clamp(target_score, 0.02, 0.98)
        pred, x, h = self.forward(features)
        loss = (pred - target) ** 2
        # Binary cross-entropy gradient wrt logit simplifies cleanly to (pred - target).
        dz2 = np.array([[pred - target]], dtype=np.float64)
        dw2 = h.T @ dz2 + 1e-4 * self.w2
        db2 = dz2.reshape(1)
        dh = dz2 @ self.w2.T
        dz1 = dh * (1.0 - h * h)
        dw1 = x.T @ dz1 + 1e-4 * self.w1
        db1 = dz1.reshape(self.hid_dim)
        self.w2 -= lr * dw2
        self.b2 -= lr * db2
        self.w1 -= lr * dw1
        self.b1 -= lr * db1
        self.updates += 1
        return round(float(loss), 6)

    def pretrain_defaults(self, epochs: int = 120) -> None:
        """Bootstrap clean native 16:9 studio vs pillarboxed/watermarked failure prototypes."""
        samples = [
            # Clean native 16:9 multi-face studio podcast / streamer
            ([1.0, 0.9, 0.9, 0.8, 0.7, 0.8, 0.9, 0.7, 0.8, 1.0, 1.0, 0.8, 0.8, 0.8, 1.0, 1.0], 0.95),
            # Clean solo 16:9 creator commentary (e.g. Ghost Hlubi / Lasizwe / Slik Talk)
            ([1.0, 0.85, 0.85, 0.7, 0.6, 0.75, 0.9, 0.9, -0.8, 1.0, 1.0, 0.6, 0.7, 0.7, 1.0, 1.0], 0.90),
            # Clean native studio moderate topic score
            ([1.0, 0.75, 0.8, 0.6, 0.5, 0.6, 0.7, 0.5, 0.4, 1.0, 1.0, 0.0, 0.4, 0.6, 1.0, 1.0], 0.82),
            # Blurred 9:16 TikTok compilation with watermarks (like Sip & Relax failure)
            ([1.0, -0.9, -0.7, 0.5, 0.4, 0.4, 0.7, 0.4, -0.8, -0.7, -1.0, 0.9, 0.95, 0.7, 1.0, -1.0], 0.08),
            # Native aspect but heavy promo banner + corner watermark
            ([1.0, 0.2, -0.9, 0.5, 0.4, 0.5, 0.5, 0.4, -0.5, -0.7, -1.0, 0.5, 0.7, 0.5, 1.0, -1.0], 0.14),
            # Portrait / dark low-res clip with no faces
            ([-1.0, -1.0, -0.4, -0.6, -0.6, -0.5, -1.0, -1.0, -1.0, 0.2, 1.0, -0.4, 0.2, 0.3, -1.0, -1.0], 0.06),
        ]
        for _ in range(max(1, epochs)):
            for feat, label in samples:
                self.update(feat, label, lr=0.06)
        self.updates = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "w1": np.round(self.w1, 6).tolist(),
            "b1": np.round(self.b1, 6).tolist(),
            "w2": np.round(self.w2, 6).tolist(),
            "b2": np.round(self.b2, 6).tolist(),
            "updates": int(self.updates),
        }

    def load_dict(self, data: dict[str, Any]) -> None:
        self.w1 = np.asarray(data["w1"], dtype=np.float64).reshape(self.in_dim, self.hid_dim)
        self.b1 = np.asarray(data["b1"], dtype=np.float64).reshape(self.hid_dim)
        self.w2 = np.asarray(data["w2"], dtype=np.float64).reshape(self.hid_dim, 1)
        self.b2 = np.asarray(data["b2"], dtype=np.float64).reshape(1)
        self.updates = int(data.get("updates", 0))


class EditorialDirectorMLP:
    """Two-hidden-layer (16 -> 32 -> 16 -> 12) Actor-Critic / Contextual Bandit with Champion Rollback."""

    in_dim = 16
    h1_dim = 32
    h2_dim = 16
    out_dim = len(DIRECTOR_ACTION_SPECS)

    def __init__(self, weights: dict[str, Any] | None = None, *, dna: dict[str, Any] | None = None):
        rng = np.random.default_rng(20261202)
        self.w1 = rng.normal(0.0, 0.16, size=(self.in_dim, self.h1_dim))
        self.b1 = np.zeros(self.h1_dim, dtype=np.float64)
        self.w2 = rng.normal(0.0, 0.16, size=(self.h1_dim, self.h2_dim))
        self.b2 = np.zeros(self.h2_dim, dtype=np.float64)
        self.w3 = rng.normal(0.0, 0.14, size=(self.h2_dim, self.out_dim))
        self.b3 = np.array(
            [_logit_clamped((dflt - lo) / max(1e-6, hi - lo)) for _, lo, hi, dflt in DIRECTOR_ACTION_SPECS],
            dtype=np.float64,
        )
        self.episodes = 0
        self.ema_baseline = 0.78
        self.champion_rolling_reward = 0.0
        self.episodes_since_champion = 0
        self.episode_history: list[dict[str, Any]] = []
        self.champion_snapshot: dict[str, Any] | None = None
        if isinstance(weights, dict):
            self.load_dict(weights)
        else:
            self.pretrain_on_clipped_sa_dna(dna)

    def _forward_raw(self, state: list[float]) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        x = np.asarray(state[: self.in_dim], dtype=np.float64).reshape(1, self.in_dim)
        h1 = np.tanh(x @ self.w1 + self.b1)
        h2 = np.tanh(h1 @ self.w2 + self.b2)
        u = np.asarray(_sigmoid(h2 @ self.w3 + self.b3), dtype=np.float64).reshape(self.out_dim)
        return x, h1, h2, u

    @staticmethod
    def _decode_actions(unit_acts: list[float]) -> dict[str, Any]:
        params: dict[str, Any] = {}
        for idx, (name, lo, hi, _) in enumerate(DIRECTOR_ACTION_SPECS):
            u = _clamp(unit_acts[idx], 0.0, 1.0)
            val = lo + u * (hi - lo)
            if name in ("pip_receipt_max_count", "cutout_max_count", "subtitle_font_size"):
                params[name] = int(round(val))
            elif name == "thumbnail_style_arm":
                arm_idx = min(len(THUMBNAIL_STYLE_ARMS) - 1, max(0, int(val)))
                params[name] = THUMBNAIL_STYLE_ARMS[arm_idx]
            else:
                params[name] = round(val, 4)
        return params

    def select_actions(
        self,
        state: list[float],
        *,
        explore: bool = False,
        seed: int | None = None,
    ) -> tuple[dict[str, Any], list[float]]:
        _, _, _, u = self._forward_raw(state)
        u_arr = u.copy()
        if explore:
            sigma = max(0.015, 0.055 / (1.0 + 0.05 * float(self.episodes)))
            rng = np.random.default_rng(seed if seed is not None else (self.episodes + 901))
            u_arr = np.clip(u_arr + rng.normal(0.0, sigma, size=self.out_dim), 0.02, 0.98)
        u_list = [round(float(x), 5) for x in u_arr]
        return self._decode_actions(u_list), u_list

    def _step_toward(self, state: list[float], target_u: list[float], *, step_lr: float) -> float:
        x, h1, h2, pred_u = self._forward_raw(state)
        tgt = np.asarray(target_u[: self.out_dim], dtype=np.float64)
        loss = float(np.mean((pred_u - tgt) ** 2))
        dz3 = (pred_u - tgt).reshape(1, self.out_dim)
        dw3 = h2.T @ dz3 + 1e-4 * self.w3
        db3 = dz3.reshape(self.out_dim)
        dh2 = dz3 @ self.w3.T
        dz2 = dh2 * (1.0 - h2 * h2)
        dw2 = h1.T @ dz2 + 1e-4 * self.w2
        db2 = dz2.reshape(self.h2_dim)
        dh1 = dz2 @ self.w2.T
        dz1 = dh1 * (1.0 - h1 * h1)
        dw1 = x.T @ dz1 + 1e-4 * self.w1
        db1 = dz1.reshape(self.h1_dim)
        self.w3 -= step_lr * dw3
        self.b3 -= step_lr * db3
        self.w2 -= step_lr * dw2
        self.b2 -= step_lr * db2
        self.w1 -= step_lr * dw1
        self.b1 -= step_lr * db1
        return round(loss, 6)

    def _prior_unit_vector(self, dna: dict[str, Any] | None = None) -> list[float]:
        d = dna or _default_clipped_sa_dna()
        targets = {
            "cold_open_seconds": float(d.get("target_cold_open_s") or 7.0),
            "pip_receipt_scale": float(d.get("target_pip_scale") or 0.37),
        }
        out: list[float] = []
        for name, lo, hi, dflt in DIRECTOR_ACTION_SPECS:
            val = _clamp(targets.get(name, dflt), lo, hi)
            out.append(round((val - lo) / max(1e-6, hi - lo), 5))
        return out

    def pretrain_on_clipped_sa_dna(self, dna: dict[str, Any] | None = None, epochs: int = 80) -> None:
        ideal_u = self._prior_unit_vector(dna)
        states = (
            [0.4, 0.2, 0.1, 0.5, 0.4, 0.3, 0.6, 0.2, 0.0, 0.4, 0.5, 0.3, 0.4, 0.2, -0.5, 1.0],
            [-0.2, 0.6, 0.3, 0.2, 0.0, 0.1, 0.3, -0.2, 0.4, 0.1, 0.2, 0.1, 0.2, -0.1, -0.5, 0.5],
        )
        for _ in range(max(1, epochs)):
            for st in states:
                self._step_toward(st, ideal_u, step_lr=0.05)
        self.episodes = 0
        self.snapshot_champion()

    def _core_weights_dict(self) -> dict[str, Any]:
        return {
            "w1": np.round(self.w1, 6).tolist(),
            "b1": np.round(self.b1, 6).tolist(),
            "w2": np.round(self.w2, 6).tolist(),
            "b2": np.round(self.b2, 6).tolist(),
            "w3": np.round(self.w3, 6).tolist(),
            "b3": np.round(self.b3, 6).tolist(),
        }

    def snapshot_champion(self, rolling_reward: float | None = None) -> None:
        self.champion_snapshot = self._core_weights_dict()
        if rolling_reward is not None:
            self.champion_rolling_reward = round(float(rolling_reward), 4)
        self.episodes_since_champion = 0

    def restore_champion(self) -> bool:
        if not isinstance(self.champion_snapshot, dict):
            return False
        self._load_core_weights(self.champion_snapshot)
        self.episodes_since_champion = 0
        return True

    def update_from_reward(
        self,
        state: list[float],
        unit_activations: list[float],
        reward_0_1: float,
        *,
        video_id: str = "",
        source: str = "pro_av",
        lr: float = 0.05,
        dna: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        reward = _clamp(reward_0_1, 0.0, 1.0)
        advantage = reward - float(self.ema_baseline)
        prior_u = self._prior_unit_vector(dna)
        u_chosen = [float(x) for x in (unit_activations[: self.out_dim] if len(unit_activations) >= self.out_dim else prior_u)]

        if advantage >= -0.02:
            eff_lr = lr * _clamp(0.45 + max(0.0, advantage) * 2.5, 0.15, 1.25)
            loss = self._step_toward(state, u_chosen, step_lr=eff_lr)
        else:
            # Move gently away from poorly rewarded actions back toward safe Clipped SA baseline prior.
            nudge_u = [
                _clamp(p + 0.35 * (p - u), 0.04, 0.96)
                for p, u in zip(prior_u, u_chosen)
            ]
            eff_lr = lr * _clamp(abs(advantage) * 1.8, 0.20, 1.00)
            loss = self._step_toward(state, nudge_u, step_lr=eff_lr)

        self.episodes += 1
        self.episodes_since_champion += 1
        self.ema_baseline = round(0.85 * float(self.ema_baseline) + 0.15 * reward, 4)
        rec = {
            "episode": self.episodes,
            "video_id": str(video_id or ""),
            "source": str(source),
            "reward": round(reward, 4),
            "advantage": round(advantage, 4),
            "loss": loss,
            "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
        }
        self.episode_history.append(rec)
        self.episode_history = self.episode_history[-50:]

        recent_rewards = [float(r["reward"]) for r in self.episode_history[-5:]]
        rolling_5 = statistics.mean(recent_rewards)
        rolled_back = False
        if len(recent_rewards) >= 3 and rolling_5 >= self.champion_rolling_reward:
            self.snapshot_champion(rolling_5)
        elif self.episodes_since_champion >= 5 and len(recent_rewards) >= 5 and (rolling_5 + 0.06) < self.champion_rolling_reward:
            rolled_back = self.restore_champion()

        return {
            **rec,
            "rolling_5_reward": round(rolling_5, 4),
            "champion_rolling_reward": round(self.champion_rolling_reward, 4),
            "rolled_back": rolled_back,
        }

    def _load_core_weights(self, core: dict[str, Any]) -> None:
        self.w1 = np.asarray(core["w1"], dtype=np.float64).reshape(self.in_dim, self.h1_dim)
        self.b1 = np.asarray(core["b1"], dtype=np.float64).reshape(self.h1_dim)
        self.w2 = np.asarray(core["w2"], dtype=np.float64).reshape(self.h1_dim, self.h2_dim)
        self.b2 = np.asarray(core["b2"], dtype=np.float64).reshape(self.h2_dim)
        self.w3 = np.asarray(core["w3"], dtype=np.float64).reshape(self.h2_dim, self.out_dim)
        self.b3 = np.asarray(core["b3"], dtype=np.float64).reshape(self.out_dim)

    def to_dict(self) -> dict[str, Any]:
        return {
            **self._core_weights_dict(),
            "episodes": int(self.episodes),
            "ema_baseline": float(self.ema_baseline),
            "champion_rolling_reward": float(self.champion_rolling_reward),
            "episodes_since_champion": int(self.episodes_since_champion),
            "champion_snapshot": self.champion_snapshot,
            "episode_history": self.episode_history,
        }

    def load_dict(self, data: dict[str, Any]) -> None:
        self._load_core_weights(data)
        self.episodes = int(data.get("episodes", 0))
        self.ema_baseline = float(data.get("ema_baseline", 0.78))
        self.champion_rolling_reward = float(data.get("champion_rolling_reward", 0.0))
        self.episodes_since_champion = int(data.get("episodes_since_champion", 0))
        self.champion_snapshot = data.get("champion_snapshot") if isinstance(data.get("champion_snapshot"), dict) else None
        self.episode_history = list(data.get("episode_history") or [])


def build_episode_state(
    source_metrics: dict[str, Any] | None = None,
    passage_stats: dict[str, Any] | None = None,
    editorial_stats: dict[str, Any] | None = None,
    dna: dict[str, Any] | None = None,
    *,
    is_short: bool = False,
) -> list[float]:
    """Build normalized 16-d state vector describing candidate studio framing, dialogue, receipts, & Clipped SA DNA."""
    sm = source_metrics or {}
    ps = passage_stats or {}
    es = editorial_stats or {}
    dn = dna or _default_clipped_sa_dna()
    dur_s = float(ps.get("duration_s") or 360.0)
    wpm = float(ps.get("words_per_min") or 135.0)
    med_dur = float(dn.get("median_duration_s") or 390.0)
    return [
        round(_clamp((float(sm.get("aspect_16_9", 1.0)) * 2.0) - 1.0, -1.0, 1.0), 4),
        round(_clamp(1.0 - 2.0 * float(sm.get("pillarbox_blur_score", 0.0)), -1.0, 1.0), 4),
        round(_clamp(float(sm.get("face_presence_ratio", 0.7)) * 2.0 - 1.0, -1.0, 1.0), 4),
        round(_clamp(float(sm.get("multi_face_ratio", 0.3)) * 2.0 - 1.0, -1.0, 1.0), 4),
        round(_clamp(float(sm.get("creator_tier_prior", 1.0)) * 2.0 - 1.0, -1.0, 1.0), 4),
        round(_clamp(float(sm.get("drama_prior", 0.7)) * 2.0 - 1.0, -1.0, 1.0), 4),
        round(_clamp((dur_s - 240.0) / 300.0, -1.5, 1.5), 4),
        round(_clamp((wpm - 140.0) / 60.0, -1.5, 1.5), 4),
        round(_clamp(float(ps.get("conflict_density", 0.5)) * 2.0 - 1.0, -1.0, 1.0), 4),
        round(_clamp(float(es.get("receipt_candidates", 2)) / 3.0 - 0.5, -1.0, 1.0), 4),
        round(_clamp(float(es.get("cutout_candidates", 2)) / 4.0 - 0.5, -1.0, 1.0), 4),
        round(_clamp(float(es.get("fan_comments_count", 0)) / 30.0 - 0.5, -1.0, 1.0), 4),
        round(_clamp(float(es.get("top_fan_strength", 0.0)) * 2.0 - 1.0, -1.0, 1.0), 4),
        round(_clamp((med_dur - 360.0) / 240.0, -1.0, 1.0), 4),
        round(1.0 if is_short else -1.0, 4),
        1.0,
    ]


class KlippingSANeuralDirector:
    """Orchestrates SourceQualityMLP, EditorialDirectorMLP, learned rules, and real-world reward loops."""

    def __init__(self, state_dir: Path, *, dna: dict[str, Any] | None = None):
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.dna = dna or load_clipped_sa_dna(self.state_dir)
        self.weights_path = self.state_dir / "klippingsa_neural_director_weights.json"
        self.ledger_path = self.state_dir / "neural_episode_ledger.json"
        self.rewarded_video_ids: set[str] = set()
        self._load_or_init()

    def _load_or_init(self) -> None:
        candidates = [
            self.weights_path,
            APP_ROOT / "styles" / "klippingsa" / "neural_director_weights.json",
        ]
        for p in candidates:
            if p.is_file():
                try:
                    raw = json.loads(p.read_text(encoding="utf-8-sig"))
                    self.source_mlp = SourceQualityMLP(raw.get("source_mlp"))
                    self.editorial_mlp = EditorialDirectorMLP(raw.get("editorial_mlp"), dna=self.dna)
                    self.rewarded_video_ids = set(str(v) for v in (raw.get("rewarded_video_ids") or []) if v)
                    return
                except Exception:
                    continue
        self.source_mlp = SourceQualityMLP()
        self.editorial_mlp = EditorialDirectorMLP(dna=self.dna)
        self.save()

    def save(self) -> None:
        payload = {
            "schema": "KLIPPINGSA_NEURAL_DIRECTOR_V1",
            "updated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "source_mlp": self.source_mlp.to_dict(),
            "editorial_mlp": self.editorial_mlp.to_dict(),
            "rewarded_video_ids": sorted(self.rewarded_video_ids)[-120:],
        }
        self.weights_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    def score_candidate_source(
        self,
        video_path: Path | None,
        *,
        meta: dict[str, Any] | None = None,
        frames_override: list[np.ndarray] | None = None,
        face_detector=None,
    ) -> dict[str, Any]:
        ext = extract_source_cleanliness_features(
            video_path,
            meta=meta,
            dna=self.dna,
            frames_override=frames_override,
            face_detector=face_detector,
        )
        score = self.source_mlp.predict(ext["features"])
        if ext["hard_reject_reason"]:
            score = min(score, 0.25)
        else:
            m_src = ext.get("metrics") or {}
            if (
                float(m_src.get("aspect_16_9") or 0.0) >= 0.9
                and float(m_src.get("resolution_hd") or 0.0) >= 1.0
                and float(m_src.get("pillarbox_blur_score") or 0.0) < 0.35
                and float(m_src.get("static_watermark_score") or 0.0) < 0.45
                and float(m_src.get("creator_tier_prior") or 0.0) >= 0.5
            ):
                score = max(score, 0.62)
        return {
            "source_score": round(float(score), 4),
            "hard_reject_reason": ext["hard_reject_reason"],
            "metrics": ext["metrics"],
            "features": ext["features"],
        }

    def decide_episode_params(
        self,
        source_metrics: dict[str, Any] | None = None,
        passage_stats: dict[str, Any] | None = None,
        editorial_stats: dict[str, Any] | None = None,
        *,
        is_short: bool = False,
        explore: bool = True,
    ) -> tuple[dict[str, Any], list[float], list[float]]:
        state = build_episode_state(
            source_metrics,
            passage_stats,
            editorial_stats,
            self.dna,
            is_short=is_short,
        )
        params, u = self.editorial_mlp.select_actions(state, explore=explore)
        return params, u, state

    def record_render_feedback(
        self,
        *,
        source_vid: str,
        published_video_id: str | None = None,
        source_features: list[float] | None = None,
        episode_state: list[float] | None = None,
        unit_activations: list[float] | None = None,
        av_score: float | None = None,
        production_ready: bool = False,
        hard_gate_failures: list[str] | None = None,
    ) -> dict[str, Any]:
        """Update SourceQualityMLP & EditorialDirectorMLP from Pro AV critique and record ledger for 48h YT sync."""
        fail_penalty = 0.25 * min(2, len(hard_gate_failures or []))
        if av_score is not None:
            raw_reward = _clamp(float(av_score) / 100.0 - fail_penalty, 0.0, 1.0)
        else:
            raw_reward = 0.82 if production_ready else 0.35

        src_loss = None
        visual_defect_tokens = ("PILLARBOX", "WATERMARK", "HUD", "RESOLUTION", "BLUR", "CROP", "ASPECT", "LOW_RES")
        has_visual_defect = any(
            any(tok in str(code).upper() for tok in visual_defect_tokens)
            for code in (hard_gate_failures or [])
        )
        if isinstance(source_features, list) and len(source_features) == SourceQualityMLP.in_dim and (production_ready or has_visual_defect):
            src_loss = self.source_mlp.update(source_features, raw_reward)

        ed_rec: dict[str, Any] = {}
        if isinstance(episode_state, list) and len(episode_state) == EditorialDirectorMLP.in_dim and unit_activations:
            ed_rec = self.editorial_mlp.update_from_reward(
                episode_state,
                unit_activations,
                raw_reward,
                video_id=published_video_id or source_vid,
                source="pro_av",
                dna=self.dna,
            )

        if episode_state and unit_activations:
            ledger = _load_json_dict(self.ledger_path, default={"episodes": []})
            rows = [r for r in (ledger.get("episodes") or []) if isinstance(r, dict)]
            rows.append({
                "source_vid": str(source_vid),
                "published_video_id": str(published_video_id or ""),
                "published_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                "source_features": source_features or [],
                "episode_state": episode_state,
                "unit_activations": unit_activations,
                "pro_av_score": av_score,
            })
            ledger["episodes"] = rows[-80:]
            self.ledger_path.write_text(json.dumps(ledger, indent=2) + "\n", encoding="utf-8")

        self.save()
        return {"reward": round(raw_reward, 4), "source_loss": src_loss, **ed_rec}


def _load_json_dict(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    if path.is_file():
        try:
            obj = json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    return dict(default)


def get_learned_editorial_rules(state_dir: Path | None = None, *, limit: int = 8) -> list[str]:
    """Return persisted critique-derived editorial rules ordered by recency."""
    candidates: list[Path] = []
    if state_dir is not None:
        candidates.append(Path(state_dir) / "klippingsa_learned_rules.json")
    candidates.append(APP_ROOT / "styles" / "klippingsa" / "klippingsa_learned_rules.json")
    for p in candidates:
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8-sig"))
                rules = [str(r.get("rule") if isinstance(r, dict) else r).strip() for r in (data.get("rules") or [])]
                clean = [r for r in rules if r]
                if clean:
                    return clean[:limit]
            except Exception:
                continue
    return []


def record_critique_lessons(
    state_dir: Path,
    *,
    observations: list[dict[str, Any]] | None = None,
    hard_gate_failures: list[str] | None = None,
    max_rules: int = 10,
) -> list[str]:
    """Distill recurring Pro AV critique failures into concise, deduplicated prompt rules."""
    path = Path(state_dir) / "klippingsa_learned_rules.json"
    data = _load_json_dict(path, default={"schema": "KLIPPINGSA_LEARNED_RULES_V1", "rules": []})
    existing = [str(r.get("rule") if isinstance(r, dict) else r).strip() for r in (data.get("rules") or [])]
    seen_norm = {re.sub(r"\W+", "", r.lower())[:72]: r for r in existing if r}

    new_candidates: list[str] = []
    for fail in (hard_gate_failures or []):
        f_txt = str(fail or "").strip()
        if f_txt:
            new_candidates.append(f"Avoid hard failure: {f_txt[:140]}")
    for obs in (observations or []):
        if not isinstance(obs, dict):
            continue
        sev = str(obs.get("severity") or "").strip().lower()
        if sev not in ("critical", "high", "major", "medium"):
            continue
        act = str(obs.get("corrective_action") or obs.get("text") or "").strip()
        if act:
            new_candidates.append(re.sub(r"\s+", " ", act)[:160])

    for cand in new_candidates:
        key = re.sub(r"\W+", "", cand.lower())[:72]
        if key and key not in seen_norm:
            seen_norm[key] = cand

    kept = list(seen_norm.values())[-max_rules:]
    data["updated_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    data["rules"] = [{"rule": r} for r in kept]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return kept


def _extract_entities_from_titles(titles: list[str]) -> list[str]:
    counts: dict[str, int] = {}
    low_joined = "\n".join(t.lower() for t in titles)
    for ent in _DEFAULT_TOP_ENTITIES:
        hits = low_joined.count(ent)
        if hits > 0:
            counts[ent] = hits
    for t in titles:
        for cap_phrase in re.findall(r"\b[A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,}){0,2}\b", t):
            key = cap_phrase.lower().strip()
            if key in {"the", "this", "why", "how", "what", "when", "after", "reacts", "exposes", "podcast"}:
                continue
            counts[key] = counts.get(key, 0) + 1
    ranked = [k for k, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
    for ent in _DEFAULT_TOP_ENTITIES:
        if ent not in ranked:
            ranked.append(ent)
    return ranked[:24]


def study_clipped_sa_channel(
    yt,
    state_dir: Path,
    *,
    seed_video_id: str = DEFAULT_CLIPPED_SA_SEED,
    api_key: str = "",
    max_videos: int = 12,
    refresh_hours: float = 24.0,
    force: bool = False,
) -> dict[str, Any]:
    """Continuously study Clipped SA's recent long-form uploads & velocity to refresh DNA priors."""
    state_dir = Path(state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    dna_path = state_dir / "clipped_sa_dna.json"
    current = load_clipped_sa_dna(state_dir)

    if not force and dna_path.is_file() and current.get("sample_count", 0) > 0:
        try:
            updated_at = dt.datetime.fromisoformat(str(current["updated_at"]).replace("Z", "+00:00"))
            age_h = (dt.datetime.now(dt.timezone.utc) - updated_at).total_seconds() / 3600.0
            if age_h < refresh_hours:
                return current
        except Exception:
            pass

    if yt is None:
        return current

    try:
        seed_resp = yt.videos().list(part="snippet,statistics,contentDetails", id=seed_video_id).execute()
        seed_items = seed_resp.get("items") or []
        if not seed_items:
            return current
        channel_id = str((seed_items[0].get("snippet") or {}).get("channelId") or "").strip()
        channel_title = str((seed_items[0].get("snippet") or {}).get("channelTitle") or "Clipped SA").strip()
        if not channel_id:
            return current

        ch_resp = yt.channels().list(part="contentDetails", id=channel_id).execute()
        ch_items = ch_resp.get("items") or []
        uploads_pl = (
            ((ch_items[0].get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
            if ch_items
            else ""
        )
        if not uploads_pl:
            return current

        pl_resp = yt.playlistItems().list(part="contentDetails", playlistId=uploads_pl, maxResults=min(25, max(max_videos * 2, 12))).execute()
        vids = [
            str((it.get("contentDetails") or {}).get("videoId") or "").strip()
            for it in (pl_resp.get("items") or [])
        ]
        vids = [v for v in vids if v]
        if not vids:
            return current

        v_resp = yt.videos().list(part="snippet,statistics,contentDetails", id=",".join(vids[:25])).execute()
        now_utc = dt.datetime.now(dt.timezone.utc)
        durations: list[float] = []
        velocities: list[float] = []
        like_ratios: list[float] = []
        titles: list[str] = []
        sample_rows: list[dict[str, Any]] = []

        for item in (v_resp.get("items") or []):
            dur_s = _parse_iso_duration_seconds((item.get("contentDetails") or {}).get("duration") or "")
            if dur_s < 130.0:
                continue  # Focus on Clipped SA's 16:9 long-form episodes.
            snip = item.get("snippet") or {}
            stats = item.get("statistics") or {}
            views = float(stats.get("viewCount") or 0.0)
            likes = float(stats.get("likeCount") or 0.0)
            pub_raw = str(snip.get("publishedAt") or "")
            age_h = 24.0
            try:
                pub_dt = dt.datetime.fromisoformat(pub_raw.replace("Z", "+00:00"))
                age_h = max(1.0, (now_utc - pub_dt).total_seconds() / 3600.0)
            except Exception:
                pass
            vel = views / age_h
            durations.append(dur_s)
            velocities.append(vel)
            if views > 0:
                like_ratios.append(likes / views)
            title = str(snip.get("title") or "").strip()
            if title:
                titles.append(title)
            sample_rows.append({
                "id": str(item.get("id") or ""),
                "title": title[:90],
                "duration_s": round(dur_s, 1),
                "views": int(views),
                "views_per_hour": round(vel, 2),
            })
            if len(sample_rows) >= max_videos:
                break

        if not sample_rows:
            return current

        updated = {
            **current,
            "schema": "KLIPPINGSA_CLIPPED_SA_DNA_V1",
            "source_channel_id": channel_id,
            "source_channel_name": channel_title,
            "seed_video_id": seed_video_id,
            "updated_at": now_utc.isoformat(),
            "sample_count": len(sample_rows),
            "median_duration_s": round(statistics.median(durations), 1),
            "median_views_per_hour": round(statistics.median(velocities), 2),
            "median_like_ratio": round(statistics.median(like_ratios), 4) if like_ratios else current["median_like_ratio"],
            "top_entities": _extract_entities_from_titles(titles),
            "recent_benchmarks": sample_rows[:6],
        }
        dna_path.write_text(json.dumps(updated, indent=2) + "\n", encoding="utf-8")
        return updated
    except Exception:
        return current


def sync_youtube_performance_rewards(
    yt,
    channel_id: str,
    state_dir: Path,
    *,
    dna: dict[str, Any] | None = None,
    min_age_hours: float = 48.0,
) -> dict[str, Any]:
    """Read KlippingSA's >=48h YouTube performance metrics (and optional retention) to train the Neural Director."""
    state_dir = Path(state_dir)
    ledger_path = state_dir / "neural_episode_ledger.json"
    if yt is None or not channel_id or not ledger_path.is_file():
        return {"updated": 0, "checked": 0}

    director = KlippingSANeuralDirector(state_dir, dna=dna)
    ledger = _load_json_dict(ledger_path, default={"episodes": []})
    pending = {
        str(row.get("published_video_id") or ""): row
        for row in (ledger.get("episodes") or [])
        if isinstance(row, dict)
        and row.get("published_video_id")
        and str(row.get("published_video_id")) not in director.rewarded_video_ids
    }
    if not pending:
        return {"updated": 0, "checked": 0}

    try:
        vids = list(pending.keys())[:25]
        resp = yt.videos().list(part="snippet,statistics,contentDetails", id=",".join(vids)).execute()
        now_utc = dt.datetime.now(dt.timezone.utc)
        bench_vel = max(50.0, float((director.dna or {}).get("median_views_per_hour") or 650.0))
        bench_like = max(0.01, float((director.dna or {}).get("median_like_ratio") or 0.028))

        updated = 0
        for item in (resp.get("items") or []):
            vid = str(item.get("id") or "")
            row = pending.get(vid)
            if not row:
                continue
            pub_raw = str((item.get("snippet") or {}).get("publishedAt") or "")
            try:
                pub_dt = dt.datetime.fromisoformat(pub_raw.replace("Z", "+00:00"))
                age_h = (now_utc - pub_dt).total_seconds() / 3600.0
            except Exception:
                continue
            if age_h < min_age_hours:
                continue

            stats = item.get("statistics") or {}
            views = float(stats.get("viewCount") or 0.0)
            likes = float(stats.get("likeCount") or 0.0)
            vel = views / max(1.0, age_h)
            like_ratio = (likes / views) if views > 0 else 0.0
            vel_norm = _clamp(math.log1p(vel) / math.log1p(bench_vel), 0.15, 1.15)
            like_norm = _clamp(like_ratio / bench_like, 0.2, 1.2)
            real_reward = _clamp(0.55 * min(1.0, vel_norm) + 0.45 * min(1.0, like_norm), 0.15, 0.99)

            sf = row.get("source_features")
            if isinstance(sf, list) and len(sf) == SourceQualityMLP.in_dim:
                director.source_mlp.update(sf, real_reward, lr=0.03)
            es = row.get("episode_state")
            ua = row.get("unit_activations")
            if isinstance(es, list) and len(es) == EditorialDirectorMLP.in_dim and isinstance(ua, list):
                director.editorial_mlp.update_from_reward(
                    es,
                    ua,
                    real_reward,
                    video_id=vid,
                    source="youtube_48h",
                    dna=director.dna,
                )
            director.rewarded_video_ids.add(vid)
            updated += 1

        if updated:
            director.save()
        return {"updated": updated, "checked": len(vids)}
    except Exception:
        return {"updated": 0, "checked": 0}


_SL_MEMORY_SCHEMA = "KLIPPINGSA_SELF_LEARNING_MEMORY_V1"
_SEEDED_SL_MEMORY_PATH = APP_ROOT / "styles" / "klippingsa" / "klippingsa_self_learning_memory.json"


def _empty_sl_memory() -> dict[str, Any]:
    return {
        "schema": _SL_MEMORY_SCHEMA,
        "updated_at": "",
        "entity_mismatches": {},
        "tts_pronunciations": {},
        "asr_corrections": {},
        "banned_callout_patterns": [],
        "editorial_rules": [],
        "audit_history": [],
    }


def _merge_sl_memories(base: dict[str, Any], overlay: dict[str, Any] | None) -> dict[str, Any]:
    out = _empty_sl_memory()
    for src in (base or {}, overlay or {}):
        if not isinstance(src, dict):
            continue
        em_src = src.get("entity_mismatches")
        if isinstance(em_src, dict):
            for ent_k, vals in em_src.items():
                ek = re.sub(r"\s+", " ", str(ent_k or "")).strip().casefold()
                if not ek:
                    continue
                cur_list = out["entity_mismatches"].setdefault(ek, [])
                seq = vals if isinstance(vals, list) else [vals]
                for item in seq:
                    v_low = re.sub(r"\s+", " ", str(item or "")).strip().casefold()
                    if v_low and v_low not in cur_list:
                        cur_list.append(v_low)
        for map_key in ("tts_pronunciations", "asr_corrections"):
            mp = src.get(map_key)
            if isinstance(mp, dict):
                for k, v in mp.items():
                    ks = re.sub(r"\s+", " ", str(k or "")).strip()
                    vs = re.sub(r"\s+", " ", str(v or "")).strip()
                    if ks and vs:
                        out[map_key][ks] = vs
        for list_key in ("banned_callout_patterns", "editorial_rules"):
            raw_l = src.get(list_key)
            if isinstance(raw_l, list):
                seen_norm = {re.sub(r"\W+", "", x.casefold())[:72] for x in out[list_key]}
                for item in raw_l:
                    s_val = re.sub(r"\s+", " ", str(item or "")).strip()
                    if not s_val:
                        continue
                    norm = re.sub(r"\W+", "", s_val.casefold())[:72]
                    if norm and norm not in seen_norm:
                        seen_norm.add(norm)
                        out[list_key].append(s_val)
        hist = src.get("audit_history")
        if isinstance(hist, list):
            for row in hist:
                if isinstance(row, dict):
                    out["audit_history"].append(dict(row))
        if src.get("updated_at"):
            out["updated_at"] = str(src["updated_at"])
        if src.get("last_comment_sync_at"):
            out["last_comment_sync_at"] = str(src["last_comment_sync_at"])
    out["editorial_rules"] = out["editorial_rules"][-24:]
    out["banned_callout_patterns"] = out["banned_callout_patterns"][-30:]
    out["audit_history"] = out["audit_history"][-30:]
    return out


def load_self_learning_memory(state_dir: Path | None = None) -> dict[str, Any]:
    """Load seeded KLIPPINGSA_SELF_LEARNING_MEMORY_V1 merged with persisted state_dir overrides."""
    seeded = _load_json_dict(_SEEDED_SL_MEMORY_PATH, default=_empty_sl_memory())
    persisted: dict[str, Any] | None = None
    if state_dir is not None:
        p_path = Path(state_dir) / "klippingsa_self_learning_memory.json"
        if p_path.is_file():
            persisted = _load_json_dict(p_path, default={})
    return _merge_sl_memories(seeded, persisted)


def save_self_learning_memory(state_dir: Path, mem: dict[str, Any]) -> Path:
    """Persist normalized self-learning memory cleanly under state_dir."""
    sd_path = Path(state_dir)
    sd_path.mkdir(parents=True, exist_ok=True)
    normalized = _merge_sl_memories({}, mem)
    normalized["updated_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    out_path = sd_path / "klippingsa_self_learning_memory.json"
    out_path.write_text(json.dumps(normalized, indent=2) + "\n", encoding="utf-8")
    return out_path


def _absorb_learned_pairs(target: dict[str, str], raw_pairs: Any) -> None:
    if isinstance(raw_pairs, dict):
        for k, v in raw_pairs.items():
            ks = re.sub(r"\s+", " ", str(k or "")).strip()
            vs = re.sub(r"\s+", " ", str(v or "")).strip()
            if ks and vs:
                target[ks] = vs
    elif isinstance(raw_pairs, list):
        for row in raw_pairs:
            if isinstance(row, dict):
                ks = re.sub(r"\s+", " ", str(row.get("wrong") or row.get("term") or row.get("from") or "")).strip()
                vs = re.sub(r"\s+", " ", str(row.get("right") or row.get("pronunciation") or row.get("to") or "")).strip()
                if ks and vs:
                    target[ks] = vs
            elif isinstance(row, str):
                m = re.split(r"\s*(?:->|=>|=|:)\s*", row.strip(), maxsplit=1)
                if len(m) == 2 and m[0] and m[1]:
                    target[m[0].strip()] = m[1].strip()


def ingest_watchdog_learning(
    state_dir: Path,
    wd_res: dict[str, Any],
    *,
    kind: str,
    vid: str = "",
    auto_repaired: bool = False,
) -> dict[str, Any]:
    """Ingest watchdog findings, entity mismatches, ASR/TTS fixes, and rules into persisted memory."""
    sd_path = Path(state_dir)
    mem = load_self_learning_memory(sd_path)
    if not isinstance(wd_res, dict):
        return mem

    raw_em = wd_res.get("learned_entity_mismatches")
    if isinstance(raw_em, dict):
        for ent_k, bad_vals in raw_em.items():
            ek = re.sub(r"\s+", " ", str(ent_k or "")).strip().casefold()
            if not ek:
                continue
            cur = mem["entity_mismatches"].setdefault(ek, [])
            seq = bad_vals if isinstance(bad_vals, list) else [bad_vals]
            for b in seq:
                bl = re.sub(r"\s+", " ", str(b or "")).strip().casefold()
                if bl and bl not in cur:
                    cur.append(bl)
    elif isinstance(raw_em, list):
        for item in raw_em:
            if isinstance(item, dict):
                ek = re.sub(r"\s+", " ", str(item.get("entity") or item.get("target") or "")).strip().casefold()
                bl = re.sub(r"\s+", " ", str(item.get("wrong") or item.get("mismatch") or "")).strip().casefold()
                if ek and bl:
                    cur = mem["entity_mismatches"].setdefault(ek, [])
                    if bl not in cur:
                        cur.append(bl)
            elif isinstance(item, str) and ":" in item:
                ek, bl = item.split(":", 1)
                ek_s, bl_s = ek.strip().casefold(), bl.strip().casefold()
                if ek_s and bl_s:
                    cur = mem["entity_mismatches"].setdefault(ek_s, [])
                    if bl_s not in cur:
                        cur.append(bl_s)

    _absorb_learned_pairs(mem["tts_pronunciations"], wd_res.get("learned_pronunciations"))
    _absorb_learned_pairs(mem["asr_corrections"], wd_res.get("learned_asr_corrections"))

    seen_rules = {re.sub(r"\W+", "", r.casefold())[:72] for r in mem["editorial_rules"]}
    new_rules: list[str] = []
    for r in (wd_res.get("learned_editorial_rules") or []):
        rs = re.sub(r"\s+", " ", str(r or "")).strip()[:160]
        if rs:
            new_rules.append(rs)
    for code in (wd_res.get("failure_codes") or []):
        cs = str(code or "").strip()
        if cs and cs != "WATCHDOG_AUDIT_UNAVAILABLE":
            new_rules.append(f"Prevent {cs}: {(wd_res.get('summary') or cs)[:110]}")
    for rule_txt in new_rules:
        rk = re.sub(r"\W+", "", rule_txt.casefold())[:72]
        if rk and rk not in seen_rules:
            seen_rules.add(rk)
            mem["editorial_rules"].append(rule_txt)
    mem["editorial_rules"] = mem["editorial_rules"][-24:]

    for bp in (wd_res.get("banned_callout_patterns") or []):
        bs = re.sub(r"\s+", " ", str(bp or "")).strip().casefold()
        if bs and bs not in mem["banned_callout_patterns"]:
            mem["banned_callout_patterns"].append(bs)
    mem["banned_callout_patterns"] = mem["banned_callout_patterns"][-30:]

    obs_lessons = [
        {"severity": "high", "corrective_action": str((f.get("issue") if isinstance(f, dict) else f) or "")[:160]}
        for f in (wd_res.get("findings") or [])
        if str((f.get("issue") if isinstance(f, dict) else f) or "").strip()
    ]
    for lr in (wd_res.get("learned_editorial_rules") or []):
        lrs = str(lr or "").strip()
        if lrs:
            obs_lessons.append({"severity": "high", "corrective_action": lrs[:160]})
    fail_list = [str(c) for c in (wd_res.get("failure_codes") or []) if str(c) != "WATCHDOG_AUDIT_UNAVAILABLE"]
    if obs_lessons or fail_list:
        record_critique_lessons(sd_path, observations=obs_lessons, hard_gate_failures=fail_list)

    mem["audit_history"].append({
        "ts": dt.datetime.now(dt.timezone.utc).isoformat(),
        "kind": str(kind or "long"),
        "vid": str(vid or ""),
        "passed": bool(wd_res.get("passed")),
        "watchability_score": int(wd_res.get("watchability_score") or 0),
        "receipts_quality_score": int(wd_res.get("receipts_quality_score") or 0),
        "failure_codes": list(wd_res.get("failure_codes") or []),
        "repair_hint": str(wd_res.get("repair_hint") or "none"),
        "auto_repaired": bool(auto_repaired),
        "summary": str(wd_res.get("summary") or "")[:160],
    })
    mem["audit_history"] = mem["audit_history"][-30:]
    save_self_learning_memory(sd_path, mem)
    return mem


_CRITIQUE_COMMENT_RE = re.compile(
    r"\b(?:wrong\s+(?:person|guy|photo|picture|clip|show|podcast)|not\s+[a-z0-9]+|"
    r"shabba\s+ranks|prince\s+kaybee|mispronounc|pronounc|spelled?\s+wrong|misspell|"
    r"typo|subtitle|caption|cut\s*off|truncated|freeze|robotic|ai\s+voice|fake\s+badge)\b",
    re.IGNORECASE,
)


def _extract_deterministic_comment_critiques(comments: list[str]) -> dict[str, Any]:
    """Extract deterministic entity mismatch, ASR, pronunciation, and editorial lessons from viewer critique comments."""
    em: dict[str, list[str]] = {}
    asr: dict[str, str] = {}
    tts: dict[str, str] = {}
    rules: list[str] = []
    for txt in comments:
        low = txt.casefold()
        if "shabba ranks" in low:
            em.setdefault("shabba", []).append("shabba ranks")
            rules.append("Viewer critique: never show Shabba Ranks on SA Shabba clips.")
        if "prince kaybee" in low and ("akeem" in low or "wrong" in low):
            em.setdefault("prince akeem", []).append("prince kaybee")
            rules.append("Viewer critique: never confuse Prince Akeem with Prince Kaybee.")
        m_spell = re.search(r"\b([A-Za-z'’-]{3,20})\s+not\s+([A-Za-z'’-]{3,20})\b", txt)
        if m_spell:
            right_w, wrong_w = m_spell.group(1).strip(), m_spell.group(2).strip()
            if wrong_w.casefold() != right_w.casefold() and wrong_w.casefold() not in {"that", "this", "what"}:
                asr[wrong_w] = right_w
                rules.append(f"Viewer critique: spell {right_w} properly instead of {wrong_w}.")
        m_not = re.search(r"\bwrong\s+(?:person|photo|pic|image|clip)\s+for\s+([A-Za-z0-9\s]{3,24})", txt, re.I)
        if m_not:
            ent = re.sub(r"\s+", " ", m_not.group(1)).strip().casefold()
            if ent:
                rules.append(f"Viewer critique: double-check visual identity for {ent}.")
        clean_line = re.sub(r"\s+", " ", txt).strip()[:120]
        if any(k in low for k in ("mispronounc", "pronounc", "said ", "ai voice")):
            rules.append(f"Viewer critique audio/TTS: {clean_line}")
        elif any(k in low for k in ("cut off", "truncated", "caption", "subtitle", "typo", "wrong show")):
            rules.append(f"Viewer critique visual/caption: {clean_line}")
    return {"entity_mismatches": em, "asr_corrections": asr, "tts_pronunciations": tts, "editorial_rules": rules}


def sync_live_comment_critiques(
    yt,
    channel_id: str,
    state_dir: Path,
    *,
    api_key: str = "",
    refresh_hours: float = 12.0,
) -> dict[str, Any]:
    """Scan recent @klippingsa YouTube comments for viewer-reported entity/caption/audio mistakes into memory."""
    sd_path = Path(state_dir)
    sd_path.mkdir(parents=True, exist_ok=True)
    sync_meta_path = sd_path / "comment_critique_sync.json"
    if sync_meta_path.is_file() and refresh_hours > 0:
        try:
            meta = json.loads(sync_meta_path.read_text(encoding="utf-8-sig"))
            last_dt = dt.datetime.fromisoformat(str(meta.get("synced_at") or "").replace("Z", "+00:00"))
            age_h = (dt.datetime.now(dt.timezone.utc) - last_dt).total_seconds() / 3600.0
            if age_h < refresh_hours:
                return {"checked_videos": 0, "critique_comments": 0, "rules_added": 0}
        except Exception:
            pass

    if yt is None or not channel_id:
        return {"checked_videos": 0, "critique_comments": 0, "rules_added": 0}

    checked_videos = 0
    critique_comments = 0
    rules_added = 0
    try:
        ch_resp = yt.channels().list(part="contentDetails", id=channel_id).execute()
        ch_items = ch_resp.get("items") or []
        uploads_pl = (
            ((ch_items[0].get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
            if ch_items
            else ""
        )
        if not uploads_pl:
            return {"checked_videos": 0, "critique_comments": 0, "rules_added": 0}
        pl_resp = yt.playlistItems().list(part="contentDetails", playlistId=uploads_pl, maxResults=5).execute()
        vids = [
            str((it.get("contentDetails") or {}).get("videoId") or "").strip()
            for it in (pl_resp.get("items") or [])
        ]
        vids = [v for v in vids if v][:5]
        crit_texts: list[str] = []
        for vid in vids:
            checked_videos += 1
            try:
                ct_resp = yt.commentThreads().list(
                    part="snippet",
                    videoId=vid,
                    order="relevance",
                    maxResults=25,
                    textFormat="plainText",
                ).execute()
            except Exception:
                continue
            for item in (ct_resp.get("items") or []):
                top = ((item.get("snippet") or {}).get("topLevelComment") or {}).get("snippet") or {}
                raw_txt = re.sub(r"\s+", " ", str(top.get("textDisplay") or "")).strip()
                if not raw_txt or len(raw_txt) > 360:
                    continue
                if _CRITIQUE_COMMENT_RE.search(raw_txt):
                    critique_comments += 1
                    crit_texts.append(raw_txt)

        if crit_texts:
            mem = load_self_learning_memory(sd_path)
            before_rules = len(mem["editorial_rules"]) + sum(len(v) for v in mem["entity_mismatches"].values()) + len(mem["asr_corrections"]) + len(mem["tts_pronunciations"])
            det = _extract_deterministic_comment_critiques(crit_texts)
            if api_key and not os.environ.get("PYTEST_CURRENT_TEST"):
                try:
                    import klippingsa_gemini_pool

                    prompt = (
                        "Extract concrete factual, entity-photo, ASR spelling, or TTS pronunciation corrections reported by viewers in these @klippingsa YouTube comments.\n"
                        "Return JSON only with keys: entity_mismatches (object mapping entity->array of wrong subjects), "
                        "asr_corrections (object wrong->right), tts_pronunciations (object word->phonetic), editorial_rules (array of short rules).\n"
                        "Comments:\n" + "\n".join(f"- {c}" for c in crit_texts[:20])
                    )
                    schema = {
                        "type": "OBJECT",
                        "properties": {
                            "editorial_rules": {"type": "ARRAY", "items": {"type": "STRING"}},
                        },
                    }
                    raw_g, _, _ = klippingsa_gemini_pool.generate_content(
                        {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json", "responseJsonSchema": schema}},
                        primary_key=api_key,
                        timeout=30.0,
                    )
                    txt_g = klippingsa_gemini_pool.extract_text(raw_g)
                    parsed_g = json.loads(txt_g) if txt_g else {}
                    if isinstance(parsed_g, dict):
                        for r in (parsed_g.get("editorial_rules") or []):
                            rs = re.sub(r"\s+", " ", str(r or "")).strip()[:160]
                            if rs:
                                det["editorial_rules"].append(rs)
                except Exception:
                    pass
            updated = ingest_watchdog_learning(
                sd_path,
                {
                    "passed": True,
                    "watchability_score": 0,
                    "receipts_quality_score": 0,
                    "learned_entity_mismatches": det["entity_mismatches"],
                    "learned_asr_corrections": det["asr_corrections"],
                    "learned_pronunciations": det["tts_pronunciations"],
                    "learned_editorial_rules": det["editorial_rules"],
                    "summary": f"comment_critiques:{critique_comments}",
                },
                kind="comment_critique",
                vid=",".join(vids[:3]),
            )
            after_rules = len(updated["editorial_rules"]) + sum(len(v) for v in updated["entity_mismatches"].values()) + len(updated["asr_corrections"]) + len(updated["tts_pronunciations"])
            rules_added = max(0, after_rules - before_rules)

        sync_meta_path.write_text(
            json.dumps({
                "synced_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                "checked_videos": checked_videos,
                "critique_comments": critique_comments,
                "rules_added": rules_added,
            }, indent=2) + "\n",
            encoding="utf-8",
        )
        return {"checked_videos": checked_videos, "critique_comments": critique_comments, "rules_added": rules_added}
    except Exception:
        return {"checked_videos": checked_videos, "critique_comments": critique_comments, "rules_added": rules_added}
