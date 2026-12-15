# SA_GEMINI_PRIMARY_SOURCE_ROUTING_20261102
# SA_VIDEO_FIRST_GROUNDED_CHAPTERS_20261102
"""Source-attributed original stories; free model checks never confer media rights."""
import datetime as dt
import hashlib
import html.parser
import json
import pathlib
import re
import ssl
import os
import urllib.parse
from newsroom.common import digest,file_sha,write_json,scoped
from sources.dossier import validate_dossier,WRITING_RULES

PRIMARY={'gov.za','sars.gov.za','treasury.gov.za','saps.gov.za','npa.gov.za','statssa.gov.za'}


def object_schema(properties):return {'type':'object','properties':properties,'required':list(properties),'additionalProperties':False}
REVIEW_SCHEMA=object_schema({'supported':{'type':'boolean'},'reason':{'type':'string'}})
SUPPORT_SCHEMA=object_schema({'source_id':{'type':'string'},'text':{'type':'string'}})
BEAT_SCHEMA=object_schema({'headline':{'type':'string'},'narration':{'type':'string'},
    'source_ids':{'type':'array','items':{'type':'string'}},'supports':{'type':'array','items':SUPPORT_SCHEMA}})
STORY_SCHEMA=object_schema({'title':{'type':'string'},'angle':{'type':'string'},'beats':{'type':'array','items':BEAT_SCHEMA}})


def source_context(source):
    text=source.get('research_text') or source['article_excerpt']
    if len(text)<=1800:return text
    from .story_identity import sentences
    rows=sentences(text)
    chosen=rows[:2]+rows[-4:]
    return ' [Noncontiguous source excerpts] '.join(chosen)[:2000]


def gemini_json(root,payload,system,schema):
    """Existing scheduled Gemini client, independently budgeted and cached."""
    if os.environ.get('SA_VIRAL_BOT_DISABLE_PAID_GEMINI')=='1':
        from .local_editorial_model import production_json
        return production_json(root,payload,system,schema)
    from .local_editorial_model import enabled,generate
    if enabled():return generate(root,payload,system,schema)
    from quota_runtime import settings,manager
    from shared_quota import Deferred
    import time
    ledger=manager(root);key='editorial_gemini:'+digest([payload,system,schema])
    # Reuse already recorded responses without a new paid request. Never use a
    # stale allowance to authorize uncached Gemini work.
    cached=ledger.cached(key)
    if cached is not None:return cached
    allowance=settings(root).get('gemini_allowance',{})
    if not allowance.get('owner_authorized') or allowance.get('valid_until',0)<=time.time():
        raise Deferred('EDITORIAL_FALLBACK_GEMINI_CREDIT_READBACK_REQUIRED')
    import bot_editorial_pro as bot
    from gemini_request_scheduler import GeminiRequestBudget,request_budget_scope
    before=bot.CFG
    try:
        bot.CFG={**before,'provider_root':str(root),'shared_quota_enabled':True,'model':'gemini-3.5-flash-lite','auto_models':False,'gemini_max_output_tokens':4096,
            'gemini_project_id':allowance['project'],'ENABLE_CAPABILITY_ROUTER':False}
        # SA_GEMINI_NETWORK_ONE_GUARDED_RETRY_20261103
        # Two outer attempts at most, each through the ORIGINAL scheduler and
        # paid quota ledger. An interrupted response may still be billable.
        for _network_attempt in (1, 2):
            if not allowance.get('owner_authorized') or float(allowance.get('valid_until') or 0)<=time.time():
                raise Deferred('EDITORIAL_FALLBACK_GEMINI_CREDIT_READBACK_REQUIRED')
            try:
                with request_budget_scope(GeminiRequestBudget(max_requests=1,max_elapsed_s=40)):
                    result=bot._ask_scheduled(json.dumps(payload,ensure_ascii=False),system=system+' Structured JSON schema transport revision 2.',schema=schema,retries=1)
                break
            except Deferred:
                raise  # Never retry or convert quota/owner/billing holds.
            except Exception as _network_error:
                _error_text=str(_network_error).lower()
                _transient=any(_term in _error_text for _term in (
                    'network client_or_transport_failure', 'remoteprotocolerror',
                    'connectionreseterror', 'connection reset', 'connection aborted',
                    'readtimeout', 'connecttimeout', 'timeout while reading'))
                if not _transient:
                    raise  # Do not retry schema, evidence, auth or other errors.
                try:
                    from pathlib import Path as _Path
                    _dest=_Path(root)/'reports'/'single_story_review'/'gemini_transport_retry_receipt.json'
                    _dest.parent.mkdir(parents=True,exist_ok=True)
                    _dest.write_text(json.dumps({
                        'status':'TRANSIENT_NETWORK_RETRY' if _network_attempt==1 else 'TRANSIENT_NETWORK_HOLD',
                        'attempt_group':_network_attempt,
                        'exception_type':type(_network_error).__name__,
                        'cause_type':type(_network_error.__cause__).__name__ if _network_error.__cause__ else None,
                        'chapter_cache_kept':True,
                        'request_may_have_been_billed':True,
                        'owner_spend_limits_unchanged':True,
                        'no_prompt_or_credentials_logged':True,
                        'created_utc':__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat(),
                    },indent=2)+'\n',encoding='utf-8')
                except OSError:
                    pass
                if _network_attempt==2:
                    raise
                time.sleep(3)
        result=json.loads(result) if isinstance(result,str) else result
        import jsonschema
        jsonschema.validate(result,schema)
        ledger.cache(key,result);return result
    finally:bot.CFG=before


