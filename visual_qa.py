"""Fixture-aware image QA: explicit text bounds and known debug/caption regions."""
from PIL import Image
from evidence_ledger import PLACEHOLDERS

def intersects(a,b):return max(a[0],b[0])<min(a[2],b[2]) and max(a[1],b[1])<min(a[3],b[3])

def check_graphic(path,metadata,*,debug_roi=None,caption_roi=None):
    issues=[]
    with Image.open(path) as image:
        if list(image.size)!=metadata['dimensions']:issues.append('NATIVE_DIMENSION_MISMATCH')
        zone=metadata['safe_zone']
        for box in metadata.get('text_boxes',[]):
            if box[0]<zone[0] or box[1]<zone[1] or box[2]>zone[2] or box[3]>zone[3]:issues.append('TEXT_OUTSIDE_SAFE_ZONE')
            if caption_roi and intersects(box,caption_roi):issues.append('CAPTION_TEXT_COLLISION')
        if debug_roi:
            pixels=image.convert('RGB').crop(tuple(debug_roi)).getdata()
            if any(g>245 and r<10 and b<10 for r,g,b in pixels):issues.append('DEBUG_GREEN_IN_KNOWN_ROI')
    for label in metadata.get('text_tokens',[]):
        if str(label).strip().casefold() in PLACEHOLDERS:issues.append('PLACEHOLDER_IN_CARD_REGION')
    return {'status':'HOLD' if issues else 'VERIFIED_OFFLINE','issues':sorted(set(issues)),
            'ocr_status':'NEEDS_REVIEW','caption_detector_claimed_perfect':False}
