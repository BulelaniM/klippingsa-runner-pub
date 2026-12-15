"""YouTube Data API v3 helper. Needs client_secret.json in this folder."""
import os
import re
import hashlib
from contextvars import ContextVar
from pathlib import Path

from channel_policy import YouTubeQuotaLedger, verify_destination

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

ROOT = Path(os.environ.get("SA_BOT_ROOT") or Path(__file__).resolve().parent)
CLIENT, TOKEN = ROOT / "client_secret.json", ROOT / "token.json"
SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
          "https://www.googleapis.com/auth/youtube.readonly"]


def _creds(interactive):
    from channel_auth import scopes_present
    # Passing desired scopes to Credentials does not upgrade an existing grant.
    creds = Credentials.from_authorized_user_file(str(TOKEN)) if TOKEN.exists() and scopes_present(TOKEN) else None
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    elif interactive:
        creds = InstalledAppFlow.from_client_secrets_file(str(CLIENT), SCOPES).run_local_server(port=0)
    else:
        raise RuntimeError("not logged in: run `python bot.py auth`")
    TOKEN.write_text(creds.to_json(), "utf-8")
    return creds


def token_status():
    if not TOKEN.is_file():
        raise RuntimeError("local YouTube token file absent; authentication not verified")
    return "local token file present; authentication unverified; no refresh attempted"


def api_status():
    """Detect the 'API not enabled in this Cloud project' problem before an upload fails."""
    yt = build("youtube", "v3", credentials=_creds(interactive=False))
    try:
        yt.videos().list(part="id", id="jNQXAC9IVRw").execute()
    except HttpError as e:
        t = str(e)
        if any(k in t for k in ("accessNotConfigured", "has not been used", "is disabled")):
            m = re.search(r"https://console\.developers\.google\.com/\S+?(?=[\s\"'\\]|$)", t)
            raise RuntimeError("YouTube Data API v3 is not enabled for your Google Cloud project. Enable it here, "
                               "then wait ~5 minutes: " + (m.group(0) if m else "console.cloud.google.com > APIs & Services"))
        return "API enabled (this check is limited by the upload-only permission, which is expected)"
    return "API enabled"


def youtube():
    import os
    if os.environ.get('SA_VIRAL_BOT_DISABLE_UPLOADS')=='1' or os.environ.get('SA_VIRAL_BOT_NO_PUBLISH')=='1':
        raise RuntimeError('YOUTUBE_DISABLED_FOR_LOCAL_PRODUCTION')
    return build("youtube", "v3", credentials=_creds(interactive=True))


def _shared_quota(project_id=None, quota_ledger=None):
    """Resolve an explicitly identified shared project; never infer from Gmail."""
    project_id = str(project_id or os.environ.get('SA_VIRAL_BOT_YOUTUBE_PROJECT_ID') or '').strip()
    if quota_ledger is not None:
        ledger_project = getattr(quota_ledger, 'project', None)
        if (not isinstance(ledger_project, str) or not re.fullmatch(r'[0-9a-f]{64}', ledger_project)
                or not callable(getattr(quota_ledger, 'reserve', None))):
            raise RuntimeError('YOUTUBE_SHARED_PROJECT_QUOTA_UNCONFIGURED')
        if project_id and ledger_project != hashlib.sha256(project_id.encode()).hexdigest():
            raise RuntimeError('YOUTUBE_SHARED_PROJECT_QUOTA_IDENTITY_MISMATCH')
        return quota_ledger
    if not project_id:
        raise RuntimeError('YOUTUBE_SHARED_PROJECT_QUOTA_UNCONFIGURED')
    return YouTubeQuotaLedger(ROOT / 'work' / 'research' / 'youtube_quota.sqlite3', project_id)


before_video_insert = ContextVar('before_video_insert', default=None)


