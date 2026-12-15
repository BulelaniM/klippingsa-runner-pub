"""Bounded article photographs, relevant public video windows and evidence cards.

Uses public sources without cookies, login, proxy rotation or access workarounds.
Unusable external media never prevents attributed evidence-card production.
"""
import copy
import html.parser
import io
import json
import pathlib
import re
import subprocess
import sys
import time
from urllib.parse import urljoin,urlsplit
from PIL import Image
from newsroom.common import scoped,file_sha,write_json,digest

def enabled(root):
    path=pathlib.Path(root)/'config/visual_acquisition.json'
    return path.exists() and json.loads(path.read_text()).get('enabled') is True

def revision(root):
    return digest([file_sha(pathlib.Path(root)/('sources/'+n)) for n in ('visual_acquisition.py','evidence_cards.py')])

def search_terms(d):
    if d.get('story_identity_title'):d={**d,'title':d['story_identity_title']}
    names=re.findall(r'\b[A-Z][a-z]+\s+[A-Z][a-z]+\b',d['title'])
    names=[n for n in names if n not in {'South Africa','High Court','Special Investigating','Provincial Department'}]
    words=re.findall(r'[\w]+',d['title']);chosen=[w for w in words if w.lower() in anchors(d['title'])]
    return (' '.join(names[:1])+' '+' '.join(chosen[-3:])).strip()

class Images(html.parser.HTMLParser):
    def __init__(self):super().__init__();self.leads=[];self.article=0;self.descriptions={}
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag in {'article','main'}:self.article+=1
        if tag=='meta' and (a.get('property') or a.get('name','')).lower() in {'og:image','og:image:url','twitter:image','twitter:image:src'}:
            if a.get('content'):self.leads.append((a['content'],'article_lead'))
        if tag=='img':
            src=a.get('data-src') or a.get('src')
            if src:
                self.leads.append((src,'article_image' if self.article else 'document_photo_candidate'))
                self.descriptions[src]=a.get('alt','')+' '+a.get('title','')
    def handle_endtag(self,tag):
        if tag in {'article','main'}:self.article=max(0,self.article-1)

def fetcher(root):
    from .http_safe import SafeFetcher
    import os
    if os.name=='nt':
        from .windows_tls import WindowsTLS
        return SafeFetcher(pathlib.Path(root)/'work/visual_acquisition/http',transport=WindowsTLS(root),max_bytes=12*1024**2)
    return SafeFetcher(pathlib.Path(root)/'work/visual_acquisition/http',max_bytes=12*1024**2)

def source_asset(root,d,source,path,kind,**extra):
    sha=file_sha(path);identity='visual_'+sha[:24]
    return {'id':identity,'asset_id':identity,'path':str(path.relative_to(root)),'local_path':str(path.relative_to(root)),
        'sha256':sha,'kind':kind,'asset_type':'source_'+kind,'source_page':source['url'],
        'attribution':source.get('outlet') or source.get('uploader') or urlsplit(source['url']).hostname,
        'source_ids':[source.get('source_id','')],'editorial_channel':d['target_channel'],
        'claim_ids':[c['claim_id'] for c in d['claims'] if source.get('source_id') in c.get('source_ids',c.get('supporting_evidence_ids',[]))],
        'rights_evidence':{'basis':'owner_selected_editorial_reuse','permission_verified':False},
        'reference_needed':True,**extra}

