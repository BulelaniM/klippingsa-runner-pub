# SA_VIDEO_FIRST_GROUNDED_CHAPTERS_20261102
# SA_NATIVE_RESEARCH_RETRY_FIX_20261102
"""Restartable A–E funnel. Only selected, evidence-linked opportunities dispatch."""
import copy
import datetime as dt
import json
import pathlib
import re
import time
from newsroom.common import digest,write_json
from shared_quota import Deferred
from .story_config import load
from .search_state import RouterState
from .search_router import SearchRouter,official
from .provenance import build_graph,claim_independence
from .claim_assessment import assess,channel_eligible
from .editorial_value import editorial_value_score
from .opportunities import opportunity_map,beat_ledger

STAGES=['Discovered','Screened','Queries Run','Sources Traced','Claims Assessed','Opportunities Mapped']

def related(seed,item):
    from .story_identity import same_event
    return same_event(seed,item)


def queries(title):
    # Always include explicit right of reply AND disconfirming evidence.
    title=' '.join(str(title).split())[:300]
    return [{'query':title+' original full context','kind':'origin'},
            {'query':title+' official court finding record site:gov.za','kind':'primary'},
            {'query':title+' response right of reply','kind':'response'},
            {'query':title+' denial correction fact check court dismissed','kind':'disconfirming'}]

def structured_call(call,payload,schema,fallback):
    """Optional extraction/query helper: one JSON repair retry, then deterministic fallback."""
    import jsonschema
    for attempt in range(2):
        try:
            value=call(payload,repair=bool(attempt));value=json.loads(value) if isinstance(value,str) else value
            jsonschema.validate(value,schema);return value
        except Exception:pass
    value=fallback();jsonschema.validate(value,schema);return value

