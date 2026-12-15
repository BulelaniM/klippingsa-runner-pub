"""Separate opt-in configuration; no live rollout or provider calls on import."""
import copy
import json
import pathlib
from .core import canonical_url

FLAGS=('ENABLE_STORY_LED_RESEARCH','ENABLE_PROVENANCE_GRAPH','ENABLE_OPPORTUNITY_MAP','ENABLE_FULL_SOURCE_RESOLVER',
       'ENABLE_KLIPPINGSA_TREND_FIRST','ENABLE_KLIPPINGSA_STORY_TRACE')
DEFAULTS={**dict.fromkeys(FLAGS,False),
    'SERPAPI_MONTHLY_CAP':60,'SERPAPI_DAILY_CAP':3,'SERPAPI_PER_STORY_CAP':1,
    # A conservative configuration ceiling, NOT a claim about this account's plan.
    # The existing provider client additionally requires fresh account readback.
    'SERPAPI_PLAN_MONTHLY_LIMIT':100,
    'SOCIAL_METADATA_ENABLED':False,'AUTO_PUBLIC_FOR_STORY_RESEARCH':False,'SOCIAL_DAILY_CAP':6,'SOCIAL_MIN_INTERVAL_SECONDS':120,
    'SOCIAL_FAILURE_COOLDOWN_SECONDS':43200,
    'CACHE_TTL_SECONDS':21600,'FAILURE_TTL_SECONDS':60,
    'CIRCUIT_FAILURES':3,'CIRCUIT_COOLDOWN_SECONDS':1800,
    'PROVIDER_INTERVAL_SECONDS':{'official':2,'google_news':2,'gdelt':5,'youtube':3,'serpapi':2},
    'OFFICIAL_FEEDS':[],'SEARCH_TIMEOUT_SECONDS':30,'RESULT_LIMIT':10,
    'DAILY_SCREEN_LIMIT':3,'MIN_EDITORIAL_SCORE':40,'ARCHIVAL_DELTA_DAYS':30}

def load(root,overrides=None):
    cfg=copy.deepcopy(DEFAULTS)
    path=pathlib.Path(root)/'config/story_research.json'
    values=json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else {}
    if not isinstance(values,dict) or (overrides is not None and not isinstance(overrides,dict)):
        raise ValueError('STORY_CONFIG_OBJECT_REQUIRED')
    values.update(overrides or {})
    if set(values)-set(cfg):raise ValueError('UNKNOWN_STORY_CONFIG_KEY')
    cfg.update(values)
    for flag in (*FLAGS,'SOCIAL_METADATA_ENABLED','AUTO_PUBLIC_FOR_STORY_RESEARCH'):
        if type(cfg[flag]) is not bool:raise ValueError('STORY_FLAG_BOOLEAN_REQUIRED')
    for key in set(DEFAULTS)-set(FLAGS)-{'OFFICIAL_FEEDS','PROVIDER_INTERVAL_SECONDS','SOCIAL_METADATA_ENABLED','AUTO_PUBLIC_FOR_STORY_RESEARCH'}:
        if type(cfg[key]) is not int or cfg[key]<0:raise ValueError('STORY_NONNEGATIVE_INTEGER_REQUIRED')
    if (cfg['SERPAPI_MONTHLY_CAP']>cfg['SERPAPI_PLAN_MONTHLY_LIMIT']
        or cfg['SERPAPI_DAILY_CAP']>cfg['SERPAPI_MONTHLY_CAP'] or cfg['SERPAPI_PER_STORY_CAP']>1):
        raise ValueError('STORY_SERPAPI_CAP_INVALID')
    if not 1<=cfg['RESULT_LIMIT']<=10 or not 1<=cfg['SEARCH_TIMEOUT_SECONDS']<=60:
        raise ValueError('STORY_REQUEST_BOUND_INVALID')
    if not 0<=cfg['SOCIAL_DAILY_CAP']<=6 or not 120<=cfg['SOCIAL_MIN_INTERVAL_SECONDS']<=86400 or not 3600<=cfg['SOCIAL_FAILURE_COOLDOWN_SECONDS']<=604800:
        raise ValueError('SOCIAL_CONSERVATIVE_LIMIT_REQUIRED')
    if not 1<=cfg['DAILY_SCREEN_LIMIT']<=10 or not 0<=cfg['MIN_EDITORIAL_SCORE']<=100:raise ValueError('STORY_SCREEN_LIMIT_INVALID')
    if not 1<=cfg['CIRCUIT_FAILURES']<=10 or any(not 1<=cfg[k]<=604800 for k in
        ('CACHE_TTL_SECONDS','FAILURE_TTL_SECONDS','CIRCUIT_COOLDOWN_SECONDS')):
        raise ValueError('STORY_CACHE_OR_CIRCUIT_INVALID')
    intervals=cfg['PROVIDER_INTERVAL_SECONDS']
    if not isinstance(intervals,dict) or set(intervals)!=set(DEFAULTS['PROVIDER_INTERVAL_SECONDS']):
        raise ValueError('STORY_PROVIDER_INTERVALS_REQUIRED')
    for name,value in intervals.items():
        minimum=5 if name=='gdelt' else 2
        if type(value) is not int or not minimum<=value<=3600:raise ValueError('STORY_POLITE_INTERVAL_REQUIRED')
    if not isinstance(cfg['OFFICIAL_FEEDS'],list):raise ValueError('STORY_FEEDS_LIST_REQUIRED')
    cfg['OFFICIAL_FEEDS']=[canonical_url(url) for url in cfg['OFFICIAL_FEEDS']]
    return cfg
