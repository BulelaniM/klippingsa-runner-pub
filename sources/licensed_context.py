"""Reuse the existing Commons metadata/downloader for labelled model context."""
import pathlib,re
from PIL import Image
from newsroom.common import file_sha,write_json

def acquire(root,d,events):
    from entity_assets import _commons_candidates,_metadata_value,_download_to
    from .visual_acquisition import source_asset
    title=d.get('story_identity_title',d['title'])
    # Exact model explicitly present in this story, never infer a suspect face.
    match=re.search(r'Ferrari\s+SF90(?:\s+Stradale)?',title+' '+' '.join(s.get('article_excerpt','') for s in d['sources']),re.I)
    if not match:return []
    model='Ferrari SF90 Stradale';directory=pathlib.Path(root)/'work/visual_acquisition'/d['topic_id'];directory.mkdir(parents=True,exist_ok=True)
    rows=[]
    for page in _commons_candidates(model,timeout=10):
        if 'spider' in page.get('title','').lower():continue
        info=(page.get('imageinfo') or [{}])[0];ext=info.get('extmetadata',{})
        licence=_metadata_value(ext,'LicenseShortName');artist=_metadata_value(ext,'Artist') or _metadata_value(ext,'Credit')
        if not artist or not re.fullmatch(r'CC BY(?:-SA)? [234]\.0|CC0|Public domain',licence):continue
        source=info.get('descriptionurl');url=info.get('thumburl') or info.get('url')
        if not source or not url:continue
        from newsroom.common import digest
        path=directory/('commons_'+digest([source,url])[:20]+'.jpg')
        if not path.exists():_download_to(path,url,timeout=15)
        with Image.open(path) as image:
            if min(image.size)<400:continue
            width,height=image.size
        evidence=directory/(path.stem+'.license.json');write_json(evidence,{'source':source,'metadata':ext,'file_sha256':file_sha(path),'download_url':url})
        a=source_asset(pathlib.Path(root),d,{'url':source,'outlet':artist},path,'image',width=width,height=height,
            visual_basis='licensed_model_context_not_specific_seized_vehicle',caption='ILLUSTRATIVE MODEL · '+model,
            require_documented_use_basis=True,license_name=licence,license_record=str(evidence.relative_to(root)),license_record_sha256=file_sha(evidence))
        a['rights_evidence']={'basis':'license','verified':True,'url':_metadata_value(ext,'LicenseUrl') or source,
            'commercial_use':True,'derivatives':True,'contexts':[d['topic_id']],
            'conditions':[artist,licence,source,'Illustrative model, not the specific preserved vehicle.','Ken Burns framing; source photograph licence retained.']}
        a['claim_ids']=[c['claim_id'] for c in d['claims']];rows.append(a)
        events.append({'stage':'licensed_context','status':'ACQUIRED','source':source,'license':licence,'sha256':a['sha256']})
        if len(rows)==3:break
    return rows
