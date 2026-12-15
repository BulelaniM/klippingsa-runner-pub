"""One bounded, audio-enabled review using the owner's configured free-tier key."""
from pathlib import Path
import argparse
import base64
import hashlib
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))
from klippingsa_story_paths import Storage
from klippingsa_model_policy import flash_models


def sha(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--video',required=True)
    parser.add_argument('--label',required=True)
    parser.add_argument('--allow-free-review',action='store_true')
    args=parser.parse_args()
    if not args.allow_free_review:
        raise PermissionError('Explicit free-tier review opt-in required')
    storage=Storage().configure_environment();source=storage.input(args.video)
    label=''.join(c for c in args.label if c.isalnum() or c in '_-')[:70]
    proxy=storage.output('temp')/(label+'-'+sha(source)[:12]+'.proxy.mp4')
    if not proxy.exists():
        cmd=[str(ROOT/'ffmpeg.exe'),'-nostdin','-hide_banner','-loglevel','error','-xerror',
             '-threads','1','-filter_threads','1','-i',str(source),'-vf',
             'fps=8,scale=360:640:force_original_aspect_ratio=decrease,pad=360:640:(ow-iw)/2:(oh-ih)/2',
             '-c:v','libx264','-preset','veryfast','-crf','28','-threads','1',
             '-c:a','aac','-b:a','64k','-ac','1','-ar','16000','-movflags','+faststart','-n',str(proxy)]
        done=subprocess.run(cmd,capture_output=True,text=True,timeout=150)
        if done.returncode:
            raise RuntimeError('Audio-enabled review proxy generation failed')
    if proxy.stat().st_size>12_000_000:
        raise ValueError('Review proxy exceeds bounded inline size')
    cfg=json.loads((ROOT/'config.json').read_text(encoding='utf-8-sig'))
    key=os.environ.get('GEMINI_API_KEY') or cfg.get('gemini_api_key')
    if not key:
        raise RuntimeError('Configured free-tier Gemini key unavailable')
    prompt=("Watch AND LISTEN to this actual South African podcast video. Do not use metadata as proof of speech. "
        "Return JSON. Include audio_available, observed_story, timestamped_complete_short_candidates "
        "(25-40 seconds, intact thought), timestamped_utterances for important claims/interruption, "
        "observable_speakers (clothing/position, phone voice distinct from visible phone holder), "
        "context_risks, ending_complete, and editorial_findings. Do not identify unseen speakers from appearance; "
        "the source title attributes this call to L-Tido, Sfiso and Nota, but verify what is audible and mark uncertainty. "
        "Do not claim accusations true, a feud resolved, or later statements answer a different question. "
        "Transcribe exact important wording with timestamps and flag uncertain words. "
        "If unable to hear or see, state unavailable rather than invent an assessment. "
        "Do not give a numeric overall score or publication approval.")
    payload={'contents':[{'parts':[{'text':prompt},{'inlineData':{'mimeType':'video/mp4',
              'data':base64.b64encode(proxy.read_bytes()).decode('ascii')}}]}],
             'generationConfig':{'temperature':.1,'maxOutputTokens':5000,'responseMimeType':'application/json'}}
    available=json.loads(storage.input('reports/provider_readiness.json').read_text(encoding='utf-8'))['flash_models_ge3']
    preferred=['gemini-3-flash-preview','gemini-3.1-flash-lite','gemini-3.8-flash']
    models=[m for m in preferred if m in flash_models(available)]
    attempts=[];raw=None
    for model in models[:3]:
        request=urllib.request.Request('https://generativelanguage.googleapis.com/v1beta/models/'+model+':generateContent',
            data=json.dumps(payload).encode('utf-8'),headers={'Content-Type':'application/json','x-goog-api-key':key})
        try:
            with urllib.request.urlopen(request,timeout=120) as response:raw=json.load(response)
            attempts.append({'model':model,'status':'SUCCESS'});break
        except urllib.error.HTTPError as exc:
            attempts.append({'model':model,'status':'HTTP_'+str(exc.code)})
            if exc.code!=429:
                break
    receipt={'source_path':str(source),'source_sha256':sha(source),'proxy_path':str(proxy),
             'proxy_sha256':sha(proxy),'proxy_audio_enabled':True,'attempts':attempts,
             'authorization':'owner configured active free-tier credentials','paid_api_calls':False}
    if raw is not None:
        text=''.join(p.get('text','') for c in raw.get('candidates',[]) for p in c.get('content',{}).get('parts',[]) if not p.get('thought'))
        try:receipt['review']=json.loads(text)
        except ValueError:receipt['review_parse_status']='NON_JSON';receipt['raw_text']=text
        receipt['usage']=raw.get('usageMetadata',{})
    target=storage.output('reports')/(label+'_gemini_review.json')
    target.write_text(json.dumps(receipt,indent=2,ensure_ascii=False),encoding='utf-8')
    print(json.dumps({'report':str(target),'attempts':attempts,'actual_response_received':raw is not None}))
    if raw is None:
        raise SystemExit(3)


if __name__=='__main__':
    main()
