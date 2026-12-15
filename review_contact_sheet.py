"""Read-only local owner convenience; not a mandatory private-upload gate."""
import html
import pathlib
import re
from newsroom.common import scoped,public_link

def render(root,jobs,output):
    path=scoped(root,output);path.parent.mkdir(parents=True,exist_ok=True)
    sections=[]
    for job in jobs:
        title=html.escape(str(job.get('title') or job.get('job_id','Job')))
        total=int(job.get('claims_total',0));linked=int(job.get('claims_linked',0))
        if not 0<=linked<=total:raise ValueError('CLAIM_DENOMINATOR_INVALID')
        warnings=html.escape('; '.join(job.get('warnings',[])))
        links=''
        for row in job.get('thumbnails',[]):
            picture=scoped(root,row['path'])
            relative=__import__('os').path.relpath(picture,path.parent).replace('\\','/')
            links+=f'<figure><img alt="Local thumbnail candidate" src="{html.escape(relative,quote=True)}" width="320"><figcaption>{html.escape(str(row.get("uncertainty_label","NEEDS_REVIEW")))}</figcaption></figure>'
        private=job.get('private_upload_url')
        if private and re.fullmatch(r'https://(?:youtu\.be/|www\.youtube\.com/watch\?v=)[\w-]{11}',private):links+=f'<a href="{html.escape(private,quote=True)}">Recorded private upload</a>'
        sections.append(f'<section><h2>{title}</h2><p>Claims linked: {linked}/{total} — linkage is not fact verification.</p><p>Readiness: {html.escape(str(job.get("channel_readiness","unverified")))}</p><p>Rights: {html.escape(str(job.get("rights_status","unknown")))}</p><p>{warnings}</p>{links}</section>')
    content='<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src \'self\' data:; style-src \'unsafe-inline\'"><title>Local newsroom review</title><style>body{max-width:1100px;margin:30px auto;font:18px/1.5 system-ui;background:#faf8ef;color:#182b26}section{border-bottom:1px solid #999}figure{display:inline-block;margin:8px}img{object-fit:contain;max-height:380px}</style><h1>Local owner review</h1><p>Convenience for manual publishing decisions. This page does not approve facts, rights or an upload.</p>'+''.join(sections)
    path.write_text(content,encoding='utf-8');return str(path)