def authorised_local_assets(root,d,events):
    """Admit only local images whose adjacent licence record binds their bytes.

    These are contextual visuals, never claim evidence. The record must state
    an explicit reuse licence, creator, public source page, matching file hash,
    and a clear illustration/reconstruction label. Nothing is downloaded here.
    """
    directory=scoped(root,'work/visual_acquisition/'+d['topic_id']);assets=[]
    if not directory.is_dir():return assets
    for record in sorted(directory.glob('*.license.json')):
        try:
            proof=json.loads(record.read_text(encoding='utf-8'))
            image=record.with_name(record.name[:-len('.license.json')]+'.jpg')
            if not image.is_file():
                events.append({'stage':'local_licensed_asset','status':'REJECTED','reason':'IMAGE_FILE_MISSING','record':str(record.relative_to(root))});continue
            sha=file_sha(image)
            source=str(proof.get('description_page') or '')
            license_name=str(proof.get('license') or '')
            license_url=str(proof.get('license_link') or '')
            artist=str(proof.get('artist') or '').strip()
            label=str(proof.get('label') or '').strip()
            if (proof.get('image_sha256')!=sha or not re.fullmatch(r'https://commons\.wikimedia\.org/wiki/File:[^\s]+',source)
                    or not re.fullmatch(r'CC BY(?:-SA)? (?:2\.0|2\.5|3\.0|4\.0)',license_name)
                    or not re.fullmatch(r'https://creativecommons\.org/licenses/by(?:-sa)?/(?:2\.0|2\.5|3\.0|4\.0)/?',license_url)
                    or not artist or not re.search(r'\b(?:illustrative|illustration|reconstruction)\b',label,re.I)):
                events.append({'stage':'local_licensed_asset','status':'REJECTED','reason':'LICENSE_RECORD_OR_CONTEXT_LABEL_INVALID','record':str(record.relative_to(root))});continue
            with Image.open(image) as im:
                im.verify()
            with Image.open(image) as im:
                width,height=im.size
            if width*height<300_000 or min(width,height)<350 or not .45<=width/height<=2.8:
                events.append({'stage':'local_licensed_asset','status':'REJECTED','reason':'IMAGE_DIMENSIONS_INVALID','record':str(record.relative_to(root))});continue
            asset_id='visual_'+sha[:24]
            asset={'id':asset_id,'asset_id':asset_id,'path':str(image.relative_to(root)),
                'local_path':str(image.relative_to(root)),'sha256':sha,'kind':'image','asset_type':'source_image',
                'source_page':source,'attribution':artist+' · '+license_name,'source_ids':[],'claim_ids':[],
                'editorial_channel':d['target_channel'],'reference_needed':True,
                'visual_basis':'licensed_historical_context','visual_role':'illustrative_stock','caption':label,
                'context_label':label,'width':width,'height':height,'require_documented_use_basis':True,
                'license_name':license_name,'license_record':str(record.relative_to(root)),
                'license_record_sha256':file_sha(record),
                'rights_evidence':{'basis':'license','verified':True,'url':license_url,'commercial_use':True,
                    'derivatives':True,'contexts':[d['topic_id']],
                    'conditions':[artist,license_name,source,'Label as illustration; not story-specific evidence.','Share-alike terms apply.']}}
            from rights_guardian import classify,ALLOWED
            decision=classify(asset,context=d['topic_id'],root=root)
            if decision.get('allowed_use') not in ALLOWED:
                events.append({'stage':'local_licensed_asset','status':'REJECTED','reason':decision.get('reason'),'record':str(record.relative_to(root))});continue
            asset['rights_decision']=decision
            assets.append(asset)
            events.append({'stage':'local_licensed_asset','status':'ADMITTED','asset_id':asset_id,
                'source':source,'license':license_name,'creator':artist,'label':label,'sha256':sha,
                'license_record_sha256':asset['license_record_sha256']})
        except (OSError,ValueError,KeyError,TypeError) as exc:
            events.append({'stage':'local_licensed_asset','status':'REJECTED','reason':type(exc).__name__,'record':str(record.relative_to(root))})
    return assets


