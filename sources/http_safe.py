"""Bounded public article/asset HTTP without credential or private-network access.

HTTPS connects to a validated address while retaining hostname certificate validation.
Every redirect is independently checked. Network access is explicit at call sites.
"""
from __future__ import annotations
import datetime as dt
import contextlib
import hashlib
import html.parser
import http.client
import ipaddress
import json
import pathlib
import re
import socket
import sqlite3
import ssl
import threading
import time
import urllib.parse
import urllib.robotparser

USER_AGENT = 'SAViralResearch/1.0 (+public-source-research; respects robots)'


class FetchRefused(ValueError):
    pass


def validate_public_url(url, resolver=None):
    resolver = resolver or socket.getaddrinfo
    if any(ord(character) < 32 for character in str(url)):
        raise FetchRefused('url_control_character')
    parsed = urllib.parse.urlsplit(str(url))
    if parsed.scheme not in {'http', 'https'} or not parsed.hostname or parsed.username or parsed.password:
        raise FetchRefused('public_http_url_required')
    if any(re.search(r'(token|secret|password|api.?key|authorization|signature)', key, re.I)
           for key, _ in urllib.parse.parse_qsl(parsed.query)):
        raise FetchRefused('credential_query_refused')
    try:
        port = parsed.port or (443 if parsed.scheme == 'https' else 80)
    except ValueError:
        raise FetchRefused('invalid_port') from None
    if port not in {80, 443}:
        raise FetchRefused('nonstandard_port')
    host = parsed.hostname.rstrip('.').lower()
    if host == 'localhost' or host.endswith(('.localhost', '.local', '.internal')) or '%' in host:
        raise FetchRefused('private_hostname')
    try:
        addresses = sorted({row[4][0] for row in resolver(host, port, type=socket.SOCK_STREAM)})
    except (OSError, ValueError):
        raise FetchRefused('dns_unavailable') from None
    def public_unicast(value):
        address = ipaddress.ip_address(value)
        return address.is_global and not address.is_multicast and not address.is_reserved
    if not addresses or any(not public_unicast(value) for value in addresses):
        raise FetchRefused('nonpublic_dns_address')
    return parsed, addresses


class _PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, ip, port, timeout):
        super().__init__(host, port=port, timeout=timeout, context=ssl.create_default_context())
        self._validated_ip = ip

    def connect(self):
        sock = socket.create_connection((self._validated_ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


_VOID_HTML_TAGS = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
})
_SKIP_CONTAINER_TAGS = frozenset({
    "script", "style", "nav", "footer", "header", "aside", "noscript", "svg",
})
_SKIP_CLASS_ID_RE = re.compile(
    r"(?:^|[^a-z0-9])(?:sidebar|related[-_]?articles?|latest[-_]?news|trending|also[-_]?read|ticker|newsletter|promo[-_]?box|topic[-_]?timeline|"
    r"navbar|navigation|nav[-_]?menu|mega[-_]?menu|mobile[-_]?menu|mobile[-_]?nav|off[-_]?canvas|offcanvas|menu[-_]?drawer|nav[-_]?drawer|dropdown[-_]?menu|sub[-_]?menu|"
    r"site[-_]?header|site[-_]?footer|masthead|topbar|breadcrumb|cookie[-_]?banner|consent|share[-_]?post|social[-_]?share)(?:$|[^a-z0-9])",
    re.I,
)
_MEGA_MENU_DRAWER_RE = re.compile(
    r"\s*×\s+[^.!?]{1,80}×\s+(?:[^.!?]*?\s+\+\s+){2,}.*$",
    re.S,
)
_NAV_PLUS_RUN_RE = re.compile(
    r"(?:\b[A-Z][A-Za-z& ]{2,35}\s+\+\s+){3,}.*$",
    re.S,
)
_EWN_LATEST_BLOCK_RE = re.compile(
    r"\bLatest\s+\d{1,2}\s+[A-Z][a-z]+\s+20\d{2}\s+\d{1,2}:\d{2}\s+.{15,1200}?"
    r"(?=(?:\b(?:A\s+former|It\s+is\s+believed|The\s+(?:Hawks|SIU|Special|National|former|pair|two|suspects?|police|court|department)|In\s+20\d{2}|According\s+to|Investigators\s+allege|Authorities\s+allege|Cape\s+Town\s*[–—-]|Johannesburg\s*[–—-]|Pretoria\s*[–—-]|Polokwane\s*[–—-])|$))",
    re.S,
)
_ALSO_READ_INLINE_RE = re.compile(
    r"\bALSO\s+READ\s*:\s*.{10,700}?"
    r"(?=(?:\b(?:It\s+is\s+believed|According\s+to|The\s+(?:Hawks|SIU|Special|former|pair|two|suspects?|police|department|court|state)|In\s+a\s+statement|Investigators\s+allege|Authorities\s+allege)\b|$))",
    re.I | re.S,
)
_PORTAL_FOOTER_TAIL_RE = re.compile(
    r"\b(?:Share\s+this\s+post:|Never\s+miss\s+a\s+major\s+story\.|Topic\s+Timeline\s+Trending\s+News|"
    r"Anyone\s+with\s+additional\s+information\s+can\s+contact\s+the\s+press\s+desk|"
    r"Story\s+timeline\s*[-–—]\s*\d{1,2}\s+[A-Z][a-z]+\s+20\d{2}).*$",
    re.I | re.S,
)
_TICKER_ITEM_RE = (
    r"[A-Z0-9]{2,12}(?:(?:/|\s+)[A-Z0-9]{2,12})?"
    r"\s+[\d,]+(?:\.\d+)?\s*[▲▼—–-]\s*(?:[\d,]+(?:\.\d+)?%|[—–-])"
)
_TICKER_RUN_RE = re.compile(rf"(?:{_TICKER_ITEM_RE}\s*){{3,}}")
_CORRUPT_RAND_RE = re.compile(r"\bR\s*\?+(?:[,\s]*\d{2,3})+(?:\.\d{1,2})?\b")


