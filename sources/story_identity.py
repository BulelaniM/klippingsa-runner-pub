"""Event matching. Publishers and recurring institutions are never event IDs."""
import re
from urllib.parse import urlsplit

CASE_OBJECTS=set('ferrari sf90 stradale land pension property hospital tender rescue disappearance collision kidnapping podcast episode'.split())
COMMON=set('the a an of and for to in on at by from with that this it its as is was were be been will has have had said says over into after before new latest news update statement allegations alleged allegation special investigating investigation investigations unit siu saps high court tribunal president presidential government south africa african corruption fraud million billion order preservation interim granted secures secured welcomes reported reports release media press proclamation authorises read more appeared first post www org za com police department public official'.split())

def tokens(row):
    # Headings carry the event identity; snippets often contain publisher footers.
    text=re.sub(r'https?://\S+|www\.\S+',' ',str(row.get('title','')))
    return {x for x in re.findall(r'\b\w+\b',text.casefold()) if len(x)>2 and x not in COMMON}

def same_event(a,b):
    ua=a.get('canonical_url') or a.get('url');ub=b.get('canonical_url') or b.get('url')
    if ua and ua==ub and urlsplit(ua).path.strip('/'):return True
    # Explicit case identifiers are stronger than broad institution entities.
    for key in ('case_id','event_id'):
        if a.get(key) and b.get(key):return a[key]==b[key]
    x,y=tokens(a),tokens(b);shared=x&y
    if len(shared)<2:return False
    if len(shared)==2 and not shared&CASE_OBJECTS:return False
    amounts=lambda r:set(re.findall(r'\br\s*(\d[\d,.]*)',r.get('title',''),re.I))
    ra,rb=amounts(a),amounts(b)
    if ra and rb and not ra&rb:return False
    # Two highly specific anchors (e.g. Maumela + Ferrari) or three shared
    # event words with substantial overlap. Domain equality never participates.
    specific={t for t in shared if len(t)>=5 or (any(c.isdigit() for c in t) and len(t)>=3)}
    return len(specific)>=2 and len(shared)/max(1,min(len(x),len(y)))>=.35

def sentences(text):
    protected=re.sub(r'\b(Mr|Mrs|Ms|Dr|Adv|Brig|Pres|St|No)\.',lambda m:m[0][:-1]+'\u2024',text,flags=re.I)
    protected=re.sub(r'\b([A-Z])\.(?=\s+[A-Z])',lambda m:m[1]+'\u2024',protected)
    return [s.replace('\u2024','.') for s in re.split(r'(?<=[.!?])\s+',protected) if s.strip()]

def spoken_ok(text):
    return not re.search(r'https?://|\bwww\b|\.(?:org|com|co)\.(?:za|uk)\b|\b\d{4}-\d{2}-\d{2}(?:T\S+)?|PARAPHRASE:|No response was found in the sources checked|SOURCE EXTRACT',text,re.I)
