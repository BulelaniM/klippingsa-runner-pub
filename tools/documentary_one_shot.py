#!/usr/bin/env python3
"""Paper Trail: bounded evidence-led research, media-candidate QC, local AV proof queue.

No paid providers, uploading, publishing, cloud execution, or production writes.
No soundbite is certified without independent audiovisual review.
"""
from __future__ import annotations
import argparse
from collections import Counter, deque
from datetime import datetime, timezone
from html.parser import HTMLParser
from html import escape
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import time
from typing import Any
from urllib.parse import urljoin, urlparse, parse_qs
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError

DEV_NAME = 'sa_viral_bot_dev_planv2_gate_20261014_172223'
# A deliberately small free/public-source list; never permit Gemini/paid API hosts.
ALLOWED_HOSTS = (
    'gov.za', 'siu.org.za', 'sabcnews.com', 'saflii.org', 'judiciary.org.za',
    'parliament.gov.za', 'agsa.co.za', 'npa.gov.za', 'gauteng.gov.za'
)
DOC_WORDS = ('proclamation', 'special tribunal', 'preservation order', 'forfeiture order',
             'investigation report', 'interim report', 'judgment', 'judgement',
             'court order', 'affidavit', 'audit report', 'asset recovery', 'procurement')


def stamp():
    return datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')


def write_json(path: Path, content: Any):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content, indent=2, ensure_ascii=False), encoding='utf-8')


def normalize(s):
    return re.sub(r'\s+', ' ', str(s or '')).strip()


def safe_public_url(url):
    try:
        x = urlparse(url)
        host = (x.hostname or '').lower().rstrip('.')
        return (x.scheme == 'https' and bool(host) and x.username is None and x.password is None
                and x.port in (None, 443) and any(host == d or host.endswith('.' + d) for d in ALLOWED_HOSTS))
    except ValueError:
        return False


def safe_video_id(url):
    try:
        p = urlparse(url.strip())
    except (ValueError, AttributeError):
        return None
    h = (p.hostname or '').lower().rstrip('.')
    path = p.path.strip('/')
    vid = None
    if h in ('youtube.com','www.youtube.com','m.youtube.com','youtube-nocookie.com','www.youtube-nocookie.com'):
        if path == 'watch':
            vid = parse_qs(p.query).get('v', [None])[0]
        elif path.startswith(('embed/', 'shorts/', 'live/')):
            vid = path.split('/')[1]
    elif h == 'youtu.be':
        vid = path.split('/')[0]
    return vid if vid and re.fullmatch(r'[A-Za-z0-9_-]{11}', vid) else None


def video_candidates(probe):
    source_lookup = {s.get('source_id'): s for s in probe.get('sources',[]) if s.get('source_id')}
    result = {}
    for item in probe.get('source_video_candidates', []):
        vid = safe_video_id(item.get('url', ''))
        if not vid:
            continue
        sid = item.get('source_id')
        if vid not in result:
            result[vid] = {'video_id': vid, 'url': f'https://www.youtube.com/watch?v={vid}',
                           'originating_source_ids': [], 'originating_pages': [],
                           'originating_evidence_status': 'CANDIDATE_NOT_AV_VERIFIED',
                           'clip_timestamps': None, 'speaker_verified': False,
                           'usable_excerpt_verified': False}
        if sid and sid not in result[vid]['originating_source_ids']:
            result[vid]['originating_source_ids'].append(sid)
            origin = source_lookup.get(sid, {})
            result[vid]['originating_pages'].append({'source_id': sid, 'url': origin.get('url'),
                                                     'title': origin.get('title')})
    return list(result.values())


def issue_priority(term):
    t = normalize(term).lower()
    if any(w in t for w in DOC_WORDS):
        return 100, 'PRIMARY_DOCUMENT'
    if re.search(r'\b(?:r\s*\d[\d\s,.]*(?:million|billion|m|bn)?|contract|invoice|payment)\b', t):
        return 85, 'FINANCIAL_RECORD'
    if re.search(r'\b(?:court|prosecut|testimon|whistleblower|denial|reply|contradiction)\b', t):
        return 80, 'COMPETING_ACCOUNTS'
    return 55, 'ENTITY_RELATIONSHIP'


