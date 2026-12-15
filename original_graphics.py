"""Reproducible first-party graphics, with no imported image or footage inputs."""
import json
import pathlib
import tempfile
from PIL import Image
from newsroom.common import scoped,file_sha,digest,write_json


def draw(ledger,effect,path,channel,kind,seed):
    from tactile_compositor import render,PALETTES
    metadata=render(effect,ledger,path,channel=channel,kind=kind,seed=seed)
    with Image.open(path) as raw:
        background=Image.new('RGBA',raw.size,PALETTES[channel]['ink']);background.alpha_composite(raw.convert('RGBA'))
    background.convert('RGB').save(path)
    metadata['image_sha256']=file_sha(path);metadata['text_and_geometry_only']=True
    write_json(pathlib.Path(path).with_suffix('.json'),metadata)
    return metadata


def create(root,ledger_path,effect,channel,*,kind='long',seed=7):
    root=pathlib.Path(root).resolve();ledger_path=scoped(root,ledger_path)
    authorization=root/'config/producer_owner_authorization.json'
    owner=json.loads(authorization.read_text())
    if owner.get('owner_authorized') is not True or 'original_fact_graphics' not in owner.get('operations',[]):raise ValueError('OWNER_GRAPHICS_AUTHORIZATION_REQUIRED')
    ledger=json.loads(ledger_path.read_text());context=ledger['dossier_id']
    if effect.get('type')=='explanatory':
        from sources.document_visuals import verify_effect
        verify_effect(root,ledger,effect)
        identity=digest([file_sha(ledger_path),effect,channel,kind,seed,
                         {name:file_sha(root/name) for name in ('original_graphics.py','tactile_compositor.py')}])[:24]
    else:
        identity=digest([file_sha(ledger_path),effect,channel,kind,seed])[:24]
    image=scoped(root,'work/original_graphics/'+identity+'.png');image.parent.mkdir(parents=True,exist_ok=True)
    metadata=draw(ledger,effect,image,channel,kind,seed)
    proof={'asset_type':'procedural_graphic','context':context,'asset_sha256':file_sha(image),
        'ledger_path':str(ledger_path.relative_to(root)),'ledger_sha256':file_sha(ledger_path),'effect':effect,'channel':channel,
        'kind':kind,'seed':seed,'foreign_media_inputs':[],'text_and_geometry_only':True,
        'owner_authorization_path':str(authorization.relative_to(root)),'owner_authorization_sha256':file_sha(authorization),
        'generator_sha256':{name:file_sha(root/name) for name in ('original_graphics.py','tactile_compositor.py')}}
    receipt=image.with_suffix('.creation.json');write_json(receipt,proof)
    return {'id':identity,'asset_id':identity,'path':str(image.relative_to(root)),'local_path':str(image.relative_to(root)),
        'sha256':file_sha(image),'asset_type':'procedural_graphic','kind':'image','attribution':'Original graphic produced by the channel from attributed source statements',
        'rights_evidence':{'basis':'owner_generated_graphic','verified':True,'contexts':[context],
            'creation_path':str(receipt.relative_to(root)),'creation_sha256':file_sha(receipt)},'graphic_metadata':metadata}


def verify(root,asset,context):
    root=pathlib.Path(root).resolve();e=asset['rights_evidence']
    if asset.get('asset_type')!='procedural_graphic' or e.get('basis')!='owner_generated_graphic' or context not in e.get('contexts',[]):raise ValueError('ORIGINAL_GRAPHIC_CONTEXT_REQUIRED')
    image=scoped(root,asset.get('path') or asset['local_path']);receipt=scoped(root,e['creation_path'])
    if file_sha(image)!=asset['sha256'] or file_sha(receipt)!=e['creation_sha256']:raise ValueError('ORIGINAL_GRAPHIC_CHANGED')
    value=json.loads(receipt.read_text())
    if (value.get('context')!=context or value.get('asset_sha256')!=asset['sha256'] or value.get('foreign_media_inputs')!=[]
            or value.get('text_and_geometry_only') is not True):raise ValueError('ORIGINAL_GRAPHIC_PROVENANCE_REQUIRED')
    for name,expected in value['generator_sha256'].items():
        if name not in {'original_graphics.py','tactile_compositor.py'} or file_sha(scoped(root,name))!=expected:raise ValueError('GRAPHIC_GENERATOR_CHANGED')
    if set(value['generator_sha256'])!={'original_graphics.py','tactile_compositor.py'}:raise ValueError('PINNED_GRAPHIC_GENERATOR_REQUIRED')
    owner=scoped(root,value['owner_authorization_path']);ledger=scoped(root,value['ledger_path'])
    if file_sha(owner)!=value['owner_authorization_sha256'] or file_sha(ledger)!=value['ledger_sha256']:raise ValueError('ORIGINAL_GRAPHIC_INPUT_CHANGED')
    if value['effect'].get('type')=='explanatory':
        from sources.document_visuals import verify_effect
        verify_effect(root,json.loads(ledger.read_text()),value['effect'])
    approval=json.loads(owner.read_text())
    if approval.get('owner_authorized') is not True or 'original_fact_graphics' not in approval.get('operations',[]):raise ValueError('OWNER_GRAPHICS_AUTHORIZATION_REQUIRED')
    parent=scoped(root,'work/original_graphics_checks');parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent) as temporary:
        directory=pathlib.Path(temporary).resolve();directory.relative_to(parent)
        regenerated=directory/'verify.png';draw(json.loads(ledger.read_text()),value['effect'],regenerated,value['channel'],value['kind'],value['seed'])
        if file_sha(regenerated)!=asset['sha256']:raise ValueError('ASSET_NOT_REPRODUCIBLE_FROM_ORIGINAL_GRAPHICS')
    return {'allowed_use':'LICENSED_WITH_CONDITIONS','reason':'REPRODUCED_OWNER_ORIGINAL_GRAPHIC',
            'permission_record':str(receipt.relative_to(root)),'permission_sha256':e['creation_sha256'],
            'source_sha256':asset['sha256'],'attribution':asset.get('attribution'),'conditions':['Preserve factual attribution and source scope'],
            'immunity_guaranteed':False,'third_party_media_permission_inferred':False}
