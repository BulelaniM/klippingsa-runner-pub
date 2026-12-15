"""Native, labeled reconstructions; never masquerades as a platform screenshot."""
import pathlib
import re
from PIL import Image,ImageDraw,ImageFont
from newsroom.common import file_sha,write_json,digest,guard_write
from rights_guardian import social_asset_decision
from social_redaction import apply

PALETTES={'klippingsa':'#edc35b','the_paper_trail':'#70c9c1','cold_joburg':'#e58070'}
PII=re.compile(r'\b\d{13}\b|(?:\+27|0)[\d ()-]{9,15}|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}')


def font(size):
    for p in ('C:/Windows/Fonts/arial.ttf','/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'):
        if pathlib.Path(p).is_file():return ImageFont.truetype(p,size)
    raise ValueError('VERIFIED_TRUETYPE_FONT_REQUIRED')


def wrap(draw,text,f,width):
    lines=[];current=''
    for word in text.split(' '):
        candidate=(current+' '+word).strip()
        if draw.textlength(candidate,font=f)>width:
            if not current:raise ValueError('TEXT_TOKEN_TOO_WIDE')
            lines.append(current);current=word
            if draw.textlength(current,font=f)>width:raise ValueError('TEXT_TOKEN_TOO_WIDE')
        else:current=candidate
    if current:lines.append(current)
    return lines


