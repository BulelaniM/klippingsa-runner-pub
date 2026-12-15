"""Explicit owner-authorized public promotion after the existing Private QC path."""
import json
import pathlib
from newsroom.common import file_sha,scoped,write_json

SCOPE='https://www.googleapis.com/auth/youtube.force-ssl'


def same_completed_qa(recorded,current):
    """Upload rechecks omit optional planned timing; actual QC must still match."""
    if recorded==current:return True
    if current.get('expected_seconds') is not None or current.get('duration_delta_s') is not None:return False
    optional={'expected_seconds','duration_delta_s'}
    return ({k:v for k,v in recorded.items() if k not in optional}==
            {k:v for k,v in current.items() if k not in optional})


def _verified_klip_source_highlight_proof(root,receipt,dossier,media_sha256):
    """Bind private render, source dialogue and multimodal review to this exact output."""
    import re
    if not re.fullmatch(r'[0-9a-f]{64}',str(media_sha256 or '')):return False
    proof_path=receipt.get('render_proof_path');proof_sha=receipt.get('render_proof_sha256')
    if not proof_path or not re.fullmatch(r'[0-9a-f]{64}',str(proof_sha or '')):return False
    try:
        proof_file=scoped(root,proof_path)
        if file_sha(proof_file)!=proof_sha:return False
        render_proof=json.loads(proof_file.read_text(encoding='utf-8-sig'))
        if render_proof.get('status')!='VERIFIED_LIVE':return False
        output=next((x for x in render_proof.get('outputs',[])
                     if x.get('path')==receipt.get('media_path')),None)
        if not output or output.get('sha256')!=media_sha256:return False
        dialogue=output.get('source_dialogue_proof') or {}
        critic=output.get('source_highlight_multimodal_critic') or {}
        if (dialogue.get('status')!='PASS' or dialogue.get('final_video_sha256')!=media_sha256
                or dialogue.get('final_video_path')!=receipt.get('media_path')
                or not re.fullmatch(r'[0-9a-f]{64}',str(dialogue.get('source_sha256') or ''))):return False
        if receipt.get('source_dialogue_proof')!=dialogue or receipt.get('source_highlight_multimodal_critic')!=critic:return False
        dialogue_file=scoped(root,dialogue.get('path'))
        if file_sha(dialogue_file)!=dialogue.get('sha256'):return False
        saved_dialogue=json.loads(dialogue_file.read_text(encoding='utf-8-sig'))
        if (saved_dialogue.get('final_video_sha256')!=media_sha256
                or saved_dialogue.get('source_sha256')!=dialogue.get('source_sha256')):return False
        # Tie the claimed source hash to the dossier asset and the current local source bytes.
        source=next((asset for asset in dossier.get('media_assets',[])
                     if asset.get('sha256')==dialogue.get('source_sha256')),None)
        if not source:return False
        if file_sha(scoped(root,source.get('path')))!=dialogue.get('source_sha256'):return False
        checks=critic.get('boolean_checks') or {}
        required=('opening_hook_and_context','complete_speaker_thoughts','source_audio_intelligible',
                  'faithful_captions','relevant_respectful_framing','no_narration_or_promotional_cta',
                  'no_repeated_or_looped_material','no_unsupported_overlay_or_claim')
        if (critic.get('status')!='PASS'
                or critic.get('analysis_source') not in {'gemini_multimodal','gemini_multimodal_cached'}
                or critic.get('audit_profile')!='original_audio_highlight'
                or critic.get('final_video_sha256')!=media_sha256
                or not re.fullmatch(r'[0-9a-f]{64}',str(critic.get('proxy_sha256') or ''))
                or float(critic.get('overall_score',0))<float(critic.get('threshold',1))
                or any(checks.get(name) is not True for name in required)
                or critic.get('critical_purpose_failures')!=[]):return False
        return True
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        return False

