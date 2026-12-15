"""Continue the completed guarded campaign with the additive social suites."""
import pathlib
import sys
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
from scripts.cloud_campaign import inventory, ROOT
import scripts.verify_free_complete as verify
verify.REPORT=ROOT/'reports/social_evidence_20261027'
verify.baseline=lambda:None
verify.inventory=inventory
if __name__=='__main__':raise SystemExit(verify.main())
