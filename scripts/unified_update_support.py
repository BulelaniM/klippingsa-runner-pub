"""Continuation snapshots; original campaign evidence remains intact."""
import json
import shutil
from pathlib import Path
from scripts.campaign_safeguards import ROOT,PRODUCTION,inventory,save_json,sha

REPORT=ROOT/'reports/plan_v3_unified_update_20261026'
PRIOR=ROOT/'reports/plan_v3_free_complete_20261026'

def baseline():
    REPORT.mkdir(parents=True,exist_ok=True)
    if not (REPORT/'continuation_preimage.json').exists():
        save_json(REPORT/'continuation_preimage.json',{'development':inventory(ROOT),'production':inventory(PRODUCTION)})
        shutil.copy2(PRIOR/'baseline.json',REPORT/'baseline.json')
        shutil.copytree(PRIOR/'backups',REPORT/'backups',dirs_exist_ok=True)
        shutil.copy2(PRIOR/'legacy_search_contract.json',REPORT/'legacy_search_contract.json')
        save_json(REPORT/'checkpoint.json',{'phase':'zip_delta_inspected','status':'IN_PROGRESS','previous_tests':1003,'production_authorized':False})

def backup(relative):
    baseline()
    path=(ROOT/relative).resolve();path.relative_to(ROOT)
    if not path.is_file():return
    for folder in ('incremental_backups','backups'):
        target=REPORT/folder/relative
        if not target.exists():
            target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,target)

if __name__=='__main__':baseline();print(REPORT)