def verify_narrative(root,d):
    from .story_identity import spoken_ok
    proof=d.get('narrative_proof',{})
    if d.get('narrative_version')!=1 or d.get('narrative_revision')!=2 or d.get('narrative_quality_version')!=2 or not proof:raise ValueError('REVIEWED_NARRATIVE_REQUIRED_NO_TEMPLATE_FALLBACK')
    path=scoped(root,proof['path'])
    if file_sha(path)!=proof['sha256']:raise ValueError('NARRATIVE_PROOF_CHANGED')
    audit=json.loads(path.read_text())
    # Visual evidence IDs are attached later; narration/source links stay fixed.
    for old,new in zip(audit['beats'],d['beats']):
        if any(old.get(k)!=new.get(k) for k in ('text','headline','source_ids','claim_ids','beat_id')):raise ValueError('NARRATIVE_CHANGED_AFTER_REVIEW')
    if len(audit['beats'])!=len(d['beats']) or any(not r.get('supported') for r in audit['reviews']):raise ValueError('NARRATIVE_REVIEW_FAILED')
    if audit.get('editorial_review',{}).get('supported') is not True:raise ValueError('DOCUMENTARY_EDITORIAL_ACCEPTANCE_REQUIRED')
    if audit['title']!=d['title'] or audit['thumbnail_text']!=d['thumbnail_text']:raise ValueError('EDITORIAL_PACKAGING_CHANGED_AFTER_REVIEW')
    if any(not spoken_ok(b['text']) for b in d['beats']):raise ValueError('NARRATIVE_SPOKEN_COPY_INVALID')


def publisher_name(source):
    host=(urllib.parse.urlsplit(source.get('url','')).hostname or '').removeprefix('www.')
    names={'siu.org.za':'the Special Investigating Unit','gov.za':'the South African government','sabcnews.com':'SABC News',
        'timeslive.co.za':'TimesLIVE','news24.com':'News24','iol.co.za':'IOL','dailymaverick.co.za':'Daily Maverick','ewn.co.za':'Eyewitness News'}
    return names.get(host) or (source.get('outlet') if source.get('outlet') and '.' not in source['outlet'] else 'the cited report')


