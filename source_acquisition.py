"""Opt-in source quality and process-shared bandwidth admission, independent of export."""
import contextlib
import datetime as dt
import json
import pathlib
import re
import shutil
import sqlite3
import subprocess
from newsroom.common import digest,file_sha,scoped,write_json,finite
from rights_guardian import require_permitted

DEFAULTS={'enabled':False,'SOURCE_DOWNLOAD_PREFERRED_HEIGHT':720,'SOURCE_DOWNLOAD_MAX_HEIGHT':1080,
          'per_file_bytes':268435456,'per_job_bytes':536870912,'daily_bytes':1073741824,
          'disk_headroom_bytes':2147483648,'cloud_transfer_enabled':False,'approved_sources':{}}


def settings(root):
    p=pathlib.Path(root)/'config/source_acquisition.json'
    cfg={**DEFAULTS,**(json.loads(p.read_text()) if p.is_file() else {})}
    if set(cfg)-set(DEFAULTS):raise ValueError('UNKNOWN_ACQUISITION_SETTING')
    for key in ('enabled','cloud_transfer_enabled'):
        if type(cfg[key]) is not bool:raise ValueError('BOOLEAN_SETTING_REQUIRED')
    for key in ('SOURCE_DOWNLOAD_PREFERRED_HEIGHT','SOURCE_DOWNLOAD_MAX_HEIGHT','per_file_bytes','per_job_bytes','daily_bytes','disk_headroom_bytes'):
        if type(cfg[key]) is not int or cfg[key]<=0:raise ValueError('POSITIVE_ACQUISITION_LIMIT_REQUIRED')
    if not 480<=cfg['SOURCE_DOWNLOAD_PREFERRED_HEIGHT']<=cfg['SOURCE_DOWNLOAD_MAX_HEIGHT']<=1080:raise ValueError('SOURCE_CEILING_INVALID')
    return cfg


def choose(metadata,cfg,*,detail_required=False):
    duration=finite(metadata.get('duration'),.001,86400)
    if metadata.get('availability') not in {None,'public','unlisted'}:raise ValueError('SOURCE_ACCESS_RESTRICTED')
    ceiling=cfg['SOURCE_DOWNLOAD_MAX_HEIGHT'] if detail_required else cfg['SOURCE_DOWNLOAD_PREFERRED_HEIGHT']
    videos=[];audios=[]
    for row in metadata.get('formats',[]):
        ident=str(row.get('format_id',''))
        if not re.fullmatch(r'[A-Za-z0-9_.-]{1,80}',ident):continue
        size=row.get('filesize') or (int(row['filesize_approx']*1.25) if row.get('filesize_approx') else None)
        if not size and row.get('tbr'):size=int(finite(row['tbr'],.001)*1000/8*duration*1.25)
        if not size:continue
        size=int(finite(size,1,1e13));r={**row,'estimated_bytes':size}
        if row.get('vcodec') not in {None,'none'} and row.get('width') and row.get('height'):
            short=min(int(row['width']),int(row['height']))
            if 0<short<=ceiling:videos.append(r)
        elif row.get('acodec') not in {None,'none'}:audios.append(r)
    if not videos:raise ValueError('NO_PERMITTED_FORMAT_WITHIN_SOURCE_CEILING')
    video=max(videos,key=lambda r:(min(r['width'],r['height']),r.get('tbr') or 0))
    streams=[video]
    if video.get('acodec') in {None,'none'} and metadata.get('audio_absent_verified') is not True:
        if not audios:raise ValueError('ORIGINAL_AUDIO_STREAM_REQUIRED')
        streams.append(max(audios,key=lambda r:r.get('abr') or r.get('tbr') or 0))
    size=sum(r['estimated_bytes'] for r in streams)
    if len(streams)>1:size=int(size*1.05)+4096
    if size>cfg['per_file_bytes']:raise ValueError('PER_FILE_BYTE_CEILING')
    return {'format_selector':'+'.join(r['format_id'] for r in streams),'estimated_bytes':size,
            'width':video['width'],'height':video['height'],'source_short_edge':min(video['width'],video['height']),
            'below_preferred':min(video['width'],video['height'])<cfg['SOURCE_DOWNLOAD_PREFERRED_HEIGHT'],
            'detail_justification_required':detail_required,'duration_seconds':duration,'audio_preserved':True,
            'transcode_requested':False,'export_profiles_unchanged':True,'upscale_requested':False,
            'streams':[{'id':r['format_id'],'bytes':r['estimated_bytes'],'vcodec':r.get('vcodec'),'acodec':r.get('acodec')} for r in streams]}


