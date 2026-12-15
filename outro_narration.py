"""Attach approved channel narration to the existing animated outro template."""
import json
import os
import pathlib
import subprocess
import wave
from newsroom.common import file_sha


def production_copy(channel):
    brand={'the_paper_trail':'The Paper Trail','cold_joburg':'Cold Joburg'}[channel]
    detail='full official source statement in the video description' if channel=='cold_joburg' else 'full source statement in the description'
    return {'text':'Source links in the description',
        'narration':f'Thanks for watching {brand}. You can read the {detail} below.'}


def validate(item,config):
    from plan_v3_extensions import brand_voice
    expected=production_copy(config.get('editorial_channel'))
    voice=brand_voice(config,'long')
    if (item.get('k')!='card' or item.get('template')!='end_card' or item.get('owner_channel_production_text') is not True
        or item.get('text')!=expected['text'] or item.get('narration')!=expected['narration']
        or item.get('visuals') or item.get('vid') or item.get('claim_ids')
        or not voice or voice.get('owner_approved') is not True or voice.get('license_permission_verified') is not True):
        raise ValueError('APPROVED_CHANNEL_PRODUCTION_OUTRO_REQUIRED')


def attach(video,audio,*,ffmpeg,ffprobe):
    video=pathlib.Path(video);audio=pathlib.Path(audio)
    with wave.open(str(audio),'rb') as source:
        speech=source.getnframes()/source.getframerate()
        if source.getnchannels()!=1 or source.getsampwidth()!=2 or source.getframerate()<16000:raise ValueError('APPROVED_NARRATION_WAV_REQUIRED')
    probe=subprocess.run([ffprobe,'-v','error','-show_format','-of','json',str(video)],check=True,capture_output=True,text=True,timeout=15)
    duration=float(json.loads(probe.stdout)['format']['duration'])
    paced=max(speech,duration-1.5);tempo=speech/paced
    if not .75<=tempo<=1 or not 3.8<=speech<=duration-.12:raise ValueError('OUTRO_SPEECH_DURATION_OR_SILENT_TAIL_HELD')
    temporary=video.with_name(video.stem+'.narrated'+video.suffix)
    try:
        subprocess.run([ffmpeg,'-y','-v','error','-i',str(video),'-i',str(audio),'-map','0:v:0','-map','1:a:0',
            '-c:v','copy','-af',f'atempo={tempo:.9f},apad=whole_dur={duration:.6f}','-c:a','aac','-b:a','192k','-ar','48000',
            '-t',f'{duration:.6f}',str(temporary)],check=True,capture_output=True,timeout=60)
        subprocess.run([ffmpeg,'-v','error','-xerror','-i',str(temporary),'-f','null','-'],check=True,capture_output=True,timeout=40)
        os.replace(temporary,video)
    finally:temporary.unlink(missing_ok=True)
    return {'narration_audio_verified':True,'narration_sha256':file_sha(audio),'narration_seconds':speech,
        'paced_narration_seconds':paced,'pitch_preserving_tempo':tempo,
        'tail_seconds':duration-paced,'audio_carry_basis':'owner_approved_channel_chatterbox_narration','full_decode_checked':True}
