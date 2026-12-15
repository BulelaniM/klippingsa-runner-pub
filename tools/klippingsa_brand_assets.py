"""Build reusable original intro and end-card media on the external drive."""
import json
from pathlib import Path
import subprocess
import sys


def build(storage, *, ffmpeg='ffmpeg'):
    from PIL import Image, ImageDraw

    from klippingsa_daily_slots import write_checkpoint
    from klippingsa_source_dialogue import _font, brand_intermediate
    from newsroom.common import file_sha

    destination = storage.output('assets/klippingsa_brand_v1')
    destination.mkdir(parents=True, exist_ok=True)
    receipt = destination / 'receipt.json'
    if receipt.is_file():
        saved = json.loads(receipt.read_text(encoding='utf-8'))
        if all(file_sha(storage.input(item['path'])) == item['sha256'] for item in saved['assets'].values()):
            return saved
        raise ValueError('Existing brand assets failed verification')

    opening = destination / 'intro_pcm.mkv'
    end_picture = destination / 'end_card.png'
    fps, width, height = 30, 1280, 720
    if not opening.exists():
        brand_intermediate(opening, width=width, height=height, fps=fps, outro=False, ffmpeg=ffmpeg, montage=True)
    image = Image.new('RGB', (width, height), 'black')
    ImageDraw.Draw(image).text((width // 2, height // 2), 'LIKE & SUB', font=_font(134), fill='#FFFFFF', anchor='mm')
    image.save(end_picture)
    intro = destination / 'klippingsa_intro.mp4'
    end = destination / 'klippingsa_endcard.mp4'
    common = [ffmpeg, '-nostdin', '-n', '-v', 'error']
    if not intro.exists():
        subprocess.run([*common, '-i', str(opening), '-c:v', 'copy', '-c:a', 'aac', str(intro)],
                       check=True, capture_output=True, timeout=60)
    if not end.exists():
        subprocess.run([*common, '-loop', '1', '-framerate', str(fps), '-i', str(end_picture),
                        '-f', 'lavfi', '-i', 'anullsrc=channel_layout=stereo:sample_rate=48000',
                        '-t', '4', '-c:v', 'libx264', '-threads', '1', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(end)],
                       check=True, capture_output=True, timeout=60)
    result = {'channel': 'klippingsa', 'assets': {
        'intro': {'path': str(intro), 'sha256': file_sha(intro), 'duration_seconds': 3},
        'end_card': {'path': str(end), 'sha256': file_sha(end), 'duration_seconds': 4}}}
    write_checkpoint(receipt, result)
    return {**result, 'receipt_path': str(receipt)}


if __name__ == '__main__':
    root = Path(__file__).resolve().parents[1]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from klippingsa_story_paths import Storage

    print(json.dumps(build(Storage(root)), indent=2))