def make_worklist(probe, max_items=18):
    rows = []
    seen = set()
    evidence = {s.get('source_id'): s for s in probe.get('sources', []) if s.get('source_id')}
    for lead in probe.get('lead_candidates', []):
        term = normalize(lead.get('term'))
        sid = lead.get('source_id')
        src = evidence.get(sid, {})
        if not term or not sid or not src or src.get('relevance') not in ('case_specific_candidate','case_specific'):
            continue
        key = (term.casefold(), lead.get('type'))
        if key in seen:
            continue
        seen.add(key)
        priority, kind = issue_priority(term)
        # A worklist is a plan, not evidence that research was performed.
        rows.append({'lead': term, 'kind': kind, 'priority': priority,
                     'source_id': sid, 'source_url': src.get('url'), 'status':'UNRESOLVED',
                     'research_question': f'Which primary records or original statements independently establish the role and chronology of {term}?',
                     'suggested_queries': [f'"{term}" document official original',
                                           f'"{term}" correction denial response evidence'],
                     'verified_finding': False})
    rows.sort(key=lambda r: (-r['priority'], r['lead'].lower()))
    for i, row in enumerate(rows[:max_items], 1):
        row['task_id'] = f'LEAD-{i:03d}'
    return rows[:max_items]


def candidate_excerpts(text, question, max_sentences=8):
    # Candidate passages only; page body text is not independent verification.
    words = [w.lower() for w in re.findall(r'[A-Za-z]{5,}', question)]
    common = {'about','could','what','public','evidence','establish','involved','where','people',
              'and','response','irregularities','hospital','procurement'}
    anchors = [w for w in words if w not in common]
    sentences = re.split(r'(?<=[.!?])\s+', normalize(text))
    scored = []
    for sentence in sentences:
        if not (45 <= len(sentence) <= 950):
            continue
        lower = sentence.lower()
        points = 0
        if any(a in lower for a in anchors):
            points += 3
        if any(w in lower for w in DOC_WORDS):
            points += 2
        if re.search(r'\bR\s*\d', sentence):
            points += 1
        if any(x in lower for x in ('home |', 'skip to content', 'privacy policy', 'most read',
                                   'menu south africa', 'cookie')):
            points -= 8
        if points >= 3:
            scored.append((points, sentence))
    scored.sort(key=lambda item: -item[0])
    uniq, result = set(), []
    for score, sent in scored:
        key = sent[:70].casefold()
        if key in uniq:
            continue
        uniq.add(key)
        result.append({'quote_candidate': sent[:600], 'score': score,
                       'verification': 'SOURCE_EXCERPT_REQUIRES_CLAIM_CHECK'})
        if len(result) >= max_sentences:
            break
    return result


class SourceHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ignore = 0
        self.nodes = []
        self.links = []
        self._in_link = False
        self._link_text = []
        self._url = ''
        self.meta = {}
    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ('script', 'style', 'noscript'):
            self.ignore += 1
        if tag == 'iframe' and attrs.get('src'):
            self.links.append((attrs['src'], 'embedded_video'))
        if tag == 'a':
            self._in_link = True
            self._url = attrs.get('href', '')
            self._link_text = []
        if tag == 'meta':
            name = attrs.get('property') or attrs.get('name')
            if name and attrs.get('content'):
                self.meta.setdefault(name.lower(), attrs['content'])
    def handle_endtag(self, tag):
        if tag in ('script','style','noscript') and self.ignore:
            self.ignore -= 1
        if tag == 'a' and self._in_link:
            self.links.append((self._url, normalize(' '.join(self._link_text))))
            self._in_link = False
    def handle_data(self, data):
        if self.ignore:
            return
        t = normalize(data)
        if t:
            self.nodes.append(t)
            if self._in_link:
                self._link_text.append(t)


def parse_html(data: bytes, url: str):
    p = SourceHTML()
    p.feed(data.decode('utf-8', 'replace'))
    text = normalize(' '.join(p.nodes))[:35000]
    linked, video_urls = [], []
    for raw, label in p.links:
        u = urljoin(url, raw).split('#')[0]
        vid = safe_video_id(u)
        if vid:
            video_urls.append('https://www.youtube.com/watch?v='+vid)
        elif safe_public_url(u):
            linked.append((u, label))
    # Embedded links may appear in JSON as escaped HTML, without an iframe tag.
    html = data.decode('utf-8','replace').replace('\\/', '/')
    for vid in re.findall(r'(?:youtube\.com/(?:watch\?v=|embed/)|youtu\.be/)([A-Za-z0-9_-]{11})', html):
        video_urls.append('https://www.youtube.com/watch?v='+vid)
    return {'text': text, 'links': linked, 'video_urls':sorted(set(video_urls)), 'date_hint':p.meta.get('article:published_time') or p.meta.get('datepublished'),
            'title':p.meta.get('og:title') or text[:130]}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, hdrs, newurl):
        return None


