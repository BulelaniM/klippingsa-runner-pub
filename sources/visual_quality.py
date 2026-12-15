"""Measure real-media coverage from actual rendered shot receipts."""
import json,subprocess

def timeline_gate(directory,spec,seconds):
    expected=sum(i.get('k')=='voiceover' for i in spec['items'])
    records=[json.loads(p.read_text(encoding='utf-8')) for p in directory.glob('*.visuals.json')]
    if len(records)!=expected:raise ValueError('ACTUAL_VISUAL_TIMELINE_RECEIPTS_REQUIRED')
    total_parts=0
    for path in directory.glob('*.mp4'):
        r=subprocess.run(['ffprobe','-v','error','-show_entries','format=duration','-of','default=nw=1:nk=1',str(path)],capture_output=True,text=True,check=True,timeout=15)
        total_parts+=float(r.stdout)
    real=sum(r['real_seconds'] for r in records)
    diagram=sum(r.get('diagram_seconds',0) for r in records)
    photos=sum(r.get('photo_seconds',0) for r in records)
    footage=sum(r.get('footage_seconds',0) for r in records)
    substantive=real+diagram
    novel_diagrams=sum(1 for r in records for shot in r.get('shots',[]) if shot.get('visual_category')=='reviewed_diagram')
    # Charge every transition overlap against real footage conservatively.
    transition=max(0,total_parts-seconds)
    real=max(0,real-transition)
    substantive=max(0,substantive-transition)
    ratio=real/max(.001,seconds)
    substantive_ratio=substantive/max(.001,seconds)
    diagram_ratio=diagram/max(.001,seconds)
    requested_real=float(spec.get('minimum_real_visual_ratio') or 0.70)
    requested_substantive=float(spec.get('minimum_substantive_visual_ratio') or 0)
    accepted=(ratio>=requested_real and (not requested_substantive or substantive_ratio>=requested_substantive))
    result={'status':'PASS' if accepted else 'HOLD','real_media_seconds_conservative':real,'final_seconds':seconds,
        'real_media_ratio':ratio,'diagram_seconds':diagram,'diagram_ratio':diagram_ratio,'photo_seconds':photos,'footage_seconds':footage,
        'substantive_visual_seconds_conservative':substantive,'substantive_visual_ratio':substantive_ratio,
        'minimum_ratio':requested_real,'minimum_substantive_ratio':requested_substantive,
        'text_and_branding_ratio_upper_bound':max(0,1-substantive_ratio),'reviewed_diagram_shots':novel_diagrams,
        'receipts':records}
    if ratio<requested_real:raise ValueError('REAL_VISUAL_TIMELINE_BELOW_70_PERCENT' if requested_real>=.70 else 'REAL_VISUAL_TIMELINE_BELOW_REQUIRED_MINIMUM')
    if requested_substantive and substantive_ratio<requested_substantive:raise ValueError('SUBSTANTIVE_VISUAL_TIMELINE_BELOW_MINIMUM')
    return result
