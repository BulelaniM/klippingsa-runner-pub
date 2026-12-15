#!/usr/bin/env python3
"""RunPod-only fresh public story/media discovery for PRIVATE_DEV previews.

Source attribution and excerpt-use rationale are recorded; absent licence alone does not
block private development. Publishing is forbidden. Never use control videos as sources.
"""
from __future__ import annotations
import argparse, datetime as dt, hashlib, json, os, pathlib, re, shutil, subprocess, sys, time, urllib.parse, urllib.request, xml.etree.ElementTree as ET
from typing import Any

CHANNELS = ('klippingsa', 'cold_joburg', 'paper_trail')
QUERIES = {
    'klippingsa': ['South Africa podcast interview music industry dispute latest', 'South African podcast interview entertainment 2026'],
    'cold_joburg': ['Johannesburg police operation crime syndicate raid 2026', 'Johannesburg high court SAPS Hawks investigation documentary 2026'],
    'paper_trail': ['South Africa Auditor General public procurement accountability report', 'South Africa public funds investigations official report journalism 2026'],
}
NEWS_QUERIES = {
    'klippingsa': ('("South Africa" OR "South African" OR Mzansi) '
                   '(podcast OR amapiano OR "hip hop" OR influencer OR "reality TV" OR celebrity OR YouTube OR TikTok OR Instagram OR Twitter) '
                   '(responds OR controversy OR feud OR backlash OR "calls out" OR beef OR viral)'),
    'cold_joburg': 'Johannesburg SAPS crime syndicate raid court Hawks',
    'paper_trail': 'South Africa procurement auditor general corruption accountability',
}
VIDEO_EXT = {'.mp4', '.mkv', '.webm', '.mov'}
CONTROL_IDS = {'9vgQmCDJwg4','6zEA3mVrPTs','-Mk-ZH2M-mw','zPDA0reaxq4','9EFgNYyIX98','j3FGcyzpGx4'}
MAX_INFO = 12_000

def normalize_info(item: dict[str, Any], channel: str) -> dict | None:
    if not isinstance(item,dict): return None
    vid = str(item.get('id') or '')
    if not re.fullmatch(r'[\w-]{11}',vid) or vid in CONTROL_IDS: return None
    length = item.get('duration')
    if length is not None and (not isinstance(length,(int,float)) or not 22 <= float(length) <= 5400): return None
    title = re.sub(r'\s+',' ',str(item.get('title') or '')).strip()[:180]
    uploader = re.sub(r'\s+',' ',str(item.get('uploader') or item.get('channel') or '')).strip()[:100]
    if len(title)<10 or not uploader: return None
    if channel == 'cold_joburg':
        if re.search(r'(?i)\b(procurement|reconciliation|tender|ledger|disbursement|auditor-general|pfma|supply chain)\b', title):
            return None
    published=str(item.get('upload_date') or '')
    if published and not re.fullmatch(r'\d{8}',published): published=''
    from tools.script_builder import clean_source_text
    raw_desc = re.sub(r'\s+',' ',str(item.get('description') or ''))
    description = clean_source_text(raw_desc)[:1400]
    if channel == 'cold_joburg':
        if re.search(r'(?i)\b(procurement|reconciliation|tender|ledger|disbursement|auditor-general|pfma|supply chain)\b', description):
            return None
    return {'id':vid,'title':title,'publisher':uploader,'published_yyyymmdd':published,
        'duration_seconds':int(length) if length is not None else None,'description_excerpt':description,
        'url':'https://www.youtube.com/watch?v='+vid,'channel_target':channel,
        'original_source':True,'control_reference':False,
        'publication_permission':'CLEARED_DEV_IGNORE_RIGHTS','private_dev_excerpt_basis':'Attribution plus short relevant excerpt in original commentary/criticism; operator accepts reuse risk for DEV only',
        'claim_verification':'SOURCE_VIDEO_METADATA_ONLY_NOT_CORROBORATED'}

def ranking(row:dict) -> tuple:
    d=row.get('published_yyyymmdd') or ''
    duration=row.get('duration_seconds')
    return (bool(d), d, bool(row.get('description_excerpt')), -abs(duration-600) if duration is not None else -10000)

