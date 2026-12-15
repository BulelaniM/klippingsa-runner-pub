"""V8.53: provenance-checked offline investigation worklist for the original DEV bot.

Consumes only the real V8.51 ledger and V8.52 research packet. It does not
infer facts, fetch external sources, approve claims or write to a queue.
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

from .claim_candidates_v852 import _validate, _root, compile_packet
from .claim_evidence_v851 import _tokens

VERSION = 'V8.53'
MAX_INPUT_BYTES = 3_000_000
MAX_CLAIMS = 40


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def _verified_input_pair(ledger: dict, packet: dict) -> list[dict]:
    items = _validate(ledger)
    if not isinstance(packet, dict) or packet.get('version') != 'V8.52':
        raise ValueError('V852_PACKET_REQUIRED')
    actual = compile_packet(ledger)
    # Reconstruct EVERY deterministic field: no tampered claims, changed
    # citations, source roots, lexical relationships, or loosened gates.
    def stable(value: dict) -> dict:
        return {k: v for k, v in value.items() if k != 'generated_utc'}
    if stable(packet) != stable(actual):
        raise ValueError('V852_PACKET_LEDGER_MISMATCH')
    if (packet['publication'] != 'FORBIDDEN' or packet['real_queue_writes'] != 0
            or packet['release_gate']['status'] != 'HOLD'
            or packet['claims_independently_verified'] is not False
            or packet['editorial_approved'] is not False
            or packet['narration_approved'] is not False
            or packet['media_rights_cleared'] is not False):
        raise ValueError('V852_EDITORIAL_GATE_INVALID')
    if len(packet['verbatim_claim_suggestions_unverified']) > MAX_CLAIMS:
        raise ValueError('CLAIM_BUDGET_EXCEEDED')
    return items


def _search_terms(sentence: str) -> list[str]:
    """Literal tokens only; not a generated allegation or a factual conclusion."""
    parts = re.findall(r"(?u)\b[^\W_]+\b", sentence)
    allowed = _tokens(sentence)
    terms = []
    for item in parts:
        low = item.lower()
        if low in allowed and low not in terms:
            terms.append(low)
    return terms[:9]


def _tasks_for_claim(claim: dict, origin: dict, same: list[dict], different: list[dict]) -> list[dict]:
    cid = claim['claim_id']
    terms = _search_terms(claim['text'])
    query = 'South Africa ' + (' '.join(terms) if terms else 'audit oversight official report')
    return [
        {'task_id': f'{cid}-01', 'category': 'FULL_SOURCE_CONTEXT', 'priority': 'P0',
         'source_family': origin['source_family'], 'document_ref_sha256': _root(origin),
         'citation_id': origin['citation_id'], 'page_number': origin['page_number'],
         'instruction': 'Read the original full page, document title, methodology, period, tables, limitations and adjoining pages.',
         'complete': False},
        {'task_id': f'{cid}-02', 'category': 'DATE_AND_ENTITY_DISAMBIGUATION', 'priority': 'P0',
         'instruction': 'Establish report publication date, audit period, jurisdiction and referenced institution; do not infer them from a snippet.',
         'complete': False},
        {'task_id': f'{cid}-03', 'category': 'INDEPENDENT_PRIMARY_SOURCE_SEARCH', 'priority': 'P0',
         'instruction': 'Seek a genuinely independent primary record. Different pages of the same report are not independent evidence.',
         'research_query_unexecuted': query[:180], 'complete': False},
        {'task_id': f'{cid}-04', 'category': 'CONTRADICTION_AND_RIGHT_OF_REPLY', 'priority': 'P1',
         'instruction': 'Check contradicting documents, reporting updates, denials and right of reply where applicable.',
         'complete': False},
        {'task_id': f'{cid}-05', 'category': 'RIGHTS_AND_EDITORIAL_RELEASE', 'priority': 'P1',
         'instruction': 'Separately clear media rights and editorial/narration gates before any rendering or publication.',
         'complete': False},
    ]


def compile_worklist(ledger: dict, packet: dict) -> dict:
    items = _verified_input_pair(ledger, packet)
    by_cite = {row['citation_id']: row for row in items}
    ids = set()
    claim_rows = []
    tasks = []
    for draft in packet['verbatim_claim_suggestions_unverified']:
        cid = draft['claim_id']
        if cid in ids or draft['starting_citation_id'] not in by_cite:
            raise ValueError('CLAIM_REFERENCE_INVALID')
        ids.add(cid)
        origin = by_cite[draft['starting_citation_id']]
        if draft['text'] not in origin['text_excerpt_unverified']:
            raise ValueError('CLAIM_NOT_VERBATIM')
        if (draft['source_document_fingerprint_sha256_or_url_only'] != _root(origin)
                or draft['source_page_number'] != origin['page_number']):
            raise ValueError('CLAIM_PROVENANCE_MISMATCH')
        triage = next(x for x in packet['lexical_triage_not_evidence_verdicts'] if x['claim_id'] == cid)
        same = []
        different = []
        for hit in triage['lexically_related_excerpts']:
            ev = by_cite[hit['citation_id']]
            row = {'citation_id': ev['citation_id'], 'page_number': ev['page_number'],
                   'source_family': ev['source_family'], 'document_fingerprint': _root(ev),
                   'lexical_coverage_not_support': hit['claim_term_coverage'],
                   'status': 'UNVERIFIED_CONTEXT_NOT_REVIEWED'}
            (same if _root(ev) == _root(origin) else different).append(row)
        claim_rows.append({
            'claim_id': cid, 'quoted_sentence_unverified': draft['text'],
            'origin_citation_id': origin['citation_id'],
            'origin_excerpt_sha256': origin['excerpt_sha256'],
            'origin_document_fingerprint': _root(origin),
            'origin_source_family': origin['source_family'],
            'origin_page_number': origin['page_number'],
            'same_document_lexical_matches': same,
            'other_document_lexical_matches_not_independence_verified': different,
            'same_document_counted_as_independent': False,
            'independent_confirmations_count': 0,
            'claims_of_support_or_contradiction': 'NOT_EVALUATED',
            'full_document_context_reviewed': False,
            'document_date_verified': False,
            'claim_independently_verified': False,
            'right_of_reply_reviewed': False,
            'narration_approved': False,
            'verification_status': 'OPEN_CLAIM_REVIEW',
            'required_review_task_ids': [f'{cid}-{n:02d}' for n in range(1, 6)],
        })
        tasks.extend(_tasks_for_claim(draft, origin, same, different))
    # Every source gets a complete-document review task even where the bounded
    # excerpts supplied no qualifying declarative sentence.
    source_tasks = []
    by_root: dict[str, list[dict]] = {}
    for row in items:
        by_root.setdefault(_root(row), []).append(row)
    for i, (root, rows) in enumerate(sorted(by_root.items()), start=1):
        source_tasks.append({
            'task_id': f'DOC-{i:03d}', 'document_fingerprint': root,
            'source_family': rows[0]['source_family'],
            'pages_with_excerpts': sorted({x['page_number'] for x in rows}),
            'citation_ids': sorted(x['citation_id'] for x in rows),
            'status': 'FULL_DOCUMENT_NOT_REVIEWED',
            'instructions': 'Verify original report title, date, complete pages and document integrity before any factual interpretation.'
        })
    return {
        'version': VERSION,
        'status': 'INVESTIGATION_WORKLIST_READY_RELEASE_HOLD',
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'upstream_versions': ['V8.51', 'V8.52'],
        'source_ledger_evidence_count': len(items),
        'source_document_fingerprints_not_independence_verified': len(by_root),
        'upstream_research_question_count': len(packet['research_questions']),
        'unverified_claim_candidate_count': len(claim_rows),
        'independent_corroboration_verified_count': 0,
        'narration_ready_claim_count': 0,
        'document_full_context_reviewed_count': 0,
        'claim_reviews': claim_rows,
        'claim_research_tasks_unexecuted': tasks,
        'document_context_tasks_unexecuted': source_tasks,
        'source_family_excerpts': dict(sorted(Counter(x['source_family'] for x in items).items())),
        'research_queries_executed': 0,
        'network': 'NO', 'real_queue_writes': 0,
        'editorial_approved': False, 'narration_approved': False,
        'claims_independently_verified': False, 'rights_cleared': False,
        'publication': 'FORBIDDEN', 'mp4': 'NOT_GENERATED',
        'release_gate': {'status': 'HOLD',
            'reason': 'COMPLETE_PRIMARY_REPORT_CONTEXT_INDEPENDENT_CORROBORATION_RIGHTS_AND_EDITORIAL_APPROVAL_REQUIRED'},
        'limitations': [
            'The worklist is generated from bounded excerpts; no passage is judged factually true.',
            'Matching a different document hash does not establish independent source origin.',
            'Generated search strings are suggestions, not executed research or verified evidence.',
            'No automatic story admission, video rendering or publication is allowed.'
        ],
    }


def _safe_md(value: Any) -> str:
    text = str(value)
    for a, b in (('&', '&amp;'), ('<', '&lt;'), ('>', '&gt;'), ('`', "'"), ('[', '\\['), (']', '\\]')):
        text = text.replace(a, b)
    return text.replace('\n', ' ')


def render_review(worklist: dict) -> str:
    lines = ['# V8.53 — Investigation review worklist', '',
        '**RELEASE HOLD: No claim verification, narration, media rights clearance, queue writes or publication.**', '',
        f"Evidence excerpts: {worklist['source_ledger_evidence_count']} | Document fingerprints: {worklist['source_document_fingerprints_not_independence_verified']} | Claim suggestions: {worklist['unverified_claim_candidate_count']}", '',
        '## Original document context checks', '']
    for task in worklist['document_context_tasks_unexecuted']:
        lines.append(f"- {task['task_id']} ({task['source_family']}): pages {', '.join(map(str, task['pages_with_excerpts']))}; full source not reviewed")
    lines.extend(['', '## Claim candidates — not factual findings', ''])
    if not worklist['claim_reviews']:
        lines.append('No claim candidate met the conservative verbatim-sentence gate. Investigative document-context review is still required.')
    for claim in worklist['claim_reviews']:
        lines.append(f"### {_safe_md(claim['claim_id'])}")
        lines.append(f"Source excerpt: {_safe_md(claim['quoted_sentence_unverified'])}")
        lines.append(f"Origin: {_safe_md(claim['origin_citation_id'])}, page {claim['origin_page_number']}, {_safe_md(claim['origin_source_family'])}")
        lines.append(f"Related passages: {len(claim['same_document_lexical_matches'])} same document; {len(claim['other_document_lexical_matches_not_independence_verified'])} other documents (independence unverified).")
        lines.append('Required: full context, dates, independent corroboration, contradiction review, right of reply where relevant, editorial and rights clearance.')
        lines.append('')
    lines.extend(['## Decision', '',
        'No candidate may be used as established fact in a script or video. No production admission has occurred.', ''])
    return '\n'.join(lines)


def _load(path: Path) -> dict:
    if not path.is_file() or path.stat().st_size > MAX_INPUT_BYTES:
        raise ValueError('INPUT_MISSING_OR_TOO_LARGE')
    raw = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(raw, dict):
        raise ValueError('INPUT_OBJECT_REQUIRED')
    return raw


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', required=True, type=Path)
    p.add_argument('--ledger', required=True, type=Path)
    p.add_argument('--packet', required=True, type=Path)
    p.add_argument('--output-dir', required=True, type=Path)
    opts = p.parse_args(argv)
    root, ledger, packet, out = [v.resolve() for v in (opts.root, opts.ledger, opts.packet, opts.output_dir)]
    if not (root / 'bot.py').is_file() or not (root / 'sources/claim_candidates_v852.py').is_file():
        p.error('ORIGINAL_V852_DEV_REQUIRED')
    if (any(a == root or root in a.parents for a in (ledger, packet, out)) or
        len({ledger, packet, out}) != 3 or
        out in ledger.parents or ledger in out.parents or
        out in packet.parents or packet in out.parents):
        p.error('INPUT_AND_OUTPUT_MUST_BE_OUTSIDE_DEV_AND_SEPARATE')
    worklist = compile_worklist(_load(ledger), _load(packet))
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        p.error('OUTPUT_MUST_BE_NEW_OR_EMPTY')
    out.mkdir(parents=True, exist_ok=True)
    (out / 'V853_INVESTIGATION_WORKLIST_UNAPPROVED.json').write_text(json.dumps(worklist, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    (out / 'V853_INVESTIGATION_REVIEW_NOT_FOR_PUBLICATION.md').write_text(render_review(worklist), encoding='utf-8')
    plan = {'version': VERSION, 'status': 'RESEARCH_QUERIES_UNEXECUTED',
            'unexecuted_queries': [
                {'claim_id': c['claim_id'], 'task_id': t['task_id'], 'query': t['research_query_unexecuted'],
                 'authorization': 'NOT_GRANTED', 'network_executed': False,
                 'independent_source_verified': False}
                for c in worklist['claim_reviews'] for t in worklist['claim_research_tasks_unexecuted']
                if t['task_id'].startswith(c['claim_id'] + '-') and 'research_query_unexecuted' in t],
            'real_queue_writes': 0, 'publication': 'FORBIDDEN'}
    (out / 'V853_ORIGINAL_ROUTER_QUERY_PLAN_NOT_EXECUTED.json').write_text(json.dumps(plan, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print('V853_STATUS=' + worklist['status'])
    print('CLAIM_CANDIDATES_UNVERIFIED=' + str(worklist['unverified_claim_candidate_count']))
    print('DOCUMENT_CONTEXT_TASKS=' + str(len(worklist['document_context_tasks_unexecuted'])))
    print('CLAIM_RESEARCH_TASKS=' + str(len(worklist['claim_research_tasks_unexecuted'])))
    print('NETWORK=NO;QUEUE_WRITES=0;PUBLICATION=FORBIDDEN')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
