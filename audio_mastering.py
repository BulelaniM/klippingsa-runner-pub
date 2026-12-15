"""Optional measured final-mix mastering with atomic rollback and no TTS calls."""
import json
import math
import os
import pathlib
import re
import subprocess
import wave
import array
from newsroom.common import finite

def _run(cmd):
    p=subprocess.run(list(map(str,cmd)),capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=180)
    if p.returncode:raise RuntimeError('AUDIO_TOOL_FAILED_'+str(p.returncode))
    return p

def measure(path,ffmpeg='ffmpeg',run_fn=_run,*,target=-14,peak=-1.5):
    result=run_fn([ffmpeg,'-hide_banner','-nostats','-i',str(path),'-vn','-af',f'loudnorm=I={target}:TP={peak}:LRA=11:print_format=json','-f','null','-'])
    matches=re.findall(r'\{\s*"input_i".*?\}',result.stderr,re.S)
    if not matches:raise ValueError('LOUDNESS_MEASUREMENT_MISSING')
    raw=json.loads(matches[-1]);values={k:float(raw[k]) for k in ('input_i','input_tp','input_lra','input_thresh','target_offset')}
    if not all(math.isfinite(v) for v in values.values()):raise ValueError('SILENT_OR_INVALID_MEASUREMENT')
    return values

def master(path,*,enabled=False,ffmpeg='ffmpeg',ffprobe='ffprobe',target=-14,peak=-1.5,tolerance=1,run_fn=_run,mute_intervals=()):
    if not enabled:return {'status':'disabled'}
    path=pathlib.Path(path).resolve()
    from newsroom.common import guard_write
    guard_write(path)
    measured=measure(path,ffmpeg,run_fn,target=target,peak=peak);before=json.loads(run_fn([ffprobe,'-v','error','-show_streams','-show_format','-of','json',str(path)]).stdout)
    duration=float(before['format']['duration'])
    if not any(s.get('codec_type')=='audio' for s in before.get('streams',[])):raise ValueError('MISSING_AUDIO')
    outputs=[];codec_headroom=.8;tol=finite(tolerance,0,1.5)
    pass_target=target;use_linear=True
    try:
        for retry in range(4):
            temp=path.with_name(path.stem+f'.two_pass_{retry}'+path.suffix);outputs.append(temp)
            # AAC encoding can overshoot the filter's PCM true-peak target.
            # Reserve modest codec headroom while retaining the same final
            # LUFS/true-peak gates. A full 1 dB retry can unnecessarily push a
            # speech mix below the integrated-loudness tolerance.
            tp=peak-.3*(retry+1) if use_linear else peak
            fmt_target=int(pass_target) if float(pass_target).is_integer() else round(float(pass_target),2)
            if retry==3:
                filter_=f'acompressor=threshold=-20dB:ratio=2.5:attack=15:release=200:makeup=1,loudnorm=I={fmt_target}:TP={tp}:LRA=11:print_format=json'
            else:
                mode=f':offset={measured["target_offset"]}:linear=true' if use_linear else ':linear=false'
                filter_=f'loudnorm=I={fmt_target}:TP={tp}:LRA=11:measured_I={measured["input_i"]}:measured_TP={measured["input_tp"]}:measured_LRA={measured["input_lra"]}:measured_thresh={measured["input_thresh"]}{mode}:print_format=json'
            # Limit after loudnorm's high-rate processing is resampled. AAC
            # can otherwise reconstruct transient peaks above full scale.
            # Disable alimiter's default auto-level boost. Retain its 5 ms
            # lookahead padding rather than flushing uncompensated transient
            # samples through AAC; decoded duration is checked below.
            ceiling=10**((peak-codec_headroom)/20)
            filter_+=f',aresample=48000,alimiter=limit={ceiling:.8f}:level=false:latency=false'
            valid_mutes=[(max(0.0,float(s)-0.02),float(e)+0.02) for s,e in (mute_intervals or ()) if float(e)>float(s)]
            if valid_mutes:
                covered='+'.join(f'between(t,{s:.6f},{e:.6f})' for s,e in valid_mutes)
                filter_+=f",aeval=exprs='if({covered},0,val(ch))':c=same"
            run_fn([ffmpeg,'-y','-hide_banner','-i',str(path),'-map','0:v:0?','-map','0:a:0','-c:v','copy','-af',filter_,'-c:a','aac','-b:a','192k','-ar','48000',str(temp)])
            run_fn([ffmpeg,'-hide_banner','-xerror','-v','error','-i',str(temp),'-f','null','-'])
            info=json.loads(run_fn([ffprobe,'-v','error','-show_streams','-show_format','-of','json',str(temp)]).stdout)
            if abs(float(info['format']['duration'])-duration)>max(.15,duration*.003):raise ValueError('MASTER_DURATION_CHANGED')
            final=measure(temp,ffmpeg,run_fn)
            if abs(final['input_i']-target)<=tol and final['input_tp']<=peak:
                os.replace(temp,path)
                return {'status':'pass','two_pass':True,'attempts':retry+1,'measured':{'integrated_lufs':final['input_i'],'true_peak_dbfs':final['input_tp']},'target_lufs':target,'maximum_dbtp':peak,'full_decode_checked':True}
            if final['input_tp']>peak:
                # Measure AAC reconstruction overshoot rather than assuming a
                # fixed margin. Retry from the unchanged source; never relax the
                # final LUFS or true-peak acceptance limits.
                codec_headroom=min(4.5,codec_headroom+max(.5,final['input_tp']-peak+.75))
            else:
                # Dynamic speech mixes can fall short under linear-only scaling;
                # switch to dynamic two-pass loudnorm without shrinking limiter
                # headroom when true peak already passed.
                use_linear=False
            lufs_err=float(target)-final['input_i']
            if abs(lufs_err)>tol*.6:
                pass_target=max(float(target)-3.0,min(float(target)+3.5,float(pass_target)+lufs_err))
        raise ValueError('FINAL_MIX_OUTSIDE_TARGETS_ORIGINAL_RETAINED')
    finally:
        for temp in outputs:temp.unlink(missing_ok=True)

