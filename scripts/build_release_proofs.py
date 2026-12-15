"""Real local FFmpeg proofs through bot.render; synthetic tone is NOT speech/TTS."""
import contextlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import time
from unittest.mock import patch
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]/'tests'))
from scripts.release_candidate_campaign import REPORT, ROOT
from newsroom.common import write_json, file_sha
from newsroom.format_producers import podcast_montage, documentary_format
from plan_v3_extensions import prepare
from unified_fixtures import dossier, legal_document
from test_release_candidate import permitted_source
from audio_mastering import measure

PROOFS = REPORT/'synthetic_proofs'


def run(args):
    result = subprocess.run(list(map(str,args)), capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=600)
    if result.returncode:
        raise RuntimeError(result.stderr[-2000:])
    return result


def main():
    if os.environ.get('SA_BOT_OFFLINE_TESTS') != '1':
        raise RuntimeError('OFFLINE_GUARD_REQUIRED')
    import bot
    PROOFS.mkdir(parents=True, exist_ok=True)
    for folder in ('out','run','cache'):
        (PROOFS/folder).mkdir(exist_ok=True)
    source = PROOFS/'synthetic_source.mp4'
    if not source.exists():
        run(['ffmpeg','-y','-v','error','-f','lavfi','-i','color=c=0x243d56:s=320x180:r=10:d=244',
             '-f','lavfi','-i','sine=frequency=440:sample_rate=48000:duration=244',
             '-vf',"drawtext=text='SYNTHETIC QA - NOT REAL FOOTAGE':fontcolor=white:fontsize=12:x=12:y=70",
             '-c:v','libx264','-preset','ultrafast','-threads','2','-c:a','aac','-shortest',source])
    source_meta = permitted_source(); source_meta['sha256'] = file_sha(source)
    caps = {'synthetic': [[i,i+10,'Synthetic complete sentence.'] for i in range(0,240,10)]}
    specs = [podcast_montage({'id':'podcast_long','tier':3,'profile':'long','target_seconds':240}, [source_meta], caps, context='synthetic_update'),
             podcast_montage({'id':'podcast_short','tier':1,'profile':'short','target_seconds':40}, [source_meta], caps, context='synthetic_update')]
    relative='work/experiments/plan_v3_editing_director/channel_director_v2_p0_contract_gate/profiles'
    shutil.copytree(ROOT/relative,PROOFS/relative,dirs_exist_ok=True)
    incident=dossier('alleged','CCTV source alleges a SYNTHETIC vehicle moved left; fixture only.')
    incident['approved_editorial_formats']=['incident_reconstruction']
    flags={'ENABLE_CLAIM_LEDGER':True,'ENABLE_INCIDENT_RECONSTRUCTION':True,'ENABLE_INCIDENT_LOCATOR':True}
    cold=prepare(PROOFS,incident,'cold_joburg','incident_reconstruction',3,flags)
    legal=dossier(text='Synthetic holding only. Costs reserved.')
    legal['approved_editorial_formats']=['legal_case_explainer']
    paper=prepare(PROOFS,legal,'the_paper_trail','legal_case_explainer',5,
                  {'ENABLE_CLAIM_LEDGER':True,'ENABLE_LEGAL_EXPLAINER':True},documents=[legal_document()])
    specs += [documentary_format(PROOFS,{'id':'incident','tier':3,'profile':'long'},cold),
              documentary_format(PROOFS,{'id':'legal','tier':5,'profile':'long'},paper)]
    write_json(PROOFS/'input_edls.json',specs)
    # Use all existing numeric/encoding settings; explicitly disable optional
    # activity and external-dependent paths for this synthetic render.
    config=dict(bot.CFG)
    config.update({k:False for k,v in config.items() if isinstance(v,bool)})
    config.update(ENABLE_CLAIM_LEDGER=True,ENABLE_RECIPE_GATES=True,ENABLE_AUDIO_MASTERING=True,
                  ENABLE_INCIDENT_RECONSTRUCTION=True,ENABLE_LEGAL_EXPLAINER=True,
                  edit_level='off',edit_level_long='off',edit_level_short='off',
                  encoder_preset='ultrafast',ffmpeg_threads_per_render=2,
                  clip_preroll_seconds=0,clip_max_tail_seconds=0,
                  brand_intro_enabled=False,plan_v2_outro_required=False)
    def synthetic_audio(text, base, *args, **kwargs):
        out=pathlib.Path(str(base)+'.wav');out.parent.mkdir(parents=True,exist_ok=True)
        run(['ffmpeg','-y','-v','error','-f','lavfi','-i',
             'sine=frequency=660:duration=5:sample_rate=48000','-af','afade=t=out:st=4.8:d=0.2','-c:a','pcm_s16le',out])
        return out
    ledger={'synthetic':True,'real_tts':False,'semantic_speech_alignment_verified':False,
            'network_calls':0,'real_uploads':0,'render_attempts':[]}
    with contextlib.ExitStack() as stack:
        stack.enter_context(patch.dict(bot.CFG,config,clear=True))
        for key,value in {'ROOT':PROOFS,'OUT':PROOFS/'out','RUN':PROOFS/'run','CACHE':PROOFS/'cache'}.items():
            stack.enter_context(patch.object(bot,key,value))
        stack.enter_context(patch.object(bot,'download',side_effect=lambda vid: source if vid=='synthetic' else (_ for _ in ()).throw(ValueError('ONLY_LOCAL_SYNTHETIC_SOURCE'))))
        stack.enter_context(patch.object(bot,'captions',side_effect=lambda vid: caps.get(vid,[])))
        for spec in specs:
            started=time.monotonic()
            item={'id':spec['id'],'tier':spec['tier'],'profile':spec['profile']}
            try:
                channel='the_paper_trail' if spec['id']=='legal' else 'cold_joburg' if spec['id']=='incident' else 'klippingsa'
                bot.CFG['editorial_channel']=channel
                with patch.object(bot,'speak',side_effect=synthetic_audio if spec.get('voiceover') else AssertionError('PODCAST_MUST_NOT_SYNTHESIZE')):
                    duration,marks=bot.render(spec['items'],spec['profile'],spec['id'])
                output=PROOFS/'out'/(spec['id']+'.mp4')
                run(['ffmpeg','-hide_banner','-v','error','-xerror','-i',output,'-f','null','-'])
                info=json.loads(run(['ffprobe','-v','error','-show_streams','-show_format','-of','json',output]).stdout)
                loud=measure(output)
                video=next(s for s in info['streams'] if s['codec_type']=='video')
                actual=float(info['format']['duration'])
                if abs(loud['input_i']+14)>1 or loud['input_tp']>-1.5:
                    raise ValueError('DECODED_FINAL_AUDIO_OUTSIDE_TARGET')
                expected=(1080,1920) if spec['profile']=='short' else (1920,1080)
                if (video['width'],video['height'])!=expected:
                    raise ValueError('NATIVE_DIMENSIONS_REQUIRED')
                # Existing cut() deliberately retains a natural audio safety tail.
                if spec['id'].startswith('podcast') and not spec['target_seconds']-.2<=actual<=spec['target_seconds']+2.5:
                    raise ValueError('PODCAST_FULL_AUDIO_DURATION_MISMATCH')
                frames=[]
                for index,second in enumerate((0.5,actual/2,max(0.5,actual-0.5))):
                    frame=PROOFS/'out'/f'{spec["id"]}_{index}.png'
                    run(['ffmpeg','-y','-v','error','-ss',str(second),'-i',output,'-frames:v','1',frame])
                    frames.append(str(frame.relative_to(REPORT)).replace('\\','/'))
                item.update(status='PASS',duration_s=actual,planned_s=duration,full_decode_checked=True,
                            integrated_lufs=loud['input_i'],true_peak_dbtp=loud['input_tp'],
                            dimensions=list(expected),sha256=file_sha(output),
                            output=str(output.relative_to(REPORT)).replace('\\','/'),frames=frames,
                            narration='synthetic_tone_mock' if spec.get('voiceover') else 'original_synthetic_source_audio')
            except Exception as exc:
                item.update(status='FAIL',error=str(exc))
            item['elapsed_s']=round(time.monotonic()-started,3)
            ledger['render_attempts'].append(item)
            write_json(PROOFS/'proof_ledger.json',ledger)
            print(json.dumps(item),flush=True)
    return int(any(r['status']!='PASS' for r in ledger['render_attempts']))


if __name__=='__main__':
    raise SystemExit(main())
