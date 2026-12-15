from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import short_reframe


class ShortReframeUnitTests(unittest.TestCase):
    def test_crop_fraction_centers_subject_in_visible_window(self):
        self.assertAlmostEqual(short_reframe.crop_fraction(0.5, 0.3), 0.5, places=5)
        self.assertGreater(short_reframe.crop_fraction(0.9, 0.3), 0.8)
        self.assertLess(short_reframe.crop_fraction(0.1, 0.3), 0.2)
        self.assertEqual(short_reframe.crop_fraction(0.9, 1.0), 0.5)

    def test_motion_expression_interpolates_and_escapes_filter_commas(self):
        points = [
            {"t": 0.2, "x": 0.1, "y": 0.5},
            {"t": 0.8, "x": 0.6, "y": 0.4},
            {"t": 1.4, "x": 0.9, "y": 0.4},
        ]
        expr = short_reframe.motion_expression(points, "x", 1.6)
        self.assertIn("if(lt(t\\,", expr)
        self.assertIn("0.10000", expr)
        self.assertIn("0.90000", expr)
        self.assertNotIn("nan", expr.lower())

    def test_dynamic_track_requires_multiple_points_and_motion(self):
        self.assertFalse(short_reframe.use_dynamic_track([{"t": 0, "x": 0.5}], "x"))
        self.assertFalse(short_reframe.use_dynamic_track([
            {"t": 0, "x": 0.50}, {"t": 1, "x": 0.51}, {"t": 2, "x": 0.50}], "x"))
        self.assertTrue(short_reframe.use_dynamic_track([
            {"t": 0, "x": 0.1}, {"t": 1, "x": 0.4}, {"t": 2, "x": 0.8}], "x"))

    def test_invalid_values_clamp_and_empty_track_centers(self):
        self.assertEqual(short_reframe.motion_expression([], "x", 2.0),
                         "if(lt(t\\,2.0000)\\,(0.50000+(0.00000)*(t-0.0000)/2.0000)\\,0.50000)")
        pts = short_reframe.normalize_keyframes([
            {"t": -3, "x": -2}, {"t": 2, "x": 2}, {"t": 1, "x": 0.25}
        ], 2, "x")
        self.assertEqual(pts[0], (0.0, 0.0))
        self.assertEqual(pts[-1], (2.0, 1.0))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg tools not installed")
    def test_expression_renders_a_real_vertical_video(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "moving_marker.mp4"
            output = root / "smart_crop.mp4"
            create = subprocess.run([
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "color=c=black:s=640x360:r=12:d=1.5",
                "-vf", "drawbox=x='20+400*t/1.5':y=120:w=80:h=80:color=white:t=fill",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source),
            ], capture_output=True, text=True, timeout=60)
            self.assertEqual(create.returncode, 0, create.stderr)
            track = [
                {"t": 0.0, "x": 0.05, "y": 0.5},
                {"t": 0.75, "x": 0.48, "y": 0.5},
                {"t": 1.5, "x": 0.92, "y": 0.5},
            ]
            x_expr = short_reframe.motion_expression(track, "x", 1.5, interpolation="smoothstep")
            y_expr = short_reframe.motion_expression(track, "y", 1.5, interpolation="smoothstep")
            vf = (
                "scale=360:640:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop=360:640:x='(iw-ow)*({x_expr})':y='(ih-oh)*({y_expr})',"
                "setsar=1,fps=12,format=yuv420p"
            )
            render = subprocess.run([
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(source),
                "-vf", vf, "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(output),
            ], capture_output=True, text=True, timeout=60)
            self.assertEqual(render.returncode, 0, render.stderr + "\nfilter=" + vf)
            probe = subprocess.run([
                "ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "json", str(output)
            ], capture_output=True, text=True, timeout=30)
            self.assertEqual(probe.returncode, 0, probe.stderr)
            streams = json.loads(probe.stdout)["streams"]
            self.assertTrue(any(s.get("width") == 360 and s.get("height") == 640 for s in streams))
            self.assertGreater(output.stat().st_size, 1000)


if __name__ == "__main__":
    unittest.main(verbosity=2)
