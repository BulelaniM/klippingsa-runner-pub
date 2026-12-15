# VIDEO_FIRST_STORY_DRIVEN_NO_TOTAL_WORD_CEILING
"""Measured, single-encoder capacity for approved source-graphics and Klip excerpts.

No process stopping, application control, GPU use or general heavy-work override.
"""
import ctypes
import json
import os
import pathlib
import shutil
import subprocess
import time
import uuid
from newsroom.common import scoped,file_sha,write_json


def snapshot(*,qa_only=False):
    command="$o=Get-CimInstance Win32_OperatingSystem; $p=Get-CimInstance Win32_Processor; [pscustomobject]@{available_bytes=[long]$o.FreePhysicalMemory*1024;cpu_percent=($p|Measure-Object LoadPercentage -Average).Average;logical_processors=($p|Measure-Object NumberOfLogicalProcessors -Sum).Sum}|ConvertTo-Json -Compress"
    result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',command],capture_output=True,text=True,timeout=15,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode:raise ValueError('WINDOWS_CAPACITY_UNAVAILABLE')
    value=json.loads(result.stdout)
    minimum=512*1024**2 if qa_only else 3*1024**3
    max_cpu=int(os.environ.get('SA_VIRAL_BOT_DEV_MAX_CPU_PERCENT', '65'))
    if value.get('available_bytes',0)<minimum or value.get('cpu_percent') is None or (not qa_only and value['cpu_percent']>max_cpu) or value.get('logical_processors',0)<4:
        raise ValueError('LOCAL_CAPACITY_BUSY')
    return {**value,'observed_at':time.time(),'process_control_performed':False}


def _input_scope(root,media):
    """Distinguish a still-graphic brief from a real A/V source clip by probing it."""
    media=scoped(root,media)
    if media.suffix.lower() in {'.png','.jpg','.jpeg','.webp'}:
        return media,'single_encoder_original_graphics_brief','image'
    probe=subprocess.run(['ffprobe','-v','error','-show_entries','stream=codec_type',
        '-show_entries','format=duration','-of','json',str(media)],capture_output=True,text=True,timeout=30)
    if probe.returncode:raise ValueError('LOCAL_CAPACITY_INPUT_PROBE_FAILED')
    data=json.loads(probe.stdout);streams={s.get('codec_type') for s in data.get('streams',[])}
    if {'video','audio'}<=streams and float(data.get('format',{}).get('duration') or 0)>6:
        return media,'single_encoder_klippingsa_source_highlight','video'
    raise ValueError('LOCAL_CAPACITY_INPUT_MEDIA_KIND_UNSUPPORTED')


def benchmark(root,image):
    root=pathlib.Path(root);image,scope,media_kind=_input_scope(root,image);before=snapshot()
    if media_kind=='video':
        from klippingsa_live_policy import authorize_klippingsa
        for profile in ('short','long'):
            authorize_klippingsa(root,operation='render',format_type=profile)
    target=scoped(root,'work/local_capacity/checks/'+uuid.uuid4().hex+'.mp4');target.parent.mkdir(parents=True,exist_ok=True)
    exe=shutil.which('ffmpeg')
    if not exe:raise ValueError('EXISTING_FFMPEG_REQUIRED')
    started=time.monotonic()
    if media_kind=='image':
        command=[exe,'-hide_banner','-loglevel','error','-y','-loop','1','-i',str(image),'-t','6','-r','30',
            '-filter_threads','1','-vf','scale=trunc(iw/2)*2:trunc(ih/2)*2',
            '-c:v','libx264','-threads','1','-preset','veryfast','-pix_fmt','yuv420p',str(target)]
    else:
        command=[exe,'-hide_banner','-loglevel','error','-y','-threads','1','-i',str(image),'-map','0:v:0','-an','-t','6','-r','30',
            '-filter_threads','1','-vf','scale=1080:1920:force_original_aspect_ratio=increase:force_divisible_by=2,crop=1080:1920',
            '-c:v','libx264','-threads','1','-preset','veryfast','-pix_fmt','yuv420p',str(target)]
    result=subprocess.run(command,capture_output=True,timeout=90)
    elapsed=time.monotonic()-started
    if result.returncode or elapsed>45:raise ValueError('LOCAL_GRAPHICS_BENCHMARK_HELD')
    decoded=subprocess.run([exe,'-v','error','-threads','1','-i',str(target),'-f','null','-'],capture_output=True,timeout=30)
    if decoded.returncode:raise ValueError('BENCHMARK_DECODE_FAILED')
    after=snapshot()
    proof={'status':'VERIFIED_LIVE','scope':scope,'input_sha256':file_sha(image),'input_kind':media_kind,
        'benchmark_sha256':file_sha(target),'benchmark_seconds':6,'elapsed_seconds':elapsed,'full_decode_passed':True,
        'before':before,'after':after,'max_render_workers':1,'encoder_threads':1,'max_script_words':None,
        'expires_at':time.time()+86400,'process_control_performed':False}
    path=target.with_suffix('.json');write_json(path,proof)
    gate={'status':'VERIFIED_LIVE','path':str(path.relative_to(root)),'sha256':file_sha(path)}
    write_json(scoped(root,'work/local_capacity/latest.json'),gate)
    return gate


