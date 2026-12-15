"""Cross-Record Detective Deduction & Intelligence Graph Engine for The Paper Trail (DEV only).

Extracts evidence-anchored 'invisible links' across dates, entity paths, commission/record
contradictions, procurement threshold structuring, and cross-episode intelligence history.
Every deduction enforces explicit wording ceilings and states what evidence would disprove it.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

import networkx as nx

_PLACEHOLDER_ENTITY_RE = re.compile(
    r"^(?:public\s+entity\s+under\s+investigation|irregular\s+expenditure\s+ledger|"
    r"unknown|unnamed|none|n/a|state\s+entity|contracted\s+supplier|named\s+body)$",
    re.I,
)


def _is_valid_detective_entity(name: str) -> bool:
    clean = re.sub(r"\s+", " ", str(name or "").strip())
    return len(clean) >= 3 and not bool(_PLACEHOLDER_ENTITY_RE.match(clean))

try:
    from tools.paper_trail_research_db import DEV_ROOT, assert_not_prod_path, utc_now
except ImportError:
    from paper_trail_research_db import DEV_ROOT, assert_not_prod_path, utc_now  # type: ignore[no-redef]


_DATE_RE = re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b")


def resolve_intelligence_db_path(root: Path | str = DEV_ROOT) -> Path:
    base = Path(root).resolve()
    db_p = base / "work" / "paper_trail_case" / "intelligence.sqlite"
    assert_not_prod_path(db_p)
    db_p.parent.mkdir(parents=True, exist_ok=True)
    return db_p


def _ensure_intel_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS intel_episodes (
            episode_id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            topic TEXT,
            question TEXT,
            recorded_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS intel_entities (
            canonical_name TEXT NOT NULL,
            entity_type TEXT NOT NULL,
            episode_id TEXT NOT NULL,
            role TEXT,
            PRIMARY KEY (canonical_name, episode_id)
        );
        CREATE TABLE IF NOT EXISTS intel_edges (
            episode_id TEXT NOT NULL,
            src TEXT NOT NULL,
            dst TEXT NOT NULL,
            relation TEXT NOT NULL,
            amount_zar REAL DEFAULT 0.0,
            event_date TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS intel_deductions (
            deduction_id TEXT NOT NULL,
            episode_id TEXT NOT NULL,
            link_type TEXT NOT NULL,
            headline TEXT NOT NULL,
            invisible_link TEXT NOT NULL,
            confidence TEXT NOT NULL,
            wording_ceiling TEXT NOT NULL,
            caveat TEXT NOT NULL,
            evidence_refs_json TEXT NOT NULL,
            PRIMARY KEY (deduction_id, episode_id)
        );
        """
    )


def _parse_date(val: Any) -> dt.date | None:
    m = _DATE_RE.search(str(val or ""))
    if not m:
        return None
    try:
        return dt.date.fromisoformat(m.group(1))
    except ValueError:
        return None


def _snapshot_from_input(dossier: dict[str, Any] | None, db: Any = None) -> dict[str, Any]:
    if db is not None and hasattr(db, "export_snapshot"):
        snap = db.export_snapshot()
        return {
            "episode_id": str((dossier or {}).get("episode_id") or snap.get("episode_id") or "episode"),
            "title": str((dossier or {}).get("title") or "Investigation"),
            "topic": str((dossier or {}).get("topic") or (dossier or {}).get("core_topic") or ""),
            "question": str((dossier or {}).get("question") or ""),
            "entities": snap.get("entities") or [],
            "relationships": snap.get("relationships") or [],
            "events": snap.get("events") or [],
            "money_flows": snap.get("money_flows") or [],
            "contradictions": snap.get("contradictions") or [],
            "claims": snap.get("claims") or [],
            "documents": snap.get("documents") or [],
        }
    d = dossier or {}
    raw_events = d.get("timeline") or d.get("events") or []
    events_norm = [
        {
            "event_date": ev.get("event_date") or ev.get("at") or "",
            "description": ev.get("description") or ev.get("event") or "",
            "source_ref": ev.get("source_ref") or "Archived Dossier",
        }
        for ev in raw_events
        if isinstance(ev, dict)
    ]
    return {
        "episode_id": str(d.get("episode_id") or "episode"),
        "title": str(d.get("title") or "Investigation"),
        "topic": str(d.get("topic") or d.get("core_topic") or ""),
        "question": str(d.get("question") or ""),
        "entities": d.get("entities") or [],
        "relationships": d.get("relationships") or (d.get("investigative_metadata") or {}).get("entity_relationship_graph") or [],
        "events": events_norm,
        "money_flows": d.get("money_flows") or (d.get("investigative_metadata") or {}).get("financial_flows") or [],
        "contradictions": d.get("contradictions") or [],
        "claims": d.get("claims") or d.get("claims_table") or [],
        "documents": d.get("sources") or [],
    }


