"""Offline sampled visual evidence for a principal's public X teaser; no upload."""
from pathlib import Path
import hashlib
import json
import os
import subprocess
from datetime import datetime, timezone
from PIL import Image, ImageDraw, ImageFont

BASE = Path('D:/SA_Viral_Bot/KlippingSA/story_first_refresh_20261117')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    source = BASE / 'downloads/x_ltido_2120445885377380788.mp4'
    metadata = BASE / 'research/x_ltido_principal_2120445885377380788.json'
    obj = json.loads(metadata.read_text(encoding='utf-8'))
    out = BASE / 'reports/social_receipt_review'
    out.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1', 'GIT_OPTIONAL_LOCKS': '0',
           'TEMP': str(BASE / 'temp'), 'TMP': str(BASE / 'temp')}
    probe = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-show_format', '-show_streams',
                      '-of', 'json', str(source)], capture_output=True, text=True,
                      check=True, timeout=30, env=env).stdout)
    duration = float(probe['format']['duration'])
    times = [t for t in [0, 2, 5, 10, 15, 25, 35, 45, 70, 100, 130, 143] if t < duration]
    rows = []
    sheet = Image.new('RGB', (1440, ((len(times)+2)//3)*300), '#0b121c')
    font = ImageFont.truetype('C:/Windows/Fonts/arial.ttf', 23)
    for i, at in enumerate(times):
        path = out / f'x_ltido_{at:g}.jpg'
        if not path.exists():
            subprocess.run(['ffmpeg', '-nostdin', '-n', '-hide_banner', '-loglevel', 'error',
                '-ss', str(at), '-i', str(source), '-frames:v', '1', str(path)],
                check=True, timeout=45, env=env)
        tile = Image.new('RGB', (480, 300), '#0b121c')
        tile.paste(Image.open(path).convert('RGB').resize((480,270)), (0,30))
        ImageDraw.Draw(tile).text((8,3), f'X teaser source-local {at:g}s', font=font, fill='white')
        sheet.paste(tile, ((i%3)*480, (i//3)*300))
        rows.append({'source_local_time': at, 'frame_path': str(path), 'frame_sha256': sha(path)})
    contact = out / 'x_ltido_teaser_contact.jpg'
    sheet.save(contact, quality=95)
    report = {'channel': 'klippingsa', 'status': 'PENDING_ACTUAL_VISUAL_INSPECTION',
        'source_url': 'https://x.com/L_Tido/status/2120445885377380788',
        'metadata_path': str(metadata), 'metadata_sha256': sha(metadata),
        'metadata_media_id': obj.get('id'), 'uploader_id': obj.get('uploader_id'),
        'post_description': obj.get('description'),
        'metadata_publication_utc': datetime.fromtimestamp(obj['timestamp'], timezone.utc).isoformat(),
        'source_path': str(source), 'source_sha256': sha(source), 'duration_seconds': duration,
        'samples': rows, 'contact_path': str(contact),
        'scope': 'Sampled visual selection only; no listening, underlying allegation truth or publication approval',
        'publish_enabled': False, 'upload_enabled': False}
    target = BASE / 'research/x_ltido_teaser_visual_review.json'
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'report':str(target), 'contact':str(contact)}))


if __name__ == '__main__':
    main()
