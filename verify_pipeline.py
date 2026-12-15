"""Consolidated offline story-led regression proof. Never enables feature flags."""
import argparse
import datetime as dt
import hashlib
import json
import pathlib
import re
import subprocess
import sys
from newsroom.common import write_json

ROOT=pathlib.Path(__file__).resolve().parent
TESTS=['tests/test_story_research_phase1.py','tests/test_public_social_intake.py','tests/test_story_pipeline_v2.py','tests/test_source_clip_intake.py','tests/test_ssh_security.py',
       'tests/test_free_research.py','tests/test_research_dossier_assets.py','tests/test_research_upload_integration.py',
       'tests/test_autonomous_production.py','tests/test_desktop_controls.py','tests/test_public_publication.py',
       'tests/test_native_handoff.py','tests/test_rights_notifications.py','tests/test_cloud_production.py','tests/test_narration_failover.py','tests/test_runtime_readiness.py','tests/test_visual_bridge.py','tests/test_documentary_restoration.py','tests/test_provider_clients.py']

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--report',type=pathlib.Path,default=ROOT/'reports/story_pipeline_v2/verification.json')
    args=p.parse_args();command=[sys.executable,'-m','pytest','-q',*TESTS]
    result=subprocess.run(command,cwd=ROOT,capture_output=True,text=True)
    print(result.stdout)
    if result.stderr:print(result.stderr,file=sys.stderr)
    count=re.search(r'(\d+) passed',result.stdout)
    evidence={'status':'PASS' if result.returncode==0 else 'FAIL','tests_passed':int(count[1]) if count else 0,
        'exit_code':result.returncode,'at_sast':dt.datetime.now(dt.timezone(dt.timedelta(hours=2))).isoformat(),
        'command':command,'test_source_sha256':{name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in TESTS},
        'live_provider_calls':0,'new_gpu_resources':0,'real_uploads':0,
        'not_tested_live':['YouTube','X/Twitter','TikTok','SerpApi','Gemini','Groq','RunPod','remote RSS/GDELT'],
        'fixture_scope':'Offline interfaces and deterministic gates, not a claim of real production media success'}
    from sources.story_release import FILES
    evidence['source_sha256']={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in FILES}
    write_json(args.report,evidence)
    return result.returncode

if __name__=='__main__':raise SystemExit(main())