class BudgetHTTP:
    """Only this module's HTTP requests are counted. Video-platform networking is disabled."""
    def __init__(self, max_requests=12, max_bytes=8_000_000, max_seconds=90):
        self.max_requests = max_requests
        self.max_bytes = max_bytes
        self.max_seconds = max_seconds
        self.start = time.monotonic()
        self.requests = 0
        self.bytes = 0
        self.history = []
        self.last_host = {}
        self.opener = build_opener(NoRedirect())
    def fetch(self, url, limit=1_250_000):
        for _ in range(3):
            if time.monotonic() - self.start >= self.max_seconds:
                raise RuntimeError('HOLD_HTTP_TIME_LIMIT')
            if self.requests >= self.max_requests:
                raise RuntimeError('HOLD_HTTP_REQUEST_LIMIT')
            if not safe_public_url(url):
                raise RuntimeError('HOLD_HOST_NOT_ALLOWLISTED')
            host = urlparse(url).hostname
            info = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
            if not info or not all(ipaddress.ip_address(i[4][0]).is_global for i in info):
                raise RuntimeError('HOLD_NON_PUBLIC_DNS_ADDRESS')
            elapsed = time.monotonic() - self.last_host.get(host, 0)
            if elapsed < 2:
                time.sleep(2-elapsed)
            self.last_host[host] = time.monotonic()
            self.requests += 1
            try:
                with self.opener.open(Request(url, headers={'User-Agent':'PaperTrailCaseResearch/1.0',
                        'Accept':'text/html,application/pdf'}), timeout=12) as response:
                    size = min(limit, self.max_bytes-self.bytes)
                    if size <= 0:
                        raise RuntimeError('HOLD_HTTP_BYTE_LIMIT')
                    data = response.read(size+1)
                    self.bytes += len(data)
                    if len(data)>size:
                        raise RuntimeError('HOLD_SINGLE_ITEM_OR_TOTAL_BYTE_LIMIT')
                    self.history.append({'url':url,'bytes':len(data),'status':int(response.status)})
                    return data, response.headers.get('Content-Type',''), url
            except HTTPError as exc:
                if exc.code in (301,302,303,307,308):
                    target = urljoin(url, exc.headers.get('Location',''))
                    self.history.append({'url':url,'status':exc.code,'bytes':0})
                    url = target
                    continue
                self.history.append({'url':url,'status':exc.code,'bytes':0})
                raise
        raise RuntimeError('HOLD_TOO_MANY_REDIRECTS')


def link_score(link, label, question):
    qterms = [w.casefold() for w in re.findall(r'[A-Za-z]{5,}', question) if w.casefold() not in {'could','public','what','about','establish'}]
    whole = (link + ' ' + label).casefold()
    score = sum(3 for w in qterms if w in whole)
    score += sum(3 for w in DOC_WORDS if w in whole)
    score += 2 if '.pdf' in whole else 0
    if any(w in whole for w in ('login','jobs','careers','privacy','contact','facebook','twitter','subscribe')):
        score -= 100
    return score


def extract_new_research_leads(text, source_id):
    """Turn fetched evidence into fresh, source-anchored questions, never findings."""
    result = []
    seen = set()
    pattern = re.compile(
        r"\b(?:Proclamation(?:\s+No\.?)?\s+[Rr]?\s*\d+(?:\s+of\s+\d{4})?|"
        r"Special\s+Tribunal\s+(?:order|judg(?:e)?ment)|"
        r"(?:preservation|forfeiture|procurement|court)\s+order|"
        r"(?:interim|final|audit|investigation)\s+report|"
        r"case\s+(?:number|no\.)\s*[A-Z0-9./-]{4,})\b",re.I)
    for m in pattern.finditer(text[:35000]):
        term = normalize(m.group(0))
        key = term.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append({'type':'DOCUMENT_OR_ORDER','term':term,'source_id':source_id,
                       'context_excerpt':normalize(text[max(0,m.start()-95):min(len(text),m.end()+155)])[:280],
                       'status':'TO_INVESTIGATE'})
        if len(result)>=12:
            break
    financial = re.compile(r'\bR\s*\d[\d,]*(?:\.\d+)?\s*(?:billion|million|thousand|bn|m)?\b',re.I)
    for m in financial.finditer(text[:35000]):
        around = normalize(text[max(0,m.start()-110):min(len(text),m.end()+140)])
        if len(around)<45:
            continue
        key=('finance',m.group(0).casefold(),around[:70].casefold())
        if key in seen:
            continue
        seen.add(key)
        result.append({'type':'MONETARY_CLAIM','term':m.group(0).strip(),'source_id':source_id,
                       'context_excerpt':around[:260], 'status':'AMOUNT_REQUIRES_TRANSACTION_MATCH'})
        if len(result)>=20:
            break
    return result


