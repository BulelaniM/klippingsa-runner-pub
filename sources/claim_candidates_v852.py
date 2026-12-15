"""V8.52 additive, offline research packet built from the V8.51 evidence ledger.

Automated text suggestions are *not* factual findings: this module neither
verifies a claim nor admits a story into scripting, rendering or publication.
Excerpts are bounded and may truncate sentences or omit crucial context.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any

from .claim_evidence_v851 import _match, _tokens

VERSION = 'V8.52'
MAX_BYTES = 3_000_000
MAX_EVIDENCE = 125
MAX_SUGGESTED = 40
HEX = re.compile(r'^[0-9a-f]{64}$', re.IGNORECASE)
SENTENCE = re.compile(r'(?<!\w)([^.!?\r\n]{30,250}[.!?])(?=\s|$)')
TOPICS = {
    'procurement_oversight': r'\b(procurement|tender|bid|contract|supplier|supply chain)\b',
    'audit_outcomes': r'\b(audit|audits|auditor|qualified|disclaimer|finding|findings)\b',
    'public_finances': r'\b(expenditure|revenue|budget|finance|financial|irregular|fruitless|wasteful)\b',
    'governance_controls': r'\b(control|controls|oversight|governance|compliance|accountability)\b',
    'public_services': r'\b(municipal|municipality|municipalities|education|health|water|service|services)\b',
}


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode('utf-8')).hexdigest()


def _clean(s: Any) -> str:
    return ' '.join(s.split()) if isinstance(s, str) else ''


def _root(row: dict) -> str:
    return row['document_pdf_sha256'] or 'URL_ONLY:' + row['document_url_sha256']


def _themes(s: str) -> list[str]:
    return sorted(k for k, pattern in TOPICS.items() if re.search(pattern, s, re.IGNORECASE))


def _validate(ledger: dict) -> list[dict]:
    if not isinstance(ledger, dict) or ledger.get('version') != 'V8.51':
        raise ValueError('REQUIRED_V851_LEDGER')
    if (ledger.get('publication') != 'FORBIDDEN' or ledger.get('real_queue_writes') != 0 or
            ledger.get('claims_independently_verified') is not False or
            ledger.get('editorial_approved') is not False or
            ledger.get('narration_approved') is not False or
            ledger.get('media_rights_cleared') is not False or
            not isinstance(ledger.get('release_gate'), dict) or
            ledger['release_gate'].get('status') != 'HOLD'):
        raise ValueError('V851_EDITORIAL_GATE_INVALID')
    items = ledger.get('evidence_ledger')
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_EVIDENCE or type(ledger.get('evidence_count')) is not int or len(items) != ledger['evidence_count']:
        raise ValueError('V851_EVIDENCE_INCOMPLETE')
    seen = set()
    for e in items:
        if not isinstance(e, dict):
            raise ValueError('V851_EVIDENCE_ENTRY_INVALID')
        cid = e.get('citation_id')
        sha = e.get('document_url_sha256')
        pdf_sha = e.get('document_pdf_sha256')
        excerpt = e.get('text_excerpt_unverified')
        page = e.get('page_number')
        if (not isinstance(cid, str) or not re.fullmatch(r'EV-[0-9A-F]{18}', cid) or cid in seen or
                e.get('source_family') not in ('AGSA', 'SIU') or not isinstance(sha, str) or not HEX.fullmatch(sha) or
                (pdf_sha is not None and (not isinstance(pdf_sha, str) or not HEX.fullmatch(pdf_sha))) or
                type(page) is not int or not (1 <= page <= 200) or not isinstance(excerpt, str) or
                len(excerpt) < 10 or len(excerpt) > 320 or excerpt != _clean(excerpt) or
                e.get('excerpt_sha256') != _sha(excerpt) or
                e.get('claim_corroborated') is not False or
                e.get('rights_cleared') is not False or
                e.get('document_context_reviewed') is not False):
            raise ValueError('V851_EVIDENCE_PROVENANCE_INVALID')
        seen.add(cid)
    roots = {_root(e) for e in items}
    if (type(ledger.get('document_roots_observed_not_independence_verified')) is not int or
            ledger['document_roots_observed_not_independence_verified'] != len(roots)):
        raise ValueError('DOCUMENT_ROOT_COUNT_MISMATCH')
    return sorted(items, key=lambda e: (_root(e), e['page_number'], e['citation_id']))


def _full_sentence_candidates(excerpt: str) -> list[str]:
    """Return only literal, bounded declarative spans, never constructed claims."""
    result = []
    for m in SENTENCE.finditer(excerpt):
        s = _clean(m.group(1)).lstrip('-•*0123456789. ')
        if (not 35 <= len(s) <= 220 or not s.endswith('.') or
                len(_tokens(s)) < 4 or not re.search(r'\b(was|were|is|are|has|have|had|found|reported|recorded|noted|identified|showed|revealed|indicated|included|assessed|reviewed|improved|declined|increased|decreased|failed|achieved|received|paid|spent|issued|provided|met|did|does)\b', s, re.IGNORECASE)):
            continue
        # No punctuation or clauses are invented; candidate must occur verbatim.
        if s in excerpt:
            result.append(s)
    return result[:2]


def compile_packet(ledger: dict) -> dict:
    items = _validate(ledger)
    buckets: dict[str, list[dict]] = defaultdict(list)
    for row in items:
        buckets[_root(row)].append(row)
    # Every bounded excerpt receives one source-anchored *question* regardless
    # of whether text permits a conservative candidate sentence.
    review_questions = []
    for root, rows in sorted(buckets.items()):
        first = rows[0]
        tokens = Counter(w for row in rows for w in _tokens(row['text_excerpt_unverified']))
        terms = [x for x, _ in sorted(tokens.items(), key=lambda kv: (-kv[1], kv[0]))[:4]]
        topic = ', '.join(terms) if terms else 'this document'
        review_questions.append({
            'question_id': 'RQ-' + _sha(root)[:12].upper(),
            'source_family': first['source_family'],
            'document_fingerprint_sha256_or_url_only': root,
            'starting_citation_id': first['citation_id'],
            'question': f'What, if anything, does the full {first["source_family"]} document establish about {topic}?',
            'excerpt_pages_observed': sorted(set(r['page_number'] for r in rows)),
            'full_document_reviewed': False, 'requires_independent_corroboration': True,
            'investigative_status': 'OPEN_UNVERIFIED',
        })
    # Exact quotations may be useful for manual fact checking; do not combine
    # fragments or infer named actors, dates, amounts or responsibility.
    drafts = []
    seen_text = set()
    for row in items:
        for sentence in _full_sentence_candidates(row['text_excerpt_unverified']):
            key = (sentence.casefold(), _root(row))
            if key in seen_text:
                continue
            seen_text.add(key)
            if len(drafts) >= MAX_SUGGESTED:
                break
            drafts.append({
                'claim_id': 'C' + str(len(drafts) + 1).zfill(3),
                'text': sentence, 'review_status': 'DRAFT_UNVERIFIED',
                'generation': 'VERBATIM_EXCERPT_SENTENCE_ONLY_NOT_FACT_CHECKED',
                'starting_citation_id': row['citation_id'],
                'source_family': row['source_family'],
                'source_page_number': row['page_number'],
                'source_document_fingerprint_sha256_or_url_only': _root(row),
                'full_page_context_reviewed': False,
                'independently_corroborated': False,
                'narration_approved': False,
            })
        if len(drafts) >= MAX_SUGGESTED:
            break
    related = []
    for draft in drafts:
        related_raw = _match({'claim_id': draft['claim_id'], 'text': draft['text']}, items)
        # This is lexical similarity, not support. Explicitly distinguish
        # the originating document from possibly related *other* documents.
        linked = []
        for rel in related_raw['possible_related_passages']:
            ref = next(e for e in items if e['citation_id'] == rel['citation_id'])
            linked.append({'citation_id': rel['citation_id'], 'document_relation':
                           'SAME_DOCUMENT_NOT_INDEPENDENT' if _root(ref) == draft['source_document_fingerprint_sha256_or_url_only'] else
                           'OTHER_DOCUMENT_NOT_INDEPENDENCE_VERIFIED',
                           'triage': rel['triage'], 'page_number': rel['page_number'],
                           'claim_term_coverage': rel['claim_term_coverage']})
        related.append({'claim_id': draft['claim_id'], 'match_status': related_raw['match_status'],
                        'lexically_related_excerpts': linked,
                        'support_conclusion': 'NOT_DETERMINED',
                        'contradiction_conclusion': 'NOT_DETERMINED',
                        'independent_corroboration': False, 'approved_for_narration': False})
    # Never silently treat passage count as independent sources.
    family_summary = dict(sorted(Counter(r['source_family'] for r in items).items()))
    topic_counts = Counter(t for e in items for t in _themes(e['text_excerpt_unverified']))
    return {
        'version': VERSION, 'status': 'AUTO_RESEARCH_PACKET_UNAPPROVED_RELEASE_HOLD',
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'upstream_version': 'V8.51',
        'upstream_evidence_count': len(items),
        'document_fingerprints_observed_not_independence_verified': len(buckets),
        'source_family_document_counts': dict(sorted(Counter(rows[0]['source_family'] for rows in buckets.values()).items())),
        'source_family_excerpt_counts': family_summary,
        'topic_lexical_counts_not_factual_findings': dict(sorted(topic_counts.items())),
        'research_questions': review_questions,
        'verbatim_claim_suggestions_unverified': drafts,
        'lexical_triage_not_evidence_verdicts': related,
        'claim_suggestion_count': len(drafts),
        'claim_support_verified_count': 0, 'claim_contradiction_verified_count': 0,
        'source_documents_full_context_reviewed': 0,
        'claims_independently_verified': False, 'media_rights_cleared': False,
        'editorial_approved': False, 'narration_approved': False,
        'real_queue_writes': 0, 'publication': 'FORBIDDEN',
        'release_gate': {'status': 'HOLD', 'reason': 'FULL_DOCUMENT_CONTEXT_CLAIM_CORROBORATION_RIGHTS_REPLY_AND_EDITORIAL_REVIEW_REQUIRED'},
        'limitations': [
            'Verbatim sentence suggestions are excerpts, not statements confirmed in full-page context.',
            'An excerpt can truncate an argument, omit time periods or contain quoted third-party allegations.',
            'Lexical overlap does not prove support, contradiction or independent corroboration.',
            'No new facts, names, dates or figures are inferred or synthesized from partial text.',
            'No network, bot dispatch, queue promotion, scripting, rendering or publishing was performed.'
        ],
    }


def _read(path: Path) -> dict:
    if not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError('LEDGER_INPUT_MISSING_OR_TOO_LARGE')
    return json.loads(path.read_text(encoding='utf-8-sig'))


def _review_md(packet: dict) -> str:
    lines = [
        '# V8.52 — Automated research packet (NOT FOR PUBLICATION)', '',
        '**HOLD: No fact-check, narration, queue or publication approval.**', '',
        f"Excerpts: {packet['upstream_evidence_count']}; observed document fingerprints: {packet['document_fingerprints_observed_not_independence_verified']}; potential verbatim claim drafts: {packet['claim_suggestion_count']}.", '',
        '## Research questions for full-document review', ''
    ]
    for q in packet['research_questions']:
        lines.append(f"- **{q['question_id']}** ({q['source_family']}, {q['starting_citation_id']}): {q['question']}")
    lines.extend(['', '## Verbatim sentence suggestions (all unverified)', ''])
    for d in packet['verbatim_claim_suggestions_unverified']:
        safe = d['text'].replace('<', '‹').replace('>', '›').replace('`', "'")
        lines.append(f"- **{d['claim_id']}** ({d['starting_citation_id']}, p. {d['source_page_number']}): {safe}")
    if not packet['verbatim_claim_suggestions_unverified']:
        lines.append('No complete, high-confidence verbatim sentences were found in these bounded excerpts. Research questions remain available; no claims were manufactured.')
    lines.extend(['', '## Required editorial actions', '',
        'Review complete official report pages and publication dates, compare independent original sources, assess allegations and right of reply, clear all media rights, then separately authorize any production.',
        '', '**Automatic release: FORBIDDEN.**', ''])
    return '\n'.join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, required=True)
    p.add_argument('--ledger', type=Path, required=True)
    p.add_argument('--output-dir', type=Path, required=True)
    opts = p.parse_args(argv)
    root = opts.root.resolve()
    ledger_path = opts.ledger.resolve()
    out = opts.output_dir.resolve()
    if (not (root / 'bot.py').is_file() or not (root / 'sources' / 'claim_evidence_v851.py').is_file()):
        p.error('V851_ORIGINAL_DEV_REQUIRED')
    if (ledger_path == root or root in ledger_path.parents or out == root or root in out.parents or
            out == ledger_path or out in ledger_path.parents or ledger_path in out.parents):
        p.error('REPORTS_MUST_BE_OUTSIDE_DEV_AND_SEPARATE')
    packet = compile_packet(_read(ledger_path))
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        p.error('OUTPUT_DIRECTORY_MUST_BE_NEW_OR_EMPTY')
    out.mkdir(parents=True, exist_ok=True)
    (out / 'V852_RESEARCH_PACKET_UNAPPROVED.json').write_text(json.dumps(packet, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    claims_doc = {
        'version': 'V8.51-CLAIMS',
        'claims': [{'claim_id': d['claim_id'], 'text': d['text'], 'review_status': 'DRAFT_UNVERIFIED'}
                   for d in packet['verbatim_claim_suggestions_unverified']],
        'instructions': 'Unverified verbatim snippets only. Review complete report context and edit/remove unsuitable claims before any use. This file does not grant fact-check or editorial approval.'
    }
    (out / 'CLAIM_SUGGESTIONS_REVIEW_REQUIRED.json').write_text(json.dumps(claims_doc, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    (out / 'RESEARCH_PACKET_REVIEW_NOT_FOR_PUBLICATION.md').write_text(_review_md(packet), encoding='utf-8')
    print('V852_STATUS=' + packet['status'])
    print('EXCERPTS=' + str(packet['upstream_evidence_count']))
    print('DOCUMENT_FINGERPRINTS=' + str(packet['document_fingerprints_observed_not_independence_verified']))
    print('AUTO_CLAIM_SUGGESTIONS=' + str(packet['claim_suggestion_count']))
    print('RESEARCH_QUESTIONS=' + str(len(packet['research_questions'])))
    print('NETWORK=NO;QUEUES=0;CLAIMS_VERIFIED=NO;PUBLICATION=FORBIDDEN')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
