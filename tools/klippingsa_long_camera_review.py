"""Extract actual long-edit camera-window evidence, entirely onto D:."""
from pathlib import Path
import json
from PIL import Image, ImageDraw
from klippingsa_fresh_story_assets import Storage, frame, sha


def main():
    storage=Storage().configure_environment()
    specs=[('response','downloads/U2dDsitP-bo_840_950.mp4',
            [63.5,66,69.1,75.1,77.6,80.1,85.5,87.5,90.5]),
           ('position','downloads/U2dDsitP-bo_2038_2060.mp4',
            [6.8,8.5,10.2,15.8,18.5,21.6])]
    roi=[192,36,896,504]
    pairs=[];records=[]
    for label,source,times in specs:
        source=storage.input(source)
        for t in times:
            path=frame(storage,source,t,f'long_camera_{label}_{t:.2f}')
            original=Image.open(path).convert('RGB')
            if original.size!=(1280,720):
                raise ValueError('Reviewed ROI requires actual 1280x720 media')
            close=original.crop((roi[0],roi[1],roi[0]+roi[2],roi[1]+roi[3]))
            pair=Image.new('RGB',(640,206),'#0D1420')
            pair.paste(original.resize((320,180)),(0,26))
            pair.paste(close.resize((320,180)),(320,26))
            ImageDraw.Draw(pair).text((8,6),f'{label} source-local {t:.2f}s: wide | reviewed close',fill='white')
            pairs.append(pair)
            records.append({'source':str(source),'source_sha256':sha(source),
                            'source_time':t,'frame_path':str(path),'frame_sha256':sha(path)})
    contact=Image.new('RGB',(1280,206*((len(pairs)+1)//2)),'#0D1420')
    for index,pair in enumerate(pairs):
        contact.paste(pair,((index%2)*640,(index//2)*206))
    target=storage.output('reports/long_camera_window_review.jpg')
    contact.save(target,quality=92)
    evidence={'path':str(target),'sha256':sha(target),'crop_pixels':roi,
              'method':'Actual FFmpeg source-window frames; wide beside static 16:9 close',
              'frames':records,'review_status':'PENDING_VISUAL_REVIEW'}
    storage.output('research/long_camera_window_review.json').write_text(json.dumps(evidence,indent=2),encoding='utf-8')
    print(json.dumps({'contact':str(target),'sha256':evidence['sha256'],'frame_count':len(records)}))


if __name__=='__main__':
    main()