def live_follow(probe, max_requests=12):
    """Follow real linked pages and official documents; never conclude claims from snippets."""
    budget = BudgetHTTP(max_requests=max_requests)
    seeds = []
    for s in probe.get('sources', []):
        u = s.get('url')
        if s.get('relevance') == 'case_specific_candidate' and safe_public_url(u):
            seeds.append((u, 0, 'probe_recheck'))
    # Official primary sources first; alternate sources after.
    seeds.sort(key=lambda x: (0 if ('gov.za' in x[0] or 'siu.org.za' in x[0]) else 1, x[0]))
    seen, q = set(), deque(seeds[:5])
    fetched, failures, discovered_leads, discovered_videos = [], [], [], []
    while q and budget.requests < budget.max_requests and time.monotonic()-budget.start < 80:
        url, depth, reason = q.popleft()
        if url in seen:
            continue
        seen.add(url)
        try:
            data, mimetype, final_url = budget.fetch(url)
            if 'pdf' in mimetype.lower() or data.startswith(b'%PDF'):
                try:
                    from pypdf import PdfReader
                    import io
                    reader = PdfReader(io.BytesIO(data))
                    content = normalize(' '.join((p.extract_text() or '') for p in list(reader.pages)[:12]))[:35000]
                    page = {'title': url.rsplit('/',1)[-1], 'text':content, 'links':[], 'video_urls':[], 'date_hint':None}
                except Exception as exc:
                    failures.append({'url':url,'reason':'PDF_PARSE_UNAVAILABLE_OR_FAILED:' + type(exc).__name__})
                    continue
            else:
                page = parse_html(data, final_url)
            record = {'id':'FETCH-'+hashlib.sha256(final_url.encode()).hexdigest()[:12],
                      'url': final_url, 'title':page['title'],'fetched_at':stamp(),
                      'depth':depth,'reason':reason,'body_sha256':hashlib.sha256(data).hexdigest(),
                      'date_unverified':page['date_hint'],
                      'candidate_passages':candidate_excerpts(page['text'],probe.get('question','')),
                      'evidence_status':'FETCHED_CANDIDATE_NOT_INDEPENDENTLY_VERIFIED'}
            fetched.append(record)
            discovered_leads.extend(extract_new_research_leads(page['text'], record['id']))
            discovered_videos.extend({'url':u,'source_id':record['id'],'discovery':'live_source_embed'} for u in page.get('video_urls',[]))
            if depth < 2:
                links = sorted(((link_score(u,label,probe.get('question','')),u,label) for u,label in page['links']),reverse=True)
                for score, u, label in links[:20]:
                    if score < 6 or u in seen or any(u == x[0] for x in q):
                        continue
                    if len(q) >= 20:
                        break
                    q.append((u,depth+1,final_url))
        except Exception as exc:
            failures.append({'url':url,'reason':type(exc).__name__+':'+str(exc)[:100]})
    return {'records':fetched,'failures':failures,'new_lead_candidates':discovered_leads,
            'new_video_candidates':discovered_videos, 'request_count':budget.requests,
            'bytes_counted':budget.bytes,'history':budget.history,
            'max_requests':budget.max_requests,'max_bytes':budget.max_bytes,
            'max_seconds':budget.max_seconds,'unique_urls_attempted':len(seen),
            'note':'Only Python HTTP fetches counted; yt-dlp and other network routes are disabled.'}


def parse_vtt(text):
    def sec(a):
        p = a.replace(',','.').split(':')
        try:
            if len(p) == 3:
                return int(p[0])*3600+int(p[1])*60+float(p[2])
            if len(p) == 2:
                return int(p[0])*60+float(p[1])
        except ValueError:
            return None
        return None
    cues = []
    for block in re.split(r'\n\s*\n', text.replace('\r\n','\n')):
        lines = block.strip().splitlines()
        line = next((s for s in lines if '-->' in s), None)
        if not line:
            continue
        parts = line.split('-->')
        start = sec(parts[0].strip().split(' ')[0])
        end = sec(parts[1].strip().split(' ')[0]) if len(parts) > 1 else None
        if start is None or end is None or end <= start:
            continue
        i = lines.index(line)
        body = normalize(re.sub(r'<[^>]+>',' ', ' '.join(lines[i+1:])))
        if body:
            cues.append({'start_s':start,'end_s':end,'text':body})
    return cues


