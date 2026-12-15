"""Shared-quota Creative Commons discovery; third-party rights concerns stay held."""
import datetime as dt
import hashlib
import json
import pathlib
import re
from newsroom.common import digest,write_json


def service(root,channel='klippingsa'):
    from channel_auth import verify
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    root=pathlib.Path(root)
    proof=verify(root,channel,root/'client_secret.json')
    if proof['status']!='VERIFIED_LIVE':raise ValueError('LIVE_SOURCE_ACCOUNT_IDENTITY_REQUIRED')
    credentials=Credentials.from_authorized_user_file(str(root/'config/oauth'/channel/'token.local.json'))
    return build('youtube','v3',credentials=credentials,cache_discovery=False),proof


def license_screen(item,root=None):
    snippet=item.get('snippet',{});status=item.get('status',{});details=item.get('contentDetails',{})
    description=snippet.get('description','');title=snippet.get('title','')
    issues=[]
    if status.get('license')!='creativeCommon':issues.append('EXPLICIT_REUSE_LICENSE_REQUIRED')
    if status.get('privacyStatus')!='public':issues.append('PUBLIC_SOURCE_REQUIRED')
    if details.get('licensedContent') is True:issues.append('CONTENT_OWNER_RIGHTS_REVIEW_REQUIRED')
    if re.search(r'(?im)\b(?:music\s*:|song\s*:|soundtrack|footage\s+(?:from|courtesy)|all rights reserved|no re.?uploads?|copyright\s+\S)',description):
        issues.append('THIRD_PARTY_OR_RESTRICTED_RIGHTS_REVIEW_REQUIRED')
    if re.search(r'(?i)\b(?:reaction|reacts|compilation|parody|tribute|music video)\b',title):
        issues.append('DERIVATIVE_SOURCE_REVIEW_REQUIRED')
    from editorial_reuse import settings
    if settings(root).get('permission_required') is False:
        issues=[i for i in issues if i=='PUBLIC_SOURCE_REQUIRED']
        return {'status':'EDITORIAL_SOURCE_CANDIDATE' if not issues else 'BLOCKED_ACCESS','issues':issues,
            'permission_verified':False,'editorial_channel':'klippingsa','embedded_assets_automatically_cleared':False}
    return {'status':'SOURCE_LICENSE_CANDIDATE' if not issues else 'BLOCKED_RIGHTS','issues':issues,
            'license':'CC_BY_UPLOADER_ASSERTION' if status.get('license')=='creativeCommon' else None,
            'embedded_assets_automatically_cleared':False}


def discover(root,query='South Africa podcast interview',limit=20,*,publisher_id=None,trend_storage=None,published_after=None):
    from channel_policy import YouTubeQuotaLedger
    from shared_quota import Ledger
    root=pathlib.Path(root).resolve();cache=Ledger(root/'work/research/shared_quota.sqlite3')
    from editorial_reuse import settings
    editorial=settings(root).get('permission_required') is False
    cache_key=('youtube_editorial_intake:' if editorial else 'youtube_cc_intake:')+digest(
        [query,publisher_id] if publisher_id else query)
    if trend_storage is not None:
        cache_key+=':klippingsa_trend_first'
    if published_after is not None:
        cache_key+=':'+digest(published_after)
    old=cache.cached(cache_key)
    if old:return {**old,'cache_hit':True}
    yt,identity=service(root)
    quota=YouTubeQuotaLedger(root/'work/research/youtube_quota.sqlite3',identity['project_id'])
    quota.reserve('search.list',channel_id=identity['observed_channel_id'])
    filters={} if editorial else {'videoLicense':'creativeCommon'}
    if publisher_id:
        if not re.fullmatch(r'UC[A-Za-z0-9_-]{22}',publisher_id):
            raise ValueError('INVALID_YOUTUBE_SOURCE_CHANNEL')
        filters.update(channelId=publisher_id,videoDuration='short')
    if query:
        filters['q']=query
    if published_after is not None:
        filters['publishedAfter']=published_after
    elif trend_storage is None:
        filters['publishedAfter']=(dt.datetime.now(dt.timezone.utc)-dt.timedelta(days=14)).isoformat().replace('+00:00','Z')
    response=yt.search().list(part='snippet',type='video',**filters,
        maxResults=min(25,limit),order='date' if publisher_id else 'relevance',safeSearch='strict').execute()
    ids=[x['id']['videoId'] for x in response.get('items',[])]
    items=[]
    if ids:
        quota.reserve('videos.list',channel_id=identity['observed_channel_id'])
        items=yt.videos().list(part='snippet,status,contentDetails',id=','.join(ids)).execute().get('items',[])
    rows=[]
    for item in items:
        observed={'id':item['id'],'snippet':item['snippet'],'status':item['status'],'contentDetails':item['contentDetails']}
        relative=pathlib.Path('work/source_intake')/item['id']/'youtube_metadata.json'
        path=root/relative if trend_storage is None else trend_storage.output(pathlib.Path('research')/relative)
        write_json(path,observed)
        rows.append({'video_id':item['id'],'title':item['snippet']['title'],'uploader_id':item['snippet']['channelId'],
            'uploader':item['snippet']['channelTitle'],'published':item['snippet']['publishedAt'],'source_url':'https://www.youtube.com/watch?v='+item['id'],
            'metadata_path':str(relative if trend_storage is None else path),'metadata_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
            'duration':item['contentDetails'].get('duration'),'rights_screen':license_screen(item,root)})
        if trend_storage is not None:
            rows[-1]['description']=str(item['snippet'].get('description') or '')[:1800]
    result={'status':'DISCOVERED_NOT_CLEARED','query':query,'candidates':rows,'cache_hit':False,'provider_requests':2 if ids else 1}
    cache.cache(cache_key,result,21600)
    if trend_storage is None:
        write_json(root/'reports/autonomous_production_20261027/youtube_current_intake.json',result)
    return result


def video_search_with_fallback(root, storage, *, primary=None, public_search=None):
    """Use public search for leads when the authenticated project runs out of search quota."""
    primary = primary or discover
    if public_search is None:
        from klippingsa_drama_research import _search
        public_search = _search
    quota_exhausted = False

    def search(query, *, published_after=None):
        nonlocal quota_exhausted
        if not quota_exhausted:
            try:
                options = {"trend_storage": storage, "query": query}
                if published_after is not None:
                    options["published_after"] = published_after
                return primary(root, **options)["candidates"]
            except RuntimeError as exc:
                if str(exc) != "YOUTUBE_SHARED_PROJECT_QUOTA_EXHAUSTED":
                    raise
                quota_exhausted = True
        rows = []
        for item in public_search(query):
            url = item.get("url", "")
            match = re.fullmatch(r"https://www\.youtube\.com/watch\?v=([A-Za-z0-9_-]{11})", url)
            if match and item.get("title") and item.get("publisher"):
                rows.append({"video_id": match[1], "source_url": url, "title": item["title"],
                             "uploader": item["publisher"], "uploader_id": item.get("channel_id"),
                             "metadata_basis": "PUBLIC_SEARCH_UNDATED"})
        return rows

    return search
