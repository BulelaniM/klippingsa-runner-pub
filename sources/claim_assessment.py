"""Occurrence is separate from truth. No outlet count establishes an allegation."""
import copy
import re
from .search_router import official

TRUTH={'ESTABLISHED_BY_OFFICIAL_RECORD','ALLEGED','DISPUTED','UNKNOWN'}
OCCURRENCE={'REPORTED_BY_ROOTS','ON_RECORD_OFFICIAL','SAID_ON_CAMERA','UNSOURCED'}

def assess(dossier):
    sources={s['source_id']:s for s in dossier['sources']};result=[]
    for original in dossier['claims']:
        c=copy.deepcopy(original);refs=[sources[s] for s in c.get('source_ids',[]) if s in sources]
        text=c['text'];crime=bool(re.search(r'\b(murder|fraud|corrupt\w*|accus\w*|arrest\w*|crime|stole|theft|alleg\w*)\b',text,re.I))
        entities=[e for e in dossier.get('entities',[]) if e.get('name','').lower() in text.lower()]
        named=crime and any(e.get('type') in {'person','subject','organization','company'} and e.get('public_status')!='agency' for e in entities)
        responses=[]
        reply=c.get('right_of_reply',{}).get('response')
        if reply:responses.append({'text':reply,'source_ids':c.get('source_ids',[])})
        responses.extend(x for x in dossier.get('denials',[]) if x.get('claim_id')==c['claim_id'])
        for s in refs:
            if not s.get('verified_article_body'):continue
            for sentence in __import__('sources.story_identity',fromlist=['sentences']).sentences(s.get('article_excerpt','')):
                if re.search(r'\b(?:denied|denies|rejected the allegations?|said in response|responded that|no comment)\b',sentence,re.I):
                    if not any((r.get('text') or r.get('response'))==sentence for r in responses):responses.append({'text':sentence,'source_ids':[s['source_id']]})
        primary=[s for s in refs if official(s['url']) and s.get('verified_article_body') is True]
        records=[s for s in primary if s.get('record_type') in {'court_finding','commission_finding','regulator_finding','official_document'}
            and s.get('finding_text') and s['finding_text'] in s.get('article_excerpt','')
            and (text==s['finding_text'] or c.get('verbatim_record_text')==s['finding_text'])
            and s.get('document_anchor') and s.get('capture_sha256')]
        camera=any(s.get('kind')=='video' and s.get('speaker_visible') is True and
            s.get('timing_verified') is True and s.get('verbatim_transcript')==text for s in refs)
        attributable=any(s.get('verified_article_body') is True and s.get('outlet') and (
            text in s.get('article_excerpt','') or (s.get('primary_statement') and s['primary_statement'] in s.get('article_excerpt',''))) for s in refs)
        occurrence='ON_RECORD_OFFICIAL' if primary else 'SAID_ON_CAMERA' if camera else 'REPORTED_BY_ROOTS' if refs else 'UNSOURCED'
        disputed=bool(responses or any(x.get('claim_id')==c['claim_id'] for x in dossier.get('contradictions',[])))
        truth='ESTABLISHED_BY_OFFICIAL_RECORD' if records else 'DISPUTED' if disputed else 'ALLEGED' if crime or c.get('state')=='alleged' else 'UNKNOWN'
        if attributable or camera:c['state']='alleged' if truth in {'ALLEGED','DISPUTED'} else 'reported'
        c.update(claim_type='CRIME_OR_CORRUPTION' if crime else 'FINANCIAL' if re.search(r'\bR\s?\d|\brand\b',text,re.I) else 'PUBLIC_INTEREST',
            occurrence_status=occurrence,truth_status=truth,named_entities=[e['name'] for e in entities],
            supporting_evidence_ids=[s['source_id'] for s in refs],canonical_urls=[s['url'] for s in refs],
            named_person_risk=named,responses=responses,
            allegation_attributable=attributable,
            official_statement_verified=bool(primary) and attributable,
            assessment_reason='EXACT_CAPTURED_OFFICIAL_RECORD' if records else 'REPETITION_IS_NOT_TRUTH',
            wording_mode='OFFICIAL_RECORD' if records else 'ATTRIBUTED_ALLEGATION' if crime else 'ATTRIBUTED_REPORT')
        result.append(c)
    return result

def channel_eligible(claims,channel):
    if not claims:return False,'NO_SUPPORTED_CORE_PREMISE'
    for c in claims:
        if c['occurrence_status']=='UNSOURCED':return False,'UNSOURCED_CLAIM'
        if (channel!='klippingsa' and c.get('narrative_source_reviewed') is True and c.get('captured_sources_verified') is True
                and c.get('source_review',{}).get('supported') is True):continue
        if channel=='klippingsa':
            if c['occurrence_status']!='SAID_ON_CAMERA':return False,'VISIBLE_SPEAKER_TIMED_CONTEXT_REQUIRED'
        elif c['truth_status'] not in {'ESTABLISHED_BY_OFFICIAL_RECORD'} and not (
            c['truth_status'] in {'ALLEGED','DISPUTED'} and c.get('allegation_attributable') is True) and not (
            c['occurrence_status']=='ON_RECORD_OFFICIAL' and c.get('official_statement_verified') is True):
            return False,'CAPTURED_RECORD_OR_ATTRIBUTABLE_ALLEGATION_REQUIRED'
    return True,'CORE_PREMISE_SUPPORTED'

def wording(claim):
    """Evidence-ledger text only. Narrated outputs require the reviewed writer."""
    return ' '.join([claim['text']]+[r.get('text') or r.get('response') for r in claim.get('responses',[]) if r.get('text') or r.get('response')])
