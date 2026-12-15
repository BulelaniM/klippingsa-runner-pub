"""Source-led procedural Pillow graphics for the existing overlay event pipeline."""
import math
import pathlib
import random
from PIL import Image,ImageDraw,ImageFilter
from thumbnail_engine import _font
from newsroom.common import digest,write_json
from evidence_ledger import PLACEHOLDERS

PALETTES={'cold_joburg':{'ink':'#171b1d','paper':'#e8e0cd','accent':'#b49a50'},
          'the_paper_trail':{'ink':'#153c31','paper':'#faf8ef','accent':'#25815d'},
          'klippingsa':{'ink':'#17191e','paper':'#f9f5e9','accent':'#e6ad45'}}

def torn_mask(size,seed=7):
    w,h=size;r=random.Random(seed);image=Image.new('L',size,0);draw=ImageDraw.Draw(image)
    points=[(x,r.randrange(3,14)) for x in range(0,w,18)]+[(w,15),(w-4,h-12)]
    points += [(x,h-r.randrange(3,14)) for x in range(w,-1,-18)]+[(3,h-15),(3,15)]
    draw.polygon(points,fill=255);return image

def _text(draw,text,box,size,fill,boxes,*,bold=False,token_group=None):
    text=str(text).strip()
    if text.casefold() in PLACEHOLDERS:raise ValueError('PLACEHOLDER_CARD_REFUSED')
    x,y,w,h=box
    for point in range(size,17,-2):
        font=_font(point,bold);lines=[];line=''
        for word in text.split():
            candidate=(line+' '+word).strip()
            if draw.textlength(candidate,font=font)>w:
                if not line:break
                lines.append(line);line=word
            else:line=candidate
        else:
            if line:lines.append(line)
            if len(lines)*(point+9)<=h:break
        lines=[]
    if not lines or any(draw.textlength(line,font=font)>w for line in lines):raise ValueError('TEXT_DOES_NOT_FIT_NEEDS_REVIEW')
    for line in lines:
        bbox=draw.textbbox((x,y),line,font=font);draw.text((x,y),line,font=font,fill=fill)
        if token_group:
            if not hasattr(draw,'source_word_boxes'):draw.source_word_boxes=[]
            cursor=x
            for word in line.split():
                bounds=list(draw.textbbox((cursor,y),word,font=font))
                draw.source_word_boxes.append({'text':word,'claim_id':token_group,'box':bounds})
                cursor+=draw.textlength(word+' ',font=font)
        boxes.append(list(bbox));y+=point+9
    return y