def reconcile_words(metadata,decoded_duration,speech_intervals=None):
    duration=finite(decoded_duration,.001,100000)
    words=[]
    for row in metadata:
        start=row.get('start',row.get('offset',row.get('Offset',0))/10_000_000)
        end=row.get('end',start+row.get('duration',row.get('Duration',0))/10_000_000)
        if not 0<=start<end<=duration+.10:return {'status':'NEEDS_REVIEW','words':[],'reason':'METADATA_OUTSIDE_DECODED_AUDIO'}
        if words and start<words[-1]['end']-.02:return {'status':'NEEDS_REVIEW','words':[],'reason':'METADATA_OVERLAP'}
        if speech_intervals and not any(a-.1<=start<=b+.1 for a,b in speech_intervals):return {'status':'NEEDS_REVIEW','words':[],'reason':'METADATA_NOT_IN_SPEECH_ENERGY'}
        words.append({'text':row.get('text',row.get('Text','')),'start':start,'end':min(end,duration)})
    return {'status':'VERIFIED_OFFLINE','words':words,'forced_alignment_claimed':False,'tail_seconds':duration-(words[-1]['end'] if words else 0)}

def pause_seconds(*,complete_sentence,energy_gap,act_break=False):
    if not complete_sentence:return 0
    return max(.12,min(1.2 if act_break else .65,finite(energy_gap,0,20)))

def tighten_short_narration(path, *, ffmpeg='ffmpeg', ffprobe='ffprobe', run_fn=_run):
    """Shorten low-energy TTS pauses while keeping 200 ms between phrases.

    This runs on isolated narration before the music bed or video is assembled,
    so the visual duration and captions are based on the edited speech length.
    """
    source=pathlib.Path(path)
    target=source.with_name(source.stem+'_tight.wav')
    duration=float(json.loads(run_fn([ffprobe,'-v','error','-show_format','-of','json',str(source)]).stdout)['format']['duration'])
    try:
        run_fn([ffmpeg,'-y','-hide_banner','-loglevel','error','-i',str(source),'-vn','-af',
                'silenceremove=start_periods=1:start_duration=0:start_threshold=-32dB:start_silence=0.05:'
                'stop_periods=-1:stop_duration=0:stop_threshold=-32dB:stop_silence=0.20:detection=peak',
                '-c:a','pcm_s16le',str(target)])
        edited=float(json.loads(run_fn([ffprobe,'-v','error','-show_format','-of','json',str(target)]).stdout)['format']['duration'])
        if edited < max(2.0, duration*.70) or edited > duration+.05:
            raise ValueError('SHORT_NARRATION_PAUSE_EDIT_OUTSIDE_DURATION_GUARD')
        return target, {'before_seconds':duration,'after_seconds':edited,'pause_target_seconds':.20}
    except Exception:
        target.unlink(missing_ok=True)
        raise

def ducked_mix_filter():
    return '[1:a][0:a]sidechaincompress=threshold=0.025:ratio=8:attack=20:release=350[ducked];[0:a][ducked]amix=inputs=2:normalize=0[mix]'

def pcm_tail_gate(path,expected_speech_end):
    with wave.open(str(path),'rb') as f:
        if f.getsampwidth()!=2:raise ValueError('PCM16_FIXTURE_REQUIRED')
        samples=array.array('h',f.readframes(f.getnframes()));rate=f.getframerate()*f.getnchannels();duration=len(samples)/rate
    tail=duration-expected_speech_end
    jumps=max((abs(b-a)/32768 for a,b in zip(samples,samples[1:])),default=0)
    return {'complete_tail':tail>=.12,'tail_seconds':tail,'fixture_max_sample_jump':jumps,
            'fixture_pop_warning':jumps>.65,'no_aggressive_silence_removal':True}