def _merge_local_assets(existing, local_assets):
    """Add newly verified local licence assets to a still-valid acquisition cache.

    A valid cache must not hide newly supplied, independently verified assets.
    Deduplicate by bytes so the same photo cannot enter the plan twice merely
    because its sidecar or manifest was refreshed.
    """
    rows=list(existing or [])
    known={str(a.get('sha256') or ''):i for i,a in enumerate(rows) if a.get('sha256')}
    for asset in local_assets or []:
        sha=str(asset.get('sha256') or '')
        if not sha:continue
        if sha in known:
            # Sidecars are re-read and revalidated every time. Keep their
            # current attribution/context text in the cached plan metadata.
            rows[known[sha]]=asset
        else:
            known[sha]=len(rows);rows.append(asset)
    return rows


def _licensed_context_targets(dossier, assets):
    """Place contextual licensed photos only on beats whose text fits them.

    These visuals remain explicitly non-evidentiary. A single visual may be
    reused once when the same subject is discussed again (for example, the
    aircraft during both the lease and grounding sections); it is never cycled
    through the whole documentary to manufacture visual coverage.
    """
    beats=dossier.get('beats') or []
    candidates=[a for a in assets if a.get('visual_role')=='illustrative_stock'
                and a.get('visual_basis')=='licensed_historical_context']
    if not beats or not candidates:return {}
    context_models={m for a in candidates for m in re.findall(r'\b(?:737|747)\b',
        (a.get('caption') or a.get('context_label') or '').lower())}
    def score(asset, beat):
        label=(asset.get('caption') or asset.get('context_label') or '').lower()
        text=(beat.get('headline','')+' '+beat.get('text','')).lower()
        value=0
        model=re.search(r'\b(737|747)\b',label)
        if model and re.search(r'\b'+model.group(1)+r'\b',text):value+=10
        if any(term in label for term in ('aircraft','airplane','boeing','cargo')) and any(term in text for term in ('aircraft','airplane','boeing','cargo','freight','airline')):value+=5
        if any(term in label for term in ('south african airways','saa')) and any(term in text for term in ('south african airways','saa')):value+=3
        # Never put a Boeing contextual photo over copy specifically about an Airbus.
        if 'airbus' in text and 'boeing' in label:value=-100
        if model and model.group(1)=='747' and '737' in context_models and any(
            term in text for term in ('aircraft','airbus','airplane','boeing','freight')):
            value=-100
        return value
    mapping={b.get('beat_id'):[] for b in beats}
    use_count={a.get('id'):0 for a in candidates}
    assigned=set()
    ranked={a.get('id'):sorted(((score(a,b),i,b) for i,b in enumerate(beats)),key=lambda x:(-x[0],-len((x[2].get('text') or '').split()),x[1])) for a in candidates}
    # Give every asset one best-fitting chapter, preferring unused chapters.
    for asset in sorted(candidates,key=lambda a:(-max((x[0] for x in ranked[a.get('id')]),default=0),a.get('id',''))):
        options=[row for row in ranked[asset.get('id')] if row[0]>=3 and row[2].get('beat_id') not in assigned]
        if not options:continue
        _,_,beat=options[0];mapping[beat['beat_id']].append(asset['id']);assigned.add(beat['beat_id']);use_count[asset['id']]+=1
    # One carefully bounded contextual return is allowed when there is a clear
    # second chapter match. This provides a visual callback without a photo loop.
    if len(beats)>=4:
        repeatable=sorted(candidates,key=lambda a:(-max((x[0] for x in ranked[a.get('id')][1:]),default=0),a.get('id','')))
        for asset in repeatable:
            if use_count.get(asset.get('id'),0)>=2:continue
            options=[row for row in ranked[asset.get('id')][1:] if row[0]>=3 and row[2].get('beat_id') not in assigned]
            if options:
                _,_,beat=options[0];mapping[beat['beat_id']].append(asset['id']);assigned.add(beat['beat_id']);use_count[asset['id']]+=1
                break
    return {key:value for key,value in mapping.items() if value}

