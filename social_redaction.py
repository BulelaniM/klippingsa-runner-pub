"""Opaque privacy covers with measured pixels; uncertainty holds delivery."""
from PIL import ImageDraw
from newsroom.common import finite


def apply(image,privacy,*,enabled=False,source_detail=None):
    result=image.copy();regions=privacy.get('regions',[])
    if privacy.get('status') not in {'CLEAR','REDACT'}:raise ValueError('PRIVACY_NEEDS_REVIEW')
    if privacy.get('status')=='REDACT' and (not enabled or not regions):raise ValueError('PRIVACY_NEEDS_REVIEW')
    if privacy.get('detail_sufficient') is False or (source_detail and min(source_detail)<360):raise ValueError('SOURCE_DETAIL_NEEDS_REVIEW')
    draw=ImageDraw.Draw(result);boxes=[]
    for row in regions:
        if row.get('confidence',0)<.95 or row.get('review_disposition')!='APPROVED_REDACTION':raise ValueError('REGION_NEEDS_REVIEW')
        if row.get('source_region_pixels') is not None and min(row['source_region_pixels'])<12:raise ValueError('INSUFFICIENT_SENSITIVE_REGION_DETAIL')
        box=row['box']
        if len(box)!=4:raise ValueError('REGION_INVALID')
        x1,y1,x2,y2=[finite(v,0,1) for v in box]
        if x1>=x2 or y1>=y2:raise ValueError('REGION_INVALID')
        coords=(int(x1*result.width),int(y1*result.height),min(result.width-1,int(x2*result.width)),min(result.height-1,int(y2*result.height)))
        draw.rectangle(coords,fill=(12,16,22));boxes.append(coords)
    # Pixel readback verifies covers, not completeness of detection.
    for b in boxes:
        if result.crop(b).convert('RGB').getextrema()!=((12,12),(16,16),(22,22)):raise ValueError('REDACTION_PIXEL_CHECK_FAILED')
    return result,{'status':'PASS','covered_regions':boxes,'automatic_detection_verified':False}