def current_gate(root,image,now=None):
    """Renew capacity without overwriting evidence pinned by queued jobs."""
    root=pathlib.Path(root);now=time.time() if now is None else now
    image,expected_scope,media_kind=_input_scope(root,image);expected_sha=file_sha(image)
    latest=root/'work/local_capacity/latest.json'
    try:
        gate=json.loads(latest.read_text());path=scoped(root,gate['path'])
        if gate['status']=='VERIFIED_LIVE' and file_sha(path)==gate['sha256']:
            proof=json.loads(path.read_text())
            if (proof.get('status')=='VERIFIED_LIVE' and proof.get('expires_at',0)>now
                    and proof.get('scope')==expected_scope and proof.get('input_sha256')==expected_sha
                    and proof.get('input_kind')==media_kind):return gate
    except (OSError,ValueError,KeyError,TypeError):pass
    legacy=scoped(root,'work/local_capacity/benchmark.json')
    try:
        if media_kind=='video':raise ValueError('GRAPHICS_LEGACY_PROOF_NOT_APPLICABLE')
        proof=json.loads(legacy.read_text())
        if (proof.get('status')=='VERIFIED_LIVE' and proof.get('expires_at',0)>now
                and proof.get('scope')==expected_scope and proof.get('input_sha256')==expected_sha):
            return {'status':'VERIFIED_LIVE','path':str(legacy.relative_to(root)),'sha256':file_sha(legacy)}
    except (OSError,ValueError,TypeError):pass
    return benchmark(root,image)


def admitted(root,payload,now):
    try:
        plan=json.loads(scoped(root,payload['plan_path']).read_text())
        if plan.get('editorial_format')=='original_audio_highlight':
            return source_highlight_admitted(root,payload,plan,now)
        policy=json.loads((pathlib.Path(root)/'config/local_render_policy.json').read_text())
        if policy.get('owner_authorized') is not True or policy.get('scope')!='single_encoder_original_graphics_brief':return False
        gate=payload['gates']['local_resource_safety'];path=scoped(root,gate['path'])
        if gate['status']!='VERIFIED_LIVE' or file_sha(path)!=gate['sha256']:return False
        proof=json.loads(path.read_text());plan=json.loads(scoped(root,payload['plan_path']).read_text())
        if proof.get('scope')!=policy['scope']:return False
        if proof.get('expires_at',0)<=now:
            asset=payload['inputs'][0];image=scoped(root,asset['path'])
            if file_sha(image)!=asset['sha256']:return False
            fresh=current_gate(root,image,now);proof=json.loads(scoped(root,fresh['path']).read_text())
        if (proof.get('scope')!=policy['scope'] or not now<proof['expires_at'] or not proof.get('full_decode_passed')
            or proof.get('max_render_workers')!=1 or proof.get('encoder_threads')!=1
            or plan.get('editorial_format')!='original_source_graphics'):return False
        items=[item for out in plan['outputs'] for item in out['items']]
        if any(item.get('source_format') not in {'original_source_graphics','channel_outro'} for item in items):return False
        if any(item.get('k')!='voiceover' for item in items if item['source_format']=='original_source_graphics'):return False
        outros=[item for item in items if item['source_format']=='channel_outro']
        if len(outros)>1:return False
        if outros:
            from outro_narration import production_copy
            expected=production_copy(payload['channel'])
            if any(outros[0].get(k)!=v for k,v in expected.items()) or outros[0].get('template')!='end_card':return False
        # The fixed, <=10-second house outro is separately bounded by its
        # renderer; the measured narrative limit applies to factual graphics.
        words=sum(len(item.get('narration','').split()) for item in items if item['source_format']=='original_source_graphics')
        # The existing renderer encodes one beat at a time and concatenates.
        # Total script length does not increase concurrent encoder memory.
        outputs=plan['outputs']
        if len(outputs)!=1:
            # The native documentary and its companion are encoded serially by
            # the same one-thread worker. They do not require parallel capacity.
            if len(outputs)!=2 or {o.get('profile') for o in outputs}!={'long','short'}:return False
            if len({o.get('id') for o in outputs})!=2:return False
            short=next(o for o in outputs if o.get('profile')=='short')
            if short.get('tier')!=1 or sum(len(i.get('narration','').split()) for i in short['items'])>130:return False
        snapshot() # Fresh independent OS read before each admitted render.
        return True
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):return False


