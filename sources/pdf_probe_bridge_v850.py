"""V8.50: read-only bridge from a successful PDF probe to page-numbered research evidence.

One opt-in retrieval of the exact official PDF identified by the successful V8.49
probe. The content digest must agree with that probe before the existing bounded
parser runs. No fetched PDF is retained, no claim is corroborated or approved,
and no story can be queued or published by this module.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import time
from typing import Callable

from .pdf_evidence_v847 import (
    MAX_PDF_BYTES, _parse_in_subprocess, collect_candidates, eligible_pdf_url,
)
from .pdf_diagnostics_v849 import classify_failure

REPORT_MAX_BYTES = 3_000_000
HEX64 = re.compile(r'^[a-fA-F0-9]{64}$')
ALLOWED_PARSE_RESULTS = frozenset({'TEXT_EXCERPTS_UNVERIFIED', 'PDF_READ_NO_SELECTABLE_TEXT'})


def _report_guard(doc: dict, version: str) -> None:
    if not isinstance(doc, dict) or doc.get('version') != version:
        raise ValueError('INPUT_VERSION_MISMATCH_' + version)
    if doc.get('publication') != 'FORBIDDEN' or doc.get('claims_independently_verified') is not False:
        # V8.46 uses a different field name and is treated below.
        if version != 'V8.46':
            raise ValueError('PRIOR_REPORT_RELEASE_INVARIANT')
    if version == 'V8.46' and doc.get('publication') != 'FORBIDDEN':
        raise ValueError('TRIAGE_RELEASE_INVARIANT')


def plan(triage: dict, prior_v848: dict, probe_v849: dict) -> dict:
    """Strictly identify the one PDF sampled successfully in V8.49."""
    _report_guard(triage, 'V8.46')
    _report_guard(prior_v848, 'V8.48')
    _report_guard(probe_v849, 'V8.49')
    inventory = collect_candidates(triage)
    if inventory['unique_eligible_pdf_urls'] != probe_v849.get('unique_candidate_count'):
        raise ValueError('INVENTORY_DRIFT_FROM_PROBE')
    probe = probe_v849.get('probe')
    if not isinstance(probe, dict) or probe.get('status') != 'PDF_BYTES_AVAILABLE_NOT_PARSED_UNVERIFIED':
        raise ValueError('SUCCESSFUL_PROBE_REQUIRED')
    if probe_v849.get('probe_attempted_count') != 1:
        raise ValueError('ONE_PROBE_RECEIPT_REQUIRED')
    digest = probe.get('sha256')
    target = probe.get('url_sha256')
    n_bytes = probe.get('bytes_read')
    if not isinstance(digest, str) or not HEX64.fullmatch(digest):
        raise ValueError('PROBE_CONTENT_HASH_MISSING')
    if not isinstance(target, str) or not HEX64.fullmatch(target):
        raise ValueError('PROBE_URL_HASH_MISSING')
    if type(n_bytes) is not int or not 10 <= n_bytes <= MAX_PDF_BYTES:
        raise ValueError('PROBE_BYTES_INVALID')
    matches = [row for row in inventory['candidates']
               if hashlib.sha256(row['url'].encode('utf-8')).hexdigest() == target.lower()]
    if len(matches) != 1:
        raise ValueError('PROBE_NOT_FOUND_IN_OFFICIAL_INVENTORY')
    row = matches[0]
    if eligible_pdf_url(row['url']) is None or row['source_family'] != probe.get('source_family'):
        raise ValueError('PROBE_FAMILY_OR_URL_MISMATCH')
    if type(probe_v849.get('prior_attempts_distinct')) is not int or probe_v849['prior_attempts_distinct'] < 0:
        raise ValueError('PRIOR_ATTEMPTS_INVALID')
    prior_rows = prior_v848.get('citation_candidates_unverified')
    if not isinstance(prior_rows, list) or len(prior_rows) > 100:
        raise ValueError('PRIOR_EXCERPTS_INVALID')
    # This report is a read-only snapshot. Previously obtained excerpts remain
    # in the original V8.48 report; we provide bounded provenance links only.
    refs = []
    for record in prior_rows:
        if not isinstance(record, dict):
            continue
        raw = record.get('document_url_unverified')
        page = record.get('page_number')
        if eligible_pdf_url(raw) and type(page) is int and 1 <= page <= 200:
            refs.append({'document_url_sha256': hashlib.sha256(raw.encode('utf-8')).hexdigest(),
                         'source_family': record.get('source_family'), 'page_number': page,
                         'content_sha256': record.get('content_sha256'), 'claim_corroborated': False})
    return {'candidate': row, 'expected_sha256': digest.lower(), 'expected_bytes': n_bytes,
            'probe_url_sha256': target.lower(), 'prior_research_citations': refs[:35],
            'prior_text_docs': probe_v849.get('prior_successful_documents', 0),
            'unique_candidates': inventory['unique_eligible_pdf_urls']}


def bridge(triage: dict, prior_v848: dict, probe_v849: dict, *,
           fetch_pdf: Callable[[str], bytes] | None = None,
           parser: Callable[[bytes, str], dict] = _parse_in_subprocess,
           max_bytes: int = MAX_PDF_BYTES) -> dict:
    if type(max_bytes) is not int or not 100_000 <= max_bytes <= MAX_PDF_BYTES:
        raise ValueError('MAX_BYTES_INVALID')
    p = plan(triage, prior_v848, probe_v849)
    if fetch_pdf is not None and not callable(fetch_pdf):
        raise ValueError('FETCH_CALLBACK_INVALID')
    if not callable(parser):
        raise ValueError('PARSER_CALLBACK_INVALID')
    if p['expected_bytes'] > max_bytes:
        raise ValueError('PROBE_EXCEEDS_NEW_SIZE_LIMIT')
    chosen = p['candidate']
    outcome = {'status': 'NOT_AUTHORIZED_OFFLINE_ONLY', 'source_family': chosen['source_family'],
               'url_sha256': p['probe_url_sha256'], 'expected_bytes': p['expected_bytes'],
               'expected_pdf_sha256': p['expected_sha256'], 'failure_category': None,
               'pdf_page_count': None, 'excerpts_unverified': []}
    if fetch_pdf is not None:
        outcome['status'] = 'RETRIEVAL_ATTEMPTED_UNAPPROVED'
        try:
            data = fetch_pdf(chosen['url'])
            if not isinstance(data, bytes) or len(data) > max_bytes or len(data) < 10 or not data.startswith(b'%PDF-'):
                raise ValueError('PDF_BYTES_INVALID_OR_OVERSIZE')
            digest = hashlib.sha256(data).hexdigest()
            if len(data) != p['expected_bytes'] or digest != p['expected_sha256']:
                outcome['status'] = 'DOCUMENT_CHANGED_SINCE_V849_PROBE'
                outcome['failure_category'] = 'CONTENT_HASH_OR_SIZE_MISMATCH'
            else:
                parsed = parser(data, str(triage.get('query') or ''))
                if not isinstance(parsed, dict) or parsed.get('status') not in ALLOWED_PARSE_RESULTS:
                    raise ValueError('PDF_PARSER_RESULT_INVALID')
                excerpts = parsed.get('excerpts', [])
                if not isinstance(excerpts, list) or len(excerpts) > 5:
                    raise ValueError('PDF_EXCERPT_FORMAT_INVALID')
                safe_excerpts = []
                for exc in excerpts:
                    if not isinstance(exc, dict) or type(exc.get('page_number')) is not int or not 1 <= exc['page_number'] <= 200:
                        raise ValueError('PDF_EXCERPT_PAGE_INVALID')
                    snippet = exc.get('text_excerpt_unverified')
                    if not isinstance(snippet, str) or len(snippet) > 320:
                        raise ValueError('PDF_EXCERPT_TEXT_INVALID')
                    safe_excerpts.append({'page_number': exc['page_number'], 'text_excerpt_unverified': snippet,
                                          'document_url_sha256': p['probe_url_sha256'],
                                          'document_pdf_sha256': digest, 'claim_corroborated': False})
                outcome['status'] = parsed['status']
                outcome['pdf_page_count'] = parsed.get('pdf_page_count')
                outcome['pages_inspected'] = parsed.get('pages_inspected')
                outcome['excerpts_unverified'] = safe_excerpts
                outcome['bytes_read'] = len(data)
        except Exception as exc:
            outcome['status'] = 'PDF_REVIEW_FAILED_OR_REFUSED'
            outcome['failure_category'] = classify_failure(exc)
    return {'version': 'V8.50', 'status': 'PDF_PROBE_EVIDENCE_BRIDGE_RELEASE_HOLD',
            'generated_utc': datetime.now(timezone.utc).isoformat(),
            'prior_successful_documents': p['prior_text_docs'],
            'prior_research_citations': p['prior_research_citations'],
            'unique_official_pdf_candidates': p['unique_candidates'],
            'probe_matched_official_inventory': True,
            'retrieval_attempted': 1 if fetch_pdf is not None else 0,
            'document': outcome,
            'claims_independently_verified': False, 'media_rights_cleared': False,
            'editorial_approved': False, 'real_queue_writes': 0,
            'publication': 'FORBIDDEN',
            'release_gate': {'status': 'HOLD', 'reason': 'CLAIMS_NOT_INDEPENDENTLY_CORROBORATED'},
            'notes': ['Rechecks the exact V8.49 successful PDF fingerprint, not a different URL.',
                      'An unsuccessful content-hash match prevents parsing and evidence promotion.',
                      'Page excerpts are research pointers only; no claim approval, queueing or publishing.',
                      'PDF bytes are processed in memory, not retained on disk.']}


def _load(path: Path, version: str) -> dict:
    if not path.is_file() or path.stat().st_size > REPORT_MAX_BYTES:
        raise ValueError('REPORT_NOT_FOUND_OR_TOO_LARGE_' + version)
    doc = json.loads(path.read_text(encoding='utf-8-sig'))
    _report_guard(doc, version)
    return doc


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root', type=Path, required=True)
    ap.add_argument('--triage', type=Path, required=True)
    ap.add_argument('--v848', type=Path, required=True)
    ap.add_argument('--successful-v849', type=Path, required=True)
    ap.add_argument('--output', type=Path, required=True)
    ap.add_argument('--allow-one-official-pdf-retrieval-and-parse', action='store_true')
    ap.add_argument('--max-pdf-bytes', type=int, default=3_000_000)
    args = ap.parse_args(argv)
    root = args.root.resolve()
    paths = [x.resolve() for x in (args.triage, args.v848, args.successful_v849, args.output)]
    if not (root / 'bot.py').is_file() or not (root / 'sources/pdf_diagnostics_v849.py').is_file():
        ap.error('ORIGINAL_V849_DEV_ROOT_REQUIRED')
    if len(set(paths)) != 4 or any(p == root or root in p.parents for p in paths):
        ap.error('INPUTS_AND_OUTPUT_MUST_BE_DISTINCT_AND_OUTSIDE_DEV')
    docs = [_load(path, ver) for path, ver in zip(paths, ('V8.46', 'V8.48', 'V8.49'))]
    fetch = None
    if args.allow_one_official_pdf_retrieval_and_parse:
        from .http_safe import SafeFetcher
        from .windows_tls import WindowsTLS
        transport = WindowsTLS(root) if os.name == 'nt' else None
        safe = SafeFetcher(root / 'work/research/http', transport=transport, max_bytes=args.max_pdf_bytes)
        def fetch(url: str) -> bytes:
            if eligible_pdf_url(url) is None:
                raise ValueError('OFFICIAL_PDF_REQUIRED')
            data, final, mime = safe.fetch_bytes(url, max_bytes=args.max_pdf_bytes,
                max_redirects=0, deadline=time.monotonic() + 20,
                allowed_types=('application/pdf', 'application/x-pdf'))
            if final != url or mime not in ('application/pdf', 'application/x-pdf'):
                raise ValueError('OFFICIAL_PDF_RESPONSE_REFUSED')
            return data
    result = bridge(*docs, fetch_pdf=fetch, max_bytes=args.max_pdf_bytes)
    paths[-1].parent.mkdir(parents=True, exist_ok=True)
    paths[-1].write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('V850_STATUS=' + result['status'])
    print('RETRIEVAL_ATTEMPTED=' + str(result['retrieval_attempted']))
    print('PDF_STATUS=' + str(result['document']['status']))
    print('EXCERPTS=' + str(len(result['document']['excerpts_unverified'])))
    print('RELEASE=HOLD;QUEUE_WRITES=0;PUBLICATION=FORBIDDEN')
    print('REPORT=' + str(paths[-1]))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
