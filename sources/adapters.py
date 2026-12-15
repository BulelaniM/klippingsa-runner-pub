"""Keyless public discovery adapters. No provider is contacted at import time."""
import datetime as dt
import html
import json
import pathlib
import random
import time
import urllib.parse
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from .core import canonical_url, normalize_item, utcnow

def parse_feed(body, source, query=''):
    if len(body)>2_000_000 or b'<!ENTITY' in body.upper() or b'<!DOCTYPE' in body.upper():
        raise ValueError('unsafe/oversized XML')
    root=ET.fromstring(body)
    rows=[]
    # RSS and namespaced Atom share the same normalized contract.
    for node in root.iter():
        if node.tag.split('}')[-1] not in {'item','entry'}:
            continue
        fields={}
        links=[]
        for child in node:
            tag=child.tag.split('}')[-1]
            text=''.join(child.itertext()).strip()
            if tag=='link':
                if child.attrib.get('rel','alternate')=='alternate':
                    links.append(child.attrib.get('href') or text)
            fields[tag]=text
        url=next((x for x in links if x.startswith(('https://','http://'))),None)
        if not url:
            continue
        try:
            rows.append(normalize_item({'url':url,'title':html.unescape(fields.get('title','')),
                         'snippet':html.unescape(fields.get('description') or fields.get('summary') or '')[:2000],
                         'published_at':fields.get('pubDate') or fields.get('published') or fields.get('updated'),
                         'author':fields.get('creator') or fields.get('author',''),
                         'outlet':fields.get('source',''),'kind':'trend' if source=='trends' else 'news'},source,query))
        except (ValueError,KeyError):
            continue
    return rows

def parse_gdelt(body,query=''):
    data=json.loads(body)
    rows=[]
    for article in data.get('articles',[]):
        date=article.get('seendate','')
        try:
            date=dt.datetime.strptime(date,'%Y%m%dT%H%M%SZ').replace(tzinfo=dt.timezone.utc).isoformat()
        except ValueError:
            date=None
        text=article.get('title','')+' '+article.get('sourcecountry','')
        domain=str(article.get('domain') or '').lower()
        # GDELT query enforces relevance; preserve ZA provenance rather than assign
        # relevance to arbitrary unrelated global articles returned by a fixture.
        if not domain.endswith('.za') and not any(x in text.lower() for x in ('south africa','southafrica','johannesburg','cape town','durban','mzansi','gauteng')):
            continue
        try:
            rows.append(normalize_item({'url':article['url'],'title':article['title'],
                         'published_at':date,'outlet':article.get('domain',''),'snippet':article.get('sourcecountry','')},'gdelt',query))
        except (KeyError,ValueError):
            continue
    return rows

class FeedLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=='link' and 'alternate' in a.get('rel','').split() and a.get('type','').lower() in {'application/rss+xml','application/atom+xml'} and a.get('href'):
            self.links.append(a['href'])

def _get(url,store,deadline):
    # All keyless source calls use the shared SSRF/robots/body-limit transport.
    from .http_safe import SafeFetcher
    fetcher=SafeFetcher(store.root/'work'/'research'/'http')
    remaining=deadline-time.monotonic()
    if remaining<=0:
        raise TimeoutError('source deadline')
    return fetcher.fetch_bytes(url,max_bytes=2_000_000,
           allowed_types=('application/rss+xml','application/atom+xml','application/xml','text/xml','application/json','text/html','text/plain'),deadline=deadline)[0]

def _request(url,source,store,deadline):
    last=None
    for attempt in range(store.config['retries']+1):
        if deadline-time.monotonic()<.1:
            break
        if attempt:
            delay=min(2, .25*(2**(attempt-1)))+random.uniform(0,.1)
            if delay+store.config['delays'].get(source,2) >= deadline-time.monotonic():
                break
            time.sleep(delay)
            if store.reserve_source(source,deadline):
                break
        try:
            return _get(url,store,deadline)
        except Exception as e:
            last=e
            # SafeFetcher uses a ValueError subclass for both policy refusals
            # and HTTP statuses; retry only explicit transient HTTP failures.
            transient_http=str(e) in {'http_408','http_425','http_429'} or (
                str(e).startswith('http_') and str(e)[5:].isdigit()
                and 500<=int(str(e)[5:])<=599)
            if isinstance(e, (ValueError,PermissionError)) and not transient_http:
                break
    raise last or TimeoutError('request budget expired')

