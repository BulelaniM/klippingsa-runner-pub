"""Local audio-first card/play/excerpt/analysis sequence; no external fetches."""
import json
import pathlib
import subprocess
import wave
from PIL import Image,ImageDraw
from newsroom.common import file_sha,write_json,guard_write
from rights_guardian import social_asset_decision


def render(post,card,media,audio,output,*,enabled=False,excerpt_enabled=False,privacy_enabled=False,caption_filter=None):
    if not enabled:return {'status':'DISABLED'}
    if not excerpt_enabled:raise ValueError('EXCERPT_USE_DISABLED')
    if any(social_asset_decision(post,k)['status']!='APPROVED_USE' for k in ('video','audio')):raise ValueError('SEPARATE_VIDEO_AND_AUDIO_RIGHTS_REQUIRED')
    if post['privacy'].get('status')!='CLEAR' or post['privacy'].get('regions') or post['privacy'].get('detail_sufficient') is not True:
        raise ValueError('MOVING_PRIVACY_REDACTION_NEEDS_REVIEW')
    path=pathlib.Path(media)
    if file_sha(path)!=post['assets']['video']['sha256']:raise ValueError('SOCIAL_VIDEO_HASH_CHANGED')
    if file_sha(path)!=post['assets']['audio']['sha256']:raise ValueError('SOURCE_AUDIO_PERMISSION_HASH_MISMATCH')
    if card.get('source_sha256')!=post['sha256'] or file_sha(card['path'])!=card['sha256']:raise ValueError('SOCIAL_CARD_CHANGED')
    with wave.open(str(audio),'rb') as a:duration=a.getnframes()/a.getframerate()
    if duration<3:raise ValueError('AUDIO_FIRST_SEQUENCE_TOO_SHORT')
    excerpt=post['assets']['video'].get('excerpt',{})
    if excerpt.get('sentence_complete') is not True or excerpt.get('context_verified') is not True or not excerpt.get('transcript_sha256'):
        raise ValueError('CONTEXT_PRESERVING_EXCERPT_BOUNDARIES_REQUIRED')
    clip_start=float(excerpt['start']);clip_end=float(excerpt['end'])
    if not 0<=clip_start<clip_end:raise ValueError('EXCERPT_BOUNDARIES_INVALID')
    total=duration+.4;start=1.5;end=start+clip_end-clip_start
    if end>duration-1:raise ValueError('AUDIO_FIRST_TIMELINE_NEEDS_LONGER_NARRATION')
    output=guard_write(output);output.parent.mkdir(parents=True,exist_ok=True)
    cursor=output.with_suffix('.cursor.png');im=Image.new('RGBA',(100,100));d=ImageDraw.Draw(im)
    d.polygon([(5,5),(5,70),(22,54),(37,85),(50,78),(35,48),(60,48)],fill='white',outline='black',width=3);im.save(cursor)
    w,h=card['dimensions']
    from social_post_cards import font
    provenance=output.with_suffix('.provenance.png');badge=Image.new('RGBA',(w,140),(10,16,24,230));draw=ImageDraw.Draw(badge)
    draw.text((65,25),'SYNTHETIC TEST MEDIA' if post['fixture'] else 'Attributed source excerpt',font=font(34),fill='white')
    draw.text((65,80),post['source_url'],font=font(26),fill='#edc35b');badge.save(provenance)
    ripple=output.with_suffix('.ripple.png');ring=Image.new('RGBA',(110,110));ImageDraw.Draw(ring).ellipse((5,5,105,105),outline='#edc35b',width=8);ring.save(ripple)
    graph=(f'[0:v]scale={w}:{h},setsar=1[base];'
        f'[2:v]trim=start={clip_start}:end={clip_end},scale={w}:{h-180}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih+140)/2:color=black,setsar=1,'
        f'setpts=PTS-STARTPTS+{start}/TB[clip];'
        f'[base][clip]overlay=enable=\'between(t,{start},{end})\':eof_action=pass[v];'
        f'[v][1:v]overlay=x=\'if(lt(t,1.2),{w}*.6+({w}-210-{w}*.6)*t/1.2,{w}-210)\':'
        f'y=\'if(lt(t,1.2),{h}*.6+(220-{h}*.6)*t/1.2,220)\':enable=\'lt(t,1.5)\'[cursorv];'
        f'[cursorv][5:v]overlay=x={w}-220:y=190:enable=\'between(t,1.2,1.5)\'[clicked];'
        f'[clicked][4:v]overlay=x=0:y=0:enable=\'between(t,{start},{end})\'[outv];'
        f'[3:a]apad=pad_dur=0.4[narr];[2:a]atrim=start={clip_start}:end={clip_end},asetpts=PTS-STARTPTS,adelay=1500|1500,volume=0.15[orig];'
        '[narr][orig]amix=inputs=2:duration=longest:normalize=0,acompressor=threshold=0.18:ratio=3:attack=5:release=100,loudnorm=I=-14:TP=-2:LRA=11[outa]')
    video_label='[outv]'
    if caption_filter:
        graph+=';[outv]'+caption_filter+'[captioned]';video_label='[captioned]'
    command=['ffmpeg','-y','-v','error','-loop','1','-i',str(card['path']),'-loop','1','-i',str(cursor),
             '-i',str(media),'-i',str(audio),'-loop','1','-i',str(provenance),'-loop','1','-i',str(ripple),'-filter_complex_threads','1','-filter_complex',graph,
             '-map',video_label,'-map','[outa]','-t',str(total),'-r','25','-c:v','libx264','-preset','veryfast','-crf','22',
             '-threads','2','-pix_fmt','yuv420p','-c:a','aac','-b:a','192k',str(output)]
    run=subprocess.run(command,capture_output=True,timeout=180)
    if run.returncode:raise ValueError('SOCIAL_TRANSITION_RENDER_FAILED: '+run.stderr.decode(errors='replace')[-500:])
    decode=subprocess.run(['ffmpeg','-v','error','-xerror','-i',str(output),'-f','null','-'],capture_output=True,timeout=120)
    if decode.returncode:raise ValueError('SOCIAL_TRANSITION_DECODE_FAILED')
    from audio_mastering import master
    mastered=master(output,enabled=True)
    result={'status':'VERIFIED_OFFLINE','path':str(output),'sha256':file_sha(output),'dimensions':[w,h],
       'source_sha256':post['sha256'],'media_sha256':file_sha(media),'audio_sha256':file_sha(audio),
       'audio_seconds':duration,'total_seconds':total,'cursor_is_simulated':True,'automatic_platform_interaction':False,
       'timing':[{'kind':'source_card_simulated_cursor','start':0,'end':start},{'kind':'permitted_excerpt','start':start,'end':end},
                 {'kind':'return_to_attributed_claim_analysis','start':end,'end':total}],
       'speech_tail_seconds':.4,'full_decode_exit_code':decode.returncode,'fixture':post['fixture'],
       'mastered_audio':mastered,'final_production_audio_qa_required':True}
    write_json(output.with_suffix('.timing.json'),result);return result
