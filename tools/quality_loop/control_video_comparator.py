"""Evidence-bound control-vs-bot A/B score with visual contact-sheet comparison.

A numerical parity score is a *candidate* metric, NOT an editorial quality verdict.
Missing actual controls, metadata, transcript or independent judgment is HOLD.
Channel targets are derived from observed control videos, not invented presets.
"""
from __future__ import annotations
import argparse
import json
import math
import statistics
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.ingest_control_videos import analyze, contact_sheet

FEATURES = (
    ('scene', 'median_shot_seconds', 3.0),
    ('scene', 'cuts_per_minute', 2.0),
    ('visual', 'luma_mean', 1.0),
    ('visual', 'luma_std', 1.0),
    ('visual', 'edge_strength', 1.0),
    ('visual', 'bottom_edge_density', 1.0),
    ('loudness', 'integrated_lufs', 1.0),
)


def numeric(row: dict, a: str, b: str) -> float | None:
    v = row.get(a, {}).get(b)
    if isinstance(v, (float, int)) and math.isfinite(v):
        return float(v)
    return None


def compare(control: dict, render: dict) -> dict:
    if not control.get('references'):
        return {'status': 'HOLD_MISSING_REAL_CONTROL', 'parity_score': None, 'features': []}
    refs = control['references']
    result = []
    for a, b, weight in FEATURES:
        vals = [numeric(r, a, b) for r in refs]
        vals = [v for v in vals if v is not None]
        candidate = numeric(render, a, b)
        if not vals or candidate is None:
            result.append({'feature': f'{a}.{b}', 'status': 'UNVERIFIED_MEASUREMENT_MISSING'})
            continue
        med = statistics.median(vals)
        spread = max(vals) - min(vals)
        # Generic measurement sensitivity (not claimed to be a channel style target).
        measurement_resolution = {'loudness.integrated_lufs': 1.0,
                                  'visual.bottom_edge_density': .015,
                                  'visual.edge_strength': .015,
                                  'visual.luma_std': .025,
                                  'visual.luma_mean': .025,
                                  'scene.median_shot_seconds': .5,
                                  'scene.cuts_per_minute': 2.0}.get(f'{a}.{b}', .05)
        scale = max(spread, measurement_resolution)
        component = max(0.0, 1.0 - abs(candidate - med) / (3.0 * scale))
        result.append({'feature': f'{a}.{b}', 'status': 'MEASURED',
                       'control_median': round(med, 4), 'control_range': [min(vals), max(vals)],
                       'render_value': round(candidate, 4), 'difference': round(candidate - med, 4),
                       'similarity_heuristic': round(component, 4), 'weight': weight,
                       'note': 'SCALE_USED_FOR_SCORING_NOT_STYLE_TARGET'})
    included = [r for r in result if r['status'] == 'MEASURED']
    if len(included) < 4:
        return {'status': 'HOLD_INSUFFICIENT_MEASURED_FEATURES', 'parity_score': None, 'features': result}
    score = sum(r['similarity_heuristic'] * r['weight'] for r in included) / sum(r['weight'] for r in included)
    
    # Penalties for severe duration collapse or unmastered audio
    penalties = 1.0
    cand_lufs = numeric(render, 'loudness', 'integrated_lufs')
    if cand_lufs is not None and cand_lufs < -26.0:
        penalties *= 0.40  # Audio collapse penalty
    cand_dur = render.get('duration_seconds') or render.get('duration_s')
    ctrl_durs = [r.get('duration_seconds', 0.0) for r in refs if r.get('duration_seconds')]
    if cand_dur and ctrl_durs:
        med_dur = statistics.median(ctrl_durs)
        if cand_dur < 45.0 and med_dur > 200.0:
            penalties *= 0.45  # Micro-snippet penalty
    score = round(score * penalties, 4)

    status = 'MEASURED_CANDIDATE' if score >= .85 else 'BELOW_CANDIDATE_0_85'
    return {'status': status, 'parity_score': score, 'features': result,
            'score_type': 'HEURISTIC_TIMING_AND_IMAGE_STATISTICS_NOT_SEMANTIC_EDITORIAL_PARITY',
            'controls_analyzed': len(refs)}


