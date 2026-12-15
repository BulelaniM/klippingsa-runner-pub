"""Prepare truthful private metadata from measured timelines, never publish."""
import re
from newsroom.common import finite,public_link

CHAPTER_RULE_SOURCE='https://support.google.com/youtube/answer/9884579?hl=en-GB'

def chapters(timeline,duration):
    duration=finite(duration,.1,100000)
    rows=[]
    for row in timeline:
        if row.get('timing_verified') is not True:raise ValueError('RENDERED_TIMING_REQUIRED')
        at=finite(row['start'],0,duration);label=str(row.get('label','')).strip()
        if not label:raise ValueError('CHAPTER_LABEL_REQUIRED')
        rows.append((at,label))
    if len(rows)<3 or rows[0][0]!=0 or rows!=sorted(rows) or any(b[0]-a[0]<10 for a,b in zip(rows,rows[1:])) or duration-rows[-1][0]<10:
        return {'status':'NEEDS_REVIEW','lines':[],'rule_source':CHAPTER_RULE_SOURCE}
    lines=[]
    for at,label in rows:
        seconds=int(at);hours,seconds=divmod(seconds,3600);minutes,seconds=divmod(seconds,60)
        stamp=f'{hours}:{minutes:02d}:{seconds:02d}' if hours else f'{minutes:02d}:{seconds:02d}'
        lines.append(stamp+' '+label)
    return {'status':'VERIFIED_OFFLINE','lines':lines,'rule_source':CHAPTER_RULE_SOURCE,'account_chapter_eligibility_verified':False}

def prepare(ledger,timeline,*,duration,channel,rendered_verified=False,thumbnails=()):
    if not rendered_verified:raise ValueError('VERIFIED_RENDERED_TIMELINE_REQUIRED')
    if not ledger['claims']:raise ValueError('CLAIMS_REQUIRED')
    uncertain=any(c['status']!='confirmed' for c in ledger['claims'].values())
    subject='The source record'
    titles=[subject+': what is reported',subject+': evidence and limits',subject+': questions and responses'] if uncertain else [subject+': what it states',subject+': documented context',subject+': the timeline']
    refs=list(dict.fromkeys(s['url'] for c in ledger['claims'].values() for s in c['sources']))
    chapter_data=chapters(timeline,duration)
    description='Source-led analysis. '+('Reported/alleged claims retain their qualifications.\n' if uncertain else 'A statement is not proof of guilt.\n')
    description+='\n'.join(chapter_data['lines'])+'\n\nSources and public records:\n'+'\n'.join(refs)
    return {'titles':titles,'description':description,'chapters':chapter_data,'thumbnails':list(thumbnails),
            'privacyStatus':'private','channel':channel,'comment_posted':False,'shorts_thumbnail_setter_assumed':False,
            'metadata_is_not_rights_clearance':True}
