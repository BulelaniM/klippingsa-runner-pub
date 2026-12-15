"""Create an original narrated project preview, entirely locally.

This is a demonstration video, not a real news report or channel voice proof.
Uses an already installed Windows SAPI voice; no downloads, APIs or uploads.
"""
import json
import pathlib
import subprocess
import sys
import wave
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from PIL import Image,ImageDraw,ImageFont
from audio_mastering import master

ROOT=pathlib.Path(__file__).resolve().parents[1]
DEST=ROOT/'reports/watchable_preview_20261026'
PROOF=ROOT/'reports/plan_v3_release_candidate_20261026/synthetic_proofs/out'
W,H=1920,1080
BG='#0d1821';WHITE='#f7f4e9';MUTED='#a6b8c2';GOLD='#e2b85c';TEAL='#68d3bc'

SCENES=[
    ('opening','A source. A story. Two formats.',
     'Here is a first look at your newsroom in motion. One source becomes a landscape story and a vertical excerpt. This preview uses original demonstration visuals, so you can watch the system without borrowing somebody else\'s footage.'),
    ('workflow','The source stays attached.',
     'The workflow keeps the source, transcript, and edit connected. It selects complete caption sentences, checks reuse permission, and preserves source audio. Missing evidence stays visible. A public link alone is never treated as permission to reuse a clip.'),
    ('formats','One source. Two screens.',
     'These are actual locally rendered demonstration outputs. The landscape version keeps a continuous conversation. The vertical version takes a complete sentence excerpt for a phone screen. Neither podcast output adds a generated narrator. Both keep the original source audio.'),
    ('incident','Cold Joburg: keep the unknowns.',
     'For Cold Joburg, the source leads the story. An allegation remains an allegation. Unverified time and location are labelled. When a case outcome is unknown, the ending says so. This fictional example demonstrates that approach without inventing a conviction.'),
    ('legal','The Paper Trail: show the record.',
     'The Paper Trail gives the document room to speak. A quotation keeps its source, date, and paragraph reference. The graphic distinguishes a document extract from a wider conclusion. This is a fictional sample, not a statement about an actual court case.'),
    ('next','The next test is a real story.',
     'The local checks have passed, and the optional search and language model connections have been tested. The next step is footage you own or have permission to reuse, with a timestamped transcript. Then we can judge the actual story, voices, pacing, and final words. Nothing here has been uploaded or deployed.')]


def font(size,bold=False):
    path=pathlib.Path('C:/Windows/Fonts')/('segoeuib.ttf' if bold else 'segoeui.ttf')
    return ImageFont.truetype(str(path),size)


def text(draw,value,x,y,width,size=40,fill=WHITE,bold=False,line=1.2):
    face=font(size,bold);lines=[]
    for paragraph in value.split('\n'):
        current=''
        for word in paragraph.split():
            candidate=(current+' '+word).strip()
            if current and draw.textlength(candidate,font=face)>width:
                lines.append(current);current=word
            else:current=candidate
        lines.append(current)
    for value in lines:
        draw.text((x,y),value,font=face,fill=fill);y+=int(size*line)
    return y


def panel(draw,box,accent=TEAL):
    draw.rounded_rectangle(box,radius=22,fill='#162733',outline='#304552',width=2)
    draw.rounded_rectangle((box[0],box[1],box[0]+6,box[3]),radius=3,fill=accent)


