"""Import sanitized already-read entitlements into the shared registry, no HTTP."""
import datetime as dt
import json
import pathlib
import sys
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from quota_runtime import manager,settings
from shared_quota import identity


def refresh(root):
    root=pathlib.Path(root);ledger=manager(root);cfg=settings(root)
    for project,models in cfg.get('gemini_projects',{}).items():
        for model,policy in models.items():ledger.configure(identity('gemini',project,model),policy)
    file=root/'reports/autonomous_production_20261027/provider_snapshot.json'
    if file.exists():
        snapshot=json.loads(file.read_text());probe=snapshot.get('groq',{}).get('bounded_probe',{})
        if probe.get('http_status')==200:
            at=dt.datetime.fromisoformat(probe['at']).timestamp();h=probe['headers']
            ledger.configure(identity('groq','owner-groq-account-identity-unverified',probe['model']),{
                'evidence':'UNKNOWN','origin':'Header limits verified; organization identity and remaining dimensions unverified',
                'free_only':True,'valid_until':at+86400,'fetched_at':at,'limits':{
                'requests_day':{'kind':'rolling','seconds':86400,'cap':int(h['x-ratelimit-limit-requests']),
                                'baseline':int(h['x-ratelimit-limit-requests'])-int(h['x-ratelimit-remaining-requests']),'evidence':'RESPONSE_HEADER'},
                'tokens_minute':{'kind':'rolling','seconds':60,'cap':int(h['x-ratelimit-limit-tokens']),'evidence':'RESPONSE_HEADER'}}})
    return ledger.report()


if __name__=='__main__':
    root=pathlib.Path(__file__).resolve().parents[1]
    value=refresh(root);(root/'reports/autonomous_production_20261027/shared_quota_registry.json').write_text(json.dumps(value,indent=2))
    print(json.dumps({'registered_policies':len(value['policies']),'network_calls':0}))