def fetch_source(source,query,hours,limit,store,deadline):
    enc=urllib.parse.urlencode
    if source=='serpapi':
        from provider_clients import serpapi_search
        return serpapi_search(store,query,hours,limit,deadline)
    if source=='google_news':
        url='https://news.google.com/rss/search?'+enc({'q':query+f' when:{hours}h','hl':'en-ZA','gl':'ZA','ceid':'ZA:en'})
        return parse_feed(_request(url,source,store,deadline),source,query)[:limit]
    if source=='google_top':
        url='https://news.google.com/rss?hl=en-ZA&gl=ZA&ceid=ZA:en'
        return parse_feed(_request(url,source,store,deadline),source,query)[:limit]
    if source=='trends':
        return parse_feed(_request('https://trends.google.com/trending/rss?geo=ZA',source,store,deadline),source,query)[:limit]
    if source=='gdelt':
        url='https://api.gdeltproject.org/api/v2/doc/doc?'+enc({'query':f'({query}) (sourcecountry:SF OR "South Africa")','mode':'artlist','format':'json','maxrecords':min(250,limit),'timespan':f'{hours}h','sort':'datedesc'})
        return parse_gdelt(_request(url,source,store,deadline),query)[:limit]
    if source=='rss':
        feeds=list(store.config['feeds'])
        request_count=0
        def feed_request(url):
            nonlocal request_count
            if request_count and store.reserve_source(source,deadline):
                raise TimeoutError('source pacing exceeds deadline')
            request_count+=1
            return _request(url,source,store,deadline)
        for page in store.config['feed_pages']:
            if deadline-time.monotonic()<1:
                break
            try:
                body=feed_request(page)
                parser=FeedLinks()
                parser.feed(body.decode('utf-8',errors='replace'))
            except Exception:
                continue
            for link in parser.links:
                candidate=urllib.parse.urljoin(page,link)
                # Autodiscovery remains on the explicitly configured publisher.
                if urllib.parse.urlsplit(candidate).hostname==urllib.parse.urlsplit(page).hostname:
                    feeds.append(candidate)
        rows=[]
        for url in dict.fromkeys(feeds):
            if deadline-time.monotonic()<.1:
                break
            try:
                rows.extend(parse_feed(feed_request(url),source,query))
            except Exception:
                continue
        return rows[:limit]
    if source=='social':
        path=store.root/'inputs'/'social_urls.txt'
        if not path.exists():
            return []
        rows=[]
        for url in path.read_text(encoding='utf-8').splitlines():
            if not url.strip() or url.lstrip().startswith('#'):
                continue
            try:
                url=canonical_url(url)
                lead={'url':url,'title':'Public social lead: '+urllib.parse.urlsplit(url).hostname,
                      'kind':'social','snippet':'Unverified URL intake; no metadata request made.','rights_status':'link_only'}
                if store.config['social_metadata_enabled']:
                    meta=social_metadata(url,deadline)
                    lead.update(title=meta.get('title') or lead['title'],author=meta.get('author',''),
                                engagement=meta.get('engagement',{}),snippet='Unverified public social metadata; lead only.')
                rows.append(normalize_item(lead,source,query))
            except ValueError:
                continue
        return rows[:limit]
    if source=='youtube':
        # Existing yt-dlp semantics are exposed by legacy_youtube_items. Automatic
        # subprocess execution and API billing cannot be enabled through a flag.
        raise PermissionError('explicit legacy wrapper or verified free API client required')
    raise PermissionError('provider disabled or unsupported')

def legacy_youtube_items(search_meta,query,n=5,flat=True):
    """Explicit wrapper: original callable, arguments and output remain untouched."""
    return [normalize_item({'url':'https://www.youtube.com/watch?v='+row['id'],
             'title':row['title'],'kind':'video','author':row['channel'],
             'engagement':{'views':row['views']},'published_at':
             dt.datetime.strptime(row['date'],'%Y%m%d').isoformat() if row.get('date') else None},'youtube',query)
            for row in search_meta([query],n=n,flat=flat)]

