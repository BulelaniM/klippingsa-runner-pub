"""Explicit per-channel OAuth reconnect and read-only identity verification.

Never modifies legacy token.json. Normal Google consent belongs to the owner.
"""
import argparse
import hashlib
import json
import pathlib
import sys

SCOPES=['https://www.googleapis.com/auth/youtube.upload','https://www.googleapis.com/auth/youtube.readonly']
EXPECTED={'klippingsa':None,'the_paper_trail':'UCWQzOn4vgTXRj0cbKOQDhSw','cold_joburg':'UCKddrIk8tdszpd8yYCahTVw'}


def scopes_present(path):
    try: return set(SCOPES)<=set(json.loads(pathlib.Path(path).read_text()).get('scopes',[]))
    except (OSError,ValueError): return False


def identity_snapshot(root,path):
    """Preserve verification evidence without copying any OAuth credential."""
    from newsroom.common import guard_write
    root=pathlib.Path(root);path=pathlib.Path(path)
    if path.name!='identity.json':raise ValueError('IDENTITY_EVIDENCE_ONLY')
    raw=path.read_bytes();sha=hashlib.sha256(raw).hexdigest()
    target=guard_write(root/'work/channel_identities'/(sha+'.json'));target.parent.mkdir(parents=True,exist_ok=True)
    if target.exists() and target.read_bytes()!=raw:raise ValueError('IDENTITY_ARCHIVE_CHANGED')
    if not target.exists():target.write_bytes(raw)
    return target


def verify(root, channel, client, *, service=None, bind_discovered=False):
    root=pathlib.Path(root); token=root/'config/oauth'/channel/'token.local.json'
    if not scopes_present(token): return {'status':'NEEDS_HUMAN_AUTH','reason':'UPLOAD_AND_READONLY_SCOPES_REQUIRED'}
    body=json.loads(pathlib.Path(client).read_text());project=body['installed']['project_id']
    if service is None:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        from googleapiclient.discovery import build
        creds=Credentials.from_authorized_user_file(str(token))
        if creds.expired:
            import functools
            creds.refresh(functools.partial(Request(),timeout=15)); token.write_text(creds.to_json())
        import httplib2
        from google_auth_httplib2 import AuthorizedHttp
        service=build('youtube','v3',http=AuthorizedHttp(creds,http=httplib2.Http(timeout=15)),cache_discovery=False)
    from channel_policy import YouTubeQuotaLedger
    quota=YouTubeQuotaLedger(root/'work/research/youtube_quota.sqlite3',project)
    quota.reserve('channels.list')
    result=service.channels().list(part='id,snippet',mine=True,maxResults=50).execute()
    ids=[r['id'] for r in result.get('items',[])]
    if len(ids)!=1: return {'status':'HOLD','reason':'EXACT_SINGLE_IDENTITY_REQUIRED'}
    expected=EXPECTED[channel]
    if expected and ids!=[expected]: return {'status':'HOLD','reason':'CHANNEL_IDENTITY_MISMATCH','observed_channel_id':ids[0]}
    # A discovered KlippingSA ID still needs a brand binding, not just any login.
    binding=root/'config/oauth'/channel/'approved_destination.json'
    if not expected:
        approved=json.loads(binding.read_text()) if binding.exists() else {}
        if bind_discovered:
            title=result['items'][0].get('snippet',{}).get('title','').strip()
            if title!='KlippingSA':return {'status':'HOLD','reason':'DISCOVERED_BRAND_TITLE_MISMATCH','observed_channel_id':ids[0]}
            approved={'channel_id':ids[0],'owner_approved':True,
                      'basis':'Owner requested KlippingSA reconnect and confirmed successful consent; live channels.list returned KlippingSA.'}
            binding.write_text(json.dumps(approved,indent=2))
        if approved.get('channel_id')!=ids[0] or approved.get('owner_approved') is not True:
            return {'status':'HOLD','reason':'DISCOVERED_ID_NEEDS_BRAND_BINDING','observed_channel_id':ids[0],
                    'observed_title':result['items'][0].get('snippet',{}).get('title')}
    import datetime as dt
    proof={'status':'VERIFIED_LIVE','verified_at':dt.datetime.now(dt.timezone.utc).isoformat(),'channel':channel,'observed_channel_id':ids[0],
           'intended_channel_id':expected or ids[0],'project_id':project,
           'token_sha256':hashlib.sha256(token.read_bytes()).hexdigest()}
    identity=token.parent/'identity.json'
    if identity.exists():identity_snapshot(root,identity)
    identity.write_text(json.dumps(proof,indent=2));identity_snapshot(root,identity)
    return proof


def reconnect(root,channel,client,timeout=600):
    from google_auth_oauthlib.flow import InstalledAppFlow
    root=pathlib.Path(root);token=root/'config/oauth'/channel/'token.local.json'
    token.parent.mkdir(parents=True,exist_ok=True)
    flow=InstalledAppFlow.from_client_secrets_file(str(client),SCOPES)
    creds=flow.run_local_server(host='localhost',port=0,open_browser=True,timeout_seconds=timeout,
        prompt='consent',include_granted_scopes='true',access_type='offline',
        authorization_prompt_message='Authorize this channel in the opened Google consent page: {url}')
    # Write only when Google actually grants both scopes.
    if not creds.has_scopes(SCOPES): raise RuntimeError('REQUIRED_SCOPES_NOT_GRANTED')
    token.write_text(creds.to_json(),encoding='utf-8')
    return verify(root,channel,client)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('command',choices=['status','reconnect','verify'])
    p.add_argument('--root',default=str(pathlib.Path(__file__).parent));p.add_argument('--channel',choices=EXPECTED,required=True)
    p.add_argument('--client',required=True);p.add_argument('--timeout',type=int,default=600);a=p.parse_args()
    try:
        if a.command=='reconnect': result=reconnect(a.root,a.channel,a.client,a.timeout)
        elif a.command=='verify': result=verify(a.root,a.channel,a.client)
        else: result={'status':'SCOPES_PRESENT' if scopes_present(pathlib.Path(a.root)/'config/oauth'/a.channel/'token.local.json') else 'NEEDS_HUMAN_AUTH'}
        print(json.dumps(result))
    except Exception as e:
        print(json.dumps({'status':'NEEDS_HUMAN_AUTH','error_type':type(e).__name__}));sys.exit(2)