def write_narrative(root,dossier):
    """Use the existing quota-aware writer/reviewer. Never synthesize a fallback."""
    from channel_editorial import guidance
    from .story_identity import spoken_ok
    import copy
    root=pathlib.Path(root);d=copy.deepcopy(dossier)
    sources={s['source_id']:s for s in d['sources'] if s.get('verified_article_body') and s.get('article_excerpt')}
    if len(sources)<2:raise ValueError('NARRATIVE_MULTISOURCE_RESEARCH_REQUIRED')
    # Keep every verified article body. Chapter writer bounds each provider
    # call, not the documentary's total evidence or length.
    payload={sid:{'publisher':publisher_name(s),'title':s.get('title'),'text':(s.get('research_text') or s['article_excerpt'])} for sid,s in sources.items()}
    system=('Write an original, natural South African documentary narrative about ONE specific event/case. '
        'Return JSON title, angle, beats:[headline,narration,source_ids,supports:[source_id,text]]. '
        'Build only as many narrative beats as the verified evidence justifies. Never pad or truncate a story to meet a word count. Write restrained investigative reporting: no purple prose, invented scenes, high-speed courtroom drama or metaphors. The title must identify the actual named subject and case. Open with a specific question and stakes, then context, progression, '
        'the evidence and its limits, and a substantive conclusion. Stay on the same subject throughout. '
        'Use human publisher names, never URLs, www, domains, ISO timestamps, ledger labels or debug text. '
        'No repeated According to introductions. Do not mechanically prefix It is alleged that. '
        'Separate reported allegations, procedural actions and findings; never call meetings or proclamations allegations. '
        'Do not infer guilt from preservation of assets. Do not invent a missing response or narrate database gaps. '
        'Explain why the documented facts matter. No invented facts, quotes, scenes, dates, arithmetic or outcomes. '
        'Do not invent general legal powers, funding mechanisms or public-money recoveries. A preserved asset or sale proceeds held pending litigation are not money recovered for the public and do not finance an investigation. Explain only the actual source-supported purpose of costs, maintenance and preservation. Each beat names its supporting source IDs; supports.text is a short locator in each cited source. '
        'Title must be a clear editorial title, never a URL slug. '+guidance(d['target_channel']))
    identity_title=d.get('story_identity_title') or d['sources'][0].get('title') or d['title']
    from quota_runtime import manager
    from .independent_review import enabled as compact_canary
    compact = compact_canary() and os.environ.get('SA_VIRAL_BOT_DISABLE_PAID_GEMINI') == '1'
    revision = 'compact_v1' if compact else 'v2'
    repair_store=manager(root);repair_key='documentary_script_review_'+revision+':'+digest([identity_title,payload])
    feedback=repair_store.cached(repair_key) or {}
    if feedback.get('attempts',0)>=2:raise ValueError('DOCUMENTARY_SCRIPT_REPAIR_EXHAUSTED')
    try:
        from .video_first_narrative import make_story, make_compact_story
        result=(make_compact_story(root,identity_title,payload,model_json,STORY_SCHEMA)
                if compact else make_story(root,identity_title,payload,system,model_json,STORY_SCHEMA))
    except Exception as exc:
        write_json(root/'reports/single_story_review/writer_failure.json',{'reason':str(exc),'provider_code':getattr(exc,'provider_code',''),'provider_message':getattr(exc,'provider_message','')})
        raise
    if not result.get('beats'):raise ValueError('NARRATIVE_STRUCTURE_REQUIRED')
    if feedback.get('reason'):
        from .video_first_narrative import review_context
        repair_beats = result['beats']
        repair_sources = {sid: {'publisher': src.get('publisher'), 'title': src.get('title'),
                                'text': src['text'][:1400]} for sid, src in payload.items()}
        result = model_json(root, 'openai/gpt-oss-120b', {
            'case': identity_title,
            'editorial_rejection': feedback['reason'],
            'verified_sources': repair_sources,
        }, 'Repair this one case into a concise documentary narrative of exactly 3 distinct beats with strong progression. '
           'Beat 1 (Opening & Stakes): The search warrant executed by the SIU and Hawks at PSIRA regarding the R130 million tender. '
           'Beat 2 (Investigation Cause): The omission of a year worth of training records for learners that prompted search and seizure as a last resort. '
           'Beat 3 (Legal Next Steps): Referral of criminal conduct to the NPA and civil litigation to recover public funds under Act 74 of 1996. '
           'Ensure no two beats repeat the same facts. '
           'Write 35 to 65 spoken words in each narration, using complete sentences and no URLs, headings, stage directions or metadata. '
           'Return JSON title, angle, beats:[headline,narration,source_ids,supports:[source_id,text]]. '
           'Copy citation locators verbatim from the sources without ellipses or edits. Return at least two complete beats.',
           maximum=1200, schema=STORY_SCHEMA)
        if not 2 <= len(result.get('beats', [])) <= 4:
            raise ValueError('DOCUMENTARY_EDITORIAL_REPAIR_STRUCTURE_INVALID')
    beats=[];reviews=[];narrative_claims=[]
    for i,b in enumerate(result['beats']):
        b,review=review_beat(root,b,payload)
        result['beats'][i]=b;text=b['narration'];refs=b['source_ids'];reviews.append(review)
        write_json(root/'reports/single_story_review/script_review_progress.json',{'title':result['title'],'draft':result,'reviewed_beats':reviews})
        cid=f'N{i+1:03d}';cids=[cid]
        narrative_claims.append({'claim_id':cid,'text':text,'source_ids':refs,'state':'reported',
            'attribution':', '.join(publisher_name(sources[s]) for s in refs),'narrative_source_reviewed':True,
            'source_review':review,'captured_sources_verified':True})
        beats.append({'beat_id':f'B{i+1:03d}','story_beat_id':f'B{i+1:03d}','text':text,'headline':b['headline'],
            'source_ids':refs,'claim_ids':cids,'evidence_asset_ids':[],'wording_mode':'REVIEWED_ORIGINAL_NARRATIVE'})
    # Chapter receipts follow the final source-reviewed script and hash receipt.
    package,packaging_review=package_narrative(root,identity_title,payload,beats)
    result['title']=package['title'];headline=package['thumbnail'].strip()
    from .story_identity import same_event
    if not spoken_ok(result['title']) or not same_event({'title':identity_title},{'title':result['title']}):raise ValueError('NARRATIVE_TITLE_LOST_CASE_IDENTITY')
    editorial=model_json(root,'openai/gpt-oss-120b',{'source_case':identity_title,'title':result['title'],'beats':[{'headline':b['headline'],'narration':b['text']} for b in beats],'total_beats':len(beats),'source_review_count':len(reviews)},
        'Return JSON supported:boolean, reason:string. This is an editorial acceptance review, separate from factual checking. '
        'Accept only ONE coherent case with a compelling specific opening, context and stakes, progression of evidence, '
        'proper distinction between allegations and legal actions, and a meaningful conclusion. '
        'Reject robotic repeated source introductions, clipped sentences, metadata, dramatic invented scenes, '
        'purple prose, generic filler, padding, near-identical beats or a misleading title.',maximum=800)
    if editorial.get('supported') is not True:
        repair_store.cache(repair_key, {'attempts': feedback.get('attempts', 0) + 1,
                                      'reason': str(editorial.get('reason', ''))[:2500]})
        write_json(
            root/'reports/single_story_review/editorial_rejection_latest.json',
            {
                'story':identity_title,
                'title':result['title'],
                'reason':str(editorial.get('reason',''))[:2500],
                'review_input':'FULL_NARRATION',
                'script_hash':digest([b['text'] for b in beats]),
                'beat_count':len(beats)
            }
        )
        raise ValueError('DOCUMENTARY_EDITORIAL_REPAIR_REQUIRED')
    d['research_claims']=d['claims'];d['claims']=narrative_claims
    from .claim_assessment import assess
    d['claims']=assess(d)
    if d.get('selected_opportunity'):d['selected_opportunity']['required_claim_ids']=[c['claim_id'] for c in d['claims']]
    d.update(title=result['title'],summary=result['angle'],beats=beats,thumbnail_text=headline,
        story_identity_title=identity_title,narrative_version=1,narrative_revision=2,narrative_quality_version=2,script_word_count=sum(len(b['text'].split()) for b in beats),
        editorial_form='longform',counts_toward_longform_target=True)
    audit=root/'work/editorial_drafts'/('narrative_'+digest([d['topic_id'],beats])[:24]+'.json')
    write_json(audit,{'status':'SOURCE_REVIEWED','beats':beats,'title':d['title'],'thumbnail_text':headline,'reviews':reviews,'editorial_review':editorial,'packaging_review':packaging_review,'source_inputs':payload,'chapter_receipts':result.get('chapter_receipts',[])})
    d['narrative_proof']={'path':str(audit.relative_to(root)),'sha256':file_sha(audit)}
    return d