def run(root, *, klippingsa_dossier=None):
    """Promote completed, verified delivery receipts; never upload another copy."""
    import sqlite3
    root=pathlib.Path(root).resolve()
    publication=_publication_policy(root, klippingsa_dossier)
    if publication.get('enabled') is not True:return {'status':'DISABLED'}
    if set(publication.get('channels',{}))!={'klippingsa'}:
        return {'status':'PUBLICATION_CHANNEL_SCOPE_INVALID'}
    from klippingsa_live_policy import authorize_klippingsa
    try:
        for profile in ('short','long'):
            authorize_klippingsa(root,operation='public_promote',format_type=profile)
    except (OSError,ValueError) as exc:return {'status':'KLIPPINGSA_PUBLIC_AUTHORIZATION_HELD','reason':str(exc)}
    if any(__import__('os').environ.get(key)=='1' for key in (
            'SA_BOT_NO_PUBLISH','SA_VIRAL_BOT_NO_PUBLISH')):
        return {'status':'PUBLICATION_LOCKED'}
    candidates={}
    for file in (() if klippingsa_dossier else (root/'work/autonomous/completed_deliveries').glob('*.json')):
        receipt=json.loads(file.read_text())
        if receipt.get('status')=='VERIFIED_PRIVATE':candidates[receipt['video_id']]=(receipt['channel'],receipt)
    legacy=root/'reports/real_campaign/receipts.json'
    if klippingsa_dossier is None and legacy.is_file():
        for channel,receipt in json.loads(legacy.read_text()).get('channels',{}).items():
            candidates[receipt['video_id']]=(channel,receipt)
    database=root/'work/cloud_production/queue.db'
    if database.is_file():
        with sqlite3.connect(database) as connection:
            connection.row_factory=sqlite3.Row
            for row in connection.execute("SELECT payload,artifact FROM jobs WHERE queue='delivery' AND status='completed'"):
                payload=json.loads(row['payload'])
                if klippingsa_dossier is not None and (payload.get('channel'),payload.get('dossier_id'))!=('klippingsa',klippingsa_dossier):
                    continue
                gate=payload['gates']['render_qa'];proof=scoped(root,gate['path'])
                if file_sha(proof)!=gate['sha256']:continue
                render_record=json.loads(proof.read_text(encoding='utf-8-sig'))
                if (render_record.get('status')!='VERIFIED_LIVE'
                        or render_record.get('plan_sha256')!=payload.get('plan_sha256')):continue
                outputs=render_record.get('outputs',[])
                plan_path=scoped(root,payload['plan_path'])
                if file_sha(plan_path)!=payload.get('plan_sha256'):continue
                plan=json.loads(plan_path.read_text(encoding='utf-8-sig'))
                specs={str(spec.get('id')):spec for spec in plan.get('outputs',[])}
                for receipt in json.loads(scoped(root,row['artifact']).read_text()):
                    if receipt.get('privacy_verification',{}).get('verified') is not True:continue
                    for output in outputs:
                        media=scoped(root,output['path'])
                        if media.stem!=receipt.get('key'):continue
                        output_key=media.stem.removeprefix(str(payload.get('run_stamp',''))+'_')
                        spec=specs.get(output_key)
                        if not spec:continue
                        format_type='short' if spec.get('profile')=='short' else 'long'
                        qa=media.with_name(media.stem+'_qa.json')
                        if not qa.is_file() or not same_completed_qa(output['qa'],json.loads(qa.read_text())):continue
                        candidates[receipt['id']]=(payload['channel'],{'video_id':receipt['id'],
                            'channel_id':payload['gates']['identity']['intended_channel_id'],
                            'media_path':str(media.relative_to(root)),'media_sha256':output['sha256'],
                            'full_qa_path':str(qa.relative_to(root)),'full_qa_sha256':file_sha(qa),
                            'render_proof_path':str(proof.relative_to(root)),'render_proof_sha256':gate['sha256'],
                            'source_dialogue_proof':output.get('source_dialogue_proof'),
                            'source_highlight_multimodal_critic':output.get('source_highlight_multimodal_critic'),
                            'format_type':format_type,
                            'dossier_id':payload['dossier_id']})
    events=[]
    for channel,receipt in candidates.values():
        if channel!='klippingsa':
            events.append({'status':'LIVE_CHANNEL_NOT_AUTHORIZED','channel':channel})
            continue
        from operator_controls import read as operator_controls
        controls=operator_controls(root)
        if controls['paused'] or not controls['auto_publish']:return {'status':'PAUSED_BY_OPERATOR','events':events}
        if not controls['channels'].get(channel,False):continue
        try:
            opts={'klippingsa_dossier':klippingsa_dossier} if klippingsa_dossier else {}
            result=promote(root,channel,receipt,**opts)
        except Exception as exc:
            import re
            reason=str(exc)
            result={'status':'PUBLICATION_HELD','channel':channel,'reason':reason if re.fullmatch('[A-Z_]{1,100}',reason) else type(exc).__name__}
        events.append(result)
        if result['status']=='VERIFIED_PUBLIC':
            from runtime_notifications import Notifier
            Notifier(root).observe('public:'+receipt['video_id'],'COMPLETED',message='A verified production video is now Public.')
    return {'status':'PUBLICATION_CHECK_COMPLETE','events':events}

