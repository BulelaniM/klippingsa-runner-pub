"""Claim-bound portrait reflow of independently reviewed explanatory diagrams."""
import json
import pathlib
from PIL import Image, ImageDraw
from newsroom.common import digest, file_sha, scoped, write_json
from thumbnail_engine import _font


def _draw(effect, output, channel):
    from tactile_compositor import PALETTES
    if channel not in PALETTES: raise ValueError('PORTRAIT_GRAPHIC_CHANNEL_INVALID')
    diagram=effect['diagram'];nodes=diagram['nodes'];shown=int(effect['reveal_nodes'])
    if not 2<=shown<=len(nodes)<=4: raise ValueError('PORTRAIT_GRAPHIC_STRUCTURE_INVALID')
    w,h=1080,1920;palette=PALETTES[channel]
    image=Image.new('RGB',(w,h),palette['paper']);draw=ImageDraw.Draw(image);boxes=[]
    def text(value,xy,width,max_height,size,color,bold=False,min_size=21):
        x,y=xy
        for point in range(size,min_size-1,-2):
            font=_font(point,bold);lines=[];line=''
            for word in str(value).split():
                candidate=(line+' '+word).strip()
                if draw.textlength(candidate,font=font)>width:
                    if not line:break
                    lines.append(line);line=word
                else:line=candidate
            else:
                if line:lines.append(line)
                if len(lines)*(point+9)<=max_height:break
            lines=[]
        if not lines or any(draw.textlength(line,font=font)>width for line in lines):
            raise ValueError('PORTRAIT_GRAPHIC_TEXT_REQUIRES_REVIEW')
        for line in lines:
            bounds=draw.textbbox((x,y),line,font=font);draw.text((x,y),line,font=font,fill=color);boxes.append(list(bounds));y+=point+9
        return y
    text(channel.replace('_',' ').upper()+' / CASE FILE',(100,82),880,52,30,palette['accent'],True)
    text(diagram['heading'],(100,175),880,170,54,palette['ink'],True)
    card_x,card_w=105,870;card_h=260;first_y=285;gap=30
    for index,node in enumerate(nodes[:shown]):
        y=first_y+index*(card_h+gap);focus=index==int(effect['focus_node']);accent='#b78320' if focus else palette['accent']
        draw.rounded_rectangle((card_x,y,card_x+card_w,y+card_h),radius=28,fill='white',outline=accent,width=8 if focus else 4)
        label=('POSITION ' if diagram['kind']=='comparison' else 'EVENT ' if diagram['kind']=='timeline' else 'STEP ')+str(index+1)
        text(label,(card_x+32,y+18),card_w-64,34,25,accent,True)
        text(node['label'],(card_x+32,y+57),card_w-64,58,44,palette['ink'],True,min_size=44)
        text(node['detail'],(card_x+32,y+125),card_w-64,126,44,palette['ink'],min_size=44)
        if index+1<shown:
            cy=y+card_h+gap//2
            draw.line((540,cy-15,540,cy+14),fill=palette['accent'],width=7)
            draw.polygon(((540,cy+25),(526,cy+6),(554,cy+6)),fill=palette['accent'])
    footer_y=first_y+shown*(card_h+gap)+3
    text('SOURCE-REVIEWED EXPLANATORY DIAGRAM',(105,footer_y),870,45,24,palette['accent'],True)
    text('Reported sequence; this is not a court document.',(105,footer_y+48),870,60,23,palette['ink'])
    if any(x0<75 or x1>w-75 or y0<65 or y1>1530 for x0,y0,x1,y1 in boxes):
        raise ValueError('PORTRAIT_GRAPHIC_SAFE_ZONE_VIOLATION')
    output=pathlib.Path(output);output.parent.mkdir(parents=True,exist_ok=True);image.save(output)
    return {'type':'explanatory','channel':channel,'beat_id':effect['beat_id'],
        'claim_ids':[],'dimensions':[w,h],'safe_zone':[75,65,1005,1530],'text_boxes':boxes,
        'text_tokens':[diagram['heading']]+[n['label'] for n in nodes[:shown]],
        'is_original_infographic':True,'explanatory_diagram':True,'diagram_node_count':shown,
        'diagram_kind':diagram['kind'],'reveal_nodes':shown,'source_review_sha256':effect['visual_review']['sha256'],
        'image_sha256':file_sha(output)}