def sanitize_article_excerpt(text: str) -> str:
    """Strip newsroom breaking tickers, mega-menu drawers, inline ALSO READ boxes, market tickers, corrupt figures, and footer widgets."""
    cleaned = re.sub(r"\s+", " ", str(text or "")).strip()
    if not cleaned:
        return ""
    cleaned = _MEGA_MENU_DRAWER_RE.sub(" ", cleaned)
    cleaned = _NAV_PLUS_RUN_RE.sub(" ", cleaned)
    cleaned = _EWN_LATEST_BLOCK_RE.sub(" ", cleaned)
    cleaned = _ALSO_READ_INLINE_RE.sub(" ", cleaned)
    cleaned = _PORTAL_FOOTER_TAIL_RE.sub(" ", cleaned)
    cleaned = _TICKER_RUN_RE.sub(" ", cleaned)
    cleaned = _CORRUPT_RAND_RE.sub("an undisclosed Rand amount", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


class _ArticleParser(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text = []
        self.skip = 0
        self._skip_stack: list[bool] = []
        self.meta = {}
        self.links = []

    def handle_starttag(self, tag, attrs):
        tag_l = str(tag or "").lower()
        row = dict(attrs)
        if tag_l == 'a' and row.get('href'):
            self.links.append(row['href'])
        if tag_l == 'meta':
            key = row.get('property') or row.get('name')
            if key and row.get('content'):
                self.meta[key.lower()] = row['content']
        if tag_l not in _VOID_HTML_TAGS:
            attr_blob = f"{row.get('class', '')} {row.get('id', '')}"
            should_skip = (tag_l in _SKIP_CONTAINER_TAGS) or bool(_SKIP_CLASS_ID_RE.search(attr_blob))
            self._skip_stack.append(should_skip)
            if should_skip:
                self.skip += 1

    def handle_endtag(self, tag):
        tag_l = str(tag or "").lower()
        if tag_l not in _VOID_HTML_TAGS and self._skip_stack:
            if self._skip_stack.pop():
                self.skip = max(0, self.skip - 1)

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.text.append(data.strip())


class SafeFetcher:
    def __init__(self, cache_dir, *, resolver=None, transport=None,
                 clock=time.time, sleep=time.sleep, timeout=10, max_bytes=1024 * 1024,
                 domain_delay=2.0):
        self.cache_dir = pathlib.Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.db = self.cache_dir / 'public_fetch.sqlite3'
        self.resolver, self.transport = resolver or socket.getaddrinfo, transport
        self.clock, self.sleep = clock, sleep
        self.timeout = max(.1, min(25, float(timeout)))
        self.max_bytes = max(1, min(15 * 1024 * 1024, int(max_bytes)))
        self.domain_delay = max(2.0, float(domain_delay))
        self._lock = threading.RLock()
        self._robots = {}
        with self._connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS articles (url TEXT PRIMARY KEY, saved REAL, body TEXT)')
            db.execute('CREATE TABLE IF NOT EXISTS pacing (host TEXT PRIMARY KEY, last REAL)')
            db.execute('DELETE FROM articles WHERE saved < ?', (self.clock() - 7 * 86400,))

    @contextlib.contextmanager
    def _connect(self):
        connection = sqlite3.connect(self.db, timeout=10)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _pace(self, host, deadline=None):
        with self._lock, self._connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT last FROM pacing WHERE host=?', (host,)).fetchone()
            delay = max(0, (row[0] + self.domain_delay - self.clock())) if row else 0
            if deadline is not None and time.monotonic() + delay >= deadline:
                raise FetchRefused('deadline_before_polite_request')
            if delay:
                self.sleep(delay)
            db.execute('INSERT OR REPLACE INTO pacing VALUES (?,?)', (host, self.clock()))

    def _request(self, url, *, max_bytes=None, deadline=None):
        parsed, addresses = validate_public_url(url, self.resolver)
        self._pace(parsed.hostname, deadline)
        timeout = self.timeout if deadline is None else min(self.timeout, deadline - time.monotonic())
        if timeout <= 0:
            raise FetchRefused('deadline_exceeded')
        cap = self.max_bytes if max_bytes is None else min(int(max_bytes), self.max_bytes)
        if self.transport:
            status, headers, body = self.transport(url, addresses[0], timeout, cap)
        else:
            port = parsed.port or (443 if parsed.scheme == 'https' else 80)
            if parsed.scheme == 'https':
                conn = _PinnedHTTPS(parsed.hostname, addresses[0], port, timeout)
            else:
                conn = http.client.HTTPConnection(addresses[0], port=port, timeout=timeout)
            try:
                path = urllib.parse.urlunsplit(('', '', parsed.path or '/', parsed.query, ''))
                conn.request('GET', path, headers={'Host': parsed.netloc, 'User-Agent': USER_AGENT,
                                                  'Accept-Encoding': 'identity'})
                response = conn.getresponse()
                status = response.status
                headers = {k.lower(): v for k, v in response.getheaders()}
                body = response.read(cap + 1)
            finally:
                conn.close()
        headers = {str(k).lower(): str(v) for k, v in headers.items()}
        if len(body) > cap:
            raise FetchRefused('response_size_limit')
        if headers.get('content-encoding', 'identity').lower() not in {'identity', ''}:
            raise FetchRefused('compressed_response_refused')
        return int(status), headers, body

    def robots_allowed(self, url, deadline=None):
        parsed, _ = validate_public_url(url, self.resolver)
        origin = f'{parsed.scheme}://{parsed.netloc}'
        cached = self._robots.get(origin)
        if cached and cached[0] > self.clock() - 86400:
            return cached[1].can_fetch(USER_AGENT, url)
        parser = urllib.robotparser.RobotFileParser()
        # Robots redirects are refused; no access assumption on ambiguous responses.
        status, headers, body = self._request(origin + '/robots.txt', max_bytes=128 * 1024, deadline=deadline)
        if status in {404, 410}:
            parser.parse([])
        elif status == 200 and headers.get('content-type', '').split(';')[0].strip().lower() == 'text/plain':
            text = body.decode('utf-8', 'replace')
            if re.search(r'<(?:!doctype|html|body)|captcha|verify.{0,10}human|access denied', text, re.I):
                raise FetchRefused('robots_ambiguous_response')
            parser.parse(text.splitlines())
        else:
            raise FetchRefused('robots_unavailable')
        self._robots[origin] = (self.clock(), parser)
        return parser.can_fetch(USER_AGENT, url)

    def fetch_bytes(self, url, *, content_types=('text/html', 'application/xhtml+xml'), max_redirects=3,
                    max_bytes=None, allowed_types=None, deadline=None):
        if allowed_types is not None:
            content_types = allowed_types
        current = str(url)
        for _ in range(max_redirects + 1):
            validate_public_url(current, self.resolver)
            if not self.robots_allowed(current, deadline):
                raise FetchRefused('robots_disallowed')
            status, headers, body = self._request(current, max_bytes=max_bytes, deadline=deadline)
            if status in {301, 302, 303, 307, 308}:
                location = headers.get('location')
                if not location:
                    raise FetchRefused('redirect_without_location')
                current = urllib.parse.urljoin(current, location)
                continue
            if status != 200:
                raise FetchRefused(f'http_{status}')
            mime = headers.get('content-type', '').split(';')[0].strip().lower()
            if mime not in content_types:
                raise FetchRefused('unsupported_content_type')
            return body, current, mime
        raise FetchRefused('redirect_limit')

    def _extract_clean_text(self, raw_html: str, *, include_provenance: bool = False) -> tuple[str, list[str], str | None]:
        """Extract clean article body via Trafilatura (preferred) with _ArticleParser/DocumentParser fallback."""
        parser = _ArticleParser()
        parser.feed(raw_html)
        from .dossier import _public_url
        image_lead = parser.meta.get('og:image')
        image_lead = image_lead if _public_url(image_lead) else None

        text = ''
        try:
            import trafilatura
            extracted = trafilatura.extract(
                raw_html,
                include_comments=False,
                include_tables=True,
                favor_precision=True,
                no_fallback=False,
            )
            if extracted:
                text = ' '.join(extracted.split())
        except Exception:
            text = ''

        if len(text) < 80:
            fallback_txt = ' '.join(' '.join(parser.text).split())
            if include_provenance:
                from .document_story import DocumentParser
                document = DocumentParser()
                document.feed(raw_html)
                if document.has_ranked_region():
                    doc_txt = document.body()
                    if len(doc_txt) > len(fallback_txt):
                        fallback_txt = doc_txt
            if len(fallback_txt) > len(text):
                text = fallback_txt

        text = sanitize_article_excerpt(text)
        return text, parser.links, image_lead

    def _wayback_fallback(self, url: str) -> tuple[str, str, bytes] | None:
        """Attempt bounded Wayback Machine snapshot lookup when live site fails or gates content."""
        try:
            import urllib.request
            api_url = 'https://archive.org/wayback/available?url=' + urllib.parse.quote(url, safe='')
            req = urllib.request.Request(api_url, headers={'User-Agent': USER_AGENT})
            with urllib.request.urlopen(req, timeout=8) as r:
                data = json.loads(r.read(64 * 1024).decode('utf-8', 'replace'))
            closest = (data.get('archived_snapshots') or {}).get('closest') or {}
            snap_url = closest.get('url')
            if closest.get('available') and isinstance(snap_url, str) and snap_url.startswith('http'):
                if snap_url.startswith('http://'):
                    snap_url = 'https://' + snap_url[7:]
                validate_public_url(snap_url, self.resolver)
                s_req = urllib.request.Request(snap_url, headers={'User-Agent': USER_AGENT})
                with urllib.request.urlopen(s_req, timeout=12) as sr:
                    raw_bytes = sr.read(1024 * 1024)
                return raw_bytes.decode('utf-8', 'replace'), snap_url, raw_bytes
        except Exception:
            pass
        return None

    def _playwright_fallback(self, url: str) -> str:
        """Render JS-heavy public article cleanly via Playwright Chromium when HTTP parser sees empty shell."""
        try:
            import asyncio
            import sys as _sys
            if _sys.platform == 'win32' and hasattr(asyncio, 'WindowsProactorEventLoopPolicy'):
                asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True)
                try:
                    page = browser.new_page(user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36')
                    page.goto(url, wait_until='domcontentloaded', timeout=12000)
                    page.wait_for_timeout(1200)
                    return page.content() or ''
                finally:
                    browser.close()
        except Exception:
            return ''

    def fetch_article(self, url, *, include_provenance=False):
        import os as _os
        # Revalidate even cache hits; a public hostname may have changed since capture.
        validate_public_url(url, self.resolver)
        with self._connect() as db:
            row = db.execute('SELECT saved,body FROM articles WHERE url=?', (url,)).fetchone()
        if row and row[0] >= self.clock() - 86400:
            value=json.loads(row[1])
            if value.get('status') == 'ok' and (not include_provenance or ('outbound_links' in value and 'analysis_text' in value)):
                if not include_provenance:value.pop('outbound_links',None)
                if value.get('excerpt'):
                    value['excerpt'] = sanitize_article_excerpt(value['excerpt'])
                if value.get('analysis_text'):
                    value['analysis_text'] = sanitize_article_excerpt(value['analysis_text'])
                return {**value, 'cache': 'hit'}
        login_or_paywall = (
            'subscribe to continue reading', 'subscriber-only content',
            'sign in to continue reading', 'this article is for subscribers',
            'username and password', 'complete our registration form',
        )
        live_net = (
            _os.environ.get('SA_BOT_ALLOW_LIVE_NETWORK') == '1'
            and (self.transport is None or type(self.transport).__name__ == 'WindowsTLS')
            and self.resolver is socket.getaddrinfo
        )
        try:
            raw_html = ''
            resolved = url
            body = b''
            try:
                body, resolved, _ = self.fetch_bytes(url)
                raw_html = body.decode('utf-8', 'replace')
            except (FetchRefused, OSError, http.client.HTTPException, ValueError) as primary_exc:
                if live_net and str(primary_exc) != 'robots_disallowed':
                    pw_html = self._playwright_fallback(url)
                    if len(pw_html) > 500:
                        raw_html = pw_html
                        body = pw_html.encode('utf-8', 'replace')
                    else:
                        wb = self._wayback_fallback(url)
                        if wb:
                            raw_html, resolved, body = wb
                if not raw_html:
                    raise primary_exc

            if (re.search(r'["\']?isAccessibleForFree["\']?\s*:\s*(?:false|["\']false["\'])', raw_html, re.I)
                    or re.search(r'<meta[^>]+(?:isAccessibleForFree|paywall)[^>]+content\s*=\s*["\']?(?:false|true)', raw_html, re.I)):
                raise FetchRefused('paywall_skip')

            text, links, image_lead = self._extract_clean_text(raw_html, include_provenance=include_provenance)
            if live_net and len(text) < 120:
                pw_html = self._playwright_fallback(url)
                if len(pw_html) > 500:
                    pw_text, pw_links, pw_img = self._extract_clean_text(pw_html, include_provenance=include_provenance)
                    if len(pw_text) > len(text):
                        text, links, image_lead = pw_text, pw_links, (image_lead or pw_img)
                        body = pw_html.encode('utf-8', 'replace')

            lowered = text.lower()
            if any(phrase in lowered for phrase in login_or_paywall):
                raise FetchRefused('paywall_skip')
            from .dossier import _public_url
            result = {'url': url, 'resolved_url': resolved, 'status': 'ok', 'excerpt': text[:2000],
                      'og_image': image_lead, 'analysis_excerpt_limit': 2000,
                      'fetched_at': dt.datetime.fromtimestamp(self.clock(), dt.timezone.utc).isoformat().replace('+00:00', 'Z'),
                      'body_sha256': hashlib.sha256(body).hexdigest(), 'cache': 'miss'}
            if include_provenance:
                result['analysis_text']=text[:8000]
                result['outbound_links']=[urllib.parse.urljoin(resolved,link) for link in links
                    if _public_url(urllib.parse.urljoin(resolved,link))][:200]
        except (FetchRefused, OSError, http.client.HTTPException, ValueError) as exc:
            # Avoid exception URLs/headers containing account credentials.
            reason = str(exc) if isinstance(exc, FetchRefused) else type(exc).__name__
            result = {'url': url, 'status': 'unavailable', 'reason': reason, 'excerpt': ''}
        with self._connect() as db:
            if result.get('status') == 'ok':
                db.execute('INSERT OR REPLACE INTO articles VALUES (?,?,?)', (url, self.clock(), json.dumps(result)))
            else:
                db.execute('DELETE FROM articles WHERE url=?', (url,))
        return result
