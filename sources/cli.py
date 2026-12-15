"""Explicit research commands; legacy parser and default run are preserved."""
import argparse
import json
from .core import ResearchStore, ResearchEngine, scan, add_url

def run_cli(root,args):
    parser=argparse.ArgumentParser(prog='python bot.py')
    sub=parser.add_subparsers(dest='command',required=True)
    p=sub.add_parser('search'); p.add_argument('query'); p.add_argument('--hours',type=int,default=48); p.add_argument('--limit',type=int,default=20); p.add_argument('--json',action='store_true'); p.add_argument('--deadline',type=float,default=15)
    p=sub.add_parser('scan'); p.add_argument('--query'); p.add_argument('--hours',type=int,default=48); p.add_argument('--json',action='store_true')
    p=sub.add_parser('dossier'); p.add_argument('topic_id',nargs='?'); p.add_argument('--top',type=int); p.add_argument('--fetch-articles',action='store_true'); p.add_argument('--assets',action='store_true'); p.add_argument('--fetch-assets',action='store_true')
    p=sub.add_parser('add-url'); p.add_argument('url')
    p=sub.add_parser('research-doctor'); p.add_argument('--reachability',action='store_true')
    ns=parser.parse_args(args)
    try:
        store=ResearchStore(root)
        if ns.command=='search':
            result=ResearchEngine(store).search_all(ns.query,ns.hours,ns.limit,ns.deadline)
        elif ns.command=='scan':
            discovery=ResearchEngine(store).search_all(ns.query or store.config['query'],ns.hours,store.config['max_items'])
            result={'topics':scan(store,discovery['items']),'providers':discovery['providers'],'uploads_attempted':0}
        elif ns.command=='dossier':
            from .dossier import build_dossier
            if bool(ns.topic_id)==bool(ns.top):
                raise ValueError('choose topic_id OR --top N')
            if ns.top is not None and not 1<=ns.top<=10:
                raise ValueError('--top must be 1..10')
            ids=[ns.topic_id] if ns.topic_id else [r['topic_id'] for r in store.top_topics(ns.top)]
            result=[build_dossier(store,topic_id,fetch_articles=ns.fetch_articles) for topic_id in ids]
            if ns.assets or ns.fetch_assets:
                from .assets import build_asset_handoff
                result=[{'dossier':d,'assets':build_asset_handoff(store,d,allow_download=ns.fetch_assets)} for d in result]
        elif ns.command=='add-url':
            result=add_url(store,ns.url)
        else:
            result={'free_only':True,'use_multi_source':store.config['use_multi_source'],
                    'providers':{name:{'configured':on,'status':'not_checked' if on else 'disabled'} for name,on in store.config['sources'].items()},'paid_request_budget':0}
            if ns.reachability:
                result=ResearchEngine(store).search_all(store.config['query'],limit=1,deadline_s=15)
        print(json.dumps(result,indent=2,ensure_ascii=True))
        return 0
    except (ValueError,KeyError,PermissionError) as exc:
        # Error types identify failures without printing secrets from URLs/config.
        print(json.dumps({'error':type(exc).__name__,'reason':'invalid_config_or_input_or_policy'}))
        return 2