def article_images(root,d,http,events,deadline):
    assets=[];directory=scoped(root,'work/visual_acquisition/'+d['topic_id']);directory.mkdir(parents=True,exist_ok=True)
    # Every source is represented in the audit. Work is bounded per pass and
    # retried through the persistent cache, never an unbounded scrape loop.
    for source in d.get('sources',[]):
        if time.time()>=deadline:
            events.append({'stage':'image','source':source['url'],'status':'DEFERRED_PASS_TIME_BUDGET'});continue
        try:
            raw,resolved,_=http.fetch_bytes(source['url'],allowed_types=('text/html','application/xhtml+xml'),deadline=deadline)
            import hashlib
            html_path=directory/(hashlib.sha256(raw).hexdigest()[:24]+'.source.html');html_path.write_bytes(raw)
            parser=Images();parser.feed(raw.decode('utf-8','replace'))
            candidates=list(dict.fromkeys(parser.leads))[:5]
            # Drupal publishes image-style previews of a public original. Try
            # that original at its declared public file path, through robots.
            candidates=[(re.sub(r'/styles/[^/]+/public/','/',u).split('?')[0],r) for u,r in candidates if '/styles/' in u and '/public/' in u]+candidates
            for lead,role in candidates[:8]:
                url=urljoin(resolved,lead)
                # Do not substitute branding, sharing thumbnails or avatars for
                # an actual story photograph, even if they have many pixels.
                if re.search(r'logo|favicon|avatar|placeholder|default[-_ ]|share[-_ ]?image|site[-_ ]?icon|banner',url,re.I):continue
                if role!='article_lead' and not anchors(d.get('story_identity_title',d['title'])) & anchors(lead+' '+parser.descriptions.get(lead,'')):continue
                body,final,mime=http.fetch_bytes(url,allowed_types=('image/jpeg','image/png','image/webp'),deadline=deadline)
                with Image.open(io.BytesIO(body)) as im:
                    im.verify()
                with Image.open(io.BytesIO(body)) as im:
                    w,h=im.size
                    if w*h<300_000 or min(w,h)<350 or not .45<=w/h<=2.8:continue
                    image=im.convert('RGB')
                path=directory/(hashlib.sha256(body).hexdigest()[:24]+'.jpg');image.save(path,quality=94)
                asset=source_asset(root,d,source,path,'image',source_image_url=final,width=w,height=h,
                    visual_basis=role,source_html_path=str(html_path.relative_to(root)),source_html_sha256=file_sha(html_path),
                    caption='Source photograph · '+(source.get('outlet') or urlsplit(source['url']).hostname))
                assets.append(asset);events.append({'stage':'image','source':source['url'],'status':'ACQUIRED','asset_id':asset['id'],'sha256':asset['sha256'],'width':w,'height':h})
                break
            else:events.append({'stage':'image','source':source['url'],'status':'NO_STORY_PHOTOGRAPH'})
        except Exception as exc:events.append({'stage':'image','source':source['url'],'status':'UNAVAILABLE','reason':type(exc).__name__})
    return assets

def anchors(text):
    stop={'south','africa','african','statement','news','according','said','says','video','latest','explained','allegations','with','from','that','this','have','during','read','head','special','investigating','unit','about','after','before','their','which','will','were','been','into','million','billion'}
    return {s for s in re.findall(r'[a-z0-9]+',text.lower()) if len(s)>3 and s not in stop}

