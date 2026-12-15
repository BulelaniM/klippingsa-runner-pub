"""V8.18 optional publisher article provenance REVIEW, not evidence admission.

Designed for original SearchRouter.inspect_historical_provenance. No default
network calls, no persistent settings and no changes to cached router results.
Every date is a publisher assertion; identity from title is only an indicator.
"""
from __future__ import annotations
import urllib.error
import urllib.parse

from . import article_provenance_v817 as article

CANDIDATE_TOKENS=frozenset({'maumela','tembisa','ferrari','sf90','hospital','siu'})

def inspect_results(rows, *, max_articles=2, metadata_fetch=None):
    if not isinstance(rows,list):raise ValueError('ARCHIVAL_RESULTS_LIST_REQUIRED')
    if type(max_articles) is not int or not 1 <= max_articles <= 2:
        raise ValueError('PROVENANCE_ARTICLE_BUDGET_INVALID')
    fetch=metadata_fetch if metadata_fetch is not None else article.fetch_metadata
    if not callable(fetch):raise ValueError('METADATA_FETCHER_NOT_CALLABLE')
    selected=[]; seen=set(); invalid=0; identity_holds=0
    for r in rows[:50]:
        if not isinstance(r,dict):invalid+=1;continue
        u=article.candidate_url(r.get('canonical_url') or r.get('url'))
        if not u:invalid+=1;continue
        if u in seen:continue
        seen.add(u)
        title=str(r.get('title') or '')[:250]
        context=(title+' '+urllib.parse.urlsplit(u).path).lower()
        if not any(token in context for token in CANDIDATE_TOKENS):continue
        selected.append((u,title))
        if len(selected)>=max_articles:break
    out={'status':'NO_ELIGIBLE_ALLOWLISTED_ARTICLES' if not selected else 'PUBLISHER_PROVENANCE_OBSERVED_RIGHTS_HOLD',
         'candidates':len(selected),'inspected':0,'publication_dates_publisher_asserted':0,
         'explicit_morgan_title_indicators':0,'ambiguous_or_other_person_holds':0,
         'provider_backoff_stop':False,'invalid_or_non_allowlisted':invalid,
         'http_fetch_attempts':0,'timeout_retries':0,'timeout_retry_successes':0,'timeout_retry_exhausted':0,
         'records':[], 'rights':'HOLD','claims':'UNVERIFIED','independent_corroboration':False,
         'media_promoted':0,'release':'HOLD'}
    for u,title in selected:
        record={'source_url':u,'router_title':title,'status':'UNFETCHED','rights':'HOLD','claims':'UNVERIFIED','media_approved':False}
        attempts=0
        try:
            # Retry ONLY an observed socket TimeoutError, once per article.
            # The initial request retains V8.17's timeout; the retry uses 12s.
            # No retry for HTTP 429/503, redirects, non-HTML, URL mismatch,
            # unexpected exceptions or invalid provenance.
            try:
                attempts+=1;out['http_fetch_attempts']+=1
                evidence=fetch(u)
            except TimeoutError:
                out['timeout_retries']+=1
                attempts+=1;out['http_fetch_attempts']+=1
                try:
                    evidence=(article.fetch_metadata(u,timeout=12) if metadata_fetch is None else fetch(u))
                except TimeoutError:
                    out['timeout_retry_exhausted']+=1
                    raise
                else:
                    out['timeout_retry_successes']+=1
            if not isinstance(evidence,dict):raise ValueError('ARTICLE_METADATA_MAPPING_REQUIRED')
            if article.candidate_url(evidence.get('url'))!=u:raise ValueError('ARTICLE_METADATA_URL_MISMATCH')
            # Use only recognized fields; never copy untrusted claims/approval flags.
            pub_status=evidence.get('publication_date_status')
            date=evidence.get('candidate_published_date') if pub_status=='PUBLISHER_ASSERTED_ONLY' else None
            date=article.iso_date(date) if isinstance(date,str) else None
            person=evidence.get('identity_from_html_title')
            if person not in ('MORGAN_MENTIONED_IN_TITLE','HANGWANI_MENTIONED_IN_TITLE','SURNAME_OR_UNCONFIRMED'):
                person='SURNAME_OR_UNCONFIRMED'
            record.update(status='ARTICLE_METADATA_REVIEW_ONLY',publisher_asserted_publication_date=date,
                          publication_date_status=pub_status if pub_status in ('PUBLISHER_ASSERTED_ONLY','CONFLICT','MISSING') else 'UNVERIFIED',
                          title_identity_indicator=person,
                          case_identity_status=('TITLE_INDICATOR_ONLY_NOT_CORROBORATED' if person=='MORGAN_MENTIONED_IN_TITLE' else 'HOLD_OTHER_OR_AMBIGUOUS_PERSON'),
                          html_title=str(evidence.get('html_title') or '')[:220])
            if date:out['publication_dates_publisher_asserted']+=1
            if person=='MORGAN_MENTIONED_IN_TITLE':out['explicit_morgan_title_indicators']+=1
            else:out['ambiguous_or_other_person_holds']+=1
            out['inspected']+=1
        except urllib.error.HTTPError as exc:
            record['status']='HTTP_'+str(exc.code)
            if exc.code in (429,503):out['status']='PROVIDER_BACKOFF_STOP';out['provider_backoff_stop']=True
        except Exception as exc:
            record['status']='SAFE_HOLD_'+type(exc).__name__
        record['fetch_attempts']=attempts
        out['records'].append(record)
        if out['provider_backoff_stop']:break
    return out
