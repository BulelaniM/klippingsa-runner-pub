"""Grounded explanatory diagrams through the existing original-graphics engine."""
import json,pathlib,re,copy
import os
from newsroom.common import digest,file_sha,scoped,write_json
from .document_story import object_schema,gemini_json,publisher_name,REVIEW_SCHEMA
NODE=object_schema({'label':{'type':'string'},'detail':{'type':'string'},'source_id':{'type':'string'},'support':{'type':'string'}})
DIAGRAM=object_schema({'beat_id':{'type':'string'},'kind':{'type':'string','enum':['process','timeline','comparison']},'heading':{'type':'string'},'nodes':{'type':'array','items':NODE},'links':{'type':'array','items':{'type':'string'}}})
SCHEMA=object_schema({'diagrams':{'type':'array','items':DIAGRAM}})
def basis(d):
    return digest({'narrative_proof':d['narrative_proof'],'beats':[{k:b[k] for k in ('beat_id','text','claim_ids','source_ids')} for b in d['beats']],
        'sources':[{k:s.get(k) for k in ('source_id','url','research_text','article_excerpt')} for s in d['sources']]})
def validate(plan,d):
    beats={b['beat_id']:b for b in d['beats']};sources={s['source_id']:s for s in d['sources']}
    if len(plan['diagrams'])!=len(beats) or {v['beat_id'] for v in plan['diagrams']}!=set(beats):raise ValueError('DIAGRAM_BEAT_COVERAGE_REQUIRED')
    if len({v['beat_id'] for v in plan['diagrams']})!=len(plan['diagrams']):raise ValueError('DIAGRAM_BEAT_DUPLICATE')
    norm=lambda text:re.sub(r'\s+',' ',text).strip().casefold()
    for v in plan['diagrams']:
        b=beats[v['beat_id']]
        if not (2 if v['kind']=='comparison' else 3)<=len(v['nodes'])<=4:raise ValueError('EXPLANATORY_GRAPH_STRUCTURE_REQUIRED')
        if v['kind']=='comparison':
            if len(v['links']) not in {0,len(v['nodes'])-1}:raise ValueError('COMPARISON_LINK_COUNT_INVALID')
            if any(re.search(r'leads? to|causes?|therefore|results? in|transfers? to|pays? to',str(link),re.I) for link in v['links']):raise ValueError('COMPARISON_CAUSAL_CHAIN_REFUSED')
        elif len(v['links'])!=len(v['nodes'])-1:raise ValueError('EXPLANATORY_GRAPH_LINKS_REQUIRED')
        if len(v['heading'].split())>10:raise ValueError('DIAGRAM_HEADING_TOO_LONG')
        for n in v['nodes']:
            if len(n['label'].split())>7 or len(n['detail'].split())>16:raise ValueError('DIAGRAM_NODE_TOO_LONG')
            if n['source_id'] not in b['source_ids']:raise ValueError('DIAGRAM_SOURCE_OUTSIDE_BEAT')
            src=sources[n['source_id']];text=src.get('research_text') or src['article_excerpt']
            if len(n['support'].split())<3 or norm(n['support']) not in norm(text):raise ValueError('DIAGRAM_SUPPORT_LOCATOR_REQUIRED')
            if re.search(r'https?://|www\.|PARAPHRASE:',n['label']+' '+n['detail'],re.I):raise ValueError('DIAGRAM_MACHINE_COPY_REFUSED')
    return plan

def enabled(root):
    """Opt-in only; no paid model call can occur in cached-review-only mode."""
    path=pathlib.Path(root)/'config/document_visuals.json'
    config=json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
    return config.get('enabled') is True or local_review_mode()

def local_review_mode():
    """Allow one local-only diagram pass through shared Groq + Qwen review.

    It is enabled only inside the native local renderer with paid Gemini
    explicitly disabled; regular controller runs continue to obey config.
    """
    return os.environ.get('SA_VIRAL_BOT_LOCAL_PRODUCTION')=='1' and os.environ.get('SA_VIRAL_BOT_DISABLE_PAID_GEMINI')=='1'