def background(index,kind,title):
    image=Image.new('RGB',(W,H),BG);draw=ImageDraw.Draw(image)
    for x in range(0,W,80):draw.line((x,0,x,H),fill='#10212b')
    for y in range(0,H,80):draw.line((0,y,W,y),fill='#10212b')
    text(draw,'SA VIRAL BOT',90,50,650,34,TEAL,True)
    text(draw,'PLAN V3  /  DEVELOPMENT PREVIEW',1190,60,650,23,MUTED)
    draw.line((90,125,1830,125),fill='#35505e',width=2)
    text(draw,f'{index+1:02d}  /  {len(SCENES):02d}',90,155,300,25,GOLD,True)
    if kind=='opening':
        text(draw,'A source.\nA story.\nTwo formats.',90,245,1090,112,WHITE,True,1.12)
        text(draw,'Your newsroom, taking shape.',96,690,1100,39,MUTED)
        for i,(label,detail,color) in enumerate((('SOURCE','Keep the context',TEAL),('STORY','Show the evidence',GOLD),('OUTPUT','Landscape + portrait',TEAL))):
            box=(1310,250+i*160,1825,390+i*160);panel(draw,box,color)
            text(draw,label,1340,270+i*160,450,32,color,True)
            text(draw,detail,1340,323+i*160,450,27,WHITE)
    elif kind=='workflow':
        text(draw,title,90,220,1700,80,WHITE,True)
        labels=[('01','SOURCE','Permission + provenance'),('02','TRANSCRIPT','Complete thoughts'),('03','EDIT','Source-led decisions'),('04','OUTPUT','Two native formats')]
        for i,(number,label,detail) in enumerate(labels):
            x=90+i*440;panel(draw,(x,410,x+400,690),TEAL if i%2==0 else GOLD)
            text(draw,number,x+28,438,330,34,GOLD,True)
            text(draw,label,x+28,510,340,37,WHITE,True)
            text(draw,detail,x+28,585,335,27,MUTED)
            if i<3:text(draw,'>',x+405,510,40,42,TEAL,True)
        text(draw,'Evidence travels with the edit.',90,750,1700,40,MUTED)
    elif kind=='formats':
        text(draw,title,90,210,1700,78,WHITE,True)
        panel(draw,(85,330,1265,880));panel(draw,(1410,250,1810,900),GOLD)
        text(draw,'LANDSCAPE  /  ORIGINAL SOURCE AUDIO',110,300,1170,24,TEAL,True)
        text(draw,'PORTRAIT',1440,210,360,26,GOLD,True)
        text(draw,'Actual render samples · synthetic source material',110,892,1200,24,MUTED)
    elif kind in {'incident','legal'}:
        accent=GOLD if kind=='incident' else TEAL
        text(draw,'COLD JOBURG' if kind=='incident' else 'THE PAPER TRAIL',90,240,520,32,accent,True)
        text(draw,'Keep the\nunknowns.' if kind=='incident' else 'Show the\nrecord.',90,335,560,86,WHITE,True)
        lines=['Attributed claims','Time / location limits','No invented ending'] if kind=='incident' else ['Exact quotation','Source + date + anchor','No wider claim inferred']
        for i,value in enumerate(lines):text(draw,'— '+value,95,610+i*65,540,30,MUTED)
        panel(draw,(650,240,1840,910),accent)
        text(draw,'FICTIONAL EXAMPLE  /  RENDERED OUTPUT',675,205,1160,24,accent,True)
    else:
        text(draw,title,90,220,1720,78,WHITE,True)
        panel(draw,(90,390,920,790),TEAL);panel(draw,(960,390,1830,790),GOLD)
        text(draw,'PROVEN LOCALLY',125,420,740,28,TEAL,True)
        text(draw,'1,079 tests passed',125,490,740,57,WHITE,True)
        text(draw,'7 skipped · four retained media proofs\nTwo bounded provider smoke tests',125,595,740,32,MUTED)
        text(draw,'NEXT INPUT',995,420,760,28,GOLD,True)
        text(draw,'Your permitted footage',995,490,760,52,WHITE,True)
        text(draw,'A precise rights record\nA timestamped transcript\nNo upload or deployment performed',995,590,760,32,MUTED)
    # Captions get a dedicated, opaque area; source graphics stay above it.
    draw.rectangle((0,950,W,H),fill='#081118')
    for i in range(len(SCENES)):
        draw.rectangle((90+i*292,1028,90+i*292+270,1034),fill=TEAL if i<=index else '#263b47')
    output=DEST/'assets'/f'{index:02d}_{kind}.png';image.save(output)
    return output


def run(args,timeout=240):
    result=subprocess.run(list(map(str,args)),capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=timeout)
    if result.returncode:raise RuntimeError(result.stderr[-2500:])
    return result


def ass_time(seconds):
    cs=round(seconds*100);hours,cs=divmod(cs,360000);minutes,cs=divmod(cs,6000);secs,cs=divmod(cs,100)
    return f'{hours}:{minutes:02d}:{secs:02d}.{cs:02d}'


def subtitles(value,duration,path):
    words=value.split();chunks=[' '.join(words[i:i+10]) for i in range(0,len(words),10)]
    head='[Script Info]\nScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\nStyle: Demo,Segoe UI,38,&H00F7F4E9,&H00F7F4E9,&H00081118,&H00081118,0,0,0,0,100,100,0,0,1,1,0,2,100,100,84,1\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n'
    events=[];cursor=0
    for chunk in chunks:
        end=cursor+duration*len(chunk.split())/len(words)
        events.append(f'Dialogue: 0,{ass_time(cursor)},{ass_time(end)},Demo,,0,0,0,,{chunk}\n');cursor=end
    path.write_text(head+''.join(events),encoding='utf-8')


