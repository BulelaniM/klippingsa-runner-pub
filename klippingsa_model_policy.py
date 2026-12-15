"""Channel-local model admission and quota fallback; no network calls at import time."""
import re


def flash_models(available):
    """Use provider-discovered model names; never invent a version or fall back below 3."""
    admitted=[]
    for name in available:
        name=str(name).removeprefix('models/')
        version=re.match(r'^gemini-(\d+)(?:\.(\d+))?-flash(?:$|-)',name)
        if version and int(version.group(1))>=3 and '-tts' not in name and '-image' not in name and name not in admitted:
            admitted.append(name)
    return admitted


def with_quota_fallback(available, request, *, network_enabled=False, free_tier_confirmed=False):
    """Wrap an existing request adapter; bounded attempts, only quota errors switch models."""
    models=flash_models(available)
    if not network_enabled or not free_tier_confirmed:
        return {'status':'OFFLINE','models':models,'attempts':[],
                'reason':'Network and verified free-tier admission are both required'}
    attempts=[]
    for model in models[:3]:
        try:
            result=request(model)
        except Exception as exc:
            # Never include provider exception text, which can contain credentials.
            code=getattr(exc,'status_code',getattr(exc,'code',None))
            quota=str(code) in {'429','RESOURCE_EXHAUSTED'}
            attempts.append({'model':model,'status':'QUOTA' if quota else 'ERROR',
                             'error_type':type(exc).__name__})
            if quota:
                continue
            return {'status':'HOLD','attempts':attempts,'reason':'Provider request failed'}
        attempts.append({'model':model,'status':'SUCCESS'})
        return {'status':'PASS','model':model,'result':result,'attempts':attempts}
    return {'status':'HOLD','attempts':attempts,'reason':'No eligible free Flash model succeeded'}
