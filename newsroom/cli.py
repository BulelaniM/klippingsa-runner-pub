"""Explicit local planning entry point. It cannot run the bot or upload."""
import argparse
import json
import pathlib
from newsroom.common import scoped
from plan_v3_features import FLAGS,DEFAULT_FLAGS

def run_cli(root,args):
    parser=argparse.ArgumentParser(prog='bot.py newsroom')
    sub=parser.add_subparsers(dest='command',required=True)
    p=sub.add_parser('prepare');p.add_argument('dossier');p.add_argument('--channel',required=True);p.add_argument('--format',default='existing');p.add_argument('--tier',type=int,default=3)
    p.add_argument('--enable',action='append',choices=FLAGS,default=[]);p.add_argument('--documents');p.add_argument('--incident-metadata')
    p=sub.add_parser('status');p.add_argument('--job-id')
    p=sub.add_parser('maintenance');p.add_argument('job');p.add_argument('--quarantine',action='store_true');p.add_argument('--enable',action='append',choices=FLAGS,default=[])
    p=sub.add_parser('restore');p.add_argument('manifest')
    p=sub.add_parser('analytics-import');p.add_argument('input');p.add_argument('--channel',required=True);p.add_argument('--enable',action='append',choices=FLAGS,default=[])
    p=sub.add_parser('vault-add');p.add_argument('manifest');p.add_argument('--enable',action='append',choices=FLAGS,default=[])
    p=sub.add_parser('correction');p.add_argument('previous');p.add_argument('current');p.add_argument('--videos')
    p=sub.add_parser('incident-scan');p.add_argument('query');p.add_argument('--enable',action='append',choices=FLAGS,default=[])
    p=sub.add_parser('social-import');p.add_argument('url');p.add_argument('--metadata');p.add_argument('--channel',default='klippingsa');p.add_argument('--kind',choices=['long','short'],default='long');p.add_argument('--enable',action='append',choices=FLAGS,default=[])
    ns=parser.parse_args(args)
    try:
        if ns.command=='social-import':
            if 'ENABLE_X_SOCIAL_EVIDENCE' not in ns.enable:result={'status':'disabled'}
            else:
                from social_evidence import evidence,SocialStore
                post=SocialStore(root).save(evidence(ns.url,json.loads(scoped(root,ns.metadata).read_text()) if ns.metadata else None))
                result={'status':'LINK_ONLY' if post['text'] is None else 'CAPTURED_LOCAL','post':post,'provider_calls':0}
                if 'ENABLE_SOCIAL_POST_VISUALS' in ns.enable:
                    from social_post_cards import render
                    result['card']=render(post,pathlib.Path(root)/'work/social_evidence/cards'/(post['sha256']+'_'+ns.kind+'.png'),
                        enabled=True,channel=ns.channel,kind=ns.kind,redaction_enabled='ENABLE_SOCIAL_PRIVACY_REDACTION' in ns.enable)
        elif ns.command=='prepare':
            from sources.dossier import validate_dossier
            from plan_v3_extensions import prepare
            flags={**DEFAULT_FLAGS,**{name:True for name in ns.enable}}
            dossier=validate_dossier(json.loads(scoped(root,ns.dossier).read_text(encoding='utf-8-sig')))
            documents=json.loads(scoped(root,ns.documents).read_text()) if ns.documents else []
            meta=json.loads(scoped(root,ns.incident_metadata).read_text()) if ns.incident_metadata else None
            result=prepare(root,dossier,ns.channel,ns.format,ns.tier,flags,documents=documents,incident_metadata=meta)
        elif ns.command=='incident-scan':
            from incident_locator import discover
            if 'ENABLE_INCIDENT_LOCATOR' not in ns.enable:result={'status':'disabled','items':[]}
            else:
                from sources.core import ResearchStore,ResearchEngine,scan
                store=ResearchStore(root);discovery=discover(ResearchEngine(store),ns.query,enabled=True)
                result={'topics':scan(store,discovery['items']),'providers':discovery['providers'],'lead_only':True,'channel_strategy_changed':False}
        elif ns.command=='correction':
            from evidence_ledger import correction_impact
            result=correction_impact(json.loads(scoped(root,ns.previous).read_text()),json.loads(scoped(root,ns.current).read_text()),
                                     json.loads(scoped(root,ns.videos).read_text()) if ns.videos else [])
        elif ns.command=='maintenance':
            from storage_janitor import candidates,quarantine
            job=json.loads(scoped(root,ns.job).read_text())
            rows=candidates(root,job) if 'ENABLE_STORAGE_JANITOR' in ns.enable else []
            if ns.quarantine and 'ENABLE_STORAGE_QUARANTINE' not in ns.enable:raise ValueError('QUARANTINE_OPT_IN_REQUIRED')
            result=quarantine(root,rows,enabled=ns.quarantine and 'ENABLE_STORAGE_JANITOR' in ns.enable,job=job)
        elif ns.command=='restore':
            from storage_janitor import restore
            result={'restored':restore(root,ns.manifest)}
        elif ns.command=='analytics-import':
            from analytics_learner import ingest
            result=ingest(root,ns.channel,json.loads(scoped(root,ns.input).read_text()),enabled='ENABLE_ANALYTICS_FEEDBACK' in ns.enable)
        elif ns.command=='vault-add':
            if 'ENABLE_SA_ASSET_VAULT' not in ns.enable:result={'status':'disabled'}
            else:
                from sa_asset_vault import AssetVault
                asset=json.loads(scoped(root,ns.manifest).read_text());AssetVault(root).register(asset,asset.get('aliases',[]));result={'registered':asset['asset_id']}
        else:result={'feature_defaults':DEFAULT_FLAGS,'production_mutation_authorized':False,'live_calls_authorized':False}
        print(json.dumps(result,indent=2,ensure_ascii=True));return 0
    except (ValueError,OSError,KeyError,TypeError) as exc:
        print(json.dumps({'status':'HOLD','reason':type(exc).__name__}));return 2
