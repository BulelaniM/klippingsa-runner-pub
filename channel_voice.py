"""Explicit local channel voices; never inherit a different channel's voice."""
import importlib.util
import os
import pathlib
import re
import subprocess
import sys
import hashlib
import json
from newsroom.common import file_sha,scoped,digest


def readiness(root,profile,*,verified_cache=None):
    """Inspect pinned local prerequisites without loading a model or synthesizing."""
    issues=[];checked=[]
    if not isinstance(profile,dict) or not profile.get('tts_order'):
        return {'status':'HOLD','issues':['CHANNEL_SPECIFIC_VOICE_PROFILE_REQUIRED'],'synthesis_performed':False}
    for engine in profile['tts_order']:
        spec=profile.get('engines',{}).get(engine,{})
        try:
            if engine=='piper':
                model=artifact(root,spec,'model_path');config=artifact(root,spec,'config_path')
                if config!=pathlib.Path(str(model)+'.json'):raise ValueError('PIPER_MODEL_CONFIG_PAIR_REQUIRED')
                if importlib.util.find_spec('piper') is None:raise ValueError('LOCAL_PIPER_RUNTIME_MISSING')
            elif engine=='chatterbox':
                artifact(root,spec,'reference_audio')
                if spec.get('reference_permission_verified') is not True:raise ValueError('VOICE_REFERENCE_PERMISSION_REQUIRED')
                if spec.get('execution') == 'local_cpu_frozen':
                    from channel_chatterbox import profile_for_channel
                    frozen = profile_for_channel(spec.get('channel'))
                    if (spec.get('reference_audio_sha256') != frozen['reference_sha256']
                            or spec.get('voice_settings') != frozen['voice_settings']):
                        raise ValueError('FROZEN_CHATTERBOX_PROFILE_MISMATCH')
                chatterbox_cache(root,spec,verified_cache=verified_cache)
                if not spec.get('python_executable'):raise ValueError('LOCAL_CHATTERBOX_WORKER_RUNTIME_NOT_EXERCISED')
                executable=pathlib.Path(spec['python_executable']).resolve()
                if file_sha(executable)!=spec.get('python_executable_sha256'):raise ValueError('CHATTERBOX_PYTHON_PIN_CHANGED')
                doctor=json.loads(artifact(root,spec,'runtime_record').read_text())
                if doctor.get('status')!='PASS' or doctor.get('chatterbox_module_available') is not True:
                    raise ValueError('EXISTING_CHATTERBOX_RUNTIME_DOCTOR_REQUIRED')
                if spec.get('execution')=='runpod':
                    remote=json.loads(artifact(root,spec,'remote_runtime_record').read_text())
                    from cloud_production.runpod_v2 import approved_pod
                    if remote.get('pod_id')!=approved_pod(root):
                        latest=pathlib.Path(root)/'work/cloud_production/runtime_profile.json'
                        remote=json.loads(latest.read_text()) if latest.is_file() else {}
                        if remote.get('profile_sha256')!=spec.get('model_profile_sha256'):raise ValueError('NEW_POD_MODEL_PROFILE_UNVERIFIED')
                    if remote.get('status')!='VERIFIED_LIVE' or remote.get('pod_id')!=approved_pod(root):
                        raise ValueError('EXISTING_RUNPOD_CHATTERBOX_NOT_YET_VERIFIED')
            elif engine=='kokoro':
                kokoro_artifacts(root,spec)
                if importlib.util.find_spec('kokoro') is None:raise ValueError('LOCAL_KOKORO_RUNTIME_MISSING')
            else:raise ValueError('CHANNEL_VOICE_ENGINE_NOT_IMPLEMENTED')
            checked.append(engine)
        except (ValueError,KeyError,OSError,ImportError) as exc:
            issues.append(engine+':'+(str(exc) if isinstance(exc,ValueError) else type(exc).__name__))
    return {'status':'HOLD' if issues or not checked else 'PREREQUISITES_VERIFIED_ONLY',
            'issues':issues,'checked_engines':checked,'synthesis_performed':False,'live_voice_verified':False}


