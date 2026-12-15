"""Decode an existing revision and make sampled visual evidence on external storage."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import uuid

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from klippingsa_story_paths import Storage


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--receipt',required=True)
    args=parser.parse_args()
    store=Storage(ROOT)
    receipt_path=store.input(args.receipt)
    receipt=json.loads(receipt_path.read_text(encoding='utf-8'))
    prepared_edl=json.loads((receipt_path.parent/'edl.json').read_text(encoding='utf-8'))
    report_dir=store.output('reports/judge_v2_verification/'+receipt_path.parent.name+'_'+uuid.uuid4().hex[:8])
    report_dir.mkdir(parents=True,exist_ok=False)
    ffmpeg=shutil.which('ffmpeg') or str(ROOT/'ffmpeg.exe')
    from PIL import Image,ImageDraw
    results=[]
    for media in receipt.get('rendered',[]):
        path=store.input(media['path'])
        kind=media['kind']
        probe=media.get('probe') or {}
        width,height=probe.get('width'),probe.get('height')
        expected=(1920,1080) if kind=='long' else (1080,1920)
        cmd=[ffmpeg,'-v','info','-threads','1','-i',str(path),'-af',
             'ebur128=peak=true,silencedetect=noise=-45dB:d=0.6','-f','null','-']
        decoded=subprocess.run(cmd,capture_output=True,timeout=300)
        log=decoded.stderr.decode('utf-8',errors='replace')
        (report_dir/(kind+'_decode_audio.log')).write_text(log,encoding='utf-8')
        loudness=re.findall(r'I:\s*(-?[\d.]+) LUFS',log)
        peaks=re.findall(r'Peak:\s*(-?[\d.]+) dBFS',log)
        duration=float(probe.get('duration_s') or probe.get('duration') or media.get('duration') or 0)
        times=[.5,1.5,5,15.8,24.6,33,37,45,55,65,80,100,120] if kind=='long' else [.5,2.2,5.5,8.5,11.5,14.5]
        project=next(p for p in prepared_edl['projects'] if p['kind']==kind)
        if kind=='long':
            for seg in project['segments']:
                cutaway=(seg.get('visual_layout') or {}).get('supporting_video') or {}
                if cutaway.get('enabled') is True:
                    times.append(float(seg['output_start'])+float(cutaway['output_start'])+1)
            if (project.get('long_finish') or {}).get('enabled') is True:
                times.extend([duration-11,duration-6,duration-2])
        times=sorted(set(round(t,3) for t in times))
        tiles=[]
        for index,at in enumerate(t for t in times if t<duration):
            target=report_dir/f'{kind}_{index:02d}_{at:g}.jpg'
            subprocess.run([ffmpeg,'-v','error','-threads','1','-ss',str(at),'-i',str(path),
                '-frames:v','1','-q:v','2','-y',str(target)],capture_output=True,check=True,timeout=45)
            tile=Image.new('RGB',(480,320 if kind=='long' else 880),'#111827')
            frame=Image.open(target)
            frame.thumbnail((480,280 if kind=='long' else 850))
            tile.paste(frame,((480-frame.width)//2,30))
            ImageDraw.Draw(tile).text((8,8),f'{kind} output {at:.2f}s',fill='white')
            tiles.append(tile)
        if tiles:
            sheet=Image.new('RGB',(480*3,tiles[0].height*((len(tiles)+2)//3)),'#111827')
            for index,tile in enumerate(tiles):
                sheet.paste(tile,((index%3)*480,(index//3)*tile.height))
            contact=report_dir/(kind+'_contact.jpg')
            sheet.save(contact,quality=92)
        else:
            contact=None
        results.append(dict(kind=kind,path=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            dimensions=[width,height],expected_dimensions=list(expected),duration=duration,
            full_decode_returncode=decoded.returncode,integrated_lufs=float(loudness[-1]) if loudness else None,
            true_peak_dbfs=float(peaks[-1]) if peaks else None,contact=str(contact) if contact else None,
            silence_events=re.findall(r'silence_(?:start|end):[^\r\n]+',log),
            technical_pass=decoded.returncode==0 and (width,height)==expected))
        if kind=='short':
            # Compare the whole intact excerpt after one global AAC/resampling
            # alignment. No local warping, source trimming or silence removal.
            import numpy as np
            seg=next(p for p in prepared_edl['projects'] if p['kind']=='short')['segments'][0]
            def pcm(media_path, start, end):
                raw=subprocess.run([ffmpeg,'-v','error','-i',str(media_path),'-vn',
                    '-af',f'atrim=start={start}:end={end},asetpts=PTS-STARTPTS',
                    '-ac','1','-ar','8000','-f','f32le','-'],
                    capture_output=True,check=True,timeout=60).stdout
                return np.frombuffer(raw,dtype='<f4')
            source_pcm=pcm(store.input(seg['source_path']),seg['source_start'],seg['source_end'])
            output_pcm=pcm(path,0,seg['source_end']-seg['source_start'])
            best=(-1.0,0)
            for lag in range(-160,161):
                a=source_pcm[max(lag,0):];b=output_pcm[max(-lag,0):]
                count=min(len(a),len(b));a=a[:count];b=b[:count]
                norm=float(np.sqrt(np.sum(a*a,dtype=np.float64)*np.sum(b*b,dtype=np.float64)))
                correlation=float(np.sum(a*b,dtype=np.float64)/norm) if norm else 0.0
                if correlation>best[0]: best=(correlation,lag)
            delta=abs(len(source_pcm)-len(output_pcm))/8000
            results[-1]['source_audio_continuity']=dict(
                status='PASS' if best[0]>=.94 and delta<=.04 else 'HOLD',
                whole_excerpt_correlation=round(best[0],6),global_alignment_ms=best[1]/8,
                duration_delta_seconds=delta,scope='Waveform continuity; not semantic listening approval')
            results[-1]['technical_pass'] &= results[-1]['source_audio_continuity']['status']=='PASS'
    result=dict(status='PASS' if len(results)==2 and all(r['technical_pass'] for r in results) else 'HOLD',
        source_receipt=str(receipt_path),media=results,review_scope='Full decode/audio measurements; sampled stills only',
        semantic_listening_approval=False,editorial_release_approved=False,upload_enabled=False,publish_enabled=False)
    out=report_dir/'verification.json'
    out.write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps({'report':str(out),**result},indent=2))


if __name__=='__main__':
    main()