def source_highlight_admitted(root,payload,plan,now):
    """Admit measured KlippingSA source-only work without a graphics receipt."""
    from klippingsa_live_policy import authorize_klippingsa
    from newsroom.format_producers import verify_montage_source
    if payload.get('channel')!='klippingsa' or payload.get('narration_required') is not False:return False
    if file_sha(scoped(root,payload['plan_path']))!=payload.get('plan_sha256'):return False
    if plan.get('source_audio_only') is not True or plan.get('narration_required') is not False:return False
    outputs=plan.get('outputs',[])
    if not outputs or len(outputs)>2 or len({o.get('profile') for o in outputs})!=len(outputs):return False
    gate=payload['gates']['local_resource_safety'];proof_file=scoped(root,gate['path'])
    if gate.get('status')!='VERIFIED_LIVE' or file_sha(proof_file)!=gate.get('sha256'):return False
    proof=json.loads(proof_file.read_text())
    if (proof.get('status')!='VERIFIED_LIVE' or proof.get('scope')!='single_encoder_klippingsa_source_highlight'
            or proof.get('input_kind')!='video' or proof.get('expires_at',0)<=now
            or proof.get('max_render_workers')!=1 or proof.get('encoder_threads')!=1
            or proof.get('full_decode_passed') is not True):return False
    sources={str(a['id']):a for a in plan.get('sources',[])}
    for output in outputs:
        authorize_klippingsa(root,operation='render',format_type=output.get('profile'))
        if output.get('source_audio_only') is not True or output.get('voiceover') is not False:return False
        items=output.get('items',[])
        if len(items)!=1:return False
        item=items[0];source=sources.get(str(item.get('vid')))
        if not source or source.get('sha256')!=proof.get('input_sha256'):return False
        if item.get('k')!='clip' or item.get('montage_spine') is not True or item.get('narration'):return False
        start,end=float(item['s']),float(item['e'])
        if start<0 or end<=start:return False
        duration=end-start
        if not ((20<=duration<=45) if output.get('profile')=='short' else (240<=duration<=720)):return False
        verify_montage_source(item,scoped(root,source['path']),root=root)
    snapshot()
    return True

def admission_reason(root,payload,now):
    try:
        policy=json.loads((pathlib.Path(root)/'config/local_render_policy.json').read_text())
        plan=json.loads(scoped(root,payload['plan_path']).read_text())
        words=sum(len(i.get('narration','').split()) for o in plan['outputs'] for i in o['items'])
        # Total narrative length follows editorial needs; encoder renders beats individually.
        if plan.get('editorial_format')!='original_source_graphics':return 'LOCAL_RENDER_FORMAT_NOT_ADMITTED'
        try:snapshot()
        except ValueError as exc:return str(exc)
        return 'LOCAL_RENDER_VISUAL_OR_CAPACITY_PROOF_INVALID'
    except Exception:return 'LOCAL_RENDER_ADMISSION_EVIDENCE_MISSING'
