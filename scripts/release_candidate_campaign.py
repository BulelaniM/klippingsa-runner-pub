"""Offline finalization campaign; separate evidence, original campaign preserved."""
import json
import pathlib
import shutil
import sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from scripts.campaign_safeguards import ROOT, PRODUCTION, inventory, save_json, sha

REPORT = ROOT / 'reports/plan_v3_release_candidate_20261026'
PRIOR = ROOT / 'reports/plan_v3_unified_update_20261026'


def baseline():
    REPORT.mkdir(parents=True, exist_ok=True)
    if (REPORT / 'baseline_complete.json').exists():
        return
    if (REPORT / 'baseline.json').exists():
        frozen = json.loads((REPORT / 'baseline.json').read_text())
        dev, prod = frozen['development'], frozen['production']
    else:
        dev, prod = inventory(ROOT), inventory(PRODUCTION)
        save_json(REPORT / 'baseline.json', {'development': dev, 'production': prod})
    delta = json.loads((PRIOR / 'modification_ledger.json').read_text())
    rows = []
    # Freeze every source/config in the inventory before editing; no media/secrets.
    for relative in dev:
        target = REPORT / 'preimages' / dev[relative]
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            shutil.copy2(ROOT / relative, target)
    for row in delta:
        actual = dev.get(row['path'])
        rows.append({'path': row['path'], 'expected': row['after_sha256'],
                     'actual': actual, 'matches': actual == row['after_sha256']})
    save_json(REPORT / 'prior_delta_reconciliation.json', rows)
    save_json(REPORT / 'production_baseline.json', {
        'bot_sha256': sha(PRODUCTION / 'bot.py'),
        'expected': '5eea250287b74c81f11a1550379cd24918526b76d5798710a9d1358152399bab',
        'files': len(prod), 'read_only': True})
    save_json(REPORT / 'baseline_complete.json', {'files': len(dev), 'backup_layout': 'preimages/<sha256>; resolve with baseline.json'})


if __name__ == '__main__':
    baseline()
    if '--baseline-only' in sys.argv:
        print(REPORT)
    else:
        import scripts.verify_free_complete as verify
        verify.REPORT = REPORT
        verify.baseline = baseline
        sys.argv = [sys.argv[0]] + [v for v in sys.argv[1:] if v != '--baseline-only']
        raise SystemExit(verify.main())
