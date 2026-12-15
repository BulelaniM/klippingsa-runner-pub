"""Turn permitted official-source leads into reviewed, cached original stories."""
import pathlib
import time
import urllib.parse
from newsroom.common import digest
from shared_quota import Ledger,Deferred


def enrich(root,items,channels):
    from sources.document_story import PRIMARY,fetch_document,draft
    from sources.document_plan import assets
    root=pathlib.Path(root);ledger=Ledger(root/'work/research/shared_quota.sqlite3')
    results=[];produced=[]
    for channel in ('the_paper_trail','cold_joburg'):
        if not channels.get(channel,{}).get('enabled'):continue
        allowed={'sars.gov.za','treasury.gov.za','statssa.gov.za'} if channel=='the_paper_trail' else {'saps.gov.za','npa.gov.za'}
        leads=[]
        for item in items:
            url=item.get('canonical_url') or item.get('url','');host=(urllib.parse.urlsplit(url).hostname or '').removeprefix('www.')
            if host in allowed:leads.append((url,host))
        for url,publisher in leads[:2]:
            key='document_intake:'+digest([channel,url]);old=ledger.cached(key)
            if old:
                if old.get('topic_id'):produced.append(old['topic_id'])
                continue
            try:
                document=fetch_document(root,url,publisher)
                # A brief is labelled as such and cannot fill the long-form quota.
                dossier=draft(root,channel,[document],form='brief')
                dossier=assets(root,dossier)
                ledger.cache(key,{'status':'SCRIPTED','topic_id':dossier['topic_id']},7*86400)
                produced.append(dossier['topic_id']);results.append({'channel':channel,'status':'SCRIPTED'})
                break
            except Deferred as exc:
                retry=max(time.time()+60,exc.retry_at or time.time()+300)
                ledger.cache(key,{'status':'DEFERRED_QUOTA','retry_at':retry},retry-time.time())
                results.append({'channel':channel,'status':'DEFERRED_QUOTA','retry_at':retry})
                break
            except Exception as exc:
                ledger.cache(key,{'status':'HELD','error_type':type(exc).__name__},6*3600)
                results.append({'channel':channel,'status':'HELD','error_type':type(exc).__name__})
    return {'dossiers':list(dict.fromkeys(produced)),'events':results}
