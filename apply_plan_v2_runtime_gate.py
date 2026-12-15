#!/usr/bin/env python3
"""Transactional installer for the opt-in Plan V2 runtime gate."""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

OLD_VERSION = "7.5.2"
NEW_VERSION = "7.6.0"


def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise RuntimeError(f"Patch precondition {label!r}: expected exactly one anchor, found {count}; nothing changed")
    return text.replace(old, new, 1)


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig")


def atomic_write(path: Path, value: str) -> None:
    tmp = path.with_suffix(path.suffix + ".runtime_gate_tmp")
    tmp.write_text(value, encoding="utf-8", newline="")
    os.replace(tmp, path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Install the opt-in Plan V2 runtime validation gate")
    parser.add_argument("--root", required=True, help="Project root directory")
    parser.add_argument("--no-tests", action="store_true", help="Only for package maintainers: skip post-install tests")
    args = parser.parse_args()

    root = Path(args.root).expanduser().resolve()
    here = Path(__file__).resolve().parent
    targets = {
        "bot": root / "bot.py",
        "rerender": root / "rerender_output.py",
        "policy_test": root / "test_plan_v2_quality_policy.py",
        "bot_test": root / "test_bot_editorial_pro.py",
        "contracts": root / "plan_v2_contracts.py",
        "contracts_test": root / "test_plan_v2_contracts.py",
        "contracts_cli_test": root / "test_plan_v2_contracts_cli.py",
        "motion_test": root / "test_story_motion_planner.py",
        "schema_storygraph": root / "schemas" / "storygraph.schema.json",
        "schema_claim_ledger": root / "schemas" / "claim_ledger.schema.json",
        "schema_asset_manifest": root / "schemas" / "asset_manifest.schema.json",
        "schema_timeline_edl": root / "schemas" / "edl_timeline.schema.json",
        "schema_model_director": root / "schemas" / "model_director_payload.schema.json",
        "example_storygraph": root / "examples" / "plan_v2" / "storygraph.json",
        "example_claim_ledger": root / "examples" / "plan_v2" / "claim_ledger.json",
        "example_asset_manifest": root / "examples" / "plan_v2" / "asset_manifest.json",
        "example_timeline_edl": root / "examples" / "plan_v2" / "edl_timeline.json",
        "example_word_timings": root / "examples" / "plan_v2" / "word_timings.json",
        "example_model_director": root / "examples" / "plan_v2" / "model_director_payload.json",
        "collision_test": root / "test_editorial_vision_collision.py",
    }
    for label, path in targets.items():
        if not path.is_file():
            raise RuntimeError(f"Required {label} file not found: {path}; nothing changed")

    new_source = here / "plan_v2_runtime_gate.py"
    new_test = here / "test_plan_v2_runtime_gate.py"
    if not new_source.is_file() or not new_test.is_file():
        raise RuntimeError("Installer package is missing the runtime gate module or tests; nothing changed")
    if (root / new_source.name).exists() or (root / new_test.name).exists():
        raise RuntimeError("A Plan V2 runtime gate module/test already exists in the target; inspect it and do not overwrite it")

    bot_text = read_text(targets["bot"])
    rerender_text = read_text(targets["rerender"])
    policy_text = read_text(targets["policy_test"])
    bot_test_text = read_text(targets["bot_test"])

    versions = list(re.finditer(r'(?m)^PIPELINE_VERSION\s*=\s*["\']([^"\']+)["\']\s*$', bot_text))
    if len(versions) != 1 or versions[0].group(1) != OLD_VERSION:
        observed = [m.group(1) for m in versions]
        raise RuntimeError(f"Patch precondition pipeline version requires exactly {OLD_VERSION}; found {observed}; nothing changed")

    # Preflight every textual anchor before creating backups or touching files.
    run_anchor = "    meta = render_outputs_concurrently(specs, plan, stamp)"
    rerender_anchor = "        bot.prepare_run_version(bot.RUN)"
    policy_anchor = '        self.assertEqual(bot.PIPELINE_VERSION, "7.5.2")'
    bot_test_anchor = '        self.assertIn("PIPELINE_VERSION = \\"7.5.2\\"", source)'
    for text, anchor, label in (
        (bot_text, run_anchor, "bot render boundary"),
        (rerender_text, rerender_anchor, "saved-plan rerender boundary"),
        (policy_text, policy_anchor, "QA policy version assertion"),
        (bot_test_text, bot_test_anchor, "bot source version assertion"),
    ):
        if text.count(anchor) != 1:
            raise RuntimeError(f"Patch precondition {label!r}: expected exactly one anchor, found {text.count(anchor)}; nothing changed")

    bot_text = replace_once(bot_text, f'PIPELINE_VERSION = "{OLD_VERSION}"',
                            f'PIPELINE_VERSION = "{NEW_VERSION}"', "pipeline version")
    bot_text = replace_once(bot_text, run_anchor, '''    if CFG.get("plan_v2_render_gate_enabled", False):
        from plan_v2_runtime_gate import validate_outputs as validate_plan_v2_outputs
        gate_reports = validate_plan_v2_outputs(
            plan=plan,
            specs=specs,
            stamp=stamp,
            project_root=ROOT,
            work_dir=ROOT / "work" / "plan_v2_runtime_gate",
            config=CFG,
        )
        for gate_report in gate_reports:
            if not gate_report.get("valid"):
                result_label = "BLOCKED"
            elif gate_report.get("mode") == "draft":
                result_label = "DRAFT STRUCTURAL PASS (not publication approval)"
            else:
                result_label = "PUBLICATION PASS"
            log(f"Plan V2 preflight {gate_report.get('output_id')}: {result_label}; "
                f"mode={gate_report.get('mode')}; unmapped_features={gate_report.get('unmapped_feature_count', 0)}; "
                f"report={gate_report.get('report_path')}")
    meta = render_outputs_concurrently(specs, plan, stamp)''', "bot render boundary")

    rerender_text = replace_once(rerender_text, rerender_anchor, '''        if bot.CFG.get("plan_v2_render_gate_enabled", False):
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
        bot.prepare_run_version(bot.RUN)''', "saved-plan rerender boundary")
    policy_text = replace_once(policy_text, policy_anchor,
                                f'        self.assertEqual(bot.PIPELINE_VERSION, "{NEW_VERSION}")',
                                "QA policy version assertion")
    bot_test_text = replace_once(bot_test_text, bot_test_anchor,
                                 f'        self.assertIn("PIPELINE_VERSION = \\"{NEW_VERSION}\\"", source)',
                                 "bot source version assertion")

    # Cosmetic module header, when present; the constant above remains the source of truth.
    header_old = "sa_viral_bot Editorial Pro v7.5.1:"
    if bot_text.count(header_old) == 1:
        bot_text = bot_text.replace(header_old, f"sa_viral_bot Editorial Pro v{NEW_VERSION}:", 1)

    backup_dir = root / "work" / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_paths: dict[Path, Path] = {}
    existing_to_patch = {
        targets["bot"]: bot_text,
        targets["rerender"]: rerender_text,
        targets["policy_test"]: policy_text,
        targets["bot_test"]: bot_test_text,
    }
    new_paths = [root / new_source.name, root / new_test.name]
    try:
        for index, path in enumerate(existing_to_patch):
            backup = backup_dir / f"{path.name}.backup_planv2gate_{stamp}"
            shutil.copy2(path, backup)
            backup_paths[path] = backup
        for path in new_paths:
            if path.exists():
                raise RuntimeError(f"Refusing to overwrite new file: {path}")

        for path, text in existing_to_patch.items():
            atomic_write(path, text)
        shutil.copy2(new_source, new_paths[0])
        shutil.copy2(new_test, new_paths[1])

        if not args.no_tests:
            compile_cmd = [sys.executable, "-m", "py_compile", "bot.py", "rerender_output.py",
                           "plan_v2_runtime_gate.py", "test_plan_v2_runtime_gate.py",
                           "test_plan_v2_quality_policy.py", "test_bot_editorial_pro.py",
                           "plan_v2_contracts.py", "test_plan_v2_contracts.py", "test_plan_v2_contracts_cli.py"]
            print("Running Python compilation...")
            compiled = subprocess.run(compile_cmd, cwd=root)
            if compiled.returncode:
                raise RuntimeError("Python compilation failed")

            pytest_cmd = [sys.executable, "-m", "pytest", "-q",
                          "test_plan_v2_runtime_gate.py", "test_plan_v2_contracts.py",
                          "test_plan_v2_contracts_cli.py", "test_story_motion_planner.py",
                          "test_editorial_vision_collision.py", "test_plan_v2_quality_policy.py",
                          "test_bot_editorial_pro.py::EditorialProTests::test_run_version_invalidation_only_removes_versioned_caches"]
            print("Running focused Plan V2, story-motion and cache-invalidation tests...")
            tested = subprocess.run(pytest_cmd, cwd=root)
            if tested.returncode:
                raise RuntimeError("Focused tests failed")
    except Exception as exc:
        print(f"Installation/validation failed: {exc}", file=sys.stderr)
        for path, backup in backup_paths.items():
            try:
                shutil.copy2(backup, path)
            except OSError as restore_exc:
                print(f"ROLLBACK WARNING: could not restore {path}: {restore_exc}", file=sys.stderr)
        for path in new_paths:
            try:
                path.unlink(missing_ok=True)
            except OSError as remove_exc:
                print(f"ROLLBACK WARNING: could not remove {path}: {remove_exc}", file=sys.stderr)
        return 1

    print("\nPlan V2 render-boundary gate installed and validated.")
    print(f"Pipeline version: {NEW_VERSION}")
    for path, backup in backup_paths.items():
        print(f"Backup: {backup}")
    print("config.json, .env, state.json, source media and upload settings were not modified.")
    print("The feature is disabled by default; enable it manually in a development config to exercise the gate.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Installer preflight failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
