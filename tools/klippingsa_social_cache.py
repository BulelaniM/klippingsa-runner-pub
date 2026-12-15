"""Channel-local, hash-checked media cache. Never stores browser cookies or tokens."""
from pathlib import Path
from datetime import datetime,timezone
import hashlib
import json
import sys
import uuid
from urllib.parse import urlsplit,urlunsplit,parse_qs,urlencode

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from klippingsa_story_paths import Storage


def canonical_post(url):
    parts=urlsplit(str(url))
    host=(parts.hostname or '').lower().removeprefix('www.')
    if parts.scheme!='https' or parts.username or parts.password or host not in {
        'x.com','twitter.com','instagram.com','tiktok.com','youtube.com','youtu.be'}:
        raise ValueError('Cache requires a canonical public social/video URL')
    host='x.com' if host=='twitter.com' else host
    query=urlencode({'v':parse_qs(parts.query)['v'][0]}) if host=='youtube.com' and 'v' in parse_qs(parts.query) else ''
    return urlunsplit(('https',host,parts.path.rstrip('/'),query,''))


class SocialCache:
    def __init__(self,storage=None):
        self.storage=storage or Storage()
        self.index=self.storage.output('cache/social_sources/index.json')

    def read(self):
        if not self.index.exists():return {'schema':'klippingsa.social_cache.v1','channel':'klippingsa','sources':{}}
        value=json.loads(self.index.read_text(encoding='utf-8'))
        if value.get('channel')!='klippingsa':raise ValueError('Social cache channel mismatch')
        return value

    def register(self,url,media_path,*,owner,platform,posted_at=None,review_status='UNREVIEWED',metadata_path=None):
        url=canonical_post(url);path=self.storage.input(media_path)
        sha=hashlib.sha256(path.read_bytes()).hexdigest()
        row={'canonical_url':url,'platform':platform,'owner':owner,'posted_at':posted_at,
            'media_path':str(path),'media_sha256':sha,'bytes':path.stat().st_size,
            'cached_at_utc':datetime.now(timezone.utc).isoformat(),'review_status':review_status,
            'availability_now':'NOT_RECHECKED; retained source snapshot','credentials_stored':False}
        if metadata_path:
            metadata=self.storage.input(metadata_path)
            row.update(metadata_path=str(metadata),metadata_sha256=hashlib.sha256(metadata.read_bytes()).hexdigest())
        index=self.read();versions=index['sources'].setdefault(url,[])
        if not any(v['media_sha256']==sha for v in versions):versions.append(row)
        self.index.parent.mkdir(parents=True,exist_ok=True)
        temporary=self.index.with_name('index_'+uuid.uuid4().hex+'.tmp')
        temporary.write_text(json.dumps(index,indent=2),encoding='utf-8');temporary.replace(self.index)
        return row

    def lookup(self,url):
        versions=self.read()['sources'].get(canonical_post(url),[])
        if not versions:return None
        record=versions[-1];path=self.storage.input(record['media_path'])
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=record['media_sha256']:
            raise ValueError('Cached source changed or is missing; existing files preserved')
        return {**record,'cache_hit':True,'network_request_performed':False}
