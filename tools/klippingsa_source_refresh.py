"""Bounded public-source preparation, with all artifacts on external storage."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))
from klippingsa_story_paths import Storage

BANNED={'9vgQmCDJwg4','6zEA3mVrPTs','-Mk-ZH2M-mw','zPDA0reaxq4','9EFgNYyIX98','j3FGcyzpGx4'}


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def save(path,data):
    Path(path).write_text(json.dumps(data,indent=2,ensure_ascii=False),encoding='utf-8')


def bounded(cmd,timeout=300):
    process=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    try:
        out,err=process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        if process.poll() is None:
            subprocess.run(['taskkill','/PID',str(process.pid),'/T','/F'],capture_output=True,timeout=15)
        raise RuntimeError('Owned source worker exceeded its total deadline')
    return subprocess.CompletedProcess(cmd,process.returncode,out,err)


def probe(storage,path):
    result=bounded(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(path)],30)
    if result.returncode:
        raise RuntimeError('Source probe failed')
    return json.loads(result.stdout)


def download(storage,video_id,start=None,end=None):
    if not re.fullmatch(r'[A-Za-z0-9_-]{11}',video_id) or video_id in BANNED:
        raise ValueError('Unapproved or control source ID')
    stem=video_id
    extra=[]
    if start is not None:
        if end is None or not 0<=start<end or end-start>180:
            raise ValueError('Section must be positive and at most180 seconds')
        stem+=f'_{start:g}_{end:g}'
        extra=['--download-sections',f'*{start:g}-{end:g}','--force-keyframes-at-cuts',
               '--downloader-args','ffmpeg:-threads 1',
               '--postprocessor-args','ffmpeg_o:-threads 1 -preset veryfast -fs 64M']
    path=storage.output('downloads')/(stem+'.mp4')
    if not path.exists():
        cmd=[sys.executable,'-B','-m','yt_dlp','--ignore-config','--no-playlist','--no-overwrites',
             '--socket-timeout','15','--retries','1','--fragment-retries','1',
             '-f','bv*[height<=720][vcodec^=avc1]+ba[acodec^=mp4a]/b[height<=720][ext=mp4]',
             '--merge-output-format','mp4','--ffmpeg-location',str(ROOT/'ffmpeg.exe'),
             *extra,'-o',str(storage.output('downloads')/(stem+'.%(ext)s')),
             'https://www.youtube.com/watch?v='+video_id]
        result=bounded(cmd)
        save(storage.output('reports')/(stem+'_download.json'),{'argv':cmd,'returncode':result.returncode,
             'stderr_tail':result.stderr[-1200:],'observed_at':datetime.now(timezone.utc).isoformat()})
        if result.returncode or not path.exists():
            raise RuntimeError('Public source download failed; see external receipt')
    info=probe(storage,path);duration=float(info['format']['duration'])
    if start is not None and abs(duration-(end-start))>.3:
        raise ValueError('Downloaded section duration does not match requested source window')
    row={'source_id':stem,'video_id':video_id,'path':str(path),'sha256':sha(path),
         'source_time_offset':start or 0,'duration_seconds':duration,
         'original_url':'https://www.youtube.com/watch?v='+video_id,
         'streams':[{k:s.get(k) for k in ['codec_type','width','height','sample_rate']} for s in info['streams']]}
    save(storage.output('research')/(stem+'_source.json'),row)
    return row


def _bind_transcript(storage,source,output):
    source['transcript']={'path':str(output),'sha256':sha(output),'source_sha256':source['sha256']}
    save(storage.output('research')/(source['source_id']+'_source.json'),source)


def transcribe_local(storage,source,model_name='base'):
    """Cached offline Whisper; source/audio remain on the external drive."""
    import shutil
    from faster_whisper import WhisperModel
    path=storage.input(source['path']);digest=sha(path)
    if model_name not in {'base','small.en'}:
        raise ValueError('Unapproved local transcription model')
    output=storage.output('cache')/(digest[:16]+'_whisper-'+model_name+'.json')
    if output.exists():
        data=json.loads(output.read_text(encoding='utf-8'))
        if data.get('source_sha256')!=digest:
            raise ValueError('Local transcription cache hash mismatch')
        _bind_transcript(storage,source,output)
        return output
    model=storage.output('cache/models/faster-whisper-'+model_name);model.mkdir(parents=True,exist_ok=True)
    if model_name=='base':
        existing=Path('D:/SA_Viral_Bot/KlippingSA/cache/models/faster-whisper-base')
        for name in ('model.bin','config.json','tokenizer.json','vocabulary.txt'):
            target=model/name
            if not target.exists():
                shutil.copy2(existing/name,target)
            if sha(target)!=sha(existing/name):
                raise ValueError('External offline model copy failed hash verification')
    else:
        from huggingface_hub import snapshot_download
        snapshot_download('Systran/faster-whisper-small.en',local_dir=str(model),
            allow_patterns=['model.bin','config.json','tokenizer.json','vocabulary.txt'])
    whisper=WhisperModel(str(model),device='cpu',compute_type='int8',cpu_threads=2,local_files_only=True)
    segments,info=whisper.transcribe(str(path),word_timestamps=True,language='en',beam_size=5,
                                    condition_on_previous_text=False,vad_filter=True)
    rows=[]
    for segment in segments:
        words=[{'start':float(w.start),'end':float(w.end),'word':w.word,'text':w.word,
                'probability':float(w.probability)} for w in segment.words if w.end>w.start]
        rows.append({'start':float(segment.start),'end':float(segment.end),'text':segment.text,'words':words})
    if not rows:
        raise ValueError('Offline ASR returned no speech')
    data={'source_sha256':digest,'source_path':str(path),'provider':'local_faster_whisper','model':model_name,
          'segments':rows,'language':info.language,'network_call_performed':False,
          'paid_api_calls':False,'observed_at':datetime.now(timezone.utc).isoformat()}
    save(output,data)
    _bind_transcript(storage,source,output)
    return output


def transcribe(storage,source):
    """One capped call to the owner's configured free-tier Groq Whisper account."""
    import requests
    from dotenv import dotenv_values
    path=storage.input(source['path']);digest=sha(path)
    duration=float(source['duration_seconds'])
    if not 0<duration<=180:
        raise ValueError('Free ASR work item must be at most180 seconds')
    output=storage.output('cache')/(digest[:16]+'_whisper-large-v3.json')
    if output.exists():
        cached=json.loads(output.read_text(encoding='utf-8'))
        if cached.get('source_sha256')==digest:
            _bind_transcript(storage,source,output)
            return output
        raise ValueError('Cached transcript is not bound to source')
    audio=storage.output('audio')/(digest[:16]+'.flac')
    if not audio.exists():
        result=bounded([str(ROOT/'ffmpeg.exe'),'-nostdin','-hide_banner','-loglevel','error',
                        '-threads','1','-i',str(path),'-vn','-ac','1','-ar','16000','-c:a','flac','-n',str(audio)],90)
        if result.returncode:
            raise RuntimeError('Source speech extraction failed')
    key=os.environ.get('GROQ_API_KEY') or dotenv_values(ROOT/'.env').get('GROQ_API_KEY')
    if not key:
        raise RuntimeError('Configured free-tier ASR key unavailable')
    ledger=storage.output('reports/free_asr_usage.json')
    usage=json.loads(ledger.read_text(encoding='utf-8')) if ledger.exists() else {'calls':0,'seconds':0}
    if usage['calls']>=4 or usage['seconds']+duration>600:
        raise ValueError('Bounded free ASR allowance reached')
    usage={'calls':usage['calls']+1,'seconds':usage['seconds']+duration}
    save(ledger,usage)
    with audio.open('rb') as stream:
        result=requests.post('https://api.groq.com/openai/v1/audio/transcriptions',
            headers={'Authorization':'Bearer '+key},files={'file':(audio.name,stream,'audio/flac')},
            data=[('model','whisper-large-v3'),('response_format','verbose_json'),
                  ('timestamp_granularities[]','word'),('timestamp_granularities[]','segment'),
                  ('temperature','0'),('language','en')],timeout=(15,90))
    if result.status_code!=200:
        raise RuntimeError('Free ASR returned HTTP_'+str(result.status_code)+'; no paid fallback attempted')
    raw=result.json();words=[]
    for w in raw.get('words',[]):
        if float(w['end'])>float(w['start']):
            words.append({'start':float(w['start']),'end':float(w['end']),'word':w['word'],'text':w['word']})
    if not words:
        raise ValueError('ASR returned no aligned words')
    data={'source_sha256':digest,'source_path':str(path),'audio_sha256':sha(audio),
          'provider':'Groq','model':'whisper-large-v3','free_tier_authorization':'owner configured active free-tier credentials',
          'text':raw.get('text'),'segments':[{'start':words[0]['start'],'end':words[-1]['end'],
          'text':raw.get('text',''),'words':words}],'original_segments':raw.get('segments',[]),
          'observed_at':datetime.now(timezone.utc).isoformat(),'paid_api_calls':False}
    save(output,data)
    source['transcript']={'path':str(output),'sha256':sha(output),'source_sha256':digest}
    save(storage.output('research')/(source['source_id']+'_source.json'),source)
    return output


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--video-id',required=True)
    parser.add_argument('--start',type=float);parser.add_argument('--end',type=float)
    parser.add_argument('--allow-free-asr',action='store_true')
    parser.add_argument('--local-asr',action='store_true')
    parser.add_argument('--asr-model',choices=['base','small.en'],default='base')
    args=parser.parse_args();storage=Storage().configure_environment()
    source=download(storage,args.video_id,args.start,args.end)
    if args.allow_free_asr:
        transcript=transcribe(storage,source)
        source['transcript_path']=str(transcript)
    elif args.local_asr:
        transcript=transcribe_local(storage,source,args.asr_model)
        source['transcript_path']=str(transcript)
    print(json.dumps(source,indent=2))


if __name__=='__main__':
    main()