class Acquisition:
    def __init__(self,root,cfg=None):
        self.root=pathlib.Path(root).resolve();self.cfg=cfg or settings(root)
        self.path=scoped(root,'work/source_acquisition/ledger.db');self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.db() as c:c.execute('CREATE TABLE IF NOT EXISTS transfers(key TEXT PRIMARY KEY,job TEXT,day TEXT,reserved INTEGER,actual INTEGER,status TEXT,path TEXT,hash TEXT,plan TEXT)')
    @contextlib.contextmanager
    def db(self):
        c=sqlite3.connect(self.path,timeout=10)
        try:
            with c:yield c
        finally:c.close()
    def acquire(self,url,asset,metadata,fetch,*,job='manual',detail_reason=None,validate=None):
        if not self.cfg['enabled']:raise ValueError('ACQUISITION_DISABLED')
        require_permitted(asset,asset.get('context'))
        if asset.get('metadata_route_allowed') is not True:raise ValueError('AUTHORIZED_SOURCE_ROUTE_REQUIRED')
        if asset.get('source_page')!=url:raise ValueError('SOURCE_URL_PERMISSION_MISMATCH')
        plan=choose(metadata,self.cfg,detail_required=bool(detail_reason))
        plan['detail_reason']=detail_reason
        key=digest([url,asset['sha256'],plan['format_selector']]);day=dt.datetime.now(dt.timezone.utc).date().isoformat()
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE');old=c.execute('SELECT * FROM transfers WHERE key=?',(key,)).fetchone()
            if old:
                if old[5]=='COMPLETED' and pathlib.Path(old[6]).is_file() and file_sha(old[6])==old[7]:return pathlib.Path(old[6])
                raise ValueError('TRANSFER_ALREADY_RESERVED_OR_REQUIRES_REVIEW')
            daily=c.execute('SELECT coalesce(sum(max(reserved,coalesce(actual,0))),0) FROM transfers WHERE day=?',(day,)).fetchone()[0]
            per_job=c.execute('SELECT coalesce(sum(max(reserved,coalesce(actual,0))),0) FROM transfers WHERE job=?',(job,)).fetchone()[0]
            if daily+plan['estimated_bytes']>self.cfg['daily_bytes'] or per_job+plan['estimated_bytes']>self.cfg['per_job_bytes']:raise ValueError('BANDWIDTH_CEILING')
            if shutil.disk_usage(self.root).free-plan['estimated_bytes']<self.cfg['disk_headroom_bytes']:raise ValueError('DISK_HEADROOM_HOLD')
            c.execute('INSERT INTO transfers VALUES(?,?,?,?,NULL,?,NULL,NULL,?)',(key,job,day,plan['estimated_bytes'],'RESERVED',json.dumps(plan)))
        directory=scoped(self.root,'work/source_acquisition/'+key);directory.mkdir(exist_ok=True)
        try:
            path=scoped(self.root,fetch(plan,directory,min(self.cfg['per_file_bytes'],plan['estimated_bytes'])))
            actual=path.stat().st_size
            if actual>plan['estimated_bytes'] or actual>self.cfg['per_file_bytes']:raise ValueError('ACTUAL_BYTES_EXCEED_RESERVED_LIMIT')
            if validate:validate(path,plan)
            write_json(path.with_suffix(path.suffix+'.acquisition.json'),{'status':'VERIFIED_OFFLINE','source_url':url,
                'permission_source_sha256':asset['sha256'],'selected':plan,'actual_bytes':actual,'derived_sha256':file_sha(path),
                'source_resolution_is_not_export_resolution':True,'gpu_actions':0,'source_timestamps_transcoded':False})
            with self.db() as c:c.execute("UPDATE transfers SET actual=?,status='COMPLETED',path=?,hash=? WHERE key=?",(actual,str(path),file_sha(path),key))
            return path
        except Exception:
            # Preserve partial data/reservation for explicit reversible review;
            # never switch quality and download another full copy automatically.
            with self.db() as c:c.execute("UPDATE transfers SET status='HELD_REVIEW' WHERE key=?",(key,))
            raise


