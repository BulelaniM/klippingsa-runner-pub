from __future__ import annotations

import json
import py_compile
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

EXPECTED_ROOT = "sa_viral_bot_dev_planv2_gate_20261014_172223"
PATCH_MARKER = "# SA_SHORTS_ZOOMPAN_BATCH_V1"
TEST_FILE_NAME = "test_edit_compiler_batched_zoompan.py"

HELPER_CODE = r'''# SA_SHORTS_ZOOMPAN_BATCH_V1

def _build_batched_short_zoompan_filter(events, width, height, fps=30):
    """Build one time-aware zoompan stage for many short-form push/punch events.

    Returns None for unsupported or malformed inputs so callers retain the
    established per-event filter path. Event timing is evaluated against the
    source timestamps (`in_time`) and one output frame is emitted per input frame.
    """
    if not isinstance(events, (list, tuple)) or not events:
        return None
    try:
        width, height, fps = int(width), int(height), int(fps)
    except (TypeError, ValueError, OverflowError):
        return None
    if width <= 0 or height <= 0 or fps <= 0:
        return None

    factors = []
    for event in events:
        if not isinstance(event, dict):
            return None
        transform = event.get("transform")
        if transform not in {"push", "punch_in"}:
            return None
        try:
            start = float(event.get("start"))
            end = float(event.get("end"))
            intensity = max(1, min(3, int(event.get("intensity", 1) or 1)))
        except (TypeError, ValueError, OverflowError):
            return None
        if not (math.isfinite(start) and math.isfinite(end) and 0 <= start < end):
            return None

        base_zoom = 1.055 if transform == "push" else 1.08
        zoom = base_zoom + (intensity - 1) * 0.008
        factors.append(
            f"if(between(in_time,{start:.4f},{end:.4f}),{zoom:.6f},1)"
        )

    if not factors:
        return None

    # Multiplication preserves the original chain's cumulative zoom when event
    # intervals overlap, bounded to prevent unexpectedly extreme crops.
    zoom_expr = "min(1.35,max(1.0," + "*".join(factors) + "))"
    return (
        "zoompan=z='" + zoom_expr + "'"
        ":x='iw/2-(iw/zoom/2)'"
        ":y='ih/2-(ih/zoom/2)'"
        f":d=1:s={width}x{height}:fps={fps}"
    )
'''

OLD_GRAPH_ANCHOR = '''            graph_parts = []; current = "0:v"
            for ix, event in enumerate(prepared, 1):
                out_label = f"v{ix}"
'''

NEW_GRAPH_START = '''            graph_parts = []; current = "0:v"
            # Many short-form push/punch events used to create independent
            # split -> full-frame scale -> crop -> overlay chains, each run for
            # the entire output even though its overlay was timeline-enabled.
            # Consolidate only this known-safe subset into one time-aware zoompan.
            # Flash and PNG graphics stay as distinct, reviewable graph stages.
            short_zoom_events = [
                event for event in prepared
                if event.get("transform") in {"push", "punch_in"}
            ]
            unsupported_batch_transforms = [
                event for event in prepared
                if event.get("transform")
                and event.get("transform") not in {"push", "punch_in", "flash"}
            ]
            batched_transform_ids = set()
            if kind == "short" and len(short_zoom_events) >= 4 and not unsupported_batch_transforms:
                batched_filter = _build_batched_short_zoompan_filter(
                    short_zoom_events, fw, fh, fps=30
                )
                if batched_filter:
                    graph_parts.append(f"[0:v]{batched_filter}[vbatched_zoom]")
                    current = "vbatched_zoom"
                    batched_transform_ids = {id(event) for event in short_zoom_events}

            for ix, event in enumerate(prepared, 1):
                if id(event) in batched_transform_ids:
                    continue
                out_label = f"v{ix}"
'''

TEST_CONTENT = r'''from __future__ import annotations

import edit_compiler


def _events():
    return [
        {"transform": "push", "start": 0.0, "end": 1.5, "intensity": 1},
        {"transform": "punch_in", "start": 1.5, "end": 2.7, "intensity": 2},
        {"transform": "push", "start": 3.0, "end": 4.5, "intensity": 1},
        {"transform": "punch_in", "start": 4.5, "end": 5.5, "intensity": 3},
        {"transform": "push", "start": 6.0, "end": 7.0, "intensity": 1},
    ]


def test_batched_short_zoompan_contains_all_timed_events_and_one_stage():
    graph_filter = edit_compiler._build_batched_short_zoompan_filter(
        _events(), 1080, 1920, fps=30
    )
    assert graph_filter is not None
    assert graph_filter.startswith("zoompan=z='min(1.35,max(1.0,")
    assert graph_filter.count("if(between(in_time,") == 5
    assert "between(in_time,0.0000,1.5000),1.055000,1" in graph_filter
    assert "between(in_time,1.5000,2.7000),1.088000,1" in graph_filter
    assert "between(in_time,4.5000,5.5000),1.096000,1" in graph_filter
    assert ":d=1:s=1080x1920:fps=30" in graph_filter
    assert "split=2" not in graph_filter
    assert "overlay=" not in graph_filter


def test_batched_short_zoompan_preserves_cumulative_zoom_for_overlaps():
    events = [
        {"transform": "push", "start": 1, "end": 3, "intensity": 1},
        {"transform": "punch_in", "start": 2, "end": 4, "intensity": 1},
        {"transform": "push", "start": 4, "end": 5, "intensity": 1},
        {"transform": "punch_in", "start": 5, "end": 6, "intensity": 1},
    ]
    graph_filter = edit_compiler._build_batched_short_zoompan_filter(events, 720, 1280)
    assert graph_filter is not None
    assert graph_filter.count("if(between(in_time,") == 4
    assert "*" in graph_filter
    assert "min(1.35,max(1.0," in graph_filter


def test_batched_short_zoompan_fails_closed_for_unsupported_transform():
    events = _events()
    events[0] = {**events[0], "transform": "shake"}
    assert edit_compiler._build_batched_short_zoompan_filter(events, 1080, 1920) is None


def test_batched_short_zoompan_fails_closed_for_bad_timing_or_dimensions():
    events = _events()
    events[0] = {**events[0], "end": 0.0}
    assert edit_compiler._build_batched_short_zoompan_filter(events, 1080, 1920) is None
    assert edit_compiler._build_batched_short_zoompan_filter(_events(), 0, 1920) is None
    assert edit_compiler._build_batched_short_zoompan_filter(_events(), 1080, 1920, fps=0) is None
'''