def _find_timeline_anomalies(snap: dict[str, Any]) -> list[dict[str, Any]]:
    dated: list[tuple[dt.date, str, str]] = []
    for ev in snap.get("events") or []:
        if not isinstance(ev, dict):
            continue
        parsed = _parse_date(ev.get("event_date") or ev.get("at"))
        desc = str(ev.get("description") or ev.get("event") or "").strip()
        if parsed and desc:
            dated.append((parsed, desc, str(ev.get("source_ref") or "Chronology Record")))
    dated.sort(key=lambda x: x[0])

    out: list[dict[str, Any]] = []
    if len(dated) >= 2:
        for i in range(len(dated) - 1):
            d0, txt0, src0 = dated[i]
            d1, txt1, src1 = dated[i + 1]
            gap_days = (d1 - d0).days
            if 0 <= gap_days <= 45 and txt0[:40].lower() != txt1[:40].lower():
                out.append({
                    "link_type": "LINK_TIMELINE_ANOMALY",
                    "headline": f"Tight {gap_days}-Day Sequence Between Official Actions",
                    "exhibit_a_label": f"RECORD A // {d0.isoformat()}",
                    "exhibit_a_text": txt0[:180],
                    "exhibit_a_source": src0[:60],
                    "exhibit_b_label": f"RECORD B // {d1.isoformat()}",
                    "exhibit_b_text": txt1[:180],
                    "exhibit_b_source": src1[:60],
                    "invisible_link": (
                        f"Only {gap_days} days separate {d0.isoformat()} and {d1.isoformat()} in the archived "
                        "chronology, showing how rapidly one formal action followed the other."
                    ),
                    "confidence": "medium",
                    "wording_ceiling": "documented chronology indicates a tight sequence requiring review",
                    "caveat": "Independent scheduling logs or cabinet/board minutes showing the two events were routine and unrelated.",
                    "evidence_refs": [d0.isoformat(), d1.isoformat()],
                })
                break

        first_d, first_txt, first_src = dated[0]
        last_d, last_txt, last_src = dated[-1]
        span_days = (last_d - first_d).days
        if span_days >= 365 and not out:
            out.append({
                "link_type": "LINK_TIMELINE_ANOMALY",
                "headline": f"{span_days}-Day Accountability Window Across Records",
                "exhibit_a_label": f"EARLIEST RECORD // {first_d.isoformat()}",
                "exhibit_a_text": first_txt[:180],
                "exhibit_a_source": first_src[:60],
                "exhibit_b_label": f"LATEST RECORD // {last_d.isoformat()}",
                "exhibit_b_text": last_txt[:180],
                "exhibit_b_source": last_src[:60],
                "invisible_link": (
                    f"Records span {span_days} days between initial documented activity ({first_d.isoformat()}) "
                    f"and formal oversight action ({last_d.isoformat()})."
                ),
                "confidence": "medium",
                "wording_ceiling": "archived records reflect a multi-year gap before formal action",
                "caveat": "Unreleased interim investigation dockets showing continuous sealed enforcement between those dates.",
                "evidence_refs": [first_d.isoformat(), last_d.isoformat()],
            })
    return out


