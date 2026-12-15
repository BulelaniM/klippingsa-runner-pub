"""V8.48 read-only PDF evidence continuity for the existing SA Viral Bot DEV tree.

Consumes existing V8.46 and V8.47 JSON; excludes every previously attempted
PDF from a bounded follow-up. Only explicit opt-in enables public official-PDF
requests. Extracted passages are research pointers, never approved claims.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import time
from typing import Callable

from .pdf_evidence_v847 import (
    MAX_PDF_BYTES, MAX_READS, collect_candidates, eligible_pdf_url,
    _parse_in_subprocess, _failure_kind,
)

ALLOWED_PRIOR_STATES = frozenset({
    'TEXT_EXCERPTS_UNVERIFIED', 'PDF_READ_NO_SELECTABLE_TEXT',
    'PDF_REVIEW_FAILED_OR_REFUSED', 'FETCH_ATTEMPTED_UNAPPROVED',
})


def _load_json(path: Path, *, expected_version: str) -> dict:
    if not path.is_file() or path.stat().st_size > 3_000_000:
        raise ValueError('INPUT_REPORT_MISSING_OR_OVERSIZE')
    obj = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(obj, dict) or obj.get('version') != expected_version:
        raise ValueError('INPUT_REPORT_VERSION_MISMATCH')
    return obj


def plan(archive: dict, prior: dict, *, max_reads: int = 4) -> dict:
    """Inventory pending docs, favor under-sampled families, never retry by default."""
    if type(max_reads) is not int or not 0 <= max_reads <= MAX_READS:
        raise ValueError('FOLLOWUP_BUDGET_INVALID')
    if not isinstance(prior, dict) or prior.get('version') != 'V8.47':
        raise ValueError('PRIOR_V847_REPORT_REQUIRED')
    inv = collect_candidates(archive)
    if not isinstance(prior.get('candidates'), list) or len(prior['candidates']) > 250:
        raise ValueError('PRIOR_CANDIDATES_INVALID')

    inventory = {row['url']: row for row in inv['candidates']}
    previous = {}
    for item in prior['candidates']:
        if not isinstance(item, dict) or not isinstance(item.get('url'), str):
            continue
        checked = eligible_pdf_url(item['url'])
        if checked is None or checked[0] not in inventory:
            continue
        status = item.get('status')
        if status in ALLOWED_PRIOR_STATES:
            # Fail closed on duplicates, keeping the first completed result.
            previous.setdefault(item['url'], item)
    # Do not rely on a previous report's selected_url list if it disagrees with
    # detailed rows, but exclude every such eligible URL as an extra precaution.
    prior_selected = prior.get('selected_candidate_urls', [])
    if not isinstance(prior_selected, list) or len(prior_selected) > 250:
        raise ValueError('PRIOR_SELECTED_URLS_INVALID')
    for url in prior_selected:
        if isinstance(url, str) and url in inventory:
            previous.setdefault(url, {'url': url, 'status': 'ATTEMPT_RECORDED_WITHOUT_DETAILS',
                                        'source_family': inventory[url]['source_family']})

    already = Counter(row['source_family'] for row in previous.values())
    pending = [row for row in inventory.values() if row['url'] not in previous]
    buckets = {family: [r for r in pending if r['source_family'] == family] for family in ('AGSA', 'SIU')}
    selected = []
    allocations = Counter(already)
    # Selecting the family with fewer total attempts makes SIU first after an
    # AGSA-only initial run, even when input URLs are alphabetically ordered.
    while len(selected) < max_reads and any(buckets.values()):
        available = [fam for fam in ('AGSA', 'SIU') if buckets[fam]]
        family = min(available, key=lambda fam: (allocations[fam], fam != 'SIU'))
        row = buckets[family].pop(0)
        selected.append(row)
        allocations[family] += 1
    return {
        'inventory': inv,
        'previous_attempts': previous,
        'pending': pending,
        'selected': selected,
        'previous_family_counts': dict(sorted(already.items())),
        'pending_family_counts': dict(sorted(Counter(r['source_family'] for r in pending).items())),
        'selection_family_counts': dict(sorted(Counter(r['source_family'] for r in selected).items())),
    }


def followup(archive: dict, prior: dict, *, max_reads: int = 4,
             fetch_pdf: Callable[[str], bytes] | None = None,
             parser: Callable[[bytes, str], dict] = _parse_in_subprocess) -> dict:
    p = plan(archive, prior, max_reads=max_reads)
    selected = p['selected'] if fetch_pdf is not None else []
    results = []
    for item in selected:
        record = dict(item)
        record['status'] = 'FETCH_ATTEMPTED_UNAPPROVED'
        try:
            binary = fetch_pdf(record['url'])
            if not isinstance(binary, bytes) or not 10 <= len(binary) <= MAX_PDF_BYTES or not binary.startswith(b'%PDF-'):
                raise ValueError('PDF_SIGNATURE_OR_SIZE_INVALID')
            record['sha256_pdf_bytes'] = hashlib.sha256(binary).hexdigest()
            record['pdf_bytes_read'] = len(binary)
            parsed = parser(binary, str(archive.get('query') or ''))
            if not isinstance(parsed, dict) or parsed.get('status') not in {
                'TEXT_EXCERPTS_UNVERIFIED', 'PDF_READ_NO_SELECTABLE_TEXT'
            }:
                raise ValueError('PDF_PARSER_BAD_RESULT')
            record.update(parsed)
            record['claims_verified'] = False
            record['publication_approved'] = False
        except Exception as exc:
            record['status'] = 'PDF_REVIEW_FAILED_OR_REFUSED'
            record['failure_category'] = _failure_kind(exc)
        results.append(record)

    prior_docs = list(p['previous_attempts'].values())
    successes = [r for r in prior_docs + results if r.get('status') == 'TEXT_EXCERPTS_UNVERIFIED']
    # A provenance index, not a source-of-truth or automatic corroboration result.
    citation_candidates = []
    for row in successes:
        excerpts = row.get('excerpts', [])
        if not isinstance(excerpts, list):
            continue
        for exc in excerpts[:5]:
            if not isinstance(exc, dict) or type(exc.get('page_number')) is not int:
                continue
            snippet = exc.get('text_excerpt_unverified')
            if isinstance(snippet, str) and snippet.strip():
                citation_candidates.append({
                    'source_family': row['source_family'],
                    'document_url_unverified': row['url'],
                    'page_number': exc['page_number'],
                    'text_excerpt_unverified': snippet[:320],
                    'content_sha256': row.get('sha256_pdf_bytes'),
                    'claim_corroborated': False,
                    'rights_cleared': False,
                })

    inv = p['inventory']
    return {
        'version': 'V8.48',
        'status': 'RESEARCH_PDF_CONTINUITY_RELEASE_HOLD',
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'source_report_versions': ['V8.46', 'V8.47'],
        'unique_pdf_candidates': inv['unique_eligible_pdf_urls'],
        'previous_pdf_attempts': len(p['previous_attempts']),
        'previous_documents_with_excerpts': sum(r.get('status') == 'TEXT_EXCERPTS_UNVERIFIED' for r in prior_docs),
        'previous_failures_or_refusals': sum(r.get('status') == 'PDF_REVIEW_FAILED_OR_REFUSED' for r in prior_docs),
        'previous_family_counts': p['previous_family_counts'],
        'unattempted_before_followup': len(p['pending']),
        'pending_family_counts': p['pending_family_counts'],
        'selection_family_counts': p['selection_family_counts'],
        'followup_selected_count': len(p['selected']) if fetch_pdf is not None else 0,
        'followup_attempted_count': len(results),
        'followup_text_documents': sum(r.get('status') == 'TEXT_EXCERPTS_UNVERIFIED' for r in results),
        'followup_failed_or_refused': sum(r.get('status') == 'PDF_REVIEW_FAILED_OR_REFUSED' for r in results),
        'total_documents_with_excerpts': len(successes),
        'unattempted_after_followup': len(p['pending']) - len(results),
        'prior_attempts': prior_docs,
        'followup_results': results,
        'citation_candidates_unverified': citation_candidates[:35],
        'citation_candidates_total': len(citation_candidates),
        'claims_independently_verified': False,
        'rights_cleared': False,
        'editorial_approved': False,
        'real_queue_writes': 0,
        'publication': 'FORBIDDEN',
        'release_gate': {'status': 'HOLD', 'reason': 'DOCUMENT_CONTEXT_AND_INDEPENDENT_CLAIM_CORROBORATION_PENDING'},
        'notes': [
            'All previously attempted documents are skipped, including failures.',
            'No SIU PDF can be sampled if no eligible SIU candidate appears in the source report.',
            'A PDF excerpt and official host do not independently corroborate any claim.',
            'No OCR, media licensing, queue promotion or publication is performed.',
        ],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root', type=Path, required=True)
    ap.add_argument('--triage-input', type=Path, required=True)
    ap.add_argument('--previous-pdf-input', type=Path, required=True)
    ap.add_argument('--output', type=Path, required=True)
    ap.add_argument('--max-pdf-reads', type=int, default=4)
    ap.add_argument('--max-pdf-bytes', type=int, default=2_000_000)
    ap.add_argument('--allow-bounded-official-pdfs', action='store_true')
    args = ap.parse_args(argv)
    root = args.root.resolve()
    src = args.triage_input.resolve()
    prev_src = args.previous_pdf_input.resolve()
    output = args.output.resolve()
    if not (root / 'bot.py').is_file() or not (root / 'sources/pdf_evidence_v847.py').is_file():
        ap.error('ORIGINAL_V847_DEV_ROOT_REQUIRED')
    if not src.is_file() or not prev_src.is_file():
        ap.error('INPUT_REPORT_MISSING')
    if len({src, prev_src, output}) != 3 or any(root == p or root in p.parents for p in (src, prev_src, output)):
        ap.error('REPORTS_MUST_BE_DISTINCT_AND_OUTSIDE_DEV')
    if type(args.max_pdf_reads) is not int or not 0 <= args.max_pdf_reads <= MAX_READS:
        ap.error('INVALID_PDF_READ_COUNT')
    if not 100_000 <= args.max_pdf_bytes <= MAX_PDF_BYTES:
        ap.error('INVALID_MAX_PDF_BYTES')

    archive = _load_json(src, expected_version='V8.46')
    prior = _load_json(prev_src, expected_version='V8.47')
    fetch = None
    if args.allow_bounded_official_pdfs:
        import os
        from .http_safe import SafeFetcher
        from .windows_tls import WindowsTLS
        transport = WindowsTLS(root) if os.name == 'nt' else None
        safe = SafeFetcher(root / 'work/research/http', transport=transport, max_bytes=args.max_pdf_bytes)
        def fetch(url: str) -> bytes:
            if eligible_pdf_url(url) is None:
                raise ValueError('OFFICIAL_DIRECT_PDF_REQUIRED')
            data, final, mime = safe.fetch_bytes(
                url, max_bytes=args.max_pdf_bytes, max_redirects=0,
                deadline=time.monotonic() + 18,
                allowed_types=('application/pdf', 'application/x-pdf'),
            )
            if final != url or eligible_pdf_url(final) is None or mime not in ('application/pdf', 'application/x-pdf'):
                raise ValueError('PDF_HOST_OR_MIME_INVALID')
            return data
    result = followup(archive, prior, max_reads=args.max_pdf_reads, fetch_pdf=fetch)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print('V848_STATUS=' + result['status'])
    print('PDF_CANDIDATES_UNIQUE=' + str(result['unique_pdf_candidates']))
    print('PREVIOUS_ATTEMPTS=' + str(result['previous_pdf_attempts']))
    print('PREVIOUS_DOCUMENTS_TEXT=' + str(result['previous_documents_with_excerpts']))
    print('PENDING_BY_FAMILY=' + json.dumps(result['pending_family_counts'], sort_keys=True))
    print('FOLLOWUP_ATTEMPTED=' + str(result['followup_attempted_count']))
    print('FOLLOWUP_TEXT_DOCUMENTS=' + str(result['followup_text_documents']))
    print('FOLLOWUP_FAILURES=' + str(result['followup_failed_or_refused']))
    print('TOTAL_TEXT_DOCUMENTS=' + str(result['total_documents_with_excerpts']))
    print('RELEASE=HOLD;QUEUE_WRITES=0;PUBLICATION=FORBIDDEN')
    print('REPORT=' + str(output))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
