"""Freeze telemetry-derived channel style cartridges from real control MP4 files.
No AI hallucinations: unknown transcript and storytelling dimensions remain unverified.
"""
from __future__ import annotations
import argparse, json, math, statistics, sys
from pathlib import Path

CHANNELS = ('klippingsa','cold_joburg','paper_trail')
METRICS = [('scene','median_shot_seconds'),('scene','cuts_per_minute'),('loudness','integrated_lufs'),('visual','luma_mean'),('visual','luma_std'),('visual','edge_strength'),('visual','bottom_edge_density')]
INTENT = {
 'klippingsa': 'South African viral culture: immediate verifiable raw cold-open hook; alternate factual narration and rights-cleared direct speech; avoid duplicated footage and unrelated images.',
 'cold_joburg': 'Johannesburg history and true crime: careful sourcing, lower-key textures, restrained chapter/title packaging, respect for victims and uncertainty; no manufactured tension.',
 'paper_trail': 'South African investigative journalism: claim -> timestamped primary source -> contextual explanation -> accountable conclusion; correct citations and right of reply.',
}

def median_features(references):
    features={}
    for k1,k2 in METRICS:
        vals=[ref.get(k1,{}).get(k2) for ref in references]
        vals=[float(v) for v in vals if isinstance(v,(int,float)) and math.isfinite(float(v))]
        if vals:
            features[k1+'.'+k2]={'median_observed':round(statistics.median(vals),4), 'min_observed':round(min(vals),4), 'max_observed':round(max(vals),4),'sample_count':len(vals)}
    return features

def calibrate(root, channel):
    target=root/'styles'/channel
    fp=target/'control_fingerprint.json'
    if not fp.is_file():
        print('CARTRIDGE_'+channel.upper()+'=HOLD_MISSING_CONTROL_FINGERPRINT'); return False
    raw=json.loads(fp.read_text(encoding='utf-8-sig'))
    refs=raw.get('references') or []
    if not refs:
        print('CARTRIDGE_'+channel.upper()+'=HOLD_NO_OBSERVED_VIDEO'); return False
    observed=median_features(refs)
    status='MEASURED_DRAFT' if raw.get('status')=='CONTROL_MEASURED' else 'PARTIAL_CONTROL_DRAFT'
    payload={'channel':channel,'status':status,'provenance':'ACTUAL_CONTROL_VIDEO_TELEMETRY','controls':[{'id':r.get('source_id'),'sha256':r.get('sha256'),'duration_seconds':r.get('duration_seconds')} for r in refs],
        'observed':observed,'policy':{'max_source_window_reuse':1,'verified_soundbites_only':True,'no_automatic_watermark_removal':True, 'no_unreviewed_qr_masks':True,'no_unverified_captions':True},
        'notes':'Reference metrics describe controls; they do not establish creator quality or imply permission to reuse source media.'}
    (target/'edl_profile.json').write_text(json.dumps(payload,indent=2)+'\n',encoding='utf-8')
    (target/'qa_rubric.json').write_text(json.dumps({'channel':channel,'status':'DRAFT_NOT_HUMAN_APPROVED','measured_control_features':observed,
           'candidate_numeric_parity_threshold':.85,'numeric_score_is_not_visual_semantic_approval':True,
           'requires':['distinct_source_intervals','caption_visual_review','voice_and_soundbite_review','source_rights','independent_editorial_judge','owner_approval']}, indent=2)+'\n',encoding='utf-8')
    (target/'ffmpeg_preset.json').write_text(json.dumps({'channel':channel,'compositor':'tools/broadcast_compositor.py','resolution':[1920,1080],
           'encoder':'libx264','requires_approved_edl':True,'grading_intent':'cold_contrast' if channel=='cold_joburg' else 'neutral_high_clarity'},indent=2)+'\n',encoding='utf-8')
    (target/'writer_prompt.md').write_text('# '+channel+'\n\n'+INTENT[channel]+'\n\n'
           'Use verifiable transcripts. Cite primary evidence and preserve source attribution. Never copy control-video scripts or graphic identity. '
           'The video benchmarks are editing references only. No unsupported allegations.\n',encoding='utf-8')
    (target/'few_shot_examples.json').write_text(json.dumps({'status':'HOLD_NO_LICENSED_EDITORIAL_EXAMPLES_SUPPLIED','examples':[],
        'note':'Examples must be original, sourced, and reviewed, not copied from control videos.'},indent=2)+'\n',encoding='utf-8')
    print('CARTRIDGE_'+channel.upper()+'='+status+' controls='+str(len(refs)))
    return status=='MEASURED_DRAFT'

def main():
    p=argparse.ArgumentParser();p.add_argument('--dev-root',type=Path,required=True);p.add_argument('--channel',choices=CHANNELS);p.add_argument('--self-test',action='store_true')
    a=p.parse_args()
    if a.self_test:
        assert median_features([{'scene':{'cuts_per_minute':10}},{'scene':{'cuts_per_minute':20}}])['scene.cuts_per_minute']['median_observed']==15
        print('STYLE_CALIBRATOR_SELFTEST=PASS');return 0
    root=a.dev_root.resolve(strict=True)
    results=[calibrate(root, ch) for ch in ([a.channel] if a.channel else CHANNELS)]
    print('HOUR2_CARTRIDGES='+('PASS_MEASURED_DRAFTS' if all(results) else 'HOLD_PARTIAL_OR_MISSING_CONTROLS'))
    return 0 if all(results) else 3
if __name__=='__main__': sys.exit(main())
