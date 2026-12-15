"""Add source visuals to existing voiceover beats; final narration stays audio-first."""
import pathlib
from newsroom.common import file_sha,scoped
from social_evidence import SocialStore,evidence,link_claims
from social_post_cards import render


def attach(root,item,ledger,channel,kind,flags,directory):
    if not flags.get('ENABLE_X_SOCIAL_EVIDENCE'):return item
    rows=item.get('social_posts',[])
    if not rows:return item
    store=SocialStore(root);result=dict(item);result['social_evidence']=[];visuals=list(item.get('visuals',[]))
    for row in rows:
        post=store.save(evidence(row['url'],row.get('metadata')))
        result['social_evidence'].append(link_claims(post,ledger))
        if flags.get('ENABLE_SOCIAL_POST_VISUALS'):
            card=render(post,pathlib.Path(directory)/(post['sha256']+'_'+kind+'.png'),channel=channel,kind=kind,
                        enabled=True,redaction_enabled=flags.get('ENABLE_SOCIAL_PRIVACY_REDACTION',False),
                        template=row.get('template','full'))
            store.register(post,card['path'])
            visuals.append({'asset_path':card['path'],'asset_sha256':card['sha256'],'media_type':'photo',
                'visual_role':'social_evidence','source_urls':[post['source_url']],'post_id':post['post_id'],
                'post_sha256':post['sha256'],'metadata_path':str(pathlib.Path(card['path']).with_suffix('.json'))})
            if row.get('media_path') and flags.get('ENABLE_SOCIAL_MEDIA_TRANSITIONS'):
                if len(rows)!=1:raise ValueError('ONE_CONTEXT_PRESERVING_SOCIAL_SEQUENCE_PER_AUDIO_BEAT')
                result['social_transition']={'post_id':post['post_id'],'source_sha256':post['sha256'],
                    'card':card,'media_path':str(scoped(root,row['media_path']))}
    result['visuals']=visuals;return result


def verify(root,item):
    store=SocialStore(root)
    for visual in item.get('visuals',[]):
        if visual.get('visual_role')=='social_evidence':
            if not store.valid_output(visual['asset_path']):raise ValueError('SOCIAL_VISUAL_STALE_OR_WITHDRAWN')
            post=store.get(visual['post_id'])
            if not post or post['sha256']!=visual['post_sha256']:raise ValueError('SOCIAL_EVIDENCE_STALE')


def verify_plan(root,plan):
    for output in plan.get('outputs',[]):
        for item in output.get('items',[]):
            if item.get('social_evidence'):verify(root,item)


def produce_transition(root,item,audio,out,flags,caption_filter=None):
    spec=item['social_transition'];verify(root,item)
    post=SocialStore(root).get(spec['post_id'])
    if not post or post['sha256']!=spec['source_sha256']:raise ValueError('SOCIAL_TRANSITION_SOURCE_CHANGED')
    from social_media_transitions import render
    return render(post,spec['card'],scoped(root,spec['media_path']),audio,out,
                  enabled=flags.get('ENABLE_SOCIAL_MEDIA_TRANSITIONS',False),
                  excerpt_enabled=flags.get('ENABLE_SOCIAL_MEDIA_EXCERPT_USE',False),
                  privacy_enabled=flags.get('ENABLE_SOCIAL_PRIVACY_REDACTION',False),caption_filter=caption_filter)
