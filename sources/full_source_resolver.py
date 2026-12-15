"""Local, bounded metadata/subtitle/window resolver. Never guesses a full source."""
import datetime as dt
import difflib
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import time
from newsroom.common import digest,guard_write,file_sha
from shared_quota import Deferred
from .search_state import RouterState

def normalized(text):return ' '.join(re.findall(r'\w+',str(text).lower()))

def extract_identifiers(metadata,transcript):
    available=' '.join(str(metadata.get(k) or '') for k in ('watermark_text','uploader','description'))
    handle=re.search(r'@[A-Za-z0-9_.]{2,}',available)
    text=' '.join(str(r.get('text','')) if isinstance(r,dict) else str(r[2]) for r in transcript)
    tokens=text.split()
    return {'identifiers':{'guest':metadata.get('guest') or '', 'show':metadata.get('show') or metadata.get('series') or '',
            'handle':handle.group(0) if handle else ''},'phrase':' '.join(tokens[:10]) if len(tokens)>=8 else None,
            'basis':'available_metadata_and_timed_transcript_only'}

def fuzzy_phrase(phrase,rows,minimum=88):
    target=normalized(phrase);n=len(target.split());matches=[]
    if not 8<=n<=12:return None
    for i in range(len(rows)):
        for end in range(i+1,min(len(rows),i+8)+1):
            text=normalized(' '.join(r['text'] for r in rows[i:end]))
            tokens=text.split()
            # A subtitle event may contain several phrases; compare rolling word windows.
            for start in range(max(1,len(tokens)-n+3)):
                for length in (n-1,n,n+1):
                    score=100*difflib.SequenceMatcher(None,target,' '.join(tokens[start:start+length])).ratio()
                    if score>=minimum:matches.append((score,rows[i]['start'],rows[end-1]['end']))
    if not matches:return None
    score,start,end=max(matches,key=lambda m:(m[0],-(m[2]-m[1]),-m[1]))
    return {'score':round(score,2),'start':start,'end':end}

def chronological_check(clip_date=None,full_date=None,news_date=None,*,new_development=False,delta_days=30,event_date=None):
    dates=[]
    for value in (clip_date,full_date,news_date,event_date):
        try:dates.append(dt.datetime.fromisoformat(str(value).replace('Z','+00:00')).date())
        except ValueError:pass
    archival=len(dates)>1 and (max(dates)-min(dates)).days>delta_days and not new_development
    return {'status':'ARCHIVAL_RESURFACED' if archival else 'CHRONOLOGY_UNKNOWN' if len(dates)<2 else 'NO_LARGE_DATE_GAP_DETECTED',
        'breaking_allowed':not archival and event_date is not None,
        'date_basis':'event_date' if event_date else 'upload_or_mention_dates_not_event_proof',
        'earliest_known':min(dates).isoformat() if dates else None}

