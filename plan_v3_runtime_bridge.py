# PLAN_V3_RUNTIME_BRIDGE_V1
# PLAN_V3_PREFLIGHT_V1 - additive CLI-only integration; normal run path untouched.
"""Safe CLI bridge from bot.py to the installed Plan V3 offline contracts.

This module does not hook the normal render path. It exposes an explicit
`python bot.py plan-v3 ...` command, restricts contract inputs to the project
root, restricts generated JSON outputs to the V3 reports directory, and only
calls the V3 sidecar CLI using an argument vector (never a shell command).
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parent
SIDECAR_ROOT = ROOT / "work" / "experiments" / "plan_v3_editing_director" / "package"
CLI_PATH = SIDECAR_ROOT / "tools" / "plan_v3_cli.py"
REPORT_DIR = ROOT / "work" / "experiments" / "plan_v3_editing_director" / "reports" / "cli_outputs"
SAFE_COMMANDS = frozenset({
    "validate-edl", "normalize-edl", "author-edl", "flow-check",
    "style-distance", "validate-facts", "validate-spine", "build-fallback",
})
OUTPUT_REQUIRED = frozenset({"normalize-edl", "author-edl", "build-fallback"})
OUTPUT_OPTIONS = frozenset({"--output", "--audit"})
INPUT_VALUE_OPTIONS = frozenset({"--word-starts", "--assembly"})


class BridgeError(ValueError):
    """Raised when a requested bridge command violates its local safety rules."""


def _inside(path: Path, parent: Path) -> bool:
    try:
        path.resolve(strict=False).relative_to(parent.resolve(strict=False))
        return True
    except ValueError:
        return False


def _input_path(raw: str, root: Path = ROOT, sidecar_root: Path = SIDECAR_ROOT) -> str:
    candidate = Path(raw)
    if not candidate.is_absolute():
        project_candidate = (root / candidate).resolve(strict=False)
        # Sidecar examples/specs are convenient to address by their package-relative path.
        package_candidate = (sidecar_root / candidate).resolve(strict=False)
        candidate = project_candidate if project_candidate.is_file() else package_candidate
    candidate = candidate.resolve(strict=False)
    if not _inside(candidate, root):
        raise BridgeError(f"input path must remain inside the project: {raw}")
    if candidate.suffix.lower() != ".json":
        raise BridgeError(f"only JSON metadata inputs are accepted: {raw}")
    if not candidate.is_file():
        raise BridgeError(f"input JSON does not exist: {raw}")
    return str(candidate)


def _output_path(raw: str, root: Path = ROOT, report_dir: Path = REPORT_DIR) -> str:
    candidate = Path(raw)
    report_dir = report_dir.resolve(strict=False)
    if not candidate.is_absolute():
        # A bare filename is convenient and always resolves to the report area.
        if len(candidate.parts) == 1:
            candidate = report_dir / candidate
        else:
            candidate = root / candidate
    candidate = candidate.resolve(strict=False)
    if not _inside(candidate, report_dir):
        raise BridgeError(f"output path must remain inside the Plan V3 CLI reports directory: {raw}")
    if candidate.suffix.lower() != ".json":
        raise BridgeError("generated output files must use the .json extension")
    return str(candidate)


def _default_output(command: str, suffix: str = "result", report_dir: Path = REPORT_DIR) -> str:
    report_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    return str(report_dir / f"{command.replace('-', '_')}_{suffix}_{stamp}.json")


def _normalize_args(command: str, args: Iterable[str], root: Path = ROOT,
                    report_dir: Path = REPORT_DIR, sidecar_root: Path = SIDECAR_ROOT) -> list[str]:
    values = list(args)
    if command not in SAFE_COMMANDS:
        raise BridgeError(f"unsupported or potentially unsafe Plan V3 command: {command}")

    output_present = False
    audit_present = False
    normalized: list[str] = []
    i = 0
    while i < len(values):
        value = values[i]
        if value in OUTPUT_OPTIONS:
            if i + 1 >= len(values) or values[i + 1].startswith("--"):
                raise BridgeError(f"{value} requires a file path")
            resolved = _output_path(values[i + 1], root=root, report_dir=report_dir)
            Path(resolved).parent.mkdir(parents=True, exist_ok=True)
            normalized.extend([value, resolved])
            output_present = output_present or value == "--output"
            audit_present = audit_present or value == "--audit"
            i += 2
            continue
        if value in INPUT_VALUE_OPTIONS:
            if i + 1 >= len(values) or values[i + 1].startswith("--"):
                raise BridgeError(f"{value} requires an input JSON path")
            normalized.extend([value, _input_path(values[i + 1], root=root, sidecar_root=sidecar_root)])
            i += 2
            continue
        if value.lower().endswith((".json", ".jsonl")):
            normalized.append(_input_path(value, root=root, sidecar_root=sidecar_root))
        else:
            normalized.append(value)
        i += 1

    if command in OUTPUT_REQUIRED and not output_present:
        normalized.extend(["--output", _default_output(command, report_dir=report_dir)])
    if command == "author-edl" and not audit_present:
        normalized.extend(["--audit", _default_output(command, "audit", report_dir=report_dir)])
    return normalized


def _invoke(command: str, args: Iterable[str], root: Path = ROOT,
            sidecar_root: Path = SIDECAR_ROOT, report_dir: Path = REPORT_DIR) -> int:
    cli_path = sidecar_root / "tools" / "plan_v3_cli.py"
    if not cli_path.is_file():
        raise BridgeError(f"Plan V3 sidecar CLI is missing: {cli_path}")
    command_args = _normalize_args(command, args, root=root, report_dir=report_dir, sidecar_root=sidecar_root)
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    # Fixed executable + argument vector; shell=False by omission.
    completed = subprocess.run(
        [sys.executable, str(cli_path), command, *command_args],
        cwd=str(root), env=env, check=False,
    )
    return int(completed.returncode)



def _run_preflight_contract(command: str, args: list[str], root: Path = ROOT,
                            sidecar_root: Path = SIDECAR_ROOT,
                            report_dir: Path = REPORT_DIR) -> dict:
    """Run one local JSON contract and capture its machine-readable result."""
    cli_path = sidecar_root / "tools" / "plan_v3_cli.py"
    if not cli_path.is_file():
        raise BridgeError(f"Plan V3 sidecar CLI is missing: {cli_path}")
    normalized = _normalize_args(command, args, root=root, report_dir=report_dir, sidecar_root=sidecar_root)
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    completed = subprocess.run(
        [sys.executable, str(cli_path), command, *normalized],
        cwd=str(root), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", check=False,
    )
    parsed = None
    parse_error = None
    try:
        parsed = json.loads(completed.stdout) if completed.stdout.strip() else None
    except json.JSONDecodeError as exc:
        parse_error = f"contract command emitted non-JSON stdout: {exc}"
    passed = bool(completed.returncode == 0 and isinstance(parsed, dict)
                  and parsed.get("ok", parsed.get("valid", False)))
    result = {
        "command": command,
        "exit_code": int(completed.returncode),
        "ok": passed,
        "result": parsed,
    }
    if parse_error:
        result["error"] = parse_error
    if completed.stderr.strip() and not passed:
        result["stderr_excerpt"] = completed.stderr.strip()[-2000:]
    return result


def _preflight(argv: list[str]) -> int:
    """Aggregate offline metadata contracts; deliberately never authorizes rendering."""
    import argparse

    parser = argparse.ArgumentParser(
        prog="python bot.py plan-v3 preflight",
        description="Run the Plan V3 facts, spine, flow, EDL and numeric style contracts as one report.",
    )
    parser.add_argument("--facts", required=True, help="facts JSON under the project or V3 package")
    parser.add_argument("--spine", required=True, help="story spine JSON under the project or V3 package")
    parser.add_argument("--assembly", required=True, help="assembly metadata JSON under the project or V3 package")
    parser.add_argument("--edl", required=True, help="EDL proposal JSON under the project or V3 package")
    parser.add_argument("--metrics", required=True, help="numeric metrics JSON; no media probing is performed")
    parser.add_argument("--recipe", required=True, help="style recipe JSON")
    parser.add_argument("--format", choices=("short", "long"), default="long")
    parser.add_argument("--output", help="optional JSON report path under the V3 CLI reports directory")
    args = parser.parse_args(argv)

    # Resolve every input up front. No contract executes if any input escapes the project.
    facts = _input_path(args.facts, root=ROOT, sidecar_root=SIDECAR_ROOT)
    spine = _input_path(args.spine, root=ROOT, sidecar_root=SIDECAR_ROOT)
    assembly = _input_path(args.assembly, root=ROOT, sidecar_root=SIDECAR_ROOT)
    edl = _input_path(args.edl, root=ROOT, sidecar_root=SIDECAR_ROOT)
    metrics = _input_path(args.metrics, root=ROOT, sidecar_root=SIDECAR_ROOT)
    recipe = _input_path(args.recipe, root=ROOT, sidecar_root=SIDECAR_ROOT)
    if args.output:
        output_path = _output_path(args.output, root=ROOT, report_dir=REPORT_DIR)
    else:
        output_path = _default_output("preflight", "metadata", REPORT_DIR)

    commands = [
        ("validate-facts", [facts]),
        ("validate-spine", [spine, facts, "--assembly", assembly, "--format", args.format]),
        ("flow-check", [assembly, "--format", args.format]),
        ("validate-edl", [edl]),
        ("style-distance", [metrics, recipe]),
    ]
    checks = []
    for command, command_args in commands:
        checks.append(_run_preflight_contract(command, command_args, root=ROOT,
                                              sidecar_root=SIDECAR_ROOT, report_dir=REPORT_DIR))

    all_ok = all(bool(row.get("ok")) for row in checks)
    report = {
        "report_type": "plan_v3_metadata_preflight_v1",
        "status": "PASS_METADATA_CONTRACTS" if all_ok else "HOLD_METADATA_CONTRACTS",
        "ok": all_ok,
        "metadata_contracts_passed": all_ok,
        "checks": checks,
        "ready_for_render": False,
        "render_authorized": False,
        "release_approved": False,
        "unverified_release_gates": [
            "visual_relevance_and_actual_media_decode",
            "caption_face_overlap_on_real_frames",
            "viewer_simulation",
            "claims_attribution_and_rights_review",
            "audio_loudness_and_true_peak_measurement_on_current_render",
            "outro_and_complete_story_resolution_review",
        ],
        "limitations": [
            "This is JSON/timing metadata preflight only; it does not inspect or render media.",
            "A passing metadata preflight never makes an EDL render-ready or authorizes upload/publication.",
            "The numeric style check compares supplied values only; it does not measure a real media file.",
        ],
        "output": output_path,
    }
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    Path(output_path).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if all_ok else 2


# PLAN_V3_COMPILER_BOUNDARY_DRYRUN_V1
# Symbolic mapping only: this function never imports application compiler modules,
# creates filtergraphs, launches FFmpeg, invokes renderers, or authorizes a render.
_COMPILER_SOURCE_FILES = (
    "edit_compiler.py", "edl_compiler.py", "fx_library.py",
    "sfx_library.py", "caption_engine.py", "edit_director.py", "smooth_renderer.py",
    "transition_planner.py", "shorts_effects.py", "short_reframe.py", "longform_pacing.py",
    "entity_assets.py", "thumbnail_engine.py", "bot_editorial_pro.py", "editorial_formats.py",
    "editorial_vision.py", "bot.py",
)
_EVENT_BUILDERS = {
    "cut_angle": ("shot.cut_angle", ("cut", "angle", "transition", "source", "segment")),
    "push_in": ("camera.push_in", ("push", "zoom", "punch", "reframe", "motion")),
    "shake": ("camera.shake", ("shake", "motion", "punch", "effect")),
    "flash_color": ("video.flash_color", ("flash", "overlay", "color", "colour", "effect")),
    "flash_white": ("video.flash_white", ("flash", "overlay", "white", "effect")),
    "bw_beat": ("video.bw_beat", ("bw", "black", "white", "hue", "saturation", "grade")),
    "caption_emphasis": ("caption.emphasis", ("caption", "highlight", "word", "ass")),
    "sticker": ("overlay.sticker", ("sticker", "overlay", "graphic")),
    "pip_insert": ("overlay.pip_insert", ("pip", "overlay", "insert")),
    "zoom_box": ("overlay.zoom_box", ("zoom", "box", "overlay", "insert")),
    "pullup_image": ("overlay.pullup_image", ("pullup", "image", "overlay", "insert", "asset")),
    "lower_third": ("overlay.lower_third", ("lower", "third", "overlay", "caption")),
    "chapter_card": ("overlay.chapter_card", ("chapter", "card", "overlay")),
    "quote_card": ("overlay.quote_card", ("quote", "card", "overlay")),
    "date_stamp": ("overlay.date_stamp", ("date", "stamp", "overlay", "card")),
    "sfx": ("audio.sfx", ("sfx", "sound", "audio", "mix")),
    "riser": ("audio.riser", ("riser", "sound", "audio", "mix")),
    "bumper": ("overlay.bumper", ("bumper", "overlay", "card", "graphic")),
    "grade": ("video.grade", ("grade", "color", "colour", "filter", "effect")),
}
_MOTION_TYPES = frozenset({"push_in", "shake"})
_OVERLAY_TYPES = frozenset({"sticker", "pip_insert", "zoom_box", "pullup_image", "lower_third", "chapter_card", "quote_card", "date_stamp", "bumper"})


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _static_compiler_symbols(root: Path = ROOT) -> dict:
    """Read Python ASTs for names/parameters only; never import or execute app source."""
    symbols = []
    inspected = []
    parse_errors = []
    for filename in _COMPILER_SOURCE_FILES:
        path = (root / filename).resolve(strict=False)
        if not _inside(path, root) or not path.is_file():
            continue
        inspected.append(filename)
        try:
            tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        except (SyntaxError, UnicodeError, OSError) as exc:
            parse_errors.append({"module": filename, "error_type": type(exc).__name__})
            continue
        def walk(node, class_name=""):
            for child in getattr(node, "body", []):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    args = [a.arg for a in child.args.posonlyargs + child.args.args + child.args.kwonlyargs if a.arg not in {"self", "cls"}]
                    qualname = (class_name + "." if class_name else "") + child.name
                    symbols.append({"module": filename, "name": child.name, "qualname": qualname,
                                    "line": int(child.lineno), "parameters": args[:24]})
                    if isinstance(child, ast.FunctionDef):
                        walk(child, qualname if class_name else "")
                elif isinstance(child, ast.ClassDef):
                    walk(child, (class_name + "." if class_name else "") + child.name)
        walk(tree)
    return {"inspected_modules": inspected, "symbols": symbols, "parse_errors": parse_errors}


def _candidate_symbols(effect_type: str, static_map: dict, limit: int = 5) -> list[dict]:
    spec = _EVENT_BUILDERS.get(effect_type)
    if not spec:
        return []
    _, terms = spec
    candidates = []
    for symbol in static_map.get("symbols", []):
        # Require the function/method name itself to match. A module name alone is
        # not enough evidence to nominate every symbol in a broad helper module.
        name_haystack = symbol["qualname"].lower()
        matches = [term for term in terms if term in name_haystack]
        if not matches:
            continue
        module_haystack = symbol["module"].lower()
        module_bonus = 1 if any(token in module_haystack for token in terms) else 0
        score = len(matches) * 3 + module_bonus
        candidates.append((score, symbol))
    candidates.sort(key=lambda pair: (-pair[0], pair[1]["module"], pair[1]["line"], pair[1]["qualname"]))
    out = []
    seen = set()
    for score, symbol in candidates:
        key = (symbol["module"], symbol["qualname"], symbol["line"])
        if key in seen:
            continue
        seen.add(key)
        out.append({"module": symbol["module"], "symbol": symbol["qualname"],
                    "line": symbol["line"], "parameters": symbol["parameters"],
                    "match_score": score, "evidence_type": "static_name_match_not_signature_compatibility"})
        if len(out) >= limit:
            break
    return out


def _safe_event_params(event: dict) -> dict:
    """Retain bounded JSON metadata only; recursively remove executable-looking keys."""
    params = event.get("params", {})
    if not isinstance(params, dict):
        return {}
    encoded = json.dumps(params, ensure_ascii=False, separators=(",", ":"))
    if len(encoded) > 4096:
        return {"_omitted": "event params exceed 4096 characters"}
    blocked = {"filtergraph", "filter_graph", "ffmpeg", "command", "shell", "argv", "code", "script", "executable", "exec"}
    def clean(value):
        if isinstance(value, dict):
            return {str(key): clean(item) for key, item in value.items() if str(key).lower() not in blocked}
        if isinstance(value, list):
            return [clean(item) for item in value]
        return value if value is None or isinstance(value, (str, int, float, bool)) else str(type(value).__name__)
    return clean(params)


def _build_compiler_boundary_plan(edl: dict, root: Path = ROOT) -> dict:
    if not isinstance(edl, dict) or not isinstance(edl.get("events"), list):
        raise BridgeError("EDL must be a JSON object with an events array")
    symbols = _static_compiler_symbols(root)
    jobs = []
    counts = {"proposed": 0, "symbolic_only": 0, "blocked": 0, "runtime_candidates_found": 0}
    for index, event in enumerate(edl["events"]):
        if not isinstance(event, dict):
            continue
        effect_type = str(event.get("type", ""))
        builder = _EVENT_BUILDERS.get(effect_type)
        if not builder:
            raise BridgeError("EDL contains an unsupported compiler-boundary effect type")
        params = _safe_event_params(event)
        blockers = []
        motion_warranted = event.get("motion_warranted") is True or params.get("motion_warranted") is True
        alternate_confirmed = event.get("alternate_angle_confirmed") is True or params.get("alternate_angle_confirmed") is True
        if effect_type in _MOTION_TYPES and not motion_warranted:
            blockers.append("explicit_motion_warrant_missing")
        if effect_type == "cut_angle" and not alternate_confirmed:
            blockers.append("alternate_angle_not_confirmed")
        if effect_type in _OVERLAY_TYPES and not params.get("asset_resolved", False):
            # This is a review dependency, not a rejection: renderer must resolve assets later.
            asset_state = "asset_resolution_required"
        else:
            asset_state = "not_applicable_or_claimed_resolved"
        candidates = _candidate_symbols(effect_type, symbols)
        if not candidates:
            blockers.append("runtime_symbol_candidate_not_found")
        counts["proposed"] += 1
        counts["runtime_candidates_found"] += int(bool(candidates))
        if any(item in blockers for item in ("explicit_motion_warrant_missing", "alternate_angle_not_confirmed")):
            status = "BLOCKED_BY_EDITORIAL_GUARD"
        elif "runtime_symbol_candidate_not_found" in blockers:
            status = "BLOCKED_RUNTIME_BINDING_UNRESOLVED"
        else:
            status = "SYMBOLIC_ONLY_NOT_EXECUTABLE"
        counts["blocked" if blockers else "symbolic_only"] += 1
        jobs.append({
            "job_id": "edl_event_{:04d}_{}".format(index, effect_type),
            "event_index": index,
            "at_seconds": event.get("t"),
            "event_type": effect_type,
            "builder_id": builder[0],
            "status": status,
            "blockers": blockers,
            "asset_state": asset_state,
            "reason": str(event.get("reason", ""))[:80],
            "parameters": params,
            "runtime_symbol_candidates": candidates,
            "candidate_signature_compatibility_verified": False,
            "renderer_invoked": False,
            "ffmpeg_invoked": False,
        })
    edl_sha = hashlib.sha256(json.dumps(edl, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()
    return {
        "report_type": "plan_v3_compiler_boundary_dry_run_v1",
        "status": "COMPILER_BOUNDARY_DRY_RUN_COMPLETE",
        "ok": True,
        "edl_sha256_canonical_json": edl_sha,
        "source_duration_s": ((edl.get("source") or {}).get("end") - (edl.get("source") or {}).get("start")) if isinstance(edl.get("source"), dict) and isinstance((edl.get("source") or {}).get("end"), (int, float)) and isinstance((edl.get("source") or {}).get("start"), (int, float)) else None,
        "format": edl.get("format"),
        "compiler_source_audit": {
            "inspected_modules": symbols["inspected_modules"],
            "symbol_count": len(symbols["symbols"]),
            "parse_errors": symbols["parse_errors"],
            "method": "Python AST names, line numbers and parameter identifiers only; modules were not imported or executed",
        },
        "counts": counts,
        "jobs": jobs,
        "runtime_compiler_called": False,
        "filtergraphs_generated": False,
        "media_probed": False,
        "render_authorized": False,
        "ready_for_render": False,
        "release_approved": False,
        "limitations": [
            "Compiler candidate symbols are static name matches, not proof of API compatibility.",
            "This plan is a non-executable boundary manifest; it does not contain FFmpeg commands or filtergraphs.",
            "Motion and angle changes remain blocked unless explicit story-warrant/alternate-angle metadata is present.",
            "Overlay events still require independent asset resolution and visual QA.",
        ],
    }


def _compiler_dry_run(argv: list[str]) -> int:
    """Run metadata preflight, then emit a compiler-neutral non-executable job manifest."""
    import argparse
    from contextlib import redirect_stdout
    from io import StringIO

    parser = argparse.ArgumentParser(
        prog="python bot.py plan-v3 compiler-dry-run",
        description="Validate V3 metadata, statically inspect compiler symbols, and emit a non-executable EDL job manifest.",
    )
    parser.add_argument("--facts", required=True)
    parser.add_argument("--spine", required=True)
    parser.add_argument("--assembly", required=True)
    parser.add_argument("--edl", required=True)
    parser.add_argument("--metrics", required=True)
    parser.add_argument("--recipe", required=True)
    parser.add_argument("--format", choices=("short", "long"), default="long")
    parser.add_argument("--output", help="optional compiler-boundary JSON output under the V3 reports directory")
    args = parser.parse_args(argv)

    resolved = {
        "facts": _input_path(args.facts, root=ROOT, sidecar_root=SIDECAR_ROOT),
        "spine": _input_path(args.spine, root=ROOT, sidecar_root=SIDECAR_ROOT),
        "assembly": _input_path(args.assembly, root=ROOT, sidecar_root=SIDECAR_ROOT),
        "edl": _input_path(args.edl, root=ROOT, sidecar_root=SIDECAR_ROOT),
        "metrics": _input_path(args.metrics, root=ROOT, sidecar_root=SIDECAR_ROOT),
        "recipe": _input_path(args.recipe, root=ROOT, sidecar_root=SIDECAR_ROOT),
    }
    input_hashes_before = {key: _sha256_file(Path(value)) for key, value in resolved.items()}
    output_path = _output_path(args.output, root=ROOT, report_dir=REPORT_DIR) if args.output else _default_output("compiler_dry_run", "plan", REPORT_DIR)
    preflight_path = _default_output("compiler_dry_run", "preflight", REPORT_DIR)
    try:
        contract_documents = {
            key: json.loads(Path(resolved[key]).read_text(encoding="utf-8-sig"))
            for key in ("edl", "assembly", "recipe")
        }
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        held = {
            "report_type": "plan_v3_compiler_boundary_dry_run_v1",
            "status": "HOLD_INPUT_METADATA", "ok": False, "jobs": [],
            "render_authorized": False, "ready_for_render": False, "release_approved": False,
            "reason": "EDL, assembly or recipe metadata could not be parsed: " + type(exc).__name__,
        }
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        Path(output_path).write_text(json.dumps(held, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(held, ensure_ascii=False, indent=2))
        return 2
    declared_formats = {key: doc.get("format") if isinstance(doc, dict) else None for key, doc in contract_documents.items()}
    if any(value != args.format for value in declared_formats.values()):
        held = {
            "report_type": "plan_v3_compiler_boundary_dry_run_v1",
            "status": "HOLD_FORMAT_MISMATCH", "ok": False, "jobs": [],
            "requested_format": args.format, "declared_formats": declared_formats,
            "render_authorized": False, "ready_for_render": False, "release_approved": False,
            "reason": "EDL, assembly and recipe formats must all match the requested format before compiler-boundary planning.",
        }
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        Path(output_path).write_text(json.dumps(held, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(held, ensure_ascii=False, indent=2))
        return 2
    preflight_args = []
    for key in ("facts", "spine", "assembly", "edl", "metrics", "recipe"):
        preflight_args.extend(["--" + key, resolved[key]])
    preflight_args.extend(["--format", args.format, "--output", preflight_path])
    # The normal preflight prints a full report; suppress that duplicate because we emit a combined report below.
    with redirect_stdout(StringIO()):
        preflight_code = _preflight(preflight_args)
    preflight_report = json.loads(Path(preflight_path).read_text(encoding="utf-8"))
    input_hashes_after = {key: _sha256_file(Path(value)) for key, value in resolved.items()}
    if input_hashes_before != input_hashes_after:
        held = {
            "report_type": "plan_v3_compiler_boundary_dry_run_v1",
            "status": "HOLD_INPUTS_CHANGED_DURING_PREFLIGHT", "ok": False,
            "metadata_preflight_report": preflight_path,
            "jobs": [], "render_authorized": False,
            "ready_for_render": False, "release_approved": False,
            "reason": "One or more contract input JSON files changed while preflight was running.",
        }
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        Path(output_path).write_text(json.dumps(held, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(held, ensure_ascii=False, indent=2))
        return 2
    if preflight_code != 0 or not preflight_report.get("metadata_contracts_passed"):
        held = {
            "report_type": "plan_v3_compiler_boundary_dry_run_v1",
            "status": "HOLD_METADATA_CONTRACTS", "ok": False,
            "metadata_preflight_report": preflight_path,
            "metadata_contracts_passed": False,
            "jobs": [], "render_authorized": False,
            "ready_for_render": False, "release_approved": False,
            "reason": "At least one metadata preflight contract failed; no compiler plan was produced.",
        }
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        Path(output_path).write_text(json.dumps(held, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(held, ensure_ascii=False, indent=2))
        return 2
    try:
        plan = _build_compiler_boundary_plan(contract_documents["edl"], root=ROOT)
    except (OSError, UnicodeError, json.JSONDecodeError, BridgeError) as exc:
        held = {
            "report_type": "plan_v3_compiler_boundary_dry_run_v1",
            "status": "HOLD_COMPILER_BOUNDARY", "ok": False,
            "metadata_preflight_report": preflight_path,
            "jobs": [], "render_authorized": False,
            "ready_for_render": False, "release_approved": False,
            "reason": str(exc),
        }
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        Path(output_path).write_text(json.dumps(held, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(held, ensure_ascii=False, indent=2))
        return 2
    plan["metadata_preflight_report"] = preflight_path
    plan["metadata_contracts_passed"] = True
    plan["input_paths"] = {key: str(value) for key, value in resolved.items()}
    plan["input_sha256"] = input_hashes_after
    plan["output"] = output_path
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    Path(output_path).write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(plan, ensure_ascii=False, indent=2))
    return 0

# PLAN_V3_RUNTIME_BINDING_AUDIT_V1
# Read-only evidence join between the successful AST signature audit and EDL event families.
# This deliberately does NOT claim that lexical/name/call-site evidence proves semantic adapter compatibility.
_BINDING_AUDIT_ALLOWED_STATUSES = frozenset({
    "PASS_WITH_AUTHORIZED_BRIDGE_DRIFT",
    "PASS_READ_ONLY_SIGNATURE_AUDIT",
    "PASS_READ_ONLY_SIGNATURE_AUDIT_WITH_PARSE_WARNINGS",
    "PASS_WITH_AUTHORIZED_BRIDGE_DRIFT_AND_PARSE_WARNINGS",
})
_BINDING_AUDIT_EVENT_ALIASES = {
    "cut_angle": "cut_angle",
    "push_in": "push_in",
    "shake": "push_in",
    "caption_emphasis": "caption_emphasis",
    "flash_color": "flash_color",
    "flash_white": "flash_color",
    "bw_beat": "flash_color",
    "grade": "flash_color",
    "lower_third": "lower_third",
    "bumper": "lower_third",
    "quote_card": "quote_card",
    "sfx": "sound_hit",
    "riser": "sound_hit",
}


def _latest_signature_audit(report_dir: Path = REPORT_DIR) -> Path:
    audit_dir = report_dir.parent  # signature-audit reports live in reports/, not cli_outputs/
    candidates = []
    for path in audit_dir.glob("plan_v3_runtime_signature_audit_*.json"):
        try:
            resolved = path.resolve(strict=True)
            if _inside(resolved, audit_dir) and resolved.is_file():
                candidates.append(resolved)
        except OSError:
            continue
    if not candidates:
        raise BridgeError("No successful Plan V3 runtime signature-audit report exists in the reports directory")
    candidates.sort(key=lambda item: (item.stat().st_mtime_ns, item.name), reverse=True)
    return candidates[0]


def _resolve_signature_audit_report(raw: str | None, root: Path = ROOT,
                                    report_dir: Path = REPORT_DIR) -> Path:
    if not raw:
        candidate = _latest_signature_audit(report_dir=report_dir)
    else:
        requested = Path(raw)
        candidate = (root / requested).resolve(strict=False) if not requested.is_absolute() else requested.resolve(strict=False)
        if not _inside(candidate, report_dir.parent):
            raise BridgeError("signature audit report must be inside the Plan V3 reports directory")
    if candidate.suffix.lower() != ".json" or not candidate.is_file():
        raise BridgeError("signature audit report must be an existing JSON file")
    return candidate.resolve(strict=True)


def _join_signature_evidence(audit: dict, audit_path: Path, root: Path = ROOT) -> dict:
    """Join audit candidates to call-site evidence without importing or running application modules."""
    if not isinstance(audit, dict) or audit.get("report_type") != "plan_v3_runtime_signature_audit_read_only_v1":
        raise BridgeError("signature report has an unexpected report_type")
    if str(Path(str(audit.get("development_root", ""))).resolve(strict=False)) != str(root.resolve(strict=False)):
        raise BridgeError("signature report belongs to a different development root")
    if audit.get("status") not in _BINDING_AUDIT_ALLOWED_STATUSES:
        raise BridgeError("signature audit is not in an accepted PASS state")
    if audit.get("source_baseline_matches") is not True or audit.get("config_unchanged") is not True:
        raise BridgeError("signature audit failed source or config integrity checks")
    if int(audit.get("ast_modules_parsed", 0) or 0) < 1 or int(audit.get("definitions_indexed", 0) or 0) < 1:
        raise BridgeError("empty signature index cannot be used for binding analysis")
    if int(audit.get("source_files_verified", 0) or 0) < 1:
        raise BridgeError("signature audit has no verified source baseline")

    candidates_by_event = audit.get("event_symbol_candidates")
    definitions = audit.get("focused_definitions")
    callsites = audit.get("focused_callsites")
    call_edges = audit.get("potential_call_edges_detail")
    if not isinstance(candidates_by_event, dict) or not isinstance(definitions, list) or not isinstance(callsites, list) or not isinstance(call_edges, list):
        raise BridgeError("signature audit is missing candidate, definition or call-site indexes")

    definition_index = {}
    for item in definitions:
        if not isinstance(item, dict):
            continue
        key = (str(item.get("relative_path", "")), str(item.get("qualname", "")), int(item.get("line", -1)))
        definition_index[key] = item

    edge_sites = {}
    for edge in call_edges:
        if not isinstance(edge, dict):
            continue
        sites = edge.get("definition_candidates", [])
        if not isinstance(sites, list):
            continue
        for target in sites:
            if not isinstance(target, dict):
                continue
            key = (str(target.get("relative_path", "")), str(target.get("qualname", "")), int(target.get("line", -1)))
            safe_site = {
                "relative_path": str(edge.get("relative_path", "")),
                "line": int(edge.get("line", 0) or 0),
                "caller": str(edge.get("caller", "")),
                "call_expression": str(edge.get("call_expression", "")),
                "resolution_kind": str(edge.get("resolution_kind", "name_match_only")),
            }
            edge_sites.setdefault(key, []).append(safe_site)

    matrix = []
    totals = {"event_families": 0, "families_with_candidates": 0, "families_with_observed_call_sites": 0,
              "ambiguous_families": 0, "families_unmapped": 0, "candidate_definitions": 0}
    for event_type, (builder_id, terms) in sorted(_EVENT_BUILDERS.items()):
        family = _BINDING_AUDIT_EVENT_ALIASES.get(event_type)
        if family is not None:
            raw_rows = candidates_by_event.get(family, [])
            match_source = "signature_audit_event_symbol_candidates"
        else:
            raw_rows = []
            match_source = "focused_definition_lexical_fallback"
        if not isinstance(raw_rows, list):
            raw_rows = []
        # For event types not represented in the signature audit's fixed event taxonomy,
        # use the bounded focused definition index for weaker lexical evidence.
        if not raw_rows and (family is None or family not in candidates_by_event):
            match_source = "focused_definition_lexical_fallback"
            fallback = []
            for definition in definitions:
                if not isinstance(definition, dict) or definition.get("kind") not in {"function", "async_function"}:
                    continue
                haystack = str(definition.get("qualname", "")).lower()
                hits = [term for term in terms if term in haystack]
                if hits:
                    fallback.append({
                        "relative_path": str(definition.get("relative_path", "")),
                        "module": str(definition.get("module", "")),
                        "symbol": str(definition.get("qualname", "")),
                        "line": int(definition.get("line", -1)),
                        "parameter_names": [str(param.get("name", "")) for param in definition.get("parameters", []) if isinstance(param, dict)],
                        "lexical_score": len(hits),
                    })
            fallback.sort(key=lambda row: (-int(row["lexical_score"]), row["relative_path"], row["line"], row["symbol"]))
            raw_rows = fallback[:12]
        candidate_rows = []
        seen = set()
        for row in raw_rows[:12]:
            if not isinstance(row, dict):
                continue
            rel = str(row.get("relative_path", ""))
            qual = str(row.get("symbol", ""))
            line = int(row.get("line", -1))
            key = (rel, qual, line)
            if key in seen:
                continue
            seen.add(key)
            signature = definition_index.get(key, {})
            call_rows = edge_sites.get(key, [])
            # Limit output to names and locations only; never include source code or constants.
            call_rows = sorted(call_rows, key=lambda x: (x["relative_path"], x["line"], x["caller"]))[:12]
            params = signature.get("parameters", [])
            if not isinstance(params, list):
                params = []
            candidate_rows.append({
                "relative_path": rel,
                "symbol": qual,
                "line": line,
                "parameters": [{"name": str(param.get("name", "")),
                                "kind": str(param.get("kind", "unknown")),
                                "has_default": bool(param.get("has_default", False))}
                               for param in params if isinstance(param, dict)],
                "lexical_score": int(row.get("lexical_score", 0) or 0),
                "candidate_evidence_source": match_source,
                "observed_in_project_callsite_count": len(edge_sites.get(key, [])),
                "observed_call_sites": call_rows,
                "call_site_resolution_note": "AST call-edge name resolution only; multiple same-name definitions may remain ambiguous",
                "signature_compatibility": "NOT_VERIFIED",
                "reason": "No event-specific typed adapter contract is available; this candidate is evidence for review, not permission to call it.",
            })
        totals["event_families"] += 1
        totals["candidate_definitions"] += len(candidate_rows)
        if not candidate_rows:
            totals["families_unmapped"] += 1
            status = "NO_STATIC_CANDIDATE"
            blockers = ["no_lexical_candidate_in_signature_audit"]
        else:
            totals["families_with_candidates"] += 1
            total_sites = sum(item["observed_in_project_callsite_count"] for item in candidate_rows)
            if total_sites:
                totals["families_with_observed_call_sites"] += 1
            if len(candidate_rows) > 1:
                totals["ambiguous_families"] += 1
            status = "CANDIDATES_REQUIRE_TYPED_ADAPTER_REVIEW"
            blockers = ["semantic_event_to_runtime_mapping_not_proven", "signature_compatibility_not_verified"]
            if total_sites == 0:
                blockers.append("no_observed_callsite_for_candidate_symbols")
            if len(candidate_rows) > 1:
                blockers.append("multiple_lexical_candidates")
        matrix.append({
            "event_type": event_type, "builder_id": builder_id,
            "audit_family": family, "status": status, "blockers": blockers,
            "candidates": candidate_rows, "adapter_compatibility_verified": False,
            "runtime_invoked": False,
        })

    return {
        "report_type": "plan_v3_runtime_binding_evidence_v1",
        "status": "PASS_BINDING_EVIDENCE_INDEXED_WITH_OPEN_ADAPTERS",
        "ok": True,
        "development_root": str(root.resolve(strict=False)),
        "source_signature_audit": str(audit_path),
        "source_audit_status": audit.get("status"),
        "source_files_verified": int(audit.get("source_files_verified", 0) or 0),
        "ast_modules_parsed": int(audit.get("ast_modules_parsed", 0) or 0),
        "definitions_indexed": int(audit.get("definitions_indexed", 0) or 0),
        "relevant_callsites_indexed": int(audit.get("relevant_callsites_indexed", 0) or 0),
        "source_baseline_matches": True,
        "config_unchanged_in_source_audit": True,
        "source_contents_repeated": False,
        "secret_values_read_or_displayed": False,
        "config_contents_parsed": False,
        "production_read_or_written": False,
        "application_modules_imported_or_executed": False,
        "runtime_compiler_called": False,
        "filtergraphs_generated": False,
        "media_probed": False,
        "render_authorized": False,
        "ready_for_render": False,
        "release_approved": False,
        "counts": totals,
        "event_bindings": matrix,
        "limitations": [
            "Lexical candidates and AST call edges are not proof of semantic function compatibility.",
            "Call-site counts are name-based; they do not verify runtime dispatch or argument-value meaning.",
            "All adapter mappings remain unverified; this report is a review artifact, not executable code.",
            "No source lines, source string values, credentials or configuration values are written into this report.",
        ],
    }


def _runtime_binding_audit(argv: list[str]) -> int:
    """Create a read-only binding evidence matrix from the latest successful signature audit."""
    import argparse
    parser = argparse.ArgumentParser(
        prog="python bot.py plan-v3 binding-audit",
        description="Join real source-signature/call-site evidence to Plan V3 event families without invoking runtime code.",
    )
    parser.add_argument("--report", help="optional prior signature-audit JSON under the Plan V3 reports tree")
    parser.add_argument("--output", help="optional output JSON path under the Plan V3 CLI reports directory")
    args = parser.parse_args(argv)
    audit_path = _resolve_signature_audit_report(args.report, root=ROOT, report_dir=REPORT_DIR)
    try:
        audit = json.loads(audit_path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise BridgeError("signature audit report could not be parsed: " + type(exc).__name__) from exc
    try:
        report = _join_signature_evidence(audit, audit_path, root=ROOT)
    except BridgeError:
        raise
    except (ValueError, TypeError, KeyError, OverflowError) as exc:
        raise BridgeError("signature audit report has malformed evidence fields: " + type(exc).__name__) from exc
    output_path = _output_path(args.output, root=ROOT, report_dir=REPORT_DIR) if args.output else _default_output("runtime_binding_audit", "matrix", REPORT_DIR)
    report["output"] = output_path
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    Path(output_path).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path = Path(output_path).with_suffix(".md")
    lines = [
        "# Plan V3 runtime binding evidence (read-only)", "",
        f"Status: **{report['status']}**", f"Source signature audit: `{audit_path}`", "",
        "This is a static evidence join, not a verified adapter mapping. No application modules were imported or executed.", "",
        "## Summary", "",
        f"- Source files verified: {report['source_files_verified']}",
        f"- AST modules parsed: {report['ast_modules_parsed']}",
        f"- Definitions indexed: {report['definitions_indexed']}",
        f"- Relevant call sites indexed: {report['relevant_callsites_indexed']}",
        f"- Event families: {report['counts']['event_families']}",
        f"- Families with candidates: {report['counts']['families_with_candidates']}",
        f"- Families with observed call sites: {report['counts']['families_with_observed_call_sites']}",
        f"- Unmapped families: {report['counts']['families_unmapped']}", "",
        "## Event-family candidates", "",
        "| Event | Status | Candidates | Call sites | Blockers |", "|---|---|---:|---:|---|",
    ]
    for row in report["event_bindings"]:
        candidates = row["candidates"]
        call_count = sum(c["observed_in_project_callsite_count"] for c in candidates)
        names = ", ".join(f"`{c['relative_path']}:{c['line']} {c['symbol']}({', '.join(p['name'] for p in c['parameters'])})`" for c in candidates[:3]) or "—"
        lines.append(f"| `{row['event_type']}` | {row['status']} | {names} | {call_count} | {', '.join(row['blockers']) or '—'} |")
    lines += ["", "## Safety state", "", "- `runtime_compiler_called=false`",
              "- `filtergraphs_generated=false`", "- `media_probed=false`", "- `render_authorized=false`",
              "- `ready_for_render=false`", "- `release_approved=false`", "", "## Limitations", ""]
    lines.extend(f"- {item}" for item in report["limitations"])
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
    print(json.dumps({
        "ok": True, "status": report["status"], "output": output_path,
        "markdown_report": str(md_path), "counts": report["counts"],
        "runtime_compiler_called": False, "render_authorized": False,
        "ready_for_render": False, "release_approved": False,
    }, indent=2, ensure_ascii=False))
    return 0


def _is_test_or_fixture_path(raw: str) -> bool:
    normalized = str(raw).replace("\\", "/").strip("/")
    parts = [part.casefold() for part in normalized.split("/") if part]
    if not parts:
        return False
    name = parts[-1]
    return (
        any(part in {"test", "tests", "testing", "fixtures", "fixture"} for part in parts[:-1])
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name.endswith("_tests.py")
    )


def _latest_binding_matrix(report_dir: Path = REPORT_DIR) -> Path:
    candidates: list[Path] = []
    for path in report_dir.glob("runtime_binding_audit_matrix_*.json"):
        try:
            resolved = path.resolve(strict=True)
            if _inside(resolved, report_dir) and resolved.is_file():
                candidates.append(resolved)
        except OSError:
            continue
    if not candidates:
        raise BridgeError("No runtime binding evidence matrix exists in the Plan V3 CLI reports directory")
    candidates.sort(key=lambda item: (item.stat().st_mtime_ns, item.name), reverse=True)
    return candidates[0]


def _resolve_binding_matrix(raw: str | None, root: Path = ROOT,
                            report_dir: Path = REPORT_DIR) -> Path:
    if not raw:
        return _latest_binding_matrix(report_dir=report_dir)
    requested = Path(raw)
    candidate = (root / requested).resolve(strict=False) if not requested.is_absolute() else requested.resolve(strict=False)
    if not _inside(candidate, report_dir):
        raise BridgeError("binding matrix must be an existing JSON file under the Plan V3 CLI reports directory")
    if candidate.suffix.lower() != ".json" or not candidate.is_file():
        raise BridgeError("binding matrix must be an existing JSON file under the Plan V3 CLI reports directory")
    return candidate.resolve(strict=True)


def _triage_binding_matrix(matrix: dict, matrix_path: Path, root: Path = ROOT) -> dict:
    """Rank serialized binding evidence; never verify or invoke a runtime adapter."""
    if not isinstance(matrix, dict) or matrix.get("report_type") != "plan_v3_runtime_binding_evidence_v1":
        raise BridgeError("binding matrix has an unexpected report_type")
    if str(Path(str(matrix.get("development_root", ""))).resolve(strict=False)) != str(root.resolve(strict=False)):
        raise BridgeError("binding matrix belongs to a different development root")
    if matrix.get("status") != "PASS_BINDING_EVIDENCE_INDEXED_WITH_OPEN_ADAPTERS":
        raise BridgeError("binding matrix status is not an accepted read-only evidence state")
    if matrix.get("source_baseline_matches") is not True or matrix.get("config_unchanged_in_source_audit") is not True:
        raise BridgeError("binding matrix lacks verified source/config baseline")
    if any(matrix.get(flag) is not False for flag in (
        "runtime_compiler_called", "filtergraphs_generated", "media_probed",
        "render_authorized", "ready_for_render", "release_approved"
    )):
        raise BridgeError("binding matrix violates the non-executable safety contract")
    raw_families = matrix.get("event_bindings")
    if not isinstance(raw_families, list) or not raw_families:
        raise BridgeError("binding matrix has no event-family evidence")

    families_out: list[dict] = []
    counts = {
        "event_families": 0,
        "families_with_non_test_callsites": 0,
        "families_with_test_only_evidence": 0,
        "families_lexical_only_or_unmapped": 0,
        "families_with_multiple_non_test_candidates": 0,
        "candidates_total": 0,
        "candidates_with_non_test_callsites": 0,
        "candidates_with_test_or_fixture_callsites_only": 0,
        "candidates_with_truncated_or_inconsistent_callsite_samples": 0,
    }

    for raw_family in sorted(raw_families, key=lambda row: str(row.get("event_type", "")) if isinstance(row, dict) else ""):
        if not isinstance(raw_family, dict):
            raise BridgeError("binding matrix contains a malformed event-family row")
        event_type = str(raw_family.get("event_type", ""))
        builder_id = str(raw_family.get("builder_id", ""))
        if not event_type or not builder_id:
            raise BridgeError("binding matrix contains an event family without an identifier")
        raw_candidates = raw_family.get("candidates", [])
        if not isinstance(raw_candidates, list):
            raise BridgeError("binding matrix contains a malformed candidate list")

        candidates_out = []
        for raw_candidate in raw_candidates[:12]:
            if not isinstance(raw_candidate, dict):
                continue
            rel = str(raw_candidate.get("relative_path", ""))
            candidate_path = Path(rel.replace("\\", "/"))
            if not rel or candidate_path.is_absolute() or re.match(r"^[A-Za-z]:", rel) or ".." in candidate_path.parts:
                raise BridgeError("binding matrix contains an unsafe candidate source path")
            symbol = str(raw_candidate.get("symbol", ""))
            if not symbol:
                continue
            raw_sites = raw_candidate.get("observed_call_sites", [])
            if not isinstance(raw_sites, list):
                raw_sites = []
            sites_out = []
            non_test_count = 0
            test_count = 0
            resolution_kinds: set[str] = set()
            for raw_site in raw_sites[:12]:
                if not isinstance(raw_site, dict):
                    continue
                site_path = str(raw_site.get("relative_path", ""))
                site_path_obj = Path(site_path.replace("\\", "/"))
                if not site_path or site_path_obj.is_absolute() or re.match(r"^[A-Za-z]:", site_path) or ".." in site_path_obj.parts:
                    raise BridgeError("binding matrix contains an unsafe call-site path")
                test_site = _is_test_or_fixture_path(site_path)
                if test_site:
                    test_count += 1
                else:
                    non_test_count += 1
                resolution_kind = str(raw_site.get("resolution_kind", "unspecified"))
                resolution_kinds.add(resolution_kind)
                # Only names and locations are retained. Do not copy call expressions or source values.
                sites_out.append({
                    "source_class": "test_or_fixture" if test_site else "non_test_source",
                    "relative_path": site_path.replace("\\", "/"),
                    "line": int(raw_site.get("line", 0) or 0),
                    "caller": str(raw_site.get("caller", "")),
                    "resolution_kind": resolution_kind,
                })

            reported_count = max(0, int(raw_candidate.get("observed_in_project_callsite_count", 0) or 0))
            sample_count = len(sites_out)
            sample_incomplete = reported_count > sample_count
            count_inconsistent = reported_count < sample_count
            if sample_incomplete or count_inconsistent:
                counts["candidates_with_truncated_or_inconsistent_callsite_samples"] += 1
            if non_test_count:
                evidence_class = "NON_TEST_CALLSITE_OBSERVED_STATIC_ONLY"
                priority = 0
                counts["candidates_with_non_test_callsites"] += 1
            elif sample_incomplete or count_inconsistent:
                evidence_class = "CALLSITE_SAMPLE_INCOMPLETE_OR_INCONSISTENT"
                priority = 1
            elif test_count:
                evidence_class = "TEST_OR_FIXTURE_CALLSITES_ONLY"
                priority = 2
                counts["candidates_with_test_or_fixture_callsites_only"] += 1
            elif reported_count:
                evidence_class = "CALLSITE_COUNT_WITHOUT_DETAIL"
                priority = 1
                counts["candidates_with_truncated_or_inconsistent_callsite_samples"] += 1
            else:
                evidence_class = "LEXICAL_OR_SIGNATURE_CANDIDATE_ONLY"
                priority = 3

            raw_params = raw_candidate.get("parameters", [])
            safe_params = []
            if isinstance(raw_params, list):
                for param in raw_params[:24]:
                    if isinstance(param, dict):
                        safe_params.append({
                            "name": str(param.get("name", "")),
                            "kind": str(param.get("kind", "unknown")),
                            "has_default": bool(param.get("has_default", False)),
                        })
            candidates_out.append({
                "relative_path": rel.replace("\\", "/"),
                "symbol": symbol,
                "line": int(raw_candidate.get("line", -1)),
                "parameters": safe_params,
                "lexical_score": int(raw_candidate.get("lexical_score", 0) or 0),
                "reported_callsite_count": reported_count,
                "sampled_callsite_count": sample_count,
                "sample_incomplete_or_inconsistent": bool(sample_incomplete or count_inconsistent),
                "non_test_callsite_sample_count": non_test_count,
                "test_or_fixture_callsite_sample_count": test_count,
                "resolution_kinds": sorted(resolution_kinds),
                "evidence_class": evidence_class,
                "priority_rank": priority,
                "signature_compatibility": "NOT_VERIFIED",
                "adapter_test_authorized": False,
                "runtime_invocation_authorized": False,
                "sampled_call_sites": sites_out,
            })

        candidates_out.sort(key=lambda item: (
            int(item["priority_rank"]),
            -int(item["non_test_callsite_sample_count"]),
            -int(item["reported_callsite_count"]),
            -int(item["lexical_score"]),
            str(item["relative_path"]), int(item["line"]), str(item["symbol"]),
        ))
        non_test_candidates = [item for item in candidates_out if item["non_test_callsite_sample_count"] > 0]
        test_only_candidates = [item for item in candidates_out if item["evidence_class"] == "TEST_OR_FIXTURE_CALLSITES_ONLY"]
        sample_incomplete_candidates = [item for item in candidates_out if item["sample_incomplete_or_inconsistent"]]
        counts["event_families"] += 1
        counts["candidates_total"] += len(candidates_out)
        if non_test_candidates:
            counts["families_with_non_test_callsites"] += 1
        elif test_only_candidates:
            counts["families_with_test_only_evidence"] += 1
        else:
            counts["families_lexical_only_or_unmapped"] += 1
        if len(non_test_candidates) > 1:
            counts["families_with_multiple_non_test_candidates"] += 1

        if not candidates_out:
            triage_status = "UNMAPPED_NO_STATIC_CANDIDATE"
            next_step = "Do not patch this event family; inspect its subsystem before considering an adapter."
        elif non_test_candidates and sample_incomplete_candidates:
            triage_status = "NON_TEST_EVIDENCE_BUT_SAMPLE_INCOMPLETE"
            next_step = "Inspect the full call-site evidence and disambiguate candidates before any adapter work."
        elif len(non_test_candidates) == 1 and len(candidates_out) == 1:
            triage_status = "SINGLE_NON_TEST_STATIC_CANDIDATE_REQUIRES_CONTRACT_TEST"
            next_step = "Prioritize a typed adapter contract and isolated unit test; static evidence is not permission to invoke the candidate."
        elif len(non_test_candidates) > 1:
            triage_status = "MULTIPLE_NON_TEST_STATIC_CANDIDATES_REQUIRES_DISAMBIGUATION"
            next_step = "Disambiguate candidates and verify argument semantics before writing any adapter."
        elif len(non_test_candidates) == 1:
            triage_status = "NON_TEST_STATIC_CANDIDATE_WITH_OTHER_CANDIDATES"
            next_step = "Compare non-test and remaining candidates; verify parameter and argument semantics before an adapter test."
        elif sample_incomplete_candidates:
            triage_status = "CALLSITE_EVIDENCE_INCOMPLETE"
            next_step = "Revisit detailed call-site evidence; do not infer test-only or runtime compatibility."
        elif test_only_candidates:
            triage_status = "TEST_OR_FIXTURE_EVIDENCE_ONLY"
            next_step = "Find a non-test call path; test usage alone is insufficient for adapter selection."
        else:
            triage_status = "LEXICAL_CANDIDATES_ONLY"
            next_step = "No adapter patch; require stronger source evidence first."

        families_out.append({
            "event_type": event_type,
            "builder_id": builder_id,
            "source_matrix_status": str(raw_family.get("status", "unknown")),
            "triage_status": triage_status,
            "candidate_count": len(candidates_out),
            "candidates_with_non_test_callsites": len(non_test_candidates),
            "candidates_test_or_fixture_only": len(test_only_candidates),
            "candidates_with_incomplete_evidence": len(sample_incomplete_candidates),
            "recommended_next_step": next_step,
            "candidates": candidates_out,
            "adapter_compatibility_verified": False,
            "runtime_invoked": False,
        })

    return {
        "report_type": "plan_v3_runtime_binding_triage_v1",
        "status": "PASS_STATIC_EVIDENCE_TRIAGED_WITH_ADAPTERS_OPEN",
        "ok": True,
        "development_root": str(root.resolve(strict=False)),
        "binding_matrix": str(matrix_path),
        "source_baseline_matches": True,
        "config_unchanged": True,
        "source_contents_repeated": False,
        "source_code_written_to_report": False,
        "secret_values_read_or_displayed": False,
        "application_modules_imported_or_executed": False,
        "runtime_compiler_called": False,
        "filtergraphs_generated": False,
        "media_probed": False,
        "render_authorized": False,
        "ready_for_render": False,
        "release_approved": False,
        "counts": counts,
        "event_families": families_out,
        "limitations": [
            "Non-test source call sites are static observations, not proof that the function is on an active production path.",
            "Call-edge resolution may be name-based; import binding and argument semantics are not proven.",
            "No adapter contract or runtime compatibility is verified by this triage report.",
            "The report prioritizes evidence for review; it does not invoke compiler modules or authorize rendering.",
        ],
    }


def _runtime_binding_triage(argv: list[str]) -> int:
    import argparse
    parser = argparse.ArgumentParser(
        prog="python bot.py plan-v3 binding-triage",
        description="Rank static binding evidence and distinguish non-test from test/fixture call sites; never invokes adapters.",
    )
    parser.add_argument("--matrix", help="optional binding-evidence JSON under the Plan V3 CLI reports directory")
    parser.add_argument("--output", help="optional output JSON path under the Plan V3 CLI reports directory")
    args = parser.parse_args(argv)
    matrix_path = _resolve_binding_matrix(args.matrix, root=ROOT, report_dir=REPORT_DIR)
    try:
        matrix = json.loads(matrix_path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise BridgeError("binding matrix could not be parsed: " + type(exc).__name__) from exc
    report = _triage_binding_matrix(matrix, matrix_path, root=ROOT)
    output_path = _output_path(args.output, root=ROOT, report_dir=REPORT_DIR) if args.output else _default_output("runtime_binding_triage", "review", REPORT_DIR)
    report["output"] = output_path
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    Path(output_path).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path = Path(output_path).with_suffix(".md")
    lines = [
        "# Plan V3 runtime binding triage (read-only)", "",
        f"Status: **{report['status']}**", f"Source matrix: `{matrix_path}`", "",
        "This report prioritizes serialized static evidence only. It does not prove call binding or semantic compatibility.", "",
        "## Summary", "",
    ]
    for key, value in report["counts"].items():
        lines.append(f"- {key.replace('_', ' ').capitalize()}: **{value}**")
    lines += ["", "## Event-family triage", "", "| Event | Triage | Candidates | Non-test candidates | Test-only candidates | Next step |", "|---|---|---:|---:|---:|---|"]
    for family in report["event_families"]:
        next_step = str(family["recommended_next_step"]).replace("|", "/")
        lines.append(f"| `{family['event_type']}` | `{family['triage_status']}` | {family['candidate_count']} | {family['candidates_with_non_test_callsites']} | {family['candidates_test_or_fixture_only']} | {next_step} |")
    lines += ["", "## Candidate details", ""]
    for family in report["event_families"]:
        lines += [f"### {family['event_type']} — {family['triage_status']}", ""]
        if not family["candidates"]:
            lines.append("No static candidate found.")
            lines.append("")
            continue
        lines += ["| Rank | Candidate | Signature names | Non-test calls (sample) | Test/fixture calls (sample) | Evidence class | Compatibility |", "|---:|---|---|---:|---:|---|---|"]
        for rank, candidate in enumerate(family["candidates"], 1):
            params = ", ".join(item["name"] for item in candidate["parameters"] if item["name"]) or "—"
            cand = f"`{candidate['relative_path']}:{candidate['line']} {candidate['symbol']}`"
            lines.append(f"| {rank} | {cand} | {params} | {candidate['non_test_callsite_sample_count']} | {candidate['test_or_fixture_callsite_sample_count']} | `{candidate['evidence_class']}` | `NOT_VERIFIED` |")
        lines.append("")
    lines += ["## Safety state", "", "- `runtime_compiler_called=false`", "- `render_authorized=false`", "- `ready_for_render=false`", "- `release_approved=false`", "", "## Limitations", ""]
    lines.extend(f"- {item}" for item in report["limitations"])
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
    print(json.dumps({"ok": True, "status": report["status"], "output": output_path,
                      "markdown_report": str(md_path), "counts": report["counts"],
                      "runtime_compiler_called": False, "render_authorized": False,
                      "ready_for_render": False, "release_approved": False}, indent=2, ensure_ascii=False))
    return 0



# PLAN_V3_RUNTIME_BINDING_DISPATCH_AUDIT_V1
# Exact-literal dispatch analysis. This is stricter than fuzzy candidate ranking:
# it looks for event/builder literals in dict dispatches, if/elif predicates, and match cases.
_EXPECTED_CONFIG_SHA256 = "1b7491511b94e6bed9decb2a10fac82b7c96dc93dd519ee5f929aefac1373037"
_DISPATCH_CONDITION_NAMES = frozenset({
    "event", "event_type", "eventtype", "effect", "effect_type", "effecttype",
    "kind", "type", "builder", "builder_id", "builderid", "transform", "operation", "name",
})


def _dispatch_literal_events(value: str) -> list[str]:
    """Return event families for exact EDL type or builder-ID literals only."""
    matches = []
    for event_type, (builder_id, _terms) in _EVENT_BUILDERS.items():
        if value == event_type or value == builder_id:
            matches.append(event_type)
    return matches


def _dispatch_target_name(node: ast.AST, imports: dict[str, str]) -> str | None:
    """Resolve a callable expression to safe identifier names only; never evaluate it."""
    if isinstance(node, ast.Call):
        return _dispatch_target_name(node.func, imports)
    if isinstance(node, ast.Name):
        return imports.get(node.id, node.id)
    if isinstance(node, ast.Attribute):
        base = _dispatch_target_name(node.value, imports)
        if not base:
            return None
        return base + "." + node.attr
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        if re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*", node.value):
            return imports.get(node.value.split(".", 1)[0], node.value.split(".", 1)[0]) + ("." + node.value.split(".", 1)[1] if "." in node.value else "")
    return None


def _dispatch_import_aliases(tree: ast.AST) -> dict[str, str]:
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for item in node.names:
                local = item.asname or item.name.split(".", 1)[0]
                bound = item.name if item.asname else item.name.split(".", 1)[0]
                aliases[local] = bound
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            for item in node.names:
                if item.name == "*":
                    continue
                local = item.asname or item.name
                aliases[local] = (module + "." + item.name).strip(".")
    return aliases


def _ast_identifiers(node: ast.AST) -> set[str]:
    return {item.id.casefold() for item in ast.walk(node) if isinstance(item, ast.Name)}


def _calls_in_branch(statements: list[ast.stmt], imports: dict[str, str]) -> list[dict]:
    calls: dict[tuple[str, int], dict] = {}
    class CallCollector(ast.NodeVisitor):
        def visit_FunctionDef(self, node):
            return
        def visit_AsyncFunctionDef(self, node):
            return
        def visit_ClassDef(self, node):
            return
        def visit_Lambda(self, node):
            return
        def visit_Call(self, node):
            target = _dispatch_target_name(node.func, imports)
            if target:
                calls[(target, int(getattr(node, "lineno", 0)))] = {
                    "target_symbol": target,
                    "line": int(getattr(node, "lineno", 0)),
                }
            self.generic_visit(node)
    collector = CallCollector()
    for statement in statements:
        collector.visit(statement)
    return sorted(calls.values(), key=lambda item: (item["line"], item["target_symbol"]))[:24]


def _case_literal_events(pattern: ast.pattern) -> list[str]:
    values = []
    for node in ast.walk(pattern):
        if isinstance(node, ast.MatchValue) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            values.extend(_dispatch_literal_events(node.value.value))
    return sorted(set(values))


def _scan_dispatch_sources(root: Path = ROOT, source_files: tuple[str, ...] = _COMPILER_SOURCE_FILES) -> dict:
    """Parse allowlisted application modules for exact dispatch evidence without importing them."""
    definitions: list[dict] = []
    dispatches: list[dict] = []
    inspected: list[str] = []
    missing: list[str] = []
    parse_errors: list[dict] = []
    before_hashes: dict[str, str] = {}
    after_hashes: dict[str, str] = {}

    for filename in source_files:
        path = (root / filename).resolve(strict=False)
        if not _inside(path, root):
            raise BridgeError("dispatch audit source path escaped the development root")
        if not path.is_file():
            missing.append(filename)
            continue
        rel = path.relative_to(root.resolve(strict=False)).as_posix()
        before_hashes[rel] = _sha256_file(path)
        inspected.append(rel)
        try:
            text = path.read_text(encoding="utf-8-sig")
            tree = ast.parse(text, filename=rel)
        except (SyntaxError, UnicodeError, OSError) as exc:
            parse_errors.append({"relative_path": rel, "error_type": type(exc).__name__, "line": int(getattr(exc, "lineno", 0) or 0)})
            continue
        imports = _dispatch_import_aliases(tree)

        # Index definitions and explicit dispatch-like mappings, retaining only identifiers/locations.
        scope: list[str] = []
        class SourceVisitor(ast.NodeVisitor):
            def _visit_scope(self, node, name):
                scope.append(name)
                for child in node.body:
                    self.visit(child)
                scope.pop()
            def visit_FunctionDef(self, node):
                args = node.args
                param_nodes = list(args.posonlyargs + args.args + args.kwonlyargs)
                if args.vararg is not None:
                    param_nodes.append(args.vararg)
                if args.kwarg is not None:
                    param_nodes.append(args.kwarg)
                params = [a.arg for a in param_nodes if a.arg not in {"self", "cls"}]
                qualname = ".".join(scope + [node.name])
                definitions.append({"module": rel, "symbol": node.name, "qualname": qualname,
                                    "line": int(node.lineno), "parameters": params[:32]})
                self._visit_scope(node, node.name)
            def visit_AsyncFunctionDef(self, node):
                self.visit_FunctionDef(node)
            def visit_ClassDef(self, node):
                self._visit_scope(node, node.name)
            def visit_Dict(self, node):
                owner = ".".join(scope) if scope else "<module>"
                for key, value in zip(node.keys, node.values):
                    if not isinstance(key, ast.Constant) or not isinstance(key.value, str):
                        continue
                    matched_events = _dispatch_literal_events(key.value)
                    if not matched_events:
                        continue
                    target = _dispatch_target_name(value, imports)
                    # Only record an explicit callable/name mapping. Data values such as numbers are not bindings.
                    if not target:
                        continue
                    for event_type in matched_events:
                        dispatches.append({
                            "event_type": event_type, "dispatch_kind": "dictionary_literal",
                            "relative_path": rel, "line": int(getattr(node, "lineno", 0)),
                            "owner": owner, "target_symbol": target,
                            "evidence": "EXACT_EVENT_OR_BUILDER_LITERAL_MAPS_TO_IDENTIFIER",
                        })
                self.generic_visit(node)
            def visit_If(self, node):
                identifiers = _ast_identifiers(node.test)
                values = [x.value for x in ast.walk(node.test) if isinstance(x, ast.Constant) and isinstance(x.value, str)]
                events = sorted({e for value in values for e in _dispatch_literal_events(value)})
                if events and identifiers.intersection(_DISPATCH_CONDITION_NAMES):
                    owner = ".".join(scope) if scope else "<module>"
                    calls = _calls_in_branch(node.body, imports)
                    for event_type in events:
                        dispatches.append({
                            "event_type": event_type, "dispatch_kind": "event_type_branch",
                            "relative_path": rel, "line": int(node.lineno), "owner": owner,
                            "target_symbol": None, "branch_calls": calls,
                            "evidence": "EXACT_EVENT_LITERAL_IN_TYPED_BRANCH_STATIC_ONLY",
                        })
                self.generic_visit(node)
            def visit_Match(self, node):
                subject_names = _ast_identifiers(node.subject)
                if subject_names.intersection(_DISPATCH_CONDITION_NAMES):
                    owner = ".".join(scope) if scope else "<module>"
                    for case in node.cases:
                        events = _case_literal_events(case.pattern)
                        if not events:
                            continue
                        calls = _calls_in_branch(case.body, imports)
                        for event_type in events:
                            dispatches.append({
                                "event_type": event_type, "dispatch_kind": "match_case",
                                "relative_path": rel, "line": int(getattr(case.pattern, "lineno", getattr(node, "lineno", 0))),
                                "owner": owner, "target_symbol": None, "branch_calls": calls,
                                "evidence": "EXACT_EVENT_LITERAL_IN_MATCH_CASE_STATIC_ONLY",
                            })
                self.generic_visit(node)
        SourceVisitor().visit(tree)

    for rel in inspected:
        path = root / Path(rel)
        try:
            after_hashes[rel] = _sha256_file(path)
        except OSError:
            after_hashes[rel] = "MISSING"
    stable = before_hashes == after_hashes

    # Resolve only exact identifier targets against parsed definitions; never infer semantic compatibility.
    definition_index: dict[tuple[str, str], list[dict]] = {}
    all_defs: dict[str, list[dict]] = {}
    for row in definitions:
        module_stem = Path(row["module"]).stem
        simple = row["symbol"]
        definition_index.setdefault((module_stem, simple), []).append(row)
        definition_index.setdefault((module_stem, row["qualname"]), []).append(row)
        all_defs.setdefault(simple, []).append(row)
        all_defs.setdefault(row["qualname"], []).append(row)
    for dispatch in dispatches:
        targets = []
        direct_target = dispatch.get("target_symbol")
        if direct_target:
            pieces = direct_target.split(".")
            lookups = []
            if len(pieces) >= 2:
                lookups.extend(definition_index.get((pieces[-2], pieces[-1]), []))
                lookups.extend(all_defs.get(direct_target, []))
            else:
                lookups.extend(all_defs.get(direct_target, []))
            dedup = {(d["module"], d["qualname"], d["line"]): d for d in lookups}
            targets = list(dedup.values())
        else:
            branch_calls = dispatch.get("branch_calls", [])
            for call in branch_calls:
                target = call.get("target_symbol", "")
                simple = target.split(".")[-1]
                matches = all_defs.get(simple, [])
                for d in matches:
                    targets.append(d)
            dedup = {(d["module"], d["qualname"], d["line"]): d for d in targets}
            targets = list(dedup.values())
        dispatch["candidate_definitions"] = [
            {"module": d["module"], "symbol": d["qualname"], "line": d["line"], "parameters": d["parameters"]}
            for d in sorted(targets, key=lambda x: (x["module"], x["line"], x["qualname"]))[:12]
        ]
        dispatch["candidate_definition_count"] = len(targets)
        dispatch["candidate_signature_compatibility_verified"] = False
        dispatch["adapter_compatibility_verified"] = False
    dispatches.sort(key=lambda r: (r["event_type"], r["relative_path"], r["line"], r["dispatch_kind"], str(r.get("target_symbol") or "")))
    definitions.sort(key=lambda r: (r["module"], r["line"], r["qualname"]))
    return {
        "modules_inspected": inspected, "modules_missing": missing,
        "parse_errors": parse_errors, "source_hashes_before": before_hashes,
        "source_hashes_after": after_hashes, "sources_unchanged_during_scan": stable,
        "definitions": definitions, "dispatch_sites": dispatches,
        "application_modules_imported_or_executed": False,
        "runtime_compiler_called": False, "filtergraphs_generated": False,
        "media_probed": False, "render_authorized": False,
        "ready_for_render": False, "release_approved": False,
    }


def _dispatch_audit_baseline(root: Path = ROOT, report_dir: Path = REPORT_DIR) -> dict:
    config_path = root / "config.json"
    config_hash = _sha256_file(config_path) if config_path.is_file() else None
    if config_hash != _EXPECTED_CONFIG_SHA256:
        raise BridgeError("config.json does not match the verified unchanged baseline")
    signature_path = _latest_signature_audit(report_dir=report_dir)
    try:
        signature = json.loads(signature_path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise BridgeError("signature audit could not be parsed: " + type(exc).__name__) from exc
    accepted = signature.get("status") in _BINDING_AUDIT_ALLOWED_STATUSES
    if (not accepted or signature.get("source_baseline_matches") is not True
            or signature.get("config_unchanged") is not True
            or str(Path(str(signature.get("development_root", ""))).resolve(strict=False)) != str(root.resolve(strict=False))
            or int(signature.get("source_files_verified", 0) or 0) < 50
            or int(signature.get("ast_modules_parsed", 0) or 0) < 1):
        raise BridgeError("latest signature audit is not a successful baseline for this development root")
    map_paths = sorted(report_dir.parent.glob("plan_v3_runtime_integration_map_*.json"), key=lambda x: (x.stat().st_mtime_ns, x.name), reverse=True)
    if not map_paths:
        raise BridgeError("successful read-only integration map is missing")
    try:
        source_map = json.loads(map_paths[0].read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise BridgeError("runtime integration map could not be parsed: " + type(exc).__name__) from exc
    if source_map.get("status") != "PASS_READ_ONLY_INTEGRATION_MAP" or str(Path(str(source_map.get("development_root", ""))).resolve(strict=False)) != str(root.resolve(strict=False)):
        raise BridgeError("runtime integration map is not a successful baseline for this development root")
    source_rows = source_map.get("source_files")
    if not isinstance(source_rows, list) or len(source_rows) < 50:
        raise BridgeError("runtime integration map has an incomplete source hash index")
    checked = 0
    allowed_drift = {"bot.py", "plan_v3_runtime_bridge.py"}
    for row in source_rows:
        if not isinstance(row, dict):
            continue
        rel = str(row.get("relative_path", ""))
        if not rel or rel.replace("\\", "/") in allowed_drift:
            continue
        rel_path = Path(rel.replace("\\", "/"))
        if rel_path.is_absolute() or ".." in rel_path.parts or re.match(r"^[A-Za-z]:", rel):
            raise BridgeError("runtime integration map contains an unsafe source path")
        path = (root / rel_path).resolve(strict=False)
        if not _inside(path, root) or not path.is_file() or _sha256_file(path) != str(row.get("sha256", "")).lower():
            raise BridgeError("mapped source drift detected; refresh the source audit before relying on dispatch results")
        checked += 1
    if checked < 50:
        raise BridgeError("too few mapped source files could be re-verified")
    return {"signature_audit": str(signature_path), "source_map": str(map_paths[0]),
            "source_files_verified": int(signature.get("source_files_verified", 0)),
            "definitions_indexed": int(signature.get("definitions_indexed", 0) or 0),
            "relevant_callsites_indexed": int(signature.get("relevant_callsites_indexed", 0) or 0),
            "config_sha256": config_hash, "mapped_source_files_reverified": checked}


def _binding_dispatch_report(root: Path = ROOT, report_dir: Path = REPORT_DIR) -> dict:
    baseline = _dispatch_audit_baseline(root=root, report_dir=report_dir)
    scan = _scan_dispatch_sources(root=root)
    grouped = {event: [] for event in _EVENT_BUILDERS}
    for site in scan["dispatch_sites"]:
        grouped.setdefault(site["event_type"], []).append(site)
    family_rows = []
    for event_type, (builder_id, _terms) in sorted(_EVENT_BUILDERS.items()):
        sites = grouped.get(event_type, [])
        exact_maps = [s for s in sites if s["dispatch_kind"] == "dictionary_literal"]
        branches = [s for s in sites if s["dispatch_kind"] in {"event_type_branch", "match_case"}]
        if len(exact_maps) > 1 or len(branches) > 1 or (exact_maps and branches):
            status = "MULTIPLE_EXPLICIT_STATIC_DISPATCHES_REQUIRE_DISAMBIGUATION"
            next_step = "Inspect each exact dispatch context and write a typed contract test before choosing any adapter."
        elif exact_maps:
            status = "EXPLICIT_STATIC_DICTIONARY_DISPATCH_REQUIRES_CONTRACT_TEST"
            next_step = "Verify target signature and argument semantics with isolated contract tests; static dictionary evidence is not compatibility proof."
        elif branches:
            status = "EXPLICIT_STATIC_BRANCH_DISPATCH_REQUIRES_CONTRACT_TEST"
            next_step = "Verify branch inputs, target signature and output semantics with isolated contract tests."
        else:
            status = "NO_EXACT_STATIC_DISPATCH_FOUND"
            next_step = "Do not guess from lexical similarity; inspect the subsystem and add an explicit adapter contract only when a true dispatch path is demonstrated."
        family_rows.append({"event_type": event_type, "builder_id": builder_id,
                            "status": status, "exact_dispatch_count": len(sites),
                            "dictionary_mapping_count": len(exact_maps), "branch_dispatch_count": len(branches),
                            "dispatch_sites": sites[:30], "next_step": next_step,
                            "signature_compatibility_verified": False, "adapter_compatibility_verified": False,
                            "adapter_test_authorized": False, "runtime_invocation_authorized": False})
    counts = {
        "event_families": len(family_rows),
        "families_with_exact_dispatch": sum(bool(r["exact_dispatch_count"]) for r in family_rows),
        "families_with_dictionary_dispatch": sum(bool(r["dictionary_mapping_count"]) for r in family_rows),
        "families_with_branch_dispatch": sum(bool(r["branch_dispatch_count"]) for r in family_rows),
        "families_without_exact_dispatch": sum(not r["exact_dispatch_count"] for r in family_rows),
        "exact_dispatch_sites": len(scan["dispatch_sites"]),
        "source_modules_inspected": len(scan["modules_inspected"]),
        "source_parse_errors": len(scan["parse_errors"]),
        "source_modules_missing_from_allowlist": len(scan["modules_missing"]),
    }
    stable = scan["sources_unchanged_during_scan"]
    errors = scan["parse_errors"]
    status = "PASS_STATIC_DISPATCH_AUDIT_WITH_ADAPTERS_OPEN"
    ok = True
    if errors:
        status = "HOLD_SOURCE_PARSE_ERRORS"
        ok = False
    elif not stable:
        status = "HOLD_SOURCE_CHANGED_DURING_SCAN"
        ok = False
    report = {
        "report_type": "plan_v3_runtime_binding_dispatch_audit_v1", "status": status, "ok": ok,
        "development_root": str(root.resolve(strict=False)), "baseline": baseline,
        "counts": counts, "event_families": family_rows,
        "modules_inspected": scan["modules_inspected"], "modules_missing": scan["modules_missing"],
        "parse_errors": errors, "source_unchanged_during_scan": stable,
        "application_modules_imported_or_executed": False, "runtime_compiler_called": False,
        "filtergraphs_generated": False, "media_probed": False, "render_authorized": False,
        "ready_for_render": False, "release_approved": False,
        "limitations": [
            "Only exact event-type or builder-ID literals in dictionary dispatches, event-type branches, and match cases are counted.",
            "An explicit static dispatch is not proof of runtime signature compatibility or correct argument semantics.",
            "All adapters remain unverified and no adapter is authorized for invocation.",
            "The scan records identifiers, signatures and line numbers only; source expressions and arbitrary string values are not copied into the report.",
            "No compiler or renderer modules were imported or executed; no filtergraphs, media probes, FFmpeg commands or output video were created.",
        ],
    }
    return report


def _runtime_binding_dispatch_audit(argv: list[str]) -> int:
    import argparse
    parser = argparse.ArgumentParser(
        prog="python bot.py plan-v3 binding-dispatch-audit",
        description="Audit exact EDL event/builder dispatch structures from Python AST without importing runtime modules.",
    )
    parser.add_argument("--output", help="optional output JSON path under the Plan V3 CLI reports directory")
    args = parser.parse_args(argv)
    report = _binding_dispatch_report(root=ROOT, report_dir=REPORT_DIR)
    output_path = _output_path(args.output, root=ROOT, report_dir=REPORT_DIR) if args.output else _default_output("runtime_binding_dispatch_audit", "dispatch", REPORT_DIR)
    report["output"] = output_path
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    Path(output_path).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path = Path(output_path).with_suffix(".md")
    lines = [
        "# Plan V3 exact dispatch audit (read-only)", "", f"Status: **{report['status']}**", "",
        f"- Event families: {report['counts']['event_families']}",
        f"- Families with exact static dispatch: {report['counts']['families_with_exact_dispatch']}",
        f"- Exact dispatch sites: {report['counts']['exact_dispatch_sites']}",
        f"- Source modules inspected: {report['counts']['source_modules_inspected']}",
        f"- Parse errors: {report['counts']['source_parse_errors']}",
        f"- Config hash matches known baseline: {report['baseline']['config_sha256'] == _EXPECTED_CONFIG_SHA256}",
        "", "## Event-family results", "", "| Event | Status | Exact dispatch sites | Dictionary maps | Branch/match sites | Next step |", "|---|---|---:|---:|---:|---|",
    ]
    for family in report["event_families"]:
        lines.append(f"| `{family['event_type']}` | `{family['status']}` | {family['exact_dispatch_count']} | {family['dictionary_mapping_count']} | {family['branch_dispatch_count']} | {family['next_step']} |")
    lines += ["", "## Safety state", "", "- `application_modules_imported_or_executed=false`", "- `runtime_compiler_called=false`", "- `filtergraphs_generated=false`", "- `media_probed=false`", "- `render_authorized=false`", "- `ready_for_render=false`", "- `release_approved=false`", "", "## Limitations", ""]
    lines.extend(f"- {item}" for item in report["limitations"])
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
    print(json.dumps({"ok": report["ok"], "status": report["status"], "output": output_path,
                      "markdown_report": str(md_path), "counts": report["counts"],
                      "runtime_compiler_called": False, "render_authorized": False,
                      "ready_for_render": False, "release_approved": False}, indent=2, ensure_ascii=False))
    return 0 if report["ok"] else 2

def _runtime_adapter_contract(argv: list[str]) -> int:
    """Generate a static Plan V3-to-legacy consumer contract matrix; never invokes consumers."""
    import argparse

    parser = argparse.ArgumentParser(
        prog="python bot.py plan-v3 runtime-adapter-contract",
        description="Inspect existing consumer signatures and emit non-executable adapter candidates.",
    )
    parser.add_argument("--edl", help="optional EDL JSON under the project for a descriptor-only preview")
    parser.add_argument("--identity-single-source-output", action="store_true",
                        help="caller asserts a short output timeline is identical to the single-source EDL timeline; not independently verified")
    parser.add_argument("--output", help="optional JSON report path under Plan V3 CLI reports")
    args = parser.parse_args(argv)
    if args.identity_single_source_output and not args.edl:
        raise BridgeError("--identity-single-source-output requires --edl")
    edl_path = _input_path(args.edl, root=ROOT, sidecar_root=SIDECAR_ROOT) if args.edl else None
    output_path = _output_path(args.output, root=ROOT, report_dir=REPORT_DIR) if args.output else _default_output(
        "runtime_adapter_contract", "edl" if edl_path else "matrix", REPORT_DIR)
    adapter_path = (ROOT / "work" / "experiments" / "plan_v3_editing_director" / "tools" / "runtime_adapter_contract.py").resolve(strict=False)
    if not _inside(adapter_path, ROOT) or not adapter_path.is_file():
        raise BridgeError("Plan V3 runtime adapter contract tool is missing or outside the development project")
    command_args = [sys.executable, str(adapter_path), "--root", str(ROOT), "--output", output_path]
    if edl_path:
        command_args.extend(["--edl", edl_path])
    if args.identity_single_source_output:
        command_args.append("--identity-single-source-output")
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    completed = subprocess.run(command_args, cwd=str(ROOT), env=env, check=False)
    return int(completed.returncode)


def _runtime_adapter_consumer_test(argv: list[str]) -> int:
    """Run two real consumer functions only in a synthetic, fully mocked process harness."""
    import argparse

    parser = argparse.ArgumentParser(
        prog="python plan_v3_runtime_bridge.py runtime-adapter-consumer-test",
        description="Synthetic shake/SFX consumer contract test; mocks all subprocess boundaries.",
    )
    parser.add_argument("--output", help="optional report path under Plan V3 CLI reports")
    args = parser.parse_args(argv)
    output_path = _output_path(args.output, root=ROOT, report_dir=REPORT_DIR) if args.output else _default_output(
        "runtime_adapter_consumer_test", "synthetic", REPORT_DIR)
    tool_path = (ROOT / "work" / "experiments" / "plan_v3_editing_director" / "tools" / "runtime_adapter_consumer_test.py").resolve(strict=False)
    if not _inside(tool_path, ROOT) or not tool_path.is_file():
        raise BridgeError("Plan V3 runtime adapter consumer test tool is missing or outside the development project")
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    command_args = [sys.executable, str(tool_path), "--root", str(ROOT), "--output", output_path]
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    completed = subprocess.run(command_args, cwd=str(ROOT), env=env, check=False)
    return int(completed.returncode)


def _self_check() -> int:
    checks = [
        ("validate-edl", ["spec/edl_example_short.json"]),
        ("author-edl", ["examples/example_beats_short.json"]),
        ("flow-check", ["examples/example_assembly_long.json", "--format", "long"]),
        ("validate-facts", ["examples/example_facts.json"]),
        ("validate-spine", ["examples/example_spine.json", "examples/example_facts.json", "--assembly", "examples/example_assembly_long.json", "--format", "long"]),
        ("build-fallback", ["examples/example_facts.json"]),
        ("style-distance", ["examples/example_metrics_short.json", "spec/recipes/short_edit_fast.json"]),
    ]
    outcomes = []
    for command, args in checks:
        print(f"=== Plan V3 bridge smoke: {command} ===", flush=True)
        try:
            code = _invoke(command, args)
        except BridgeError as exc:
            print(json.dumps({"command": command, "ok": False, "error": str(exc)}))
            return 2
        outcomes.append({"command": command, "exit_code": code, "ok": code == 0})
        if code:
            print(json.dumps({"ok": False, "checks": outcomes}, indent=2))
            return code
    print(json.dumps({"ok": True, "checks": outcomes,
                      "runtime_rendered": False, "media_probed": False,
                      "network_used": False}, indent=2))
    return 0


# PLAN_V3_PRODUCER_CONTRACT_DRY_RUN_V1 BEGIN
_PRODUCER_CONTRACT_GATE_SHA256 = "cb89d5e1314fd7894443f341049a52ebda43325b28dc50dfd9f4add054b8ef60"


def _producer_contract_dry_run(argv: list[str], root: Path = ROOT,
                               report_dir: Path = REPORT_DIR,
                               sidecar_root: Path = SIDECAR_ROOT) -> int:
    """Validate saved, family-preserving producer envelopes without runtime dispatch."""
    import argparse
    import importlib.util

    parser = argparse.ArgumentParser(
        prog="python bot.py plan-v3 producer-contract-dry-run",
        description="Validate a saved event-envelope JSON against the fail-closed producer contract; no media or renderer is invoked.",
    )
    parser.add_argument("--events", required=True, help="JSON array of canonical events or an object containing an events array")
    parser.add_argument("--output", help="optional report JSON path under Plan V3 CLI reports")
    args = parser.parse_args(argv)

    if args.output:
        output_path = _output_path(args.output, root=root, report_dir=report_dir)
    else:
        output_path = _default_output("producer_contract", "dry_run", report_dir=report_dir)
    output = Path(output_path).resolve(strict=False)
    markdown_output = output.with_suffix(".md")

    def write_report(report: dict, code: int) -> int:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        rows = report.get("normalized_events", [])
        md = [
            "# Plan V3 Producer Contract Dry Run", "",
            f"Status: **{report.get('status')}**", "",
            "This command validates a saved event envelope only. It does not invoke application consumers, the compiler, FFmpeg/FFprobe, or a render pipeline.", "",
            f"- Input events: {report.get('input_event_count', 0)}",
            f"- Normalized synthetic consumer rows: {len(rows) if isinstance(rows, list) else 0}",
            f"- Blocker: `{report.get('blocker_code') or 'none'}`",
            f"- Runtime mappings verified: `{report.get('runtime_mappings_verified', 0)}`",
            f"- Adapter wired: `{str(report.get('adapter_wired', False)).lower()}`",
            f"- Render authorized: `{str(report.get('render_authorized', False)).lower()}`",
            f"- Release approved: `{str(report.get('release_approved', False)).lower()}`", "",
            "## Decision", "",
            str(report.get("decision", "No runtime mapping is established by this dry run.")), "",
        ]
        if rows:
            md.extend(["## Normalized consumer rows", "", "| Event ID | Family | Type | Time (seconds) | Reason |", "|---|---|---|---:|---|"])
            for item in rows:
                consumer = item.get("consumer_row", {}) if isinstance(item, dict) else {}
                interval = item.get("producer_interval_seconds", {}) if isinstance(item, dict) else {}
                safe = lambda value: str(value).replace("|", "\\|").replace("\n", " ")
                md.append(f"| {safe(item.get('event_id',''))} | {safe(item.get('family',''))} | {safe(consumer.get('type',''))} | {consumer.get('time','')} | {safe(consumer.get('reason',''))} |")
        md.extend(["", "## Safety", "", "- `runtime_mappings_verified=0`", "- `adapter_wired=false`", "- `render_authorized=false`", "- `release_approved=false`", ""])
        markdown_output.write_text("\n".join(md), encoding="utf-8")
        print(json.dumps({
            "ok": bool(report.get("ok")), "status": report.get("status"),
            "output_json": str(output), "output_markdown": str(markdown_output),
            "counts": report.get("counts", {}), "blocker_code": report.get("blocker_code"),
            "runtime_mappings_verified": 0, "adapter_wired": False,
            "render_authorized": False, "release_approved": False,
        }, ensure_ascii=False, indent=2))
        return code

    report = {
        "report_type": "plan_v3_producer_contract_dry_run_v1",
        "status": "HOLD_PRODUCER_CONTRACT", "ok": False,
        "input_path": None, "input_sha256": None,
        "config_sha256": None, "input_event_count": 0,
        "normalized_events": [], "blocker_code": None, "error": None,
        "contract_matrix": None,
        "counts": {"input_events": 0, "accepted_events": 0, "blocked_events": 0},
        "source_producer_compatibility_verified": False,
        "explicit_dispatch_verified": False, "adapter_wired": False,
        "runtime_mappings_verified": 0, "render_authorized": False,
        "ready_for_render": False, "release_approved": False,
        "decision": "Saved-envelope validation only; production producer compatibility and runtime dispatch remain unverified.",
    }
    exit_code = 2
    input_path = None
    input_hash_before = None
    config_path = (Path(root) / "config.json").resolve(strict=False)
    config_hash_before = None
    try:
        input_path = Path(_input_path(args.events, root=root, sidecar_root=sidecar_root)).resolve(strict=True)
        if not _inside(input_path, Path(root)):
            raise BridgeError("events JSON must remain under the development project root")
        report["input_path"] = str(input_path)
        input_hash_before = _sha256_file(input_path)
        report["input_sha256"] = input_hash_before

        if not config_path.is_file() or not _inside(config_path, Path(root)):
            raise BridgeError("development config.json is missing or outside the project root")
        config_hash_before = _sha256_file(config_path)
        report["config_sha256"] = config_hash_before
        if config_hash_before != _EXPECTED_CONFIG_SHA256:
            report["blocker_code"] = "config_sha256_mismatch"
            raise BridgeError("config.json SHA-256 does not match the required baseline")
        config = json.loads(config_path.read_text(encoding="utf-8-sig"))
        if config.get("upload") is not False or config.get("plan_v2_render_gate_enabled") is not False:
            report["blocker_code"] = "required_safety_flags_not_disabled"
            raise BridgeError("upload and Plan V2 render gate must both be false")

        gate_path = (Path(sidecar_root) / "tools" / "producer_contract_gate.py").resolve(strict=True)
        if not _inside(gate_path, Path(sidecar_root)) or not gate_path.is_file():
            report["blocker_code"] = "producer_contract_gate_path_invalid"
            raise BridgeError("producer contract gate is missing or outside the Plan V3 package")
        gate_hash = _sha256_file(gate_path)
        if gate_hash != _PRODUCER_CONTRACT_GATE_SHA256:
            report["blocker_code"] = "producer_contract_gate_sha256_mismatch"
            raise BridgeError("producer contract gate SHA-256 does not match the reviewed version")
        spec = importlib.util.spec_from_file_location("_plan_v3_producer_contract_gate", str(gate_path))
        if spec is None or spec.loader is None:
            report["blocker_code"] = "producer_contract_gate_load_failed"
            raise BridgeError("producer contract gate could not be loaded")
        gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gate)

        payload = json.loads(input_path.read_text(encoding="utf-8-sig"))
        events = payload.get("events") if isinstance(payload, dict) else payload
        if not isinstance(events, list):
            report["blocker_code"] = "events_must_be_array"
            raise BridgeError("events input must be a JSON array or an object with an events array")
        report["input_event_count"] = len(events)
        report["counts"]["input_events"] = len(events)
        report["contract_matrix"] = gate.build_contract_matrix()
        try:
            normalized = gate.normalize_batch(events)
        except gate.ContractBlocked as exc:
            report["blocker_code"] = str(getattr(exc, "code", "producer_contract_blocked"))
            report["error"] = str(exc)[:500]
            report["counts"]["blocked_events"] = len(events)
            report["decision"] = "HOLD: one or more event envelopes failed the producer contract; no partial normalization was emitted."
        else:
            report["normalized_events"] = normalized
            report["counts"]["accepted_events"] = len(normalized)
            report["status"] = "PASS_PRODUCER_CONTRACT_DRY_RUN_WITH_RUNTIME_WIRING_HELD"
            report["ok"] = True
            report["decision"] = "PASS: every input event matched a supported synthetic contract. This still does not prove source producer compatibility or runtime dispatch."
            exit_code = 0

        if _sha256_file(input_path) != input_hash_before:
            report["status"] = "HOLD_INPUT_CHANGED_DURING_DRY_RUN"
            report["ok"] = False
            report["blocker_code"] = "input_changed_during_dry_run"
            report["error"] = "events JSON changed while being read"
            report["normalized_events"] = []
            report["counts"]["accepted_events"] = 0
            exit_code = 2
        if _sha256_file(config_path) != config_hash_before:
            report["status"] = "HOLD_CONFIG_CHANGED_DURING_DRY_RUN"
            report["ok"] = False
            report["blocker_code"] = "config_changed_during_dry_run"
            report["error"] = "config.json changed while the dry run was running"
            report["normalized_events"] = []
            report["counts"]["accepted_events"] = 0
            exit_code = 2
    except (BridgeError, OSError, UnicodeError, json.JSONDecodeError) as exc:
        if not report.get("blocker_code"):
            report["blocker_code"] = type(exc).__name__.lower()
        report["error"] = str(exc)[:500]
        report["ok"] = False
        report["status"] = "HOLD_PRODUCER_CONTRACT"
        report["normalized_events"] = []
        report["counts"]["accepted_events"] = 0
        exit_code = 2
    return write_report(report, exit_code)
# PLAN_V3_PRODUCER_CONTRACT_DRY_RUN_V1 END



def run_cli(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in {"-h", "--help", "help"}:
        print("""Plan V3 offline CLI bridge (does not render or modify bot configuration)
