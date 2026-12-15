"""Single guarded sequential campaign, including the latest ZIP additions."""
import os
import pathlib
import sys
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from scripts.unified_update_support import REPORT,PRIOR,baseline
import scripts.verify_free_complete as verify

if __name__=='__main__':
    if (PRIOR/'verification.lock').exists():raise SystemExit('Prior campaign runner is still active; avoid concurrent scheduler suites')
    baseline()
    verify.REPORT=REPORT
    verify.baseline=baseline
    os.environ['PYTEST_ADDOPTS']=os.environ.get('PYTEST_ADDOPTS','')+' -o junit_logging=all'
    raise SystemExit(verify.main())