def match_subtitles(cues, anchors, duration=None):
    candidates=[]
    for start in range(len(cues)):
        chunk = cues[start:start+6]
        if not chunk or chunk[-1]['end_s']-chunk[0]['start_s']>25:
            continue
        words = normalize(' '.join(x['text'] for x in chunk)).casefold()
        matches=[x for x in anchors if x.casefold() in words]
        if len(set(matches)) < 2:
            continue
        a=max(0.0, chunk[0]['start_s']-0.75)
        b=chunk[-1]['end_s']+1.0
        if duration is not None:
            b=min(duration,b)
        if a>=b:
            continue
        candidate={'in_point_seconds':round(a,3),'out_point_seconds':round(b,3),
                   'timing_basis':'LOCAL_VTT_PROVISIONAL','quote_candidate':normalize(' '.join(x['text'] for x in chunk))[:480],
                   'matched_anchors':sorted(set(matches)),
                   'speaker_identity_verified':False,'context_av_verified':False,
                   'usable_excerpt_verified':False,
                   'status':'TIMED_TEXT_MATCH_REQUIRES_AUDIOVISUAL_REVIEW'}
        if not candidates or (candidate['in_point_seconds']-candidates[-1]['in_point_seconds'])>12:
            candidates.append(candidate)
        if len(candidates) >= 6:
            break
    return candidates


def run_cmd(args, timeout=25):
    result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, check=False)
    return result.returncode, result.stdout.decode('utf-8','replace'), result.stderr.decode('utf-8','replace')[-300:]


def prepare_local_av(media, vtt, video_id, out_dir, question):
    """Never claims a speaker is independently verified. Creates concrete review artifacts."""
    res={'status':'NO_LOCAL_MEDIA','av_verified':False,'review_required':True,'media_file':None,
         'clip_candidates':[], 'review_assets':[]}
    if not media:
        return res
    media=Path(media).resolve()
    if not media.is_file() or media.stat().st_size<=0:
        return dict(res,status='LOCAL_MEDIA_MISSING')
    if not video_id or not re.fullmatch(r'[A-Za-z0-9_-]{11}',video_id):
        return dict(res,status='MEDIA_VIDEO_ID_REQUIRED')
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        return dict(res,status='FFMPEG_AND_FFPROBE_REQUIRED')
    code,out,err=run_cmd(['ffprobe','-v','error','-show_entries','format=duration','-of','default=nk=1:nw=1',str(media)])
    if code or not out.strip():
        return dict(res,status='FFPROBE_FAILED',error=err)
    try:
        duration=float(out.strip())
        if not (0<duration<24*3600):
            raise ValueError('invalid duration')
    except ValueError:
        return dict(res,status='INVALID_MEDIA_DURATION')
    sha=hashlib.sha256()
    with media.open('rb') as fh:
        for block in iter(lambda:fh.read(1024*1024),b''):
            sha.update(block)
    res.update(status='MEDIA_FINGERPRINTED_NOT_AV_VERIFIED',video_id=video_id,
               media_file=str(media),duration_seconds=duration,media_sha256=sha.hexdigest())
    av_dir=out_dir / 'av_review'
    av_dir.mkdir(parents=True,exist_ok=True)
    anchors = list(dict.fromkeys([w.casefold() for w in re.findall(r'[A-Za-z]{5,}', question) if w.lower() not in ('could','public','about','what','evidence','establish')]))[:8]
    if vtt and Path(vtt).is_file():
        cues=parse_vtt(Path(vtt).read_text(encoding='utf-8-sig',errors='replace'))
        res['clip_candidates']=match_subtitles(cues, anchors, duration)
    # If no aligned excerpt, create 3 evenly spaced stills, not a false soundbite.
    windows = [(x['in_point_seconds'],x['out_point_seconds']) for x in res['clip_candidates'][:3]]
    if not windows:
        windows=[(max(0.0,duration*z-3),min(duration,duration*z+3)) for z in (0.2,0.5,0.8)]
    for i,(a,b) in enumerate(windows,1):
        if b<=a:
            continue
        shot = av_dir / f'candidate_{i:02d}.jpg'
        code,_,err=run_cmd(['ffmpeg','-y','-loglevel','error','-ss',str(round((a+b)/2,3)),
                            '-i',str(media),'-frames:v','1','-vf','scale=960:-1',str(shot)])
        if code==0 and shot.is_file():
            res['review_assets'].append({'frame':str(shot),'window':[a,b]})
        if i==1 and res['clip_candidates']:
            clip = av_dir / 'soundbite_candidate_01.mp4'
            code,_,err=run_cmd(['ffmpeg','-y','-loglevel','error','-ss',str(a),'-i',str(media),
                       '-t',str(round(b-a,3)),'-c:v','libx264','-preset','ultrafast','-crf','25',
                       '-c:a','aac','-movflags','+faststart',str(clip)],timeout=60)
            if code == 0 and clip.is_file():
                res['review_assets'].append({'clip_file':str(clip),'window':[a,b]})
    res['status']='LOCAL_AV_REVIEW_ASSETS_PREPARED'
    return res


