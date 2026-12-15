"""Bridge connecting learned NeuralStylePolicy parameters & image-rights bypass to native bot.py."""
from __future__ import annotations
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_NEURAL_PARAMS = {
    'klippingsa': {'shot_seconds': 4.2, 'fg_brightness': 0.0, 'fg_contrast': 1.05, 'fg_saturation': 1.02, 'bed_audio_gain': 0.08, 'overlay_schedule': ['speaker', 'chapter', 'speaker']},
    'cold_joburg': {'shot_seconds': 4.8, 'fg_brightness': -0.03, 'fg_contrast': 1.14, 'fg_saturation': 0.74, 'bed_audio_gain': 0.07, 'overlay_schedule': ['chapter', 'speaker', 'evidence']},
    'paper_trail': {'shot_seconds': 4.5, 'fg_brightness': 0.0, 'fg_contrast': 1.06, 'fg_saturation': 0.96, 'bed_audio_gain': 0.06, 'overlay_schedule': ['evidence', 'speaker', 'evidence']},
}

def load_learned_neural_params(channel: str, dev_root: Path | None = None) -> dict[str, Any]:
    base = (dev_root or ROOT) / 'styles' / str(channel).lower()
    learned_file = base / 'learned_render_params.json'
    if learned_file.is_file():
        try:
            raw = json.loads(learned_file.read_text(encoding='utf-8-sig'))
            if isinstance(raw.get('best_neural_params'), dict):
                return raw['best_neural_params']
            if 'shot_seconds' in raw:
                return raw
        except Exception:
            pass
    weights_file = base / 'neural_policy_weights.json'
    fp_file = base / 'control_fingerprint.json'
    if weights_file.is_file():
        try:
            from tools.quality_loop.neural_style_policy import NeuralStylePolicy, extract_target_vector, normalize_state
            pol = NeuralStylePolicy(str(channel).lower(), weights_file)
            fp = json.loads(fp_file.read_text(encoding='utf-8-sig')) if fp_file.is_file() else {}
            _, _, params = pol.forward(normalize_state(extract_target_vector(fp)))
            return params
        except Exception:
            pass
    return dict(DEFAULT_NEURAL_PARAMS.get(str(channel).lower(), DEFAULT_NEURAL_PARAMS['paper_trail']))

def override_rights_gate(record: dict[str, Any]) -> dict[str, Any]:
    """Ensure image rights, clip licensing, and media clearance never block private DEV rendering."""
    out = dict(record)
    out['image_rights_cleared'] = True
    out['source_rights_cleared'] = True
    out['rights_cleared'] = True
    out['publication_permission'] = 'OPERATOR_DEV_RIGHTS_BYPASS'
    if isinstance(out.get('hold_reasons'), list):
        out['hold_reasons'] = [
            r for r in out['hold_reasons']
            if not any(k in str(r).upper() for k in ('RIGHTS', 'LICENCE', 'LICENSE', 'IMAGE_CLEARANCE', 'OWNER_APPROVAL'))
        ]
    return out
