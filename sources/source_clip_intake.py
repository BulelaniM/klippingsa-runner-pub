"""Bounded public short intake, reusing yt-dlp, SQLite and installed OpenCV.

No cookies, external downloader or model downloads.
Platform captions are marked as such; face presence never establishes identity.
"""
import datetime as dt
import json
import pathlib
import re
import subprocess
import sys
import time
from newsroom.common import digest,write_json,file_sha,scoped
from shared_quota import Deferred
from .social_intake import PublicSocialIntake

def face_presence(path):
    import cv2
    cv2.setNumThreads(1)
    detector=cv2.CascadeClassifier(cv2.data.haarcascades+'haarcascade_frontalface_default.xml')
    if detector.empty():return False
    capture=cv2.VideoCapture(str(path));hits=0
    try:
        count=capture.get(cv2.CAP_PROP_FRAME_COUNT)
        for fraction in (.2,.5,.8):
            capture.set(cv2.CAP_PROP_POS_FRAMES,max(0,int(count*fraction)))
            ok,frame=capture.read()
            if not ok:continue
            height,width=frame.shape[:2];frame=cv2.resize(frame,(640,max(1,int(height*640/width))))
            boxes=detector.detectMultiScale(cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY),scaleFactor=1.1,minNeighbors=5,minSize=(30,30))
            hits+=int(len(boxes)>0)
    finally:capture.release()
    return hits>=2

