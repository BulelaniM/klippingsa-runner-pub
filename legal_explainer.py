"""Evidence-only legal-document contracts; never infers current law or advice."""
import copy
import re
import hashlib
from newsroom.common import public_link,utc

KINDS={'pleading','filed_evidence','interim_order','judgment','operative_order','appeal','statute'}

def validate_document(document,ledger):
    result=copy.deepcopy(document);issues=[]
    cid=document.get('claim_id');claim=ledger['claims'].get(cid)
    if not claim:issues.append('CLAIM_REFERENCE_MISSING')
    url=document.get('public_primary_source_url')
    if not public_link(url) or not claim or url not in [s['url'] for s in claim['sources']]:issues.append('PRIMARY_SOURCE_MISMATCH')
    if document.get('kind') not in KINDS:issues.append('PROCEEDING_TYPE_UNKNOWN')
    if document.get('authenticity_verified') is not True or not document.get('body_sha256'):issues.append('DOCUMENT_AUTHENTICITY_UNVERIFIED')
    quote=document.get('quoted_text','');body=document.get('body_excerpt','')
    if hashlib.sha256(body.encode('utf-8')).hexdigest()!=document.get('body_sha256'):issues.append('DOCUMENT_BODY_HASH_MISMATCH')
    if not claim or not any(s.get('body_verified') is True and body and body in s.get('body_excerpt','') for s in claim['sources']):issues.append('BODY_NOT_IN_VERIFIED_SOURCE_RECORD')
    if not quote or quote not in body or len(quote.split())>25:issues.append('EXACT_BOUNDED_QUOTE_REQUIRED')
    if not document.get('page_paragraph_refs') and not document.get('section'):issues.append('PRECISE_ANCHOR_REQUIRED')
    if document.get('kind')=='statute':
        for key in ('act_title','act_number_year','section','in_force_date','effective_version_source','version_as_of'):
            if not document.get(key):issues.append('STATUTE_VERSION_UNCERTAIN')
        if document.get('amendments_checked') is not True:issues.append('AMENDMENTS_UNCHECKED')
        if document.get('section') not in document.get('verified_sections',[]):issues.append('WRONG_OR_UNVERIFIED_PROVISION')
    if document.get('kind') in {'judgment','operative_order','interim_order'}:
        if not document.get('operative_text') or document['operative_text'] not in body:issues.append('OPERATIVE_HOLDING_UNVERIFIED')
        if not document.get('court_or_body') or not document.get('judgment_date'):issues.append('COURT_OR_DATE_UNVERIFIED')
    if document.get('parties')!=document.get('verified_parties'):issues.append('PARTY_IDENTITY_MISMATCH')
    result['verification_status']='NEEDS_VERIFICATION' if issues else 'VERIFIED_OFFLINE'
    result['issues']=sorted(set(issues));result['settled_fact_render_allowed']=not issues and bool(claim and claim['status']=='confirmed' and claim['scope']=='source_statement') and document['kind'] in {'judgment','operative_order','statute'}
    result['is_final_ruling']=document.get('kind') in {'judgment','operative_order'} and document.get('final') is True and document.get('appeal_status') not in {'pending','stayed'}
    return result

def scenario(row,documents):
    row=copy.deepcopy(row)
    if not row.get('explicit_if_conditions') or not row.get('legal_basis') or row['legal_basis'] not in [d['public_primary_source_url'] for d in documents if d['verification_status']=='VERIFIED_OFFLINE']:
        raise ValueError('CONDITIONS_AND_VERIFIED_LEGAL_BASIS_REQUIRED')
    if re.search(r'\b\d+(?:\.\d+)?\s*%|\bwill certainly\b|\bguaranteed\b',row.get('what_might_happen',''),re.I):raise ValueError('PREDICTION_CERTAINTY_UNSUPPORTED')
    row.update(uncertainty_label='POSSIBLE/UNCERTAIN',not_a_finding=True,date_as_of=row.get('date_as_of') or utc(),
               narration_hedge='One possible outcome, if the stated conditions hold; this is analysis, not the court decision.')
    row.setdefault('counterarguments',[]);row.setdefault('unknown_facts',[])
    return row

def build(dossier,ledger,documents,scenarios=(),format='legal_case_explainer'):
    checked=[validate_document(d,ledger) for d in documents]
    required='statute' if format=='statute_explainer' else None
    eligible=[d for d in checked if d['verification_status']=='VERIFIED_OFFLINE' and (not required or d['kind']==required)]
    return {'editorial_format':format,'dossier_id':dossier['topic_id'],
            'status':'VERIFIED_OFFLINE' if eligible else 'HOLD','documents':checked,
            'sections':['Why this matters','Parties and procedural status','Relevant law in plain language',
                        'Evidence, arguments and findings','What was and was not decided','Conditional possibilities','Takeaway and sources'],
            'scenarios':[scenario(row,checked) for row in scenarios],
            'unresolved_text_label':'NEEDS_VERIFICATION','personalized_legal_advice':False,
            'corrections':dossier.get('corrections',[]),'new_findings_inferred':False}
