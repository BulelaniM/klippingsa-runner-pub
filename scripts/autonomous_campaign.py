"""Consolidated offline campaign with isolated legacy suites and durable evidence."""
import pathlib
import sys
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
import scripts.verify_free_complete as campaign
from scripts.campaign_safeguards import inventory,PRODUCTION,ROOT
import json

REPORT=ROOT/'reports/autonomous_production_20261027'


def baseline():
    REPORT.mkdir(exist_ok=True)
    path=REPORT/'baseline.json'
    if not path.exists():path.write_text(json.dumps({'production':inventory(PRODUCTION),'development':inventory(ROOT)},indent=2))


def review_runtime_drift(initial,current):
    """Only the independently reviewed legacy scheduler writes are accepted."""
    changed={k:{'before':initial.get(k),'after':current.get(k)} for k in sorted(set(initial)|set(current)) if initial.get(k)!=current.get(k)}
    try:audit=json.loads((REPORT/'reviewed_runtime_drift.json').read_text())
    except (OSError,ValueError):return False
    return (audit.get('status')=='REVIEWED_EXISTING_SCHEDULER_RUNTIME_DRIFT'
        and set(changed)<= {'state.json','work/runs/20261026_1800/moments_raw.json'}
        and audit.get('runtime_changes')==changed)


if __name__=='__main__':
    campaign.REPORT=REPORT;campaign.baseline=baseline;campaign.inventory=inventory;campaign.review_runtime_drift=review_runtime_drift
    raise SystemExit(campaign.main())