class SourceClipIntake:
    def __init__(self,root,cfg,*,runner=subprocess.run,detector=face_presence,clock=time.time,klippingsa_only=False):
        self.root=pathlib.Path(root);self.cfg=cfg;self.runner=runner;self.detector=detector;self.clock=clock
        self.admission=PublicSocialIntake(root,cfg,clock=clock,runner=runner)
        self.health_id=2 if klippingsa_only else 1

    def enrich(self,item):
        from klippingsa_drama_research import HD_VIDEO_FORMAT, require_hd_video

        url=item.get('canonical_url') or item['url']
        if not re.fullmatch(r'https://www\.youtube\.com/watch\?v=[A-Za-z0-9_-]{11}',url):return item
        identity=url.rsplit('=',1)[-1]
        key=digest(['klippingsa_source_short_hd' if self.health_id==2 else 'source_short_v1',url])
        cached=self.admission.state.cached(key,self.clock())
        if cached:
            if cached.get('unavailable'):raise Deferred('PUBLIC_CLIP_BACKOFF',cached['retry_at'])
            media=cached['item']['media_assets'][0]
            if file_sha(scoped(self.root,media['path']))!=media['sha256']:raise ValueError('CACHED_SOURCE_CHANGED')
            if self.health_id == 2:
                require_hd_video(scoped(self.root, media['path']))
            return cached['item']
        self.admission._reserve(self.health_id)
        directory=scoped(self.root,'work/source_clip_intake/'+identity);directory.mkdir(parents=True,exist_ok=True)
        provider_blocked=False
        try:
            is_klippingsa = self.health_id == 2
            path=directory/('source_hd.mp4' if is_klippingsa else 'source.mp4')
            filesize = '64M' if is_klippingsa else '25M'
            formats = (HD_VIDEO_FORMAT if is_klippingsa else
                       'best[ext=mp4][width<=1280][height<=1280][acodec!=none][vcodec!=none]/'
                       'bv[ext=mp4][vcodec^=avc1][width<=1280][height<=1280]+ba[ext=m4a]')
            command=[sys.executable,'-m','yt_dlp','--ignore-config','--no-playlist','--no-warnings','--no-cache-dir',
                '--socket-timeout','8','--retries','0','--extractor-retries','0','--fixup','never',
                '--match-filter','duration >= 28 & duration <= 55 & age_limit = 0','--max-filesize',filesize,
                *(['-S', 'res:1080'] if is_klippingsa else []), '-f', formats,
                '--merge-output-format','mp4',
                '--write-auto-sub','--write-sub','--sub-langs','en.*','--sub-format','json3','--write-info-json',
                '-o',str(path),url]
            result=self.runner(command,capture_output=True,text=True,timeout=50,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            provider_blocked=bool(re.search(r'429|too many requests|rate.limit|captcha|not a bot|sign in to confirm',
                                           getattr(result,'stderr','') or '',re.I))
            if result.returncode or not path.is_file() or not 0<path.stat().st_size<=int(filesize[:-1])*1024*1024:raise ValueError('PUBLIC_SHORT_UNAVAILABLE')
            if is_klippingsa:
                require_hd_video(path)
            info=path.with_suffix('.info.json')
            if not info.is_file() or info.stat().st_size>2_000_000:raise ValueError('PUBLIC_METADATA_REQUIRED')
            metadata=json.loads(info.read_text(encoding='utf-8'))
            duration=float(metadata.get('duration') or 0)
            if not 28<=duration<=55 or metadata.get('age_limit',0)!=0 or metadata.get('availability') not in {None,'public'}:raise ValueError('PUBLIC_SHORT_ONLY')
            if re.search(r'\b(?:music video|official audio|lyrics|dance challenge)\b',str(metadata.get('title','')),re.I):raise ValueError('SPOKEN_SOURCE_REQUIRED')
            rows=[]
            for subtitle in directory.glob(path.stem + '.*.json3' if is_klippingsa else '*.json3'):
                if subtitle.stat().st_size>2_000_000:continue
                for event in json.loads(subtitle.read_text(encoding='utf-8')).get('events',[]):
                    text=' '.join(''.join(seg.get('utf8','') for seg in event.get('segs',[])).split())
                    start=float(event.get('tStartMs',0))/1000;end=min(duration,start+float(event.get('dDurationMs',0))/1000)
                    if text and 0<=start<end:rows.append([start,end,text])
                if rows:break
            if not rows or not self.detector(path):raise ValueError('CAPTIONS_AND_VISIBLE_PERSON_REQUIRED')
            text=' '.join(r[2] for r in sorted(rows))
            if not 8<=len(text.split()) or len(text)>1000:raise ValueError('BOUNDED_CAPTION_CONTEXT_REQUIRED')
            date=metadata.get('upload_date')
            if not re.fullmatch(r'\d{8}',str(date or '')):raise ValueError('SOURCE_UPLOAD_DATE_REQUIRED')
            published=dt.datetime.strptime(date,'%Y%m%d').replace(tzinfo=dt.timezone.utc).isoformat()
            published_epoch=dt.datetime.fromisoformat(published).timestamp()
            if published_epoch>self.clock()+86400:raise ValueError('SOURCE_DATE_UNTRUSTED')
            sha=file_sha(path);proof=directory/'camera_context.json'
            write_json(proof,{'speaker_visible':True,'timing_verified':True,'verbatim_transcript':text,'source_sha256':sha,
                'visual_basis':'face_presence_in_two_of_three_frames','speaker_identity_verified':False,
                'transcript_basis':'platform_captions_not_independent_audio_transcription','full_original_upload':True})
            asset={'id':identity,'path':str(path.relative_to(self.root)),'sha256':sha,'kind':'video','source_page':url,
                'speaker':metadata.get('uploader') or 'Source channel audio','attribution':metadata.get('uploader') or url,
                'source_date':published[:10],'source_duration':duration,'whole_original_short':True,
                'editorial_channel':'klippingsa','transcript':[[0,duration,text]],'caption_basis':'platform_captions_unverified_words'}
            enriched={**item,'snippet':text,'published_at':published,'outlet':metadata.get('uploader') or item.get('author') or 'Source channel',
                'author':metadata.get('uploader') or item.get('author') or 'Source channel','camera_context_proof':{'path':str(proof.relative_to(self.root)),'sha256':file_sha(proof)},
                'media_assets':[asset],'transcript_phrase':' '.join(text.split()[:10]),
                'clip_identifiers':{'guest':metadata.get('creator') or '', 'show':metadata.get('series') or '', 'handle':metadata.get('uploader_id') or ''}}
            if self.clock()-published_epoch>self.cfg['ARCHIVAL_DELTA_DAYS']*86400 and item.get('new_development') is not True:
                enriched['archival_status']='ARCHIVAL_RESURFACED'
            self.admission.state.cache(key,{'item':enriched},self.clock()+86400)
            with self.admission.state.db() as c:
                c.execute('UPDATE story_social_health SET lease_until=0 WHERE id=?',(self.health_id,))
            return enriched
        except Exception as exc:
            retry=self.clock()+self.cfg['SOCIAL_FAILURE_COOLDOWN_SECONDS']
            self.admission.state.cache(key,{'unavailable':True,'retry_at':retry},retry)
            shared_pause=retry if self.health_id==1 or provider_blocked or isinstance(exc,subprocess.TimeoutExpired) else 0
            with self.admission.state.db() as c:
                c.execute('UPDATE story_social_health SET lease_until=0,blocked_until=? WHERE id=?',(shared_pause,self.health_id))
            reason=str(exc)
            if self.health_id!=2 or not re.fullmatch(r'[A-Z0-9_]{3,80}',reason):
                reason='PUBLIC_CLIP_ACCESS_OR_CONTEXT_WAIT'
            raise Deferred(reason,retry) from None
