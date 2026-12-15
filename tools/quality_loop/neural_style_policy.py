"""Persistent 2-Layer Neural Policy Network for Autonomous Video Style & Pacing Optimization."""
from __future__ import annotations
import hashlib
import json
import math
import statistics
from pathlib import Path
from typing import Any

FEATURE_SPECS = (
    ('scene', 'median_shot_seconds', 4.5, 2.5),
    ('scene', 'cuts_per_minute', 13.0, 8.0),
    ('visual', 'luma_mean', 0.24, 0.12),
    ('visual', 'luma_std', 0.24, 0.10),
    ('visual', 'edge_strength', 0.10, 0.06),
    ('visual', 'bottom_edge_density', 0.11, 0.06),
    ('loudness', 'integrated_lufs', -14.0, 4.0),
)

ACTION_BOUNDS = (
    ('shot_seconds', 2.8, 7.2),
    ('fg_brightness', -0.12, 0.10),
    ('fg_contrast', 0.88, 1.30),
    ('fg_saturation', 0.55, 1.25),
    ('bed_audio_gain', 0.03, 0.18),
    ('overlay_mix_bias', 0.0, 1.0),
)

OVERLAY_SCHEDULES = (
    ('speaker', 'speaker', 'speaker'),
    ('speaker', 'chapter', 'speaker'),
    ('speaker', 'evidence', 'speaker'),
    ('evidence', 'speaker', 'evidence'),
    ('chapter', 'speaker', 'evidence'),
)


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(-20.0, min(20.0, float(x)))))


def extract_target_vector(control_payload: dict[str, Any]) -> dict[str, float]:
    refs = control_payload.get('references') or []
    out: dict[str, float] = {}
    for group, key, default_center, _ in FEATURE_SPECS:
        vals = [float((r.get(group) or {}).get(key)) for r in refs
                if isinstance((r.get(group) or {}).get(key), (int, float))
                and math.isfinite(float((r.get(group) or {}).get(key)))]
        out[f'{group}.{key}'] = statistics.median(vals) if vals else default_center
    return out


def normalize_state(targets: dict[str, float]) -> list[float]:
    return [max(-3.0, min(3.0, (float(targets.get(f'{g}.{k}', c)) - c) / s))
            for g, k, c, s in FEATURE_SPECS]


