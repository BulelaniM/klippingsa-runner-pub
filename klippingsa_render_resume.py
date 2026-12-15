"""Reuse a hash-verified long master when only companion Shorts changed."""


def reuse_long(storage, receipt_path, project, config):
    import json
    import os

    from newsroom.common import file_sha
    from style_fingerprint import probe_media

    if any(os.environ.get(key) != '1' for key in ('SA_BOT_NO_UPLOAD', 'SA_BOT_NO_PUBLISH')):
        raise ValueError('Long master reuse requires disabled upload and publishing')
    receipt_path = storage.input(receipt_path)
    receipt = json.loads(receipt_path.read_text(encoding='utf-8'))
    earlier = json.loads(storage.input(receipt_path.parent / 'edl.json').read_text(encoding='utf-8'))
    old = next(row for row in earlier['projects'] if row['kind'] == 'long')
    ignored = {'output', 'overlay', 'overlay_ass_path', 'audio_master'}
    if receipt.get('channel') != 'klippingsa' or any(
            old.get(key) != project.get(key) for key in set(old) | set(project) if key not in ignored):
        raise ValueError('Long edit has changed')
    if file_sha(storage.input(old['overlay_ass_path'])) != file_sha(storage.input(project['overlay_ass_path'])):
        raise ValueError('Long overlay has changed')
    media = next(row for row in receipt['rendered'] if row['kind'] == 'long')
    target = storage.input(media['path'])
    if target.parent != receipt_path.parent or str(target) != str(storage.input(old['output'])) or file_sha(target) != media['sha256']:
        raise ValueError('Long master does not match earlier render evidence')
    if media.get('decode_returncode') != 0 or media.get('audio_master', {}).get('status') != 'pass':
        raise ValueError('Long master must have passed decode and audio mastering')
    current = config.get('render') or {}
    video = probe_media(target)
    if (video.get('width'), video.get('height')) != (current.get('long_width', 1280), current.get('long_height', 720)):
        raise ValueError('Long delivery dimensions changed')
    if (config.get('source_dialogue_audio_dips') is True) != ('expected_output_audio_dips' in media):
        raise ValueError('Long audio dip policy changed')
    return {**media, 'reused_long_receipt': str(receipt_path), 'reused_long_receipt_sha256': file_sha(receipt_path)}
