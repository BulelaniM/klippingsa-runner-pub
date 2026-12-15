"""Build an original KlippingSA long-form bumper; no API or samples required."""
from pathlib import Path
import hashlib
import json
import subprocess
import wave
import numpy as np
from PIL import Image, ImageDraw, ImageFont

BASE=Path('D:/SA_Viral_Bot/KlippingSA/story_first_refresh_20261117')
OUT=BASE/'assets/entertainment_v1/outro'


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    manifest_path=OUT/'outro_manifest.json'
    if manifest_path.exists():
        cached=json.loads(manifest_path.read_text(encoding='utf-8'))
        for field,hash_field in [('path','sha256'),('artwork_path','artwork_sha256'),('audio_path','audio_sha256')]:
            if hashlib.sha256(Path(cached[field]).read_bytes()).hexdigest()!=cached[hash_field]:
                raise ValueError('Existing outro asset changed; preserve it and use a new revision directory')
        print(json.dumps({'status':'CACHED','manifest':str(manifest_path),'network_request_performed':False}));return
    canvas=Image.new('RGB',(1920,1080),'#111018')
    d=ImageDraw.Draw(canvas)
    for y in range(0,1080,32):
        for x in range(0,1920,32):
            d.ellipse((x,y,x+4,y+4),fill='#342235')
    d.polygon([(0,80),(1440,0),(1920,230),(480,350)],fill='#ff4d98')
    d.polygon([(0,820),(1920,680),(1920,1080),(0,1080)],fill='#ffda45')
    bold=lambda n:ImageFont.truetype('C:/Windows/Fonts/arialbd.ttf',n)
    d.rounded_rectangle((150,292,1770,660),radius=35,fill='#111018',outline='#ffda45',width=9)
    d.text((960,450),'KLIPPINGSA',font=bold(204),fill='white',anchor='mm',stroke_width=2)
    d.text((960,602),'THE CLIPS. THE CHAT.',font=bold(56),fill='#ff72ae',anchor='mm')
    d.text((960,850),'WHAT’S YOUR TAKE?',font=bold(80),fill='#111018',anchor='mm')
    d.text((960,965),'DROP IT IN THE COMMENTS',font=bold(44),fill='#111018',anchor='mm')
    artwork=OUT/'klippingsa_outro_1080.png';canvas.save(artwork)
    # Original deterministic sound-design sketch, explicitly not an AI song or
    # a claim of culturally authentic performance. Vocals are a separate draft.
    rate=48000;duration=12.;bpm=92.;beat=60/bpm
    audio=np.zeros(int(rate*duration),dtype=np.float64)
    rng=np.random.default_rng(118)
    def add(at,signal,gain):
        start=int(at*rate);n=min(len(signal),len(audio)-start)
        if start>=0 and n>0:audio[start:start+n]+=signal[:n]*gain
    def times(length):return np.arange(int(rate*length))/rate
    for step in range(int(duration/beat*4)):
        at=step*beat/4;t=times(.12)
        hat=np.diff(rng.normal(0,.2,len(t)+1))*np.exp(-t*65)
        add(at,hat,.10 if step%2 else .16)
    drop=3*beat
    for count in range(3,int(duration/beat)):
        at=count*beat
        if count%4 in (0,2,3):
            t=times(.42);kick=np.sin(2*np.pi*(44*t+7*(1-np.exp(-t*25))))*np.exp(-t*12)
            add(at,kick,.75)
        if count%4 in (1,3):
            t=times(.18);clap=rng.normal(0,1,len(t))*np.exp(-t*30)
            add(at,clap,.13)
        t=times(beat*.92);hz=[55,55,65.406,49][(count//4)%4]
        bass=(np.sin(2*np.pi*hz*t)+.18*np.sin(2*np.pi*2*hz*t))*np.minimum(t*100,1)*np.exp(-t*3)
        add(at,bass,.29)
    t=times(drop);rise=rng.normal(0,.04,len(t))*np.linspace(0,1,len(t))**2
    add(0,rise,.9)
    audio=np.tanh(audio)*.79
    audio[-rate:]*=np.linspace(1,0,rate)
    wav=OUT/'klippingsa_original_92bpm_instrumental_sketch.wav'
    with wave.open(str(wav),'wb') as f:
        f.setnchannels(1);f.setsampwidth(2);f.setframerate(rate);f.writeframes((audio*32767).astype('<i2').tobytes())
    video=OUT/'klippingsa_long_outro_preview.mp4'
    subprocess.run(['ffmpeg','-nostdin','-n','-v','error','-loop','1','-i',str(artwork),'-i',str(wav),
        '-vf',"scale=1960:1102,crop=1920:1080:x='20+12*sin(t*.8)':y='11+6*cos(t*.7)',fade=t=in:d=0.25,fade=t=out:st=11.4:d=0.6",
        '-af','loudnorm=I=-16:TP=-2:LRA=7','-t','12','-r','30','-c:v','libx264','-preset','veryfast',
        '-threads','1','-pix_fmt','yuv420p','-c:a','aac','-b:a','160k','-movflags','+faststart',str(video)],check=True,timeout=180)
    lyrics='From the first little whisper to the clip that went loud,\nKlippingSA — what’s your take? Say it proud.'
    prompt='12 second South African hip-hop channel outro, 92 BPM, punchy drums, warm sub bass, sparse syncopated percussion, confident playful energy, two-second build then beat drop, two original rap bars, clean dry vocals, decisive ending. No artist imitation.'
    sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
    manifest=dict(channel='klippingsa',kind='long_form_outro',duration_seconds=12,bpm=bpm,beat_drop_seconds=drop,
        path=str(video),sha256=sha(video),artwork_path=str(artwork),artwork_sha256=sha(artwork),
        audio_path=str(wav),audio_sha256=sha(wav),audio_status='ORIGINAL_PROCEDURAL_INSTRUMENTAL_SKETCH',
        vocals_status='DRAFT_LYRICS_NOT_RECORDED',lyrics=lyrics,music_generator='ACE-Step 1.5',music_prompt=prompt,
        music_generator_source='https://github.com/ace-step/ACE-Step-1.5',artist_voice_clone=False,
        enabled_by_default=False,publish_enabled=False,upload_enabled=False)
    (OUT/'outro_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(manifest,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