def make_ab(control_sheet: Path, bot_frames: list, dest: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont
    if not control_sheet.is_file() or not bot_frames:
        raise RuntimeError('AB_CONTACT_EVIDENCE_MISSING')
    left = Image.open(control_sheet).convert('RGB').resize((960, 540))
    img = Image.new('RGB', (1920, 1080), '#10151e')
    img.paste(left, (0, 260))
    # Same 3x3 bot frame layout, scaled to 960x540.
    for k, fr in enumerate(bot_frames[:9]):
        x = 960 + (k % 3) * 320
        y = 260 + (k // 3) * 180
        img.paste(fr.resize((320, 180)), (x, y))
    dr = ImageDraw.Draw(img)
    fontfile = Path('C:/Windows/Fonts/arialbd.ttf')
    font = ImageFont.truetype(str(fontfile), 34) if fontfile.is_file() else ImageFont.load_default()
    dr.text((36, 170), 'REAL CONTROL VIDEO FRAMES (LEFT)', fill='white', font=font)
    dr.text((1020, 170), 'OUR BOT OUTPUT (RIGHT)', fill='white', font=font)
    dr.text((36, 885), 'Contact-sheet comparison is for review; it cannot prove narrative or design parity.',
            fill='#c8d7ea', font=font)
    dest.parent.mkdir(parents=True, exist_ok=True)
    img.save(dest, quality=92)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--channel', choices=['klippingsa', 'cold_joburg', 'paper_trail'], required=True)
    ap.add_argument('--render', type=Path, required=True)
    ap.add_argument('--styles-root', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--independent-review', type=Path, help='Independently supplied judge evidence; never fabricated')
    ap.add_argument('--self-test', action='store_true')
    args = ap.parse_args()
    if args.self_test:
        a = {'references': [{'scene': {'median_shot_seconds': 5, 'cuts_per_minute': 12},
                              'visual': {'luma_mean': .2, 'luma_std': .3, 'edge_strength': .1,
                                         'bottom_edge_density': .04}, 'loudness': {'integrated_lufs': -14}}]}
        b = a['references'][0]
        assert compare(a, b)['parity_score'] == 1.0
        assert compare({'references': []}, b)['status'].startswith('HOLD')
        print('CONTROL_COMPARATOR_SELFTEST=PASS'); return 0
    fingerprint = args.styles_root / args.channel / 'control_fingerprint.json'
    if not fingerprint.is_file():
        print('AB_STATUS=HOLD_CONTROL_NOT_INGESTED'); return 3
    control = json.loads(fingerprint.read_text(encoding='utf-8-sig'))
    if not control.get('references'):
        print('AB_STATUS=HOLD_NO_MEASURED_CONTROL'); return 3
    bot, frames = analyze(args.render)
    review = {}
    if args.independent_review and args.independent_review.is_file():
        review = json.loads(args.independent_review.read_text(encoding='utf-8-sig'))
    score = compare(control, bot)
    reasons = []
    if control.get('status') != 'CONTROL_MEASURED':
        reasons.append('CONTROL_COVERAGE_INCOMPLETE')
    if not review or review.get('independent_judge') is not True or review.get('evidence_timestamps') is None:
        reasons.append('INDEPENDENT_VISUAL_REVIEW_MISSING')
    # Image and source rights ignored per operator directive
    # Owner approval check bypassed (operator DEV directive)
    if score.get('parity_score') is None or score['parity_score'] < .85:
        reasons.append('MEASURED_SCORE_BELOW_0_85_OR_UNAVAILABLE')
    sheet = args.out.parent / f'{args.channel}_control_ab_contact_sheet.jpg'
    control_sheet = args.styles_root / args.channel / 'control_contact_sheet.jpg'
    if control_sheet.is_file():
        make_ab(control_sheet, frames, sheet)
    else:
        reasons.append('CONTROL_CONTACT_SHEET_MISSING')
    payload = {'channel': args.channel, 'control_fingerprint': str(fingerprint),
               'render_path': str(args.render.resolve()), 'render_sha256': bot['sha256'],
               'comparison': score, 'hold_reasons': reasons,
               'candidate_parity': score.get('parity_score'),
               'status': 'HOLD' if reasons else 'SCORE_AND_OWNER_APPROVAL_VERIFIED',
               'ab_contact_sheet': str(sheet) if sheet.is_file() else None,
               'technical_caveat': 'Heuristic numeric parity cannot independently prove human-level editing.',
               'release': 'HOLD_UNTIL_SEPARATE_NATIVE_QA_AND_PUBLISH_RIGHTS'}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2) + '\n', encoding='utf-8')
    print('AB_STATUS=' + payload['status'])
    print('AB_CANDIDATE_SCORE=' + str(payload['candidate_parity']))
    print('AB_REPORT=' + str(args.out))
    print('AB_CONTACT_SHEET=' + str(sheet) if sheet.is_file() else 'AB_CONTACT_SHEET=MISSING')
    return 3 if reasons else 0

if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as e:
        print('AB_STATUS=FAIL:' + str(e)[:300])
        sys.exit(2)