def local_flyfofa_plan(d):
    """Source-literal explanatory storyboard for the existing Flyfofa episode.

    Node details are short summaries; each is bound below to a contiguous
    passage from its cited captured article. The diagrams are original editorial
    illustrations, not documents or photographs from the case.
    """
    if d.get('topic_id')!='a38d86022820ed112f977ba1_O9087c576de215d32f0':
        raise ValueError('LOCAL_SOURCE_DERIVED_DIAGRAM_CASE_UNSUPPORTED')
    def node(label,detail,source_id,support):
        return {'label':label,'detail':detail,'source_id':source_id,'support':support}
    rows=[
      {'beat_id':'B001','kind':'timeline','heading':'From Dry Lease to Tribunal Ruling',
       'nodes':[node('2016 dry lease','SAA contracted two B737-300F aircraft','R1','SAA entered a three-year dry-lease agreement with Flyfofa for two B737-300F aircraft'),
                node('2019 extension','Further 36 months for one freighter','R1','a further 36-month arrangement for the provision of a B737-300 freighter'),
                node('Tribunal ruling','Extension set aside','R1','judgment setting aside South African Airways’ (SAA) decision to extend its dry-lease agreement')],
       'links':['2019 deal','Court ruling']},
      {'beat_id':'B002','kind':'comparison','heading':'Grounding, Payments and Public Cost',
       'nodes':[node('Grounded aircraft','Grounding period formed part of the account','R1','period during which aircraft ZS-TGG was grounded'),
                node('Payments continued','SAA paid during the grounded period','R1','SAA made payments to Flyfofa during the period the aircraft was grounded'),
                node('Public cost','Tribunal criticised the Board conduct','R1','This is a cost to the public')],
       'links':[]},
      {'beat_id':'B003','kind':'timeline','heading':'The Tribunal’s Follow-up Directions',
       'nodes':[node('Judgment referral','Registrar sends judgment to the Minister','R1','ordered the Registrar to send the judgment to the Minister responsible for SAA'),
                node('Accountability steps','Minister considers appropriate action','R1','whether appropriate steps should be taken against those who served on the SAA Board'),
                node('Report due','Minister reports within 90 days','R1','within 90 days of the date of the order')],
       'links':['Referral','Deadline']},
      {'beat_id':'B004','kind':'timeline','heading':'The Investigation’s Stated Mandate',
       'nodes':[node('Proclamation R2','Signed in 2020','R1','President Cyril Ramaphosa signed Proclamation R2 of 2020'),
                node('SAA inquiry','Specified allegations concerning SAA','R1','authorising an investigation into certain allegations concerning the affairs of SAA'),
                node('Listed scope','Aircraft procurement and service contracts','R1','including the procurement of or contracting for Airbus aircraft')],
       'links':['Mandate','Scope']},
      {'beat_id':'B005','kind':'comparison','heading':'The SIU’s Stated Recovery Aims',
       'nodes':[node('Implement findings','Investigation outcomes','R1','efforts to implement investigation outcomes'),
                node('Consequence management','Institutional accountability','R1','promote consequence management'),
                node('Recover losses','State institution financial losses','R1','recover financial losses suffered by State institutions')],
       'links':[]},
      {'beat_id':'B006','kind':'comparison','heading':'What Flyfofa Must Account For',
       'nodes':[node('Payments received','Amounts received from SAA','R5','all amounts received from SAA'),
                node('Documented costs','Costs properly incurred performing the agreement','R5','costs properly and actually incurred in performing the agreement'),
                node('Grounded period','Include ZS-TGG grounding and substitutes','R5','period during which aircraft ZS-TGG was grounded'),
                node('Account deadline','Within 30 days from 11 September 2026','R5','within 30 days from 11 September 2026')],
       'links':[]}]
    return validate({'diagrams':rows},d)

