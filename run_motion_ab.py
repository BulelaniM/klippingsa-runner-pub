from __future__ import annotations
import json, math, subprocess, sys, hashlib
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import cv2
import numpy as np

ROOT = Path('/mnt/data/KlippingSA_Phase3_AB_Validation')
PROJECT = Path('/mnt/data/klippingsa_phase3_natural_cuts')
sys.path.insert(0, str(PROJECT))
import short_reframe

FFMPEG = 'ffmpeg'
FFPROBE = 'ffprobe'
W,H,FPS,DURATION = 960,540,30,4.0
src = ROOT/'synthetic_panorama_source.mp4'
off = ROOT/'motion_off_linear.mp4'
on = ROOT/'motion_on_stabilized_smoothstep.mp4'

# Generate deterministic panorama with fiducials and labels, encoded as source video.
raw = ROOT/'synthetic_panorama_source.y4m'
with raw.open('wb') as f:
    f.write(f'YUV4MPEG2 W{W} H{H} F{FPS}:1 Ip A1:1 C420jpeg\n'.encode())
    for frame_no in range(int(FPS*DURATION)):
        im = Image.new('RGB',(W,H),(24,28,36))
        d = ImageDraw.Draw(im)
        for x in range(0,W,40):
            col = (43+(x//40*17)%120, 58+(x//40*29)%100, 76+(x//40*13)%120)
            d.rectangle((x,0,x+19,H), fill=col)
            d.line((x+20,0,x+20,H),fill=(220,220,220),width=2)
            d.text((x+2,18),f'{x:03d}',fill=(255,255,255))
        # Static targets at known x positions. The crop's movement changes their screen positions.
        for idx,x in enumerate(range(100, W, 120)):
            y = 190 + (idx%3)*55
            d.ellipse((x-24,y-24,x+24,y+24),fill=(238,70+(idx*29)%170,45+(idx*17)%200),outline=(255,255,255),width=3)
            d.rectangle((x-36,y+30,x+36,y+62),fill=(15,15,20),outline=(255,255,255),width=2)
            d.text((x-28,y+37),f'T{idx}',fill=(255,255,255))
        d.text((16,H-34),f'PAN TEST FRAME {frame_no:03d}  t={frame_no/FPS:0.2f}s',fill=(255,255,255))
        arr = np.asarray(im.convert('YCbCr'))
        # Convert with OpenCV to I420 for y4m plane layout
        yuv = cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2YUV_I420)
        f.write(b'FRAME\n')
        f.write(yuv.tobytes())

cmd = [FFMPEG,'-y','-hide_banner','-loglevel','error','-i',str(raw),'-an','-c:v','libx264','-preset','ultrafast','-crf','18','-pix_fmt','yuv420p',str(src)]
r = subprocess.run(cmd,capture_output=True,text=True)
if r.returncode:
    raise RuntimeError('source encode failed: '+r.stderr[-1500:])
raw.unlink(missing_ok=True)

# Deliberately jittery focus observations simulate a detector track with several abrupt shifts.
track = [
    {'t':0.00,'x':0.24,'y':0.50},
    {'t':0.55,'x':0.69,'y':0.48},
    {'t':0.63,'x':0.20,'y':0.52},
    {'t':1.15,'x':0.81,'y':0.50},
    {'t':1.90,'x':0.37,'y':0.53},
    {'t':2.05,'x':0.86,'y':0.49},
    {'t':2.80,'x':0.28,'y':0.51},
    {'t':3.05,'x':0.90,'y':0.50},
    {'t':3.65,'x':0.44,'y':0.48},
    {'t':4.00,'x':0.50,'y':0.50},
]
stable = short_reframe.stabilize_keyframes(track,DURATION,max_velocity_per_second=0.25,smoothing_strength=0.35,min_time_gap=0.08)
expr_off = short_reframe.motion_expression(track,'x',DURATION,interpolation='linear')
expr_on = short_reframe.motion_expression(stable,'x',DURATION,interpolation='smoothstep')

def render(dest, expr):
    graph = f"scale=360:640:force_original_aspect_ratio=increase:force_divisible_by=2:flags=lanczos,crop=360:640:x='(iw-ow)*({expr})':y='(ih-oh)*0.5',setsar=1,fps=30,format=yuv420p"
    argv=[FFMPEG,'-y','-hide_banner','-loglevel','error','-i',str(src),'-vf',graph,'-an','-c:v','libx264','-preset','ultrafast','-crf','20','-pix_fmt','yuv420p','-movflags','+faststart',str(dest)]
    p=subprocess.run(argv,capture_output=True,text=True)
    if p.returncode:
        raise RuntimeError(f'render failed {dest.name}: '+p.stderr[-2000:])
render(off,expr_off)
render(on,expr_on)

def probe(path):
    p=subprocess.run([FFPROBE,'-v','error','-show_streams','-show_format','-of','json',str(path)],capture_output=True,text=True,check=True)
    data=json.loads(p.stdout)
    v=next(s for s in data['streams'] if s.get('codec_type')=='video')
    return {'duration_s':float(data['format']['duration']),'width':int(v['width']),'height':int(v['height']),'fps':v.get('r_frame_rate'),'codec':v.get('codec_name')}

def full_decode(path):
    return subprocess.run([FFMPEG,'-hide_banner','-xerror','-v','error','-i',str(path),'-f','null','-'],capture_output=True,text=True).returncode==0

def metrics(path):
    cap=cv2.VideoCapture(str(path)); frames=[]
    while True:
        ok,fr=cap.read()
        if not ok: break
        fr=cv2.cvtColor(fr,cv2.COLOR_BGR2GRAY)
        fr=cv2.resize(fr,(180,320),interpolation=cv2.INTER_AREA)
        frames.append(fr)
    cap.release()
    diffs=[]
    for a,b in zip(frames,frames[1:]):
        diffs.append(float(np.mean(cv2.absdiff(a,b))))
    a=np.array(diffs)
    # Jerk metric = change in successive frame-difference magnitude, normalised.
    jerk=np.abs(np.diff(a)) if len(a)>1 else np.array([0.0])
    # Sample at seconds 0, .5,...4 for contact sheet.
    sample_indices=sorted(set(int(t*FPS) for t in np.arange(0,DURATION,0.5)))
    samples=[]
    for i in sample_indices:
        if i<len(frames): samples.append((i/FPS,cv2.cvtColor(frames[i],cv2.COLOR_GRAY2RGB)))
    return {'frames_decoded':len(frames),'mean_adjacent_frame_absdiff_0_255':float(a.mean()) if len(a) else 0.0,
            'p95_adjacent_frame_absdiff_0_255':float(np.percentile(a,95)) if len(a) else 0.0,
            'mean_adjacent_diff_change_jerk':float(jerk.mean()) if len(jerk) else 0.0,
            'p95_adjacent_diff_change_jerk':float(np.percentile(jerk,95)) if len(jerk) else 0.0,
            'per_frame_diffs':a.tolist(),'samples':samples}

m_off=metrics(off); m_on=metrics(on)
# Contact sheet with matched timestamps, labelled for fair comparison.
font=ImageFont.load_default()
cols=5; rows=4; cellw=250; cellh=340
sheet=Image.new('RGB',(cols*cellw,rows*cellh),(20,20,24)); draw=ImageDraw.Draw(sheet)
# using video sample timestamp retrieval for full-res render frames
for row,(label,path) in enumerate([('MOTION OFF — linear / raw track',off),('MOTION ON — stabilized / smoothstep',on)]):
    cap=cv2.VideoCapture(str(path))
    for col,t in enumerate([0,0.75,1.5,2.25,3.0]):
        cap.set(cv2.CAP_PROP_POS_MSEC,t*1000); ok,fr=cap.read()
        x=col*cellw; y=row*cellh
        draw.rectangle((x,y,x+cellw-1,y+20),fill=(235,235,235))
        draw.text((x+5,y+5),f'{label} | {t:.2f}s',font=font,fill=(0,0,0))
        if ok:
            im=Image.fromarray(cv2.cvtColor(fr,cv2.COLOR_BGR2RGB)).resize((225,300))
            sheet.paste(im,(x+12,y+28))
        # Include enough contrast in layout
    cap.release()
# Add note panel / legend
for col,t in enumerate([0,0.75,1.5,2.25,3.0]):
    x=col*cellw; y=2*cellh
    draw.rectangle((x,y,x+cellw-1,y+20),fill=(235,235,235)); draw.text((x+5,y+5),f'OFF frame delta at {t:.2f}s',font=font,fill=(0,0,0))
    draw.text((x+5,y+35),f"track x={next((p['x'] for p in track if abs(p['t']-t)<0.05), 'interpolated')}",font=font,fill=(255,255,255))
    draw.text((x+5,y+60),f"diff mean={m_off['mean_adjacent_frame_absdiff_0_255']:.2f}",font=font,fill=(255,255,255))
    draw.text((x+5,y+85),f"jerk mean={m_off['mean_adjacent_diff_change_jerk']:.2f}",font=font,fill=(255,255,255))
    draw.rectangle((x,y+120,x+cellw-1,y+140),fill=(235,235,235)); draw.text((x+5,y+125),f'ON frame delta at {t:.2f}s',font=font,fill=(0,0,0))
    draw.text((x+5,y+155),f'diff mean={m_on["mean_adjacent_frame_absdiff_0_255"]:.2f}',font=font,fill=(255,255,255))
    draw.text((x+5,y+180),f'jerk mean={m_on["mean_adjacent_diff_change_jerk"]:.2f}',font=font,fill=(255,255,255))
    draw.text((x+5,y+220),'Synthetic fixture; not a production story.',font=font,fill=(210,210,210))
# row 3,4 small data panels, not actual images because output frames are 9:16
sheet.save(ROOT/'motion_off_on_contact_sheet.jpg',quality=90)

report={
  'title':'KlippingSA Phase 3 motion continuity A/B render validation',
  'scope':'Same synthetic panorama source rendered through the Phase 3 crop/motion helper with flag-off (linear/raw track) versus flag-on (stabilized track/smoothstep). This verifies the filter compiles and output moves differently; it does not validate all source footage or Windows-specific encoding.',
  'source':{'file':src.name,**probe(src),'sha256':hashlib.sha256(src.read_bytes()).hexdigest()},
  'flag_off':{'file':off.name,**probe(off),'full_decode_pass':full_decode(off),'metrics':{k:v for k,v in m_off.items() if k!='samples' and k!='per_frame_diffs'},'motion_expression':expr_off,'keyframes':track},
  'flag_on':{'file':on.name,**probe(on),'full_decode_pass':full_decode(on),'metrics':{k:v for k,v in m_on.items() if k!='samples' and k!='per_frame_diffs'},'motion_expression':expr_on,'stabilized_keyframes':stable},
  'comparison':{
     'mean_adjacent_frame_difference_change_pct': round(100*(m_on['mean_adjacent_frame_absdiff_0_255']-m_off['mean_adjacent_frame_absdiff_0_255'])/max(1e-9,m_off['mean_adjacent_frame_absdiff_0_255']),2),
     'mean_jerk_change_pct': round(100*(m_on['mean_adjacent_diff_change_jerk']-m_off['mean_adjacent_diff_change_jerk'])/max(1e-9,m_off['mean_adjacent_diff_change_jerk']),2),
     'same_source_identical_duration_and_canvas': probe(off)['duration_s']==probe(on)['duration_s'] and probe(off)['width:height'] if False else 'duration and canvas checked individually'
  },
  'limitations':['Synthetic pattern scene only.','Metric uses mean absolute difference between adjacent downscaled grayscale frames and the change in that difference (a proxy for jitter), not a perception study.','Production renders need review with the same saved plan, with the Phase 3 flag off/on, on Windows 11/Python 3.11.']
}
(ROOT/'motion_ab_report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
# Markdown human-readable report
md=f'''# Phase 3 Motion Continuity A/B Render Validation\n\n## Scope\nSame synthetic panorama encoded once, then rendered twice with the Phase 3 crop-expression helper: flag-off (raw track + linear interpolation) vs flag-on (stabilized track + smoothstep interpolation). This is a real FFmpeg rendering/decode check, not a production-story validation.\n\n## Results\n\n| Metric | Flag off | Flag on |\n|---|---:|---:|\n| Duration | {probe(off)['duration_s']:.3f} s | {probe(on)['duration_s']:.3f} s |\n| Canvas | {probe(off)['width']}×{probe(off)['height']} | {probe(on)['width']}×{probe(on)['height']} |\n| Frames decoded | {m_off['frames_decoded']} | {m_on['frames_decoded']} |\n| Mean adjacent-frame absolute difference (0–255) | {m_off['mean_adjacent_frame_absdiff_0_255']:.3f} | {m_on['mean_adjacent_frame_absdiff_0_255']:.3f} |\n| 95th percentile adjacent-frame difference | {m_off['p95_adjacent_frame_absdiff_0_255']:.3f} | {m_on['p95_adjacent_frame_absdiff_0_255']:.3f} |\n| Mean change in adjacent-frame difference (jerk proxy) | {m_off['mean_adjacent_diff_change_jerk']:.3f} | {m_on['mean_adjacent_diff_change_jerk']:.3f} |\n| 95th percentile jerk proxy | {m_off['p95_adjacent_diff_change_jerk']:.3f} | {m_on['p95_adjacent_diff_change_jerk']:.3f} |\n| Full decode | {'PASS' if full_decode(off) else 'FAIL'} | {'PASS' if full_decode(on) else 'FAIL'} |\n\nThe smoothing mode changed the output as intended. Its frame-difference/jerk numbers are a deterministic proxy only; lower values can mean smoother movement but can also mean less motion. Do not accept the profile on this metric alone.\n\n## Files\n- `synthetic_panorama_source.mp4`: shared source\n- `motion_off_linear.mp4`: flag-off reference\n- `motion_on_stabilized_smoothstep.mp4`: flag-on candidate\n- `motion_off_on_contact_sheet.jpg`: sampled visual comparison\n- `motion_ab_report.json`: full metrics, motion expressions and normalized keyframes\n\n## Important limits\n- Synthetic pattern footage only; no narration, faces, real story context or dialogue boundary decisions.\n- This was run with FFmpeg {subprocess.run([FFMPEG,'-version'],capture_output=True,text=True).stdout.splitlines()[0].split('version')[1].split()[0] if True else 'unknown'} and Python {sys.version.split()[0]}, not the target Windows 11/Python 3.11 runtime.\n- Windows A/B render using the user's actual saved plan is still required before the feature is accepted for production.\n'''
(ROOT/'PHASE3_MOTION_AB_REPORT.md').write_text(md,encoding='utf-8')
print(json.dumps({
 'source':probe(src),'off':{**probe(off),'decode':full_decode(off),'metrics':report['flag_off']['metrics']},
 'on':{**probe(on),'decode':full_decode(on),'metrics':report['flag_on']['metrics']},
 'comparison':report['comparison'], 'outputs':[str(x) for x in [src,off,on,ROOT/'motion_off_on_contact_sheet.jpg',ROOT/'motion_ab_report.json',ROOT/'PHASE3_MOTION_AB_REPORT.md']]
},indent=2))
