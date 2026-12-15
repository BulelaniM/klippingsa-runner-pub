"""Autonomous Dual-Track Abductive Graph-Discovery Loop (LEMMiNO x Coffeezilla Engine).

Orchestrates Phases 1-4 across Track A (SearXNG, Crawl4AI, Waybackpack, Docling/pdfplumber,
Vulekamali, OpenSanctions) and Track B (Maigret/Holehe, Twifork, Instaloader, yt-dlp,
Bellingcat Auto-Archiver, PySceneDetect), writing everything to PaperTrailCaseDB,
running Splink+DuckDB entity resolution, and emitting evidence_dossier.json.
"""
from __future__ import annotations

import json
import re
import time
from collections import deque
from pathlib import Path
from typing import Any

from sources.paper_trail_abductive_engine import run_abductive_synthesis
from sources.paper_trail_case_db import (
    PaperTrailCaseDB,
    query_opensanctions_pep,
    query_vulekamali_procurements,
    sha256_text,
)
from sources.paper_trail_osint_track_a import (
    build_osint_dork_queries,
    check_wayback_deletion,
    extract_pdf_forensics,
    scrape_page_markdown,
    search_searxng,
)
from sources.paper_trail_osint_track_b import (
    harvest_citizen_footage_ytdlp,
    harvest_instagram_instaloader,
    harvest_x_twifork,
    pivot_identity_handles,
)


def _extract_case_leads_from_text(text: str) -> dict[str, list[str]]:
    """Extract candidate person/company names, emails, handles, and tender refs from text."""
    emails = sorted(set(re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text or "")))
    handles = sorted(set(re.findall(r"@[A-Za-z0-9_.]{3,28}", text or "")))
    companies = sorted(
        set(
            re.findall(
                r"\b[A-Z][A-Za-z0-9&\s]{2,40}\s(?:Pty|Ltd|Holdings|Logistics|Civils|Projects|Trading|Construction)\b",
                text or "",
            )
        )
    )
    tenders = sorted(set(re.findall(r"\b(?:RFP|RFQ|NWTR|HO|SCM|SIU)[-/]?\d{2,6}(?:[-/]\d{2,6})?\b", text or "")))
    return {"emails": emails, "handles": handles, "companies": companies, "tenders": tenders}