class FullSourceResolver:
    def __init__(self,root,*,runner=subprocess.run,clock=time.time,minimum=88,padding_before=8,padding_after=12,archival_delta_days=30):
        self.root=pathlib.Path(root);self.runner=runner;self.clock=clock;self.state=RouterState(root)
        self.minimum=minimum;self.before=padding_before;self.after=padding_after;self.delta=archival_delta_days
        with self.state.db() as c:c.execute('CREATE TABLE IF NOT EXISTS source_resolver_calls(id TEXT PRIMARY KEY,day TEXT,at REAL)')

    def _run(self,args):
        day=dt.datetime.fromtimestamp(self.clock(),dt.timezone.utc).date().isoformat()
        import uuid
        with self.state.db() as c:
            c.execute('BEGIN IMMEDIATE')
            if c.execute('SELECT count(*) FROM source_resolver_calls WHERE day=?',(day,)).fetchone()[0]>=12:raise Deferred('SOURCE_RESOLVER_DAILY_CAP')
            if c.execute('SELECT 1 FROM source_resolver_calls WHERE at>?',(self.clock()-3,)).fetchone():raise Deferred('SOURCE_RESOLVER_PACING')
            c.execute('INSERT INTO source_resolver_calls VALUES(?,?,?)',(uuid.uuid4().hex,day,self.clock()))
        result=self.runner([sys.executable,'-m','yt_dlp','--ignore-config','--no-warnings','--socket-timeout','8',
            '--retries','0','--extractor-retries','0',*args],capture_output=True,text=True,timeout=45,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if result.returncode or len(result.stdout)>2_000_000:raise ValueError('SOURCE_ACCESS_UNAVAILABLE')
        return result.stdout

    def resolve(self,identifiers,phrase,*,selected=False,clip_date=None,news_date=None,new_development=False):
        key=digest(['full_source_v1',identifiers,phrase,selected,clip_date,news_date,new_development])
        cached=self.state.cached(key,self.clock())
        if cached:
            if not cached.get('path') or file_sha(self.root/cached['path'])==cached.get('sha256'):return cached
        result={'status':'UNRESOLVED','reason':'NO_CONFIDENT_CONTEXT_MATCH'}
        try:
            if not 8<=len(normalized(phrase).split())<=12:raise ValueError('EIGHT_TO_TWELVE_WORD_PHRASE_REQUIRED')
            query=' '.join(str(identifiers.get(k,'')).strip() for k in ('guest','show','handle'))+' full episode'
            metadata_key=digest(['full_source_search',query])
            candidates=self.state.cached(metadata_key,self.clock())
            if candidates is None:
                candidates=[json.loads(line) for line in self._run(['--dump-json','--skip-download','--flat-playlist','ytsearch5:'+query]).splitlines()][:5]
                self.state.cache(metadata_key,candidates,self.clock()+21600)
            matches=[]
            for candidate in candidates:
                identity=candidate.get('id','')
                if not re.fullmatch('[A-Za-z0-9_-]{11}',identity):continue
                url='https://www.youtube.com/watch?v='+identity
                subtitle_key=digest(['full_source_subtitles',url]);rows=self.state.cached(subtitle_key,self.clock())
                if rows is None:
                    directory=guard_write(self.root/'work/source_resolver');directory.mkdir(parents=True,exist_ok=True)
                    with tempfile.TemporaryDirectory(dir=directory) as temporary:
                        self._run(['--skip-download','--write-auto-sub','--write-sub','--sub-langs','en.*','--sub-format','json3','-o',str(pathlib.Path(temporary)/'source.%(ext)s'),url])
                        rows=[]
                        for file in pathlib.Path(temporary).glob('*.json3'):
                            if file.stat().st_size>2_000_000:continue
                            for event in json.loads(file.read_text(encoding='utf-8')).get('events',[]):
                                text=''.join(seg.get('utf8','') for seg in event.get('segs',[])).strip()
                                if text:rows.append({'start':event['tStartMs']/1000,'end':(event['tStartMs']+event.get('dDurationMs',0))/1000,'text':text})
                        rows.sort(key=lambda r:r['start']);self.state.cache(subtitle_key,rows,self.clock()+86400)
                match=fuzzy_phrase(phrase,rows,self.minimum)
                if match:matches.append({**match,'candidate':candidate,'source_url':url})
            matches.sort(key=lambda m:-m['score'])
            if not matches or (len(matches)>1 and matches[0]['score']-matches[1]['score']<3):raise ValueError('AMBIGUOUS_OR_MISSING_MATCH')
            best=matches[0];candidate=best.pop('candidate');date=candidate.get('upload_date')
            if date and re.fullmatch(r'\d{8}',date):date=dt.datetime.strptime(date,'%Y%m%d').date().isoformat()
            result={'status':'RESOLVED_METADATA','match':best,'window_start':max(0,best['start']-self.before),'window_end':best['end']+self.after,
                'chronology':chronological_check(clip_date,date,news_date,new_development=new_development,delta_days=self.delta),
                'downloaded':False}
            if selected:
                directory=guard_write(self.root/'work/source_resolver'/key[:20]);directory.mkdir(parents=True,exist_ok=True)
                path=directory/'window.mp4'
                self._run(['--download-sections',f"*{result['window_start']}-{result['window_end']}",'--force-keyframes-at-cuts',
                    '--merge-output-format','mp4','-o',str(path),best['source_url']])
                if not path.is_file():raise ValueError('SOURCE_WINDOW_MISSING')
                result.update(status='RESOLVED_WINDOW',path=str(path.relative_to(self.root)),sha256=file_sha(path),downloaded=True)
        except Deferred:raise
        except Exception:result={'status':'UNRESOLVED','reason':'PUBLIC_SOURCE_UNAVAILABLE_OR_MATCH_UNPROVEN','fallback':'NATIVE_EVIDENCE_GRAPHIC'}
        self.state.cache(key,result,self.clock()+21600)
        return result
