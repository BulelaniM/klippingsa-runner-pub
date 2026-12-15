#!/usr/bin/env python3
"""Re-render one saved Editorial Pro output without repeating research/script generation."""
from __future__ import annotations
import json
import sys
from pathlib import Path

import bot


def _load_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise RuntimeError(f"Required saved file is missing: {path}") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Saved file is not valid JSON: {path} ({exc})") from exc
    if not isinstance(value, dict):
        raise RuntimeError(f"Saved file must contain a JSON object: {path}")
    return value


def rerender_saved_output(stamp: str, output_id: str = "story") -> dict:
    """Re-render the specified saved output from OUT/<stamp>_meta.json's saved plan."""
    stamp = str(stamp).strip()
    output_id = str(output_id).strip()
    if not stamp or any(ch not in "0123456789_abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ-" for ch in stamp):
        raise RuntimeError("Stamp may contain only letters, numbers, underscore and hyphen")
    if not output_id or any(ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for ch in output_id):
        raise RuntimeError("Output ID may contain only letters, numbers, underscore and hyphen")

    meta_path = bot.OUT / f"{stamp}_meta.json"
    edl_path = bot.OUT / f"{stamp}_edit_decision_list.json"
    meta_doc = _load_json(meta_path)
    plan = meta_doc.get("plan")
    if not isinstance(plan, dict) or not isinstance(plan.get("outputs"), list):
        raise RuntimeError(f"{meta_path.name} has no saved plan/outputs; cannot re-render without replanning")
    specs = plan["outputs"]
    spec = next((x for x in specs if isinstance(x, dict) and str(x.get("id")) == output_id), None)
    if spec is None:
        choices = [str(x.get("id")) for x in specs if isinstance(x, dict) and x.get("id")]
        raise RuntimeError(f"Output ID {output_id!r} not found in saved plan. Available: {', '.join(choices) or '(none)'}")
    if not isinstance(spec.get("items"), list) or not spec["items"]:
        raise RuntimeError(f"Saved output {output_id!r} has no edit items")

    bot.RUN = bot.ROOT / "work" / "runs" / stamp
    bot.RUN.mkdir(parents=True, exist_ok=True)
    # This targeted operation never uploads; don't call research or Gemini join review.
    old_upload = bot.CFG.get("upload", False)
    old_join_review = bot.CFG.get("gemini_join_review_enabled", False)
    try:
        bot.CFG["upload"] = False
        bot.CFG["gemini_join_review_enabled"] = False
        if bot.CFG.get("plan_v2_render_gate_enabled", False):
            from plan_v2_runtime_gate import validate_outputs as validate_plan_v2_outputs
            gate_reports = validate_plan_v2_outputs(
                plan=plan,
                specs=[spec],
                stamp=stamp,
                project_root=bot.ROOT,
                work_dir=bot.ROOT / "work" / "plan_v2_runtime_gate",
                config=bot.CFG,
            )
            for gate_report in gate_reports:
                if not gate_report.get("valid"):
                    result_label = "BLOCKED"
                elif gate_report.get("mode") == "draft":
                    result_label = "DRAFT STRUCTURAL PASS (not publication approval)"
                else:
                    result_label = "PUBLICATION PASS"
                print(f"Plan V2 preflight {gate_report.get('output_id')}: {result_label}; "
                      f"mode={gate_report.get('mode')}; unmapped_features={gate_report.get('unmapped_feature_count', 0)}; "
                      f"report={gate_report.get('report_path')}")
        bot.prepare_run_version(bot.RUN)
        oid, result = bot._render_one_output(spec, plan, stamp)
    finally:
        bot.CFG["upload"] = old_upload
        bot.CFG["gemini_join_review_enabled"] = old_join_review

    existing = meta_doc.get("meta") if isinstance(meta_doc.get("meta"), dict) else {}
    existing[oid] = result
    meta_doc["meta"] = existing
    meta_doc["pipeline_version"] = bot.PIPELINE_VERSION
    meta_doc["audio_rerendered_output"] = oid
    tmp_meta = meta_path.with_suffix(meta_path.suffix + ".tmp")
    tmp_meta.write_text(json.dumps(meta_doc, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp_meta.replace(meta_path)

    if edl_path.exists():
        edl_doc = _load_json(edl_path)
        edl_doc["pipeline_version"] = bot.PIPELINE_VERSION
        for row in edl_doc.get("outputs", []):
            if isinstance(row, dict) and str(row.get("id")) == oid:
                row["items"] = [dict(index=i + 1, **item) for i, item in enumerate(spec.get("items", []))]
        tmp_edl = edl_path.with_suffix(edl_path.suffix + ".tmp")
        tmp_edl.write_text(json.dumps(edl_doc, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp_edl.replace(edl_path)

    qa = result.get("qa") if isinstance(result, dict) else {}
    critical = (qa or {}).get("critical_failures", [])
    dest = bot.OUT / f"{stamp}_{oid}.mp4"
    print(f"Re-rendered: {dest}")
    print(f"Pipeline: {bot.PIPELINE_VERSION}; upload disabled; saved plan reused; research not rerun")
    print(f"QA status: {(qa or {}).get('status', 'unknown')}; silent audio: {(qa or {}).get('silent_pct', 'unknown')}%")
    if critical:
        print("CRITICAL QA FAILURES:")
        for item in critical:
            print(f"- {item}")
    return result


def main(argv: list[str]) -> int:
    if len(argv) < 2 or len(argv) > 3 or argv[1] in {"-h", "--help", "help"}:
        print("Usage: python rerender_output.py YYYYMMDD_HHMM [output_id]\n"
              "Example: python rerender_output.py 20261012_1800 story\n"
              "Uses the saved output plan in out/<stamp>_meta.json; does not rerun research or upload.")
        return 0 if len(argv) >= 2 else 2
    try:
        result = rerender_saved_output(argv[1], argv[2] if len(argv) == 3 else "story")
    except Exception as exc:
        print(f"RERENDER FAILED: {exc}", file=sys.stderr)
        return 1
    qa = result.get("qa") if isinstance(result, dict) else {}
    return 1 if (qa or {}).get("critical_failures") else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