def _find_hidden_bridges(snap: dict[str, Any]) -> list[dict[str, Any]]:
    g = nx.Graph()
    ent_names: dict[str, str] = {}
    for ent in snap.get("entities") or []:
        if not isinstance(ent, dict):
            continue
        eid = str(ent.get("id") or ent.get("canonical_name") or "").strip()
        cname = str(ent.get("canonical_name") or ent.get("name") or eid).strip()
        if eid and _is_valid_detective_entity(cname):
            ent_names[eid] = cname
            g.add_node(cname, role=str(ent.get("role") or ""))

    for rel in snap.get("relationships") or []:
        if not isinstance(rel, dict):
            continue
        s_raw = str(rel.get("from_entity_id") or rel.get("from") or rel.get("src") or "").strip()
        d_raw = str(rel.get("to_entity_id") or rel.get("to") or rel.get("dst") or "").strip()
        s_name = ent_names.get(s_raw, s_raw)
        d_name = ent_names.get(d_raw, d_raw)
        if _is_valid_detective_entity(s_name) and _is_valid_detective_entity(d_name) and s_name != d_name:
            g.add_edge(s_name, d_name, relation=str(rel.get("relation_type") or rel.get("relation") or "linked_to"))

    for mf in snap.get("money_flows") or []:
        if not isinstance(mf, dict):
            continue
        payer = str(mf.get("payer_name") or "").strip()
        payee = str(mf.get("payee_name") or "").strip()
        if _is_valid_detective_entity(payer) and _is_valid_detective_entity(payee) and payer != payee:
            g.add_edge(payer, payee, relation="paid")

    if g.number_of_nodes() < 3 or g.number_of_edges() < 2:
        return []

    nodes = sorted(g.nodes(), key=lambda n: g.degree(n), reverse=True)
    for i in range(min(6, len(nodes))):
        for j in range(i + 1, min(8, len(nodes))):
            u, v = nodes[i], nodes[j]
            if g.has_edge(u, v):
                continue
            try:
                path = nx.shortest_path(g, u, v)
            except nx.NetworkXNoPath:
                continue
            if 3 <= len(path) <= 4:
                bridge = path[1]
                rel_a = g[path[0]][path[1]].get("relation", "connected to")
                rel_b = g[path[1]][path[2]].get("relation", "connected to")
                return [{
                    "link_type": "LINK_HIDDEN_BRIDGE",
                    "headline": f"Bridge Node Linking {u[:28]} & {path[-1][:28]}",
                    "exhibit_a_label": "LINK STEP 1",
                    "exhibit_a_text": f"{path[0]} —[{rel_a}]-> {bridge}",
                    "exhibit_a_source": "Entity Relationship Graph",
                    "exhibit_b_label": "LINK STEP 2",
                    "exhibit_b_text": f"{bridge} —[{rel_b}]-> {path[-1]}",
                    "exhibit_b_source": "Entity Relationship Graph",
                    "invisible_link": (
                        f"{bridge} sits as a documented bridge connecting {path[0]} to {path[-1]} "
                        "across separate sections of the evidence record."
                    ),
                    "confidence": "medium",
                    "wording_ceiling": "archived entity filings connect these parties through an intermediary",
                    "caveat": f"Corporate or statutory records proving {bridge} acted solely as an arm's-length conduit with zero overlapping control.",
                    "evidence_refs": list(path),
                }]
    return []


def _find_testimony_vs_record(snap: dict[str, Any]) -> list[dict[str, Any]]:
    ctrs = [c for c in (snap.get("contradictions") or []) if isinstance(c, dict)]
    if not ctrs:
        return []
    ctr = ctrs[0]
    a_txt = str(ctr.get("claim_a_source") or ctr.get("claim_a") or "").strip()
    b_txt = str(ctr.get("claim_b_source") or ctr.get("claim_b") or "").strip()
    reason = str(ctr.get("conflict_reason") or "Disputed figure or chronology across records").strip()
    if not (a_txt and b_txt):
        return []
    return [{
        "link_type": "LINK_TESTIMONY_VS_RECORD",
        "headline": "Public Narrative vs. Primary Filing Friction",
        "exhibit_a_label": "RECORD OR CLAIM A",
        "exhibit_a_text": a_txt[:185],
        "exhibit_a_source": "Primary Record / Commission Record",
        "exhibit_b_label": "RECORD OR CLAIM B",
        "exhibit_b_text": b_txt[:185],
        "exhibit_b_source": "Secondary / Contradicting Account",
        "invisible_link": f"Side-by-side comparison flags a documented discrepancy: {reason}.",
        "confidence": "high",
        "wording_ceiling": "archived statements conflict on key figures or timing and remain contested",
        "caveat": "Primary tender schedules, bank clearing receipts, or signed tribunal orders reconciling the two figures.",
        "evidence_refs": [str(ctr.get("id") or "CTR-01")],
    }]