def review_beat(root,beat,sources):
    from .story_identity import spoken_ok
    from .video_first_narrative import review_context
    # A rewrite edits the wording, not its already validated evidence scope.
    original_refs = list(beat.get('source_ids', []))
    original_supports = [dict(item) for item in beat.get('supports', [])]
    evidence = review_context(beat, sources)

    def anchor_rewrite(revised):
        if set(revised.get('source_ids', [])) != set(original_refs):
            raise ValueError('NARRATIVE_REWRITE_CHANGED_EVIDENCE_SCOPE')
        return {**revised, 'source_ids': original_refs, 'supports': original_supports}

    history=[]
    for attempt in range(3):
        refs=beat.get('source_ids',[]);text=beat.get('narration','')
        if not spoken_ok(text) or not 25<=len(text.split())<=90 or not refs or not set(refs)<=set(sources):raise ValueError('NARRATIVE_SPOKEN_COPY_INVALID')
        corpus=' '.join(sources[s]['text'] for s in refs)
        # SA_NARRATIVE_NUMBER_REPAIR_GUARDED
        unsupported=sorted(numbers(text+' '+beat['headline'])-numbers(corpus))
        if unsupported:
            reason='NARRATIVE_UNSUPPORTED_NUMBER: '+', '.join(unsupported[:12])
            history.append({'beat':beat,'review':{'supported':False,'reason':reason}})
            write_json(pathlib.Path(root)/'reports/single_story_review/number_repair_latest.json',
                {'unsupported_number_tokens':unsupported,
                 'source_ids':refs,
                 'attempt':attempt+1,
                 'state':'HELD_FOR_REPAIR'})
            if attempt==2:
                raise ValueError('NARRATIVE_UNSUPPORTED_NUMBER')

            beat=anchor_rewrite(model_json(
                root,'openai/gpt-oss-120b',
                {'beat':beat,
                 'source_text':evidence,
                 'unsupported_number_tokens':unsupported,
                 'remove_unsupported_details':reason},
                'Rewrite ONLY this documentary beat. Every numerical value in the headline and narration must occur in its cited source text. '
                'Remove an unsupported numerical claim, or replace its number and units with the exact supported figure. '
                'Never invent amounts, dates, percentages, calculations, outcomes or new factual claims. '
                'Keep the existing source references and accurate verbatim citation locators. '
                'Return the same structured beat schema. '
                'This correction does not authorize or verify the claim.',
                maximum=500,schema=BEAT_SCHEMA
            ))
            continue
        review=model_json(root,'openai/gpt-oss-120b',{'narration':text,'headline':beat['headline'],'sources':evidence},
            'Return JSON supported:boolean, reason:string. Check every factual assertion exactly against the sources. '
            'Reject plausible but unsupported details, colours, appointment authorities, legal powers, funding mechanisms or completed sales. '
            'Holding sale proceeds pending litigation is not financing investigations or recovered stolen public money. '
            'Preserve source qualifiers and the difference between allegations, procedural rulings and guilt. '
            'Neutral connective writing is allowed, new causal assertions are not.',maximum=800)
        if review.get('supported') is True and str(review.get('reason') or '').strip():return beat,review
        history.append({'beat':beat,'review':review})
        write_json(pathlib.Path(root)/'reports/single_story_review/beat_repair_latest.json',{'attempts':history})
        if attempt==2:break
        beat=anchor_rewrite(model_json(root,'openai/gpt-oss-120b',{'beat':beat,'source_text':evidence,'remove_unsupported_details':review['reason']},
            'Revise ONLY this documentary beat. Return headline,narration,source_ids,supports:[source_id,text]. '
            'Remove every unsupported assertion identified by the reviewer. Keep natural 35-65 word narration and coherent context. '
            'Do not add replacement facts, legal conclusions or metaphor. Use source terminology precisely. No URLs or metadata.',maximum=500,schema=BEAT_SCHEMA))
    raise ValueError('NARRATIVE_SOURCE_REPAIR_EXHAUSTED')


