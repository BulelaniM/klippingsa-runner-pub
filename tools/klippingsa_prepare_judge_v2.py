"""Prepare an isolated, unpublished 1080p editorial revision; preserve v1."""
from __future__ import annotations
import copy
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = Path('D:/SA_Viral_Bot/KlippingSA/story_first_refresh_20261117')


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--revision',choices=('judge_v2','judge_v2_r2'),default='judge_v2')
    args=parser.parse_args()
    original=read(DATA / 'research/story_manifest.json')
    manifest = copy.deepcopy(original)
    manifest.update(channel='klippingsa', revision=args.revision, draft_status='UNPUBLISHED_REVIEW_DRAFT')
    review_path = DATA / 'research/judge_v2_visual_review.json'
    review = read(review_path)
    if review['status'] != 'APPROVED_SAFE_SAMPLES':
        raise ValueError('Sampled layout review is required')
    native_review_path=DATA/'research/judge_v2_native_camera_review.json'
    native_review=read(native_review_path)
    if native_review.get('status')!='APPROVED_SAMPLED_GEOMETRY_ONLY':
        raise ValueError('Native camera crop sample review is required')
    combined_path=DATA/'profiles'/args.revision/'visual_review.json'
    combined_path.parent.mkdir(parents=True,exist_ok=True)
    combined_path.write_text(json.dumps({'scope':'Sampled geometry only; full audiovisual approval pending',
        'layouts':{'path':str(review_path),'sha256':sha(review_path),'review':review},
        'native_camera':{'path':str(native_review_path),'sha256':sha(native_review_path),'review':native_review}},indent=2),encoding='utf-8')
    review_path=combined_path
    evidence = {'path': str(review_path), 'sha256': sha(review_path), 'method': 'Sampled source crop and layout review only'}
    assets = {a['id']: a for a in review['assets']}
    replacements = {}
    for index, source in enumerate(manifest['sources']):
        if source['source_id'].startswith('U2dDsitP-bo_'):
            new = read(DATA / ('research/' + source['source_id'] + '_native1080_source.json'))
            replacements[source['source_id']] = new['source_id']
            manifest['sources'][index] = new
    sources = {s['source_id']: s for s in manifest['sources']}
    from cut_scorer import snap_cut

    def bind(seg, start=None, end=None):
        seg['source_id'] = replacements.get(seg['source_id'], seg['source_id'])
        source = sources[seg['source_id']]
        if start is not None:
            seg.update(source_start=start, sentence_start=start)
        if end is not None:
            seg.update(source_end=end, sentence_end=end)
        transcript = read(source['transcript']['path'])
        words = transcript.get('words') or [w for s in transcript.get('segments', []) for w in s.get('words', [])]
        words = [dict(w, text=str(w.get('word', w.get('text', '')))) for w in words
                 if float(w['end']) > seg['source_start'] and float(w['start']) < seg['source_end']]
        seg['cut_words'] = words
        seg['cut_diagnostics'] = snap_cut(words, [], seg['source_start'], seg['source_end'], start_preroll=0, end_postroll=0)
        for key in ('visual_layout', 'reviewed_camera_plan', 'render_source_start', 'render_source_end'):
            seg.pop(key, None)
        return source

    def layout(seg, asset_id, shots=None, physical_end=None):
        a = assets[asset_id]
        source = sources[seg['source_id']]
        panel = dict(enabled=True, mode='commentary_card', background_path=a['path'],
                     background_sha256=a['sha256'], source_sha256=source['sha256'],
                     reviewer='Sampled crop review; full final audiovisual review pending', visual_evidence=evidence,
                     layout_rects={'source_rect': a['source_rect'], 'content_rect': a['content_rect']})
        if shots:
            panel['source_crop_plan'] = dict(enabled=True, source_sha256=source['sha256'],
                source_dimensions=[1080, 1920] if seg['source_id']=='RjawHS6bJ7I' else [1920, 1080],
                reviewer=panel['reviewer'], reviewed_source_start=seg['source_start'],
                reviewed_source_end=physical_end or seg['source_end'], top_label='', shots=shots)
        seg.update(visual_layout=panel, suppress_display_label=True, caption_anchor=[752,958])

    long, short = [next(p for p in manifest['projects'] if p['kind']==kind) for kind in ('long','short')]
    long['segments'] = [s for s in long['segments'] if s['id'] not in ('CALL-BEEF-CONTEXT','CALL-LATER-ANSWER-OPENING')]
    for project in (long, short):
        project.update(channel='klippingsa', caption_profile={'channel':'klippingsa','font_size':54 if project['kind']=='long' else 72})
    def shot(start, end, roi):
        return {'start':start,'end':end,'crop_pixels':roi}
    single, top, middle = [0,480,1056,594], [0,0,1056,594], [0,640,1056,594]
    for seg in long['segments']:
        sid=seg['id']
        bind(seg, end=29.30 if sid=='CALL-HOOK-BEEFING-ALONE' else None)
        duration=seg['source_end']-seg['source_start']
        if sid=='CALL-HOOK-BEEFING-ALONE':
            layout(seg,'call_hook',[shot(0,1.98,single),shot(1.98,duration,top)])
            seg['emphasis_quotes']=['This guy is beefing alone.']
        elif sid=='CALL-CONTEXT-NARRATION':
            layout(seg,'call_context',[shot(0,8.288,single)],physical_end=.68+8.288)
        elif sid=='CALL-EARLIER-DENIAL':
            layout(seg,'call_earlier',[shot(0,duration,single)])
            seg['emphasis_quotes']=['Not one.']
        elif seg['source_id']=='RjawHS6bJ7I':
            layout(seg,'call_question',[shot(0,duration,middle)])
        elif seg.get('narration_path'):
            layout(seg,'lp_bridge',[shot(0,6.5,[0,0,1920,1080]),shot(6.5,13,[288,54,1344,756]),
                shot(13,19.544,[0,0,1920,1080])],physical_end=seg['source_start']+19.544)
        else:
            old=next((s for s in original['projects'][0]['segments'] if s['id']==sid),{})
            old_plan=old.get('reviewed_camera_plan')
            shots=None
            if old_plan:
                shots=[dict(start=s['start'],end=s['end'],crop_pixels=[int(v*1.5) for v in s['crop_pixels']]) for s in old_plan['shots']]
            layout(seg,'lp_position' if 'POSITION' in sid else 'lp_response',shots)
            if 'DENIAL' in sid:
                seg['emphasis_quotes']=['never ever']
            if 'POSITION' in sid:
                seg['emphasis_quotes']=['I do not want to partake in any of it.']
    seg=short['segments'][0]
    bind(seg,start=13.94,end=29.30)
    seg.update(display_label='THE CALL ABOUT NOTA',editorial_note='One intact source passage, no internal audio cuts; opening voice identity unverified.')
    short['title']='“This guy is beefing alone” — the Music Pulse call'
    short['reviewed_camera_plan'].update(reviewed_source_start=13.94,reviewed_source_end=29.30)
    edges=[0,1.98,3.98,5.98,7.98,9.98,11.98,13.98,15.36]
    short['reviewed_camera_plan']['shots']=[shot(a,b,[0,0,1080,1920] if i%2==0 else [300,0,360,640]) for i,(a,b) in enumerate(zip(edges,edges[1:]))]
    profile=DATA/'profiles'/args.revision
    profile.mkdir(parents=True,exist_ok=True)
    manifest_path=profile/'story_manifest.json'
    manifest_path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    config=read(ROOT/'config/klippingsa_story_first.json')
    config.update(enabled=False,research_manifest=str(manifest_path),output_root=str(DATA/'renders'/args.revision))
    config['render'].update(long_width=1920,long_height=1080,short_width=1080,short_height=1920)
    config_path=profile/'config.json'
    config_path.write_text(json.dumps(config,indent=2),encoding='utf-8')
    print(json.dumps({'manifest':str(manifest_path),'config':str(config_path),'publishing':False}))


if __name__=='__main__':
    import sys
    sys.path.insert(0,str(ROOT))
    main()
