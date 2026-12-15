"""Authored context cards and actual source-frame crop previews, external drive only."""
from pathlib import Path
import hashlib
import json
import subprocess
import sys
import textwrap
import cv2
import numpy as np
from PIL import Image,ImageDraw,ImageFont

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))
from klippingsa_story_paths import Storage

BG='#0D1420';FG='#F5F6FA';MUTED='#AEBAD0';ACCENT='#FFD44F'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def font(size,bold=False):
    return ImageFont.truetype('C:/Windows/Fonts/arialbd.ttf' if bold else 'C:/Windows/Fonts/arial.ttf',size)


def line(draw,text,xy,size=28,color=FG,bold=False):
    draw.text(xy,text,font=font(size,bold),fill=color)


def wrapped(draw,text,xy,width=30,size=32,color=FG):
    y=xy[1]
    for part in textwrap.wrap(text,width):
        line(draw,part,(xy[0],y),size,color);y+=int(size*1.3)


def frame(storage,source,t,label):
    path=storage.output('assets')/(label+'.png')
    if not path.exists():
        done=subprocess.run([str(ROOT/'ffmpeg.exe'),'-nostdin','-hide_banner','-loglevel','error',
            '-threads','1','-filter_threads','1','-ss',str(t),'-i',str(source),'-frames:v','1','-n',str(path)],
            capture_output=True,text=True,timeout=30)
        if done.returncode:
            raise RuntimeError('Source frame extraction failed')
    return path


def main():
    s=Storage().configure_environment();cv2.setNumThreads(1)
    call=s.input('downloads/RjawHS6bJ7I.mp4')
    response=s.input('downloads/U2dDsitP-bo_840_950.mp4')
    caller_frame=frame(s,response,60,'ltido_source_frame_900')
    caller=Image.open(caller_frame).convert('RGB').crop((380,40,900,680))
    caller.thumbnail((240,290),Image.Resampling.LANCZOS)
    records={}
    for name in ('call_panel','context_card','bridge_card'):
        image=Image.new('RGB',(1280,720),BG);draw=ImageDraw.Draw(image)
        draw.rectangle((0,0,1279,7),fill=ACCENT)
        if name=='call_panel':
            draw.rectangle((0,8,607,719),fill='#070B12')
            line(draw,'THE PHONE CALL',(648,48),26,ACCENT,True)
            line(draw,'L-Tido on the line',(648,100),43,FG,True)
            wrapped(draw,'“I haven’t said one thing…”',(648,195),25,38)
            line(draw,'Words heard in the call',(648,325),22,MUTED)
            image.paste(caller,(1000,362))
            line(draw,'Later-episode source frame',(986,660),15,MUTED)
            line(draw,'Music Pulse',(648,545),28,FG,True)
            line(draw,'Published 3 Nov 2026',(648,588),24,MUTED)
        elif name=='context_card':
            line(draw,'THE PUBLIC CALL',(64,54),26,ACCENT,True)
            line(draw,'A calm denial.',(64,112),58,FG,True)
            line(draw,'Then the interruption.',(64,184),50,FG,True)
            line(draw,'Music Pulse • 3 Nov 2026',(64,275),28,MUTED)
            image.paste(caller,(64,360))
            line(draw,'Frame: later EP49, 11 Nov',(64,650),16,MUTED)
            line(draw,'L-Tido',(350,402),40,FG,True)
            wrapped(draw,'On the phone in the published call',(350,465),22,27,MUTED)
            line(draw,'SOURCE FOOTAGE',(832,98),21,MUTED,True)
            draw.rectangle((832,140,1215,659),fill='#060B12',outline='#314258',width=2)
            line(draw,'KLIPPING SA • COMMENTARY',(64,671),20,ACCENT,True)
        else:
            line(draw,'THE LATER EPISODE',(64,54),26,ACCENT,True)
            line(draw,'A separate allegation.',(64,112),48,FG,True)
            wrapped(draw,'Did he direct New Gen’s comments?',(64,218),27,34)
            line(draw,'“Completely false.”',(64,335),43,FG,True)
            wrapped(draw,'His denial is not a finding about the call.',(64,416),41,25,MUTED)
            line(draw,'L-Tido Podcast • 11 Nov 2026',(64,595),26,MUTED)
            line(draw,'SOURCE FOOTAGE • EP49',(784,210),20,MUTED,True)
            draw.rectangle((784,248,1215,490),fill='#060B12',outline='#314258',width=2)
            wrapped(draw,'The later response concerns a different claim.',(784,520),35,22,MUTED)
            line(draw,'KLIPPING SA • COMMENTARY',(64,671),20,ACCENT,True)
        path=s.output('assets')/(name+'.png');image.save(path)
        records[name]={'path':str(path),'sha256':sha(path),'type':'AUTHORED_EDITORIAL_CONTEXT_NOT_A_SOURCE_DOCUMENT',
                       'reviewer':'Codex source/geometry review pending final render',
                       'source_frame_path':str(caller_frame),'source_frame_sha256':sha(caller_frame)}
    # Detect the real layout change rather than trusting an approximate timestamp.
    capture=cv2.VideoCapture(str(call));fps=capture.get(cv2.CAP_PROP_FPS);prior=None;changes=[];index=0
    while index/fps<22:
        ok,f=capture.read()
        if not ok:break
        tiny=cv2.resize(cv2.cvtColor(f,cv2.COLOR_BGR2GRAY),(54,96))
        if prior is not None and 15<index/fps<21:
            changes.append((float(np.mean(cv2.absdiff(tiny,prior))),index/fps))
        prior=tiny;index+=1
    capture.release();transition=max(changes)[1]
    records['native_layout_transition_seconds']=transition
    crops=[('before_split',8,[250,480,720,1280]),('phone_panel',22,[300,0,360,640]),
           ('interrupter_panel',39,[340,640,360,640])]
    previews=[]
    for name,t,rect in crops:
        raw=frame(s,call,t,'camera_source_'+name)
        image=Image.open(raw).convert('RGB');x,y,w,h=rect
        cropped=image.crop((x,y,x+w,y+h)).resize((360,640),Image.Resampling.LANCZOS)
        path=s.output('assets')/('camera_preview_'+name+'.jpg');cropped.save(path)
        previews.append(np.array(cropped))
        records[name]={'frame':str(raw),'frame_sha256':sha(raw),'crop_pixels':rect,'preview':str(path),
                       'source_time_seconds':t}
    contact=s.output('assets/camera_crop_review.jpg')
    Image.fromarray(np.hstack(previews)).save(contact)
    records['camera_review']={'path':str(contact),'sha256':sha(contact),'method':'Actual source-frame crop review'}
    target=s.output('research/asset_manifest.json');target.write_text(json.dumps(records,indent=2),encoding='utf-8')
    print(json.dumps({'asset_manifest':str(target),'layout_transition':transition,'crop_review':str(contact)}))


if __name__=='__main__':
    main()