def social_metadata(url,deadline,extractor=None):
    """Opt-in metadata only, without cookies, credentials, bypass or media download.

    Called inside a killable provider process. Caller must keep automatic fetch off
    until it has reviewed the public platform's current terms and entitlement.
    """
    from .http_safe import validate_public_url
    parsed,_=validate_public_url(url)
    host=parsed.hostname.lower().removeprefix('www.')
    if host not in {'tiktok.com','instagram.com','x.com','twitter.com','vm.tiktok.com'}:
        raise PermissionError('unsupported public social domain')
    if deadline-time.monotonic()<=0:
        raise TimeoutError('metadata deadline')
    if extractor is None:
        try:
            import yt_dlp
        except ImportError:
            return {'status':'optional_dependency_missing'}
        class QuietLogger:
            def debug(self,*a): pass
            def warning(self,*a): pass
            def error(self,*a): pass
        options={'skip_download':True,'quiet':True,'no_warnings':True,'logger':QuietLogger(),
                 'socket_timeout':min(10,deadline-time.monotonic()),'retries':0,'extractor_retries':0,
                 'noplaylist':True,'cachedir':False,'cookiefile':None,'cookiesfrombrowser':None}
        with yt_dlp.YoutubeDL(options) as client:
            data=client.extract_info(url,download=False)
    else:
        data=extractor(url,download=False)
    if not isinstance(data,dict) or data.get('is_private') or data.get('availability') in {'private','premium_only','subscriber_only','needs_auth'}:
        raise PermissionError('public metadata unavailable')
    return {'title':str(data.get('title') or '')[:500],
            'author':str(data.get('uploader') or data.get('channel') or '')[:200],
            'engagement':{'views':data.get('view_count'),'likes':data.get('like_count')},
            'downloaded':False,'verification':'lead_only'}

def youtube_api_items(client,store,project_id,*,method='videos.list',query='',playlist_id=None,
                      limit=10,verified_free=False,channel_id=''):
    """Future verified-free client interface with shared project ledger and cache.

    Not enabled by config and never creates credentials. Billing/free entitlement
    must be verified separately before a caller can explicitly enable a request.
    """
    import hashlib
    from channel_policy import YouTubeQuotaLedger
    if not verified_free:
        raise PermissionError('verified free API entitlement required')
    if method not in {'videos.list','playlistItems.list','search.list'} or not 1<=limit<=50:
        raise ValueError('unsupported YouTube API query')
    if method=='playlistItems.list' and not playlist_id:
        raise ValueError('playlist ID required')
    key='youtube-api:'+hashlib.sha256(json.dumps([project_id,method,query,playlist_id,limit]).encode()).hexdigest()
    cached=store.cache_get(key)
    if cached is not None:
        return cached
    quota=YouTubeQuotaLedger(store.root/'work/research/youtube_quota.sqlite3',project_id,
               daily_searches=store.config['youtube_search_daily_cap'],daily_units=store.config['youtube_daily_units'])
    quota.reserve(method,channel_id=channel_id)
    if method=='videos.list':
        request=client.videos().list(part='snippet,statistics',chart='mostPopular',regionCode='ZA',maxResults=limit)
    elif method=='playlistItems.list':
        request=client.playlistItems().list(part='snippet',playlistId=playlist_id,maxResults=limit)
    else:
        request=client.search().list(part='snippet',q=query,type='video',regionCode='ZA',maxResults=limit)
    data=request.execute()
    rows=[]
    for entry in data.get('items',[]):
        snippet=entry.get('snippet',{})
        video_id=(entry.get('id',{}).get('videoId') if isinstance(entry.get('id'),dict) else entry.get('id')) if method!='playlistItems.list' else snippet.get('resourceId',{}).get('videoId')
        if not video_id or not snippet.get('title'):
            continue
        rows.append(normalize_item({'url':'https://www.youtube.com/watch?v='+video_id,
                    'title':snippet['title'],'snippet':snippet.get('description',''),
                    'published_at':snippet.get('publishedAt'),'author':snippet.get('channelTitle',''),
                    'engagement':entry.get('statistics',{}),'kind':'video'},'youtube',query))
    store.cache_put(key,rows)
    return rows