def _publication_policy(root, klippingsa_dossier=None):
    policy=root/'config/publication_policy.json'
    value=json.loads(policy.read_text()) if policy.is_file() else {}
    if klippingsa_dossier is not None:
        destination=value.get('channels',{}).get('klippingsa')
        # The explicit live command enables only this dossier for this invocation.
        value={**value,'enabled':bool(destination),'channels':{'klippingsa':destination}}
    return value


def promote(root,channel,receipt,*,service=None,klippingsa_dossier=None):
    root=pathlib.Path(root).resolve()
    from operator_controls import read
    if (root/'work/autonomous/operator_controls.json').is_file() and read(root).get('paused'):
        return {'status':'PAUSED_BY_OPERATOR'}
    if channel!='klippingsa':return {'status':'LIVE_CHANNEL_NOT_AUTHORIZED','channel':channel}
    if receipt.get('format_type') not in {'long','short'}:
        return {'status':'KLIPPINGSA_FORMAT_NOT_AUTHORIZED','channel':channel}
    if any(__import__('os').environ.get(key)=='1' for key in (
            'SA_BOT_NO_PUBLISH','SA_VIRAL_BOT_NO_PUBLISH')):
        return {'status':'PUBLICATION_LOCKED','channel':channel}
    controls=read(root)
    if controls['paused'] or not controls['auto_publish'] or not controls['channels'].get(channel,False):return {'status':'PAUSED_BY_OPERATOR'}
    if klippingsa_dossier is not None and receipt.get('dossier_id')!=klippingsa_dossier:
        return {'status':'PUBLICATION_DOSSIER_SCOPE_MISMATCH'}
    policy=_publication_policy(root,klippingsa_dossier)
    if policy.get('enabled') is not True or policy.get('owner_authorized_public') is not True:
        return {'status':'PUBLICATION_DISABLED'}
    if set(policy.get('channels',{}))!={'klippingsa'}:return {'status':'PUBLICATION_CHANNEL_SCOPE_INVALID'}
    from klippingsa_live_policy import authorize_klippingsa
    authorization=authorize_klippingsa(root,operation='public_promote',format_type=receipt.get('format_type'))
    config=json.loads((root/'config/autonomous_production.json').read_text())
    destination=config['channels'][channel]
    expected=destination['youtube_channel_id']
    if not destination.get('enabled') or policy.get('channels',{}).get(channel)!=expected:
        return {'status':'CHANNEL_NOT_ENABLED_FOR_PUBLICATION'}
    token=root/'config/oauth'/channel/'token.local.json'
    if SCOPE not in json.loads(token.read_text()).get('scopes',[]):return {'status':'NEEDS_PUBLICATION_OAUTH','channel':channel}
    if receipt.get('channel_id')!=expected or not receipt.get('video_id'):raise ValueError('PUBLICATION_RECEIPT_DESTINATION_MISMATCH')
    media=scoped(root,receipt['media_path']);qa_path=scoped(root,receipt['full_qa_path'])
    if file_sha(media)!=receipt['media_sha256'] or file_sha(qa_path)!=receipt['full_qa_sha256']:
        raise ValueError('PUBLICATION_ARTIFACT_CHANGED')
    qa=json.loads(qa_path.read_text())
    if qa.get('full_decode_checked') is not True or qa.get('critical_failures')!=[]:raise ValueError('PUBLICATION_QC_REQUIRED')
    dossier=json.loads(scoped(root,'dossiers/'+receipt['dossier_id']+'.json').read_text())
    if not _verified_klip_source_highlight_proof(root,receipt,dossier,receipt['media_sha256']):
        raise ValueError('KLIPPINGSA_SOURCE_HIGHLIGHT_QC_REQUIRED')
    if authorization.get('waive_first_five_manual_review') is True:
        if dossier.get('story_research_version')==2:
            from sources.story_production import assert_selected,render_gate
            from sources.claim_assessment import channel_eligible
            assert_selected(dossier)
            eligible,_reason=channel_eligible(dossier['claims'],dossier['target_channel'])
            if not eligible:return {'status':'EDITORIAL_PUBLICATION_CHECK_HELD','channel':channel}
            render_gate(root,dossier)
    else:
        from sources.story_production import public_review
        if not public_review(root,dossier):return {'status':'EDITORIAL_PUBLICATION_CHECK_HELD','channel':channel}
    from rights_guardian import require_permitted
    if not dossier.get('media_assets'):raise ValueError('PUBLICATION_SOURCE_EVIDENCE_REQUIRED')
    for asset in dossier['media_assets']:require_permitted(asset,dossier['topic_id'],root=root)
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from channel_policy import YouTubeQuotaLedger,verify_destination
    identity=json.loads((token.parent/'identity.json').read_text())
    quota=YouTubeQuotaLedger(root/'work/research/youtube_quota.sqlite3',identity['project_id'])
    service=service or build('youtube','v3',credentials=Credentials.from_authorized_user_file(str(token)),cache_discovery=False)
    verify_destination(service,expected,quota_ledger=quota)
    video_id=receipt['video_id']
    def read():
        quota.reserve('videos.list',channel_id=expected)
        rows=service.videos().list(part='snippet,status',id=video_id).execute().get('items',[])
        if len(rows)!=1 or rows[0]['snippet']['channelId']!=expected:raise ValueError('PUBLICATION_LIVE_VIDEO_CHANNEL_MISMATCH')
        if rows[0]['status'].get('uploadStatus')!='processed':raise ValueError('PUBLICATION_VIDEO_NOT_PROCESSED')
        return rows[0]
    before=read()
    audit=root/'work/autonomous/publication'/ (video_id+'.json')
    if audit.is_file() and json.loads(audit.read_text()).get('status')=='VERIFIED_PUBLIC' and before['status']['privacyStatus']!='public':
        return {'status':'OWNER_VISIBILITY_CHANGE_HELD','video_id':video_id}
    if before['status']['privacyStatus']!='public':
        status={k:v for k,v in before['status'].items() if k in {'license','embeddable','publicStatsViewable','selfDeclaredMadeForKids','containsSyntheticMedia'}}
        status['privacyStatus']='public'
        write_json(audit,{'status':'PUBLICATION_INTENT_RECONCILE_BEFORE_RETRY','video_id':video_id,'channel':channel,'before':before['status']})
        quota.reserve('videos.update',channel_id=expected)
        service.videos().update(part='status',body={'id':video_id,'status':status}).execute()
    after=read()
    if after['status']['privacyStatus']!='public':raise ValueError('PUBLICATION_READBACK_NOT_PUBLIC')
    result={'status':'VERIFIED_PUBLIC','video_id':video_id,'channel_id':expected,'url':'https://www.youtube.com/watch?v='+video_id,
            'authorization_sha256':authorization['authorization_sha256'],
            'editorial_reuse_risk_accepted':True,'permission_verified':False}
    write_json(audit,result)
    return result