def prepare(root,d):
    root=pathlib.Path(root);key=basis(d)
    cfg_path=root/'config/document_visuals.json'
    cfg=json.loads(cfg_path.read_text(encoding='utf-8')) if cfg_path.exists() else {}
    local_mode=local_review_mode()
    # Explicit case-scoped overrides preserve prior immutable paid/review records.
    # A corrected review MUST be written to a new filename; never mutate a
    # previously referenced plan whose hash may be pinned in old render receipts.
    overrides=cfg.get('reviewed_case_plan_paths') or {}
    if not isinstance(overrides,dict):raise ValueError('REVIEWED_PLAN_OVERRIDE_INVALID')
    selected=overrides.get(d.get('topic_id'))
    if selected is None:
        if local_mode and d.get('topic_id')=='a38d86022820ed112f977ba1_O9087c576de215d32f0':
            pointer=root/'work/document_visuals'/'reviews'/('flyfofa_'+key[:24]+'_layout2.json')
        else:pointer=root/'work/document_visuals'/(key+'.json')
    else:
        if not isinstance(selected,str) or not re.fullmatch(
                r'work/document_visuals/reviews/[a-zA-Z0-9_-]{8,120}\.json',selected):
            raise ValueError('REVIEWED_PLAN_OVERRIDE_PATH_REFUSED')
        pointer=scoped(root,selected)
    if cfg.get('enabled') is not True and not local_mode:raise ValueError('DOCUMENT_DIAGRAMS_NOT_ENABLED')
    if not pointer.is_file() and cfg.get('cached_review_only',True) and not local_mode:
        raise ValueError('REVIEWED_DOCUMENT_DIAGRAM_PLAN_REQUIRED_NO_PAID_GENERATION')
    if pointer.is_file():
        audit=json.loads(pointer.read_text(encoding='utf-8'))
        if audit.get('basis')!=key or audit.get('review',{}).get('supported') is not True:raise ValueError('VISUAL_PLAN_REVIEW_REQUIRED')
        # A boolean model-review result alone is insufficient. Bind the cached
        # approval to the exact case and to the current claim/source ledger.
        from evidence_ledger import build
        ledger=build(d)
        if (audit.get('dossier_id')!=d['topic_id'] or
            audit.get('ledger_claims_sha256')!=digest(ledger['claims']) or
            audit.get('ledger_beats_sha256')!=digest(ledger['beats'])):
            raise ValueError('VISUAL_PLAN_REVIEW_LEDGER_BINDING_CHANGED')
        plan=validate(audit['plan'],d)
    else:
        from .independent_review import enabled as compact_canary
        compact = local_mode and compact_canary()
        payload={'beats':[{k:b[k] for k in ('beat_id','headline','text','source_ids')} for b in d['beats']],
            'sources':{s['source_id']:{'publisher':publisher_name(s),'text':(s.get('research_text') or s['article_excerpt'])[:7000]} for s in d['sources']}}
        if compact:
                from .video_first_narrative import evidence_chunks
                cited = {sid for beat in payload['beats'] for sid in beat['source_ids']}
                sources = {}
                for sid in cited:
                    source = payload['sources'][sid]
                    windows = evidence_chunks(source['text'], max_chars=600)
                    sources[sid] = {**source, 'text': ' [Noncontiguous excerpts] '.join(
                        windows[:1] + (windows[-1:] if len(windows) > 1 else []))}
                payload['sources'] = dict(sorted(sources.items()))
        system=('Storyboard an evidence-grounded case explainer using ORIGINAL explanatory diagrams, not quote cards. '
            'For EVERY beat return beat_id, kind process/timeline/comparison, heading <=10 words, 3-4 nodes (or 2-4 for comparison). Return links as an empty array for a comparison; otherwise one short evidenced link label between each sequential pair. '
            'Each node has label <=7 words, detail <=16 words, a source_id cited by that beat, and support: an EXACT contiguous short source passage (3-18 words) supporting its factual label/detail. '
            'Explain the actual court process, competing positions, preservation costs, legal tests and sale-proceeds safeguards where relevant. '
            'Vary the visual purpose across the story. Do not repeat three generic investigation steps. '
            'Use comparison layout for alternative positions/tests that are not chronological. Process arrows may show only explicitly reported relationships; no invented cash flows, causality, legal powers or outcomes. '
            'Use dates only when explicit. Preserve attribution, provisional status and allegation qualifiers. No conviction/guilt inference, invented quotes, logos or URL labels. '
            'Do not turn the full narration into boxes. Nodes should explain concrete relationships visually.')
        if local_mode and d.get('topic_id')=='a38d86022820ed112f977ba1_O9087c576de215d32f0':
            plan=local_flyfofa_plan(d)
        else:plan=gemini_json(root,payload,system,SCHEMA)
        if compact:
            from .local_editorial_model import production_json
            beats_by_id = {beat['beat_id']: beat for beat in d['beats']}
            for index, diagram in enumerate(plan['diagrams']):
                beat = beats_by_id.get(diagram['beat_id'])
                if beat is None:
                    raise ValueError('DIAGRAM_BEAT_COVERAGE_REQUIRED')
                try:
                    validate({'diagrams': [diagram]}, {**d, 'beats': [beat]})
                    if diagram['kind'] != 'comparison' or diagram['links']:
                        raise ValueError('COMPACT_DIAGRAM_REQUIRES_NON_CAUSAL_COMPARISON')
                except ValueError as exc:
                    repair_sources = {sid: payload['sources'][sid] for sid in beat['source_ids']}
                    locators = {}
                    for sid, source in repair_sources.items():
                        for excerpt in source['text'].split(' [Noncontiguous excerpts] '):
                            words = excerpt.split()
                            for start in range(0, len(words), 12):
                                span = words[start:start + 16]
                                if len(span) >= 3:
                                    locators[str(len(locators) + 1)] = (sid, ' '.join(span))
                    if not locators:
                        raise ValueError('DIAGRAM_NO_CAPTURED_LOCATOR_OPTIONS') from exc
                    node_schema = object_schema({'label': {'type': 'string'}, 'detail': {'type': 'string'},
                                                 'locator_id': {'type': 'integer'}})
                    repair_schema = object_schema({**DIAGRAM['properties'],
                        'nodes': {'type': 'array', 'items': node_schema}})
                    fixed = production_json(root, {'beat': beat, 'captured_locators': locators,
                        'rejected_diagram': diagram, 'problem': str(exc)},
                        'Repair one source-grounded diagram. Keep its beat_id. Use a comparison of different documented aspects, with two to four nodes and an empty links array. '
                        'Do not use any dates or time expressions in the heading, labels or details. '
                        'For every node, return only the integer locator_id of a supplied passage that supports its label and detail. '
                        'Never infer an event or causal link.',
                        repair_schema, maximum=750)
                    for node in fixed['nodes']:
                        choice = locators.get(str(node.pop('locator_id')))
                        if choice is None:
                            raise ValueError('DIAGRAM_CAPTURED_LOCATOR_ID_INVALID')
                        node['source_id'], node['support'] = choice
                    if fixed['kind'] != 'comparison' or fixed['links']:
                        raise ValueError('COMPACT_DIAGRAM_REQUIRES_NON_CAUSAL_COMPARISON')
                    validate({'diagrams': [fixed]}, {**d, 'beats': [beat]})
                    plan['diagrams'][index] = fixed
            validate(plan, d)
        for attempt in range(3):
            try:validate(plan,d);break
            except ValueError as exc:
                write_json(root/'work/document_visuals'/('rejected_'+digest(plan)+'.json'),{'plan':plan,'reason':str(exc)})
                if attempt==2:
                    sources={s['source_id']:s for s in d['sources']};bad=[]
                    norm=lambda text:re.sub(r'\s+',' ',text).strip().casefold()
                    for diagram in plan['diagrams']:
                        for index,node in enumerate(diagram['nodes']):
                            source=sources.get(node['source_id'],{});text=source.get('research_text') or source.get('article_excerpt','')
                            if norm(node['support']) not in norm(text) or len(node['support'].split())<3:bad.append((diagram,index,node,text))
                    if not 1<=len(bad)<=3:raise
                    for diagram,index,node,text in bad:
                        diagram['nodes'][index]=gemini_json(root,{'node_to_repair':node,'ONLY_AUTHORITATIVE_SOURCE_TEXT':text},
                            'Repair this single diagram node using ONLY the authoritative source text supplied. The support must be an exact contiguous 3-18 word passage from that text, never from the node or narrator. Correct the label/detail if needed to avoid unsupported facts or a misleading seizure/guilt implication. Keep label <=7 words and detail <=16 words. Keep the same source_id. Return the repaired node.',NODE)
                    validate(plan,d);break
                plan=gemini_json(root,{'source_material':payload,'rejected_plan':plan,'validation_error':str(exc)},
                    system+' Repair the rejected plan. ALL support strings must be exact contiguous 3-18 word passages copied from the cited source text, with no ellipses or paraphrase. Check every node, not only the first reported error. If a label/detail is unsupported, replace it with an accurate, source-supported explanation. Return the complete repaired plan.',SCHEMA)
        review=gemini_json(root,{'sources':payload['sources'],'visual_plan':plan},
            'Review every diagram against the source text, including arrows and implied relationships. Reject invented chronology/causality, assumptions about ownership, legal outcome, financing or recovery of public money, unsupported dates/amounts, missing allegation qualifiers, and support locators that do not support the label and detail. Check that comparisons do not pretend to be sequential processes. Return supported true only if all diagrams are accurate and useful explanatory diagrams rather than narration paragraphs.',REVIEW_SCHEMA)
        if review.get('supported') is not True:raise ValueError('DIAGRAM_EDITORIAL_REVIEW_HELD: '+review.get('reason',''))
        from evidence_ledger import build
        bound=build(d)
        engine=('source-literal local storyboard + independent Qwen review' if local_mode and d.get('topic_id')=='a38d86022820ed112f977ba1_O9087c576de215d32f0'
                else 'shared Groq generation + independent Qwen review' if local_mode else 'existing scheduled Gemini client')
        if compact:
            engine = 'shared Groq generation + independent Gemini review'
        audit={'basis':key,'dossier_id':d['topic_id'],'ledger_claims_sha256':digest(bound['claims']),'ledger_beats_sha256':digest(bound['beats']),'plan':plan,'review':review,'engine':engine,'paid_gemini_calls':0 if local_mode and not compact else None,'schema_version':1};write_json(pointer,audit)
    proof={'path':str(pointer.relative_to(root)),'sha256':file_sha(pointer)}
    from evidence_ledger import build
    from original_graphics import create
    ledger_path=root/'work/document_visuals'/('ledger_'+key+'.json');ledger=build(d)
    if ledger_path.exists():
        previous=json.loads(ledger_path.read_text(encoding='utf-8'))
        if previous['claims']!=ledger['claims'] or previous['beats']!=ledger['beats']:raise ValueError('DIAGRAM_LEDGER_CHANGED')
    else:write_json(ledger_path,ledger)
    generated={}
    for v in plan['diagrams']:
        generated[v['beat_id']]=[]
        for step in range(3):
            effect={'type':'explanatory','beat_id':v['beat_id'],'diagram':v,'visual_review':proof,
                    'reveal_nodes':min(len(v['nodes']),step+2),'focus_node':(-1 if step==2 else min(len(v['nodes'])-1,step if v['kind']=='comparison' else step+1))}
            asset=create(root,ledger_path,effect,d['target_channel']);asset['visual_review']=proof
            generated[v['beat_id']].append(asset)
    return generated

