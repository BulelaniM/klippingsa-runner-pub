"""Normal owner consent for public promotion; verify destination before saving."""
import argparse
import json
import pathlib
import sys
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))

def reconnect(root,channel):
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build
    from channel_auth import SCOPES,verify
    from channel_policy import YouTubeQuotaLedger
    root=pathlib.Path(root)
    config=json.loads((root/'config/autonomous_production.json').read_text())
    expected=config['channels'][channel]['youtube_channel_id']
    client=root/'client_secret.json'
    scopes=[*SCOPES,'https://www.googleapis.com/auth/youtube.force-ssl']
    flow=InstalledAppFlow.from_client_secrets_file(str(client),scopes)
    credentials=flow.run_local_server(host='localhost',port=0,open_browser=True,timeout_seconds=600,
        prompt='consent',include_granted_scopes='true',access_type='offline')
    if not credentials.has_scopes(scopes):raise ValueError('PUBLICATION_SCOPE_NOT_GRANTED')
    project=json.loads(client.read_text())['installed']['project_id']
    quota=YouTubeQuotaLedger(root/'work/research/youtube_quota.sqlite3',project)
    service=build('youtube','v3',credentials=credentials,cache_discovery=False)
    quota.reserve('channels.list',channel_id=expected)
    items=service.channels().list(part='id',mine=True,maxResults=50).execute().get('items',[])
    if [x['id'] for x in items]!=[expected]:raise ValueError('WRONG_CHANNEL_EXISTING_TOKEN_PRESERVED')
    token=root/'config/oauth'/channel/'token.local.json'
    temporary=token.with_suffix('.pending')
    temporary.write_text(credentials.to_json(),encoding='utf-8');temporary.replace(token)
    result=verify(root,channel,client,service=service)
    print(json.dumps({'status':result['status'],'channel':channel,'publication_scope':True}),flush=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--root',required=True)
    parser.add_argument('--channel',choices=['klippingsa','the_paper_trail','cold_joburg'],required=True)
    args=parser.parse_args();reconnect(args.root,args.channel)