def main() -> int:
    root = Path.cwd().resolve()
    if root.name.lower() != EXPECTED_ROOT.lower():
        print(f"STOP: run this from the isolated development copy ({EXPECTED_ROOT}).")
        print(f"Current directory: {root}")
        return 2

    config_path = root / "config.json"
    compiler_path = root / "edit_compiler.py"
    test_path = root / TEST_FILE_NAME
    required_tests = [root / "test_edit_compiler_timeout.py", root / "test_edit_director.py"]
    for path in (config_path, compiler_path, *required_tests):
        if not path.is_file():
            print(f"STOP: required file not found: {path}")
            return 2
    if test_path.exists():
        print(f"STOP: refusing to overwrite existing test file: {test_path}")
        return 2

    config = json.loads(config_path.read_text(encoding="utf-8"))
    if config.get("upload", False) is not False:
        print("STOP: development config must keep upload=false.")
        return 2
    if config.get("plan_v2_render_gate_enabled", False) is not False:
        print("STOP: persistent Plan V2 gate must remain disabled.")
        return 2

    source = compiler_path.read_text(encoding="utf-8")
    if PATCH_MARKER in source:
        print("STOP: zoompan batch marker already present; inspect rather than reapply.")
        return 2
    if source.count("def overlay_events(") != 1:
        print("STOP: expected exactly one overlay_events() definition.")
        return 2
    if source.count(OLD_GRAPH_ANCHOR) != 1:
        print("STOP: exact graph-construction anchor did not match current source.")
        print("No files changed.")
        return 2

    backup_dir = root / "work" / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup_path = backup_dir / f"edit_compiler.py.backup_zoompan_batch_{stamp}"
    shutil.copy2(compiler_path, backup_path)

    compiler_changed = False
    test_created = False
    try:
        source = source.replace(
            "def overlay_events(", HELPER_CODE.lstrip() + "\n\ndef overlay_events(", 1
        )
        # Replace the original three-line graph-loop preamble with the guarded
        # batching stage and a skip for only those events included in that stage.
        if source.count(OLD_GRAPH_ANCHOR) != 1:
            raise RuntimeError("Graph anchor count changed during patch preparation.")
        source = source.replace(OLD_GRAPH_ANCHOR, NEW_GRAPH_START, 1)
        compiler_path.write_text(source, encoding="utf-8")
        compiler_changed = True
        test_path.write_text(TEST_CONTENT.strip() + "\n", encoding="utf-8")
        test_created = True

        py_compile.compile(str(compiler_path), doraise=True)
        py_compile.compile(str(test_path), doraise=True)

        print("=== Focused tests (unit tests only; no media rendered) ===")
        command = [
            sys.executable, "-m", "pytest", "-q",
            TEST_FILE_NAME, "test_edit_compiler_timeout.py", "test_edit_director.py",
        ]
        result = subprocess.run(command, cwd=str(root), check=False)
        if result.returncode != 0:
            raise RuntimeError(f"Focused tests failed with exit code {result.returncode}.")

        final_config = json.loads(config_path.read_text(encoding="utf-8"))
        if final_config.get("upload", False) is not False:
            raise RuntimeError("Upload flag changed unexpectedly.")
        if final_config.get("plan_v2_render_gate_enabled", False) is not False:
            raise RuntimeError("Persistent Plan V2 gate changed unexpectedly.")

        print("\nPASS: batched zoompan filter patch compiled and focused tests passed.")
        print("Backup:", backup_path)
        print("Patch scope: edit_compiler.py plus new unit test file.")
        print("Uploads remain disabled; persistent Plan V2 gate remains disabled.")
        print("No FFmpeg render, upload, or publishing operation was invoked.")
        return 0
    except Exception as exc:
        if compiler_changed:
            shutil.copy2(backup_path, compiler_path)
        if test_created and test_path.exists():
            test_path.unlink()
        print("\nPATCH NOT ACCEPTED:", type(exc).__name__ + ":", str(exc))
        print("The original edit_compiler.py was restored; the new test was removed.")
        print("Backup retained:", backup_path)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
