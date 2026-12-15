"""Upgrade bounded source video while preserving its already verified audio."""
from pathlib import Path
import hashlib
import json
import re
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))
from klippingsa_story_paths import Storage


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def run(args):
    return subprocess.run(args,capture_output=True,check=True,timeout=180)


def probe(path):
    executable=shutil.which('ffprobe')
    if not executable:
        raise RuntimeError('Installed ffprobe is required')
    return json.loads(run([executable,'-v','error','-show_streams','-show_format','-of','json',str(path)]).stdout)


def pcm(path):
    return run([str(ROOT/'ffmpeg.exe'),'-nostdin','-v','error','-threads','1','-i',str(path),
                '-vn','-ac','1','-ar','16000','-f','f32le','pipe:1']).stdout


def main():
    store=Storage().configure_environment();proofs=[]
    current=json.loads(store.input('research/story_manifest.json').read_text(encoding='utf-8'))
    for window in ('840_950','2038_2060'):
        old_catalog=store.input('research/U2dDsitP-bo_'+window+'_source.json')
        old=json.loads(old_catalog.read_text(encoding='utf-8'))
        low=store.input(old['path'])
        high=store.input('downloads/U2dDsitP-bo_1080_'+window+'.mkv')
        if sha(low)!=old['sha256']:
            raise ValueError('Original reference hash changed')
        low_probe=probe(low);high_probe=probe(high)
        lv=next(s for s in low_probe['streams'] if s['codec_type']=='video')
        hv=next(s for s in high_probe['streams'] if s['codec_type']=='video')
        delta=float(hv.get('start_time',0))-float(lv.get('start_time',0))
        if (hv['width'],hv['height'])!=(1920,1080) or abs(delta)>.04:
            raise ValueError('Native video dimensions or timeline do not match the reference')
        if abs(float(high_probe['format']['duration'])-old['duration_seconds'])>.08:
            raise ValueError('Source section duration mismatch')
        # Compare the actual video timelines, rather than assuming an ID is enough.
        compare=run([str(ROOT/'ffmpeg.exe'),'-nostdin','-hide_banner','-threads','1','-filter_complex_threads','1',
            '-i',str(low),'-i',str(high),'-filter_complex',
            '[0:v]fps=2,format=yuv420p[a];[1:v]fps=2,scale=1280:720,format=yuv420p[b];[a][b]ssim',
            '-an','-f','null','-'])
        match=re.search(rb'All:([0-9.]+)',compare.stderr)
        similarity=float(match.group(1)) if match else 0
        # Native resolution/codec changes alter fine texture. Check temporal
        # content at a common coarse scale; retain the fine-scale score too.
        structure=run([str(ROOT/'ffmpeg.exe'),'-nostdin','-hide_banner','-threads','1','-filter_complex_threads','1',
            '-i',str(low),'-i',str(high),'-filter_complex',
            '[0:v]fps=2,scale=320:180:flags=area,format=yuv420p[a];'
            '[1:v]fps=2,scale=320:180:flags=area,format=yuv420p[b];[a][b]ssim',
            '-an','-f','null','-'])
        coarse=re.search(rb'All:([0-9.]+)',structure.stderr)
        structure_score=float(coarse.group(1)) if coarse else 0
        if structure_score<.97:
            raise ValueError('Normalized video timeline needs review: '+str(structure_score))
        target=store.output('downloads/U2dDsitP-bo_'+window+'_native1080_verified_audio.mp4')
        if not target.exists():
            run([str(ROOT/'ffmpeg.exe'),'-nostdin','-v','error','-i',str(high),'-i',str(low),
                 '-map','0:v:0','-map','1:a:0','-c','copy','-map_metadata','-1','-movflags','+faststart','-n',str(target)])
        a=pcm(low);b=pcm(target);common=min(len(a),len(b))
        if a[:common]!=b[:common] or abs(len(a)-len(b))/64000>.08:
            raise ValueError('Verified audio was not preserved exactly')
        source_sha=sha(target)
        selected=next((row for row in current['sources'] if row['source_id']==old['source_id']),old)
        if selected['sha256']!=old['sha256']:
            raise ValueError('Current transcript source differs from the verified audio reference')
        transcript_path=store.input(selected['transcript']['path'])
        if sha(transcript_path)!=selected['transcript']['sha256']:
            raise ValueError('Original transcript hash mismatch')
        transcript=json.loads(transcript_path.read_text(encoding='utf-8'))
        derivation={'method':'Native video from same canonical published section; original verified audio copied without encoding',
            'original_media_sha256':old['sha256'],'native_video_sha256':sha(high),
            'original_transcript_sha256':sha(transcript_path),'decoded_common_pcm_sha256':hashlib.sha256(a[:common]).hexdigest(),
            'decoded_common_seconds':common/64000,'audio_duration_delta_seconds':(len(b)-len(a))/64000,
            'sampled_video_ssim_720':similarity,'sampled_video_ssim_normalized_320':structure_score,
            'video_comparison_scope':'2 Hz normalized frame-content agreement; not forensic authenticity or full-motion certification',
            'video_start_delta_seconds':delta,
            'semantic_listening_certification':False}
        transcript.update(source_path=str(target),source_sha256=source_sha,
                          original_provider=transcript.get('provider'),provider='derived_verified_same_audio',derivation=derivation)
        derived=store.output('cache/'+source_sha[:16]+'_'+sha(transcript_path)[:8]+'_verified_audio_transcript.json')
        derived.write_text(json.dumps(transcript,indent=2),encoding='utf-8')
        source={**old,'source_id':old['source_id']+'_native1080','path':str(target),'sha256':source_sha,
            'streams':probe(target)['streams'],'derivation':derivation,
            'transcript':{'path':str(derived),'sha256':sha(derived),'source_sha256':source_sha}}
        catalog=store.output('research/'+source['source_id']+'_source.json')
        catalog.write_text(json.dumps(source,indent=2),encoding='utf-8')
        proofs.append({'source_catalog':str(catalog),'source_sha256':source_sha,'video_ssim_720':similarity,
                       'video_ssim_normalized_320':structure_score,
                       'verified_audio_preserved':True,'common_audio_seconds':common/64000})
    store.output('reports/native1080_source_derivation.json').write_text(json.dumps(proofs,indent=2),encoding='utf-8')
    print(json.dumps(proofs,indent=2))


if __name__=='__main__':
    main()
