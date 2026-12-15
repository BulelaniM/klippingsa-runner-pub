"""Summarize actual bot-run evidence and produce local visual inspection sheets."""
from pathlib import Path
import hashlib
import json
import argparse
import sys
import cv2
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))
from klippingsa_story_paths import Storage


def main():
    cv2.setNumThreads(1)
    storage=Storage().configure_environment()
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--result',required=True)
    args=parser.parse_args()
    result_path=storage.input(args.result)
    result=json.loads(result_path.read_text(encoding='utf-8-sig'))
    summary={'status':result.get('status'),'run_dir':result.get('run_dir'),
             'uploaded':False,'published':False,'network_model_calls':0,
             'semantic_approval':'NOT_ESTABLISHED','result_report':str(result_path),'media':[]}
    for item in result.get('rendered',[]):
        path=storage.input(item['path'])
        with path.open('rb') as stream:
            actual=hashlib.file_digest(stream,'sha256').hexdigest()
        if actual!=item['sha256']:
            raise ValueError('Rendered video changed since the bot receipt')
        probe=item.get('probe',{})
        duration=float(probe.get('duration_s',0))
        portrait=item['kind']=='short'
        times=[round(min(duration-.1,max(.1,duration*f)),2) for f in (.02,.18,.35,.52,.72,.95)]
        capture=cv2.VideoCapture(str(path));frames=[]
        for timestamp in times:
            timestamp=min(timestamp,max(0,duration-.1))
            capture.set(cv2.CAP_PROP_POS_MSEC,timestamp*1000)
            ok,frame=capture.read()
            if not ok:
                raise RuntimeError('Actual output frame unavailable')
            frame=cv2.resize(frame,(360,640) if portrait else (640,360))
            cv2.putText(frame,f'{timestamp:.2f}s',(10,25),cv2.FONT_HERSHEY_SIMPLEX,.7,(255,255,255),2)
            frames.append(frame)
        capture.release()
        contact=storage.output('reports')/f'{item["kind"]}_{actual[:12]}_contact.jpg'
        if not cv2.imwrite(str(contact),np.vstack([np.hstack(frames[:3]),np.hstack(frames[3:])])):
            raise RuntimeError('Contact write failed')
        check=next((a for a in result.get('post_render_flow_and_style',[]) if a.get('kind')==item['kind']),{})
        style=check.get('checks',{}).get('style_fingerprint',{})
        summary['media'].append({'kind':item['kind'],'path':str(path),'sha256':actual,
            'duration_seconds':duration,'width':probe.get('width'),'height':probe.get('height'),
            'decode_returncode':item.get('decode_returncode'),'contact':str(contact),
            'frame_times':times,'flow_status':check.get('status'),'issues':check.get('issues'),
            'style':style.get('distance'),'audio':style.get('fingerprint',{}).get('audio',{}),
            'visual_review':'PENDING_ASSISTANT_REVIEW','human_review':False})
    target=storage.output('reports')/'latest_verification.json'
    target.write_text(json.dumps(summary,indent=2),encoding='utf-8')
    print(json.dumps(summary,indent=2))


if __name__=='__main__':
    main()
