"""Deterministic, offline KlippingSA live-layout assets and pending crop evidence.

Writes only to the approved D: refresh folder. Does not render final videos,
change source media, infer visible speaker identities, or approve its own work.
"""
from __future__ import annotations

import hashlib
import argparse
import json
import os
from pathlib import Path
import subprocess

from PIL import Image, ImageDraw, ImageFont, ImageOps

BASE = Path('D:/SA_Viral_Bot/KlippingSA/story_first_refresh_20261117')
OUT = BASE / 'assets/judge_v2'
REVIEW = BASE / 'research/judge_v2_visual_review.json'
CANVAS = (1920, 1080)
SOURCE_RECT = [0, 130, 1504, 846]
CONTENT_RECT = [1540, 90, 348, 950]
BG = '#0b121c'
FG = '#f4f5fa'
MUTED = '#b7c4d5'
ACCENT = '#ffda45'
FONT = Path('C:/Windows/Fonts/arial.ttf')
BOLD = Path('C:/Windows/Fonts/arialbd.ttf')
POP = False


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def font(size, bold=False):
    return ImageFont.truetype(str(BOLD if bold else FONT), size)


def text(draw, xy, value, size=32, color=FG, bold=False, width=348):
    """Wrap exact editorial labels to the reserved pane, never over video."""
    x, y = xy
    f = font(size, bold)
    for paragraph in value.split('\n'):
        words = paragraph.split()
        line = ''
        for word in words:
            trial = (line + ' ' + word).strip()
            if line and draw.textbbox((0, 0), trial, font=f)[2] > width:
                draw.text((x, y), line, font=f, fill=color)
                y += round(size * 1.22)
                line = word
            else:
                line = trial
        draw.text((x, y), line, font=f, fill=color)
        y += round(size * 1.22)
    return y


def frame(source, at, dest):
    if dest.exists():
        return Image.open(dest).convert('RGB')
    env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1', 'GIT_OPTIONAL_LOCKS': '0',
           'TEMP': str(BASE / 'temp'), 'TMP': str(BASE / 'temp')}
    subprocess.run(['ffmpeg', '-nostdin', '-n', '-hide_banner', '-loglevel', 'error',
                    '-ss', str(at), '-i', str(source), '-frames:v', '1', str(dest)],
                   check=True, timeout=60, env=env)
    return Image.open(dest).convert('RGB')


def new_layout(publisher, date):
    im = Image.new('RGBA', CANVAS, BG)
    d = ImageDraw.Draw(im)
    if POP:
        d.polygon([(1516,0),(1919,0),(1919,1080),(1630,1080)],fill='#241329')
        for py in range(110,1050,28):
            for px in range(1540,1910,28):
                d.ellipse((px,py,px+3,py+3),fill='#59334f')
        d.polygon([(0,0),(450,0),(415,112),(0,112)],fill='#ffda45')
        d.polygon([(0,984),(550,984),(515,1080),(0,1080)],fill='#ffda45')
        d.rounded_rectangle((1538,86,1896,1038),radius=22,outline='#ff4d98',width=4)
    d.rectangle((0, 0, 1919, 7), fill=ACCENT)
    if POP:
        text(d,(34,26),'KLIPPINGSA',48,color='#111018',bold=True,width=390)
        text(d,(480,26),publisher,36,bold=True,width=1000)
    else:
        text(d, (40, 24), publisher, 44, bold=True, width=1450)
    text(d, (480 if POP else 40, 80), date, 32, color=MUTED, width=1410 if not POP else 1000)
    x, y, w, h = SOURCE_RECT
    d.rectangle((x, y, x + w - 1, y + h - 1), fill=(0, 0, 0, 0))
    d.line((1520, 100, 1520, 1040), fill='#344253', width=2)
    text(d, (36, 1000), 'THE CLIPS. THE CHAT.' if POP else 'KLIPPING SA', 34,
         color='#111018' if POP else ACCENT, bold=True, width=1450)
    if POP:
        text(d,(620,1002),'WHAT’S YOUR TAKE?',34,color='#ff72ae',bold=True,width=830)
    return im