def _find_threshold_structuring(snap: dict[str, Any]) -> list[dict[str, Any]]:
    flows = [mf for mf in (snap.get("money_flows") or []) if isinstance(mf, dict)]
    if not flows:
        return []
    sub_threshold = [
        mf for mf in flows
        if 450_000.0 <= float(mf.get("amount_zar") or 0.0) <= 1_000_000.0
        or "threshold" in str(mf.get("category") or "").lower()
        or "split" in str(mf.get("purpose_or_contract") or "").lower()
    ]
    unit_prices = [mf for mf in flows if str(mf.get("category") or "").lower() == "unit_price"]
    if unit_prices and len(unit_prices) >= 2:
        vals = sorted(float(m.get("amount_zar") or 0.0) for m in unit_prices if float(m.get("amount_zar") or 0.0) > 0)
        if vals and vals[-1] >= vals[0] * 10.0:
            ratio = round(vals[-1] / vals[0], 1)
            return [{
                "link_type": "LINK_THRESHOLD_STRUCTURING",
                "headline": f"Extreme Unit-Price Divergence ({ratio:g}x Market Benchmark)",
                "exhibit_a_label": "BENCHMARK COST",
                "exhibit_a_text": f"Market baseline documented at R{vals[0]:,.2f} per unit.",
                "exhibit_a_source": "Dossier Flow Benchmark",
                "exhibit_b_label": "BILLED CONTRACT RATE",
                "exhibit_b_text": f"Billed unit rate documented at R{vals[-1]:,.2f} alongside informal threshold rules.",
                "exhibit_b_source": "Dossier Procurement Ledger",
                "invisible_link": (
                    f"Documents show billed pricing reached {ratio:g}x the low market baseline while avoiding open competitive thresholds."
                ),
                "confidence": "high",
                "wording_ceiling": "archived procurement records reflect alleged pricing anomalies above market rates",
                "caveat": "Certified OEM specification sheets proving the higher-priced item was a distinct industrial assembly.",
                "evidence_refs": [str(m.get("id") or "MF") for m in unit_prices[:3]],
            }]
    if sub_threshold:
        mf0 = sub_threshold[0]
        return [{
            "link_type": "LINK_THRESHOLD_STRUCTURING",
            "headline": "Orders Clustered Near Formal Tender Threshold",
            "exhibit_a_label": "THRESHOLD RULE",
            "exhibit_a_text": f"Formal threshold benchmark: R{float(mf0.get('amount_zar') or 1_000_000):,.2f}",
            "exhibit_a_source": "Public Procurement Rule",
            "exhibit_b_label": "PATTERN FLAGGED",
            "exhibit_b_text": str(mf0.get("purpose_or_contract") or "Orders kept below formal tender ceiling")[:180],
            "exhibit_b_source": "Money Flow Ledger",
            "invisible_link": "Keeping separate orders just below formal sign-off thresholds shifts oversight into informal quotations.",
            "confidence": "medium",
            "wording_ceiling": "investigators allege orders were structured below formal procurement thresholds",
            "caveat": "Signed accounting-officer deviation memos and urgent operational need certificates for each split batch.",
            "evidence_refs": [str(mf0.get("id") or "MF-THRESH")],
        }]
    return []