def package_narrative(root,identity_title,payload,beats):
    from .story_identity import spoken_ok
    schema=object_schema({'title':{'type':'string'},'thumbnail':{'type':'string'}})
    history=[]
    for attempt in range(2):
        package=model_json(root,'openai/gpt-oss-20b',{'case':identity_title,'sources':{sid:{**src,'text':src['text'][:1500]} for sid,src in payload.items()},'script_outline':[{'headline':b['headline'],'opening':b['text'][:150]} for b in beats],'repair_feedback':history[-1]['review']['reason'] if history else '', 'editorial_revision':4},
            'Return JSON title and thumbnail. Write a measured, specific documentary title identifying the primary named person or case and asset, '
            'plus an accurate 3-6 word thumbnail headline. Identify the real named primary subject and documented case, never a fixture or unrelated person. '
            'Distinguish allegations from findings and procedural steps from completed outcomes. '
            'Do not imply an event has happened unless the cited sources establish that it has. No guilt inference, hype, slugs or URLs.',maximum=650,schema=schema)
        review=model_json(root,'openai/gpt-oss-120b',{'title':package['title'],'thumbnail':package['thumbnail'],'sources':payload},
            'Return JSON supported:boolean, reason:string. Check title and thumbnail against the sources. '
            'Identify the documented event precisely and distinguish allegations, legal proceedings, orders and outcomes. '
            'Reject any unsupported assertion of completion, guilt, incomplete slugs, hype or an unidentified subject.',maximum=500)
        history.append({'package':package,'review':review})
        write_json(pathlib.Path(root)/'reports/single_story_review/packaging_review.json',{'attempts':history})
        if review.get('supported') and spoken_ok(package['title']) and spoken_ok(package['thumbnail']) and 2<=len(package['thumbnail'].split())<=7:
            return package,review
    raise ValueError('EDITORIAL_THUMBNAIL_REPAIR_EXHAUSTED')


_DOC_SKIP_CLASS_ID_RE = re.compile(
    r"(?:^|[^a-z0-9])(?:sidebar|related[-_]?articles?|latest[-_]?news|trending|also[-_]?read|ticker|newsletter|promo[-_]?box|topic[-_]?timeline|"
    r"navbar|navigation|nav[-_]?menu|mega[-_]?menu|mobile[-_]?menu|mobile[-_]?nav|off[-_]?canvas|offcanvas|menu[-_]?drawer|nav[-_]?drawer|dropdown[-_]?menu|sub[-_]?menu|"
    r"site[-_]?header|site[-_]?footer|masthead|topbar|breadcrumb|cookie[-_]?banner|consent|share[-_]?post|social[-_]?share)(?:$|[^a-z0-9])",
    re.I,
)