def main():
    global OUT, REVIEW, POP
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--style',choices=('classic','pop'),default='classic')
    args=parser.parse_args()
    POP=args.style=='pop'
    if POP:
        OUT=BASE/'assets/entertainment_v1'
        REVIEW=BASE/'research/entertainment_v1_visual_review.json'
    OUT.mkdir(parents=True, exist_ok=True)
    REVIEW.parent.mkdir(parents=True, exist_ok=True)
    s1 = BASE / 'downloads/RjawHS6bJ7I.mp4'
    native = json.loads((BASE / 'research/U2dDsitP-bo_840_950_native1080_source.json').read_text())
    position = json.loads((BASE / 'research/U2dDsitP-bo_2038_2060_native1080_source.json').read_text())
    s2 = Path(native['path'])
    if sha(s2) != native['sha256']:
        raise ValueError('Native source hash changed')
    if sha(position['path']) != position['sha256']:
        raise ValueError('Position source hash changed')
    portrait_source = frame(s2, 60, OUT / 'ep49_source_local60.png')
    portrait = portrait_source.crop((570, 60, 1350, 1020)).resize((300, 370), Image.Resampling.LANCZOS)
    call_source = frame(s1, 39, OUT / 'call_source_local39.png')
    question_image = call_source.crop((0, 640, 1056, 1234)).resize((320, 180), Image.Resampling.LANCZOS)
    # Actual source publisher mark: a source-image crop, not a generated cover.
    logo = portrait_source.crop((1510, 0, 1920, 240))
    logo = ImageOps.contain(logo, (320, 190), Image.Resampling.LANCZOS)
    assets = []

    def save(im, name, role, image_basis):
        p = OUT / (name + '.png')
        im.save(p)
        assets.append({'id': name, 'path': str(p), 'sha256': sha(p),
                       'canvas': list(CANVAS), 'source_rect': SOURCE_RECT,
                       'content_rect': CONTENT_RECT, 'source_rect_alpha': 0,
                       'role': role, 'image_basis': image_basis,
                       'review_status': 'APPROVED_SAFE_SAMPLES',
                       'review_scope': 'Root inspected layout preview; pending final motion and audiovisual review'})

    roles = [('call_hook', 'THE PHONE CALL'), ('call_context', 'CALL CONTEXT'),
             ('call_earlier', 'EARLIER IN CALL'), ('call_question', 'THE QUESTION'),
             ('call_later', 'LATER IN CALL'), ('call_reply', 'THE REPLY')]
    for name, role in roles:
        publisher = ('KLIPPINGSA CONTEXT  •  MUSIC PULSE CALL' if name == 'call_context'
                     else 'MUSIC PULSE  •  EXTENDED EXCERPT' if name=='call_reply'
                     else 'MUSIC PULSE  •  PUBLISHED CALL')
        im = new_layout(publisher, '3 NOVEMBER 2026')
        d = ImageDraw.Draw(im)
        text(d, (1558, 100), role, 32, color=ACCENT, bold=True, width=312)
        text(d, (1558, 170), 'L-Tido', 48, bold=True, width=312)
        text(d, (1558, 235), 'Caller offscreen', 32, color=MUTED, width=312)
        im.paste(portrait, (1558, 335))
        text(d, (1558, 730), 'LATER EP49 FRAME\n11 NOV 2026', 32, color=MUTED, width=312)
        save(im, name, role, {'source': str(s2), 'source_sha256': native['sha256'],
                              'local_time': 60, 'absolute_time': 900,
                              'crop_xyxy': [570, 60, 1350, 1020],
                              'meaning': 'Later episode image, not a visible caller in call footage'})

    im = new_layout('KLIPPINGSA COMMENTARY  •  LATER EP49', 'L-TIDO PODCAST  •  11 NOVEMBER 2026')
    d = ImageDraw.Draw(im)
    y = text(d, (1558, 100), 'TWO SEPARATE ISSUES', 32, color=ACCENT, bold=True, width=312)
    y = text(d, (1558, y + 36), 'CALL:\nDon Design question', 36, bold=True, width=312)
    y = text(d, (1558, y + 40), 'EP49:\nNew Gen claim', 36, bold=True, width=312)
    im.paste(question_image, (1554, 690))
    text(d, (1558, 895), 'EARLIER CALL FRAME\n3 NOV 2026', 32, color=MUTED, width=312)
    save(im, 'lp_bridge', 'Separate issue bridge', {'source': str(s1), 'source_sha256': sha(s1),
          'local_time': 39, 'crop_xyxy': [0, 640, 1056, 1234], 'speaker_identity_asserted': False})

    for name, role, label in [('lp_response', 'HIS RESPONSE', 'New Gen claim'),
                              ('lp_position', 'HIS POSITION', 'His account')]:
        im = new_layout('L-TIDO PODCAST  •  EP49', '11 NOVEMBER 2026')
        d = ImageDraw.Draw(im)
        text(d, (1558, 100), role, 36, color=ACCENT, bold=True, width=312)
        text(d, (1558, 230), label, 40, bold=True, width=312)
        im.paste(logo, (1554, 460))
        text(d, (1558, 690), 'SOURCE PUBLISHER\nEP49 • 11 NOV 2026', 32, color=MUTED, width=312)
        save(im, name, role, {'source': str(s2), 'source_sha256': native['sha256'],
             'local_time': 60, 'crop_xyxy': [1510, 0, 1920, 240],
             'meaning': 'Actual source publisher mark; no repeated host portrait'})

    crop_rows = []
    plans = [('single', [0, 480, 1056, 594], [.68, 4, 8.9, 13.94, 15.6]),
             ('top', [0, 0, 1056, 594], [16, 20, 29, 97.5, 99]),
             ('middle', [0, 640, 1056, 594], [36.8, 39, 40.7])]
    tiles = []
    for group, roi, times in plans:
        for at in times:
            src = frame(s1, at, OUT / f'review_source_{group}_{at:g}.png')
            x, y, w, h = roi
            cropped = src.crop((x, y, x + w, y + h))
            p = OUT / f'review_crop_{group}_{at:g}.jpg'
            cropped.save(p, quality=94)
            tile = Image.new('RGB', (800, 286), BG)
            tile.paste(ImageOps.contain(src, (190, 252)), (0, 32))
            tile.paste(cropped.resize((448, 252)), (205, 32))
            ImageDraw.Draw(tile).text((8, 5), f'{group} • source {at:g}s • requested crop', font=font(20), fill=FG)
            tiles.append(tile)
            crop_rows.append({'source': str(s1), 'source_sha256': sha(s1),
                              'source_local_time': at, 'crop_roi_xywh': roi,
                              'preview_path': str(p), 'preview_sha256': sha(p),
                              'status': ('REJECTED_SAMPLE' if group == 'top' and at in (97.5, 99)
                                         else 'APPROVED_SAFE_SAMPLES'),
                              'review_scope': 'Root inspected these sampled crop pairs only'})
    sheet = Image.new('RGB', (1600, ((len(tiles) + 1) // 2) * 286), BG)
    for i, tile in enumerate(tiles):
        sheet.paste(tile, ((i % 2) * 800, (i // 2) * 286))
    cp = OUT / 'requested_source_crop_pairs.jpg'
    sheet.save(cp, quality=94)
    layout_sheet = Image.new('RGB', (1280, ((len(assets)+1)//2) * 390), BG)
    for i, asset in enumerate(assets):
        tile = Image.new('RGB', (640, 390), BG)
        preview = Image.open(asset['path']).convert('RGB').resize((640, 360))
        tile.paste(preview, (0, 30))
        ImageDraw.Draw(tile).text((8, 4), asset['id'], font=font(20), fill=FG)
        layout_sheet.paste(tile, ((i % 2) * 640, (i // 2) * 390))
    layout_contact = OUT / 'live_layout_contact.jpg'
    layout_sheet.save(layout_contact, quality=94)
    data = {'status': 'APPROVED_SAFE_SAMPLES', 'generated_offline': True,
            'review_scope': 'Root approved layout previews and listed safe sampled crops. Rejected top crops at 97.5s and 99s are excluded; later-answer segment will be omitted. Not full motion, audiovisual or publication approval.',
            'review_instruction': 'Use per-sample status; do not interpret overall status as blanket crop approval.',
            'canvas': list(CANVAS), 'source_rect': SOURCE_RECT,
            'content_rect': CONTENT_RECT, 'font_path': str(FONT), 'font_sha256': sha(FONT),
            'font_sizes_px': {'publisher': 44, 'date': 32, 'caller_name': 48, 'provenance': 32},
            'sources': [native, position], 'assets': assets, 'crop_samples': crop_rows,
            'crop_contact': str(cp), 'layout_contact': str(layout_contact),
            'chief_sample_observations': [
                {'source_local_time': 97.5, 'roi': [0, 0, 1056, 594],
                 'finding': 'REJECTED: standing phone-holder head outside top crop. Root will omit later-answer segment.'},
                {'source_local_time': 99, 'roi': [0, 0, 1056, 594],
                 'finding': 'REJECTED: top crop shows empty chair. Root will omit later-answer segment.'},
                {'source_local_time': 36.8, 'roi': [0, 640, 1056, 594],
                 'finding': 'Face remains visible; raised hand extends beyond top edge. Sample review only.'}],
            'limitations': ['Requested ROI is not approved by generation.',
            'Only sampled frames; no listening, motion or final layout approval.',
            'Transparent source rectangle must be populated with live source video.']}
    REVIEW.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'assets': len(assets), 'crop_samples': len(crop_rows), 'review': str(REVIEW)}))


if __name__ == '__main__':
    main()
