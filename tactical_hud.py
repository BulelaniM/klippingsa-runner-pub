"""Restrained sourced observations; anonymous tracking never establishes identity."""
from PIL import ImageDraw
from thumbnail_engine import _font

def apply(image,observation,*,channel,source_caption,enabled=False):
    if not enabled:return image,{'status':'disabled'}
    if channel!='cold_joburg':raise ValueError('TACTICAL_STYLE_WRONG_CHANNEL')
    text=observation.get('text','')
    if not text or text not in observation.get('source_claim_text',''):raise ValueError('OBSERVATION_SOURCE_MISMATCH')
    if any(word in text.lower() for word in ('perpetrator','murderer','guilty','weapon','motive')):raise ValueError('IDENTITY_OR_INTENT_INFERENCE_REFUSED')
    out=image.copy();draw=ImageDraw.Draw(out);mx=round(out.width*.08);my=round(out.height*.10)
    label='SOURCE-REPORTED · TIME UNVERIFIED · LOCATION APPROXIMATE'
    draw.rectangle((mx,my,out.width-mx,my+120),fill='#171b1d');draw.text((mx+15,my+10),label,font=_font(18),fill='#d3b65c')
    draw.text((mx+15,my+45),text[:90],font=_font(22),fill='white');draw.text((mx+15,my+85),source_caption[:95],font=_font(16),fill='white')
    return out,{'status':'VERIFIED_OFFLINE','identity_inferred':False,'uncertainty_label':label,'source_caption':source_caption}
