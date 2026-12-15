"""Source-safe native thumbnail alternatives and Short cover files; no setter."""
import pathlib
import re
from urllib.parse import urlsplit
from PIL import Image,ImageDraw,ImageOps,ImageStat
from thumbnail_engine import _font
from newsroom.common import file_sha,write_json
from tactile_compositor import PALETTES,_text
from rights_guardian import classify,ALLOWED


def generate_story(root,ledger,directory,*,channel,headline,assets):
    """An editorial headline over an actual hash-bound story photograph/frame."""
    import subprocess
    from newsroom.common import scoped
    if not headline or not 2<=len(headline.split())<=7 or re.search(r'https?://|www\.|PARAPHRASE|STATEMENT READ BY',headline,re.I):
        raise ValueError('EDITORIAL_THUMBNAIL_HEADLINE_REQUIRED')
    directory=pathlib.Path(directory);directory.mkdir(parents=True,exist_ok=True)
    eligible=[a for a in assets if a.get('asset_type') in {'source_image','source_video'}]
    eligible.sort(key=lambda a:a.get('kind')=='video')
    for asset in eligible:
        src=scoped(root,asset['path'])
        if file_sha(src)!=asset['sha256']:raise ValueError('THUMBNAIL_SOURCE_CHANGED')
        if classify(asset,context=ledger['dossier_id'],root=root)['allowed_use'] not in ALLOWED:continue
        frame=src
        if asset['kind']=='video':
            frame=directory/'source_frame.png'
            subprocess.run(['ffmpeg','-y','-v','error','-ss','8','-i',str(src),'-frames:v','1',str(frame)],check=True,capture_output=True,timeout=25)
        with Image.open(frame) as im:image=ImageOps.fit(im.convert('RGB'),(1280,720))
        overlay=Image.new('RGBA',image.size,(0,0,0,0));p=ImageDraw.Draw(overlay)
        p.rectangle((0,440,1280,720),fill=(6,16,20,225));image=Image.alpha_composite(image.convert('RGBA'),overlay).convert('RGB');p=ImageDraw.Draw(image)
        boxes=[];_text(p,headline.upper(),(55,465,1170,190),90,'white',boxes,bold=True)
        p.rectangle((35,30,390,84),fill='#10242e');p.text((50,40),'THE PAPER TRAIL' if channel=='the_paper_trail' else 'COLD JOBURG',font=_font(30),fill='#e9b746')
        if asset.get('visual_basis')=='licensed_model_context_not_specific_seized_vehicle':
            p.rectangle((35,365,700,415),fill='#10242e');p.text((50,376),'ILLUSTRATIVE SF90 MODEL',font=_font(26),fill='white')
        path=directory/'story_thumbnail.png';image.save(path)
        meta={'path':str(path),'sha256':file_sha(path),'hook':headline,'subject_provenance':asset,'source_frame_sha256':file_sha(frame),
            'neutral_fallback':False,'dimensions':[1280,720],'text_boxes':boxes,'uploaded':False}
        write_json(path.with_suffix('.json'),meta);return [meta]
    raise ValueError('REAL_SUBJECT_THUMBNAIL_REQUIRED')

def generate(ledger,directory,*,channel,kind='long',assets=(),enabled=False,headline=None):
    if not enabled:return []
    directory=pathlib.Path(directory);directory.mkdir(parents=True,exist_ok=True)
    claims=list(ledger['claims'].values())
    if not claims:return []
    claim=claims[0];uncertain=claim['status']!='confirmed'
    hook='RECORD UNDER REVIEW' if uncertain else 'THE SOURCE RECORD'
    if headline:
        from thumbnail_engine import clean_headline
        hook=clean_headline(headline,4)
    palette=PALETTES[channel];size=(1080,1920) if kind=='short' else (1280,720)
    approved=[]
    for asset in assets:
        path=pathlib.Path(str(asset.get('derivative_path','')))
        if not path.is_file() or not asset.get('identity_verified') or file_sha(path)!=asset.get('derivative_sha256'):continue
        decision=classify(asset,context=ledger['dossier_id'])
        if decision['allowed_use'] in ALLOWED:approved.append(asset)
    results=[]
    for variant in range(1 if kind=='short' else 3):
        w,h=size;image=Image.new('RGB',size,palette['ink']);draw=ImageDraw.Draw(image);boxes=[]
        x=int(w*.08);y=int(h*.14);cw=w-2*x
        if approved:
            # Letterbox the complete licensed image. No face deformation or
            # watermark removal; preserve the source original and its manifest.
            with Image.open(approved[0]['derivative_path']) as original:
                preview=ImageOps.contain(original.convert('RGB'),(cw,int(h*.40)))
                image.paste(preview,((w-preview.width)//2,int(h*.10)))
            y=int(h*.55)
        _text(draw,channel.replace('_',' ').upper(),(x,int(h*.06),cw,int(h*.08)),28,palette['accent'],boxes,bold=True)
        _text(draw,hook,(x,y,cw,int(h*.24)),90 if kind=='long' else 86,'white',boxes,bold=True)
        # Evidence status must remain readable on the dark brand backgrounds,
        # including Paper Trail's green-on-green palette at phone size.
        _text(draw,claim['display_label'].replace('_',' '),(x,int(h*.78),cw,int(h*.10)),36,'white',boxes,bold=True)
        source_url=claim['sources'][0]['url']
        source_label=urlsplit(source_url).hostname or 'Source link in description'
        if len(source_label)>64:source_label=source_label[:61]+'...'
        _text(draw,source_label,(x,int(h*.90),cw,int(h*.07)),22,'white',boxes)
        # Different restrained layouts, not fabricated expressions or proof.
        draw.rectangle((x,int(h*(.72-variant*.015)),x+cw//(2+variant),int(h*(.72-variant*.015))+7),fill=palette['accent'])
        path=directory/f'{kind}_candidate_{variant+1}.png';image.save(path)
        small=image.resize((320,180) if kind=='long' else (180,320));contrast=max(ImageStat.Stat(small.convert('L')).stddev)
        report={'path':str(path),'sha256':file_sha(path),'dimensions':list(size),'channel':channel,'claim_ids':[claim['claim_id']],
                'hook':hook,'uncertainty_label':claim['display_label'],'text_boxes':boxes,'contrast_stddev':round(contrast,2),
                'source_url':source_url,'source_label':source_label,
                'neutral_fallback':not bool(approved),'legibility_review':'NEEDS_REVIEW_AT_PHONE_SIZE',
                'subject_provenance':approved[0] if approved else None,'shorts_api_setter_supported':False,'uploaded':False}
        write_json(path.with_suffix('.json'),report);results.append(report)
    return results
