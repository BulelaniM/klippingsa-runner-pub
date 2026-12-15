"""V8.51: offline research evidence ledger for SA Viral Bot's original DEV pipeline.

Consumes local V8.48/V8.50 unapproved PDF reports, builds deduplicated page
citations, generates document review prompts and conservatively retrieves
lexically related passages for operator-supplied claim drafts. No claims are
verified, no network requests, no queue access, no publication or rendering.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any

VERSION = 'V8.51'
MAX_REPORT_BYTES = 3_000_000
MAX_CLAIMS = 50
MAX_EVIDENCE = 125
HEX64 = re.compile(r'^[0-9a-f]{64}$', re.I)
ID = re.compile(r'^[A-Za-z][A-Za-z0-9_-]{0,39}$')
TOK = re.compile(r'(?u)\b[^\W_]+\b')
STOP = frozenset('a about after again against all also an and any are as at be because been before being between both but by can could did do does during each for from had has have how in into is it its may more most not of on or our over per report reports said say should so such than that the their them there these they this those through to was were what when where which while who why will with would year years south africa auditor general public official document source page investigation investigations government'.split())
NEGATION = frozenset(('no', 'not', 'never', 'without', 'denied', 'denies', 'rejected', 'false', 'incorrect'))


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def _valid_hex(value: Any) -> bool:
    return isinstance(value, str) and bool(HEX64.fullmatch(value))


def _clean(value: Any, limit: int = 320) -> str:
    if not isinstance(value, str):
        return ''
    return ' '.join(value.split())[:limit]


def _tokens(value: str) -> set[str]:
    return {t for t in (w.lower() for w in TOK.findall(value)) if len(t) >= 3 and t not in STOP}


def _negated(value: str) -> bool:
    # Negation cues must be checked before stopword filtering: 'not' is a
    # stopword for matching but can be material to editorial interpretation.
    return bool({w.lower() for w in TOK.findall(value)} & NEGATION)


def _guard_report(report: dict, version: str) -> None:
    if not isinstance(report, dict) or report.get('version') != version:
        raise ValueError('REQUIRED_REPORT_VERSION_' + version)
    if (report.get('publication') != 'FORBIDDEN' or report.get('real_queue_writes') != 0 or
            report.get('editorial_approved') is not False or
            report.get('claims_independently_verified') is not False):
        raise ValueError('UPSTREAM_RELEASE_INVARIANT_' + version)


def _as_evidence(*, raw: dict, source_family: str, doc_hash: str | None,
                 url_hash: str, origin: str, full_url: str | None = None) -> dict | None:
    if not _valid_hex(url_hash) or not isinstance(raw, dict):
        return None
    page = raw.get('page_number')
    if type(page) is not int or not 1 <= page <= 200:
        return None
    snippet = _clean(raw.get('text_excerpt_unverified'))
    if len(snippet) < 10:
        return None
    snippet_hash = _hash(snippet)
    return {
        'citation_id': 'EV-' + _hash(url_hash.lower() + ':' + str(page) + ':' + snippet_hash)[:18].upper(),
        'source_family': source_family,
        'document_url_sha256': url_hash.lower(),
        'document_pdf_sha256': doc_hash.lower() if _valid_hex(doc_hash) else None,
        'document_url_unverified': full_url,
        'page_number': page,
        'text_excerpt_unverified': snippet,
        'excerpt_sha256': snippet_hash,
        'report_origin': origin,
        'document_context_reviewed': False,
        'claim_corroborated': False,
        'rights_cleared': False,
    }


def build_evidence(v848: dict, v850: dict) -> dict:
    """Read-only source construction; independent roots are never automatically certified."""
    _guard_report(v848, 'V8.48')
    _guard_report(v850, 'V8.50')
    if v850.get('probe_matched_official_inventory') is not True:
        raise ValueError('V850_PROBE_INVENTORY_UNVERIFIED')
    old = v848.get('citation_candidates_unverified')
    if not isinstance(old, list) or len(old) > 125:
        raise ValueError('V848_CITATIONS_INVALID')
    evidence: dict[str, dict] = {}
    warnings: list[str] = []
    for row in old:
        if not isinstance(row, dict) or row.get('source_family') not in ('AGSA', 'SIU'):
            continue
        url = row.get('document_url_unverified')
        if not isinstance(url, str) or len(url) > 2000:
            continue
        # Keep the current original router's allowlist and URL restrictions.
        from .pdf_evidence_v847 import eligible_pdf_url
        allowed = eligible_pdf_url(url)
        if allowed is None or allowed[1] != row['source_family']:
            continue
        cite = _as_evidence(raw=row, source_family=row['source_family'],
            doc_hash=row.get('content_sha256'), url_hash=_hash(url),
            origin='V8.48', full_url=url)
        if cite:
            evidence.setdefault(cite['citation_id'], cite)
    doc = v850.get('document')
    if not isinstance(doc, dict):
        raise ValueError('V850_DOCUMENT_INVALID')
    status = doc.get('status')
    if status == 'TEXT_EXCERPTS_UNVERIFIED':
        url_hash = doc.get('url_sha256')
        content_hash = doc.get('expected_pdf_sha256')
        if (not _valid_hex(url_hash) or not _valid_hex(content_hash) or
            doc.get('source_family') not in ('AGSA', 'SIU') or
            not isinstance(doc.get('excerpts_unverified'), list) or
            not 1 <= len(doc['excerpts_unverified']) <= 5):
            raise ValueError('V850_SUCCESS_PROVENANCE_INCOMPLETE')
        rows = doc['excerpts_unverified']
        for row in rows:
            if not isinstance(row, dict) or row.get('document_pdf_sha256') != content_hash or row.get('document_url_sha256') != url_hash:
                raise ValueError('V850_EXCERPT_FINGERPRINT_MISMATCH')
            cite = _as_evidence(raw=row, source_family=doc['source_family'],
                doc_hash=content_hash, url_hash=url_hash, origin='V8.50')
            if cite is None:
                raise ValueError('V850_EXCERPT_INVALID')
            evidence.setdefault(cite['citation_id'], cite)
    else:
        warnings.append('V850_DID_NOT_EXTRACT_TEXT')
    if len(evidence) > MAX_EVIDENCE:
        raise ValueError('EVIDENCE_LIMIT_EXCEEDED')
    items = sorted(evidence.values(), key=lambda x: (x['source_family'], x['document_url_sha256'], x['page_number'], x['citation_id']))
    # Same document sha256 across URLs = one document; absent hash uses URL fingerprint only.
    roots = {}
    for x in items:
        root = x['document_pdf_sha256'] or ('URL_ONLY:' + x['document_url_sha256'])
        roots.setdefault(root, []).append(x)
    if any(x['document_pdf_sha256'] is None for x in items):
        warnings.append('SOME_LEGACY_DOCUMENT_HASHES_MISSING')
    return {
        'evidence': items,
        'excerpts_total': len(items),
        'document_roots_observed_not_independence_verified': len(roots),
        'family_counts': dict(sorted(Counter(x['source_family'] for x in items).items())),
        'warnings': warnings,
    }


def _claims(raw: dict | None) -> list[dict]:
    if raw is None:
        return []
    if not isinstance(raw, dict) or raw.get('version') != 'V8.51-CLAIMS' or not isinstance(raw.get('claims'), list):
        raise ValueError('CLAIMS_FILE_SCHEMA_INVALID')
    rows = raw['claims']
    if len(rows) > MAX_CLAIMS:
        raise ValueError('CLAIM_COUNT_LIMIT')
    parsed = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('claim_id'), str) or not ID.fullmatch(row['claim_id']):
            raise ValueError('CLAIM_ID_INVALID')
        claim_id = row['claim_id']
        text = _clean(row.get('text'), 600)
        if claim_id in seen or not (15 <= len(text) <= 600):
            raise ValueError('CLAIM_DUPLICATE_OR_TEXT_INVALID')
        if row.get('review_status', 'DRAFT_UNVERIFIED') != 'DRAFT_UNVERIFIED':
            raise ValueError('CLAIM_STATUS_CANNOT_BE_PROMOTED')
        seen.add(claim_id)
        parsed.append({'claim_id': claim_id, 'text': text, 'review_status': 'DRAFT_UNVERIFIED'})
    return parsed


def _match(claim: dict, evidence: list[dict]) -> dict:
    words = _tokens(claim['text'])
    results = []
    for item in evidence:
        other = _tokens(item['text_excerpt_unverified'])
        overlap = sorted(words & other)
        ratio = len(overlap) / len(words) if words else 0.0
        if len(overlap) < 2 or ratio < 0.33:
            continue
        maybe_conflict = (_negated(claim['text']) !=
                          _negated(item['text_excerpt_unverified']))
        results.append({'citation_id': item['citation_id'], 'page_number': item['page_number'],
            'source_family': item['source_family'], 'matched_terms': overlap[:15],
            'claim_term_coverage': round(ratio, 3),
            'triage': 'POSSIBLE_WORDING_CONFLICT_REVIEW' if maybe_conflict else 'LEXICAL_RELEVANCE_ONLY',
            'document_context_reviewed': False, 'independent_corroboration': False})
    results.sort(key=lambda x: (-x['claim_term_coverage'], -len(x['matched_terms']), x['citation_id']))
    selected = results[:8]
    roots = {next(item['document_pdf_sha256'] or 'URL_ONLY:' + item['document_url_sha256']
                  for item in evidence if item['citation_id'] == r['citation_id']) for r in selected}
    return {'claim_id': claim['claim_id'], 'claim_text_unverified': claim['text'],
        'match_status': 'POSSIBLE_PASSAGES_NEED_CONTEXT_REVIEW' if selected else 'NO_MATCH_IN_BOUNDED_EXCERPTS',
        'possible_related_passages': selected,
        'distinct_documents_in_shortlist_not_confirmed_independent': len(roots),
        'claim_fact_checked': False, 'independently_corroborated': False,
        'right_of_reply_reviewed': False, 'approved_for_narration': False}


def _prompts(evidence: list[dict]) -> list[dict]:
    prompts = []
    seen = set()
    for row in evidence:
        root = row['document_pdf_sha256'] or row['document_url_sha256']
        if root in seen:
            continue
        seen.add(root)
        prompts.append({'prompt_id': 'Q' + str(len(prompts) + 1).zfill(3),
            'research_question': 'What, if anything, does this official PDF establish for a specific story?',
            'starting_citation_id': row['citation_id'],
            'document_fingerprint_sha256': root,
            'sample_excerpt_unverified': row['text_excerpt_unverified'][:160],
            'requires_full_document_context': True,
            'requires_independent_source_check': True})
    return prompts[:30]


def compile_ledger(v848: dict, v850: dict, claims: dict | None = None) -> dict:
    record = build_evidence(v848, v850)
    drafts = _claims(claims)
    matches = [_match(x, record['evidence']) for x in drafts]
    return {
        'version': VERSION,
        'status': 'RESEARCH_LEDGER_COMPLETE_UNAPPROVED_RELEASE_HOLD',
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'source_reports': ['V8.48', 'V8.50'],
        'evidence_count': record['excerpts_total'],
        'document_roots_observed_not_independence_verified': record['document_roots_observed_not_independence_verified'],
        'source_families': record['family_counts'],
        'warnings': record['warnings'],
        'evidence_ledger': record['evidence'],
        'research_questions': _prompts(record['evidence']),
        'claim_drafts_processed': len(drafts),
        'claim_match_reviews': matches,
        'claims_independently_verified': False,
        'media_rights_cleared': False,
        'editorial_approved': False,
        'narration_approved': False,
        'real_queue_writes': 0,
        'publication': 'FORBIDDEN',
        'release_gate': {'status': 'HOLD', 'reason': 'DOCUMENT_CONTEXT_RIGHTS_AND_INDEPENDENT_CLAIM_CORROBORATION_PENDING'},
        'notes': [
            'Matches are lexical discovery aids, not support, contradiction, or fact-check verdicts.',
            'Multiple pages of one PDF count as one document, and multiple official PDFs are not automatically independent.',
            'The brief excerpts do not replace reading full pages and reviewing dates, context, replies or rights.',
            'All operations are offline, read-only to project code and queues; only the specified output directory is written.'
        ],
    }


def _read(path: Path, version: str, root: Path) -> dict:
    actual = path.resolve()
    if actual == root or root in actual.parents:
        raise ValueError('INPUT_OUTSIDE_DEV_REQUIRED')
    if not actual.is_file() or actual.stat().st_size > MAX_REPORT_BYTES:
        raise ValueError('INPUT_REPORT_MISSING_OR_TOO_LARGE')
    obj = json.loads(actual.read_text(encoding='utf-8-sig'))
    if version == 'V8.51-CLAIMS':
        _claims(obj)
    else:
        _guard_report(obj, version)
    return obj


def _markdown(report: dict) -> str:
    lines = [
        '# V8.51 — Research evidence review (UNAPPROVED)', '',
        '**Publication: FORBIDDEN · Narration: NOT APPROVED · Queue writes: 0**', '',
        f"Evidence snippets: {report['evidence_count']}; document fingerprints: {report['document_roots_observed_not_independence_verified']}; claim drafts: {report['claim_drafts_processed']}.", '',
        '## Sources and reading pointers', ''
    ]
    for row in report['evidence_ledger']:
        quote = row['text_excerpt_unverified'].replace('|', '\\|').replace('`', "'")
        lines.append(f"- **{row['citation_id']}** · {row['source_family']} · PDF page {row['page_number']} · PDF hash `{row['document_pdf_sha256'] or 'NOT_RECORDED'}` · {quote}")
    lines.extend(['', '## Claim matching (research-only)', ''])
    if not report['claim_match_reviews']:
        lines.append('No claim draft was supplied. Use CLAIMS_REVIEW_TEMPLATE.json to add operator-reviewed claim drafts and rerun this offline ledger. No claims were inferred from excerpt snippets.')
    for item in report['claim_match_reviews']:
        lines.append(f"### {item['claim_id']} — {item['match_status']}")
        lines.append(item['claim_text_unverified'])
        for p in item['possible_related_passages']:
            lines.append(f"- {p['citation_id']} · page {p['page_number']} · {p['triage']} · overlap {p['claim_term_coverage']:.2f}")
        lines.append('**Fact checked:** No. **Approved:** No.')
    lines.extend(['', '## Editorial controls', '',
        'All excerpts and claims require full context, editorial review, independent corroboration and rights assessment before any story or media release.', ''])
    return '\n'.join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root', required=True, type=Path)
    ap.add_argument('--v848', required=True, type=Path)
    ap.add_argument('--v850', required=True, type=Path)
    ap.add_argument('--output-dir', required=True, type=Path)
    ap.add_argument('--claims', type=Path)
    opts = ap.parse_args(argv)
    root = opts.root.resolve()
    if not (root / 'bot.py').is_file() or not (root / 'sources/pdf_probe_bridge_v850.py').is_file():
        ap.error('ORIGINAL_V850_DEV_REQUIRED')
    out = opts.output_dir.resolve()
    report_paths = [opts.v848.resolve(), opts.v850.resolve()]
    if opts.claims:
        report_paths.append(opts.claims.resolve())
    if len(set(report_paths + [out])) != len(report_paths) + 1 or out == root or root in out.parents:
        ap.error('OUTPUT_AND_INPUTS_DISTINCT_OUTSIDE_DEV')
    if any(out == path or out in path.parents for path in report_paths):
        ap.error('INPUTS_MUST_NOT_BE_INSIDE_OUTPUT_DIR')
    prior = _read(opts.v848, 'V8.48', root)
    current = _read(opts.v850, 'V8.50', root)
    claims = _read(opts.claims, 'V8.51-CLAIMS', root) if opts.claims else None
    result = compile_ledger(prior, current, claims)
    if out.exists() and any(out.iterdir()):
        ap.error('OUTPUT_DIRECTORY_MUST_BE_EMPTY')
    out.mkdir(parents=True, exist_ok=True)
    (out / 'V851_EVIDENCE_LEDGER_UNAPPROVED.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    (out / 'V851_REVIEW_NOT_FOR_PUBLICATION.md').write_text(_markdown(result), encoding='utf-8')
    template = {'version': 'V8.51-CLAIMS', 'claims': [],
       'instructions': 'Enter only draft claims you want to investigate; each: claim_id, text, review_status=DRAFT_UNVERIFIED. No script or claim is automatically approved.'}
    (out / 'CLAIMS_REVIEW_TEMPLATE.json').write_text(json.dumps(template, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('V851_STATUS=' + result['status'])
    print('EVIDENCE_EXCERPTS=' + str(result['evidence_count']))
    print('DOCUMENT_ROOTS_UNVERIFIED=' + str(result['document_roots_observed_not_independence_verified']))
    print('CLAIM_DRAFTS=' + str(result['claim_drafts_processed']))
    print('NETWORK=NO;QUEUES=0;NARRATION=NOT_APPROVED;PUBLICATION=FORBIDDEN')
    print('REPORT=' + str(out / 'V851_EVIDENCE_LEDGER_UNAPPROVED.json'))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