def video_windows(root,d,events,runner=subprocess.run,*,context_query=None):
    if d.get('story_identity_title'):d={**d,'title':d['story_identity_title']}
    directory=scoped(root,'work/visual_acquisition/'+d['topic_id']);directory.mkdir(parents=True,exist_ok=True)
    query='ytsearch3:'+(context_query or search_terms(d)+' South Africa')
    base=[sys.executable,'-m','yt_dlp','--ignore-config','--no-playlist','--no-warnings','--socket-timeout','8','--retries','0','--extractor-retries','0','--sleep-requests','2']
    def run(args,timeout):
        result=runner(base+args,capture_output=True,text=True,timeout=timeout,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if result.returncode:
            detail=str(result.stderr or '').lower()
            reason='NO_COMPATIBLE_720P_FORMAT' if 'requested format' in detail else 'PUBLIC_VIDEO_ACCESS_UNAVAILABLE' if any(v in detail for v in ['sign in','not available','private video']) else 'PUBLIC_VIDEO_UNAVAILABLE'
            raise ValueError(reason)
        return result.stdout
    try:
        raw=run(['--dump-single-json','--skip-download','--flat-playlist',query],45)
        if len(raw)>2_000_000:raise ValueError('VIDEO_METADATA_LIMIT')
        entries=json.loads(raw).get('entries',[])[:3]
        events.append({'stage':'video_search','query':query,'status':'SEARCHED','candidate_count':len(entries)})
        for row in entries:
            try:
                identity=row.get('id','')
                if not re.fullmatch(r'[\w-]{11}',identity):continue
                overlap=anchors(d['title']) & anchors(row.get('title',''))
                place=(context_query or '').split(' South Africa')[0].split()[-1:].copy()
                context_match=bool(context_query and place and len(place[0])>=5 and place[0].lower() in anchors(row.get('title','')))
                if len(overlap)<2 and not context_match:
                    events.append({'stage':'video','id':identity,'status':'REJECTED_TOPIC_MISMATCH'});continue
                url='https://www.youtube.com/watch?v='+identity
                meta=json.loads(run(['--dump-single-json','--skip-download',url],35))
                if meta.get('is_live') or meta.get('age_limit',0)>0 or float(meta.get('duration') or 0)<12:continue
                # A matched title supports contextual B-roll, not a claim that the
                # selected seconds prove the allegations. Original audio is muted.
                import uuid
                end=min(28,float(meta['duration']));path=directory/(identity+'_'+uuid.uuid4().hex[:10]+'_window.mp4')
                run(['--download-sections',f'*0-{end}','--force-keyframes-at-cuts','--merge-output-format','mp4','--max-filesize','80M',
                    '-f','bestvideo[height<=1080][height>=720]+bestaudio/best[height<=1080][height>=720]',
                    '--postprocessor-args','ffmpeg:-threads 1','-o',str(path),url],100)
                if not path.is_file() or path.stat().st_size>80*1024**2:raise ValueError('VIDEO_WINDOW_MISSING')
                info=subprocess.run(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(path)],capture_output=True,text=True,check=True,timeout=15)
                streams=json.loads(info.stdout);v=next(s for s in streams['streams'] if s['codec_type']=='video')
                if not 720<=v['height']<=1080:raise ValueError('VIDEO_RESOLUTION_HELD')
                source={'url':url,'source_id':'V_'+identity,'outlet':meta.get('uploader') or 'YouTube source'}
                asset=source_asset(root,d,source,path,'video',duration_seconds=float(streams['format']['duration']),
                    other_youtuber=True,visual_basis='geographic_context_only' if context_query else 'topic_matched_context_only',caption='Context footage · '+source['outlet'],
                    selected_window={'start':0,'end':end},original_audio_used=False)
                events.append({'stage':'video','status':'ACQUIRED','asset_id':asset['id'],'source':url,'sha256':asset['sha256'],'window':asset['selected_window']})
                return [asset]
            except Exception as exc:
                reason=str(exc) if re.fullmatch('[A-Z0-9_]{3,120}',str(exc)) else type(exc).__name__
                events.append({'stage':'video','id':row.get('id'),'status':'UNAVAILABLE','reason':reason})
    except Exception as exc:events.append({'stage':'video','status':'UNAVAILABLE','reason':type(exc).__name__})
    if not context_query and not d.get('narrative_version'):
        names=re.findall(r'\b[A-Z][a-z]+\s+[A-Z][a-z]+\b',d['title'])
        names=[n for n in names if n not in {'South Africa','High Court','Special Investigating','Provincial Department'}]
        if names:return video_windows(root,d,events,runner,context_query=names[0]+' South Africa')
    return []