def render(post,path,*,channel='klippingsa',kind='long',template='full',enabled=False,redaction_enabled=False,quote=None,related=()):
    if not enabled:return {'status':'DISABLED'}
    if channel not in PALETTES or kind not in {'long','short'}:raise ValueError('NATIVE_PROFILE_INVALID')
    if template not in {'full','quote','thread','preview','analysis','contradiction'}:raise ValueError('SOCIAL_TEMPLATE_INVALID')
    if template=='contradiction' and (not related or post.get('posted_at')!=related[0].get('posted_at')):raise ValueError('CONTEXT_DIFFERENCE_REQUIRES_EXPLANATION')
    permitted=all(social_asset_decision(post,k)['status']=='APPROVED_USE' for k in ('text','card'))
    text=post.get('text') if permitted else None
    if permitted and PII.search(str(post['author'])):raise ValueError('AUTHOR_PRIVACY_NEEDS_REVIEW')
    if quote:
        if not text or quote not in text:raise ValueError('EXACT_QUOTE_REQUIRED')
        # Preserve complete context; highlight rather than replace the post.
    width,height=(1920,1080) if kind=='long' else (1080,1920)
    im=Image.new('RGB',(width,height),'#101825');d=ImageDraw.Draw(im);margin=80
    d.rounded_rectangle((50,50,width-50,height-50),radius=26,fill='#1b293a',outline=PALETTES[channel],width=4)
    def label(y,value,size=30,color='#dfe8f1'):
        f=font(size)
        if d.textlength(value,font=f)>width-2*margin:raise ValueError('LABEL_LEGIBILITY_HOLD')
        d.text((margin,y),value,font=f,fill=color)
    label(95,'SYNTHETIC FIXTURE' if post['fixture'] else 'Recreated from public post',32,PALETTES[channel])
    label(152,channel.replace('_',' ').upper(),26)
    label(210,str(post['author'].get('display_name') or 'Author unverified') if permitted else 'Author withheld / unverified',40)
    label(270,'@'+str(post['author'].get('handle') or 'unknown') if permitted else '@unknown',30)
    label(320,post.get('posted_at_sast') or 'Post date unknown',27)
    body=text or 'LINK ONLY: post text/media unavailable or permission unverified.'
    if post['availability'] in {'deleted','unavailable'}:body='POST UNAVAILABLE: cached words and attached media withheld.'
    if template in {'thread','contradiction'}:
        if not related:raise ValueError('RELATED_POST_CONTEXT_REQUIRED')
        sequence=sorted([post,*related],key=lambda p:p.get('posted_at') or '9999')
        pieces=[]
        for entry in sequence:
            safe=all(social_asset_decision(entry,k)['status']=='APPROVED_USE' for k in ('text','card'))
            if entry.get('privacy',{}).get('status')!='CLEAR':raise ValueError('RELATED_POST_PRIVACY_REVIEW_REQUIRED')
            pieces.append('@'+str(entry['author'].get('handle') or 'unknown')+' | '+str(entry.get('posted_at_sast') or 'date unknown')+'\n'+
                          (entry.get('text') if safe and entry.get('text') else '[Unavailable or permission withheld]'))
        body='\n\n'.join(pieces)
    if template=='analysis':body+='\n\nAnalysis: This establishes the attributed statement, not the underlying event.'
    pii_count=len(PII.findall(body))
    if pii_count:
        if not redaction_enabled or any(p['privacy'].get('text_pii_reviewed') is not True for p in [post,*related]):raise ValueError('TEXT_PRIVACY_NEEDS_REVIEW')
        if quote and PII.search(quote):raise ValueError('QUOTED_PRIVATE_INFORMATION_WITHHELD')
        body=PII.sub('[Privacy redaction]',body)
    body_size=48 if kind=='long' else 50;line_height=66
    lines=[]
    for paragraph in body.splitlines() or ['']:lines.extend(wrap(d,paragraph,font(body_size),width-2*margin))
    max_bottom=height-290
    if 410+len(lines)*line_height>max_bottom:raise ValueError('PAGINATION_REQUIRED_NO_SILENT_TRUNCATION')
    y=410;highlights=[];search_from=0
    quote_ranges=[(m.start(),m.end()) for m in re.finditer(re.escape(quote),body)] if quote else []
    for line in lines:
        offset=body.find(line,search_from) if line else search_from
        if quote and offset<0:raise ValueError('QUOTE_CONTEXT_LAYOUT_HOLD')
        for start,finish in quote_ranges:
            a=max(start,offset)-offset;b=min(finish,offset+len(line))-offset
            if 0<=a<b<=len(line):
                x=margin+d.textlength(line[:a],font=font(body_size));end=margin+d.textlength(line[:b],font=font(body_size))
                d.rectangle((x,y,end,y+58),fill='#65512b');highlights.append([x,y,end,y+58])
        search_from=max(search_from,offset+len(line))
        d.text((margin,y),line,font=font(body_size),fill='#f3f5fa');y+=line_height
    label(height-235,post['claim_state'].replace('_',' '),28,PALETTES[channel])
    label(height-182,'Words are attributed statements; truth requires evidence.',25)
    label(height-133,post['source_url'],25)
    label(height-88,'Privacy redactions applied' if post['privacy'].get('regions') or pii_count else 'Context may be incomplete' if post['context_truncated'] else 'Complete captured text shown',24)
    if template=='preview':
        poster=post.get('assets',{}).get('thumbnail',{})
        if poster.get('path') and social_asset_decision(post,'thumbnail')['status']=='APPROVED_USE':
            if file_sha(poster['path'])!=poster['sha256']:raise ValueError('APPROVED_POSTER_HASH_CHANGED')
            if post['privacy'].get('status')!='CLEAR':raise ValueError('POSTER_PRIVACY_REVIEW_REQUIRED')
            with Image.open(poster['path']) as src:
                src=src.convert('RGB');src.thumbnail((width-2*margin,max_bottom-y-20))
                if src.height<100:raise ValueError('POSTER_LAYOUT_HOLD')
                im.paste(src,(int((width-src.width)/2),y+20))
        # A symbolic play control; no remote frame is fetched or extracted.
        d.ellipse((width-220,190,width-110,300),outline=PALETTES[channel],width=4)
        d.polygon([(width-180,220),(width-180,270),(width-140,245)],fill=PALETTES[channel])
    privacy_input=post['privacy'] if permitted else {'status':'CLEAR'}
    if pii_count and not privacy_input.get('regions') and privacy_input.get('status')=='REDACT':privacy_input={'status':'CLEAR'}
    im,privacy=apply(im,privacy_input,enabled=redaction_enabled);privacy['text_pii_substitutions']=pii_count
    path=guard_write(path);path.parent.mkdir(parents=True,exist_ok=True);im.save(path)
    result={'status':'VERIFIED_OFFLINE','path':str(path),'sha256':file_sha(path),'source_sha256':post['sha256'],
        'post_id':post['post_id'],'dimensions':[width,height],'font_px':body_size,'source_link':post['source_url'],
        'template':template,'highlights':highlights,'privacy':privacy,'media_autoplay':False,'quote_permitted':permitted,
        'related_post_ids':[p['post_id'] for p in related],'fixture':post['fixture']}
    write_json(path.with_suffix('.json'),result);return result