def verify_effect(root,ledger,effect):
    proof=effect.get('visual_review',{});p=scoped(root,proof.get('path',''))
    if file_sha(p)!=proof.get('sha256'):raise ValueError('EXPLANATORY_VISUAL_REVIEW_CHANGED')
    audit=json.loads(p.read_text(encoding='utf-8'));v=effect['diagram']
    if audit.get('dossier_id')!=ledger['dossier_id'] or audit.get('ledger_claims_sha256')!=digest(ledger['claims']) or audit.get('ledger_beats_sha256')!=digest(ledger['beats']):raise ValueError('DIAGRAM_REVIEW_LEDGER_BINDING_CHANGED')
    if audit.get('review',{}).get('supported') is not True or v not in audit['plan']['diagrams']:raise ValueError('EXPLANATORY_DIAGRAM_NOT_REVIEWED')
    if v['beat_id']!=effect['beat_id'] or effect['beat_id'] not in ledger['beats']:raise ValueError('DIAGRAM_BEAT_MISMATCH')
    allowed=set(ledger['beats'][effect['beat_id']]['source_ids'])
    if not all(n['source_id'] in allowed for n in v['nodes']):raise ValueError('DIAGRAM_SOURCE_MISMATCH')
    if not 2<=effect['reveal_nodes']<=len(v['nodes']) or not -1<=effect['focus_node']<len(v['nodes']):raise ValueError('DIAGRAM_REVEAL_INVALID')