def upload(yt, path, title, description, tags, privacy="private", *, intended_channel_id=None,
           project_id=None, quota_ledger=None, durable_job=None):
    import os
    if os.environ.get('SA_VIRAL_BOT_DISABLE_UPLOADS')=='1' or os.environ.get('SA_VIRAL_BOT_NO_PUBLISH')=='1':
        raise RuntimeError('YOUTUBE_DISABLED_FOR_LOCAL_PRODUCTION')
    if privacy != "private":
        raise RuntimeError("YOUTUBE_AUTOMATED_UPLOAD_MUST_BE_PRIVATE")
    quota = _shared_quota(project_id, quota_ledger)
    durable = None
    if durable_job:
        from jobs_state import JobsState
        from newsroom.common import digest, file_sha
        jobs = JobsState(durable_job['root'])
        jobs.create(durable_job['job_id'], durable_job.get('channel') or str(intended_channel_id), durable_job.get('format', 'existing'))
        # Metadata corrections do not justify repeating an acknowledged media
        # upload. Reconcile/update metadata separately on the saved video ID.
        effect_hash = digest([file_sha(path), intended_channel_id, 'private'])
        operation = 'youtube_private_upload'
        saved = jobs.lookup_effect(durable_job['job_id'], operation, effect_hash)
        if saved:
            receipt = saved.get('receipt') or {}
            if saved['status'] == 'ACKNOWLEDGED' and receipt.get('channel_id') == intended_channel_id and receipt.get('privacy') == 'private':
                if os.environ.get('SA_BOT_SHARED_QUOTA_ROOT'):
                    verify_uploaded_private(yt,receipt['video_id'],intended_channel_id,quota)
                return receipt['video_id']
            raise RuntimeError('UPLOAD_INTENT_REQUIRES_RECONCILIATION_NO_REPEAT')
        durable = (jobs, effect_hash, operation)
    intended = verify_destination(yt, intended_channel_id or os.environ.get("SA_VIRAL_BOT_CHANNEL_ID"),
                                  quota_ledger=quota)
    quota.reserve('videos.insert', channel_id=intended)
    if durable:
        jobs, effect_hash, operation = durable
        intent = jobs.reserve_effect(durable_job['job_id'], operation, effect_hash)
        if not intent['may_execute']:
            raise RuntimeError('UPLOAD_INTENT_REQUIRES_RECONCILIATION_NO_REPEAT')
    body = {"snippet": {"title": title, "description": description, "tags": tags, "categoryId": "24"},
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False}}
    media = MediaFileUpload(str(path), chunksize=-1, resumable=True, mimetype="video/mp4")
    mark_remote_intent = before_video_insert.get()
    if mark_remote_intent is not None:
        mark_remote_intent()
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    if durable:
        jobs.acknowledge(intent['key'], {'video_id': resp['id'], 'privacy': 'private', 'channel_id': intended})
    if os.environ.get('SA_BOT_SHARED_QUOTA_ROOT'):
        verify_uploaded_private(yt,resp['id'],intended,quota)
    return resp["id"]


def verify_uploaded_private(yt,video_id,intended,quota):
    quota.reserve('videos.list',channel_id=intended)
    items=yt.videos().list(part='snippet,status',id=video_id).execute().get('items',[])
    if (len(items)!=1 or items[0].get('id')!=video_id or
            items[0].get('status',{}).get('privacyStatus')!='private' or
            items[0].get('snippet',{}).get('channelId')!=intended):
        raise RuntimeError('UPLOADED_PRIVATE_DESTINATION_READBACK_FAILED_RECONCILE_NO_REPEAT')
    return {'status':'VERIFIED_LIVE','video_id':video_id,'channel_id':intended,'privacy':'private'}


def set_thumbnail(yt, video_id, jpg, *, project_id=None, quota_ledger=None, intended_channel_id=None):
    """Needs the channel to be phone-verified; caller treats failure as non-fatal."""
    quota = _shared_quota(project_id, quota_ledger)
    from channel_policy import YouTubeQuotaLedger
    feature=None
    if isinstance(quota,YouTubeQuotaLedger):
        from shared_quota import Ledger
        feature=Ledger(quota.path.parent/'shared_quota.sqlite3')
        feature_key='thumbnail_permission:'+str(intended_channel_id)
        if feature.cached(feature_key):raise RuntimeError('CUSTOM_THUMBNAIL_PERMISSION_COOLDOWN')
    quota.reserve('thumbnails.set', channel_id=intended_channel_id or '')
    try:response=yt.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(str(jpg), mimetype="image/jpeg")).execute()
    except Exception as exc:
        if feature is not None and getattr(getattr(exc,'resp',None),'status',None)==403:
            feature.cache(feature_key,{'status':'CUSTOM_THUMBNAIL_PERMISSION_REQUIRED'},21600)
            from runtime_notifications import Notifier
            Notifier(quota.path.parents[2]).observe('thumbnail:'+str(intended_channel_id),'CUSTOM_THUMBNAIL_PERMISSION_REQUIRED',
                message='YouTube rejected custom-thumbnail permission. Check the channel Feature eligibility in YouTube Studio.')
        raise
    from newsroom.common import write_json,file_sha
    from pathlib import Path
    proof={'status':'API_ACCEPTED','video_id':video_id,'channel_id':intended_channel_id,'thumbnail_sha256':file_sha(jpg),'response':response}
    write_json(Path(jpg).with_suffix('.youtube_receipt.json'),proof)
    return proof
