"""Reuse a successful reproduction only while every bound input byte matches."""
import json
import pathlib
import time
from newsroom.common import scoped,file_sha,digest

_VERIFIED={}


def verify(root,asset,context):
    from original_graphics import verify as reproduce
    root=pathlib.Path(root).resolve()
    receipt=scoped(root,asset['rights_evidence']['creation_path'])
    record=json.loads(receipt.read_text())
    paths={asset.get('path') or asset['local_path'],str(receipt),record['ledger_path'],
        record['owner_authorization_path'],*record['generator_sha256']}
    key=digest([str(root),asset,context,{name:file_sha(scoped(root,name)) for name in sorted(paths)}])
    now=time.monotonic();old=_VERIFIED.get(key)
    if old and old[0]>now:return dict(old[1])
    result=reproduce(root,asset,context)
    if len(_VERIFIED)>256:_VERIFIED.clear()
    _VERIFIED[key]=(now+300,dict(result))
    return result
