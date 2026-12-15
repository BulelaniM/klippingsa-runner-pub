"""V8.49 official PDF access diagnostics, DEV-only and fail-closed.

Reads V8.46/V8.47/V8.48 provenance without changing prior outcomes. An
explicit flag permits at most one new eligible official PDF URL probe through
SafeFetcher (including its robots-policy request). The fetched bytes are never
saved, parsed, or promoted. Raw exceptions and response bodies are never logged.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit
import re
import subprocess
import time
from typing import Callable

from .http_safe import FetchRefused
from .pdf_evidence_v847 import MAX_PDF_BYTES, collect_candidates, eligible_pdf_url

MAX_REPORT_BYTES = 3_000_000


def classify_failure(exc: Exception) -> str:
    """Return an allowlisted diagnostic, never arbitrary exception text."""
    if isinstance(exc, (TimeoutError, subprocess.TimeoutExpired)):
        return 'TRANSPORT_TIMEOUT'
    if isinstance(exc, FetchRefused):
        reason = str(exc).strip().lower()
        if reason in {'robots_unavailable', 'robots_disallowed', 'robots_ambiguous_response'}:
            return 'ROBOTS_POLICY_OR_UNAVAILABLE'
        if reason in {'deadline_exceeded', 'deadline_before_polite_request'}:
            return 'DEADLINE_BUDGET'
        if reason in {'dns_unavailable', 'nonpublic_dns_address', 'private_hostname',
                      'public_http_url_required', 'non_public_address'}:
            return 'DNS_OR_URL_SAFETY_REFUSAL'
        if reason == 'response_size_limit':
            return 'RESPONSE_SIZE_LIMIT'
        if reason == 'unsupported_content_type':
            return 'CONTENT_TYPE_REFUSED'
        if reason == 'compressed_response_refused':
            return 'CONTENT_ENCODING_REFUSED'
        if reason in {'redirect_limit', 'redirect_without_location'}:
            return 'REDIRECT_REFUSED'
        if reason in {'invalid_port', 'nonstandard_port', 'url_control_character',
                      'credential_query_refused'}:
            return 'URL_POLICY_REFUSED'
        if reason == 'verified_windows_https_required':
            return 'WINDOWS_TRANSPORT_POLICY_REFUSED'
        m = re.fullmatch(r'http_([1-5][0-9]{2})', reason)
        if m:
            return 'HTTP_' + m.group(1)
        m = re.fullmatch(r'schannel_verified_transport_failed_([0-9]{1,3})', reason)
        if m:
            code = int(m.group(1))
            if code == 28:
                return 'WINDOWS_CURL_TIMEOUT'
            if code == 60:
                return 'WINDOWS_TLS_TRUST_FAILED'
            if code == 6:
                return 'WINDOWS_CURL_DNS_ERROR'
            if code in (35, 51, 58, 59, 77):
                return 'WINDOWS_CURL_TLS_ERROR'
            return 'WINDOWS_CURL_EXIT_' + str(code)
        return 'SAFE_FETCH_REFUSED_OTHER'
    if isinstance(exc, OSError):
        return 'TRANSPORT_OS_ERROR'
    if isinstance(exc, ValueError):
        return 'INPUT_OR_RESPONSE_REFUSED'
    return 'UNCLASSIFIED_EXCEPTION'


def _require_report(report: dict, expected: str) -> None:
    if not isinstance(report, dict) or report.get('version') != expected:
        raise ValueError('REPORT_VERSION_MISMATCH_' + expected)


def audit(archive: dict, first: dict, followup: dict, *,
          fetch: Callable[[str], bytes] | None = None, max_bytes: int = 2_000_000) -> dict:
    """Merge existing report outcomes and optionally probe one previously unseen URL."""
    _require_report(archive, 'V8.46')
    _require_report(first, 'V8.47')
    _require_report(followup, 'V8.48')
    if type(max_bytes) is not int or not 100_000 <= max_bytes <= MAX_PDF_BYTES:
        raise ValueError('PROBE_BYTES_BUDGET_INVALID')
    if fetch is not None and not callable(fetch):
        raise ValueError('FETCH_CALLBACK_INVALID')
    inventory = collect_candidates(archive)
    candidates = {c['url']: c for c in inventory['candidates']}
    attempted: dict[str, dict] = {}

    def record(url: object, status: object, source: str, failure: object = None) -> None:
        checked = eligible_pdf_url(url)
        if checked is None or checked[0] not in candidates:
            return
        clean = checked[0]
        # First result wins, but mark a later follow-up attempt over a bare selected URL.
        entry = {'source_family': checked[1], 'source_report': source,
                 'outcome': status if isinstance(status, str) else 'ATTEMPT_RECORDED',
                 'failure_category': failure if isinstance(failure, str) and
                 re.fullmatch(r'[A-Z0-9_]{1,75}', failure) else None}
        if clean not in attempted or attempted[clean]['outcome'] == 'ATTEMPT_RECORDED':
            attempted[clean] = entry

    if not isinstance(first.get('candidates'), list) or len(first['candidates']) > 250:
        raise ValueError('V847_CANDIDATES_INVALID')
    if not isinstance(first.get('selected_candidate_urls'), list) or len(first['selected_candidate_urls']) > 250:
        raise ValueError('V847_SELECTION_INVALID')
    for url in first['selected_candidate_urls']:
        record(url, 'ATTEMPT_RECORDED', 'V8.47')
    for row in first['candidates']:
        if isinstance(row, dict) and row.get('status') != 'OFFICIAL_PDF_CANDIDATE_UNOPENED':
            record(row.get('url'), row.get('status'), 'V8.47', row.get('failure_category'))

    followups = followup.get('followup_results')
    if not isinstance(followups, list) or len(followups) > 250:
        raise ValueError('V848_FOLLOWUP_ROWS_INVALID')
    for row in followups:
        if isinstance(row, dict):
            record(row.get('url'), row.get('status'), 'V8.48', row.get('failure_category'))
    if type(followup.get('followup_attempted_count')) is not int or followup['followup_attempted_count'] != len(followups):
        raise ValueError('V848_ATTEMPT_COUNT_INCONSISTENT')
    if type(followup.get('previous_pdf_attempts')) is not int or followup['previous_pdf_attempts'] < 0:
        raise ValueError('V848_PRIOR_COUNT_INVALID')

    remaining = [c for c in inventory['candidates'] if c['url'] not in attempted]
    previous_failure = dict(sorted(Counter(x['failure_category'] or 'UNKNOWN_OR_NONE'
                                          for x in attempted.values() if x['outcome'] == 'PDF_REVIEW_FAILED_OR_REFUSED').items()))
    domains = Counter(urlsplit(c['url']).hostname or ''
                      for c in inventory['candidates'])
    probe_result = {'status': 'NOT_AUTHORIZED', 'source_family': None,
                    'failure_category': None, 'bytes_read': 0, 'sha256': None}
    if fetch is not None:
        if not remaining:
            probe_result['status'] = 'NO_UNATTEMPTED_CANDIDATE'
        else:
            candidate = remaining[0]
            probe_result['source_family'] = candidate['source_family']
            # Report SHA-256 of official URL, not the address or arbitrary error text.
            probe_result['url_sha256'] = hashlib.sha256(candidate['url'].encode('utf-8')).hexdigest()
            try:
                data = fetch(candidate['url'])
                if not isinstance(data, bytes) or not 10 <= len(data) <= max_bytes:
                    raise ValueError('PDF_RESPONSE_SIZE_OR_TYPE_INVALID')
                if not data.startswith(b'%PDF-'):
                    probe_result['status'] = 'PDF_SIGNATURE_REFUSED'
                    probe_result['failure_category'] = 'NON_PDF_RESPONSE'
                else:
                    probe_result['status'] = 'PDF_BYTES_AVAILABLE_NOT_PARSED_UNVERIFIED'
                    probe_result['bytes_read'] = len(data)
                    probe_result['sha256'] = hashlib.sha256(data).hexdigest()
            except Exception as exc:
                probe_result['status'] = 'PDF_PROBE_FAILED_OR_REFUSED'
                probe_result['failure_category'] = classify_failure(exc)

    return {
        'version': 'V8.49', 'status': 'PDF_ACCESS_DIAGNOSTICS_RELEASE_HOLD',
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'unique_candidate_count': inventory['unique_eligible_pdf_urls'],
        'candidate_families': inventory['family_counts'],
        'candidate_hosts': dict(sorted(domains.items())),
        'prior_attempts_distinct': len(attempted),
        'prior_attempts_by_family': dict(sorted(Counter(x['source_family'] for x in attempted.values()).items())),
        'prior_successful_documents': sum(x['outcome'] == 'TEXT_EXCERPTS_UNVERIFIED' for x in attempted.values()),
        'prior_failure_categories_recorded': previous_failure,
        'pending_before_probe': len(remaining),
        'pending_by_family': dict(sorted(Counter(x['source_family'] for x in remaining).items())),
        'probe': probe_result,
        'probe_attempted_count': 1 if fetch is not None and remaining else 0,
        'claims_independently_verified': False,
        'media_rights_cleared': False,
        'editorial_approved': False,
        'real_queue_writes': 0,
        'publication': 'FORBIDDEN',
        'release_gate': {'status': 'HOLD', 'reason': 'SINGLE_PROVIDER_DOCUMENTS_UNCORROBORATED'},
        'notes': [
            'Prior generic PROVIDER_EXCEPTION categories cannot be retrospectively diagnosed.',
            'Previously attempted PDFs are never retried by this tool.',
            'A live probe checks one new official URL through robots-aware SafeFetcher; robots.txt may be requested.',
            'The probe does not parse or retain PDF bytes, approve claims, or grant media rights.',
            'If no SIU PDF candidates are in V8.46, no SIU PDF is invented.',
        ],
    }


def _load(path: Path, version: str) -> dict:
    if not path.is_file() or path.stat().st_size > MAX_REPORT_BYTES:
        raise ValueError('REPORT_MISSING_OR_OVERSIZE_' + version)
    obj = json.loads(path.read_text(encoding='utf-8-sig'))
    _require_report(obj, version)
    return obj


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--triage', type=Path, required=True)
    parser.add_argument('--v847', type=Path, required=True)
    parser.add_argument('--v848', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--allow-one-official-pdf-probe', action='store_true')
    parser.add_argument('--max-pdf-bytes', type=int, default=2_000_000)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    paths = [args.triage.resolve(), args.v847.resolve(), args.v848.resolve(), args.output.resolve()]
    if not (root / 'bot.py').is_file() or not (root / 'sources/pdf_followup_v848.py').is_file():
        parser.error('ORIGINAL_V848_DEV_ROOT_REQUIRED')
    if len(set(paths)) != 4 or any(p == root or root in p.parents for p in paths):
        parser.error('REPORTS_MUST_BE_DISTINCT_AND_OUTSIDE_DEV')
    reports = [_load(path, version) for path, version in zip(paths, ('V8.46', 'V8.47', 'V8.48'))]
    callback = None
    if args.allow_one_official_pdf_probe:
        import os
        from .http_safe import SafeFetcher
        from .windows_tls import WindowsTLS
        transport = WindowsTLS(root) if os.name == 'nt' else None
        safe = SafeFetcher(root / 'work/research/http', transport=transport,
                           max_bytes=args.max_pdf_bytes)
        def callback(url: str) -> bytes:
            if eligible_pdf_url(url) is None:
                raise ValueError('OFFICIAL_PDF_URL_REQUIRED')
            data, final, mime = safe.fetch_bytes(
                url, max_bytes=args.max_pdf_bytes, max_redirects=0,
                deadline=time.monotonic() + 18,
                allowed_types=('application/pdf', 'application/x-pdf'))
            if final != url or mime not in {'application/pdf', 'application/x-pdf'}:
                raise ValueError('PDF_HOST_OR_MIME_INVALID')
            return data
    result = audit(*reports, fetch=callback, max_bytes=args.max_pdf_bytes)
    paths[-1].parent.mkdir(parents=True, exist_ok=True)
    paths[-1].write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print('V849_STATUS=' + result['status'])
    print('PRIOR_ATTEMPTS=' + str(result['prior_attempts_distinct']))
    print('PRIOR_FAILURES=' + json.dumps(result['prior_failure_categories_recorded'], sort_keys=True))
    print('PENDING=' + str(result['pending_before_probe']))
    print('FAMILIES=' + json.dumps(result['pending_by_family'], sort_keys=True))
    print('PROBE_STATUS=' + str(result['probe']['status']))
    print('PROBE_FAILURE=' + str(result['probe']['failure_category']))
    print('RELEASE=HOLD;QUEUE_WRITES=0;PUBLICATION=FORBIDDEN')
    print('REPORT=' + str(paths[-1]))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