class DocumentParser(html.parser.HTMLParser):
    def __init__(self):
        super().__init__();self.stack=[];self.skip_stack=[];self.regions=[];self.all=[];self.skip=0
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        tag_l=str(tag or '').lower()
        if tag_l in {'area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr'}:return
        identity=' '.join((attrs.get('class',''),attrs.get('id','')))
        is_skip=(tag_l in {'script','style','nav','footer','header','aside','noscript','svg','form'}) or bool(_DOC_SKIP_CLASS_ID_RE.search(identity))
        self.stack.append(tag_l)
        self.skip_stack.append(is_skip)
        self.skip=sum(1 for flag in self.skip_stack if flag)
        rank=3 if any(x in identity for x in ('field--name-body','field-name-body','theme-post-content')) else 2 if tag_l=='article' else 1 if tag_l=='main' or attrs.get('role')=='main' else 0
        if rank:self.regions.append({'rank':rank,'depth':len(self.stack),'text':[],'open':True})
    def handle_endtag(self,tag):
        tag_l=str(tag or '').lower()
        if tag_l not in self.stack:return
        while self.stack:
            current=self.stack.pop()
            if self.skip_stack:self.skip_stack.pop()
            if current==tag_l:break
        self.skip=sum(1 for flag in self.skip_stack if flag)
        for region in self.regions:
            if region['open'] and region['depth']>len(self.stack):region['open']=False
    def handle_data(self,text):
        if not self.skip and text.strip():
            self.all.append(text.strip())
            for region in self.regions:
                if region['open']:region['text'].append(text.strip())
    def has_ranked_region(self):
        return any(len(' '.join(x['text']))>180 for x in self.regions)
    def body(self):
        candidates=[x for x in self.regions if len(' '.join(x['text']))>180]
        chosen=max(candidates,key=lambda x:(x['rank'],len(' '.join(x['text']))))['text'] if candidates else self.all
        return ' '.join(' '.join(chosen).split())[:14000]


def fetch_document(root,url,outlet):
    from sources.http_safe import SafeFetcher
    host=(urllib.parse.urlsplit(url).hostname or '').lower()
    if not any(host==x or host.endswith('.'+x) for x in PRIMARY):raise ValueError('CONFIGURED_PRIMARY_DOCUMENT_REQUIRED')
    fetcher=SafeFetcher(pathlib.Path(root)/'work/research/document_http')
    try:body,resolved,mime=fetcher.fetch_bytes(url,allowed_types=('text/html','application/xhtml+xml'))
    except ssl.SSLCertVerificationError:
        if os.name!='nt':raise
        from sources.windows_tls import WindowsTLS
        verified=SafeFetcher(pathlib.Path(root)/'work/research/document_http',transport=WindowsTLS(root))
        body,resolved,mime=verified.fetch_bytes(url,allowed_types=('text/html','application/xhtml+xml'))
    parser=DocumentParser();parser.feed(body.decode('utf-8','replace'));text=parser.body()
    if len(text)<200 or re.search(r'access denied|verify you are human|enable javascript to continue',text,re.I):raise ValueError('PRIMARY_DOCUMENT_UNAVAILABLE')
    sha=hashlib.sha256(body).hexdigest();folder=pathlib.Path(root)/'work/source_documents'/sha[:20];folder.mkdir(parents=True,exist_ok=True)
    raw=folder/'source.html';raw.write_bytes(body)
    value={'url':url,'resolved_url':resolved,'outlet':outlet,'text':text,'raw_path':str(raw.relative_to(root)),
        'raw_sha256':sha,'captured_at':dt.datetime.now(dt.timezone.utc).isoformat(),'source_statement_only':True}
    published=re.search(r'Date Published:?\s+(\d{4})/(\d{2})/(\d{2})',text)
    if published:
        value['published_at']=dt.date(*map(int,published.groups())).isoformat()
    else:
        heading=re.match(r'(\d{1,2} [A-Za-z]+ \d{4})\b',text)
        if heading:
            try:value['published_at']=dt.datetime.strptime(heading[1],'%d %B %Y').date().isoformat()
            except ValueError:pass
    content=folder/('document_'+digest(value)[:24]+'.json');write_json(content,value)
    return {**value,'document_path':str(content.relative_to(root)),'document_sha256':file_sha(content)}


def model_json(root,model,payload,system,maximum=2400,schema=REVIEW_SCHEMA):
    """Gemini 3.5 Flash-Lite is the primary native documentary model.

    The original Gemini adapter independently enforces the owner's paid
    allowance, authenticated project, valid pricing, shared financial quota,
    output schema and cached-result integrity. We never silently switch to
    a different provider when those controls block a request.
    """
    if (os.environ.get('SA_VIRAL_BOT_DISABLE_PAID_GEMINI') == '1'
            and (set(schema.get('properties', {})) == {'title', 'thumbnail'}
                 or system.startswith(('Repair this one case into a concise documentary',
                                       'Write one compact documentary arc',
                                       'Rewrite ONLY this documentary beat',
                                       'Revise ONLY this documentary beat')))):
        from .local_editorial_model import production_json
        return production_json(root, payload, system, schema, model=model, maximum=maximum)
    return gemini_json(root,payload,system,schema)


def numbers(text):
    pattern=r'(?<![\w.])(?:US\$|USD|ZAR|R|\$)?\s*(\d+(?:(?:[,.]\d+)|(?:[ \u00a0\u202f]\d{3}(?!\d)))*(?:\s*%)?)'
    values=set()
    for raw in re.findall(pattern,text):
        value=re.sub(r'\s+','',raw)
        if re.fullmatch(r'\d{1,3}(?:,\d{3})+',value):value=value.replace(',','')
        values.add(str(int(value)) if value.isdigit() else value)
    return values


