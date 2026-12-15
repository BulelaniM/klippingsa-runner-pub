"""Resume final audio mastering on existing private renders, without video re-encoding."""
from pathlib import Path
import hashlib
import json
import sys

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))


def main():
    from klippingsa_story_first import master_rendered
    from flow_check import check_flow
    source=ROOT/'reports/klippingsa_story_first/bot_run.log'
    result=json.loads(source.read_text(encoding='utf-8-sig'))
    result['resumed_from']=str(source)
    result['resumed_report_sha256']=hashlib.sha256(source.read_bytes()).hexdigest()
    result['resume_stage']='Audio-only mastering of new copies; original bot-run evidence retained'
    folder=Path(result['run_dir']).resolve()
    if not folder.is_relative_to(ROOT):
        raise ValueError('Run directory escapes DEV')
    edl=json.loads((folder/'edl.json').read_text(encoding='utf-8'))
    result['rendered']=[master_rendered(ROOT,item,ffmpeg=str(ROOT/'ffmpeg.exe')) for item in result['rendered']]
    checks=[]
    for item in result['rendered']:
        project=next(p for p in edl['projects'] if p['kind']==item['kind'])
        checked=check_flow({**edl,'projects':[{**project,'output':item['path']}]},root=ROOT)
        checks.append({'kind':item['kind'],**checked})
    result['post_render_flow_and_style']=checks
    result['status']='PASS' if all(c['status']=='PASS' for c in checks) else 'HOLD'
    target=ROOT/'reports/klippingsa_story_first/mastered_result.json'
    target.write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps({'status':result['status'],'report':str(target),
        'media':[{'kind':x['kind'],'path':x['path'],'mastering':x.get('audio_master')} for x in result['rendered']]}))


if __name__=='__main__':
    main()