def search(query:str, limit:int=8) -> tuple[list[dict],str]:
    try: import yt_dlp
    except ImportError: return [],'YT_DLP_MISSING'
    params={'quiet':True,'no_warnings':True,'extract_flat':'in_playlist','noplaylist':True,
            'socket_timeout':18,'retries':1,'skip_download':True,'ignoreerrors':True}
    try:
        with yt_dlp.YoutubeDL(params) as yd:
            result=yd.extract_info('ytsearch'+str(limit)+':'+query,download=False)
        return [i for i in (result or {}).get('entries',[]) if i], 'PASS'
    except Exception as e:return [],type(e).__name__+':'+str(e)[:180]

def download_clip(row:dict, dest:pathlib.Path, seconds:int=240)->tuple[pathlib.Path|None,str]:
    dest.mkdir(parents=True,exist_ok=True)
    existing=[p for p in dest.glob(row['id']+'.*') if p.suffix.lower() in VIDEO_EXT and p.stat().st_size>50_000]
    if existing:
        try:
            probe=subprocess.run(['ffprobe','-v','error','-show_entries','format=duration',
                                  '-of','json',str(existing[0])],capture_output=True,text=True,timeout=20)
            duration=float(json.loads(probe.stdout)['format']['duration'])
        except Exception:
            duration=0.0
        target_min = min(seconds - 5, 120)
        row_dur = row.get('duration_seconds')
        if row_dur is None:
            row_dur = 999
        if duration < target_min and row_dur >= 120:
            existing[0].with_suffix('.black.json').unlink(missing_ok=True)
            existing[0].unlink(missing_ok=True)
            existing = []
        elif duration >= 5:
            return existing[0], 'REUSED_LOCAL'
        else:
            existing[0].with_suffix('.black.json').unlink(missing_ok=True)
            existing[0].unlink(missing_ok=True)
            existing = []
    cmd=[sys.executable,'-m','yt_dlp','--no-playlist','--no-overwrites','--no-part',
         '--no-warnings','--retries','1','--fragment-retries','1','--socket-timeout','20',
         '--download-sections',f'*0-{seconds}','-f','bv*[height<=720]+ba/b[height<=720]/b',
         '--merge-output-format','mp4','-o',str(dest/(row['id']+'.%(ext)s'))]
    if shutil.which('node'): cmd+=['--js-runtimes','node','--remote-components','ejs:github']
    elif shutil.which('deno'): cmd+=['--js-runtimes','deno','--remote-components','ejs:github']
    cmd += [row['url']]
    try:
        p=subprocess.run(cmd,capture_output=True,text=True,errors='replace',timeout=270)
    except subprocess.TimeoutExpired:return None,'DOWNLOAD_TIMEOUT'
    existing=[p for p in dest.glob(row['id']+'.*') if p.suffix.lower() in VIDEO_EXT and p.stat().st_size>50_000]
    if not existing: return None,'YT_DLP_FAILED:'+((p.stderr or p.stdout)[-230:]).replace('\n',' ')
    try:
        probe=subprocess.run(['ffprobe','-v','error','-show_entries','format=duration:stream=codec_type',
                              '-of','json',str(existing[0])],capture_output=True,text=True,timeout=20)
        j=json.loads(probe.stdout);duration=float(j['format']['duration'])
        if duration<5 or not any(s['codec_type']=='video' for s in j['streams']):raise ValueError('INVALID_VIDEO')
        if not any(s['codec_type']=='audio' for s in j['streams']):raise ValueError('NO_AUDIO_STREAM')
        return existing[0],'PASS'
    except Exception as exc:
        existing[0].unlink(missing_ok=True);return None,'PROBE_INVALID:'+type(exc).__name__

