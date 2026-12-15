"""Optional, compact RunPod/Ollama advisory review. NEVER a visual judge or release gate."""
from __future__ import annotations
import argparse,json,urllib.request,urllib.error,sys
from pathlib import Path

CHANNELS=['klippingsa','cold_joburg','paper_trail']
def api(endpoint, data=None):
    req=urllib.request.Request(endpoint, data=None if data is None else json.dumps(data).encode('utf-8'),
          headers={'Content-Type':'application/json'},method='GET' if data is None else 'POST')
    with urllib.request.urlopen(req, timeout=75) as res:
        return json.load(res)
def main():
    a=argparse.ArgumentParser();a.add_argument('--dev-root',type=Path,required=True);a.add_argument('--model',required=True);a.add_argument('--endpoint',default='http://127.0.0.1:11434');args=a.parse_args()
    endpoint=args.endpoint.rstrip('/')
    if endpoint not in ('http://127.0.0.1:11434','http://localhost:11434'):
        raise ValueError('OLLAMA_ENDPOINT_MUST_BE_LOCAL_LOOPBACK')
    tags=api(endpoint+'/api/tags')
    if args.model not in [m.get('name') for m in tags.get('models',[])]:
        print('TEACHER_STATUS=HOLD_MODEL_NOT_AVAILABLE');return 3
    status=[]
    for ch in CHANNELS:
        p=args.dev_root/'styles'/ch/'edl_profile.json'
        if not p.is_file(): print('TEACHER_'+ch.upper()+'=HOLD_NO_MEASURED_CARTRIDGE');status.append(False);continue
        profile=json.loads(p.read_text(encoding='utf-8-sig'))
        metrics=profile.get('observed') or {}
        if not metrics:print('TEACHER_'+ch.upper()+'=HOLD_NO_MEASURED_METRICS');status.append(False);continue
        prompt=(f'Channel {ch}. You are a video editing advisor. Using ONLY the following measurements from real user-supplied control MP4s, '
                'produce five practical non-copying editing recommendations. Say what cannot be inferred from frame/loudness telemetry. '
                'Do not invent video scenes, dialogue, verified soundbites, names or shot composition. Do not change safety or quality gates. '
                'Return plain text.\n'+json.dumps(metrics,sort_keys=True)[:3500])
        response=api(endpoint+'/api/chat',{'model':args.model,'stream':False,'messages':[{'role':'user','content':prompt}],
                         'options':{'temperature':0.15,'num_predict':900}})
        content=response.get('message',{}).get('content','').strip()
        if not content:print('TEACHER_'+ch.upper()+'=HOLD_EMPTY_RESPONSE');status.append(False);continue
        out=args.dev_root/'styles'/ch/'teacher_suggestions.md'
        out.write_text('# Teacher suggestions (unverified, non-visual)\n\n'+content+'\n',encoding='utf-8')
        print('TEACHER_'+ch.upper()+'=ADVISORY_ONLY');status.append(True)
    print('TEACHER_STATUS='+('PASS_ADVISORY_NOT_VISUAL_APPROVAL' if all(status) else 'HOLD_PARTIAL'))
    return 0 if all(status) else 3
if __name__=='__main__':
    try:sys.exit(main())
    except Exception as e: print('TEACHER_STATUS=HOLD:'+str(e)[:180]);sys.exit(3)
