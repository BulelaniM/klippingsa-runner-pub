"""Conservative local public X/Twitter/TikTok URL metadata intake, without APIs.

One process-shared extraction at a time; no cookies, proxy rotation, login
bypass, media download, third-party downloader sites or anti-bot evasion.
Every failed extraction stops this intake for twelve hours by default.
"""
import datetime as dt
import json
import pathlib
import re
import subprocess
import sys
import time
import urllib.parse
from shared_quota import Deferred
from .core import canonical_url,normalize_item
from .search_state import RouterState,cache_key,count
from .http_safe import validate_public_url

def public_social_url(value):
    url=canonical_url(value);p=urllib.parse.urlsplit(url);host=p.hostname.removeprefix('www.')
    if p.scheme!='https' or p.port not in (None,443):raise ValueError('SOCIAL_HTTPS_REQUIRED')
    path=p.path.rstrip('/')
    valid=(host in {'x.com','twitter.com'} and re.fullmatch(r'/[A-Za-z0-9_]+/status/\d+',path)) or (
        host=='tiktok.com' and re.fullmatch(r'/@[A-Za-z0-9_.]+/video/\d+',path))
    if not valid:raise ValueError('PUBLIC_SOCIAL_POST_URL_REQUIRED')
    # Drop share/tracking parameters; do not accept arbitrary redirect links.
    return urllib.parse.urlunsplit((p.scheme,p.netloc,p.path,'',''))

class PublicSocialIntake:
    def __init__(self,root,cfg,*,clock=time.time,runner=subprocess.run,validator=validate_public_url):
        self.root=pathlib.Path(root);self.cfg=cfg;self.clock=clock;self.runner=runner;self.validator=validator
        self.state=RouterState(root)
        with self.state.db() as c:c.execute('''CREATE TABLE IF NOT EXISTS story_social_health(
            id INTEGER PRIMARY KEY,day TEXT NOT NULL,used INTEGER NOT NULL,next_at REAL NOT NULL,
            lease_until REAL NOT NULL,blocked_until REAL NOT NULL)''')

    def _reserve(self, health_id=1):
        now=self.clock();day=dt.datetime.fromtimestamp(now,dt.timezone.utc).date().isoformat()
        with self.state.db() as c:
            c.execute('BEGIN IMMEDIATE');row=c.execute('SELECT * FROM story_social_health WHERE id=?',(health_id,)).fetchone()
            used=count(row['used']) if row else 0
            if row:
                until=max(row['next_at'],row['lease_until'],row['blocked_until'])
                if until>now:raise Deferred('SOCIAL_BACKOFF',until)
                if row['day']!=day:used=0
            if used>=self.cfg['SOCIAL_DAILY_CAP']:raise Deferred('SOCIAL_DAILY_CAP')
            c.execute('INSERT OR REPLACE INTO story_social_health VALUES(?,?,?,?,?,?)',
                (health_id,day,used+1,now+self.cfg['SOCIAL_MIN_INTERVAL_SECONDS'],now+65,0))

    def metadata(self,url,deadline):
        url=public_social_url(url);key=cache_key('public_social_metadata',url)
        cached=self.state.cached(key,self.clock())
        if cached is not None:return cached['items'],False
        self._reserve()
        try:
            # Only the canonical public page is passed to the known local extractor.
            self.validator(url)
            command=[sys.executable,'-m','yt_dlp','--ignore-config','--dump-single-json','--skip-download','--no-playlist',
                '--no-warnings','--no-cache-dir','--socket-timeout','8','--retries','0','--extractor-retries','0',url]
            response=self.runner(command,capture_output=True,text=True,timeout=max(.1,min(30,deadline-time.monotonic())),
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if response.returncode or len(response.stdout)>2_000_000:raise ValueError('PUBLIC_METADATA_UNAVAILABLE')
            data=json.loads(response.stdout)
            if not isinstance(data,dict) or data.get('is_private') or data.get('availability') in {'private','premium_only','subscriber_only','needs_auth'}:
                raise ValueError('PUBLIC_METADATA_UNAVAILABLE')
            title=data.get('title') or data.get('description')
            if not isinstance(title,str) or not title.strip():raise ValueError('PUBLIC_METADATA_MISSING')
            date=None
            if data.get('upload_date'):
                date=dt.datetime.strptime(data['upload_date'],'%Y%m%d').replace(tzinfo=dt.timezone.utc).isoformat()
            row=normalize_item({'url':url,'title':title[:500],'snippet':str(data.get('description') or '')[:2000],
                'kind':'social','published_at':date,'author':str(data.get('uploader') or '')[:200],
                'rights_status':'LINK_ONLY','risk_flags':['PUBLIC_METADATA_ONLY','EVENT_DATE_UNVERIFIED']},'social')
            items=[row]
            self.state.cache(key,{'items':items},self.clock()+self.cfg['CACHE_TTL_SECONDS'])
            with self.state.db() as c:c.execute('UPDATE story_social_health SET lease_until=0 WHERE id=1')
            return items,True
        except Exception:
            # A denial, timeout, rate limit or parser failure stops all further attempts.
            # Never store response bodies/stderr, signed stream URLs or provider secrets.
            self.state.cache(key,{'items':[]},self.clock()+self.cfg['SOCIAL_FAILURE_COOLDOWN_SECONDS'])
            with self.state.db() as c:c.execute('UPDATE story_social_health SET lease_until=0,blocked_until=? WHERE id=1',
                (self.clock()+self.cfg['SOCIAL_FAILURE_COOLDOWN_SECONDS'],))
            raise Deferred('SOCIAL_PUBLIC_ACCESS_HELD') from None

    def search(self,query,deadline):
        if not self.cfg['SOCIAL_METADATA_ENABLED']:return []
        path=self.root/'inputs/social_urls.txt'
        if not path.exists():return []
        words=set(re.findall(r'\b[a-z]{3,}\b',query.lower()))-{'the','and','from','with'}
        results=[]
        for raw in path.read_text(encoding='utf-8-sig').splitlines()[:100]:
            if not raw.strip() or raw.lstrip().startswith('#'):continue
            try:url=public_social_url(raw.strip())
            except ValueError:continue
            items,requested=self.metadata(url,deadline)
            results.extend(r for r in items if words & set(re.findall(r'\b[a-z]{3,}\b',(r['title']+' '+r['snippet']).lower())))
            if requested:break  # At most one fresh post is contacted per router invocation.
        return results[:self.cfg['RESULT_LIMIT']]