Usage: python bot.py plan-v3 <command> [JSON inputs/options]
Commands: status, self-check, preflight, compiler-dry-run, binding-audit, binding-triage, binding-dispatch-audit, runtime-adapter-contract, runtime-adapter-consumer-test, producer-contract-dry-run, validate-edl, normalize-edl, author-edl,
          flow-check, style-distance, validate-facts, validate-spine, build-fallback
Inputs must be JSON files under the project tree. Generated JSON outputs are
restricted to work/experiments/plan_v3_editing_director/reports/cli_outputs.
The bridge-only preflight aggregates facts/spine/flow/EDL/style checks but never authorizes rendering.
compiler-dry-run emits a non-executable EDL boundary manifest with static compiler symbol candidates only.
binding-audit joins an existing read-only signature audit to event candidates; it never verifies semantic adapter compatibility.
binding-triage separates non-test from test/fixture call-site evidence and prioritizes review; it never marks adapters verified.
binding-dispatch-audit looks for exact event/builder literals in dispatch dictionaries/branches/match cases; it still does not verify adapter compatibility.
runtime-adapter-consumer-test calls only edit_compiler.overlay_events and shorts_effects.apply_sfx_mix against synthetic files while subprocess boundaries are mocked; it never launches FFmpeg/FFprobe or touches real media. Timeline identity remains open.
producer-contract-dry-run validates a saved canonical event-envelope JSON using the family-preserving producer gate; it does not invoke consumers, subprocesses, or rendering.
No normal render-pipeline hook is exposed.
""")
        return 0

    command = args.pop(0)
    if command == "status":
        available = CLI_PATH.is_file()
        result = {
            "ok": available,
            "bridge": "plan_v3_runtime_bridge",
            "sidecar_cli_present": available,
            "sidecar_cli": str(CLI_PATH),
            "safe_commands": sorted(SAFE_COMMANDS),
            "bridge_commands": ["preflight", "compiler-dry-run", "binding-audit", "binding-triage", "binding-dispatch-audit", "runtime-adapter-contract", "runtime-adapter-consumer-test", "producer-contract-dry-run"],
            "normal_run_path_modified": False,
            "render_gate_changed": False,
        }
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0 if available else 2
    if command == "self-check":
        return _self_check()
    if command == "preflight":
        try:
            return _preflight(args)
        except BridgeError as exc:
            print(json.dumps({"ok": False, "status": "HOLD_METADATA_CONTRACTS", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
            return 2
    if command == "binding-audit":
        try:
            return _runtime_binding_audit(args)
        except BridgeError as exc:
            print(json.dumps({"ok": False, "status": "HOLD_BINDING_AUDIT", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
            return 2
    if command == "binding-triage":
        try:
            return _runtime_binding_triage(args)
        except BridgeError as exc:
            print(json.dumps({"ok": False, "status": "HOLD_BINDING_TRIAGE", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
            return 2
    if command == "binding-dispatch-audit":
        try:
            return _runtime_binding_dispatch_audit(args)
        except BridgeError as exc:
            print(json.dumps({"ok": False, "status": "HOLD_BINDING_DISPATCH_AUDIT", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
            return 2
    if command == "compiler-dry-run":
        try:
            return _compiler_dry_run(args)
        except BridgeError as exc:
            print(json.dumps({"ok": False, "status": "HOLD_COMPILER_BOUNDARY", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
            return 2
    if command == "runtime-adapter-contract":
        try:
            return _runtime_adapter_contract(args)
        except BridgeError as exc:
            print(json.dumps({"ok": False, "status": "HOLD_RUNTIME_ADAPTER_CONTRACT", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
            return 2
    if command == "runtime-adapter-consumer-test":
        try:
            return _runtime_adapter_consumer_test(args)
        except BridgeError as exc:
            print(json.dumps({"ok": False, "status": "HOLD_RUNTIME_ADAPTER_CONSUMER_TEST", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
            return 2
    # PLAN_V3_PRODUCER_CONTRACT_DRY_RUN_V1 DISPATCH
    if command == "producer-contract-dry-run":
        try:
            return _producer_contract_dry_run(args)
        except BridgeError as exc:
            print(json.dumps({"ok": False, "status": "HOLD_PRODUCER_CONTRACT", "error": str(exc),
                              "runtime_mappings_verified": 0, "adapter_wired": False,
                              "render_authorized": False, "release_approved": False}, ensure_ascii=False), file=sys.stderr)
            return 2

    if command not in SAFE_COMMANDS:
        print(f"Unsupported Plan V3 command: {command}. Run 'python bot.py plan-v3 help'.", file=sys.stderr)
        return 2
    try:
        return _invoke(command, args)
    except BridgeError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(run_cli())
