import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import edit_compiler


class EditCompilerTimeoutTests(unittest.TestCase):
    def test_timeout_aborts_without_dropping_each_event_or_modifying_source(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / "source.rendering.mp4"
            original = b"original render bytes must remain intact"
            source.write_bytes(original)
            card = root / "card.png"
            from PIL import Image
            Image.new("RGBA", (320, 120), (255, 0, 0, 180)).save(card)

            probe_stdout = json.dumps({
                "streams": [
                    {"codec_type": "video", "width": 1080, "height": 1920},
                    {"codec_type": "audio"},
                ],
                "format": {"duration": "43.13"},
            })
            calls = []
            def fake_run(cmd, **kwargs):
                calls.append((list(cmd), kwargs))
                if str(cmd[0]).lower().endswith("ffprobe") or str(cmd[0]).lower() == "ffprobe":
                    return subprocess.CompletedProcess(cmd, 0, stdout=probe_stdout, stderr="")
                raise subprocess.TimeoutExpired(cmd=cmd, timeout=kwargs.get("timeout", 300))

            logs = []
            event = {"png": str(card), "start": 2.0, "end": 4.0, "label": "sample visual", "hook_guard_seconds": 0}
            with mock.patch.object(edit_compiler.subprocess, "run", side_effect=fake_run), \
                 mock.patch.object(edit_compiler, "sample_face_boxes", return_value={"available": True, "samples": []}):
                result = edit_compiler.overlay_events(
                    source, [event], ffmpeg="ffmpeg", ffprobe="ffprobe", kind="short", log_fn=lambda *a: logs.append(" ".join(map(str, a)))
                )

            self.assertEqual(result["status"], "fallback")
            self.assertIn("TimeoutExpired", result["reason"])
            self.assertEqual(len(calls), 2, "one ffprobe plus one ffmpeg call; timeout must not retry")
            self.assertEqual(source.read_bytes(), original, "source render must be preserved unchanged")
            self.assertFalse((root / "source.rendering.edit_overlay_tmp.mp4").exists())
            self.assertTrue(any("aborting overlay retries" in line for line in logs))
            self.assertEqual(result["applied"], 0)
            self.assertEqual(result["skipped"], 1)

    def test_timeout_budget_has_a_five_minute_floor_for_short_graphs(self):
        # Source-level safeguard: a 43-second teaser should not repeat the old 120s budget.
        source = Path(__file__).with_name("edit_compiler.py").read_text(encoding="utf-8")
        self.assertIn("overlay_timeout_seconds = max(300.0, min(1800.0, duration * 3.0 + 8.0 * len(prepared)))", source)
        self.assertIn("timeout=overlay_timeout_seconds", source)


if __name__ == "__main__":
    unittest.main()