def create(root,parent_asset):
    root=pathlib.Path(root).resolve();context=(parent_asset.get('rights_evidence') or {}).get('contexts',[None])[0]
    parent_record=scoped(root,parent_asset['rights_evidence']['creation_path'])
    parent=json.loads(parent_record.read_text(encoding='utf-8'))
    if parent.get('kind')!='long' or parent.get('asset_sha256')!=parent_asset.get('sha256'):
        raise ValueError('PORTRAIT_PARENT_GRAPHIC_REQUIRED')
    effect=parent['effect'];ledger_path=scoped(root,parent['ledger_path']);ledger=json.loads(ledger_path.read_text(encoding='utf-8'))
    from sources.document_visuals import verify_effect
    verify_effect(root,ledger,effect)
    authorization=scoped(root,parent['owner_authorization_path'])
    approval=json.loads(authorization.read_text(encoding='utf-8'))
    if approval.get('owner_authorized') is not True or 'original_fact_graphics' not in approval.get('operations',[]):
        raise ValueError('OWNER_GRAPHICS_AUTHORIZATION_REQUIRED')
    identity=digest(['portrait_explanatory_v1',file_sha(parent_record),effect,parent['channel'],file_sha(pathlib.Path(__file__))])[:24]
    image=scoped(root,'work/original_graphics/portrait_'+identity+'.png')
    metadata=_draw(effect,image,parent['channel'])
    proof={'asset_type':'portrait_explanatory_graphic','context':context,'asset_sha256':file_sha(image),
        'parent_asset':parent_asset,'parent_creation_path':str(parent_record.relative_to(root)),
        'parent_creation_sha256':file_sha(parent_record),'ledger_path':str(ledger_path.relative_to(root)),
        'ledger_sha256':file_sha(ledger_path),'effect':effect,'channel':parent['channel'],
        'owner_authorization_path':str(authorization.relative_to(root)),'owner_authorization_sha256':file_sha(authorization),
        'generator_path':str(pathlib.Path(__file__).relative_to(root)),'generator_sha256':file_sha(pathlib.Path(__file__)),
        'foreign_media_inputs':[],'text_and_geometry_only':True}
    receipt=image.with_suffix('.creation.json');write_json(receipt,proof)
    asset={'id':identity,'asset_id':identity,'path':str(image.relative_to(root)),'local_path':str(image.relative_to(root)),
        'sha256':file_sha(image),'asset_type':'procedural_graphic','kind':'image',
        'attribution':'Original portrait explanatory graphic based on cited case reports','channel':parent['channel'],
        'rights_evidence':{'basis':'owner_generated_portrait_graphic','verified':True,'contexts':[context],
            'creation_path':str(receipt.relative_to(root)),'creation_sha256':file_sha(receipt)},'graphic_metadata':metadata}
    return asset


def verify(root,asset,context):
    root=pathlib.Path(root).resolve();evidence=asset.get('rights_evidence',{});receipt=scoped(root,evidence.get('creation_path',''))
    if file_sha(receipt)!=evidence.get('creation_sha256'):raise ValueError('PORTRAIT_GRAPHIC_RECEIPT_CHANGED')
    proof=json.loads(receipt.read_text(encoding='utf-8'))
    if (proof.get('context')!=context or context not in evidence.get('contexts',[]) or proof.get('asset_sha256')!=asset.get('sha256')
            or file_sha(scoped(root,asset.get('path','')))!=asset.get('sha256') or proof.get('foreign_media_inputs')!=[]
            or proof.get('text_and_geometry_only') is not True):raise ValueError('PORTRAIT_GRAPHIC_PROVENANCE_REQUIRED')
    if file_sha(scoped(root,proof['generator_path']))!=proof['generator_sha256'] or proof['generator_sha256']!=file_sha(pathlib.Path(__file__)):
        raise ValueError('PORTRAIT_GRAPHIC_GENERATOR_CHANGED')
    if file_sha(scoped(root,proof['owner_authorization_path']))!=proof['owner_authorization_sha256']:
        raise ValueError('PORTRAIT_GRAPHIC_OWNER_RECORD_CHANGED')
    from original_graphics_cache import verify as verify_parent
    parent=proof['parent_asset']
    if proof['parent_creation_path']!=parent.get('rights_evidence',{}).get('creation_path') or file_sha(scoped(root,proof['parent_creation_path']))!=proof['parent_creation_sha256']:
        raise ValueError('PORTRAIT_GRAPHIC_PARENT_CHANGED')
    verify_parent(root,parent,context)
    ledger_path=scoped(root,proof['ledger_path'])
    if file_sha(ledger_path)!=proof['ledger_sha256']:raise ValueError('PORTRAIT_GRAPHIC_LEDGER_CHANGED')
    from sources.document_visuals import verify_effect
    verify_effect(root,json.loads(ledger_path.read_text(encoding='utf-8')),proof['effect'])
    check=root/'work/original_graphics_checks';check.mkdir(exist_ok=True)
    import tempfile
    with tempfile.TemporaryDirectory(dir=check) as temp:
        candidate=pathlib.Path(temp)/'portrait.png';_draw(proof['effect'],candidate,proof['channel'])
        if file_sha(candidate)!=asset['sha256']:raise ValueError('PORTRAIT_GRAPHIC_NOT_REPRODUCIBLE')
    return {'allowed_use':'LICENSED_WITH_CONDITIONS','reason':'REPRODUCED_OWNER_PORTRAIT_GRAPHIC',
        'permission_record':str(receipt.relative_to(root)),'permission_sha256':evidence['creation_sha256'],
        'source_sha256':asset['sha256'],'attribution':asset.get('attribution'),
        'conditions':['Preserve factual attribution and source scope'],'immunity_guaranteed':False,
        'third_party_media_permission_inferred':False}