def configured_download(root,url,out_template,*,ytdlp='yt-dlp',job='manual',cfg=None):
    cfg=cfg or settings(root);asset=cfg['approved_sources'].get(url)
    if not cfg['enabled'] or not asset:raise ValueError('APPROVED_SOURCE_POLICY_REQUIRED')
    require_permitted(asset,asset.get('context')) # before metadata or media bytes
    if asset.get('metadata_route_allowed') is not True:raise ValueError('AUTHORIZED_SOURCE_ROUTE_REQUIRED')
    from sources.core import canonical_url
    canonical_url(url)
    result=subprocess.run([ytdlp,'--skip-download','--dump-single-json','--no-playlist','--no-warnings','--retries','0',url],capture_output=True,text=True,timeout=60)
    if result.returncode:raise ValueError('SOURCE_METADATA_UNAVAILABLE_NO_ROUTE_FALLBACK')
    metadata=json.loads(result.stdout)
    def fetch(plan,directory,cap):
        target=directory/'source.%(ext)s'
        run=subprocess.run([ytdlp,'--no-playlist','--no-warnings','--retries','0','--fragment-retries','0',
            '--max-filesize',str(cap),'-f',plan['format_selector'],'--merge-output-format','mp4','-o',str(target),url],capture_output=True,timeout=600)
        if run.returncode:raise ValueError('SOURCE_TRANSFER_HELD_NO_AUTOMATIC_REDOWNLOAD')
        files=[p for p in directory.iterdir() if p.suffix in {'.mp4','.mkv','.webm'}]
        if len(files)!=1:raise ValueError('SOURCE_RESULT_AMBIGUOUS')
        source=files[0]
        if source.suffix!='.mp4':
            remux=directory/'remux.mp4'
            process=subprocess.run(['ffmpeg','-y','-v','error','-i',str(source),'-map','0','-c','copy',str(remux)],capture_output=True,timeout=180)
            if process.returncode:raise ValueError('LOSSLESS_REMUX_UNAVAILABLE')
            write_json(directory/'remux_provenance.json',{'source_sha256':file_sha(source),'derived_sha256':file_sha(remux),'codecs_copied':True})
            source=remux
        return source
    def validate(path,plan):
        from media_ingestion import probe_media
        observed=probe_media(path)
        if not observed['has_audio'] or (observed['width'],observed['height'])!=(plan['width'],plan['height']):raise ValueError('SOURCE_STREAM_INTEGRITY_HOLD')
        if abs(observed['duration_seconds']-plan['duration_seconds'])>.25:raise ValueError('SOURCE_TIMING_CHANGED')
    source=Acquisition(root,cfg).acquire(url,asset,metadata,fetch,job=job,detail_reason=asset.get('detail_reason'),validate=validate)
    destination=scoped(root,str(out_template).replace('%(ext)s',source.suffix.lstrip('.')))
    if destination.exists():
        if file_sha(destination)!=file_sha(source):raise ValueError('EXISTING_SOURCE_CONFLICT')
    else:destination.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,destination)
    shutil.copy2(source.with_suffix(source.suffix+'.acquisition.json'),destination.with_suffix(destination.suffix+'.acquisition.json'))
    return destination
