"""Clone the reviewed edit with optional KlippingSA entertainment finishing."""
from pathlib import Path
import argparse
import copy
import hashlib
import json
import sys

DATA=Path('D:/SA_Viral_Bot/KlippingSA/story_first_refresh_20261117')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--revision',choices=('entertainment_v1','entertainment_v2','entertainment_v3'),default='entertainment_v3')
    args=parser.parse_args()
    read=lambda p:json.loads(p.read_text(encoding='utf-8'))
    profile=DATA/'profiles'/args.revision;profile.mkdir(parents=True,exist_ok=True)
    previous=DATA/'profiles/judge_v2_r2'
    manifest=copy.deepcopy(read(previous/'story_manifest.json'))
    manifest.update(revision=args.revision,channel='klippingsa')
    review_path=DATA/'research/entertainment_v1_visual_review.json'
    review=read(review_path);assets={a['id']:a for a in review['assets']}
    previous_review=previous/'visual_review.json'
    combined=profile/'visual_review.json'
    combined.write_text(json.dumps({'scope':'Sampled geometry and pop card preview; not full audiovisual certification',
        'updated_design':review,'prior_geometry':read(previous_review),
        'prior_geometry_sha256':hashlib.sha256(previous_review.read_bytes()).hexdigest()},indent=2),encoding='utf-8')
    evidence={'path':str(combined),'sha256':hashlib.sha256(combined.read_bytes()).hexdigest(),
              'method':'Same approved live geometry; updated pop card design; sampled preview only'}
    for project in manifest['projects']:
        if project['kind']!='long':continue
        for seg in project['segments']:
            layout=seg.get('visual_layout')
            if not layout:continue
            key=Path(layout['background_path']).stem
            asset=assets[key]
            layout.update(background_path=asset['path'],background_sha256=asset['sha256'],visual_evidence=evidence)
            if args.revision in ('entertainment_v2','entertainment_v3'):
                camera=layout.get('source_crop_plan') or {}
                if seg['id']=='LATER-RESPONSE-CLAIM':
                    camera['shots']=[{'start':0,'end':17.4,'crop_pixels':[0,0,1920,1080]},
                        {'start':17.4,'end':22.64,'crop_pixels':[288,54,1344,756]}]
                elif seg['id']=='LATER-PODCAST-POSITION':
                    camera['shots'][-2:]=[{'start':8.84,'end':20.3,'crop_pixels':[0,0,1920,1080]}]
                elif seg['id']=='LATER-RESPONSE-BRIDGE':
                    layout.pop('source_crop_plan',None)
                    review_file=DATA/'research/x_ltido_teaser_visual_review.json'
                    checked=read(review_file)
                    layout['supporting_video']={'enabled':True,'channel':'klippingsa','muted':True,
                        'path':checked['source_path'],'sha256':checked['source_sha256'],'source_url':checked['source_url'],
                        'source_start':0,'source_end':4,'output_start':8,
                        'caption':'EP49 teaser - @L_Tido - 11 Nov 2026',
                        'visual_evidence':{'path':str(review_file),'sha256':hashlib.sha256(review_file.read_bytes()).hexdigest()}}
        outro=read(DATA/'assets/entertainment_v1/outro/outro_manifest.json')
        project['long_finish']={'enabled':True,'channel':'klippingsa','path':outro['path'],'sha256':outro['sha256'],
            'chapter_transition_seconds':.12,'chapter_transition_at':[15.36,37.128,71.512,124.872],
            'asset_role':'CHANNEL_OUTRO_NOT_SOURCE_FOOTAGE','music_status':outro['audio_status'],
            'vocals_status':outro['vocals_status']}
        if args.revision=='entertainment_v3':
            sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
            from klippingsa_story_paths import Storage
            from tools.klippingsa_build_fresh_story import _narration
            source=read(DATA/'research/X_PULSE_CALL_2117637122693673082_source.json')
            manifest['sources'].append(source)
            selection=DATA/'research/extended_call_reply_selection.json'
            selected_evidence={'path':str(selection),'sha256':hashlib.sha256(selection.read_bytes()).hexdigest()}
            reply=copy.deepcopy(next(s for s in project['segments'] if s['id']=='CALL-DON-DESIGN-QUESTION'))
            template=assets['call_reply']
            reply.update(id='CALL-EXTENDED-REPLY',source_id=source['source_id'],evidence_ids=['CALL-EXTENDED-REPLY'],
                evidence_quote='Let the police and the law investigate',source_start=76.04,source_end=96.86,
                sentence_start=76.04,sentence_end=96.86,text='In the extended call excerpt, the caller recalls asking for a police investigation before people named anyone.',
                display_label='EXTENDED CALL REPLY',emphasis_quotes=['Let the police and the law investigate'],
                editorial_note='Newly found longer public call excerpt; source statement, not an independent finding. ASR word boundaries; listening approval pending.')
            for key in ('cut_words','cut_diagnostics'):reply.pop(key,None)
            reply['visual_layout']={'enabled':True,'mode':'commentary_card','background_path':template['path'],
                'background_sha256':template['sha256'],'source_sha256':source['sha256'],
                'reviewer':'Root inspected chief source framing and advertisement-mask samples',
                'visual_evidence':selected_evidence,'layout_rects':{'source_rect':template['source_rect'],'content_rect':template['content_rect']},
                'reviewed_advert_mask':{'enabled':True,'rect':[996,438,172,208],'visual_evidence':selected_evidence},
                'source_crop_plan':{'enabled':True,'source_sha256':source['sha256'],'source_dimensions':[1168,646],
                    'reviewer':'Root and chief sampled source review','reviewed_source_start':76.04,'reviewed_source_end':96.86,'top_label':'',
                    'shots':[{'start':0,'end':6.5,'crop_pixels':[10,0,1148,646]},
                        {'start':6.5,'end':13.5,'crop_pixels':[280,60,640,360]},
                        {'start':13.5,'end':20.82,'crop_pixels':[10,0,1148,646]}]}}
            idx=next(i for i,s in enumerate(project['segments']) if s['id']=='CALL-DON-DESIGN-QUESTION')
            project['segments'].insert(idx+1,reply)
            receipt=next((DATA/'audio/narration').glob('bridge_context_v3_*.edge.receipt.json'))
            voice=_narration(Storage(),receipt.name.removesuffix('.edge.receipt.json'),{})
            bridge=next(s for s in project['segments'] if s['id']=='LATER-RESPONSE-BRIDGE')
            bridge.update(voice,text=voice['narration_text'])
            bridge['visual_layout']['supporting_video']['output_start']=3
            timeline={};cursor=0
            for seg in project['segments']:
                timeline[seg['id']]=cursor
                if seg.get('narration_receipt_path'):
                    seconds=float(read(Path(seg['narration_receipt_path']))['duration_seconds'])+.2
                else:seconds=seg['source_end']-seg['source_start']
                cursor+=seconds
            project['long_finish']['chapter_transition_at']=[round(timeline['CALL-CONTEXT-NARRATION'],6),
                round(timeline['LATER-RESPONSE-CONTEXT'],6),round(timeline['LATER-RESPONSE-CLAIM'],6),round(cursor,6)]
            for section in manifest.get('script',{}).get('sections',[]):
                if 'LATER-RESPONSE-BRIDGE' in section.get('evidence_ids',[]):section['text']=voice['narration_text']
            manifest['script']['sections'].insert(3,{'beat_type':'receipt','text':reply['text'],'evidence_ids':['CALL-EXTENDED-REPLY']})
            manifest['script']['thesis']='The call question is followed by the newly found reply. The later New Gen denial concerns a separate claim.'
    manifest['supporting_receipts']={
        'channel':'klippingsa','policy':'SEARCH_REFERENCED_EVENT_OR_STATEMENT_BEFORE_USING_AS_RECEIPT',
        'required_platforms':['Google','TikTok','X/Twitter','Instagram'],
        'principal_first':'Identify the people, exact statement/event and date; check their original public posts before reposts. Save provenance and edit relevant retrieved media under the right spoken reference.',
        'requests':[{'claim_clip_id':'CALL-HOOK-BEEFING-ALONE','claim':'Two weeks ago this guy was praising me',
            'search_queries':['Nota praises L Tido Music Pulse October 2026','Nota L Tido two weeks ago praising'],
            'status':'UNVERIFIED_LEAD_DO_NOT_INSERT','required_match':['both named people','actual praise statement','event/date correspondence']},
            {'claim_clip_id':'CALL-DON-DESIGN-QUESTION','claim':'Don Design question',
            'status':'NO_VERIFIED_CROSS_REFERENCE','note':'An unrelated car, event or photo is not evidence of the allegation.'}],
        'placement':'Use short relevant cutaways under intact source audio; contextual subject images must be labelled as context.',
        'story_structure':'Start with the actual exchange; show prior event/statement when verified; close with response/current outcome. Never pad to length.'}
    target=profile/'story_manifest.json';target.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    config=read(previous/'config.json');config.update(enabled=False,research_manifest=str(target),output_root=str(DATA/'renders'/args.revision))
    (profile/'config.json').write_text(json.dumps(config,indent=2),encoding='utf-8')
    print(json.dumps({'profile':str(profile/'config.json'),'publishing':False,'short_edit_changed':False}))


if __name__=='__main__':main()