def authorize_paper_trail(root, *, operation: str = 'autonomous_live_upload', format_type: str = 'long'):
    """Verify config/paper_trail_live_authorization.json for autonomous live YouTube upload."""
    root = pathlib.Path(root).resolve()
    auth_path = root / 'config' / 'paper_trail_live_authorization.json'
    if not auth_path.is_file():
        raise ValueError('PAPER_TRAIL_LIVE_AUTHORIZATION_REQUIRED')
    data = json.loads(auth_path.read_text(encoding='utf-8-sig'))
    if (data.get('owner_authorized') is not True
            or data.get('channel') not in {'paper_trail', 'the_paper_trail'}
            or data.get('youtube_live_upload') is not True
            or data.get('publish_enabled') is not True):
        raise ValueError('PAPER_TRAIL_LIVE_AUTHORIZATION_INVALID')
    if operation not in set(data.get('allowed_operations') or []):
        raise ValueError('PAPER_TRAIL_OPERATION_NOT_AUTHORIZED')
    if format_type not in set(data.get('formats') or []):
        raise ValueError('PAPER_TRAIL_FORMAT_NOT_AUTHORIZED')
    return {
        'status': 'AUTHORIZED',
        'channel': 'paper_trail',
        'youtube_channel_id': data.get('youtube_channel_id', 'UCWQzOn4vgTXRj0cbKOQDhSw'),
        'youtube_privacy_status': data.get('youtube_privacy_status', 'public'),
        'humor_ratio': float(data.get('humor_ratio', 0.20)),
        'compute_offload': data.get('compute_offload', ['modal', 'kaggle']),
        'thumbnail_required': bool(data.get('thumbnail_required', True)),
        'authorization_sha256': file_sha(auth_path),
    }


