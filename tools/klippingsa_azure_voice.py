"""Bounded South African narration using the owner's configured free-tier Speech key."""
from pathlib import Path
import argparse
import hashlib
import json
import re
import sys
import wave
import asyncio
import subprocess
import uuid

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))
from klippingsa_story_paths import Storage


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def synthesize(storage,text,label):
    import azure.cognitiveservices.speech as speech
    digest=hashlib.sha256(text.encode('utf-8')).hexdigest()
    label=re.sub('[^A-Za-z0-9_-]','',label)[:40]
    folder=storage.output('audio/narration');folder.mkdir(parents=True,exist_ok=True)
    output=folder/(label+'_'+digest[:12]+'.wav');receipt_path=output.with_suffix('.receipt.json')
    if output.exists() and receipt_path.exists():
        receipt=json.loads(receipt_path.read_text(encoding='utf-8'))
        if receipt.get('wav_sha256')==sha(output) and receipt.get('text_sha256')==digest:
            return receipt_path
        raise ValueError('Existing narration cache is not byte/text-bound')
    if output.exists():
        raise FileExistsError('Preserve existing unverified narration')
    if not text.strip() or len(text)>2000:
        raise ValueError('Narration work item must contain1–2000 characters')
    ledger=storage.output('reports/azure_speech_usage.json')
    quota=json.loads(ledger.read_text(encoding='utf-8')) if ledger.exists() else {'max_chars_per_run':5000,'chars_used':0,'calls_used':0}
    if quota['calls_used']>=3 or quota['chars_used']+len(text)>5000:
        raise ValueError('Bounded free Speech allowance exhausted')
    cfg=json.loads((ROOT/'config.json').read_text(encoding='utf-8-sig'))
    key=cfg.get('azure_speech_key');region=cfg.get('azure_speech_region')
    if not key or region!='southafricanorth':
        raise ValueError('Configured South Africa free-tier Speech prerequisite missing')
    quota['calls_used']+=1;quota['chars_used']+=len(text)
    ledger.write_text(json.dumps(quota,indent=2),encoding='utf-8')
    config=speech.SpeechConfig(subscription=key,region=region)
    config.speech_synthesis_voice_name='en-ZA-LukeNeural'
    config.set_speech_synthesis_output_format(speech.SpeechSynthesisOutputFormat.Riff24Khz16BitMonoPcm)
    audio=speech.audio.AudioOutputConfig(filename=str(output))
    synth=speech.SpeechSynthesizer(speech_config=config,audio_config=audio)
    result=synth.speak_text_async(text).get()
    receipt={'schema':'klippingsa.narration.v1','status':'HOLD','engine':'AzureSpeechSDK','provider':'azure',
             'region':region,'voice':'en-ZA-LukeNeural','text_sha256':digest,'source_text_sha256':digest,
             'output_path':str(output),'network_call_performed':True,'paid_api_calls':False,
             'free_tier_authorization_source':'owner_configured_active_free_tier_credentials',
             'quota':quota,'azure_result_id':result.result_id,'text':text}
    if result.reason!=speech.ResultReason.SynthesizingAudioCompleted:
        details=getattr(result,'cancellation_details',None)
        receipt['cancellation_code']=str(getattr(details,'error_code','UNKNOWN'))
        receipt['cancellation_reason']=str(getattr(details,'reason','UNKNOWN'))
        receipt_path.write_text(json.dumps(receipt,indent=2),encoding='utf-8')
        raise RuntimeError('Free-tier Speech request cancelled; no paid fallback attempted')
    del synth,audio
    with wave.open(str(output),'rb') as stream:
        receipt.update(channels=stream.getnchannels(),sample_rate=stream.getframerate(),
                       duration_seconds=stream.getnframes()/stream.getframerate())
    if receipt['channels']!=1 or receipt['sample_rate']!=24000 or receipt['duration_seconds']<=0:
        raise ValueError('Synthesized PCM audio is not valid')
    receipt.update(status='PASS',wav_sha256=sha(output),output_sha256=sha(output))
    receipt_path.write_text(json.dumps(receipt,indent=2),encoding='utf-8')
    return receipt_path


