"""Targeted privacy transforms require supplied regions; uncertain detection defers."""
from PIL import ImageFilter,ImageDraw

def apply(image,regions,*,enabled=False,detection_complete=False):
    if not enabled:return image,{'status':'disabled'}
    out=image.copy();boxes=[]
    for region in regions:
        if region.get('confidence',0)<.8:continue
        x,y,w,h=map(int,region['rect'])
        if x<0 or y<0 or w<1 or h<1 or x+w>image.width or y+h>image.height:continue
        crop=out.crop((x,y,x+w,y+h));out.paste(crop.filter(ImageFilter.GaussianBlur(max(12,min(w,h)/6))),(x,y));boxes.append([x,y,w,h])
    return out,{'status':'VERIFIED_OFFLINE' if detection_complete else 'NEEDS_REVIEW','regions_blurred':boxes,
                'automated_sensitive_detection_claimed':False,'rights_changed':False}