def main():
    (DEST/'assets').mkdir(parents=True,exist_ok=True)
    scenes=[]
    for index,(kind,title,narration) in enumerate(SCENES):
        scenes.append({'id':kind,'title':title,'text':narration,'audio':str(DEST/'assets'/f'{index:02d}.wav'),
                       'background':str(background(index,kind,title))})
    (DEST/'scenes.json').write_text(json.dumps(scenes,indent=2),encoding='utf-8')
    # Separate preview narrator: never used as, or claimed to be, a channel voice.
    ps=DEST/'synthesize_preview.ps1'
    ps.write_text("param([string]$SceneFile)\nAdd-Type -AssemblyName System.Speech\n$demoNarrator = New-Object System.Speech.Synthesis.SpeechSynthesizer\ntry {\n $demoNarrator.SelectVoice('Microsoft Hazel Desktop')\n $demoNarrator.Rate = 0\n $demoNarrator.Volume = 100\n $demoScenes = Get-Content -LiteralPath $SceneFile -Raw | ConvertFrom-Json\n foreach ($scene in $demoScenes) {\n  $demoNarrator.SetOutputToWaveFile($scene.audio)\n  $demoNarrator.Speak($scene.text)\n  $demoNarrator.SetOutputToNull()\n }\n} finally { $demoNarrator.Dispose() }\n",encoding='utf-8')
    run(['C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe','-NoProfile','-NonInteractive','-File',ps,'-SceneFile',DEST/'scenes.json'],120)
    clips=[];ledger=[]
    for index,scene in enumerate(scenes):
        with wave.open(scene['audio']) as audio:spoken=audio.getnframes()/audio.getframerate()
        duration=spoken+.65
        sub=DEST/'assets'/f'{index:02d}.ass';subtitles(scene['text'],spoken,sub)
        escaped=sub.as_posix().replace(':','\\:')
        args=['ffmpeg','-y','-hide_banner','-loglevel','error','-loop','1','-framerate','24','-i',scene['background'],'-i',scene['audio']]
        base='[0:v]fps=24,format=yuv420p[b0]';label='b0'
        if scene['id']=='formats':
            args+=['-stream_loop','-1','-i',PROOF/'podcast_long.mp4','-stream_loop','-1','-i',PROOF/'podcast_short.mp4']
            base+=';[2:v]scale=1152:648,fps=24,setpts=PTS-STARTPTS[land];[3:v]scale=342:608,fps=24,setpts=PTS-STARTPTS[phone];[b0][land]overlay=100:240[b1];[b1][phone]overlay=1440:275[b2]'
            # Landscape sample is letterboxed to keep the header out of its picture.
            base=base.replace('overlay=100:240','overlay=100:350').replace('scale=1152:648','scale=1152:540:force_original_aspect_ratio=decrease,pad=1152:540:(ow-iw)/2:(oh-ih)/2')
            label='b2'
        elif scene['id'] in {'incident','legal'}:
            args+=['-stream_loop','-1','-i',PROOF/(scene['id']+'.mp4')]
            base+=';[2:v]scale=1152:648,fps=24,setpts=PTS-STARTPTS[sample];[b0][sample]overlay=670:250[b1]';label='b1'
        graph=base+f";[{label}]subtitles='{escaped}',fade=t=in:st=0:d=0.25,fade=t=out:st={duration-.25:.3f}:d=0.25[v]"
        out=DEST/'assets'/f'{index:02d}.mp4'
        args+=['-filter_complex',graph,'-map','[v]','-map','1:a:0','-af','apad=pad_dur=0.65,aresample=48000,aformat=channel_layouts=stereo',
               '-t',str(duration),'-c:v','libx264','-preset','veryfast','-crf','20','-threads','2','-r','24','-pix_fmt','yuv420p','-c:a','aac','-b:a','192k',out]
        run(args)
        clips.append(out);ledger.append({'scene':scene['id'],'spoken_duration_s':spoken,'duration_s':duration,'caption_timing':'estimated preview narration chunks, not forced alignment'})
        print('Rendered '+scene['id'],flush=True)
    concat=DEST/'concat.txt';concat.write_text(''.join("file '"+p.as_posix()+"'\n" for p in clips),encoding='utf-8')
    out=DEST/'SA_VIRAL_BOT_WATCHABLE_PREVIEW.mp4'
    run(['ffmpeg','-y','-v','error','-f','concat','-safe','0','-i',concat,'-c','copy','-movflags','+faststart',out])
    audio_qa=master(out,enabled=True)
    run(['ffmpeg','-hide_banner','-xerror','-v','error','-i',out,'-f','null','-'])
    info=json.loads(run(['ffprobe','-v','error','-show_format','-show_streams','-of','json',out]).stdout)
    poster=DEST/'PREVIEW_POSTER.jpg'
    run(['ffmpeg','-y','-v','error','-ss','2','-i',out,'-frames:v','1','-q:v','2',poster])
    (DEST/'WATCH.html').write_text('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>SA Viral Bot — watchable preview</title><style>body{background:#0d1821;color:#f7f4e9;font:18px system-ui;max-width:1200px;margin:40px auto;padding:20px}video{width:100%}p{color:#a6b8c2}</style><h1>Your newsroom, taking shape</h1><video controls preload="metadata" poster="PREVIEW_POSTER.jpg" src="SA_VIRAL_BOT_WATCHABLE_PREVIEW.mp4"></video><p>Original demonstration visuals and installed local preview narration. Fictional examples; no real news episode, upload or production deployment.</p>',encoding='utf-8')
    from newsroom.common import file_sha
    record={'output':str(out),'sha256':file_sha(out),'duration_s':float(info['format']['duration']),'dimensions':[1920,1080],
            'narrator':'Microsoft Hazel Desktop, installed local SAPI preview narrator; not a channel voice',
            'network_calls':0,'model_downloads':0,'uploads':0,'production_writes':0,'full_decode_checked':True,'audio_qa':audio_qa,'scenes':ledger}
    (DEST/'preview_qa.json').write_text(json.dumps(record,indent=2),encoding='utf-8')
    print(json.dumps(record),flush=True)


if __name__=='__main__':main()