def synthesize_edge(storage,text,label,*,run_id=None):
    """Explicit keyless legacy fallback, never represented as Azure account synthesis."""
    if run_id is not None and not re.fullmatch(r'[A-Za-z0-9_-]{1,48}',run_id):
        raise ValueError('Voice run ID must be a bounded filename-safe identifier')
    pinned=storage.output('cache/python_packages/edge_tts_7_3_1')
    if pinned.is_dir():
        sys.path.insert(0,str(pinned))
    import edge_tts
    digest=hashlib.sha256(text.encode('utf-8')).hexdigest()
    label=re.sub('[^A-Za-z0-9_-]','',label)[:40]
    folder=storage.output('audio/narration');folder.mkdir(parents=True,exist_ok=True)
    output=folder/(label+'_'+digest[:12]+'.edge.wav');receipt_path=output.with_suffix('.receipt.json')
    if output.exists() and receipt_path.exists():
        receipt=json.loads(receipt_path.read_text(encoding='utf-8'))
        if receipt.get('wav_sha256')==sha(output) and receipt.get('text_sha256')==digest:
            return receipt_path
        raise ValueError('Edge cache hash mismatch')
    if output.exists() or not 0<len(text)<=2000:
        raise ValueError('Preserve existing audio or reject oversized request')
    ledger=storage.output('reports/edge_speech_usage'+('_'+run_id if run_id else '')+'.json')
    quota=json.loads(ledger.read_text(encoding='utf-8')) if ledger.exists() else {'max_chars_per_run':5000,'chars_used':0,'calls_used':0}
    limit=1 if run_id else 3
    if quota['calls_used']>=limit or quota['chars_used']+len(text)>5000:
        raise ValueError('Bounded free Edge allowance reached')
    quota['calls_used']+=1;quota['chars_used']+=len(text)
    if run_id:quota.update(run_id=run_id,calls_limit=limit)
    ledger.write_text(json.dumps(quota,indent=2),encoding='utf-8')
    mp3=storage.output('temp')/(label+'_'+digest[:12]+'.edge.mp3')
    async def speak():
        await asyncio.wait_for(edge_tts.Communicate(text,voice='en-ZA-LukeNeural').save(str(mp3)),timeout=75)
    asyncio.run(speak())
    result=subprocess.run([str(ROOT/'ffmpeg.exe'),'-nostdin','-hide_banner','-loglevel','error',
        '-threads','1','-i',str(mp3),'-ac','1','-ar','24000','-c:a','pcm_s16le','-n',str(output)],
        capture_output=True,text=True,timeout=30)
    if result.returncode:
        raise RuntimeError('Free Edge PCM conversion failed')
    with wave.open(str(output),'rb') as stream:
        duration=stream.getnframes()/stream.getframerate()
    receipt={'schema':'klippingsa.narration.v1','status':'PASS','engine':'EdgeTTS','provider':'edge_tts',
             'region':'global','voice':'en-ZA-LukeNeural','text_sha256':digest,'source_text_sha256':digest,
             'wav_sha256':sha(output),'output_sha256':sha(output),'output_path':str(output),
             'network_call_performed':True,'paid_api_calls':False,'text':text,
             'free_tier_authorization_source':'legacy_free_edge_service','quota':quota,
             'edge_request_id':uuid.uuid4().hex,'channels':1,'sample_rate':24000,'duration_seconds':duration}
    receipt_path.write_text(json.dumps(receipt,indent=2),encoding='utf-8')
    return receipt_path


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--text',required=True);parser.add_argument('--label',required=True)
    parser.add_argument('--allow-free-tts',action='store_true')
    parser.add_argument('--provider',choices=['azure','edge'],default='azure')
    parser.add_argument('--run-id',help='Separate bounded one-call Edge revision budget; existing ledgers are preserved')
    args=parser.parse_args()
    if not args.allow_free_tts:
        raise PermissionError('Explicit configured free-tier speech opt-in required')
    storage=Storage().configure_environment()
    if args.run_id and args.provider!='edge':
        raise ValueError('Revision voice budget applies only to explicit free Edge synthesis')
    path=(synthesize_edge(storage,args.text,args.label,run_id=args.run_id) if args.provider=='edge'
          else synthesize(storage,args.text,args.label))
    print(json.dumps({'receipt':str(path),'voice':'en-ZA-LukeNeural','status':'PASS'}))


if __name__=='__main__':
    main()
