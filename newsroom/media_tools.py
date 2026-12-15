"""Optional local frame treatments after explicit rights/provenance checks."""
import pathlib
from PIL import Image
from newsroom.common import scoped,file_sha,write_json
from rights_guardian import require_permitted

def prepare_frames(root,assets,ledger,channel,flags,directory):
    results=[]
    for asset in assets[:8]:
        try:
            permission=require_permitted(asset,ledger['dossier_id'])
            path=scoped(root,asset['derivative_path'])
            if file_sha(path)!=asset['derivative_sha256']:raise ValueError('DERIVATIVE_HASH_MISMATCH')
            with Image.open(path) as source:image=source.convert('RGB')
            report={'source_sha256':asset['sha256'],'rights':permission,'source_page':asset['source_page']}
            if flags['ENABLE_SAFETY_BLUR']:
                from safety_blur import apply
                image,report['privacy']=apply(image,asset.get('safety_regions',[]),enabled=True,detection_complete=asset.get('safety_detection_complete') is True)
            if flags['ENABLE_TACTICAL_HUD'] and channel=='cold_joburg' and asset.get('observation'):
                from tactical_hud import apply
                observation=dict(asset['observation']);cid=observation.get('claim_id')
                if cid not in ledger['claims']:raise ValueError('OBSERVATION_CLAIM_UNKNOWN')
                observation['source_claim_text']=ledger['claims'][cid]['text']
                image,report['hud']=apply(image,observation,channel=channel,source_caption=asset['source_page'],enabled=True)
            output=pathlib.Path(directory)/('treated_'+file_sha(path)[:20]+'.png');image.save(output)
            report.update(path=str(output),derivative_sha256=file_sha(output));write_json(output.with_suffix('.json'),report);results.append(report)
        except (ValueError,OSError,KeyError):results.append({'asset_id':asset.get('asset_id'),'status':'NEEDS_REVIEW_NO_UNCLEARED_FRAME_USED'})
    return results