def write_report(out, probe, videos, worklist, live, av):
    case = [s for s in probe.get('sources',[]) if s.get('relevance')=='case_specific_candidate']
    unique_publishers={urlparse(s.get('url','')).hostname for s in case if s.get('url')}
    reached2=sum(1 for s in live.get('records',[]) if s.get('depth',0)>=2)
    statuses = {
        'relevant_sources_in_existing_probe':len(case),
        'source_domains_in_existing_probe':len(unique_publishers),
        'new_fetched_documents':len(live.get('records',[])),
        'depth_two_documents_fetched':reached2,
        'worklist_items':len(worklist),
        'unique_video_candidates':len(videos),
        'authentic_soundbites_verified':0,
        'first_hand_speaker_verification':'NOT_PERFORMED',
        'deep_investigation_acceptance':'HOLD_REQUIRES_PRIMARY_CLAIM_CHECK_AND_MULTIPASS_EVIDENCE',
        'video_acceptance':'HOLD_REQUIRES_ORIGINAL_AUDIOVISUAL_IDENTITY_REVIEW',
        'release_gate':'HOLD', 'publication':'FORBIDDEN','real_queue_writes':0,
    }
    write_json(out/'FINAL_ACCEPTANCE.json',statuses)
    lines=[
        '# Paper Trail — One-shot documentary research and footage acceptance', '',
        '**Release:** HOLD / NO UPLOAD / NO PUBLISH', '',
        '## Evidence observed',
        f'- Existing probe case-specific candidates: {len(case)} (not independently fact-checked).',
        f'- Source domains in probe: {len(unique_publishers)}; these are not automatically independent corroboration.',
        f'- Extra public pages fetched this run: {len(live.get("records",[]))}; at depth 2: {reached2}.',
        f'- Targeted unresolved research tasks: {len(worklist)}.',
        f'- Deduplicated original-video leads: {len(videos)}. Video webpage links are NOT verified excerpts.',
        f'- Real soundbites verified: **0**. Local AV stage: `{av.get("status")}`.', '',
        '## Why full documentary acceptance is still HOLD',
        '- Claim verification requires checking primary passages, source independence and conflicting accounts, not only keyword matches.',
        '- Real soundbites need original media, timed context and independently confirmed speaker identity.',
        '- No multimodal model was called. YouTube/yt-dlp/Whisper network routes were not executed or represented as budgeted.',
        '- A media candidate may be used only after a trusted audiovisual review receipt matches media hash, source and clip timing.', '',
        '## Outputs',
        '- `RESEARCH_FOLLOWUP.json`: fetched source records and bounded request history.',
        '- `INVESTIGATION_WORKLIST.json`: source-grounded leads requiring verification.',
        '- `ORIGINAL_FOOTAGE_QUEUE.json`: deduplicated source-linked footage candidates.',
        '- `LOCAL_AV_REVIEW.json`: media hash and candidate review assets if a local media file was supplied.',
        '- `DOCUMENTARY_HANDOFF.json`: case-linked beat candidates and safe, empty verified-soundbite list.',
        '- `FINAL_ACCEPTANCE.json`: machine-readable unambiguous gate.',
        '- `DOCUMENTARY_BEATBOARD.md`: five-act investigative inquiry plan; no invented narrative.',
        '- `DOCUMENTARY_REVIEW_BOARD.html`: clickable sources and source-linked footage leads.', '',
        '## Execution limits',
        f'- Counted public HTML/PDF fetches: {live.get("request_count",0)} / {live.get("max_requests",12)}.',
        f'- Counted transferred bytes: {live.get("bytes_counted",0)} / {live.get("max_bytes",8_000_000)}.',
        '- Paid API calls: **0 by this tool**. No video-platform requests. No publication or production execution.',
    ]
    (out/'FINAL_DOCUMENTARY_REPORT.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    return statuses


def build_handoff(probe, worklist, videos):
    sources=[{'source_id':s['source_id'],'url':s.get('url'), 'title':s.get('title'),
              'verification_status':'UNVERIFIED_EXTERNAL_SOURCE_REQUIRES_CLAIM_CHECK'}
             for s in probe.get('sources', []) if s.get('source_id') and s.get('relevance')=='case_specific_candidate']
    # Explicitly requires an editor/research agent to fill documented findings, not invents script.
    acts=[]
    for i,s in enumerate(sources[:5],1):
        acts.append({'beat_id':f'RESEARCH-B{i:02d}','evidence_source_ids':[s['source_id']],
                     'visual_candidates':[x['url'] for x in videos if s['source_id'] in x['originating_source_ids']],
                     'narration_status':'REQUIRES_EVIDENCE_VERIFICATION',
                     'narration':None,'audio_mode':'NARRATION'})
    return {'question':probe.get('question'), 'sources':sources,'investigative_metadata':{'unresolved_leads':worklist},
            'verified_soundbites':[],'documentary_beat_candidates':acts,
            'publication':'FORBIDDEN','release_gate':{'status':'HOLD'},'real_queue_writes':0,
            'integration_note':'Use existing gated tools/script_builder.py only after evidence and AV review. No automatic production request.'}


def build_review_board(out, probe, videos, worklist, live, av):
    """Static human-inspection board; links are original, no streaming or tracking."""
    rows=[]
    rows.append('<!doctype html><html lang="en"><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width,initial-scale=1"><title>Paper Trail Evidence Review</title>'
                '<style>body{background:#11151d;color:#e9eef6;font:16px/1.6 Segoe UI,Arial,sans-serif;max-width:1050px;margin:32px auto;padding:0 20px}h1,h2{color:#fff}a{color:#80c7ff}section{border:1px solid #3d485c;padding:18px;margin:18px 0;border-radius:12px}small,.muted{color:#aeb7c9}code{background:#293144;padding:3px 6px}li{margin-bottom:10px}</style>')
    rows.append('<h1>Paper Trail · Investigative documentary evidence board</h1><p><strong>RESEARCH HOLD — NOT FOR PUBLICATION.</strong> All claims and original speaker footage require independent verification. Source links do not equal proven facts.</p>')
    rows.append('<section><h2>Central investigation question</h2><p>'+escape(probe.get('question',''))+'</p></section>')
    rows.append('<section><h2>Original video candidates</h2><p class="muted">Video found on a source page, not yet a verified soundbite. No assumed speaker identity or timestamps.</p><ol>')
    for v in videos:
        rows.append('<li><a target="_blank" rel="noopener noreferrer" href="'+escape(v['url'],quote=True)+'">'+escape(v['video_id'])+'</a><br><small>Linked from: '+escape(', '.join(v['originating_source_ids']))+' · requires actual video/audio review</small></li>')
    rows.append('</ol></section><section><h2>Primary source and reporting links</h2><ol>')
    for src in probe.get('sources',[]):
        if src.get('relevance')!='case_specific_candidate':continue
        url=src.get('url') or ''
        if not safe_public_url(url):continue
        rows.append('<li><a target="_blank" rel="noopener noreferrer" href="'+escape(url,quote=True)+'">'+escape(src.get('title','Untitled')[:160])+'</a><br><small>'+escape(src.get('source_id',''))+' · retrieved, not independently corroborated</small></li>')
    rows.append('</ol></section><section><h2>Outstanding investigative leads</h2><ol>')
    for task in worklist:
        rows.append('<li><strong>'+escape(task['lead'])+'</strong> — '+escape(task['kind'])+'<br><small>Source '+escape(task['source_id'])+' · verify primary document, transactions and competing evidence</small></li>')
    rows.append('</ol></section><section><h2>Actual source-media review</h2><p>'+escape(av.get('status','NO_LOCAL_MEDIA'))+'</p><p>No verified speaker or quote is asserted by this report. When real media and timed subtitles are supplied, it prepares frames and an excerpt for independent AV review.</p></section>')
    rows.append('</html>')
    (out/'DOCUMENTARY_REVIEW_BOARD.html').write_text('\n'.join(rows),encoding='utf-8')


def build_documentary_beatboard(out, probe, worklist, videos):
    """Narrative inquiry plan, not a purportedly established script."""
    sections=[
      ('ACT I — THE CENTRAL QUESTION', 'Establish what is known, when concerns first emerged, and which records actually support the opening premise.', ['PRIMARY_DOCUMENT']),
      ('ACT II — FOLLOW THE PAPER TRAIL', 'Investigate official instruments, contracts, procurement patterns, contemporaneous warnings and the money flow.', ['PRIMARY_DOCUMENT','FINANCIAL_RECORD']),
      ('ACT III — MAP PEOPLE AND SYSTEMS', 'Trace relevant entities, contracts, roles, ownership and the institutional decisions connecting them.', ['ENTITY_RELATIONSHIP']),
      ('ACT IV — TEST THE EXPLANATIONS', 'Compare contemporaneous and later statements, direct records, denials and alternative explanations; only compare the same event or transaction.', ['COMPETING_ACCOUNTS']),
      ('ACT V — WHAT THE EVIDENCE CANNOT YET ESTABLISH', 'Separate established findings from allegations, missing records and follow-up questions. Do not manufacture a dramatic ending.', []),
    ]
    lines=['# Evidence-led documentary beatboard (research stage)', '',
           '**Not a finished script. Not verified for publication.**', '',
           '**Central question:** '+probe.get('question',''), '',
           '**Source-linked original video leads:** '+str(len(videos))+' (0 audiovisual-verified)', '']
    for heading,goal,kinds in sections:
        lines.extend(['## '+heading, '',goal,''])
        chosen=[x for x in worklist if x['kind'] in kinds][:4] if kinds else [x for x in worklist if x['status']=='UNRESOLVED'][:4]
        for row in chosen:
            lines.append('- Investigate **'+row['lead']+'** — source `'+row['source_id']+'`; status `UNRESOLVED`')
        if not chosen:lines.append('- No source-supported leads available for this act; do not invent them.')
        lines.append('')
    lines.extend(['## Editorial verification rules', '- No voice/audio clip without original-media AV check and matching evidence source ID.',
                  '- Headlines, captions and snippets are leads, not independent proof.',
                  '- Verified denials and alternative explanations deserve fair consideration.',
                  '- Discovery of a clip is not verification of its speaker or exact words.',''])
    (out/'DOCUMENTARY_BEATBOARD.md').write_text('\n'.join(lines),encoding='utf-8')


def main(argv=None):
    a=argparse.ArgumentParser()
    a.add_argument('--root',required=True)
    a.add_argument('--probe',required=True)
    a.add_argument('--out',required=True)
    a.add_argument('--live',action='store_true')
    a.add_argument('--media-file')
    a.add_argument('--vtt')
    a.add_argument('--video-id')
    opts=a.parse_args(argv)
    root=Path(opts.root).resolve()
    if root.name.lower()!=DEV_NAME.lower() or not (root/'bot.py').is_file():
        print('RESULT=HOLD_UNRECOGNIZED_DEV_PROJECT_ROOT');return 2
    if os.environ.get('SA_BOT_NO_UPLOAD')!='1' or os.environ.get('SA_BOT_NO_PUBLISH')!='1':
        print('RESULT=HOLD_SAFETY_ENV_NOT_ENFORCED');return 2
    if opts.live and os.environ.get('SA_BOT_ALLOW_LIVE_NETWORK')!='1':
        print('RESULT=HOLD_LIVE_PERMISSION_NOT_SET');return 2
    out=Path(opts.out).resolve()
    if out != root and root not in out.parents:
        print('RESULT=HOLD_OUTPUT_OUTSIDE_DEV');return 2
    data=json.loads(Path(opts.probe).read_text(encoding='utf-8-sig'))
    if data.get('publication') != 'FORBIDDEN' or data.get('release_gate',{}).get('status')!='HOLD':
        print('RESULT=HOLD_PROBE_NOT_FAIL_CLOSED');return 2
    out.mkdir(parents=True,exist_ok=True)
    videos=video_candidates(data)
    live={'records':[], 'failures':[], 'request_count':0,'bytes_counted':0,
          'max_requests':12,'max_bytes':8_000_000}
    if opts.live:
        live=live_follow(data)
    augmented = dict(data)
    if live.get('records'):
        augmented['sources'] = list(data.get('sources', [])) + [
            {'source_id':r['id'],'url':r['url'],'title':r['title'],
             'relevance':'case_specific_candidate' if r.get('candidate_passages') else 'background_or_irrelevant'}
            for r in live['records']]
        augmented['lead_candidates'] = list(data.get('lead_candidates',[])) + live.get('new_lead_candidates',[] )
        augmented['source_video_candidates'] = list(data.get('source_video_candidates',[])) + live.get('new_video_candidates',[])
        videos = video_candidates(augmented)
    worklist=make_worklist(augmented)
    av=prepare_local_av(opts.media_file,opts.vtt,opts.video_id,out,data.get('question',''))
    write_json(out/'RESEARCH_FOLLOWUP.json',live)
    write_json(out/'INVESTIGATION_WORKLIST.json',worklist)
    write_json(out/'ORIGINAL_FOOTAGE_QUEUE.json',videos)
    write_json(out/'LOCAL_AV_REVIEW.json',av)
    write_json(out/'DOCUMENTARY_HANDOFF.json',build_handoff(augmented,worklist,videos))
    build_review_board(out, augmented, videos, worklist, live, av)
    build_documentary_beatboard(out,augmented,worklist,videos)
    gate=write_report(out,data,videos,worklist,live,av)
    print('RESEARCH_FETCH_COUNT='+str(live['request_count']))
    print('VIDEO_CANDIDATES='+str(len(videos)))
    print('UNRESOLVED_LEADS='+str(len(worklist)))
    print('VERIFIED_SOUNDBITES=0')
    print('RESULT=ONE_SHOT_COMPLETE_HOLD_AV_AND_FACT_CHECK')
    print('REPORT='+str(out/'FINAL_DOCUMENTARY_REPORT.md'))
    return 0


if __name__=='__main__':
    sys.exit(main())
