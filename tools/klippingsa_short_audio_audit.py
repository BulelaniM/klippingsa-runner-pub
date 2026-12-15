"""Measure source-audio continuity in an actual rendered Short; no network calls."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))
from klippingsa_story_paths import Storage


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def pcm(path,start=None,duration=None):
    command=[str(ROOT/'ffmpeg.exe'),'-nostdin','-v','error','-threads','1']
    if start is not None:
        command+=['-ss',str(start)]
    command+=['-i',str(path)]
    if duration is not None:
        command+=['-t',str(duration)]
    command+=['-vn','-ac','1','-ar','16000','-f','f32le','pipe:1']
    done=subprocess.run(command,capture_output=True,timeout=90)
    if done.returncode:
        raise RuntimeError('Actual audio decode failed')
    return np.frombuffer(done.stdout,dtype='<f4').astype(np.float64)


def _best_fractional_lag(reference, rendered, max_lag=1600):
    """Find one global integer lag, then estimate its sub-sample peak offset."""
    size=1<<(len(reference)+len(rendered)-1).bit_length()
    cross=np.fft.irfft(np.fft.rfft(rendered,size)*np.conj(np.fft.rfft(reference,size)),size)
    lags=np.arange(-max_lag,max_lag+1)
    values=cross[lags%size]
    index=int(np.argmax(values)); integer_lag=int(lags[index]); fraction=0.0
    if 0<index<len(values)-1:
        left,center,right=values[index-1:index+2]
        denominator=left-2*center+right
        if denominator:
            fraction=float(0.5*(left-right)/denominator)
            fraction=max(-0.5,min(0.5,fraction))
    return integer_lag,fraction


def _align_rendered(reference, rendered, shift_samples):
    """Sample the rendered waveform at source positions plus one global delay."""
    first=max(0,int(np.ceil(-shift_samples)))
    stop=min(len(reference),int(np.floor(len(rendered)-1-shift_samples))+1)
    if stop<=first:
        return np.array([],dtype=np.float64),np.array([],dtype=np.float64)
    indices=np.arange(first,stop,dtype=np.float64)
    aligned=np.interp(indices+shift_samples,np.arange(len(rendered),dtype=np.float64),rendered)
    return reference[first:stop],aligned


def _cosine(a,b):
    count=min(len(a),len(b))
    if not count:return 0.0
    a=np.asarray(a[:count]);b=np.asarray(b[:count])
    return float(np.dot(a,b)/(np.linalg.norm(a)*np.linalg.norm(b)+1e-15))


def _dbfs(samples):
    if not len(samples):return -120.0
    return float(20*np.log10(np.sqrt(np.mean(np.asarray(samples)**2))+1e-12))


def _transcript_rows(data):
    if isinstance(data,dict):data=data.get('segments',data.get('words',[]))
    rows=[]
    for item in data if isinstance(data,list) else []:
        if isinstance(item,dict) and isinstance(item.get('words'),list):
            rows.extend(w for w in item['words'] if isinstance(w,dict))
        elif isinstance(item,dict) and ('word' in item or 'text' in item):
            rows.append(item)
    return rows


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--short',required=True)
    parser.add_argument('--report',required=True)
    parser.add_argument('--manifest',default='research/story_manifest.json')
    args=parser.parse_args()
    store=Storage().configure_environment()
    manifest_path=store.input(args.manifest)
    manifest=json.loads(manifest_path.read_text(encoding='utf-8'))
    short_project=next(p for p in manifest['projects'] if p['kind']=='short')
    if len(short_project['segments'])!=1:
        raise ValueError('Continuity audit requires one intact source passage')
    segment=short_project['segments'][0]
    source=next(s for s in manifest['sources'] if s['source_id']==segment['source_id'])
    source_path=store.input(source['path']);short_path=store.input(args.short)
    if digest(source_path)!=source['sha256']:
        raise ValueError('Reference source hash mismatch')
    start=float(segment['source_start']);end=float(segment['source_end'])
    reference=pcm(source_path,start,end-start);rendered=pcm(short_path)
    lag,fraction=_best_fractional_lag(reference,rendered)
    integer_ref,integer_out=_align_rendered(reference,rendered,float(lag))
    aligned_ref,aligned_out=_align_rendered(reference,rendered,float(lag)+fraction)
    integer_corr=_cosine(integer_ref,integer_out)
    fractional_corr=_cosine(aligned_ref,aligned_out)
    rms_db=_dbfs(reference);render_rms_db=_dbfs(rendered)

    # ASR word presence is a diagnostic only; bind it to the exact source transcript.
    transcript_binding={'status':'unavailable','word_sha256':None,'source_sha256':None}
    transcript_rows=[]
    transcript_ref=source.get('transcript') if isinstance(source.get('transcript'),dict) else {}
    try:
        transcript_path=store.input(transcript_ref.get('path'))
        transcript_hash=digest(transcript_path)
        transcript_data=json.loads(transcript_path.read_text(encoding='utf-8'))
        if (transcript_hash==str(transcript_ref.get('sha256') or '').lower()
                and str(transcript_ref.get('source_sha256') or '').lower()==str(source.get('sha256') or '').lower()):
            transcript_rows=_transcript_rows(transcript_data)
            transcript_binding={'status':'PASS','word_sha256':transcript_hash,
                                'source_sha256':str(source.get('sha256'))}
        else:
            transcript_binding={'status':'HOLD','word_sha256':transcript_hash,
                                'source_sha256':str(transcript_ref.get('source_sha256') or '')}
    except (OSError,ValueError,TypeError,KeyError):
        pass
    # Two-second source-relative RMS windows let a quiet no-word interval be
    # distinguished from low waveform similarity during speech. These values
    # do not change the continuity gate.
    window_samples=2*16000
    common=min(len(aligned_ref),len(aligned_out))
    rms_windows=[]
    for offset in range(0,common-window_samples+1,window_samples):
        source_a=start+offset/16000;source_b=source_a+2.0
        word_rows=[row for row in transcript_rows
                   if float(row.get('end',row.get('end_s',0)) or 0)>source_a
                   and float(row.get('start',row.get('start_s',0)) or 0)<source_b]
        ref_rms=_dbfs(aligned_ref[offset:offset+window_samples])
        out_rms=_dbfs(aligned_out[offset:offset+window_samples])
        rms_windows.append({'clip_relative_window_s':[round(offset/16000,3),round((offset+window_samples)/16000,3)],
            'source_window_s':[round(source_a,3),round(source_b,3)],
            'source_rms_dbfs':ref_rms,'rendered_rms_dbfs':out_rms,
            'asr_word_count':len(word_rows) if transcript_binding['status']=='PASS' else None})
    speech_rms=[row['source_rms_dbfs'] for row in rms_windows
                if row['asr_word_count'] is not None and row['asr_word_count']>0]
    speech_median=float(np.median(speech_rms)) if speech_rms else None
    speech_render_rms=[row['rendered_rms_dbfs'] for row in rms_windows
                       if row['asr_word_count'] is not None and row['asr_word_count']>0]
    speech_render_median=float(np.median(speech_render_rms)) if speech_render_rms else None
    for row in rms_windows:
        row['source_rms_delta_vs_asr_speech_median_db']=(
            round(row['source_rms_dbfs']-speech_median,3) if speech_median is not None else None)
        row['rendered_rms_delta_vs_asr_speech_median_db']=(
            round(row['rendered_rms_dbfs']-speech_render_median,3) if speech_render_median is not None else None)
        row['below_asr_speech_median']=bool(speech_median is not None and row['source_rms_dbfs']<speech_median)

    fractional_lag=lag+fraction
    passed=fractional_corr>=.95 and abs(fractional_lag)/16000<=.030 and abs(len(rendered)-len(reference))/16000<=.080
    report={'status':'PASS' if passed else 'HOLD','manifest_path':str(manifest_path),'manifest_sha256':digest(manifest_path),'method':'FFT global alignment with parabolic sub-sample peak refinement; rendered waveform linearly interpolated by one constant fractional delay',
            'source_path':str(source_path),'source_sha256':digest(source_path),
            'rendered_path':str(short_path),'rendered_sha256':digest(short_path),
            'source_start':start,'source_end':end,'reference_seconds':len(reference)/16000,
            'rendered_audio_seconds':len(rendered)/16000,'best_lag_ms':lag/16,
            'fractional_lag_samples':fractional_lag,'fractional_lag_ms':fractional_lag/16,
            'fractional_alignment_method':'Parabolic interpolation of the FFT correlation peak; one global linear interpolation of the rendered signal. No local time-warping.',
            'integer_aligned_waveform_correlation':integer_corr,
            'aligned_waveform_correlation':fractional_corr,'source_rms_dbfs':rms_db,
            'rendered_rms_dbfs':render_rms_db,
            'asr_transcript_binding':transcript_binding,
            'two_second_rms_windows':rms_windows,
            'asr_speech_window_count':len(speech_rms),
            'source_speech_window_median_rms_dbfs':speech_median,
            'rendered_speech_window_median_rms_dbfs':speech_render_median,
            'listening_review':False,'scope':'Waveform continuity/alignment; does not certify transcription or editorial quality'}
    store.output(args.report).write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report,indent=2))
    return 0 if passed else 3


if __name__=='__main__':
    raise SystemExit(main())
