"""Owner-selected editorial policy; permission and legal immunity are not inferred."""
import json
import pathlib
import re
from urllib.parse import urlsplit
from newsroom.common import public_link

def settings(root):
    if root is None:return {}
    path=pathlib.Path(root)/'config/editorial_reuse.json'
    try:value=json.loads(path.read_text())
    except (OSError,ValueError):return {}
    return value if value.get('owner_authorized') is True else {}

def decision(root,media,context):
    if media.get('require_documented_use_basis') is True:return None
    cfg=settings(root)
    if cfg.get('permission_required',True) is not False:return None
    channel=media.get('editorial_channel') or media.get('target_channel')
    if not channel and context:
        path=pathlib.Path(root)/'dossiers'/(str(context)+'.json')
        try:channel=json.loads(path.read_text()).get('target_channel')
        except (OSError,ValueError):pass
    if channel not in {'klippingsa','the_paper_trail','cold_joburg'}:return None
    if not public_link(media.get('source_page')) or not re.fullmatch('[0-9a-f]{64}',str(media.get('sha256',''))):return None
    if not media.get('attribution'):return None
    host=(urlsplit(media['source_page']).hostname or '').removeprefix('www.')
    other=media.get('other_youtuber') is True or (host in {'youtube.com','youtu.be'} and media.get('official_publisher_verified') is not True)
    if channel!='klippingsa' and other and media.get('reference_needed') is not True:
        return {'allowed_use':'LINK_ONLY','reason':'PREFER_NATIVE_GRAPHIC_OVER_OTHER_YOUTUBER','permission_verified':False}
    return {'allowed_use':'EDITORIAL_REUSE','reason':'OWNER_SELECTED_EDITORIAL_POLICY','source_page':media['source_page'],
        'source_sha256':media['sha256'],'attribution':media['attribution'],'permission_verified':False,
        'immunity_guaranteed':False,'transformations_do_not_change_rights':True,'editorial_channel':channel}