def acquire(root,dossier,channel=None,*,http=None,runner=subprocess.run):
    root=pathlib.Path(root).resolve();d=copy.deepcopy(dossier);d['target_channel']=channel or d.get('target_channel')
    if not d.get('claims') or not d.get('beats'):raise ValueError('SOURCE_CLAIMS_REQUIRED_FOR_VISUALS')
    manifest=scoped(root,'work/visual_acquisition/'+d['topic_id']+'/manifest.json')
    old=json.loads(manifest.read_text()) if manifest.exists() else {}
    version=file_sha(pathlib.Path(__file__))
    assets=old.get('source_assets',[])
    valid=all(scoped(root,a['path']).is_file() and file_sha(scoped(root,a['path']))==a['sha256'] for a in assets)
    if not valid:assets=[]
    events=[]
    _v84_attempted_in_acquisition=False
    licensed_cache=bool(assets) and all(a.get('require_documented_use_basis') and a.get('rights_evidence',{}).get('basis')=='license' for a in assets)
    local_assets=authorised_local_assets(root,d,events) if d.get('narrative_version') else []
    merged_assets=_merge_local_assets(assets,local_assets) if valid else list(local_assets)
    if merged_assets!=assets:
        assets=merged_assets
        old={**old,'source_assets':assets,'events':old.get('events',[])+events,
             'at':time.time(),'resolver_sha256':version}
        write_json(manifest,old)
    # A fully documented local licence record is an independent acquisition
    # route. Use it without waiting for a scraper retry or repeating network IO.
    if local_assets and not assets:
        assets=local_assets
        old={**old,'source_assets':assets,'events':old.get('events',[])+events,
             'at':time.time(),'resolver_sha256':version}
        write_json(manifest,old)
    elif not old or not valid or (old.get('resolver_sha256')!=version and not licensed_cache) or (not assets and old.get('retry_at',0)<=time.time()):
        transport=http or fetcher(root)
        assets=article_images(root,d,transport,events,time.time()+70)
        # V8_4: Same existing SearchRouter; bounded research activation.
        from .case_evidence_bridge_v8 import enabled as _v8_case_enabled
        _v8_case_search = http is None and _v8_case_enabled(root,d)
        if _v8_case_search:
            from .case_evidence_activation_v8 import maybe_refresh_leads as _v84_refresh
            _v84_attempted_in_acquisition=True
            _v84_refresh(root,d,events,article_image_fetch=lambda lead_d,deadline: article_images(root,lead_d,transport,events,deadline))
        if not assets and http is None and not _v8_case_search:
            # Official statements often contain only a site logo. Resolve
            # related article leads through the EXISTING quota-aware search
            # router instead of pretending the logo is a story photograph.
            from .search_router import SearchRouter
            try:
                hits=SearchRouter(root).search(search_terms(d)+' South Africa','visual_reference','B')
                leads=[i for i in hits if len(anchors(d['title']) & anchors(i.get('title','')))>1][:3]
                related={**d,'sources':[{'source_id':'IMG_'+str(i),'url':v.get('canonical_url') or v['url'],
                    'outlet':v.get('outlet') or v.get('source') or urlsplit(v['url']).hostname} for i,v in enumerate(leads)]}
                extra=article_images(root,related,transport,events,time.time()+45)
                for a in extra:a.update(visual_basis='related_article_context',claim_ids=[c['claim_id'] for c in d['claims']])
                assets+=extra
            except Exception as exc:events.append({'stage':'related_photo_search','status':'UNAVAILABLE','reason':type(exc).__name__})
        assets+=video_windows(root,d,events,runner)
        if d.get('narrative_version'):
            from .licensed_context import acquire as licensed
            assets+=licensed(root,d,events)
            assets+=local_assets
            usable=[]
            from rights_guardian import classify,ALLOWED
            for asset in assets:
                asset['require_documented_use_basis']=True
                if classify(asset,context=d['topic_id'],root=root)['allowed_use'] in ALLOWED:usable.append(asset)
                else:events.append({'stage':'rights','status':'DEFERRED_USE_BASIS','asset_id':asset['id']})
            assets=usable
        old={'source_assets':assets,'events':events,'at':time.time(),'retry_at':time.time()+21600,'resolver_sha256':version}
        write_json(manifest,old)
    # V8_4_WARM_CACHE_ACTIVATION: research only; original assets remain cached.
    if http is None and not _v84_attempted_in_acquisition:
        from .case_evidence_bridge_v8 import enabled as _v84_enabled
        if _v84_enabled(root,d):
            from .case_evidence_activation_v8 import maybe_refresh_leads as _v84_refresh
            _v84_refresh(root,d,events,article_image_fetch=lambda lead_d,deadline: article_images(root,lead_d,fetcher(root),events,deadline))
    if d.get('narrative_version'):
        if not assets:raise ValueError('REAL_STORY_VISUALS_REQUIRED_NO_CARD_ONLY_RENDER')
        d['media_assets']=list(assets);d['original_graphic_map']={}
        local_context_targets=_licensed_context_targets(d,assets)
        from .evidence_cards import create
        for index,beat in enumerate(d['beats']):
            card=create(root,d,beat);d['media_assets'].append(card)
            contextual=[a['id'] for a in assets if a.get('visual_role')!='illustrative_stock']
            contextual.extend(local_context_targets.get(beat['beat_id'],[]))
            # Preserve the existing first-chapter placement for legacy
            # contextual assets that predate explicit licensed-context mapping.
            if index==0:
                contextual.extend(a['id'] for a in assets if a.get('visual_role')=='illustrative_stock'
                                  and a.get('visual_basis')!='licensed_historical_context')
            d['original_graphic_map'][beat['beat_id']]=contextual+[card['id']]
        d.update(visual_bridge_version=1,visual_acquisition_manifest=str(manifest.relative_to(root)),
            third_party_media_used=True,production_format='original_source_graphics',visual_bridge_revision=revision(root))
        write_json(root/'dossiers'/(d['topic_id']+'.json'),d)
        return d
    existing=[a for a in d.get('media_assets',[]) if a.get('asset_type')=='procedural_graphic']
    if not existing:
        from .document_plan import assets as evidence_cards
        d=evidence_cards(root,d)
    d['media_assets']=[a for a in d.get('media_assets',[]) if a.get('asset_type')=='procedural_graphic']+assets
    from .evidence_cards import create
    for beat in d['beats']:
        card=create(root,d,beat);d['media_assets'].append(card)
        graphic_ids={a['id'] for a in d['media_assets'] if a.get('asset_type')=='procedural_graphic'}
        ids=[i for i in d['original_graphic_map'][beat['beat_id']] if i in graphic_ids]
        matched=[a['id'] for a in assets if set(a.get('source_ids',[])) & set(beat.get('source_ids',[])) or set(a.get('claim_ids',[])) & set(beat['claim_ids'])]
        # Video matches are explicitly contextual, separated from the evidence
        # cards and source-linked photographs in the visual receipt.
        matched += [a['id'] for a in assets if a['kind']=='video']
        d['original_graphic_map'][beat['beat_id']]=list(dict.fromkeys(matched[:2]+ids[:1]+[card['id']]+ids[1:]))
    d.update(visual_bridge_version=1,visual_acquisition_manifest=str(manifest.relative_to(root)),
        third_party_media_used=bool(assets),production_format='original_source_graphics',visual_bridge_revision=revision(root))
    write_json(root/'dossiers'/(d['topic_id']+'.json'),d)
    return d
