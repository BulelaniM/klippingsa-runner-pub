from __future__ import annotations

import json
import py_compile
import shutil
import subprocess
import sys
import tempfile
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



def _smoke_find_tool(name: str, root: Path) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    names = (name, name + ".exe")
    roots = [
        root / "bin", root / "tools", root / "vendor",
        Path(r"C:\\ffmpeg\\bin"), Path(r"C:\\Program Files\\ffmpeg\\bin"),
    ]
    for folder in roots:
        for tool_name in names:
            candidate = folder / tool_name
            if candidate.is_file():
                return str(candidate)
    if name == "ffmpeg":
        try:
            import imageio_ffmpeg
            candidate = imageio_ffmpeg.get_ffmpeg_exe()
            if candidate and Path(candidate).is_file():
                return candidate
        except Exception:
            pass
    return None


def _smoke_run(command, label: str, timeout: int = 45):
    result = subprocess.run(
        command, capture_output=True, text=True, timeout=timeout, check=False
    )
    if result.returncode:
        raise RuntimeError(
            f"{label} failed (exit {result.returncode}):\\n"
            f"{(result.stderr or result.stdout or '')[-5000:]}"
        )
    return result


def _smoke_frame_bytes(ffmpeg: str, path: Path, frame_index: int) -> bytes:
    # FFmpeg 9 removed the legacy -vsync option. Use its replacement, -fps_mode.
    selection = f"select=eq(n\\,{frame_index})"
    result = subprocess.run(
        [
            ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error",
            "-i", str(path), "-map", "0:v:0", "-vf", selection,
            "-fps_mode", "passthrough", "-frames:v", "1",
            "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
        ],
        capture_output=True, timeout=30, check=False,
    )
    if result.returncode or not result.stdout:
        detail = result.stderr.decode(errors="replace")[-1800:]
        raise RuntimeError(f"Could not sample frame {frame_index}: {detail}")
    return result.stdout