def chatterbox_cache(root,spec,*,verified_cache=None):
    """Use the already populated HF cache; never install/copy model weights."""
    if spec.get('snapshot_path'):
        cache=pathlib.Path(spec['model_cache']).resolve();snapshot=pathlib.Path(spec['snapshot_path']).resolve()
        anchor=(pathlib.Path.home()/'.cache/huggingface').resolve()
        try:cache.relative_to(pathlib.Path(root).resolve())
        except ValueError:cache.relative_to(anchor)
        snapshot.relative_to(cache/'hub/models--ResembleAI--chatterbox/snapshots')
    else:cache=scoped(root,spec['model_cache']);snapshot=cache
    def inventory():
        rows=[]
        for path in sorted(p for p in snapshot.rglob('*') if p.is_file()):
            stat=path.stat()
            # Windows can report an unchanged timestamp for a rapid,
            # same-size rewrite. Sample the content before trusting the
            # cached full-file digest on the next readiness check.
            with path.open('rb') as handle:
                sample=hashlib.sha256()
                for offset in (0,max(0,stat.st_size//2-2048),max(0,stat.st_size-4096)):
                    handle.seek(offset)
                    sample.update(handle.read(4096))
            rows.append((path.relative_to(snapshot).as_posix(),stat.st_dev,stat.st_ino,
                         stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns,sample.hexdigest()))
        return tuple(rows)
    signature=inventory()
    cache_key=(str(snapshot),json.dumps(spec.get('cache_sha256'),sort_keys=True))
    if verified_cache is not None and verified_cache.get(cache_key)==signature and signature:
        return cache
    hashes={name:file_sha(snapshot/name) for name,*_ in signature}
    if not hashes or hashes!=spec.get('cache_sha256'):raise ValueError('PINNED_LOCAL_CHATTERBOX_CACHE_REQUIRED')
    if inventory()!=signature:raise ValueError('CHATTERBOX_CACHE_CHANGED_DURING_HASH')
    if verified_cache is not None:verified_cache[cache_key]=signature
    return cache


def artifact(root,spec,key):
    path=scoped(root,spec[key])
    if not path.is_file() or file_sha(path)!=spec.get(key+'_sha256'):
        raise ValueError('PINNED_LOCAL_VOICE_ARTIFACT_REQUIRED:'+key)
    return path


def kokoro_artifacts(root,spec):
    """Verify the already cached Apache-2.0 Kokoro model and approved voice."""
    cache=pathlib.Path(spec.get('model_cache','')).resolve()
    expected_cache=(pathlib.Path.home()/'.cache'/'huggingface').resolve()
    if cache!=expected_cache:raise ValueError('KOKORO_CACHE_PATH_NOT_APPROVED')
    snapshot=pathlib.Path(spec.get('snapshot_path','')).resolve()
    snapshot.relative_to(cache/'hub'/'models--hexgrad--Kokoro-82M'/'snapshots')
    revision=spec.get('snapshot_revision')
    if not revision or snapshot.name!=revision:raise ValueError('KOKORO_SNAPSHOT_REVISION_MISMATCH')
    ref=cache/'hub'/'models--hexgrad--Kokoro-82M'/'refs'/'main'
    if not ref.is_file() or ref.read_text(encoding='utf-8').strip()!=revision:
        raise ValueError('KOKORO_OFFLINE_REF_MISMATCH')
    paths={'model_path':snapshot/'kokoro-v1_0.pth','config_path':snapshot/'config.json',
           'voice_path':snapshot/'voices'/(str(spec.get('voice_id',''))+'.pt')}
    for key,path in paths.items():
        if not path.is_file() or file_sha(path)!=spec.get(key+'_sha256'):
            raise ValueError('PINNED_LOCAL_KOKORO_ARTIFACT_REQUIRED:'+key)
    license_path=artifact(root,spec,'license_record')
    license_record=json.loads(license_path.read_text(encoding='utf-8'))
    if (license_record.get('voice_id')!=spec.get('voice_id') or
            license_record.get('owner_approved_channel')!=spec.get('owner_approved_channel') or
            license_record.get('license')!='Apache-2.0' or
            license_record.get('commercial_use_compatible') is not True or
            license_record.get('model_sha256')!=spec.get('model_path_sha256')):
        raise ValueError('KOKORO_VOICE_APPROVAL_OR_LICENSE_MISMATCH')
    return {**paths,'cache':cache,'snapshot':snapshot,'license':license_path}


_KOKORO_PIPELINES={}

def _kokoro_synthesize(root,text,out,spec,profile_sha256):
    paths=kokoro_artifacts(root,spec)
    key=(str(paths['snapshot']),spec['model_path_sha256'],spec['voice_id'])
    pipeline=_KOKORO_PIPELINES.get(key)
    if pipeline is None:
        from kokoro import KPipeline
        pipeline=KPipeline(lang_code=spec.get('lang_code','a'),repo_id=spec.get('repo_id','hexgrad/Kokoro-82M'),device='cpu')
        _KOKORO_PIPELINES[key]=pipeline
    names=('HF_HOME','HF_HUB_CACHE','HF_HUB_OFFLINE','TRANSFORMERS_OFFLINE')
    before={name:os.environ.get(name) for name in names}
    os.environ.update({'HF_HOME':str(paths['cache']),'HF_HUB_CACHE':str(paths['cache']/'hub'),
                       'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1'})
    try:
        import numpy as np
        import soundfile as sf
        sample_rate=int(spec.get('sample_rate',24000));pause=float(spec.get('sentence_pause_seconds',0.22))
        if not 16000<=sample_rate<=48000 or not 0.1<=pause<=0.6:raise ValueError('KOKORO_AUDIO_PROFILE_INVALID')
        pieces=[]
        for _,_,audio in pipeline(text,voice=spec['voice_id'],speed=float(spec.get('speed',1.0)),
                                  split_pattern=r'(?<=[.!?])\s+'):
            part=np.asarray(audio,dtype=np.float32).reshape(-1)
            if part.size<sample_rate//5 or not np.isfinite(part).all():raise ValueError('KOKORO_SENTENCE_AUDIO_INVALID')
            if np.max(np.abs(part))>=1.0:raise ValueError('KOKORO_SENTENCE_CLIPPING')
            pieces.append(part)
        if not pieces:raise ValueError('KOKORO_NO_SENTENCE_AUDIO')
        silence=np.zeros(round(sample_rate*pause),dtype=np.float32)
        wav=np.concatenate([v for i,piece in enumerate(pieces) for v in ((piece,silence) if i<len(pieces)-1 else (piece,))])
        out.parent.mkdir(parents=True,exist_ok=True)
        sf.write(out,wav,sample_rate,subtype='PCM_16')
        if not out.is_file() or out.stat().st_size<1000:raise ValueError('KOKORO_WAV_WRITE_FAILED')
        receipt=out.with_suffix(out.suffix+'.receipt.json')
        from newsroom.common import write_json
        write_json(receipt,{'status':'PASS','engine':'Kokoro','voice_id':spec['voice_id'],
            'channel':spec['owner_approved_channel'],'license_record':str(paths['license'].relative_to(root)),
            'voice_profile_sha256':profile_sha256,
            'license_record_sha256':file_sha(paths['license']),'model_sha256':spec['model_path_sha256'],
            'voice_model_sha256':spec['voice_path_sha256'],'snapshot_revision':spec['snapshot_revision'],
            'source_text_sha256':hashlib.sha256(text.encode('utf-8')).hexdigest(),
            'sentence_chunks':len(pieces),'pause_seconds_between_chunks':pause,
            'sample_rate':sample_rate,'duration_seconds':len(wav)/sample_rate,
            'peak':float(np.max(np.abs(wav))),'output_path':str(out.relative_to(root)),
            'sha256':file_sha(out),'network':'offline'})
        episode=os.environ.get('SA_VIRAL_BOT_ACTIVE_EPISODE_ID','')
        if re.fullmatch(r'[0-9a-f]{32}',episode) and os.environ.get('SA_VIRAL_BOT_LOCAL_PRODUCTION')=='1':
            log_path=scoped(root,'work/autonomous/'+episode+'/local_voice_receipts.jsonl')
            log_path.parent.mkdir(parents=True,exist_ok=True)
            row={'receipt_path':str(receipt.relative_to(root)),'receipt_sha256':file_sha(receipt),
                 'source_text_sha256':hashlib.sha256(text.encode('utf-8')).hexdigest(),
                 'output_path':str(out.relative_to(root)),'output_sha256':file_sha(out),'engine':'Kokoro'}
            existing=[]
            if log_path.is_file():
                for line in log_path.read_text(encoding='utf-8').splitlines():
                    try:existing.append(json.loads(line))
                    except ValueError:continue
            existing=[r for r in existing if r.get('source_text_sha256')!=row['source_text_sha256']]
            existing.append(row)
            log_path.write_text(''.join(json.dumps(r,sort_keys=True)+'\n' for r in existing),encoding='utf-8')
    finally:
        for name,value in before.items():
            if value is None:os.environ.pop(name,None)
            else:os.environ[name]=value


def synthesize(root,text,base,profile):
    """Only explicitly pinned Piper/Chatterbox configurations are supported.

    Call under the existing TTS lock. No package/model installation or network
    fallback is available. Missing local prerequisites fail before synthesis.
    """
    from narration_pronunciation import spoken_currency
    text=spoken_currency(text)
    root=pathlib.Path(root);out=scoped(root,str(base)+'.wav')
    for engine in profile['tts_order']:
        spec=profile.get('engines',{}).get(engine,{})
        if engine=='piper':
            model=artifact(root,spec,'model_path')
            config=artifact(root,spec,'config_path')
            if config!=pathlib.Path(str(model)+'.json'):raise ValueError('PIPER_MODEL_CONFIG_PAIR_REQUIRED')
            # An explicit model path prevents the legacy voice downloader path.
            result=subprocess.run([sys.executable,'-m','piper','-m',str(model),'-f',str(out),'--',text],
                                  cwd=root,capture_output=True,text=True,timeout=1200)
            ok=result.returncode==0
        elif engine=='kokoro':
            _kokoro_synthesize(root,text,out,spec,digest(profile))
            ok=out.is_file()
        elif engine=='chatterbox':
            reference=artifact(root,spec,'reference_audio')
            if spec.get('reference_permission_verified') is not True:raise ValueError('VOICE_REFERENCE_PERMISSION_REQUIRED')
            if spec.get('execution')=='runpod':
                from cloud_production.narration_cache import retrieve
                return retrieve(root,text,out,spec)
            if spec.get('execution') == 'local_cpu_frozen':
                from channel_chatterbox import profile_for_channel, synthesize as frozen_synthesis
                frozen = profile_for_channel(spec.get('channel'))
                if (file_sha(reference) != frozen['reference_sha256']
                        or spec.get('voice_settings') != frozen['voice_settings']):
                    raise ValueError('FROZEN_CHATTERBOX_PROFILE_MISMATCH')
                import shutil
                import uuid
                import wave
                from sources.story_identity import sentences
                text_sha = hashlib.sha256(text.encode('utf-8')).hexdigest()
                profile_sha = digest(profile)

                def cached_part(part):
                    part_sha = hashlib.sha256(part.encode('utf-8')).hexdigest()
                    key = digest([frozen['channel'], profile_sha, part_sha])
                    audio = scoped(root, 'work/frozen_narration_cache/' + key + '.wav')
                    audio.parent.mkdir(parents=True, exist_ok=True)
                    receipt = pathlib.Path(str(audio) + '.chatterbox.json')
                    if not (audio.is_file() and receipt.is_file()):
                        frozen_synthesis(root, part, audio.with_suffix(''), frozen['channel'])
                    proof = json.loads(receipt.read_text(encoding='utf-8'))
                    if (proof.get('status') != 'PASS' or proof.get('output_sha256') != file_sha(audio)
                            or proof.get('channel') != frozen['channel'] or proof.get('source_text_sha256') != part_sha
                            or proof.get('reference_sha256') != frozen['reference_sha256']
                            or proof.get('voice_settings') != frozen['voice_settings']):
                        raise ValueError('FROZEN_CHATTERBOX_RECEIPT_INVALID')
                    return audio, proof

                parts = sentences(text)
                if len(parts) < 2 or ' '.join(parts) != text:
                    parts = [text]
                cached = [cached_part(part) for part in parts]
                temporary = out.with_name(out.name + '.' + uuid.uuid4().hex + '.tmp')
                try:
                    if len(cached) == 1:
                        audio, proof = cached[0]
                        shutil.copyfile(audio, temporary)
                        if file_sha(temporary) != proof['output_sha256']:
                            raise ValueError('FROZEN_CHATTERBOX_CACHE_COPY_MISMATCH')
                        duration = proof['duration_seconds']
                    else:
                        params = None
                        frames = 0
                        with wave.open(str(temporary), 'wb') as destination:
                            for audio, _ in cached:
                                with wave.open(str(audio), 'rb') as source:
                                    current = (source.getnchannels(), source.getsampwidth(), source.getframerate())
                                    if params is None:
                                        params = current
                                        destination.setnchannels(params[0])
                                        destination.setsampwidth(params[1])
                                        destination.setframerate(params[2])
                                    elif current != params:
                                        raise ValueError('FROZEN_CHATTERBOX_AUDIO_FORMAT_MISMATCH')
                                    else:
                                        gap = round(params[2] * .09)
                                        destination.writeframes(bytes(gap * params[0] * params[1]))
                                        frames += gap
                                    frames += source.getnframes()
                                    destination.writeframes(source.readframes(source.getnframes()))
                        duration = frames / params[2]
                    os.replace(temporary, out)
                finally:
                    temporary.unlink(missing_ok=True)
                from newsroom.common import write_json
                receipt_file = pathlib.Path(str(out) + '.receipt.json')
                write_json(receipt_file, {
                    'status': 'PASS', 'engine': 'Chatterbox', 'network': 'offline',
                    'voice_profile_sha256': profile_sha, 'source_text_sha256': text_sha,
                    'output_path': out.relative_to(root).as_posix(), 'sha256': file_sha(out),
                    'duration_seconds': duration, 'sentence_chunks': len(cached),
                    'source_audio_sha256': [proof['output_sha256'] for _, proof in cached],
                })
                episode = os.environ.get('SA_VIRAL_BOT_ACTIVE_EPISODE_ID', '')
                if re.fullmatch(r'[0-9a-f]{32}', episode) and os.environ.get('SA_VIRAL_BOT_LOCAL_PRODUCTION') == '1':
                    log_path = scoped(root, 'work/autonomous/' + episode + '/local_voice_receipts.jsonl')
                    log_path.parent.mkdir(parents=True, exist_ok=True)
                    row = {
                        'receipt_path': str(receipt_file.relative_to(root)),
                        'receipt_sha256': file_sha(receipt_file),
                        'source_text_sha256': hashlib.sha256(text.encode('utf-8')).hexdigest(),
                        'output_path': str(out.relative_to(root)),
                        'output_sha256': file_sha(out),
                        'engine': 'Chatterbox',
                    }
                    existing = []
                    if log_path.is_file():
                        for line in log_path.read_text(encoding='utf-8').splitlines():
                            try: existing.append(json.loads(line))
                            except ValueError: continue
                    existing = [r for r in existing if r.get('source_text_sha256') != row['source_text_sha256']]
                    existing.append(row)
                    log_path.write_text(''.join(json.dumps(r, sort_keys=True) + '\n' for r in existing), encoding='utf-8')
                return out
            cache=chatterbox_cache(root,spec)
            adapter=root/'work/experiments/plan_v3_editing_director/channel_director_v2_prevoice_phase5/bot_adapter.py'
            module_spec=importlib.util.spec_from_file_location('_branded_local_chatterbox',adapter)
            module=importlib.util.module_from_spec(module_spec);module_spec.loader.exec_module(module)
            executable=pathlib.Path(spec.get('python_executable') or os.environ.get('CHANNEL_DIRECTOR_CHATTERBOX_PYTHON') or module.DEFAULT_PYTHON)
            if spec.get('python_executable_sha256') and file_sha(executable)!=spec['python_executable_sha256']:
                raise ValueError('CHATTERBOX_PYTHON_PIN_CHANGED')
            client=module.ChatterboxWorkerClient(executable,module.WORKER_SCRIPT,module.STDERR_LOG)
            values={'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','HF_HOME':str(cache),
                    'CHANNEL_DIRECTOR_CHATTERBOX_MODEL_CACHE':str(cache)}
            previous={key:os.environ.get(key) for key in values}
            try:
                os.environ.update(values)
                kwargs={'voice_settings':spec['voice_settings']} if spec.get('voice_settings') else {}
                response=client.request(text,out,reference_audio=reference,**kwargs)
                ok=response.get('ok') is True
            finally:
                client.close()
                for key,value in previous.items():
                    if value is None:os.environ.pop(key,None)
                    else:os.environ[key]=value
        else:raise ValueError('CHANNEL_VOICE_ENGINE_NOT_IMPLEMENTED:'+str(engine))
        if ok and out.is_file() and out.stat().st_size>1000:return out
        out.unlink(missing_ok=True)
    raise RuntimeError('CHANNEL_LOCAL_VOICE_FAILED_NO_FOREIGN_FALLBACK')