def render(effect,ledger,output,*,channel='the_paper_trail',kind='long',seed=7):
    if channel not in PALETTES or kind not in {'long','short'}:raise ValueError('GRAPHIC_CONTEXT_UNKNOWN')
    bid=effect['beat_id'];ids=effect.get('claim_ids') or ledger['beats'].get(bid,{}).get('claim_ids',[])
    if bid not in ledger['beats'] or not ids or not set(ids)<=set(ledger['beats'][bid]['claim_ids']):raise ValueError('GRAPHIC_CLAIM_MISMATCH')
    claims=[ledger['claims'][cid] for cid in ids];type_=effect.get('type','paper')
    if type_=='explanatory':return render_explanation(effect,claims,output,channel=channel,kind=kind)
    if type_ not in {'paper','provenance','relationship','contradiction','timeline','chapter','year'}:raise ValueError('GRAPHIC_TYPE_UNKNOWN')
    if type_=='provenance' and effect.get('frame_style') in {'phone','polaroid','player'}:
        if set(ledger.get('risk_flags',[])) & {'minors','identifiable_victims','graphic','pending_court'}:
            effect={**effect,'frame_style':'player'}
    if type_=='relationship' and any(c['status']=='unverified' for c in claims):raise ValueError('UNVERIFIED_FINANCIAL_EDGE_REFUSED')
    w,h=(1080,1920) if kind=='short' else (1920,1080)
    palette=PALETTES[channel];image=Image.new('RGBA',(w,h),(0,0,0,0));draw=ImageDraw.Draw(image)
    mx=round(w*(.10 if kind=='short' else .08));my=round(h*(.12 if kind=='short' else .10));bottom=round(h*(.76 if kind=='short' else .80))
    paper=Image.new('RGBA',(w-2*mx,bottom-my),palette['paper']);mask=torn_mask(paper.size,seed)
    image.paste(paper,(mx,my),mask);draw=ImageDraw.Draw(image);boxes=[]
    if type_=='provenance':
        # A reference-only frame is an original label, never a fabricated
        # platform screenshot or a claim to rights in the underlying footage.
        style=effect.get('frame_style','player')
        if style=='phone':
            draw.rounded_rectangle((mx+10,my+10,w-mx-10,bottom-10),radius=38,outline=palette['ink'],width=10)
            draw.rounded_rectangle((w//2-52,my+14,w//2+52,my+30),radius=8,fill=palette['ink'])
        elif style=='polaroid':
            draw.rectangle((mx+15,my+15,w-mx-15,bottom-15),outline='white',width=12)
            draw.ellipse((w//2-12,my+10,w//2+12,my+34),fill='#a53731')
        else:
            draw.rounded_rectangle((mx+12,my+12,w-mx-12,bottom-12),radius=10,outline=palette['accent'],width=5)
    x=mx+40;cw=w-2*mx-80;y=my+38
    label={'paper':'SOURCE EXTRACT · ORIGINAL GRAPHIC','provenance':'SOURCE REFERENCE · NOT A LICENSE',
           'relationship':'DOCUMENTED / ATTRIBUTED RELATIONSHIP','contradiction':'DISTINCT ATTRIBUTED POSITIONS',
           'timeline':'SOURCE PUBLICATION TIMELINE','chapter':'SOURCE-LED CHAPTER','year':'DOCUMENTED DATE'}[type_]
    y=_text(draw,label,(x,y,cw,100),30,palette['accent'],boxes,bold=True)+22
    usable=bottom-y-160
    for i,claim in enumerate(claims):
        section_h=usable//len(claims)
        status=claim['display_label'].replace('_',' ')
        if claim['status']=='alleged':status='[ALLEGED] · '+status
        headline=claim['text']
        if type_=='relationship':
            relationship=effect.get('relationship') or {}
            actors=relationship.get('actors',[])
            proof=next((r for r in claim.get('relationships',[]) if r.get('actors')==actors and r.get('positive_assertion') is True),None)
            if len(actors)!=2 or not all(a in claim['text'] for a in actors) or not proof or __import__('re').search(r'\b(not|never|denied|no)\b',claim['text'],__import__('re').I):raise ValueError('RELATIONSHIP_ACTORS_UNSUPPORTED')
            text=' → '.join(actors)
            if claim['amounts']:text+=' | '+'; '.join(a['original_text'] for a in claim['amounts'])
            headline=text
            yy=y+section_h-30
            if claim['status'] in {'alleged','reported'}:
                for xx in range(x,x+cw-15,32):draw.line((xx,yy,min(xx+16,x+cw),yy),fill='#b57b22',width=5)
            else:draw.line((x,yy,x+cw,yy),fill=palette['accent'],width=5)
        if type_ in {'timeline','year'}:
            dates=[s.get('published_at') for s in claim['sources'] if s.get('published_at')]
            if not dates:raise ValueError('DOCUMENTED_DATE_REQUIRED')
            headline='Published '+min(dates)+' · '+headline
        y=_text(draw,status,(x,y,cw,65),28,palette['accent'],boxes,bold=True)+10
        y=_text(draw,'PARAPHRASE: '+headline,(x,y,cw,max(80,section_h-115)),42 if kind=='long' else 38,palette['ink'],boxes,bold=True,token_group=claim['claim_id'])+20
        source=claim['sources'][0]
        provenance=str(claim.get('primary_attribution_entity') or 'Linked source')+' | '+str(source.get('published_at') or 'date unknown')
        y=_text(draw,provenance,(x,y,cw,70),24,palette['ink'],boxes)+20
    if y>bottom-115:raise ValueError('SOURCE_FOOTER_COLLISION_NEEDS_REVIEW')
    source_urls=' | '.join(dict.fromkeys(s['url'] for c in claims for s in c['sources']))
    _text(draw,source_urls,(x,bottom-100,cw,80),22,palette['ink'],boxes)
    if any(b[0]<mx or b[2]>w-mx or b[1]<my or b[3]>bottom for b in boxes):raise ValueError('TEXT_SAFE_ZONE_VIOLATION')
    output=pathlib.Path(output);output.parent.mkdir(parents=True,exist_ok=True);image.save(output)
    meta={'type':type_,'channel':channel,'beat_id':bid,'claim_ids':ids,'dimensions':[w,h],
          'text_boxes':boxes,'safe_zone':[mx,my,w-mx,bottom],'source_urls':source_urls,
          'uncertainty_labels':[c['display_label'] for c in claims],'is_original_infographic':True,
          'text_tokens':[c['text'] for c in claims]+[c['display_label'] for c in claims],
          'source_word_boxes':getattr(draw,'source_word_boxes',[]),
          'not_an_article_screenshot':True,'debug_bounds':False,'image_sha256':__import__('hashlib').sha256(output.read_bytes()).hexdigest()}
    write_json(output.with_suffix('.json'),meta);return meta

def events(directive,context,items,durations,joins,*,root,kind,config):
    if not config.get('ENABLE_TACTILE_COMPOSITOR'):return [],[]
    ledger=directive.get('evidence_ledger');requests=directive.get('tactile_effects',[])
    if not ledger:return [],[]
    from edit_compiler import map_clip_output_starts
    starts=map_clip_output_starts(items,durations,joins,float(config.get('join_audio_crossfade_seconds',.05)))
    rows=[];credits=[]
    for request in requests[:8]:
        bid=request.get('beat_id');matches=[i for i,item in enumerate(items) if item.get('story_beat_id')==bid]
        if len(matches)!=1:continue
        i=matches[0];start=max(starts[i],1.5 if kind=='short' else 2.5);end=min(starts[i]+durations[i],start+4)
        if end-start<.8:continue
        output=pathlib.Path(root)/'work/edit_assets'/('tactile_'+digest([request,ledger,kind,config.get('channel_profile')])[:22]+'.png')
        try:
            meta=render(request,ledger,output,channel=config.get('channel_profile','klippingsa'),kind=kind)
            if request.get('caption_word_ids'):
                highlighted=highlight_events(request,meta,output,context,items[i],starts[i],durations[i],kind)
                if highlighted:
                    rows.extend(highlighted);credits.append(meta['source_urls']);continue
            rows.append({'png':str(output),'start':start,'end':end,'event_id':'tactile:'+digest([bid,request,kind])[:20],
                         'story_beat_id':bid,'claim_ids':meta['claim_ids'],'credit':meta['source_urls'],'label':'Sourced evidence',
                         'uncertainty_labels':meta['uncertainty_labels']})
            credits.append(meta['source_urls'])
        except (ValueError,OSError):continue
    return rows,credits

def highlight_events(request,meta,base_path,context,item,part_start,part_duration,kind):
    """Reveal word highlights only from exact source text and Python word timing."""
    import re
    ids=request.get('caption_word_ids',[])
    if not ids or len(ids)>8 or len(set(ids))!=len(ids):return []
    segment=next((s for s in context.get('segments',[]) if str(s.get('vid'))==str(item.get('vid'))
                  and abs(float(s.get('source_start',-100))-float(item.get('s',0)))<.08
                  and abs(float(s.get('source_end',-100))-float(item.get('e',0)))<.08),None)
    if not segment:return []
    words=[]
    for index in ids:
        matches=[w for w in context.get('words',[]) if w.get('index')==index and str(w.get('beat_id'))==str(segment['beat_id']) and w.get('estimated') is not True]
        if len(matches)!=1:return []
        words.append(matches[0])
    normal=lambda s:re.sub(r'[^\w]','',str(s)).casefold()
    tokens=[w for w in meta.get('source_word_boxes',[]) if w['text']!='PARAPHRASE:']
    phrase=[normal(w.get('text','')) for w in words]
    starts=[i for i in range(len(tokens)-len(phrase)+1) if [normal(w['text']) for w in tokens[i:i+len(phrase)]]==phrase]
    if len(starts)!=1:return []
    chosen=tokens[starts[0]:starts[0]+len(phrase)]
    intervals=[]
    for word in words:
        start=part_start+float(word['start'])-float(segment['source_start'])
        end=part_start+float(word['end'])-float(segment['source_start'])
        if start<part_start or end>part_start+part_duration or end<=start:return []
        if intervals and start<intervals[-1][1]:return []
        intervals.append((start,end))
    results=[]
    with Image.open(base_path) as original:
        image=original.convert('RGBA')
        for i,((start,end),token) in enumerate(zip(intervals,chosen)):
            layer=Image.new('RGBA',image.size,(0,0,0,0));draw=ImageDraw.Draw(layer)
            x0,y0,x1,y1=token['box'];draw.rectangle((x0-2,y0-2,x1+2,y1+2),fill=(244,194,53,76))
            frame=Image.alpha_composite(image,layer);path=pathlib.Path(base_path).with_name(pathlib.Path(base_path).stem+f'_word_{i}.png');frame.save(path)
            results.append({'png':str(path),'start':start,'end':intervals[i+1][0] if i+1<len(intervals) else end,'event_id':'highlight:'+digest([request,i,kind])[:20],
                'story_beat_id':request['beat_id'],'label':'Source-timed text highlight','credit':meta['source_urls'],
                'claim_ids':meta['claim_ids'],'caption_word_id':ids[i],'exact_spoken_text':words[i]['text'],
                'timing_origin':'verified_source_caption_words','hook_guard_seconds':0})
    return results


def render_explanation(effect,claims,output,*,channel,kind):
    """Progressive, source-reviewed node diagrams in the existing graphic engine."""
    if kind!='long':raise ValueError('EXPLANATORY_LONG_LAYOUT_REQUIRED')
    v=effect['diagram'];nodes=v['nodes'];shown=effect['reveal_nodes']
    if not 2<=len(nodes)<=4 or not 2<=shown<=len(nodes):raise ValueError('EXPLANATORY_STRUCTURE_REQUIRED')
    w,h=1920,1080;p=PALETTES[channel];image=Image.new('RGBA',(w,h),p['paper']);draw=ImageDraw.Draw(image);boxes=[]
    _text(draw,channel.replace('_',' ').upper()+' / CASE FILE',(110,80,1700,60),34,p['accent'],boxes,bold=True)
    _text(draw,v['heading'],(110,165,1700,135),60,p['ink'],boxes,bold=True)
    count=len(nodes);gap=90;cw=(1700-gap*(count-1))//count;x0=110;y0=340
    for i,n in enumerate(nodes[:shown]):
        x=x0+i*(cw+gap);focus=i==effect['focus_node'];accent='#b78320' if focus else p['accent']
        draw.rounded_rectangle((x,y0,x+cw,y0+350),radius=20,fill='white',outline=accent,width=7 if focus else 3)
        label=('POSITION ' if v['kind']=='comparison' else 'EVENT ' if v['kind']=='timeline' else 'STEP ')+str(i+1)
        _text(draw,label,(x+25,y0+25,cw-50,50),25,accent,boxes,bold=True)
        _text(draw,n['label'],(x+25,y0+85,cw-50,125),46,p['ink'],boxes,bold=True)
        _text(draw,n['detail'],(x+25,y0+220,cw-50,105),30,p['ink'],boxes)
        if i and v['kind']!='comparison':
            left=x-gap+12;right=x-12;yy=y0+170
            draw.line((left,yy,right-10,yy),fill=p['accent'],width=7)
            draw.polygon(((right,yy),(right-17,yy-13),(right-17,yy+13)),fill=p['accent'])
            _text(draw,v['links'][i-1],(x-gap+4,y0+65,gap-8,90),22,p['accent'],boxes)
    _text(draw,'ORIGINAL EXPLANATORY DIAGRAM - BASED ON THE CITED CASE REPORTS',(110,780,1700,60),25,p['accent'],boxes,bold=True)
    _text(draw,'Reported positions and process; this diagram is not a court document.',(110,835,1700,50),24,p['ink'],boxes)
    if any(b[0]<90 or b[2]>1830 or b[1]<70 or b[3]>900 for b in boxes):raise ValueError('DIAGRAM_TEXT_SAFE_ZONE_VIOLATION')
    output=pathlib.Path(output);output.parent.mkdir(parents=True,exist_ok=True);image.save(output)
    return {'type':'explanatory','channel':channel,'beat_id':effect['beat_id'],'claim_ids':[c['claim_id'] for c in claims],
        'dimensions':[w,h],'safe_zone':[100,70,1820,900],'text_boxes':boxes,'text_tokens':[v['heading']]+[n['label'] for n in nodes[:shown]],
        'uncertainty_labels':[c['display_label'] for c in claims],'is_original_infographic':True,'not_an_article_screenshot':True,
        'explanatory_diagram':True,'diagram_node_count':shown,'diagram_kind':v['kind'],'reveal_nodes':shown,
        'source_review_sha256':effect['visual_review']['sha256'],'image_sha256':__import__('hashlib').sha256(output.read_bytes()).hexdigest()}