class DualTrackResearchEngine:
    """Runs configurable 30-180 min (or bounded test) recursive Track A x Track B OSINT investigations."""

    def __init__(
        self,
        workspace_dir: Path | str,
        *,
        max_hops: int = 4,
        max_runtime_minutes: float = 120.0,
        raw_docs_dir: Path | str | None = None,
        evidence_dir: Path | str | None = None,
        search_fn: Any = search_searxng,
        scrape_fn: Any = scrape_page_markdown,
        wayback_fn: Any = check_wayback_deletion,
        pdf_fn: Any = extract_pdf_forensics,
        vulekamali_fn: Any = query_vulekamali_procurements,
        opensanctions_fn: Any = query_opensanctions_pep,
        pivot_fn: Any = pivot_identity_handles,
        twifork_fn: Any = harvest_x_twifork,
        instaloader_fn: Any = harvest_instagram_instaloader,
        citizen_yt_fn: Any = harvest_citizen_footage_ytdlp,
    ) -> None:
        self.workspace_dir = Path(workspace_dir)
        self.raw_docs_dir = Path(raw_docs_dir) if raw_docs_dir is not None else (self.workspace_dir / "raw_docs")
        self.evidence_dir = Path(evidence_dir) if evidence_dir is not None else (self.workspace_dir / "social_evidence")
        self.raw_docs_dir.mkdir(parents=True, exist_ok=True)
        self.evidence_dir.mkdir(parents=True, exist_ok=True)
        self.db = PaperTrailCaseDB(self.workspace_dir / "paper_trail_case.db")
        self.max_hops = max(1, min(4, int(max_hops)))
        self.max_runtime_seconds = max(1.0, float(max_runtime_minutes) * 60.0)

        self.search_fn = search_fn
        self.scrape_fn = scrape_fn
        self.wayback_fn = wayback_fn
        self.pdf_fn = pdf_fn
        self.vulekamali_fn = vulekamali_fn
        self.opensanctions_fn = opensanctions_fn
        self.pivot_fn = pivot_fn
        self.twifork_fn = twifork_fn
        self.instaloader_fn = instaloader_fn
        self.citizen_yt_fn = citizen_yt_fn

    def run_investigation(
        self,
        seed_topic: str,
        *,
        seed_urls: list[str] | None = None,
        seed_pdfs: list[Path | str] | None = None,
        seed_entities: list[dict[str, Any]] | None = None,
        town_name: str = "",
        out_dossier_path: Path | str | None = None,
    ) -> dict[str, Any]:
        """Execute Phases 1-4 and emit evidence_dossier.json backed by paper_trail_case.db."""
        deadline = time.monotonic() + self.max_runtime_seconds
        seen_urls: set[str] = set()
        seen_pivots: set[str] = set()
        pivot_queue: deque[tuple[int, dict[str, Any]]] = deque()

        # Phase 1: Seed & Archive Harvesting
        dork_queries = build_osint_dork_queries(seed_topic)
        candidate_urls: list[str] = list(seed_urls or [])
        track_audit: dict[str, Any] = {
            "searxng_or_bing_hits": 0,
            "wayback_checked": 0,
            "wayback_deleted_count": 0,
            "pages_scraped": 0,
            "pdfs_parsed": 0,
            "vulekamali_queries": 0,
            "vulekamali_hits": 0,
            "opensanctions_queries": 0,
            "opensanctions_hits": 0,
            "citizen_yt_videos": 0,
            "twifork_posts": 0,
            "instaloader_posts": 0,
        }
        for dq in dork_queries:
            if time.monotonic() >= deadline:
                break
            try:
                hits = self.search_fn(dq, max_results=6) or []
                track_audit["searxng_or_bing_hits"] += len(hits)
                for hit in hits:
                    u = str(hit.get("url") or "").strip()
                    if u and u not in candidate_urls:
                        candidate_urls.append(u)
            except Exception:
                pass

        for url in candidate_urls[:12]:
            if time.monotonic() >= deadline or url in seen_urls:
                break
            seen_urls.add(url)
            wb = {}
            try:
                track_audit["wayback_checked"] += 1
                wb = self.wayback_fn(url, output_dir=self.raw_docs_dir)
                if wb.get("was_deleted_from_live_web"):
                    track_audit["wayback_deleted_count"] += 1
            except Exception:
                wb = {}
            md_text = ""
            pdf_links: list[str] = []
            try:
                scraped = self.scrape_fn(url)
                md_text = str(scraped.get("markdown") or "")
                pdf_links = [str(p) for p in (scraped.get("pdf_links") or []) if str(p).startswith("https://")]
                if md_text:
                    track_audit["pages_scraped"] += 1
            except Exception:
                pass
            doc_file = self.raw_docs_dir / f"web_{sha256_text(url)[:12]}.md"
            doc_file.write_text(md_text or f"# Lead: {url}\n", encoding="utf-8")
            doc_id = f"web_{sha256_text(url)[:24]}"
            self.db.upsert_document(
                doc_id=doc_id,
                title=seed_topic,
                file_path=doc_file,
                source_url=url,
                wayback_url=wb.get("wayback_url"),
                was_deleted_from_live_web=int(wb.get("was_deleted_from_live_web") or 0),
                doc_type="WEB_PAGE",
            )
            extracted = _extract_case_leads_from_text(md_text)
            for co in extracted["companies"][:5]:
                pivot_queue.append((1, {"ftm_schema": "Company", "name": co}))
            for em in extracted["emails"][:5]:
                pivot_queue.append((1, {"ftm_schema": "Person", "name": em.split("@")[0], "email": em}))
            for hd in extracted["handles"][:5]:
                pivot_queue.append((1, {"ftm_schema": "Person", "name": hd.lstrip("@"), "handle": hd}))
            for pl in pdf_links[:2]:
                if pl not in seen_urls and time.monotonic() < deadline:
                    seen_urls.add(pl)
                    try:
                        import urllib.request as _ur

                        pdf_dst = self.raw_docs_dir / f"doc_{sha256_text(pl)[:12]}.pdf"
                        if not pdf_dst.is_file():
                            with _ur.urlopen(_ur.Request(pl, headers={"User-Agent": "PaperTrailPDF/1.0"}), timeout=10) as pr:
                                pdf_dst.write_bytes(pr.read(3_000_000))
                        if pdf_dst.is_file() and pdf_dst.stat().st_size > 200:
                            res_p = self.pdf_fn(pdf_dst, self.db, source_url=pl, crop_dir=self.raw_docs_dir / "crops")
                            track_audit["pdfs_parsed"] += 1
                            ex_p = _extract_case_leads_from_text(res_p.get("markdown", ""))
                            for co in ex_p["companies"][:4]:
                                pivot_queue.append((1, {"ftm_schema": "Company", "name": co}))
                    except Exception:
                        pass

        # Phase 2: Forensic PDF Parsing & Exact Coordinate Extraction
        for pdf_item in seed_pdfs or []:
            if time.monotonic() >= deadline:
                break
            pdf_p = Path(pdf_item)
            if not pdf_p.is_file():
                continue
            try:
                res = self.pdf_fn(pdf_p, self.db, crop_dir=self.raw_docs_dir / "crops")
                extracted = _extract_case_leads_from_text(res.get("markdown", ""))
                for co in extracted["companies"][:5]:
                    pivot_queue.append((1, {"ftm_schema": "Company", "name": co}))
                for em in extracted["emails"][:5]:
                    pivot_queue.append((1, {"ftm_schema": "Person", "name": em.split("@")[0], "email": em}))
            except Exception:
                pass

        for ent in seed_entities or []:
            pivot_queue.append((1, dict(ent)))

        # Street citizen footage search for {seed_topic} {town_name}
        if time.monotonic() < deadline:
            try:
                cit_q = f"{seed_topic} {town_name}".strip()
                cit_ids = self.citizen_yt_fn(cit_q, self.db, self.evidence_dir, max_videos=2) or []
                track_audit["citizen_yt_videos"] += len(cit_ids)
            except Exception:
                pass

        # Phase 3: Recursive Dual-Track Expansion (max_hops <= 4)
        while pivot_queue and time.monotonic() < deadline:
            hop, job = pivot_queue.popleft()
            if hop > self.max_hops:
                continue
            name = str(job.get("name") or "").strip()
            if name.lower() in {"north west", "south africa", "president cyril", "special investigating"}:
                continue
            schema = str(job.get("ftm_schema") or "Company")
            pkey = f"{schema}:{name.lower()}:{job.get('email', '')}:{job.get('handle', '')}"
            if not name or pkey in seen_pivots:
                continue
            seen_pivots.add(pkey)

            ent_id = self.db.upsert_entity(
                ftm_schema=schema if schema in ("Person", "Company", "Organization", "Address", "Contract", "BankAccount") else "Company",
                name=name,
                incorporation_date=job.get("incorporation_date"),
                registration_or_id_num=job.get("registration_or_id_num"),
                properties={k: v for k, v in job.items() if k not in ("ftm_schema", "name")},
            )

            # Track A pivot: Vulekamali & OpenSanctions & SearXNG follow-up
            if schema in ("Company", "Organization"):
                try:
                    track_audit["vulekamali_queries"] += 1
                    v_hits = self.vulekamali_fn(name) or []
                    track_audit["vulekamali_hits"] += len(v_hits)
                except Exception:
                    pass
            try:
                track_audit["opensanctions_queries"] += 1
                pep_hits = self.opensanctions_fn(name) or []
                track_audit["opensanctions_hits"] += len(pep_hits)
                if pep_hits:
                    self.db.upsert_entity(ftm_schema=schema, name=name, properties={"pep_hits": pep_hits[:3]})
            except Exception:
                pass

            if hop < self.max_hops:
                for fq in build_osint_dork_queries(seed_topic, entity_name=name)[:1]:
                    try:
                        for hit in self.search_fn(fq, max_results=2) or []:
                            hu = str(hit.get("url") or "")
                            if hu and hu not in seen_urls:
                                seen_urls.add(hu)
                    except Exception:
                        pass

            # Track B pivot: Maigret/Holehe + Twifork + Instaloader
            if job.get("handle") or job.get("email"):
                try:
                    piv = self.pivot_fn(username=job.get("handle"), email=job.get("email"), out_dir=self.evidence_dir)
                    for acc in (piv.get("accounts") or [])[:4]:
                        if acc.get("platform", "").lower() == "instagram" and acc.get("handle"):
                            ig_ids = self.instaloader_fn(acc["handle"], self.db, self.evidence_dir, linked_entity_id=ent_id, max_posts=5) or []
                            track_audit["instaloader_posts"] += len(ig_ids)
                except Exception:
                    pass
            try:
                tw_ids = self.twifork_fn(f'"{name}" {town_name}'.strip(), self.db, self.evidence_dir, linked_entity_id=ent_id, max_items=8) or []
                track_audit["twifork_posts"] += len(tw_ids)
            except Exception:
                pass

        # Phase 4: Splink Entity Resolution + Abductive Discovery Synthesis -> evidence_dossier.json
        self.db.deduplicate_entities_splink()
        out_p = Path(out_dossier_path) if out_dossier_path else (self.workspace_dir / "evidence_dossier.json")
        res_dossier = run_abductive_synthesis(self.db, out_dossier_path=out_p)
        res_dossier["track_audit"] = track_audit
        if out_dossier_path:
            out_p.write_text(json.dumps(res_dossier, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return res_dossier