class NeuralStylePolicy:
    """Two-layer MLP (7 -> 16 -> 6) with analytic backpropagation & persistent JSON weights."""

    def __init__(self, channel: str, weights_path: Path | None = None):
        self.channel = channel
        self.weights_path = weights_path
        self.in_dim, self.hid_dim, self.out_dim = 7, 16, 6
        self.epoch = 0
        self.episode_history: list[dict[str, Any]] = []
        seed = hashlib.sha256(f'sa_viral_neural_v23:{channel}'.encode('utf-8')).digest()
        self.w1 = [[round(((seed[(j * 7 + i) % len(seed)] / 127.5) - 1.0) * 0.25, 6)
                    for i in range(self.in_dim)] for j in range(self.hid_dim)]
        self.b1 = [0.0] * self.hid_dim
        self.w2 = [[round(((seed[(k * 16 + j) % len(seed)] / 127.5) - 1.0) * 0.20, 6)
                    for j in range(self.hid_dim)] for k in range(self.out_dim)]
        self.b2 = [0.0] * self.out_dim
        if weights_path and weights_path.is_file():
            self.load(weights_path)

    def forward(self, state: list[float]) -> tuple[list[float], list[float], dict[str, Any]]:
        hidden = [math.tanh(self.b1[j] + sum(self.w1[j][i] * state[i] for i in range(self.in_dim)))
                  for j in range(self.hid_dim)]
        unit_acts = [_sigmoid(self.b2[k] + sum(self.w2[k][j] * hidden[j] for j in range(self.hid_dim)))
                     for k in range(self.out_dim)]
        params: dict[str, Any] = {
            name: round(lo + unit_acts[k] * (hi - lo), 4)
            for k, (name, lo, hi) in enumerate(ACTION_BOUNDS)
        }
        sched_idx = min(len(OVERLAY_SCHEDULES) - 1, int(params['overlay_mix_bias'] * len(OVERLAY_SCHEDULES)))
        if self.channel == 'paper_trail' and sched_idx < 2:
            sched_idx = 3
        params['overlay_schedule'] = list(OVERLAY_SCHEDULES[sched_idx])
        return hidden, unit_acts, params

    def _step_toward(self, state: list[float], target_u: list[float], lr: float = 0.08) -> float:
        hidden, unit_acts, _ = self.forward(state)
        loss = sum((unit_acts[k] - target_u[k]) ** 2 for k in range(self.out_dim)) / self.out_dim
        dz2 = [2.0 * (unit_acts[k] - target_u[k]) * unit_acts[k] * (1.0 - unit_acts[k])
               for k in range(self.out_dim)]
        dh = [0.0] * self.hid_dim
        for k in range(self.out_dim):
            for j in range(self.hid_dim):
                dh[j] += self.w2[k][j] * dz2[k]
                self.w2[k][j] = round(self.w2[k][j] - lr * dz2[k] * hidden[j], 6)
            self.b2[k] = round(self.b2[k] - lr * dz2[k], 6)
        for j in range(self.hid_dim):
            dz1 = dh[j] * (1.0 - hidden[j] * hidden[j])
            for i in range(self.in_dim):
                self.w1[j][i] = round(self.w1[j][i] - lr * dz1 * state[i], 6)
            self.b1[j] = round(self.b1[j] - lr * dz1, 6)
        self.epoch += 1
        return round(loss, 6)

    def pretrain_on_controls(self, control_payload: dict[str, Any], epochs: int = 40, lr: float = 0.08) -> dict[str, Any]:
        targets = extract_target_vector(control_payload)
        state = normalize_state(targets)
        t_shot = (max(2.8, min(7.2, targets['scene.median_shot_seconds'])) - 2.8) / 4.4
        t_bri = (max(-0.12, min(0.10, (targets['visual.luma_mean'] - 0.23) / 0.85)) + 0.12) / 0.22
        t_con = (max(0.88, min(1.30, targets['visual.luma_std'] / 0.21)) - 0.88) / 0.42
        t_sat = (0.76 - 0.55) / 0.70 if self.channel == 'cold_joburg' else (0.96 - 0.55) / 0.70
        t_bed = (max(0.03, min(0.18, (targets['loudness.integrated_lufs'] + 15.2) / 12.0)) - 0.03) / 0.15
        t_ov = 0.78 if self.channel == 'paper_trail' else (0.45 if self.channel == 'cold_joburg' else 0.30)
        ideal_u = [t_shot, t_bri, t_con, t_sat, t_bed, t_ov]
        initial_loss = None
        final_loss = None
        for ep in range(max(1, epochs)):
            loss = self._step_toward(state, ideal_u, lr=lr)
            if ep == 0:
                initial_loss = loss
            final_loss = loss
        _, _, learned_params = self.forward(state)
        return {
            'epochs_run': epochs,
            'total_policy_epochs': self.epoch,
            'initial_loss': initial_loss,
            'final_loss': final_loss,
            'converged_params': learned_params,
        }

    def propose_candidates(self, control_payload: dict[str, Any], count: int = 3) -> list[dict[str, Any]]:
        targets = extract_target_vector(control_payload)
        state = normalize_state(targets)
        _, base_u, greedy = self.forward(state)
        candidates = [dict(greedy, candidate_index=0, policy_mode='NEURAL_GREEDY_MEAN',
                           unit_activations=[round(x, 4) for x in base_u])]
        deltas = (
            (-0.08, +0.04, +0.05, -0.04, +0.03, +0.20),
            (+0.08, -0.04, +0.08, -0.06, -0.02, +0.40),
            (-0.04, +0.02, -0.04, +0.05, +0.04, -0.20),
        )
        for idx in range(1, max(1, count)):
            d = deltas[(idx - 1) % len(deltas)]
            u_var = [max(0.02, min(0.98, base_u[k] + d[k])) for k in range(self.out_dim)]
            p: dict[str, Any] = {
                name: round(lo + u_var[k] * (hi - lo), 4)
                for k, (name, lo, hi) in enumerate(ACTION_BOUNDS)
            }
            sched_idx = min(len(OVERLAY_SCHEDULES) - 1, int(p['overlay_mix_bias'] * len(OVERLAY_SCHEDULES)))
            p['overlay_schedule'] = list(OVERLAY_SCHEDULES[sched_idx])
            p['candidate_index'] = idx
            p['policy_mode'] = f'NEURAL_EXPLORATION_{idx}'
            p['unit_activations'] = [round(x, 4) for x in u_var]
            candidates.append(p)
        return candidates

    def update_from_episode(self, control_payload: dict[str, Any], candidate_params: dict[str, Any],
                            reward: float, lr: float = 0.08) -> dict[str, Any]:
        targets = extract_target_vector(control_payload)
        state = normalize_state(targets)
        u_t = candidate_params.get('unit_activations')
        if not isinstance(u_t, list) or len(u_t) != self.out_dim:
            u_t = [0.5] * self.out_dim
        loss = self._step_toward(state, [float(x) for x in u_t], lr=lr * max(0.1, min(1.0, float(reward or 0.5))))
        rec = {'epoch': self.epoch, 'reward': round(float(reward or 0.0), 4),
               'post_update_loss': loss, 'shot_seconds': candidate_params.get('shot_seconds')}
        self.episode_history.append(rec)
        self.episode_history = self.episode_history[-30:]
        if self.weights_path:
            self.save(self.weights_path)
        return rec

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            'schema': 'SA_VIRAL_NEURAL_POLICY_V2_3',
            'channel': self.channel,
            'epoch': self.epoch,
            'w1': self.w1, 'b1': self.b1,
            'w2': self.w2, 'b2': self.b2,
            'episode_history': self.episode_history,
        }, indent=2) + '\n', encoding='utf-8')

    def load(self, path: Path) -> bool:
        try:
            raw = json.loads(path.read_text(encoding='utf-8-sig'))
            self.w1 = [[float(x) for x in row] for row in raw['w1']]
            self.b1 = [float(x) for x in raw['b1']]
            self.w2 = [[float(x) for x in row] for row in raw['w2']]
            self.b2 = [float(x) for x in raw['b2']]
            self.epoch = int(raw.get('epoch', 0))
            self.episode_history = list(raw.get('episode_history') or [])
            return True
        except Exception:
            return False
