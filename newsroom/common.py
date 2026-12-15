"""Small deterministic contracts shared by optional production components."""
import datetime as dt
import hashlib
import json
import math
import pathlib
import re
from urllib.parse import urlsplit,parse_qsl

def utc(): return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')
def digest(value): return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=True,separators=(',',':')).encode()).hexdigest()
def file_sha(path):
    with pathlib.Path(path).open('rb') as source:return hashlib.file_digest(source,'sha256').hexdigest()
def safe_id(value):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,120}',str(value)): raise ValueError('INVALID_ID')
    return str(value)
def public_link(value):
    try:
        from sources.dossier import _public_url
        return _public_url(value)
    except (ValueError,TypeError):return False
def finite(value,low=0,high=1e10):
    if isinstance(value,bool) or not isinstance(value,(float,int)) or not math.isfinite(value) or not low<=value<=high:raise ValueError('INVALID_NUMBER')
    return float(value)
def scoped(root,path):
    root=pathlib.Path(root).resolve(); path=pathlib.Path(path)
    path=(root/path).resolve() if not path.is_absolute() else path.resolve()
    path.relative_to(root)
    production=pathlib.Path(r'C:\Users\Bulel\sa_viral_bot').resolve()
    if path==production or production in path.parents:
        from production_release import authorize
        authorize(path,write=False)
    else:guard_write(path)
    return path
def guard_write(path):
    path=pathlib.Path(path).resolve()
    production=pathlib.Path(r'C:\Users\Bulel\sa_viral_bot').resolve()
    if path==production or production in path.parents:
        from production_release import authorize
        return authorize(path,write=True)
    return path
def write_json(path,value):
    path=guard_write(path);path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name(path.name+'.tmp');tmp.write_text(json.dumps(value,indent=2,ensure_ascii=True),encoding='utf-8')
    # Windows readers briefly hold handles without delete sharing. Retry the
    # atomic rename; never expose a partially written controller/watchdog file.
    import time
    for attempt in range(20):
        try:tmp.replace(path);break
        except PermissionError:
            if attempt==19:raise
            time.sleep(.025)
def immutable(directory,name,value):
    directory=guard_write(directory);directory.mkdir(parents=True,exist_ok=True)
    path=directory/(safe_id(name)+'.'+digest(value)+'.json')
    if path.exists() and json.loads(path.read_text())!=value:raise ValueError('IMMUTABLE_CONTENT_MISMATCH')
    if not path.exists():write_json(path,value)
    return {'path':str(path.resolve()),'sha256':file_sha(path),'content_sha256':digest(value)}