def _record_and_check_cross_episode(
    snap: dict[str, Any],
    deductions: list[dict[str, Any]],
    cross_db_path: Path,
) -> list[dict[str, Any]]:
    ep_id = snap["episode_id"]
    entity_names = [
        str(e.get("canonical_name") or e.get("name") or "").strip()
        for e in (snap.get("entities") or [])
        if isinstance(e, dict) and str(e.get("canonical_name") or e.get("name") or "").strip()
    ]
    ignore_generic = {"south africa", "government", "national treasury", "department"}
    prior_hits: list[dict[str, Any]] = []

    with sqlite3.connect(str(cross_db_path)) as conn:
        _ensure_intel_schema(conn)
        for cname in entity_names:
            if cname.lower() in ignore_generic:
                continue
            rows = conn.execute(
                "SELECT e.episode_id, ep.title FROM intel_entities e "
                "LEFT JOIN intel_episodes ep ON e.episode_id = ep.episode_id "
                "WHERE lower(e.canonical_name) = lower(?) AND e.episode_id != ?",
                (cname, ep_id),
            ).fetchall()
            for prior_ep, prior_title in rows:
                prior_hits.append({
                    "entity": cname,
                    "prior_episode_id": prior_ep,
                    "prior_title": prior_title or prior_ep,
                })

        conn.execute(
            "INSERT OR REPLACE INTO intel_episodes(episode_id, title, topic, question, recorded_at) VALUES (?, ?, ?, ?, ?)",
            (ep_id, snap.get("title", ""), snap.get("topic", ""), snap.get("question", ""), utc_now()),
        )
        for ent in snap.get("entities") or []:
            if not isinstance(ent, dict):
                continue
            cname = str(ent.get("canonical_name") or ent.get("name") or "").strip()
            if not cname:
                continue
            conn.execute(
                "INSERT OR REPLACE INTO intel_entities(canonical_name, entity_type, episode_id, role) VALUES (?, ?, ?, ?)",
                (cname, str(ent.get("entity_type") or "institution"), ep_id, str(ent.get("role") or "")),
            )
        conn.execute("DELETE FROM intel_edges WHERE episode_id = ?", (ep_id,))
        for mf in snap.get("money_flows") or []:
            if not isinstance(mf, dict):
                continue
            conn.execute(
                "INSERT INTO intel_edges(episode_id, src, dst, relation, amount_zar, event_date) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    ep_id,
                    str(mf.get("payer_name") or ""),
                    str(mf.get("payee_name") or ""),
                    str(mf.get("category") or "payment"),
                    float(mf.get("amount_zar") or 0.0),
                    str(mf.get("flow_date") or ""),
                ),
            )
        conn.execute("DELETE FROM intel_deductions WHERE episode_id = ?", (ep_id,))
        for idx, ded in enumerate(deductions, 1):
            conn.execute(
                "INSERT OR REPLACE INTO intel_deductions("
                "deduction_id, episode_id, link_type, headline, invisible_link, confidence, wording_ceiling, caveat, evidence_refs_json"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    f"DED-{idx:02d}",
                    ep_id,
                    ded["link_type"],
                    ded["headline"],
                    ded["invisible_link"],
                    ded["confidence"],
                    ded["wording_ceiling"],
                    ded["caveat"],
                    json.dumps(ded.get("evidence_refs") or [], ensure_ascii=False),
                ),
            )
        conn.commit()
    return prior_hits


def _run_llm_detective_reasoning(snap: dict[str, Any], story_text: str = "") -> dict[str, Any]:
    """Use an LLM over verified facts/claims to connect clues, weigh theories, and state citizen stakes."""
    if (
        os.environ.get("V2_OFFLINE_FIXTURES") == "1"
        or "pytest" in sys.modules
        or os.environ.get("PYTEST_CURRENT_TEST")
    ):
        return {}

    entities_clean = [
        str(e.get("canonical_name") or e.get("name") or "").strip()
        for e in (snap.get("entities") or [])
        if isinstance(e, dict) and _is_valid_detective_entity(str(e.get("canonical_name") or e.get("name") or ""))
    ][:20]
    claims_clean = [
        str(c.get("plain_statement") or c.get("statement") or c.get("text") or "").strip()
        for c in (snap.get("claims") or [])
        if isinstance(c, dict) and str(c.get("plain_statement") or c.get("statement") or c.get("text") or "").strip()
    ][:25]
    flows_clean = [
        {
            "from": mf.get("payer_name"),
            "to": mf.get("payee_name"),
            "amount_zar": mf.get("amount_zar"),
            "date": mf.get("flow_date"),
            "purpose": mf.get("purpose_or_contract"),
        }
        for mf in (snap.get("money_flows") or [])[:12]
        if isinstance(mf, dict)
    ]
    if not (entities_clean or claims_clean or story_text.strip()):
        return {}

    prompt = (
        "You are an investigative detective-journalist preparing a case synthesis for an ordinary South African viewer.\n"
        "ZERO FABRICATION: use ONLY people, entities, dates, Rand amounts, and records supplied below. Preserve Constitutional Section 35 presumption of innocence (theories are analytical working models, NEVER criminal verdicts).\n"
        "Return strictly valid JSON with keys:\n"
        "- \"citizen_connection\": 2 crisp plain-English sentences showing why this case hits ordinary citizens.\n"
        "- \"clue_chain\": 3-5 objects [{\"step\": 1, \"exhibit\": \"...\", \"finding\": \"...\", \"connects_to\": \"...\"}] showing how clues link logically into one connected story.\n"
        "- \"theories\": 2-3 competing analytical theories [{\"name\": \"...\", \"hypothesis\": \"...\", \"supporting_clues\": [\"...\"], \"counter_evidence\": [\"...\"], \"disprove_test\": \"exact record that would disprove this theory\"}].\n"
        "- \"detective_conclusion\": 2-3 sentences stating which working theory best fits the weight of the public record right now (explicitly labelled as a working investigative theory, not a verdict) and what open record or court filing resolves it.\n\n"
        f"TITLE: {snap.get('title', '')}\n"
        f"QUESTION: {snap.get('question', '')}\n"
        f"ENTITIES: {json.dumps(entities_clean, ensure_ascii=False)}\n"
        f"MONEY_FLOWS: {json.dumps(flows_clean, ensure_ascii=False)}\n"
        f"CLAIMS: {json.dumps(claims_clean, ensure_ascii=False)[:4200]}\n"
        f"DOSSIER_EXCERPT: {str(story_text or '')[:3000]}\n"
    )
    try:
        from v2_bravos_engine import adapters
        res = adapters.llm_json(prompt)
        return res if isinstance(res, dict) else {}
    except Exception:
        return {}