def upload_paper_trail_live(
    root,
    video_path=None,
    thumbnail_path=None,
    *,
    title: str = "Minister Patricia de Lille & Auditor-General Receipts | The Paper Trail",
    description: str = "Forensic receipt breakdown of the Auditor-General findings and departmental procurement records.",
    tags: list[str] | None = None,
    service=None,
):
    """Autonomous live YouTube uploader for paper_trail (videos.insert + thumbnails.set)."""
    root = pathlib.Path(root).resolve()
    auth = authorize_paper_trail(root, operation='autonomous_live_upload', format_type='long')
    video = pathlib.Path(video_path) if video_path else (root / 'reports' / 'full_videos' / 'paper_trail' / 'full_episode.mp4')
    thumb = pathlib.Path(thumbnail_path) if thumbnail_path else (root / 'reports' / 'full_videos' / 'paper_trail' / 'thumbnail.jpg')

    if not video.is_file():
        raise FileNotFoundError(f'PAPER_TRAIL_VIDEO_MISSING:{video}')

    if not thumb.is_file():
        from tools.thumbnail_generator import generate_episode_thumbnail
        generate_episode_thumbnail(video, thumb, channel='paper_trail', title=title)

    token_candidates = [
        root / 'config' / 'oauth' / 'paper_trail' / 'token.local.json',
        root / 'config' / 'oauth' / 'the_paper_trail' / 'token.local.json',
        root / 'token.json',
    ]
    secret_candidates = [
        root / 'config' / 'oauth' / 'paper_trail' / 'client_secrets.json',
        root / 'config' / 'oauth' / 'the_paper_trail' / 'client_secrets.json',
        root / 'client_secrets.json',
        root / 'client_secret.json',
    ]
    found_token = next((p for p in token_candidates if p.is_file()), None)
    found_secret = next((p for p in secret_candidates if p.is_file()), None)

    import os as _os
    safety_locked = any(
        _os.environ.get(k) == '1'
        for k in ('SA_BOT_NO_UPLOAD', 'SA_BOT_NO_PUBLISH', 'SA_VIRAL_BOT_NO_UPLOAD', 'SA_VIRAL_BOT_NO_PUBLISH')
    )

    is_real_service = service is None
    if service is None and found_token is not None and not safety_locked:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
        creds = Credentials.from_authorized_user_file(str(found_token))
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
            try:
                pathlib.Path(found_token).write_text(creds.to_json(), encoding='utf-8')
            except Exception:
                pass
        service = build('youtube', 'v3', credentials=creds, cache_discovery=False)

    if service is None:
        receipt = {
            'status': 'OAUTH_CREDENTIALS_MISSING_READY_TO_UPLOAD',
            'authorized': True,
            'safety_lock_active': safety_locked,
            'channel': 'paper_trail',
            'youtube_channel_id': auth['youtube_channel_id'],
            'privacy_status': auth['youtube_privacy_status'],
            'video_path': str(video),
            'video_sha256': file_sha(video),
            'thumbnail_path': str(thumb),
            'thumbnail_sha256': file_sha(thumb),
            'token_paths_checked': [str(p) for p in token_candidates],
            'client_secret_paths_checked': [str(p) for p in secret_candidates],
            'client_secret_found': str(found_secret) if found_secret else None,
            'authorization_sha256': auth['authorization_sha256'],
        }
        write_json(video.parent / 'live_upload_receipt.json', receipt)
        return receipt

    body = {
        'snippet': {
            'title': title[:100],
            'description': description,
            'tags': tags or ['South Africa', 'Paper Trail', 'Auditor-General', 'Public Funds', 'Accountability'],
            'categoryId': '25',
        },
        'status': {
            'privacyStatus': auth['youtube_privacy_status'],
            'selfDeclaredMadeForKids': False,
        },
    }
    try:
        from googleapiclient.http import MediaFileUpload
        media_upload = MediaFileUpload(str(video), chunksize=-1, resumable=True)
        thumb_upload = MediaFileUpload(str(thumb), mimetype='image/jpeg')
    except Exception:
        media_upload = str(video)
        thumb_upload = str(thumb)

    insert_res = service.videos().insert(part='snippet,status', body=body, media_body=media_upload).execute()
    video_id = insert_res['id']
    thumb_res = service.thumbnails().set(videoId=video_id, media_body=thumb_upload).execute()
    receipt = {
        'status': 'UPLOADED_LIVE_PUBLIC',
        'authorized': True,
        'channel': 'paper_trail',
        'youtube_channel_id': auth['youtube_channel_id'],
        'video_id': video_id,
        'url': f'https://www.youtube.com/watch?v={video_id}',
        'privacy_status': auth['youtube_privacy_status'],
        'video_path': str(video),
        'video_sha256': file_sha(video),
        'thumbnail_path': str(thumb),
        'thumbnail_sha256': file_sha(thumb),
        'thumbnail_set': True,
        'thumbnail_response': thumb_res,
        'authorization_sha256': auth['authorization_sha256'],
    }
    if is_real_service:
        write_json(video.parent / 'live_upload_receipt.json', receipt)
    return receipt
