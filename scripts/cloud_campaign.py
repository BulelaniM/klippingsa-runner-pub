"""One guarded cloud-first development campaign; no live paid operations."""
import json
import os
import pathlib
import shutil
import sys
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
from scripts.campaign_safeguards import ROOT,PRODUCTION,sha,save_json

REPORT=ROOT/'reports/cloud_first_20261027'
PRIOR=ROOT/'reports/plan_v3_release_candidate_20261026'


def inventory(root):
    result={}
    for base,dirs,files in os.walk(root):
        dirs[:]=[d for d in dirs if d not in {'reports','__pycache__','.git','.pytest_cache','node_modules','vendor','backups','rollback','openshorts_upstream'}
                 and not d.startswith('SA_VIRAL_BOT_')]
        for name in files:
            p=pathlib.Path(base)/name
            if p.suffix.lower() not in {'.py','.json','.md','.ps1','.bat','.txt'}:continue
            if any(s in name.lower() for s in ('token','credential','secret','.env','cookies')):continue
            result[p.relative_to(root).as_posix()]=sha(p)
    return result


def baseline():
    REPORT.mkdir(parents=True,exist_ok=True)
    if (REPORT/'baseline.json').exists():return
    dev=inventory(ROOT);production=inventory(PRODUCTION)
    save_json(REPORT/'baseline.json',{'development':dev,'production':production})
    previous=json.loads((PRIOR/'SHA256_MANIFEST.json').read_text())
    drift=[]
    for name,expected in previous.items():
        if name.startswith('development/'):
            path=ROOT/name.removeprefix('development/')
            actual=sha(path) if path.is_file() else None
            if actual!=expected:drift.append({'path':name,'expected':expected,'actual':actual})
    save_json(REPORT/'previous_release_drift.json',drift)
    # Preserve source preimages; account configuration/credentials are not copied.
    selected=['bot.py','bot_editorial_pro.py','plan_v3_features.py']
    for name in selected:
        target=REPORT/'preimages'/dev[name];target.parent.mkdir(exist_ok=True)
        shutil.copy2(ROOT/name,target)
    save_json(REPORT/'checkpoint.json',{'phase':'BASELINE','prior_release_drift_count':len(drift),'paid_operations_authorized':False})


if __name__=='__main__':
    baseline()
    if '--baseline-only' in sys.argv:print(REPORT)
    else:
        import scripts.verify_free_complete as verify
        verify.REPORT=REPORT;verify.baseline=baseline;verify.inventory=inventory
        raise SystemExit(verify.main())