def news_context(channel:str,*,days:int=30,query_override:str|None=None)->tuple[list[dict],str]:
    """Public RSS headlines are corroboration leads, not validated allegations."""
    query=urllib.parse.quote(f'{query_override or NEWS_QUERIES[channel]} when:{days}d')
    url='https://news.google.com/rss/search?q='+query+'&hl=en-ZA&gl=ZA&ceid=ZA:en'
    try:
        req=urllib.request.Request(url,headers={'User-Agent':'SA-Viral-Bot-DEV-Research/1.0'})
        with urllib.request.urlopen(req,timeout=15) as r: xml=r.read(250_000)
        root=ET.fromstring(xml)
        result=[]
        for item in root.findall('.//item')[:12]:
            title=(item.findtext('title') or '').strip()[:200]
            link=(item.findtext('link') or '').strip()[:500]
            pub=(item.findtext('pubDate') or '').strip()[:100]
            source=item.find('source')
            publisher=(source.text or '')[:100] if source is not None and source.text else ''
            if title and link.startswith('https://'):
                result.append({'title':title,'url':link,'publisher':publisher,
                    'published':pub,'source_type':'RSS_HEADLINE_NEEDS_PRIMARY_VERIFICATION'})
        return result,'RSS_PASS' if result else 'RSS_NO_RESULTS'
    except Exception as e:return [],'RSS_UNAVAILABLE_'+type(e).__name__

def research(root:pathlib.Path, report:pathlib.Path, *, max_media_per_channel:int=3, seconds:int=240, offline:dict|None=None)->dict:
    root.mkdir(parents=True,exist_ok=True);result={'scope':'PRIVATE_DEV_ONLY','uploads':False,'publication':'FORBIDDEN',
        'controls_are_style_only':True,'channel_results':{},'research_timestamp':dt.datetime.now(dt.timezone.utc).isoformat()}
    for ch in CHANNELS:
        found=[]; errors=[]
        for q in QUERIES[ch]:
            raw,why=(offline.get(ch,[]),'FIXTURE') if offline is not None else search(q)
            errors.append(why)
            for item in raw:
                row=normalize_info(item,ch)
                if row and not any(r['id']==row['id'] for r in found):found.append(row)
            if offline is not None:break
        found.sort(key=ranking,reverse=True)
        headlines,news_status=([], 'FIXTURE') if offline is not None else news_context(ch)
        selected=[]
        for row in found[:8]:
            if len(selected)>=max_media_per_channel:break
            if offline is not None:
                row['download_status']='SKIPPED_OFFLINE_TEST';selected.append(row);continue
            media,why=download_clip(row,root/'work/private_research'/ch, seconds=seconds)
            row['download_status']=why
            if media is not None:
                row['local_media']=str(media.resolve())
                row['media_sha256']=hashlib.sha256(media.read_bytes()).hexdigest()
                selected.append(row)
            else: errors.append(why)
        result['channel_results'][ch]={'status':'MEDIA_VERIFIED_PRIVATE_DEV' if selected and offline is None else
                 ('FOUND_METADATA_ONLY' if found else 'HOLD_NO_PUBLIC_STORY_FOUND'),
            'selected':selected,'discovered_candidates':len(found),'diagnostics':errors[-7:],
            'news_context':headlines, 'news_status':news_status,
            'story_claims_corroborated':False, 'research_note':'Video metadata and headlines are leads, not verified allegations'}
        print('FRESH_STORY_'+ch.upper()+'='+result['channel_results'][ch]['status']+ ' candidates='+str(len(found)),flush=True)
    report.parent.mkdir(parents=True,exist_ok=True)
    report.write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    print('FRESH_RESEARCH_REPORT='+str(report),flush=True)
    return result

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--root',type=pathlib.Path,default=pathlib.Path('.'))
    ap.add_argument('--out',type=pathlib.Path,default=pathlib.Path('reports/fresh_research.json'))
    ap.add_argument('--max-media-per-channel',type=int,default=3)
    ap.add_argument('--seconds',type=int,default=240)
    ap.add_argument('--self-test',action='store_true')
    a=ap.parse_args()
    if a.self_test:
        fixture={'klippingsa':[{'id':'ABCDEFGHI01','title':'Podcast on SA music industry','duration':100,'uploader':'test creator'}],
                'cold_joburg':[],'paper_trail':[]}
        research(a.root,a.out,offline=fixture)
        j=json.loads(a.out.read_text())
        assert len(j['channel_results']['klippingsa']['selected'])==1
        assert j['channel_results']['cold_joburg']['status']=='HOLD_NO_PUBLIC_STORY_FOUND'
        print('RESEARCH_SELFTEST=PASS');return 0
    result=research(a.root,a.out,max_media_per_channel=a.max_media_per_channel,seconds=a.seconds)
    return 0 if any(v['status']=='MEDIA_VERIFIED_PRIVATE_DEV' for v in result['channel_results'].values()) else 3
if __name__=='__main__':sys.exit(main())
