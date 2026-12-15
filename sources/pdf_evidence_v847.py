"""V8.47 bounded official-PDF research extraction (DEV only, release always HOLD).

Consumes existing V8.46 triage JSON. Offline mode inventories eligible links only.
Live mode requires an explicit operator flag and uses the project's SafeFetcher
(robots, public DNS, pinned TLS, pacing, MIME/size checking), with no redirects.
PDF parsing occurs in a time-bounded separate Python process. A retrieved
report's *text* is an unverified research excerpt, never an approved claim.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import urldefrag, urlsplit

from .evidence_triage_v846 import official_family
from .search_router import sanitized_failure_kind

MAX_INPUT_LEADS = 100
MAX_PDF_LINKS = 250
MAX_PDF_BYTES = 3_000_000
MAX_READS = 6
MAX_PAGES = 8
MAX_TOTAL_PAGES = 200
MAX_EXCERPTS = 5
PDF_READ_TIMEOUT = 14
WORDS = frozenset('about across audit audits auditor general africa and annual from into investigation investigations irregular municipality municipal national official procurement public report reports south that the these this with'.split())


def eligible_pdf_url(raw: object) -> tuple[str, str] | None:
    if not isinstance(raw, str) or not 1 <= len(raw) <= 2000 or any(ord(c) < 32 for c in raw):
        return None
    url = urldefrag(raw.strip())[0]
    try:
        parts = urlsplit(url)
        if parts.scheme != 'https' or parts.username or parts.password or parts.port not in (None, 443):
            return None
        if parts.query or not parts.path.lower().endswith('.pdf'):
            return None
        family = official_family(url)
        if family not in {'AGSA', 'SIU'}:
            return None
        return url, family
    except (ValueError, TypeError):
        return None


def collect_candidates(report: dict) -> dict:
    if not isinstance(report, dict) or report.get('version') != 'V8.46' or not isinstance(report.get('rows'), list):
        raise ValueError('V846_TRIAGE_REPORT_REQUIRED')
    if len(report['rows']) > MAX_INPUT_LEADS:
        raise ValueError('REPORT_ROWS_LIMIT_EXCEEDED')
    found: dict[str, dict] = {}
    total_links = 0
    for row in report['rows']:
        if not isinstance(row, dict):
            continue
        links: list[str] = []
        if row.get('category') == 'OFFICIAL_PDF_LINK_UNOPENED':
            links.append(row.get('url'))
        metadata = row.get('html_metadata')
        if isinstance(metadata, dict) and isinstance(metadata.get('linked_official_pdf_urls_unopened'), list):
            links.extend(metadata['linked_official_pdf_urls_unopened'][:12])
        for raw in links:
            total_links += 1
            if total_links > MAX_PDF_LINKS:
                raise ValueError('PDF_LINKS_LIMIT_EXCEEDED')
            item = eligible_pdf_url(raw)
            if item is None:
                continue
            url, family = item
            if url not in found:
                found[url] = {'url': url, 'source_family': family,
                    'found_on_official_pages': [], 'status': 'OFFICIAL_PDF_CANDIDATE_UNOPENED',
                    'claims_verified': False, 'publication_approved': False}
            origin = row.get('url')
            if isinstance(origin, str) and origin not in found[url]['found_on_official_pages'] and len(found[url]['found_on_official_pages']) < 5:
                found[url]['found_on_official_pages'].append(origin)
    rows = [found[url] for url in sorted(found)]
    return {'candidates': rows, 'candidate_link_occurrences': total_links,
            'unique_eligible_pdf_urls': len(rows), 'duplicate_or_rejected_occurrences': total_links - len(rows),
            'family_counts': dict(sorted(Counter(r['source_family'] for r in rows).items()))}


def choose_candidates(rows: list[dict], budget: int) -> list[dict]:
    if type(budget) is not int or not 0 <= budget <= MAX_READS:
        raise ValueError('PDF_READ_BUDGET_INVALID')
    buckets = {fam: [r for r in rows if r['source_family'] == fam] for fam in ('AGSA', 'SIU')}
    selected = []
    while len(selected) < budget and any(buckets.values()):
        for fam in ('AGSA', 'SIU'):
            if buckets[fam] and len(selected) < budget:
                selected.append(buckets[fam].pop(0))
    return selected


def _terms(query: str) -> set[str]:
    return {w for w in re.findall(r'[a-z]{4,}', str(query).lower()) if w not in WORDS}


def _excerpt(text: str, terms: set[str], *, max_length: int = 320) -> tuple[str, list[str]]:
    text = ' '.join(str(text).split())
    if not text:
        return '', []
    matches = []
    for term in sorted(terms):
        m = re.search(r'\b'+re.escape(term)+r'\b', text, re.I)
        if m:
            matches.append((m.start(), term))
    matches.sort()
    start = max(0, (matches[0][0] - 65)) if matches else 0
    return text[start:start + max_length], [term for _, term in matches][:8]


def parse_pdf_bytes(data: bytes, query: str, *, max_pages: int = MAX_PAGES) -> dict:
    """Extract small research quotes by page; no OCR or claim validation."""
    if not isinstance(data, bytes) or not 10 <= len(data) <= MAX_PDF_BYTES or not data.startswith(b'%PDF-'):
        raise ValueError('PDF_SIGNATURE_OR_SIZE_INVALID')
    if type(max_pages) is not int or not 1 <= max_pages <= MAX_PAGES:
        raise ValueError('PDF_PAGES_BUDGET_INVALID')
    terms = _terms(query)
    excerpts = []
    page_total = 0
    pages_with_text = 0
    parser_name = None
    try:
        from pypdf import PdfReader
        reader = PdfReader(BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise ValueError('PDF_ENCRYPTED')
        page_total = len(reader.pages)
        if page_total > MAX_TOTAL_PAGES:
            raise ValueError('PDF_PAGE_LIMIT_EXCEEDED')
        parser_name = 'pypdf'
        for i in range(min(page_total, max_pages)):
            body = reader.pages[i].extract_text() or ''
            if body.strip():
                pages_with_text += 1
                snippet, matched = _excerpt(body[:12_000], terms)
                if snippet and len(excerpts) < MAX_EXCERPTS:
                    excerpts.append({'page_number': i + 1, 'text_excerpt_unverified': snippet,
                                     'matched_query_terms': matched})
    except ImportError:
        # Genuine alternative parser for Windows environments with PyMuPDF installed.
        try:
            import fitz
        except ImportError as exc:
            raise RuntimeError('PDF_PARSER_UNAVAILABLE_INSTALL_PYPDF_OR_PYMUPDF') from exc
        with fitz.open(stream=data, filetype='pdf') as doc:
            if doc.needs_pass:
                raise ValueError('PDF_ENCRYPTED')
            page_total = len(doc)
            if page_total > MAX_TOTAL_PAGES:
                raise ValueError('PDF_PAGE_LIMIT_EXCEEDED')
            parser_name = 'pymupdf'
            for i in range(min(page_total, max_pages)):
                body = doc[i].get_text('text') or ''
                if body.strip():
                    pages_with_text += 1
                    snippet, matched = _excerpt(body[:12_000], terms)
                    if snippet and len(excerpts) < MAX_EXCERPTS:
                        excerpts.append({'page_number': i + 1, 'text_excerpt_unverified': snippet,
                                         'matched_query_terms': matched})
    if page_total == 0:
        raise ValueError('PDF_NO_PAGES')
    return {'status': 'TEXT_EXCERPTS_UNVERIFIED' if pages_with_text else 'PDF_READ_NO_SELECTABLE_TEXT',
        'pdf_parser': parser_name, 'pdf_page_count': page_total,
        'pages_inspected': min(page_total, max_pages), 'pages_with_extractable_text': pages_with_text,
        'excerpt_count': len(excerpts), 'excerpts': excerpts,
        'publication_dates_verified': 0, 'claims_independently_corroborated': False,
        'media_rights_cleared': False}


def _parse_in_subprocess(data: bytes, query: str) -> dict:
    cmd = [sys.executable, '-B', '-m', 'sources.pdf_evidence_v847', '--parse-stdin', '--query', query[:280]]
    try:
        proc = subprocess.run(cmd, input=data, capture_output=True, timeout=PDF_READ_TIMEOUT, check=False)
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError('PDF_PARSER_TIMEOUT') from exc
    if proc.returncode != 0:
        # Do not include potentially sensitive exception details in user reports.
        raise ValueError('PDF_PARSE_REFUSED')
    if len(proc.stdout) > 20_000:
        raise ValueError('PDF_PARSER_OUTPUT_LIMIT')
    result = json.loads(proc.stdout.decode('utf-8'))
    if not isinstance(result, dict) or result.get('status') not in {'TEXT_EXCERPTS_UNVERIFIED', 'PDF_READ_NO_SELECTABLE_TEXT'}:
        raise ValueError('PDF_PARSER_BAD_RESULT')
    return result


def review(report: dict, *, max_reads: int = 4, fetch_pdf=None, parser=_parse_in_subprocess) -> dict:
    inventory = collect_candidates(report)
    if type(max_reads) is not int or not 0 <= max_reads <= MAX_READS:
        raise ValueError('PDF_READ_BUDGET_INVALID')
    if fetch_pdf is not None and not callable(fetch_pdf):
        raise ValueError('PDF_FETCH_CALLBACK_INVALID')
    rows = inventory['candidates']
    chosen = choose_candidates(rows, max_reads if fetch_pdf else 0)
    for item in chosen:
        item['status'] = 'FETCH_ATTEMPTED_UNAPPROVED'
        try:
            data = fetch_pdf(item['url'])
            if not isinstance(data, bytes) or not 10 <= len(data) <= MAX_PDF_BYTES or not data.startswith(b'%PDF-'):
                raise ValueError('PDF_SIGNATURE_OR_SIZE_INVALID')
            item['sha256_pdf_bytes'] = hashlib.sha256(data).hexdigest()
            item['pdf_bytes_read'] = len(data)
            item.update(parser(data, str(report.get('query') or '')))
            item['claims_verified'] = False
            item['publication_approved'] = False
        except Exception as exc:
            item['status'] = 'PDF_REVIEW_FAILED_OR_REFUSED'
            item['failure_category'] = _failure_kind(exc)
    summary = dict(inventory)
    summary.pop('candidates')
    return {'version': 'V8.47', 'status': 'RESEARCH_PDF_EVIDENCE_REVIEW_RELEASE_HOLD',
        'source_report_version': report['version'], 'input_leads': len(report['rows']),
        **summary, 'pdf_network_attempted': len(chosen),
        'pdf_documents_excerpts_read': sum(i['status'] == 'TEXT_EXCERPTS_UNVERIFIED' for i in rows),
        'pdf_no_selectable_text': sum(i['status'] == 'PDF_READ_NO_SELECTABLE_TEXT' for i in rows),
        'pdf_review_refused_or_failed': sum(i['status'] == 'PDF_REVIEW_FAILED_OR_REFUSED' for i in rows),
        'selected_candidate_urls': [i['url'] for i in chosen],
        'candidates': rows,
        'claims_independently_verified': False, 'rights_cleared': False,
        'editorial_approved': False, 'real_queue_writes': 0, 'publication': 'FORBIDDEN',
        'release_gate': {'status': 'HOLD', 'reason': 'EXCERPTS_NEED_MANUAL_CLAIM_MAPPING_AND_INDEPENDENT_CORROBORATION'},
        'notes': ['A PDF delivered by an official host is not proof of a claim about an unrelated story.',
                  'Extracted page text is a research lead; page excerpts and dates must be verified in context.',
                  'No image OCR, no media downloads, no queue promotion and no publishing.',
                  'PDF bytes are processed in memory, not written to the DEV project.']}


def _failure_kind(exc: Exception) -> str:
    message = str(exc).strip()
    if message in {'PDF_SIGNATURE_OR_SIZE_INVALID', 'PDF_PARSER_BAD_RESULT', 'PDF_PARSE_REFUSED',
                   'PDF_NO_PAGES', 'PDF_PAGES_BUDGET_INVALID', 'PDF_PAGE_LIMIT_EXCEEDED',
                   'PDF_ENCRYPTED', 'PDF_PARSER_OUTPUT_LIMIT', 'PDF_PARSER_UNAVAILABLE_INSTALL_PYPDF_OR_PYMUPDF'}:
        return message
    if isinstance(exc, TimeoutError) or message == 'PDF_PARSER_TIMEOUT':
        return 'PDF_PARSER_TIMEOUT'
    return sanitized_failure_kind(exc)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root', type=Path)
    ap.add_argument('--input', type=Path)
    ap.add_argument('--output', type=Path)
    ap.add_argument('--query', type=str, default='')
    ap.add_argument('--parse-stdin', action='store_true', help=argparse.SUPPRESS)
    ap.add_argument('--allow-bounded-official-pdfs', action='store_true')
    ap.add_argument('--max-pdf-reads', type=int, default=4)
    ap.add_argument('--max-pdf-bytes', type=int, default=2_000_000)
    args = ap.parse_args(argv)
    if args.parse_stdin:
        # Worker is solely a PDF parser; no network or queue operations.
        try:
            data = sys.stdin.buffer.read(MAX_PDF_BYTES + 1)
            result = parse_pdf_bytes(data, args.query)
            sys.stdout.write(json.dumps(result, ensure_ascii=False))
            return 0
        except Exception:
            return 3
    if args.root is None or args.input is None or args.output is None:
        ap.error('root, input, output required')
    root = args.root.resolve()
    source = args.input.resolve()
    output = args.output.resolve()
    if not (root / 'bot.py').is_file() or not (root / 'sources/evidence_triage_v846.py').is_file():
        ap.error('existing original V8.46 DEV root required')
    if source == output or source == root or output == root or root in source.parents or root in output.parents:
        ap.error('input and output must differ and stay outside DEV root')
    if not source.is_file() or source.stat().st_size > 3_000_000:
        ap.error('bounded existing V8.46 report required')
    if type(args.max_pdf_reads) is not int or not 0 <= args.max_pdf_reads <= MAX_READS:
        ap.error('max-pdf-reads 0..6 required')
    if not 100_000 <= args.max_pdf_bytes <= MAX_PDF_BYTES:
        ap.error('max-pdf-bytes 100000..3000000 required')
    report = json.loads(source.read_text(encoding='utf-8-sig'))
    fetcher = None
    if args.allow_bounded_official_pdfs:
        import os
        from .http_safe import SafeFetcher
        from .windows_tls import WindowsTLS
        safe = SafeFetcher(root / 'work/research/http', transport=WindowsTLS(root) if os.name == 'nt' else None,
                           max_bytes=args.max_pdf_bytes)
        def fetcher(url: str) -> bytes:
            if eligible_pdf_url(url) is None:
                raise ValueError('OFFICIAL_DIRECT_PDF_REQUIRED')
            data, final, mime = safe.fetch_bytes(url, max_bytes=args.max_pdf_bytes,
                max_redirects=0, deadline=time.monotonic() + 18,
                allowed_types=('application/pdf', 'application/x-pdf'))
            if final != url or eligible_pdf_url(final) is None or mime not in ('application/pdf', 'application/x-pdf'):
                raise ValueError('PDF_HOST_OR_MIME_INVALID')
            return data
    result = review(report, max_reads=args.max_pdf_reads, fetch_pdf=fetcher)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print('V847_STATUS=' + result['status'])
    print('PDF_CANDIDATES_UNIQUE=' + str(result['unique_eligible_pdf_urls']))
    print('PDF_FETCH_ATTEMPTS=' + str(result['pdf_network_attempted']))
    print('PDF_EXCERPTS_READ=' + str(result['pdf_documents_excerpts_read']))
    print('PDF_ERRORS=' + str(result['pdf_review_refused_or_failed']))
    print('RELEASE=HOLD;REAL_QUEUE_WRITES=0;PUBLICATION=FORBIDDEN')
    print('REPORT=' + str(output))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
