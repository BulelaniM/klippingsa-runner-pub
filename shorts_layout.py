"""Conservative native portrait layouts using distinct verified source regions."""
from newsroom.common import finite

def select(panels,source_size,*,enabled=False,active_speaker=None,caption_burnin=None):
    if not enabled:return {'layout':'legacy','panels':[]}
    sw,sh=source_size;finite(sw,1,20000);finite(sh,1,20000)
    good=[];seen=set()
    for p in panels:
        if p.get('useful') is not True or p.get('confidence',0)<.8:continue
        x,y,w,h=p['rect']
        if not all(isinstance(v,(int,float)) for v in (x,y,w,h)) or x<0 or y<0 or w<=0 or h<=0 or x+w>sw or y+h>sh:continue
        key=(p.get('source_id','source'),tuple(p['rect']))
        if key in seen:continue
        if any(p.get('source_id','source')==q.get('source_id','source') and _overlap(p['rect'],q['rect'])>.5 for q in good):continue
        seen.add(key);good.append(dict(p))
    speaker=next((p for p in good if p.get('panel_id')==active_speaker and p.get('active_speaker_verified') is True),None)
    if speaker and not caption_burnin:return {'layout':'speaker_close_crop','panels':[speaker],'active_speaker_verified':True}
    if caption_burnin is not False or not good:return {'layout':'blurred_letterbox','panels':[],'caption_detection':'NEEDS_REVIEW' if caption_burnin is None else 'reported_burnin'}
    chosen=good[:3]
    if len(chosen)==1:return {'layout':'blurred_letterbox','panels':[],'active_speaker_verified':False}
    return {'layout':'three_panel_stack' if len(chosen)==3 else 'two_panel','panels':chosen,'active_speaker_verified':False}

def _overlap(a,b):
    ax,ay,aw,ah=a;bx,by,bw,bh=b
    return max(0,min(ax+aw,bx+bw)-max(ax,bx))*max(0,min(ay+ah,by+bh)-max(ay,by))/min(aw*ah,bw*bh)

def geometry(count,width=1080,height=1920,gutter=12):
    if count not in {1,2,3}:raise ValueError('PANEL_COUNT_INVALID')
    panel_h=((height-gutter*(count-1))//count)//2*2
    return [{'x':0,'y':i*(panel_h+gutter),'width':width,'height':panel_h} for i in range(count)]

def filtergraph(plan,width=1080,height=1920):
    if plan['layout']=='legacy':return None
    panels=plan['panels']
    if not panels:
        return f'[0:v]split=2[b][f];[b]scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},boxblur=20:2[bg];[f]scale={width}:{height}:force_original_aspect_ratio=decrease[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[fgout]'
    boxes=geometry(len(panels),width,height);graph=[f'color=c=0x101318:s={width}x{height}:r=30[canvas]',f'[0:v]split={len(panels)}'+''.join(f'[p{i}]' for i in range(len(panels)))] if len(panels)>1 else [f'color=c=0x101318:s={width}x{height}:r=30[canvas]','[0:v]null[p0]']
    for i,(panel,box) in enumerate(zip(panels,boxes)):
        x,y,w,h=[round(v)//2*2 for v in panel['rect']]
        graph.append(f'[p{i}]crop={w}:{h}:{x}:{y},scale={box["width"]}:{box["height"]}:force_original_aspect_ratio=decrease,pad={box["width"]}:{box["height"]}:(ow-iw)/2:(oh-ih)/2:color=0x101318,setsar=1[t{i}]')
        graph.append(f'[{"canvas" if i==0 else "c"+str(i-1)}][t{i}]overlay={box["x"]}:{box["y"]}:shortest=1[c{i}]')
    graph.append(f'[c{len(panels)-1}]null[fgout]')
    return ';'.join(graph)