def run_detective_deductions(
    dossier: dict[str, Any] | None,
    *,
    db: Any = None,
    root: Path | str = DEV_ROOT,
    cross_db_path: Path | str | None = None,
    story_text: str = "",
) -> dict[str, Any]:
    """Run all evidence-anchored detective analyzers, LLM synthesis, and cross-episode intelligence."""
    snap = _snapshot_from_input(dossier, db=db)
    deductions: list[dict[str, Any]] = []
    deductions.extend(_find_hidden_bridges(snap))
    deductions.extend(_find_threshold_structuring(snap))
    deductions.extend(_find_testimony_vs_record(snap))
    deductions.extend(_find_timeline_anomalies(snap))

    reasoning = _run_llm_detective_reasoning(snap, story_text=story_text)
    clue_chain = reasoning.get("clue_chain") if isinstance(reasoning.get("clue_chain"), list) else []
    theories = reasoning.get("theories") if isinstance(reasoning.get("theories"), list) else []
    citizen_conn = str(reasoning.get("citizen_connection") or "").strip()
    det_conclusion = str(reasoning.get("detective_conclusion") or "").strip()

    if len(theories) >= 2 and isinstance(theories[0], dict) and isinstance(theories[1], dict):
        t1, t2 = theories[0], theories[1]
        deductions.append({
            "link_type": "LINK_COMPETING_THEORIES",
            "headline": f"Working Theories Tested: {str(t1.get('name') or 'Theory A')[:34]} vs {str(t2.get('name') or 'Theory B')[:34]}",
            "exhibit_a_label": f"THEORY 1 // {str(t1.get('name') or 'Primary Theory')[:40]}",
            "exhibit_a_text": str(t1.get("hypothesis") or "")[:190],
            "exhibit_a_source": "Analytical Case Synthesis (Working Theory)",
            "exhibit_b_label": f"THEORY 2 // {str(t2.get('name') or 'Alternative Theory')[:40]}",
            "exhibit_b_text": str(t2.get("hypothesis") or "")[:190],
            "exhibit_b_source": "Counter-Explanation & Timeline Check",
            "invisible_link": det_conclusion or "Weighing competing explanations strictly against archived clues and defense caveats.",
            "confidence": "medium",
            "wording_ceiling": "analytical working theories weighed against archived public records (not a court verdict)",
            "caveat": str(t1.get("disprove_test") or "Full tribunal pleadings, bank tracing schedules, and OEM audit records."),
            "evidence_refs": [str(x)[:80] for x in (t1.get("supporting_clues") or [])[:3]],
        })

    if clue_chain and isinstance(clue_chain[0], dict) and isinstance(clue_chain[-1], dict):
        c0, c_last = clue_chain[0], clue_chain[-1]
        deductions.append({
            "link_type": "LINK_CLUE_CHAIN",
            "headline": "How the Clues Connect End-to-End",
            "exhibit_a_label": f"CLUE 1 // {str(c0.get('exhibit') or 'Opening Record')[:36]}",
            "exhibit_a_text": str(c0.get("finding") or "")[:185],
            "exhibit_a_source": "Dossier Chronology",
            "exhibit_b_label": f"CLUE {len(clue_chain)} // {str(c_last.get('exhibit') or 'Current Filing')[:36]}",
            "exhibit_b_text": str(c_last.get("finding") or "")[:185],
            "exhibit_b_source": "Dossier Case Outcome",
            "invisible_link": citizen_conn or str(c_last.get("connects_to") or "Shows how early record anomalies link to public consequences."),
            "confidence": "medium",
            "wording_ceiling": "documented record chain traces how each stage connects",
            "caveat": "Primary contract execution files showing each step was independently authorized and delivered.",
            "evidence_refs": [str(c.get("exhibit") or "")[:60] for c in clue_chain[:4] if isinstance(c, dict)],
        })

    target_db = Path(cross_db_path) if cross_db_path is not None else resolve_intelligence_db_path(root)
    target_db.parent.mkdir(parents=True, exist_ok=True)
    cross_hits = _record_and_check_cross_episode(snap, deductions, target_db)
    if cross_hits:
        h0 = cross_hits[0]
        deductions.append({
            "link_type": "LINK_CROSS_EPISODE_PATTERN",
            "headline": f"Repeat Actor Across Paper Trail Dossiers: {h0['entity']}",
            "exhibit_a_label": "PRIOR INVESTIGATION",
            "exhibit_a_text": f"{h0['entity']} appears in archived episode {h0['prior_episode_id']} ({h0['prior_title']}).",
            "exhibit_a_source": "Paper Trail Cross-Episode Intelligence DB",
            "exhibit_b_label": "CURRENT INVESTIGATION",
            "exhibit_b_text": f"Re-emerges in {snap['episode_id']} ({snap.get('title', '')}).",
            "exhibit_b_source": "Active Episode Dossier",
            "invisible_link": (
                f"Across separate Paper Trail investigations, {h0['entity']} recurs across institutional boundaries rather than appearing in an isolated case."
            ),
            "confidence": "high",
            "wording_ceiling": "prior archived dossiers document recurring involvement by the same institution or actor",
            "caveat": "Jurisdictional mandate alone explains legitimate statutory oversight across multiple unrelated cases.",
            "evidence_refs": [h0["prior_episode_id"], snap["episode_id"]],
        })

    for idx, d in enumerate(deductions, 1):
        d["deduction_id"] = f"DED-{idx:02d}"

    summary_lines = []
    if citizen_conn:
        summary_lines.append(f"Why this matters to ordinary citizens: {citizen_conn}")
    for c_item in clue_chain[:5]:
        if isinstance(c_item, dict):
            step_n = c_item.get("step", "?")
            ex_nm = str(c_item.get("exhibit") or "").strip()
            find_s = str(c_item.get("finding") or "").strip().rstrip(".")
            conn_s = str(c_item.get("connects_to") or "").strip().rstrip(".")
            ex_pref = f"Based on {ex_nm}, " if ex_nm else ""
            if find_s and conn_s:
                summary_lines.append(f"Step {step_n}: {ex_pref}{find_s}. That finding connects directly to {conn_s}.")
            elif find_s:
                summary_lines.append(f"Step {step_n}: {ex_pref}{find_s}.")
    for t_item in theories[:3]:
        if isinstance(t_item, dict):
            t_name = re.sub(r"^\s*(?:H\d+|Theory\s*\d+)\s*[:\-–]\s*", "", str(t_item.get("name") or "Working Theory"), flags=re.I).strip()
            t_hyp = str(t_item.get("hypothesis") or "").strip().rstrip(".")
            t_cnt = "; ".join(str(x).strip().rstrip(".") for x in (t_item.get("counter_evidence") or [])[:2] if str(x).strip())
            t_dis = str(t_item.get("disprove_test") or "").strip().rstrip(".")
            line_t = f"Working Theory ({t_name}): {t_hyp}."
            if t_cnt:
                line_t += f" Defense or counter-evidence to weigh: {t_cnt}."
            if t_dis:
                line_t += f" This working theory would be disproved only if verified records showed: {t_dis}."
            summary_lines.append(line_t)
    if det_conclusion:
        summary_lines.append(f"Working Detective Conclusion (analytical theory, not a court verdict): {det_conclusion}")
    for d in deductions:
        summary_lines.append(
            f"- {d['headline']}: {d['invisible_link']} (Wording ceiling: {d['wording_ceiling']}; "
            f"Would be disproved only if archived records showed: {d['caveat']})"
        )

    return {
        "episode_id": snap["episode_id"],
        "intelligence_db_path": str(target_db),
        "deductions": deductions,
        "reasoning": reasoning,
        "cross_episode_hits": cross_hits,
        "summary_for_script": "\n".join(summary_lines),
    }
