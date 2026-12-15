#!/usr/bin/env python3
"""Batch QA for existing Editorial Pro MP4s. Never renders or uploads media."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

import bot


def guess_kind(path: Path) -> str:
    """Conservatively infer output type from common generated-output filename tokens."""
    tokens = path.stem.lower().replace("-", "_").split("_")
    if any(token in {"short", "shorts", "teaser", "vertical", "reel"} for token in tokens):
        return "short"
    return "long"


def collect_media(path: Path, latest: int) -> list[Path]:
    if path.is_file():
        if path.suffix.lower() != ".mp4":
            raise ValueError(f"Input file must be an MP4: {path}")
        return [path]
    if not path.is_dir():
        raise FileNotFoundError(f"Input path does not exist: {path}")
    files = sorted((p for p in path.glob("*.mp4") if p.is_file()),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    if latest > 0:
        files = files[:latest]
    return files


def audit(path: Path, kind_override: str = "auto", latest: int = 5,
          report_path: Path | None = None) -> dict:
    files = collect_media(path, latest)
    if not files:
        raise FileNotFoundError(f"No MP4 files found at {path}")
    results = []
    for media in files:
        kind = guess_kind(media) if kind_override == "auto" else kind_override
        print(f"\nQA {kind}: {media}", flush=True)
        report = bot.qa_report(media, kind, full_decode=True, render_verified=False)
        results.append({"file": str(media), "kind": kind, "status": report.get("status"),
                        "technical_score": report.get("technical_score"),
                        "seconds": report.get("seconds"), "resolution": [report.get("width"), report.get("height")],
                        "aspect_ratio": report.get("aspect_ratio"), "aspect_ratio_ok": report.get("aspect_ratio_ok"),
                        "silent_pct": report.get("silent_pct"), "lufs": report.get("lufs"),
                        "critical_failures": report.get("critical_failures", []),
                        "warnings": report.get("flags", []), "report_path": str(media.with_name(media.stem + "_qa.json"))})
        print(f"  status={report.get('status')} score={report.get('technical_score')}/100 "
              f"aspect={report.get('aspect_ratio')} silent={report.get('silent_pct')}%")
        for item in report.get("critical_failures", []):
            print(f"  CRITICAL: {item}")
        for item in report.get("flags", []):
            print(f"  WARN: {item}")

    counts = {status: sum(1 for x in results if x["status"] == status)
              for status in ("pass", "pass_with_warnings", "critical_failure")}
    summary = {"created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
               "inputs": [str(path)], "files_checked": len(results), "counts": counts,
               "upload_attempted": False,
               "notes": ["This command only audits existing local MP4 files; it does not render, research, contact Gemini, or upload.",
                         "Caption-presence and framing warnings are heuristic and require visual review."],
               "results": results}
    out_path = report_path or ((path / "qa_batch_summary.json") if path.is_dir() else path.with_name(path.stem + "_qa_batch_summary.json"))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = out_path.with_suffix(out_path.suffix + ".tmp")
    temp_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    temp_path.replace(out_path)
    print(f"\nSummary: {out_path}")
    print(f"Checked {len(results)} file(s): {counts}")
    print("No uploads were attempted.")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", default="out", help="MP4 file or directory (default: out)")
    parser.add_argument("--kind", choices=("auto", "long", "short"), default="auto",
                        help="QA profile; auto infers Shorts from filename")
    parser.add_argument("--latest", type=int, default=5,
                        help="maximum newest MP4s to audit in a directory; 0 means all (default: 5)")
    parser.add_argument("--report", help="optional summary JSON destination")
    args = parser.parse_args(argv)
    if args.latest < 0:
        parser.error("--latest must be zero or greater")
    path = Path(args.path)
    if not path.is_absolute():
        path = bot.ROOT / path
    report_path = Path(args.report) if args.report else None
    if report_path is not None and not report_path.is_absolute():
        report_path = bot.ROOT / report_path
    try:
        summary = audit(path, args.kind, args.latest, report_path)
    except Exception as exc:
        print(f"QA BATCH FAILED: {exc}", file=sys.stderr)
        return 2
    return 1 if summary["counts"]["critical_failure"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
