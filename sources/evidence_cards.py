"""Pillow statistic/rand cards from exact attributed dossier text."""
import io
import json
import pathlib
import re
import textwrap
from PIL import Image,ImageDraw,ImageFont
from newsroom.common import digest,file_sha,scoped,write_json

def draw(body):
    image=Image.new('RGB',(1920,1080),'#10242e');pen=ImageDraw.Draw(image)
    font_path=pathlib.Path('C:/Windows/Fonts/arial.ttf')
    def font(n):return ImageFont.truetype(str(font_path),n)
    boxes=[]
    def text(value,x,y,size,color,width):
        lines=textwrap.wrap(value,width=width,break_long_words=True) or ['']
        for line in lines:
            box=pen.textbbox((x,y),line,font=font(size));pen.text((x,y),line,font=font(size),fill=color);boxes.append(list(box));y+=size+12
        return y
    pen.rectangle((110,100,1810,108),fill='#e9b746')
    narrative=bool(body.get('editorial_headline'))
    text('THE PAPER TRAIL / CASE EXPLAINER' if narrative else 'SOURCE FIGURE / RAND CONTEXT',125,135,34,'#e9b746',80)
    amounts=re.findall(r'\bR\s*\d[\d,.]*(?:\s*(?:million|billion|trillion))?|\b\d[\d,.]*\s*%',body['text'],re.I)
    title=body['editorial_headline'] if narrative else amounts[0] if amounts else 'WHAT THE SOURCE REPORTS'
    text(title,125,215,76 if len(title)<25 else 52,'#ffffff',48)
    # Exact source-attributed beat; never fabricate a value to fill a card.
    display=body.get('display_text') or ('' if narrative else body['text'])
    lines=textwrap.wrap(display,width=100)
    size=32 if len(lines)<12 else 24
    text(display,125,365,size,'#f3f1e9',100 if size==32 else 132)
    text('ATTRIBUTED SOURCE REPORT · '+body['publisher'],125,885,28,'#e9b746',100)
    date=body['date'] or 'Publication date not supplied'
    if narrative:
        try:
            import datetime
            date=datetime.datetime.fromisoformat(date.replace('Z','+00:00')).strftime('%d %B %Y')
        except ValueError:date='Publication date not supplied'
    text(date,125,940,24,'#d0d8dc',100)
    output=io.BytesIO();image.save(output,format='PNG')
    return output.getvalue(),{'dimensions':[1920,1080],'safe_zone':[100,90,1820,1020],
        'text_boxes':boxes,'text_tokens':[title],'evidence_card_type':'rand_statistic' if amounts else 'source_context',
        'text_and_geometry_only':True}

def create(root,dossier,beat):
    root=pathlib.Path(root);sources=[s for s in dossier['sources'] if s['source_id'] in beat['source_ids']]
    body={'dossier_id':dossier['topic_id'],'beat_id':beat['beat_id'],'text':beat['text'],
        'publisher':' / '.join(dict.fromkeys(s.get('outlet') or 'Linked source' for s in sources)),
        'date':next((s['published_at'] for s in sources if s.get('published_at')),''),'claim_ids':beat['claim_ids']}
    if dossier.get('narrative_version'):
        from .document_story import publisher_name
        body['editorial_headline']=beat['headline']
        body['publisher']=' / '.join(dict.fromkeys(publisher_name(s) for s in sources))
        body['display_text']=''
    code=file_sha(root/'sources/evidence_cards.py');identity='card_'+digest([body,code])[:24]
    path=scoped(root,'work/evidence_cards/'+identity+'.png');path.parent.mkdir(parents=True,exist_ok=True)
    raw,meta=draw(body);path.write_bytes(raw)
    receipt=path.with_suffix('.creation.json');write_json(receipt,{'body':body,'generator_sha256':code,'sha256':file_sha(path)})
    return {'id':identity,'asset_id':identity,'path':str(path.relative_to(root)),'kind':'image','asset_type':'evidence_card',
        'sha256':file_sha(path),'attribution':body['publisher'],'claim_ids':beat['claim_ids'],'graphic_metadata':meta,
        'rights_evidence':{'basis':'owner_generated_evidence_card','contexts':[dossier['topic_id']],
            'creation_path':str(receipt.relative_to(root)),'creation_sha256':file_sha(receipt)}}

def verify(root,asset,context):
    root=pathlib.Path(root);e=asset['rights_evidence'];receipt=scoped(root,e['creation_path'])
    if file_sha(receipt)!=e['creation_sha256'] or context not in e['contexts']:raise ValueError('EVIDENCE_CARD_CONTEXT_CHANGED')
    proof=json.loads(receipt.read_text())
    if proof['generator_sha256']!=file_sha(root/'sources/evidence_cards.py') or proof['body']['dossier_id']!=context:raise ValueError('EVIDENCE_CARD_GENERATOR_CHANGED')
    raw,_=draw(proof['body'])
    import hashlib
    if hashlib.sha256(raw).hexdigest()!=asset['sha256'] or file_sha(scoped(root,asset['path']))!=asset['sha256']:raise ValueError('EVIDENCE_CARD_HASH_CHANGED')
    owner=json.loads((root/'config/producer_owner_authorization.json').read_text())
    if owner.get('owner_authorized') is not True or 'original_fact_graphics' not in owner.get('operations',[]):raise ValueError('OWNER_GRAPHICS_AUTHORIZATION_REQUIRED')
    return {'allowed_use':'LICENSED_WITH_CONDITIONS','reason':'REPRODUCED_OWNER_EVIDENCE_CARD','permission_verified':True,'foreign_media_inputs':[]}
