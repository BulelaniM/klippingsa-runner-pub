"""Additional formats over unchanged tier IDs and existing channel profiles."""
import copy
import json
from pathlib import Path
from plan_v3_features import DEFAULT_FLAGS

ALIASES={'UCJLbAuOveOzeMdN5Zq94SYg':'klippingsa','UCWQzOn4vgTXRj0cbKOQDhSw':'the_paper_trail','paper_trail':'the_paper_trail',
         'Paper Trail':'the_paper_trail','The Paper Trail':'the_paper_trail',
         'UCKddrIk8tdszpd8yYCahTVw':'cold_joburg','Cold Joburg':'cold_joburg','KlippingSA':'klippingsa'}
ADDITIONS={'incident_reconstruction':('cold_joburg','ENABLE_INCIDENT_RECONSTRUCTION'),
           'legal_case_explainer':('the_paper_trail','ENABLE_LEGAL_EXPLAINER'),
           'statute_explainer':('the_paper_trail','ENABLE_STATUTE_EXPLAINER')}

def channel_key(value):
    key=ALIASES.get(value,value)
    if key not in {'cold_joburg','the_paper_trail','klippingsa'}:raise ValueError('CHANNEL_UNKNOWN')
    return key

def profile(root,channel):
    key=channel_key(channel)
    if key=='klippingsa':return {'channel_id':key,'display_name':'KlippingSA','positioning':'Existing podcast highlights and Shorts',
                               'exact_youtube_id':None,'readiness':'exact_identity_unverified','visual_tokens':{'primary_accent':'gold'},
                               'audio':{'voice_engine':'existing_runtime_config'},'original_profile_preserved':True}
    path=Path(root)/'work/experiments/plan_v3_editing_director/channel_director_v2_p0_contract_gate/profiles'/f'{key}.json'
    result=json.loads(path.read_text(encoding='utf-8-sig'))
    result['original_profile_path']=str(path);result['original_profile_preserved']=True
    result['readiness']='pending_connection' if key=='cold_joburg' else 'owner_provided_active_identity_unverified'
    return result

def select(candidate,flags):
    fmt=candidate.get('editorial_format')
    if fmt not in ADDITIONS:return candidate
    channel,flag=ADDITIONS[fmt]
    if flags.get(flag) is not True:return candidate
    if channel_key(candidate.get('channel_id'))!=channel:raise ValueError('FORMAT_CHANNEL_MISMATCH')
    if type(candidate.get('output_tier')) is not int or not 1<=candidate['output_tier']<=5:raise ValueError('ORIGINAL_TIER_REQUIRED')
    if not candidate.get('dossier_id') or not candidate.get('claim_ids'):raise ValueError('DOSSIER_CLAIMS_REQUIRED')
    if candidate.get('strategy_fit_verified') is not True:raise ValueError('EXPLICIT_STRATEGY_FIT_REQUIRED')
    from newsroom.common import finite
    if finite(candidate.get('confidence',0),0,1)<.8:raise ValueError('FORMAT_CONFIDENCE_INSUFFICIENT')
    result=copy.deepcopy(candidate)
    result['branding_profile']=channel
    result['cut_recipe_id']=fmt+'_source_led_v1'
    result['output_tier']=candidate['output_tier']
    result.setdefault('review_flags',[])
    if result.get('source_rights_status') not in {'AUTHORIZED_CLIP','VERIFIED_PUBLIC_DOMAIN','LICENSED_WITH_CONDITIONS'}:
        result['review_flags'].append('SOURCE_MEDIA_LINK_ONLY_USE_ORIGINAL_GRAPHICS')
    return result

def reuse_angles(dossier,requests,flags):
    if not flags.get('ENABLE_CROSS_CHANNEL_DOSSIER_REUSE'):return []
    results=[];seen=set()
    for request in requests:
        channel=channel_key(request['channel_id']);angle=str(request.get('angle','')).strip()
        if not angle or angle in seen or request.get('strategy_fit_verified') is not True:raise ValueError('DISTINCT_VERIFIED_CHANNEL_ANGLE_REQUIRED')
        seen.add(angle)
        results.append({'channel_id':channel,'dossier_id':dossier['topic_id'],'angle':angle,
                        'shared_evidence':True,'script_reuse_authorized':False,'privacy':'private'})
    return results
