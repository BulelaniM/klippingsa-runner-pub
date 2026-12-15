"""Opt-in production runtime access bound to a validated release manifest.

Installation alone grants no runtime access. The launcher must pin an approved
manifest whose required live gates passed and whose source hashes still match.
"""
import hashlib
import json
import os
import pathlib

PRODUCTION=pathlib.Path(r'C:\Users\Bulel\sa_viral_bot').resolve()
REQUIRED=('source_integrity','oauth_identity','approved_source','channel_voices','full_media_qa')


def authorize(path,*,write=False):
    path=pathlib.Path(path).resolve();path.relative_to(PRODUCTION)
    try:
        manifest=PRODUCTION/'config/production_release.json'
        raw=manifest.read_bytes()
        expected=os.environ.get('SA_BOT_PRODUCTION_RELEASE_SHA256','')
        if len(expected)!=64 or hashlib.sha256(raw).hexdigest()!=expected:raise ValueError('manifest pin')
        value=json.loads(raw)
        if value.get('owner_authorized') is not True or value.get('status')!='VALIDATED_READY':raise ValueError('activation')
        if pathlib.Path(value['root']).resolve()!=PRODUCTION:raise ValueError('root')
        gates=value['gates']
        required=(*REQUIRED,*(['billing_if_cloud'] if value.get('cloud_enabled') is True else []))
        for key in required:
            gate=gates[key]
            if gate.get('status') not in {'PASS','VERIFIED_LIVE'}:raise ValueError('gate')
            evidence=(PRODUCTION/gate['path']).resolve();evidence.relative_to(PRODUCTION)
            if hashlib.sha256(evidence.read_bytes()).hexdigest()!=gate['sha256']:raise ValueError('proof hash')
            if json.loads(evidence.read_text()).get('status') not in {'PASS','VERIFIED_LIVE'}:raise ValueError('proof verdict')
        if value.get('cloud_enabled') is True and gates.get('billing_if_cloud',{}).get('status')!='VERIFIED_LIVE':raise ValueError('billing')
        sources=value['source_sha256']
        if not all(name in sources for name in ('bot.py','newsroom/common.py','production_release.py')):raise ValueError('source manifest')
        for name,sha in sources.items():
            source=(PRODUCTION/name).resolve();source.relative_to(PRODUCTION)
            if hashlib.sha256(source.read_bytes()).hexdigest()!=sha:raise ValueError('source changed')
        if write:
            relative=path.relative_to(PRODUCTION)
            if not relative.parts or relative.parts[0] not in {'work','out','logs','dossiers','reports'}:raise ValueError('runtime write scope')
        return path
    except (OSError,KeyError,TypeError,ValueError):raise ValueError('PRODUCTION_RELEASE_NOT_VALIDATED') from None
