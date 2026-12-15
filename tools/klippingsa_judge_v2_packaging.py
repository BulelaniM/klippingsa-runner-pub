"""Offline, actual-source-frame packaging for KlippingSA judge_v2. No upload."""
from pathlib import Path
import hashlib
import json
from PIL import Image, ImageDraw, ImageFont, ImageOps

BASE = Path('D:/SA_Viral_Bot/KlippingSA/story_first_refresh_20261117')
OUT = BASE / 'assets/judge_v2'


def digest(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def font(size, bold=True):
    name = 'arialbd.ttf' if bold else 'arial.ttf'
    return ImageFont.truetype('C:/Windows/Fonts/' + name, size)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    call_path = OUT / 'review_source_middle_39.png'
    response_path = OUT / 'ep49_source_local60.png'
    call = Image.open(call_path).convert('RGB')
    response = Image.open(response_path).convert('RGB')
    # The phone-holder is a participant/listener, not a visual identification of caller.
    call_top = call.crop((0, 0, 1056, 594))
    im = Image.new('RGB', (1280, 720), '#0b121c')
    im.paste(ImageOps.fit(call_top, (620, 349)), (0, 110))
    # Complete landscape frame preserves the actual source publisher logo.
    im.paste(ImageOps.contain(response, (640, 360)), (640, 110))
    d = ImageDraw.Draw(im)
    yellow = '#ffda45'
    d.rectangle((620, 0, 639, 719), fill=yellow)
    d.rectangle((0, 0, 619, 109), fill='#0b121c')
    d.text((22, 10), 'THE CALL • 3 NOV', font=font(34), fill=yellow)
    d.rectangle((640, 0, 1279, 110), fill='#0b121c')
    d.text((665, 18), 'LATER EP49 • 11 NOV', font=font(34), fill=yellow)
    d.text((665, 62), 'L-Tido’s separate denial', font=font(30, False), fill='white')
    d.rectangle((0, 528, 1279, 719), fill='#0b121c')
    d.text((28, 550), 'ONE CALL.', font=font(70), fill='white')
    d.text((28, 628), 'A DIFFERENT CLAIM.', font=font(58), fill=yellow)
    d.text((1260, 692), 'KLIPPING SA', anchor='rs', font=font(25), fill='#c0cbd8')
    thumb = OUT / 'packaging_long_thumbnail.png'
    im.save(thumb)

    urls = ['https://www.youtube.com/watch?v=RjawHS6bJ7I',
            'https://www.youtube.com/watch?v=U2dDsitP-bo']
    title = 'A call, a question, and a different reply'
    short_title = '“This guy is beefing alone” — the Music Pulse call'
    description = (
        'A Music Pulse call published on 3 November 2026 includes a caller’s account of a dispute '
        'and a question about Don Design. In an episode published on 11 November, L-Tido addresses '
        'a separate claim about directing New Gen’s comments. His later denial is not presented as '
        'an answer to the Don Design question. These are attributed public statements.\n\n'
        'Sources:\nMusic Pulse / Podcast and Chill Network — published 3 November 2026:\n' + urls[0] +
        '\nL-Tido Podcast, EPISODE 49 ADDRESSING NOTA — published 11 November 2026:\n' + urls[1])
    short_description = (
        'An intact passage from the Music Pulse call published on 3 November 2026, '
        'in which the caller describes the dispute. The people visible in the studio are not '
        'identified as the offscreen caller. The quotation is not assigned to a named speaker '
        'by this title.\n\nSource: Music Pulse / Podcast and Chill Network\n' + urls[0])
    data = {
        'channel': 'klippingsa', 'revision': 'judge_v2', 'status': 'DRAFT_NOT_FOR_UPLOAD',
        'upload_enabled': False, 'publish_enabled': False,
        'long': {'title': title, 'description': description,
                 'thumbnail_path': str(thumb), 'thumbnail_sha256': digest(thumb),
                 'thumbnail_canvas': [1280, 720],
                 'thumbnail_text': ['THE CALL • 3 NOV', 'LATER EP49 • 11 NOV',
                                    'L-Tido’s separate denial', 'ONE CALL.', 'A DIFFERENT CLAIM.']},
        'short': {'title': short_title, 'description': short_description,
                  'source_range_seconds': [13.94, 29.30], 'quote_speaker_identity_asserted': False},
        'source_urls': urls,
        'timeline': [{'date': '2026-11-03', 'basis': 'Official source publication date', 'url': urls[0]},
                     {'date': '2026-11-11', 'basis': 'Official EP49 publication date', 'url': urls[1]}],
        'source_frames': [
            {'path': str(call_path), 'sha256': digest(call_path), 'source_url': urls[0],
             'source_local_time_seconds': 39, 'use': 'Actual studio phone-holder; no caller face identification'},
            {'path': str(response_path), 'sha256': digest(response_path), 'source_url': urls[1],
             'source_local_time_seconds': 60, 'source_absolute_time_seconds': 900,
             'use': 'Actual later EP49 frame, separately dated; source logo preserved'}],
        'claim_limits': ['Dates describe publication, not independently established recording dates.',
                         'The first call quotation is not assigned to L-Tido by the Short title.',
                         'The later New Gen denial is a separate issue, not a response to the Don Design question.',
                         'No claim of proven wrongdoing, resolved dispute, or trend velocity.'],
        'approval': {'full_audiovisual_review': 'OUTSTANDING',
                     'full_editorial_review': 'OUTSTANDING', 'publication_approval': 'NOT_REQUESTED',
                     'thumbnail_visual_review': 'INSPECTED_STILL_LAYOUT_ONLY',
                     'thumbnail_visual_review_scope': 'Actual thumbnail inspected for readable dates/text, visible faces and separately labelled source episodes; not final audiovisual/editorial approval'}}
    (OUT / 'packaging.json').write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    markdown = ('# KlippingSA judge_v2 packaging draft\n\n'
                'Publishing and uploads remain disabled. Full audiovisual and editorial approval are outstanding.\n\n'
                '## Long\n\n' + title + '\n\n' + description + '\n\n'
                'Thumbnail: packaging_long_thumbnail.png (1280×720), made only from actual source frames.\n\n'
                '## Short\n\n' + short_title + '\n\n' + short_description + '\n\n'
                'Source passage: 13.94–29.30 seconds. Publication dates are not recording-date claims. '
                'The title does not assign the quote to L-Tido or identify a visible studio participant as the caller.\n')
    (OUT / 'packaging.md').write_text(markdown, encoding='utf-8')
    print(json.dumps({'thumbnail': str(thumb), 'json': str(OUT / 'packaging.json'),
                      'markdown': str(OUT / 'packaging.md')}))


if __name__ == '__main__':
    main()
