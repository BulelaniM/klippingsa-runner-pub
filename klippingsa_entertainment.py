"""Optional KlippingSA chapter finishing; original speech timing stays intact."""
from pathlib import Path
import hashlib
import json
import math
import re
import subprocess


def checked_finish(project, *, root, data_root):
    finish=project.get('long_finish')
    if not isinstance(finish,dict) or finish.get('enabled') is not True:
        return None
    if project.get('channel')!='klippingsa' or project.get('kind')!='long' or finish.get('channel')!='klippingsa':
        raise ValueError('Long finishing is restricted to the KlippingSA long-form project')
    if not isinstance(finish.get('path'),str) or not finish['path'] or not re.fullmatch(r'[0-9a-f]{64}',str(finish.get('sha256',''))):
        raise ValueError('KlippingSA outro requires a path and SHA-256 asset record')
    from klippingsa_story_paths import Storage
    path=Storage(root,data_root=data_root).input(finish['path'])
    if hashlib.sha256(path.read_bytes()).hexdigest()!=finish.get('sha256'):
        raise ValueError('KlippingSA outro hash mismatch')
    from style_fingerprint import probe_media
    probe=probe_media(path)
    duration=float(probe.get('duration_s') or 0)
    if not 2<=duration<=16 or not probe.get('audio_present'):
        raise ValueError('Outro needs audio and a duration between 2 and 16 seconds')
    if (probe.get('width'),probe.get('height'))!=(1920,1080):
        raise ValueError('Long outro must be 1920x1080')
    return {**finish,'path':str(path),'duration_seconds':duration}


def chapter_fades(project, content_duration):
    finish=project.get('long_finish') or {}
    if finish.get('enabled') is not True:
        return ''
    if project.get('channel')!='klippingsa' or project.get('kind')!='long' or finish.get('channel')!='klippingsa':
        raise ValueError('Chapter fades are KlippingSA long-form only')
    duration=float(finish.get('chapter_transition_seconds',.12))
    if not math.isfinite(duration) or not .06<=duration<=.2:
        raise ValueError('Chapter transition must be 60 to 200 milliseconds')
    transitions=[]
    for raw in finish.get('chapter_transition_at',[]):
        at=float(raw)
        if not math.isfinite(at) or not duration<at<=content_duration+.05:
            raise ValueError('Chapter transition lies outside the content timeline')
        transitions.extend([f"fade=t=out:st={at-duration:.6f}:d={duration}:enable='between(t,{at-duration:.6f},{at:.6f})'",
            f"fade=t=in:st={at:.6f}:d={duration}:enable='between(t,{at:.6f},{at+duration:.6f})'"])
    return ','.join(transitions)


def outro_intermediate(finish, output, *, width, height, ffmpeg='ffmpeg'):
    output=Path(output)
    cmd=[ffmpeg,'-nostdin','-n','-v','error','-threads','1','-i',finish['path'],
        '-vf',f'scale={width}:{height},setsar=1,fps=30', '-af','aresample=48000,aformat=channel_layouts=stereo',
        '-c:v','libx264','-preset','veryfast','-crf','21','-threads','1','-pix_fmt','yuv420p',
        '-c:a','pcm_s16le','-t',str(finish['duration_seconds']),str(output)]
    result=subprocess.run(cmd,capture_output=True,text=True,timeout=120)
    if result.returncode or not output.is_file():
        raise RuntimeError('KlippingSA outro render failed: '+result.stderr[-400:])
    return output


def social_cutaway(segment, record, *, storage, source_rect, input_label, asset_label, output_label):
    """A reviewed principal-post cutaway under own narration; never mix its speech."""
    if record.get('channel')!='klippingsa' or record.get('muted') is not True or not segment.get('narration_path'):
        raise ValueError('Social cutaway requires KlippingSA own narration and muted source audio')
    path=storage.input(record['path']);review=record['visual_evidence']
    review_path=storage.input(review['path'])
    if hashlib.sha256(path.read_bytes()).hexdigest()!=record.get('sha256') or hashlib.sha256(review_path.read_bytes()).hexdigest()!=review.get('sha256'):
        raise ValueError('Social cutaway media/review hash mismatch')
    proof=json.loads(review_path.read_text(encoding='utf-8'))
    if proof.get('channel')!='klippingsa' or proof.get('status')!='APPROVED_SAMPLED_MUTED_CUTAWAY' or proof.get('source_sha256')!=record['sha256'] or proof.get('source_url')!=record.get('source_url'):
        raise ValueError('Social cutaway has no matching reviewed primary source')
    selected=proof.get('selected_cutaway') or {}
    a,b=float(record['source_start']),float(record['source_end'])
    start=float(record['output_start']);end=start+b-a
    duration=float(segment.get('render_duration_seconds',segment.get('duration',0)))
    if not all(math.isfinite(v) for v in (a,b,start,end,duration)) or not 0<=a<b or b-a>5 or not 0<=start<end<=duration:
        raise ValueError('Social cutaway timing exceeds its narration/source window')
    if a<float(selected.get('source_start',math.inf)) or b>float(selected.get('source_end',-math.inf)):
        raise ValueError('Social cutaway exceeds its sampled reviewed range')
    caption=str(record.get('caption',''))
    if not re.fullmatch(r'[A-Za-z0-9 @._-]{1,90}',caption):
        raise ValueError('Social cutaway needs a safe concise source caption')
    x,y,w,h=source_rect
    label=output_label+'_receipt'
    graph=(f"[{asset_label}]setpts=PTS-STARTPTS+{start:.6f}/TB,scale={w}:{h}:force_original_aspect_ratio=decrease,"
        f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,drawtext=text='{caption}':fontsize=36:fontcolor=white:"
        f"box=1:boxcolor=black@0.75:boxborderw=8:x=24:y=20[{label}];"
        f"[{input_label}][{label}]overlay={x}:{y}:eof_action=pass:enable='gte(t,{start:.6f})*lt(t,{end:.6f})'[{output_label}]")
    return {'filtergraph':graph,'extra_input':{'path':str(path),'sha256':record['sha256'],'media_type':'video',
        'source_start':a,'source_duration':b-a,'input_label':asset_label},
        'geometry':{'source_url':record['source_url'],'source_window':[a,b],'segment_window':[start,end],
                    'audio':'MUTED; original narration only','purpose':'Primary episode publication context'}}


def advert_mask(record, *, storage, source_sha, dimensions, input_label, output_label):
    review=record['visual_evidence'];path=storage.input(review['path'])
    if hashlib.sha256(path.read_bytes()).hexdigest()!=review.get('sha256'):
        raise ValueError('Advert mask review hash mismatch')
    proof=json.loads(path.read_text(encoding='utf-8'))
    rect=record.get('rect')
    if proof.get('channel')!='klippingsa' or proof.get('source_sha256')!=source_sha or list(dimensions)!=proof.get('native_dimensions'):
        raise ValueError('Advert mask review does not match the actual source')
    if rect!=(proof.get('preferred_fit') or {}).get('source_advert_mask_roi_xywh'):
        raise ValueError('Advert mask must match the exact sampled advertisement region')
    if not isinstance(rect,list) or len(rect)!=4 or not all(type(v) is int and v%2==0 for v in rect):
        raise ValueError('Advert mask requires four even integer coordinates')
    x,y,w,h=rect
    if x<0 or y<0 or w<=0 or h<=0 or x+w>dimensions[0] or y+h>dimensions[1]:
        raise ValueError('Advert mask exceeds source dimensions')
    return f'[{input_label}]drawbox=x={x}:y={y}:w={w}:h={h}:color=0x111018:t=fill[{output_label}]'
