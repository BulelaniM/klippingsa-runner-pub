"""Explicit, admission-gated private owner-voice jobs; no preset speaker fallback."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime,timezone

ROOT=Path(__file__).resolve().parents[1]


def gpu_probe():
    import subprocess
    result=subprocess.run(['nvidia-smi','--query-gpu=name,memory.total','--format=csv,noheader,nounits'],capture_output=True,text=True,check=True,timeout=20)
    return {'status':'PASS','observed_gpu':result.stdout.strip()}


def generate_owner(payload):
    import io,zipfile,tempfile,dataclasses
    import torch,soundfile as sf
    import numpy as np
    from qwen_tts import Qwen3TTSModel
    from qwen_tts.inference.qwen3_tts_model import VoiceClonePromptItem
    from faster_whisper import WhisperModel
    from klippingsa_owner_voice import transcript_check
    if payload.get('channel')!='klippingsa' or len(payload['chunks'])>6:
        raise ValueError('Owner voice job channel or work limit invalid')
    if not torch.cuda.is_available():raise RuntimeError('Admitted owner voice GPU unavailable')
    torch.manual_seed(118)
    model=Qwen3TTSModel.from_pretrained('/models/owner',device_map='cuda:0',dtype=torch.float16,attn_implementation='sdpa',local_files_only=True)
    asr=WhisperModel('/models/asr',device='cpu',compute_type='int8',cpu_threads=2,local_files_only=True)
    cache=payload.get('conditioning')
    if cache:
        records=torch.load(io.BytesIO(cache),map_location='cpu',weights_only=True)
        prompts=[VoiceClonePromptItem(**{k:v.to('cuda') if isinstance(v,torch.Tensor) else v for k,v in r.items()}) for r in records]
    else:
        ref,sr=sf.read(io.BytesIO(payload['reference_audio']),dtype='float32')
        prompts=model.create_voice_clone_prompt(ref_audio=(ref,sr),ref_text=payload['reference_text'],x_vector_only_mode=False)
        records=[{k:v.detach().cpu() if isinstance(v,torch.Tensor) else v for k,v in dataclasses.asdict(item).items()} for item in prompts]
        buffer=io.BytesIO();torch.save(records,buffer);cache=buffer.getvalue()
    results=[];files={'conditioning.pt':cache}
    with tempfile.TemporaryDirectory() as folder:
        for row in payload['chunks']:
            if len(row['text'])>450:raise ValueError('Voice chunk exceeds bounded sentence budget')
            attempts=[]
            for attempt in range(2):
                wavs,sr=model.generate_voice_clone(text=row['text'],language='English',voice_clone_prompt=prompts,
                    non_streaming_mode=True,do_sample=attempt>0,max_new_tokens=512)
                audio=np.asarray(wavs[0],dtype=np.float32);audio*=min(1.,.95/max(float(np.max(np.abs(audio))),1e-8))
                path=Path(folder)/(row['id']+'.wav');sf.write(str(path),audio,sr,subtype='PCM_16')
                segments,info=asr.transcribe(str(path),language='en',beam_size=5,vad_filter=True,word_timestamps=True)
                decoded=list(segments)
                observed=' '.join(s.text.strip() for s in decoded)
                check=transcript_check(row['text'],observed);attempts.append(check)
                if check['status']=='PASS':break
            generated=model.create_voice_clone_prompt(ref_audio=(audio,sr),x_vector_only_mode=True)
            cosine=float(torch.nn.functional.cosine_similarity(prompts[0].ref_spk_embedding.float().flatten(),generated[0].ref_spk_embedding.float().flatten(),dim=0).item())
            raw=path.read_bytes();name=row['id']+'.wav';files[name]=raw
            results.append({**row,'file':name,'wav_sha256':hashlib.sha256(raw).hexdigest(),
                'text_sha256':hashlib.sha256(row['text'].encode()).hexdigest(),'duration_seconds':len(audio)/sr,
                'transcript_check':check,'observed_text':observed,'attempts':attempts,
                'words':[{'start':w.start,'end':w.end,'word':w.word,'probability':w.probability} for s in decoded for w in (s.words or [])],
                'speaker_embedding_cosine_diagnostic':cosine,'identity_verified':False,
                'identity_note':'Model-native embedding similarity is diagnostic, not perceptual identity approval'})
    report={'channel':'klippingsa','model':payload['model'],'model_revision':payload['model_revision'],
        'reference_sha256':payload['reference_sha256'],'conditioning_key':payload['conditioning_key'],
        'chunks':results,'status':'PASS' if all(x['transcript_check']['status']=='PASS' for x in results) else 'REVISE',
        'paid_api_calls':False,'private_reference_uploaded_to_public_repository':False}
    buffer=io.BytesIO()
    with zipfile.ZipFile(buffer,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('result.json',json.dumps(report))
        for name,raw in files.items():z.writestr(name,raw)
    return buffer.getvalue()


def generate_owner_to_volume(payload,volume_id):
    """Keep the private binary result on ephemeral storage, avoiding blob egress."""
    import modal
    raw=(generate_chatterbox_samples(payload) if payload.get('engine')=='chatterbox_samples'
         else generate_owner(payload))
    target=Path('/mnt/owner_voice/result.zip')
    target.write_bytes(raw)
    modal.Volume.from_id(volume_id).commit()
    return {'status':'RETURNED','bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}


def generate_chatterbox_samples(payload):
    import io
    import subprocess
    import tempfile
    import zipfile

    import torch
    import torchaudio
    from chatterbox.tts import ChatterboxTTS
    from klippingsa_drama_story import delivery

    if payload['channel'] != 'klippingsa' or len(payload['chunks']) != 3:
        raise ValueError('Exactly three KlippingSA sample lines required')
    torch.manual_seed(118)
    model = ChatterboxTTS.from_local(Path('/models/chatterbox'), device='cuda')
    rows = []
    result = io.BytesIO()
    with tempfile.TemporaryDirectory() as temp, zipfile.ZipFile(result, 'w', zipfile.ZIP_DEFLATED) as archive:
        folder = Path(temp)
        reference = folder / 'reference.wav'
        reference.write_bytes(payload['reference_audio'])
        for chunk in payload['chunks']:
            phrases = delivery(chunk['text'])
            if not 1 <= len(phrases) <= 4 or len(chunk['text']) > 220:
                raise ValueError('Sample exceeds phrase or character limit')
            output = folder / (chunk['id'] + '.wav')
            piece_paths = []
            for index, phrase in enumerate(phrases):
                pcm = model.generate(phrase['text'], audio_prompt_path=str(reference),
                                     exaggeration=phrase['exaggeration'], cfg_weight=.65)
                raw = folder / 'raw.wav'
                piece = folder / f'piece_{index}.wav'
                torchaudio.save(str(raw), pcm.cpu(), model.sr)
                subprocess.run(['ffmpeg','-y','-v','error','-i',str(raw),'-af',
                                f"atempo={phrase['tempo']},adelay={phrase['pause_before_ms']}",
                                str(piece)], check=True, timeout=25)
                piece_paths.append(piece.name)
            playlist = folder / 'pieces.txt'
            playlist.write_text(''.join(f"file '{p}'\n" for p in piece_paths), encoding='utf-8')
            subprocess.run(['ffmpeg','-y','-v','error','-f','concat','-safe','1','-i',
                            str(playlist),'-c:a','pcm_s16le',str(output)], check=True, timeout=25)
            audio = output.read_bytes()
            archive.writestr(output.name, audio)
            rows.append({'id':chunk['id'], 'file':output.name, 'delivery':phrases,
                         'sha256':hashlib.sha256(audio).hexdigest()})
        archive.writestr('result.json', json.dumps({'status':'PASS', 'channel':'klippingsa',
            'scope':'DIAGNOSTIC_SAMPLES', 'model':payload['model'], 'model_revision':payload['model_revision'],
            'reference_sha256':payload['reference_sha256'], 'baseline_exaggeration':.50,
            'identity_verified':False, 'chunks':rows}))
    return result.getvalue()


def main():
    sys.path.insert(0,str(ROOT))
    from klippingsa_story_paths import Storage
    from klippingsa_provider_admission import admit
    from tools.klippingsa_modal_profile import profile_environment,status
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--channel',required=True);parser.add_argument('--billing-snapshot',required=True)
    parser.add_argument('--probe',action='store_true')
    parser.add_argument('--request')
    parser.add_argument('--chatterbox-samples', action='store_true')
    parser.add_argument('--resume',action='store_true',help='Retrieve the checkpointed call; never launch new compute')
    args=parser.parse_args();store=Storage().configure_environment()
    if args.chatterbox_samples and (args.probe or args.resume):
        raise ValueError('Chatterbox samples require a fresh explicit sample request')
    snapshot=json.loads(store.input(args.billing_snapshot).read_text(encoding='utf-8'))
    if args.resume and (args.probe or args.channel!='klippingsa'):raise ValueError('Resume requires an explicit KlippingSA voice request')
    admitted=({'status':'READBACK_ONLY_NO_NEW_COMPUTE','channel':args.channel} if args.resume else
        admit(channel=args.channel,provider='modal',snapshot=snapshot,seconds=30 if args.probe else 600,cpu=1 if args.probe else 4,memory_gib=1 if args.probe else 8,gpu='T4',discovery=args.probe))
    verified=status(verify=True)
    if verified.get('status')!='PASS' or verified.get('workspace')!='klipza5':raise ValueError('Private KlippingSA workspace unavailable')
    _,_,env=profile_environment()
    for key in ('MODAL_TOKEN_ID','MODAL_TOKEN_SECRET'):os.environ.pop(key,None)
    os.environ.update({k:v for k,v in env.items() if k.startswith('MODAL_')})
    import modal
    import shutil
    # Build from immutable D: snapshots while development continues locally.
    code_snapshot=store.output('cache/owner_voice_code/'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
    code_snapshot.mkdir(parents=True,exist_ok=False)
    for source,target in ((ROOT/'klippingsa_owner_voice.py','owner.py'),(ROOT/'tools/__init__.py','init.py'),(Path(__file__).resolve(),'worker.py')):
        shutil.copy2(source,code_snapshot/target)
    # External-drive timestamps may round forward by two seconds (exFAT).
    # Let immutable snapshots settle before Modal's modification-time check.
    import time
    time.sleep(3)
    image=modal.Image.debian_slim(python_version='3.11')
    payload=None
    if not args.probe:
        if not args.request:raise ValueError('Explicit owner voice generation request required')
        probe=json.loads(store.input('reports/owner_phase/provider_gpu_probe.json').read_text(encoding='utf-8'))
        if probe.get('status')!='PASS' or '15360' not in probe.get('observed_gpu',''):
            raise ValueError('Primary model needs a verified 15GB T4 admission probe')
        request=json.loads(store.input(args.request).read_text(encoding='utf-8'))
        if request.get('channel')!='klippingsa':raise ValueError('Voice request channel mismatch')
        import re
        ids=[row['id'] for row in request['chunks']]
        if len(set(ids))!=len(ids) or not ids or any(not re.fullmatch(r'[a-z][a-z0-9_]{0,39}',i) for i in ids):
            raise ValueError('Bounded unique voice chunk identifiers required')
        ref=json.loads(store.input(request['reference_manifest']).read_text(encoding='utf-8'))
        lock=json.loads(store.input('reports/owner_phase/qwen_model_lock.json').read_text(encoding='utf-8'))
        key=hashlib.sha256((ref['conditioning_audio_sha256']+ref['reference_text_sha256']+lock['revision']+lock['qwen_tts_version']).encode()).hexdigest()
        cache_path=store.output('private/owner_voice/conditioning/'+key+'.pt')
        reference_bytes=store.input(ref['conditioning_audio_path']).read_bytes()
        if hashlib.sha256(reference_bytes).hexdigest()!=ref['conditioning_audio_sha256']:
            raise ValueError('Private reference audio changed since preparation')
        payload={**request,'model':lock['model'],'model_revision':lock['revision'],'reference_sha256':ref['source_sha256'],
            'reference_audio':reference_bytes,'reference_text':ref['reference_text'],
            'conditioning_key':key,'conditioning':cache_path.read_bytes() if cache_path.exists() else None}
        image=image.apt_install('ffmpeg','sox','libsndfile1','libgomp1')
        if args.chatterbox_samples:
            from tools.modal_chatterbox_offload import MODEL_REPO, MODEL_REVISION
            if len(ids)!=3 or request['reference_manifest']!='private/owner_voice/active_reference.json':
                raise ValueError('Require three samples and the active owner reference')
            payload.update(engine='chatterbox_samples', model=MODEL_REPO,
                           model_revision=MODEL_REVISION, conditioning=None)
            image=image.pip_install('chatterbox-tts==0.1.7','torch==2.6.0','torchaudio==2.6.0',
                                    'transformers==5.2.0','diffusers==0.29.0','numpy==1.26.4')
            image=image.run_commands("python -c \"from huggingface_hub import snapshot_download; snapshot_download('"
                +MODEL_REPO+"',revision='"+MODEL_REVISION+"',local_dir='/models/chatterbox',"
                "allow_patterns=['ve.safetensors','t3_cfg.safetensors','s3gen.safetensors','tokenizer.json','conds.pt'])\"")
            image=image.add_local_file(str(ROOT/'klippingsa_drama_story.py'),'/root/klippingsa_drama_story.py',copy=True)
        else:
            image=image.pip_install('torch==2.8.0','torchaudio==2.8.0','qwen-tts==0.1.1','faster-whisper==1.2.1')
            image=image.run_commands("python -c \"from huggingface_hub import snapshot_download; snapshot_download('"+lock['model']+"',revision='"+lock['revision']+"',local_dir='/models/owner')\"")
            for name in ('model.bin','config.json','tokenizer.json','vocabulary.txt'):
                image=image.add_local_file(str(store.input('cache/models/faster-whisper-base/'+name)),'/models/asr/'+name,copy=True)
            image=image.add_local_file(str(code_snapshot/'owner.py'),'/root/klippingsa_owner_voice.py',copy=True)
    image=image.add_local_file(str(code_snapshot/'init.py'),'/root/tools/__init__.py',copy=True)
    image=image.add_local_file(str(code_snapshot/'worker.py'),'/root/tools/klippingsa_owner_modal.py',copy=True)
    app=modal.App('klippingsa-owner-hardware-admission' if args.probe else 'klippingsa-private-qwen-owner-voice',include_source=False)
    remote=app.function(image=image,gpu='T4',cpu=(1 if args.probe else 4,1 if args.probe else 4),memory=(1024 if args.probe else 8192,1024 if args.probe else 8192),timeout=30 if args.probe else 600,retries=0,
        max_containers=1,scaledown_window=2,block_network=True,include_source=False,serialized=True)(gpu_probe if args.probe else generate_owner_to_volume)
    output=store.output('reports/owner_phase/provider_gpu_probe.json' if args.probe else
                        'private/owner_voice/chatterbox_samples_checkpoint.json' if args.chatterbox_samples else
                        'private/owner_voice/generation_checkpoint.json');output.parent.mkdir(parents=True,exist_ok=True)
    record={'channel':args.channel,'admission':admitted,'observed_at_utc':datetime.now(timezone.utc).isoformat()}
    if args.resume:
        record=json.loads(output.read_text(encoding='utf-8'))
        if record.get('channel')!=args.channel or not record.get('call_id'):raise ValueError('No channel-bound call to resume')
        record['readback_only_resume']=True
    try:
        import contextlib
        with (contextlib.nullcontext() if args.resume else app.run()), (modal.Volume.ephemeral() if not args.probe and not args.resume else contextlib.nullcontext()) as volume:
            call=modal.FunctionCall.from_id(record['call_id']) if args.resume else (remote.spawn() if args.probe else remote.with_options(volumes={'/mnt/owner_voice':volume}).spawn(payload,volume.object_id))
            record['status']='RUNNING'
            if not args.resume:record['call_id']=call.object_id
            if not args.resume:
                record['app_id']=app.app_id
                if volume is not None:record['ephemeral_volume_id']=volume.object_id
            output.write_text(json.dumps(record,indent=2),encoding='utf-8')
            result=call.get(timeout=90 if args.probe else 630)
            if args.probe:record.update(result)
            else:
                if isinstance(result,dict) and result.get('status')=='RETURNED':
                    returned=result
                    if returned['bytes']>100_000_000:raise ValueError('Private voice result exceeds readback budget')
                    if volume is None:
                        volume=modal.Volume.from_id(record['ephemeral_volume_id'])
                    chunks=[];total=0
                    for part in volume.read_file('result.zip'):
                        total+=len(part)
                        if total>returned['bytes']:raise ValueError('Private voice readback exceeded declared size')
                        chunks.append(part)
                    result=b''.join(chunks)
                    if len(result)!=returned['bytes'] or hashlib.sha256(result).hexdigest()!=returned['sha256']:
                        raise ValueError('Private voice volume readback hash mismatch')
                import io,zipfile
                call_key=hashlib.sha256(record['call_id'].encode()).hexdigest()[:16]
                folder=store.output(('private/owner_voice/chatterbox_samples/' if args.chatterbox_samples else
                                     'private/owner_voice/generated/'+key+'/')+call_key)
                folder.mkdir(parents=True,exist_ok=True)
                with zipfile.ZipFile(io.BytesIO(result)) as z:
                    expected={'result.json'}|{i+'.wav' for i in ids}
                    if not args.chatterbox_samples:expected.add('conditioning.pt')
                    if set(z.namelist())!=expected or len(z.namelist())!=len(expected) or sum(i.file_size for i in z.infolist())>100_000_000:
                        raise ValueError('Unexpected or oversized voice readback archive')
                    for name in z.namelist():
                        target=folder/name;raw=z.read(name)
                        if target.exists() and target.read_bytes()!=raw:raise ValueError('Immutable voice result changed on resume')
                        if not target.exists():target.write_bytes(raw)
                if not args.chatterbox_samples:
                    cache_path.parent.mkdir(parents=True,exist_ok=True);cache_path.write_bytes((folder/'conditioning.pt').read_bytes())
                generated=json.loads((folder/'result.json').read_text(encoding='utf-8'))
                record.update(status=generated['status'],result_manifest=str(folder/'result.json'))
    except Exception as exc:
        record.update(status='BLOCK',reason=type(exc).__name__+': '+str(exc)[:350])
    output.write_text(json.dumps(record,indent=2),encoding='utf-8');print(json.dumps(record))
    return 0 if record['status']=='PASS' else 3


if __name__=='__main__':raise SystemExit(main())