class StoryPipeline:
    def __init__(self,root,*,router=None,fetcher=None,clock=time.time):
        self.root=pathlib.Path(root).resolve();self.cfg=load(root);self.clock=clock
        self.router=router or SearchRouter(root);self.fetcher=fetcher;self.state=RouterState(root)
        with self.state.db() as c:c.executescript('''
          CREATE TABLE IF NOT EXISTS story_runs(id TEXT PRIMARY KEY,title TEXT,stage TEXT,reason TEXT,body TEXT,updated REAL);
          CREATE TABLE IF NOT EXISTS story_events(id INTEGER PRIMARY KEY,story TEXT,stage TEXT,reason TEXT,at REAL);
          CREATE TABLE IF NOT EXISTS story_screen_slots(day TEXT,story TEXT,PRIMARY KEY(day,story));
          CREATE TABLE IF NOT EXISTS story_opportunity_dedup(signature TEXT PRIMARY KEY,story TEXT,opportunity TEXT);
        ''')

    def save(self,identity,title,stage,body,reason=''):
        with self.state.db() as c:
            c.execute('INSERT OR REPLACE INTO story_runs VALUES(?,?,?,?,?,?)',(identity,title,stage,reason,json.dumps(body),self.clock()))
            c.execute('INSERT INTO story_events(story,stage,reason,at) VALUES(?,?,?,?)',(identity,stage,reason,self.clock()))

    def _slot(self,identity,*,target_channel=None):
        day=dt.datetime.fromtimestamp(self.clock(),dt.timezone.utc).date().isoformat()
        if target_channel is not None:
            day=f'{day}:{target_channel}'
        with self.state.db() as c:
            c.execute('BEGIN IMMEDIATE')
            if c.execute('SELECT 1 FROM story_screen_slots WHERE day=? AND story=?',(day,identity)).fetchone():return True
            if c.execute('SELECT count(*) FROM story_screen_slots WHERE day=?',(day,)).fetchone()[0]>=self.cfg['DAILY_SCREEN_LIMIT']:return False
            c.execute('INSERT INTO story_screen_slots VALUES(?,?)',(day,identity));return True

    def _capture(self,item):
        key=digest(['story_capture_v3_fulltext_transport',item.get('canonical_url') or item.get('url')])
        article=self.state.cached(key,self.clock())
        if article is None:
            if self.fetcher is None:
                from .http_safe import SafeFetcher
                import os
                from .windows_tls import WindowsTLS
                self.fetcher=SafeFetcher(self.root/'work/research/story_http',transport=WindowsTLS(self.root) if os.name=='nt' else None)
            from .http_safe import SafeFetcher
            kwargs={'include_provenance':True} if isinstance(self.fetcher,SafeFetcher) else {}
            article=self.fetcher.fetch_article(item.get('canonical_url') or item['url'],**kwargs)
            self.state.cache(key,article,self.clock()+21600)
        path=self.root/'work/story_research/captures'/(key+'_'+digest(article)[:20]+'.json');write_json(path,article)
        from newsroom.common import file_sha
        return article,{'path':str(path.relative_to(self.root)),'sha256':file_sha(path)}

    def process(self,identity,items,*,target_channel=None):
        seed=items[0]
        items=[seed]+[i for i in items[1:] if related(seed,i)]
        with self.state.db() as c:old=c.execute('SELECT stage,body,updated FROM story_runs WHERE id=?',(identity,)).fetchone()
        input_signature=digest([{k:item.get(k) for k in ('url','canonical_url','title','snippet','published_at','camera_context_proof')} for item in items])
        from .visual_acquisition import enabled as visual_enabled
        if visual_enabled(self.root):input_signature=digest(['single_event_authored_narrative_v3',input_signature])
        if target_channel is not None:
            input_signature=digest(['channel_clip_context_v1',target_channel,input_signature])
        previous=json.loads(old['body']) if old else {}
        selected_files_present = previous.get('outcome') != 'SELECTED' or (
            bool(previous.get('dossiers')) and all(
                isinstance(topic, str) and re.fullmatch(r'[A-Za-z0-9_-]+', topic)
                and (self.root / 'dossiers' / (topic + '.json')).is_file()
                for topic in previous['dossiers']
            )
        )
        if (old and previous.get('outcome') in {'SELECTED','DROPPED','DOWNGRADED'}
            and selected_files_present
            and previous.get('reason') not in {'LOW_EDITORIAL_VALUE_OR_DAILY_SCREEN_CAP','DAILY_SCREEN_CAP'}
            and previous.get('input_signature')==input_signature
            and (previous['outcome']=='SELECTED' or self.clock()-old['updated']<86400)):return previous
        if previous.get('pending_deep_sources'):items=items+[x for x in previous['pending_deep_sources'] if related(seed,x)]
        title=items[0]['title'];body={'story_id':identity,'title':title,'source_items':items,'queries':queries(title),'input_signature':input_signature}
        self.save(identity,title,'Discovered',body)
        body['editorial_value_score']=editorial_value_score(items,self.clock());best=max(body['editorial_value_score']['per_channel_score'].values())
        self.save(identity,title,'Screened',body)
        clip_needs_context = target_channel=='klippingsa' and seed.get('kind')=='video' and not seed.get('camera_context_proof')
        if best<self.cfg['MIN_EDITORIAL_SCORE'] and not clip_needs_context:
            body.update(outcome='DROPPED',reason='LOW_EDITORIAL_VALUE',dossiers=[])
            self.save(identity,title,'Dropped',body,body['reason']);return body
        if not (self._slot(identity,target_channel=target_channel) if target_channel else self._slot(identity)):
            # Quota postpones this story; it is not an editorial rejection.
            body.update(outcome='DEFERRED',reason='DAILY_SCREEN_CAP',dossiers=[])
            self.save(identity,title,'Deferred',body,body['reason']);return body
        if self.cfg['ENABLE_FULL_SOURCE_RESOLVER'] and seed.get('kind')=='video' and not seed.get('camera_context_proof'):
            from .source_clip_intake import SourceClipIntake
            intake_options={"klippingsa_only": True} if target_channel=="klippingsa" else {}
            enriched=SourceClipIntake(self.root,self.cfg,clock=self.clock,**intake_options).enrich(seed)
            items=[enriched]+items[1:];body['source_items']=items;seed=enriched
            if clip_needs_context:
                body['editorial_value_score']=editorial_value_score(items,self.clock())
                if max(body['editorial_value_score']['per_channel_score'].values())<self.cfg['MIN_EDITORIAL_SCORE']:
                    body.update(outcome='DROPPED',reason='LOW_EDITORIAL_VALUE_AFTER_CLIP_CONTEXT',dossiers=[])
                    self.save(identity,title,'Dropped',body,body['reason'])
                    return body
        expanded=list(items)
        for q in body['queries']:expanded+=[x for x in self.router.search(q['query'],'story_expansion','C') if related(seed,x)]
        if seed.get('kind') not in {'video','social'}:
            query=' '.join(sorted(__import__('sources.story_identity',fromlist=['tokens']).tokens(seed)))[:180]
            expanded += [x for x in self.router.search(query+' (site:news24.com OR site:timeslive.co.za OR site:iol.co.za OR site:dailymaverick.co.za OR site:sabcnews.com OR site:newzroomafrika.tv)','visual_reference','C') if related(seed,x)]
        if target_channel != 'klippingsa' and not any(not official(x.get('canonical_url') or x['url']) and x.get('kind','news')=='news' for x in expanded):
            purpose={'story_id':identity,'channel':'the_paper_trail','critical_primary_gap':True,'zero_cost_exhausted':True,'publisher_context':True,'reason':'MULTISOURCE_CONTEXT_MISSING'}
            expanded += [x for x in self.router.search(' '.join(sorted(__import__('sources.story_identity',fromlist=['tokens']).tokens(seed)))[:180],purpose,'D') if related(seed,x)]
        expanded=list({i.get('canonical_url') or i['url']:i for i in expanded}.values())[:20]
        body['expanded_sources']=expanded;self.save(identity,title,'Queries Run',body)
        disconfirmed=any(i.get('disconfirms_story') is True or re.search(r'\b(?:claim debunked|claim is false|story retracted)\b',i.get('title',''),re.I) for i in expanded)
        from .core import ResearchStore
        from .dossier import build_dossier
        # Fetch results are persisted before use; an inaccessible source is never invented.
        captured={};captures={}
        # Only full article candidates consume one of the eight capture slots.
        # Filtering here does not invent source bodies or weaken claim verification.
        article_candidates=[i for i in expanded if i.get('kind') not in {'video','social'}]
        # Interleave distinct publishers before reusing one domain; no source
        # is marked verified unless the existing article fetcher confirms it.
        from urllib.parse import urlsplit
        buckets={}
        for item in article_candidates:
            host=(urlsplit(item.get('canonical_url') or item['url']).hostname or '').lower().removeprefix('www.')
            buckets.setdefault(host,[]).append(item)
        ordered=[]
        while buckets:
            for host in list(buckets):
                ordered.append(buckets[host].pop(0))
                if not buckets[host]:del buckets[host]
        for item in ordered[:8]:
            article,proof=self._capture(item);url=item.get('canonical_url') or item['url'];captured[url]=article;captures[url]=proof
        class Captured:
            def fetch_article(self,url):return captured.get(url,{'status':'unavailable','excerpt':''})
        store=ResearchStore(self.root,{'article_fetch_enabled':True})
        dossier=build_dossier(store,identity,items=expanded,fetch_articles=True,fetcher=Captured())
        dossier['story_research_version']=2;dossier['source_captures']=captures
        dossier['media_assets']=[a for item in items for a in item.get('media_assets',[])]
        for source in dossier['sources']:
            item=next((i for i in items if (i.get('canonical_url') or i['url'])==source['url']),{})
            # Camera/transcript assertions require an actual hash-bound local record.
            proof=item.get('camera_context_proof')
            if proof:
                from newsroom.common import scoped,file_sha
                path=scoped(self.root,proof['path'])
                if file_sha(path)==proof['sha256']:
                    observed=json.loads(path.read_text())
                    source.update({k:observed[k] for k in ('speaker_visible','timing_verified','verbatim_transcript') if k in observed})
                    for claim in dossier['claims']:
                        if claim['source_ids']==[source['source_id']] and observed.get('verbatim_transcript'):claim['text']=observed['verbatim_transcript']
        for source in dossier['sources']:
            article=captured.get(source['url'],{});proof=captures.get(source['url'],{})
            source.update(research_text=article.get('analysis_text',article.get('excerpt','')),outbound_links=article.get('outbound_links',[]),cited_entities=article.get('cited_entities',[]),capture_sha256=proof.get('sha256'))
            # Only an exact captured official finding can establish the scoped assertion.
            if official(source['url']) and source['verified_article_body']:
                if source.get('outlet') in {'official','rss','unknown',''}:
                    from urllib.parse import urlsplit
                    source['outlet']=urlsplit(source['url']).hostname
                for claim in dossier['claims']:
                    if claim['source_ids']==[source['source_id']] and claim['text'] not in source['article_excerpt']:
                        choices=[s for s in __import__('sources.story_identity',fromlist=['sentences']).sentences(source['article_excerpt']) if 40<=len(s)<=800 and re.search(r'\b(?:R\s?\d|SARS|SIU|tax|court|fraud|arrest|tender)\b',s,re.I)]
                        if choices:claim['text']=choices[0];claim['state']='reported';claim['attribution']=source['outlet']
                for sentence in __import__('sources.story_identity',fromlist=['sentences']).sentences(source['article_excerpt']):
                    from urllib.parse import urlsplit
                    host=urlsplit(source['url']).hostname or ''
                    direct_record=(host in {'saflii.org','www.saflii.org','judiciary.org.za','www.judiciary.org.za'} or
                        (re.search(r'\bIN THE (?:HIGH|SUPREME|CONSTITUTIONAL) COURT\b',source['article_excerpt'],re.I) and re.search(r'\bCASE\s+(?:NO|NUMBER)\b',source['article_excerpt'],re.I)))
                    if direct_record and re.search(r'\b(?:court|commission|regulator|tribunal)\b.{0,80}\b(?:found|ordered|dismissed|concluded)\b',sentence,re.I):
                        source.update(record_type='court_finding',finding_text=sentence,document_anchor='exact-captured-sentence')
                        existing=next((c for c in dossier['claims'] if c['text']==sentence and c['source_ids']==[source['source_id']]),None)
                        if existing:existing['verbatim_record_text']=sentence
                        else:dossier['claims'].append({'claim_id':'F'+str(len(dossier['claims'])+1),'text':sentence,'state':'reported',
                            'source_ids':[source['source_id']],'attribution':source['outlet'],'verbatim_record_text':sentence})
        graph=build_graph(dossier['sources']) if self.cfg['ENABLE_PROVENANCE_GRAPH'] else {'confidence':'DISABLED','independent_root_count':0,'count_is_upper_bound':True}
        dossier['provenance_graph']=graph;self.save(identity,title,'Sources Traced',{**body,'dossier':dossier})
        dossier['claims']=assess(dossier)
        supported=[c for c in dossier['claims'] if any(channel_eligible([c],ch)[0] for ch in ('klippingsa','the_paper_trail','cold_joburg'))]
        if supported:
            dossier['omitted_claims']=[{'claim_id':c['claim_id'],'reason':'PERIPHERAL_CLAIM_NOT_SUPPORTED'} for c in dossier['claims'] if c not in supported]
            dossier['claims']=supported
        # Drop unsupported headline claims; exact official findings can support a narrower angle.
        established=[c for c in dossier['claims'] if c['truth_status']=='ESTABLISHED_BY_OFFICIAL_RECORD']
        if not established and not disconfirmed and not any(channel_eligible(dossier['claims'],ch)[0] for ch in ('klippingsa','the_paper_trail','cold_joburg')):
            channel=max(body['editorial_value_score']['per_channel_score'],key=body['editorial_value_score']['per_channel_score'].get)
            purpose={'story_id':identity,'channel':channel,'critical_primary_gap':True,'zero_cost_exhausted':True,'reason':'CRITICAL_PRIMARY_RECORD_GAP'}
            extra=self.router.search(title+' official record finding correction',purpose,'D')
            report=getattr(self.router,'last_report',[])
            if not extra and isinstance(report,list) and any(r.get('status') in {'SERPAPI_DAY_CAP','SERPAPI_MONTH_CAP','ROUTER_RATE_LIMITED','ROUTER_CIRCUIT_OPEN'} for r in report):
                raise Deferred('RESEARCH_ALLOWANCE_OR_PROVIDER_WAIT',self.clock()+3600)
            extra=[item for item in extra if related(seed,item) and (item.get('canonical_url') or item['url']) not in {x.get('canonical_url') or x['url'] for x in expanded}]
            if extra:
                # Persist new leads and resume next controller wake; do not promote unassessed hits.
                self.save(identity,title,'Queries Run',{**body,'pending_deep_sources':extra},'DEEP_SOURCES_AWAIT_CAPTURE')
                return {'outcome':'DEFERRED','reason':'DEEP_SOURCES_AWAIT_CAPTURE','dossiers':[]}
        dossier['needs_human_review']=any(c['named_person_risk'] for c in dossier['claims'])
        dossier['independent_claim_verification'],dossier['independent_claim_verification_explanation']=claim_independence(dossier,graph)
        dossier['editorial_value_score']=editorial_value_score(expanded,self.clock())
        body['dossier']=dossier;self.save(identity,title,'Claims Assessed',body)
        # Explicit disconfirming findings can invalidate the proposed story frame.
        opportunities=opportunity_map(dossier) if self.cfg['ENABLE_OPPORTUNITY_MAP'] else []
        if target_channel is not None:
            opportunities=[option for option in opportunities if option['target_channel']==target_channel]
        dossier['story_opportunity_map']=opportunities;self.save(identity,title,'Opportunities Mapped',body)
        if disconfirmed or not opportunities:
            body.update(outcome='DROPPED',reason='DISCONFIRMING_EVIDENCE_FOUND' if disconfirmed else 'CORE_PREMISE_OR_VISUAL_CONTEXT_UNSUPPORTED',dossiers=[])
            self.save(identity,title,'Dropped',body,body['reason']);return body
        children=[]
        if established and any(c['text'] not in title for c in established):
            body['downgrade_reason']='NARROWED_TO_EXACT_OFFICIAL_RECORD'
            self.save(identity,title,'Downgraded',body,body['downgrade_reason'])
        for opportunity in opportunities:
            with self.state.db() as c:
                c.execute('BEGIN IMMEDIATE')
                old=c.execute('SELECT story FROM story_opportunity_dedup WHERE signature=?',(opportunity['dedup_signature'],)).fetchone()
                if old and old[0]!=identity:continue
                c.execute('INSERT OR IGNORE INTO story_opportunity_dedup VALUES(?,?,?)',(opportunity['dedup_signature'],identity,opportunity['opportunity_id']))
            child=copy.deepcopy(dossier);child['topic_id']=identity+'_'+opportunity['opportunity_id'];child['target_channel']=opportunity['target_channel']
            ids=opportunity['required_claim_ids'];child['claims']=[c for c in child['claims'] if c['claim_id'] in ids]
            child['beats']=beat_ledger(child,opportunity)
            for beat in child['beats']:beat.update(story_beat_id=beat['beat_id']);beat.setdefault('headline',opportunity['editorial_angle'])
            child.update(selected_opportunity=opportunity,story_selection={'outcome':'SELECTED','reason':'SUPPORTED_CHANNEL_SPECIFIC_PREMISE'},
                needs_human_review=child['needs_human_review'] or opportunity['needs_human_review'],breaking_allowed=False)
            if opportunity['rights_treatment_mode']=='NATIVE_EVIDENCE_GRAPHIC':
                child.update(production_format='original_source_graphics',third_party_media_used=False,editorial_form='longform' if child.get('narrative_version') else 'brief',counts_toward_longform_target=bool(child.get('narrative_version')),
                    script_word_count=sum(len(b['text'].split()) for b in child['beats']))
            else:child['preferred_format']='original_audio_highlight'
            windows=opportunity.get('source_windows',[])
            if windows:
                selected=[]
                for asset in child['media_assets']:
                    spans=[w for w in windows if w['media_id']==(asset.get('id') or asset.get('asset_id'))]
                    if not spans:continue
                    if asset.get('transcript') is None and asset.get('transcript_path'):
                        from newsroom.common import scoped,file_sha
                        transcript_path=scoped(self.root,asset['transcript_path'])
                        if file_sha(transcript_path)!=asset.get('transcript_sha256'):raise ValueError('TRANSCRIPT_HASH_CHANGED')
                        asset['transcript']=json.loads(transcript_path.read_text())
                    if asset.get('transcript'):
                        asset['transcript']=[r for r in asset['transcript'] if any(float(r['start'] if isinstance(r,dict) else r[0])>=w['start'] and float(r['end'] if isinstance(r,dict) else r[1])<=w['end'] for w in spans)]
                    selected.append(asset)
                child['media_assets']=selected
            if established:child['title']=established[0]['text'][:180];child['summary']=child['title']
            elif any(c['truth_status'] in {'ALLEGED','DISPUTED'} for c in child['claims']):
                child['title']='Allegations explained: '+title[:140];child['summary']=child['title']
            if self.cfg['ENABLE_FULL_SOURCE_RESOLVER']:
                hint=next((i for i in items if i.get('transcript_phrase') and i.get('clip_identifiers')),None)
                if hint:
                    from .full_source_resolver import FullSourceResolver
                    try:
                        child['full_source_resolution']=FullSourceResolver(self.root,archival_delta_days=self.cfg['ARCHIVAL_DELTA_DAYS']).resolve(
                            hint['clip_identifiers'],hint['transcript_phrase'],selected=False,clip_date=hint.get('published_at'),news_date=hint.get('earliest_news_date'),new_development=hint.get('new_development') is True)
                    except Deferred as exc:child['full_source_resolution']={'status':'UNRESOLVED','reason':str(exc),'fallback':'EXISTING_EVIDENCE_CONTEXT_LABEL'}
                    chronology=child['full_source_resolution'].get('chronology',{})
                    child['archival_status']=chronology.get('status','CHRONOLOGY_UNKNOWN')
                    if child['archival_status']=='ARCHIVAL_RESURFACED':child['title']='Archival context: '+child['title']
            child['title']=re.sub(r'\bbreaking\b\s*:?\s*','',child['title'],flags=re.I).strip()
            if any(i.get('archival_status')=='ARCHIVAL_RESURFACED' for i in items):
                child['archival_status']='ARCHIVAL_RESURFACED'
                if not child['title'].startswith('Archival'):child['title']='Archival source: '+child['title']
            write_json(self.root/'dossiers'/(child['topic_id']+'.json'),child);children.append(child['topic_id'])
        body.update(outcome='SELECTED' if children else 'DROPPED',reason='SUPPORTED_OPPORTUNITIES' if children else 'DUPLICATE_OPPORTUNITY_ALREADY_QUEUED',dossiers=children)
        self.save(identity,title,'Selected' if children else 'Dropped',body,body['reason']);return body

    def discover(self,query,*,target_channel=None):
        if not self.cfg['ENABLE_STORY_LED_RESEARCH']:return {'status':'DISABLED','dossiers':[]}
        if target_channel=='klippingsa' and query=='recent' and self.cfg['ENABLE_KLIPPINGSA_TREND_FIRST']:
            if self.cfg.get('ENABLE_KLIPPINGSA_STORY_TRACE'):
                from .klippingsa_story_trace import research_recent
                return research_recent(self.root)
            from .klippingsa_trending import discover_recent
            return discover_recent(self.root)
        if target_channel=='klippingsa':
            from .youtube_intake import discover
            from isodate import parse_duration
            from klippingsa_drama_research import CONTROL_IDS
            publishers=['UC7BXdXFxVgMPKmBeDgx2QrQ']
            if query=='recent':
                publishers.append('UCv36EOUNAx2_l_5lmunaWNA')
            items=[]
            for publisher in publishers:
                try:
                    intake=discover(self.root,query='' if query=='recent' else query,
                                    limit=25,publisher_id=publisher)
                except Deferred:
                    if items:
                        break
                    raise
                for row in intake['candidates']:
                    if row.get('uploader_id')!=publisher or row['video_id'] in CONTROL_IDS or not row.get('duration'):
                        continue
                    duration=parse_duration(row['duration']).total_seconds()
                    if 28<=duration<=55:
                        items.append({'url':row['source_url'],'canonical_url':row['source_url'],
                            'title':row['title'],'kind':'video','outlet':row['uploader'],
                            'author':row['uploader'],'published_at':row['published'],'duration':duration})
        else:
            items=self.router.search(query,'discovery','A')
        ranked=[]
        from .visual_acquisition import enabled as bridge_enabled
        if target_channel is None and bridge_enabled(self.root):
            items+=self.router.search(query,'fresh_discovery','A')
            items=list({i.get('canonical_url') or i['url']:i for i in items}.values())
            items=[i for i in items if i.get('kind')!='video' or i.get('duration') is None or 28<=float(i['duration'])<=55]
        discovery_report=getattr(self.router,'last_report',[])
        discovery_report=list(discovery_report) if isinstance(discovery_report,list) else []
        if target_channel is None and self.cfg['ENABLE_FULL_SOURCE_RESOLVER']:
            videos=self.router.search('South Africa podcast interview clip shorts',{'media_type':'video'},'A')
            # Include a bounded video lead without replacing official research.
            videos=[v for v in videos if v.get('kind')=='video' and (v.get('duration') is None or 28<=float(v['duration'])<=55)]
            items+=videos[:2]
        for item in items:
            score=editorial_value_score([item],self.clock())['per_channel_score']
            ranked.append((score.get(target_channel,0) if target_channel else max(score.values()),item))
        results=[]
        ordered=sorted(ranked,key=lambda p:-p[0])
        first_video=next((row for row in ordered if row[1].get('kind')=='video'),None)
        if first_video:ordered=[first_video]+[row for row in ordered if row is not first_video]
        for _,item in ordered:
            identity=digest(['story_v2',item.get('canonical_url') or item['url']])[:24]
            if target_channel is not None:
                identity=digest(['story_v2',target_channel,item.get('canonical_url') or item['url']])[:24]
            try:
                result=(self.process(identity,[item],target_channel=target_channel)
                        if target_channel else self.process(identity,[item]))
            except Deferred as exc:
                result={'title':item['title'],'outcome':'DEFERRED','reason':str(exc),'dossiers':[]}
                self.save(identity,item['title'],'Queries Run',result,str(exc))
            results.append(result)
        unavailable=not items and any(r.get('status') in {'PROVIDER_FAILED','ROUTER_CIRCUIT_OPEN','CACHED_FETCH_UNAVAILABLE'} for r in discovery_report)
        return {'status':'STORY_FUNNEL_COMPLETE','dossiers':[d for r in results for d in r.get('dossiers',[])],'stories':results,
                'discovery_unavailable':unavailable,'provider_statuses':discovery_report}
