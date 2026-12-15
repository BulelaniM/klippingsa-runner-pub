"""Invented posts, generated media and installed preview voice; zero external requests."""
import datetime as dt
import json
import pathlib
import shutil
import subprocess
import sys
import time
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from newsroom.common import write_json,file_sha,digest
from social_evidence import evidence,SocialStore
from social_post_cards import render
from social_media_transitions import render as transition
from source_acquisition import Acquisition,DEFAULTS

ROOT=pathlib.Path(__file__).resolve().parents[1]
REPORT=ROOT/'reports/social_evidence_20261027'
OUT=REPORT/'synthetic_proofs'
URL='https://x.com/fixture/status/123456789012345'


def permission(sha):
    return {'sha256':sha,'attribution':'Invented synthetic fixture','source_page':URL,'metadata_route_allowed':True,
            'rights_evidence':{'verified':True,'basis':'permission','url':'https://example.org/synthetic-fixture-permission'}}


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    media=OUT/'generated_720p_source.mp4'
    if not media.exists():
        subprocess.run(['ffmpeg','-y','-v','error','-f','lavfi','-i','testsrc2=size=1280x720:rate=25',
            '-f','lavfi','-i','sine=frequency=440:sample_rate=48000','-t','2','-c:v','libx264','-preset','veryfast',
            '-threads','2','-pix_fmt','yuv420p','-c:a','aac',str(media)],check=True,capture_output=True,timeout=120)
    audio=OUT/'preview_narration.wav'
    if not audio.exists():
        ps=OUT/'preview_narration.ps1'
        ps.write_text('''param([string]$OutputFile)
Add-Type -AssemblyName System.Speech
$socialDemoVoice = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
 $socialDemoVoice.SelectVoice('Microsoft Hazel Desktop')
 $socialDemoVoice.SetOutputToWaveFile($OutputFile)
 $socialDemoVoice.Speak('This is an invented test post. The moving clip is generated test media. The cursor is simulated. Real posts and footage require independent evidence and separate permissions.')
 $socialDemoVoice.SetOutputToNull()
} finally { $socialDemoVoice.Dispose() }
''',encoding='utf-8')
        subprocess.run(['powershell','-NoProfile','-File',str(ps),str(audio)],check=True,capture_output=True,timeout=60)
    manager=Acquisition(ROOT,{**DEFAULTS,'enabled':True})
    metadata={'duration':2,'formats':[{'format_id':'synthetic720','width':1280,'height':720,'vcodec':'h264','acodec':'aac','filesize':media.stat().st_size}]}
    def fixture_transfer(plan,directory,cap):
        if media.stat().st_size>cap:raise ValueError('FIXTURE_BYTE_LIMIT')
        path=directory/'fixture_source.mp4';shutil.copy2(media,path);return path
    acquired=manager.acquire(URL,permission(file_sha(media)),metadata,fixture_transfer,job='social_proof')
    if file_sha(acquired)!=file_sha(media):raise ValueError('FIXTURE_TRANSFER_CHANGED_BYTES_OR_TIMESTAMPS')
    base={'capture_method':'synthetic_fixture','fixture':True,'text':'Invented fixture: this post reports a claim. It does not prove the event.',
          'display_name':'Invented test author','handle':'fixture','posted_at':'2026-10-27T08:00:00Z','context_truncated':False,
          'availability':'available','privacy':{'status':'CLEAR','detail_sufficient':True},
          'assets':{k:permission(file_sha(media) if k in {'video','audio'} else digest(k)) for k in ('text','card','video','audio')}}
    base['assets']['video']['excerpt']={'start':0,'end':1.25,'sentence_complete':True,'context_verified':True,
        'transcript_sha256':digest('Synthetic non-speech test pattern; no real speech excerpt represented')}
    poster=OUT/'approved_synthetic_poster.png'
    subprocess.run(['ffmpeg','-y','-v','error','-i',str(media),'-frames:v','1',str(poster)],check=True,capture_output=True,timeout=30)
    base['assets']['thumbnail']={**permission(file_sha(poster)),'path':str(poster)}
    post=evidence(URL,base);store=SocialStore(ROOT);store.save(post)
    other=evidence('https://x.com/fixture/status/123456789012346',{**base,'text':'A second invented statement; it also needs evidence.'})
    proofs=[];frames=[]
    for kind in ('long','short'):
        for template in ('full','quote','thread','preview','analysis','contradiction'):
            card=render(post,OUT/(kind+'_'+template+'.png'),channel='klippingsa',kind=kind,template=template,
                        enabled=True,quote='reports a claim' if template=='quote' else None,related=[other] if template in {'thread','contradiction'} else [])
            store.register(post,card['path']);frames.append(card)
        card=render(post,OUT/(kind+'_motion_card.png'),channel='klippingsa',kind=kind,template='preview',enabled=True)
        before=time.monotonic()
        proof=transition(post,card,acquired,audio,OUT/('SOCIAL_EVIDENCE_'+kind.upper()+'_DEMO.mp4'),enabled=True,excerpt_enabled=True)
        proof['local_processing_seconds']=round(time.monotonic()-before,3)
        proof['narrator']='Installed Microsoft Hazel Desktop preview narrator; NOT a production channel voice'
        proof['actual_external_requests']=0;proof['actual_cloud_spend_usd']=0;proofs.append(proof)
        for label,second in [('card',.5),('excerpt',2),('analysis',4)]:
            target=OUT/(kind+'_'+label+'_frame.png')
            subprocess.run(['ffmpeg','-y','-v','error','-ss',str(second),'-i',proof['path'],'-frames:v','1',str(target)],check=True,capture_output=True,timeout=60)
    from PIL import Image,ImageDraw
    sheet=Image.new('RGB',(1440,720),'#101825');draw=ImageDraw.Draw(sheet)
    for i,path in enumerate(sorted(OUT.glob('*_frame.png'))):
        with Image.open(path) as source:
            source.thumbnail((460,300));x=(i%3)*480;y=(i//3)*360;sheet.paste(source,(x,y+30));draw.text((x+8,y+8),path.stem,fill='white')
    sheet.save(OUT/'storyboard.png')
    write_json(OUT/'proof_ledger.json',{'status':'VERIFIED_OFFLINE_SYNTHETIC_ONLY','proofs':proofs,'cards':frames,
          'fixture_source_sha256':file_sha(media),'acquired_source_sha256':file_sha(acquired),
          'acquisition_receipt':json.loads(acquired.with_suffix(acquired.suffix+'.acquisition.json').read_text()),
          'real_social_post_verified':False,'production_voice_verified':False,'paid_requests':0})
    print(json.dumps({'outputs':[p['path'] for p in proofs],'storyboard':str(OUT/'storyboard.png')}))


if __name__=='__main__':main()