def _smoke_mean_abs_diff(a: bytes, b: bytes) -> float:
    if len(a) != len(b) or not a:
        raise RuntimeError("Sampled frame byte lengths differ or are empty.")
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def _run_zoompan_ffmpeg_smoke(root: Path) -> None:
    import edit_compiler

    ffmpeg = _smoke_find_tool("ffmpeg", root)
    ffprobe = _smoke_find_tool("ffprobe", root)
    if not ffmpeg and ffprobe:
        sibling = Path(ffprobe).with_name("ffmpeg.exe")
        if sibling.is_file():
            ffmpeg = str(sibling)
    if not ffprobe and ffmpeg:
        sibling = Path(ffmpeg).with_name("ffprobe.exe")
        if sibling.is_file():
            ffprobe = str(sibling)
    if not ffmpeg or not ffprobe:
        raise RuntimeError(
            "Could not locate both FFmpeg and FFprobe for the synthetic smoke test. "
            f"ffmpeg={ffmpeg!r}, ffprobe={ffprobe!r}"
        )

    events = [
        {"transform": "push", "start": 0.2, "end": 0.7, "intensity": 1},
        {"transform": "punch_in", "start": 0.8, "end": 1.2, "intensity": 2},
        {"transform": "push", "start": 1.5, "end": 2.0, "intensity": 1},
        {"transform": "punch_in", "start": 2.2, "end": 2.8, "intensity": 2},
    ]
    video_filter = edit_compiler._build_batched_short_zoompan_filter(
        events, 360, 640, fps=30
    )
    if not video_filter:
        raise RuntimeError("Patched filter builder returned an empty filter.")

    version = _smoke_run([ffmpeg, "-version"], "FFmpeg version", timeout=10)
    print("\\n=== Synthetic FFmpeg zoompan smoke test ===")
    print("FFmpeg:", version.stdout.splitlines()[0])
    print("Synthetic 360x640 video, 30 fps, 3 seconds, AAC test tone.")
    print("No project media is opened or modified.")

    work = root / "work"
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="zoompan_batch_smoke_", dir=str(work)) as temp:
        temp_dir = Path(temp)
        baseline = temp_dir / "baseline.mp4"
        zoomed = temp_dir / "zoompan.mp4"
        base_input = [
            ffmpeg, "-nostdin", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc2=size=360x640:rate=30:duration=3",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=3",
            "-t", "3", "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k",
            "-ar", "48000", "-shortest",
        ]
        _smoke_run(
            base_input + ["-vf", "format=yuv420p", str(baseline)],
            "Baseline generation",
        )
        _smoke_run(
            base_input + ["-vf", video_filter, str(zoomed)],
            "Batched zoompan generation",
        )
        probe = _smoke_run(
            [
                ffprobe, "-v", "error", "-count_frames", "-show_entries",
                "stream=codec_type,codec_name,width,height,avg_frame_rate,nb_read_frames:format=duration",
                "-of", "json", str(zoomed),
            ],
            "FFprobe output validation",
        )
        info = json.loads(probe.stdout)
        streams = info.get("streams", [])
        video = next((row for row in streams if row.get("codec_type") == "video"), None)
        audio = next((row for row in streams if row.get("codec_type") == "audio"), None)
        duration = float((info.get("format") or {}).get("duration") or 0)
        frame_count = int((video or {}).get("nb_read_frames") or 0)
        print("\\n=== Synthetic output probe ===")
        print(json.dumps(info, indent=2))

        if not video or not audio:
            raise RuntimeError("Output lacks video or audio stream.")
        if (video.get("width"), video.get("height")) != (360, 640):
            raise RuntimeError("Unexpected output dimensions.")
        if abs(duration - 3.0) > 0.10:
            raise RuntimeError(f"Expected ~3s output, got {duration:.3f}s.")
        if frame_count != 90:
            raise RuntimeError(f"Expected 90 video frames, got {frame_count}.")
        if video.get("codec_name") != "h264" or audio.get("codec_name") != "aac":
            raise RuntimeError("Expected H.264 video and AAC audio.")

        _smoke_run(
            [ffmpeg, "-nostdin", "-hide_banner", "-v", "error",
             "-i", str(zoomed), "-map", "0:v:0", "-map", "0:a:0",
             "-f", "null", "-"],
            "Full video/audio decode",
        )
        # Frame 12 (~0.4s) is inside an active event; frame 42 (~1.4s)
        # falls in an inactive gap between the second and third events.
        active_diff = _smoke_mean_abs_diff(
            _smoke_frame_bytes(ffmpeg, baseline, 12),
            _smoke_frame_bytes(ffmpeg, zoomed, 12),
        )
        gap_diff = _smoke_mean_abs_diff(
            _smoke_frame_bytes(ffmpeg, baseline, 42),
            _smoke_frame_bytes(ffmpeg, zoomed, 42),
        )
        print("\\n=== Pixel change check ===")
        print(f"Active frame mean absolute difference: {active_diff:.3f}")
        print(f"Inactive-gap mean absolute difference: {gap_diff:.3f}")
        if active_diff <= gap_diff + 0.5:
            raise RuntimeError(
                "Active zoom did not produce a clear pixel change above the inactive gap."
            )
    print("PASS: FFmpeg filter ran; 90 frames/3s; audio/video streams present;")
    print("PASS: complete decode and active-vs-gap pixel check succeeded.")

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
    # Reuse an orphaned test file only when it exactly matches this installer's
    # expected contents. Do not overwrite unrelated user tests.
    reuse_existing_test = False
    if test_path.exists():
        existing_test = test_path.read_text(encoding="utf-8")
        if existing_test.strip() != TEST_CONTENT.strip():
            print(f"STOP: existing test file differs from the expected test; refusing to overwrite: {test_path}")
            print("Inspect or back up that file before retrying. No files changed.")
            return 2
        reuse_existing_test = True
        print("INFO: found the exact expected test file; reusing it without overwriting.")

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
        if not reuse_existing_test:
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

        _run_zoompan_ffmpeg_smoke(root)

        final_config = json.loads(config_path.read_text(encoding="utf-8"))
        if final_config.get("upload", False) is not False:
            raise RuntimeError("Upload flag changed unexpectedly.")
        if final_config.get("plan_v2_render_gate_enabled", False) is not False:
            raise RuntimeError("Persistent Plan V2 gate changed unexpectedly.")

        print("\nPASS: batched zoompan patch compiled, focused tests passed, and synthetic FFmpeg smoke test passed.")
        print("Backup:", backup_path)
        print("Patch scope: edit_compiler.py plus new unit test file.")
        print("Uploads remain disabled; persistent Plan V2 gate remains disabled.")
        print("Only a 3-second synthetic smoke test was rendered; no project footage, upload, or publishing was invoked.")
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