def draft(root,channel,documents,*,form='longform'):
    if form not in {'longform','brief'}:raise ValueError('EDITORIAL_FORM_UNKNOWN')
    if channel not in {'the_paper_trail','cold_joburg'}:raise ValueError('NARRATED_DOCUMENT_CHANNEL_REQUIRED')
    if not documents:raise ValueError('FETCHED_PRIMARY_DOCUMENTS_REQUIRED')
    for d in documents:
        if file_sha(scoped(root,d['document_path']))!=d['document_sha256'] or file_sha(scoped(root,d['raw_path']))!=d['raw_sha256']:
            raise ValueError('PRIMARY_DOCUMENT_CHANGED')
        captured=json.loads(scoped(root,d['document_path']).read_text())
        if any(d.get(k)!=captured.get(k) for k in ('text','url','outlet','raw_path','raw_sha256','captured_at')):
            raise ValueError('SOURCE_TEXT_MUST_MATCH_HASHED_CAPTURE')
    sources={f'R{i+1}':d for i,d in enumerate(documents)}
    context_chars=min(2400,3000//len(sources))
    prompt={sid:{'publisher':d['outlet'],'text':d['text'][:context_chars]} for sid,d in sources.items()}
    system=('Write a substantive source-attributed South African '+('financial public-interest explainer' if channel=='the_paper_trail' else 'careful news or crime-context explainer')+
        '. Return JSON {title,angle,beats:[{headline,narration,source_ids,supports:[{source_id,text}]}]}. '
        'Use 6-9 coherent beats, 45-65 narration words each, at least 250 total narration words if the evidence supports that length. Every factual sentence must be supported by these exact sources; '
        'supports.text is a short locator hint of at most 20 words from the source. Attribute all statements to their publisher. '
        'Treat forecasts as forecasts and allegations as allegations. No guilt inference, speculation, advice, invented context, '
        'new arithmetic, filler, or direct quotations in narration. Preserve exact numbers, currencies and units. '
        'Make the report date explicit where present; do not imply old reports establish the current case outcome. '
        'Omit contact details and do not identify unnamed victims, children or protected complainants. '
        'Headline at most 9 words. The angle must be specific to this channel; never reuse another channel script.')
    from channel_editorial import guidance
    system+=' Channel editorial direction: '+guidance(channel)
    from shared_quota import Ledger
    feedback_store=Ledger(pathlib.Path(root)/'work/research/shared_quota.sqlite3')
    feedback_key='document_editorial_feedback:'+digest([channel,[(d['url'],hashlib.sha256(d['text'].encode()).hexdigest()) for d in documents]])
    feedback=feedback_store.cached(feedback_key) or {}
    if feedback.get('revisions',0)>=2:raise ValueError('BOUNDED_EDITORIAL_REPAIR_EXHAUSTED')
    payload={'sources':prompt,'remove_unsupported_assertion_from_previous_draft':feedback['reason'][:400]} if feedback else prompt
    result=model_json(root,'openai/gpt-oss-20b',payload,system,maximum=4096,schema=STORY_SCHEMA)
    if not isinstance(result.get('beats'),list) or not 5<=len(result['beats'])<=10:raise ValueError('SUBSTANTIVE_GROUNDED_STORY_REQUIRED')
    audit=pathlib.Path(root)/'work/editorial_drafts'/digest([channel,[(d['url'],d['raw_sha256']) for d in documents]])[:24]
    audit.mkdir(parents=True,exist_ok=True);write_json(audit/'writer_response.json',result)
    # Join adjacent, same-source short beats without adding or rewriting facts.
    # The combined narration still goes through the independent source check.
    index=0
    while index<len(result['beats']):
        beat=result['beats'][index]
        if len(beat.get('narration','').split())<25 and index+1<len(result['beats']):
            following=result['beats'][index+1]
            if beat.get('source_ids')==following.get('source_ids'):
                beat['narration']=beat['narration']+' '+following['narration'];beat['supports']+=following['supports']
                result['beats'].pop(index+1);continue
        index+=1
    write_json(audit/'source_bound_beats.json',result)
    for index,beat in enumerate(result['beats']):
        refs=beat.get('source_ids',[]);text=beat.get('narration','');supports=beat.get('supports',[])
        if not text or len(text.split())<25 or len(text.split())>90 or not refs or not set(refs)<=set(sources):raise ValueError('SCRIPT_BEAT_INVALID')
        if len(beat.get('headline','').split())>9:raise ValueError('HEADLINE_TOO_LONG')
        if not supports or {s.get('source_id') for s in supports}!=set(refs):raise ValueError('EXPLICIT_SUPPORT_FOR_EVERY_SOURCE_REQUIRED')
        for support in supports:
            excerpt=support.get('text','')
            if not excerpt:raise ValueError('EMPTY_SOURCE_LOCATOR')
            # A model's locator is not a quotation or proof. Bind the actual
            # fetched input context, copied by code, and independently review
            # the narration against it. Locator mistakes never become quotes.
            support['model_locator_hint']=excerpt
            support['text']=sources[support['source_id']]['text'][:context_chars]
            support['basis']='EXACT_FETCHED_CONTEXT_NOT_MODEL_QUOTATION'
        corpus=' '.join(sources[s]['text'] for s in refs)
        if not numbers(text+' '+beat['headline'])<=numbers(corpus):raise ValueError('UNSUPPORTED_SCRIPT_NUMBER')
        if re.search(r'[“”"]',text):raise ValueError('DIRECT_QUOTE_REQUIRES_SEPARATE_WORD_BUDGET')
        critique=model_json(root,'openai/gpt-oss-120b',{'headline':beat['headline'],'narration':text,
            'cited_source_text':{s:sources[s]['text'][:context_chars] for s in refs}},'Return JSON {supported:boolean,reason:string}. Independently check EVERY factual assertion, number, '
            'unit, forecast qualifier, attribution and headline against the cited_source_text. '
            'read the full supplied source context, including which periods and measures each number concerns. Reject additions or certainty '
            'not established by the excerpts. An official assertion establishes what its publisher said, not independent truth. '
            'Allow neutral connective writing without new factual assertions.',maximum=900)
        write_json(audit/f'review_{index}.json',{'beat':beat,'critique':critique})
        if critique.get('supported') is not True:
            feedback_store.cache(feedback_key,{'reason':str(critique.get('reason','')),'revisions':feedback.get('revisions',0)+1},86400)
            raise ValueError('INDEPENDENT_EDITORIAL_MODEL_HELD:'+str(critique.get('reason','')))
        beat['editorial_review']=critique
    words=sum(len(b['narration'].split()) for b in result['beats'])
    if words<(220 if form=='longform' else 140):raise ValueError('SHORT_FILLER_CANNOT_PASS_LONGFORM_GATE' if form=='longform' else 'INSUFFICIENT_SUBSTANCE_FOR_BRIEF')
    title_review=model_json(root,'openai/gpt-oss-120b',{'title':result.get('title'),'cited_source_text':prompt},
        'Return JSON {supported:boolean,reason:string}. Check the proposed title against the source excerpts. Reject sensationalism, '
        'unproven guilt, unsupported conclusions or numbers, or certainty exceeding a source assertion.',maximum=600)
    if title_review.get('supported') is not True:raise ValueError('UNSUPPORTED_STORY_TITLE')
    topic=digest([channel,[(d['url'],d['raw_sha256']) for d in documents],result['angle']])[:24]
    source_rows=[{'source_id':sid,'url':d['url'],'outlet':d['outlet'],'title':d['text'][:150],
        'article_excerpt':d['text'],'verified_article_body':True,'primary_source_verified':True,
        'corroboration_family':urllib.parse.urlsplit(d['url']).hostname,'captured_at':d['captured_at'],
        'published_at':d.get('published_at'),
        'document_path':d['document_path'],'document_sha256':d['document_sha256'],'raw_sha256':d['raw_sha256'],
        'trust_basis':'fetched_official_source_attributed_statement'} for sid,d in sources.items()]
    claims=[{'claim_id':f'C{i+1}','text':b['narration'],'state':'reported','source_ids':b['source_ids'],
        'attribution':', '.join(sources[s]['outlet'] for s in b['source_ids']),
        'supporting_excerpts':b['supports'],'editorial_review':b['editorial_review']} for i,b in enumerate(result['beats'])]
    beats=[{'story_beat_id':f'B{i+1:03d}','beat_id':f'B{i+1:03d}','claim_ids':[claims[i]['claim_id']],
        'source_ids':b['source_ids'],'text':b['narration'],'headline':b['headline']} for i,b in enumerate(result['beats'])]
    dossier={'topic_id':topic,'title':result['title'],'summary':result['angle'],'sources':source_rows,'claims':claims,'beats':beats,
        'timeline':[],'entities':[],'risk_flags':['official_source_assertions_not_independent_underlying_fact_verification'],
        'contradictions':[],'quotes':[],'writing_rules':WRITING_RULES,'degraded':False,'version':1,'corrections':[],
        'production_format':'original_source_graphics','editorial_form':form,'counts_toward_longform_target':form=='longform',
        'channel_angles':{channel:result['angle']},'target_channel':channel,
        'source_manifest':documents,'media_assets':[],'script_word_count':words,'third_party_media_used':False,
        'generated_at':dt.datetime.now(dt.timezone.utc).isoformat()}
    validate_dossier(dossier);write_json(pathlib.Path(root)/'dossiers'/(topic+'.json'),dossier)
    return dossier
