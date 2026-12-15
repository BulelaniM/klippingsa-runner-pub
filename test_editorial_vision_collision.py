"""Focused regression tests for caption/background text-overlap detection."""
import unittest

try:
    import cv2
    import numpy as np
except Exception:  # Keep collection working on installs without optional vision deps.
    cv2 = None
    np = None

import editorial_vision


@unittest.skipUnless(cv2 is not None and np is not None and editorial_vision.available(), "OpenCV/NumPy required")
class CollisionEvidenceTests(unittest.TestCase):
    def test_large_saturated_text_row_overlapping_caption_is_flagged(self):
        # Emulates a full-screen colored disclaimer card with an ordinary caption over it.
        h, w = 1137, 640
        frame = np.full((h, w, 3), 242, dtype=np.uint8)
        pink = (220, 0, 180)  # BGR saturated magenta/pink
        for baseline in (160, 500, 640, 780, 940):
            cv2.putText(frame, "COPYRIGHT NOTICE", (-20, baseline), cv2.FONT_HERSHEY_TRIPLEX,
                        2.2, pink, 7, cv2.LINE_AA)
        cv2.putText(frame, "Welcome to TV", (170, 920), cv2.FONT_HERSHEY_SIMPLEX,
                    0.7, (245, 245, 245), 3, cv2.LINE_AA)
        cv2.putText(frame, "TV", (170, 920), cv2.FONT_HERSHEY_SIMPLEX,
                    0.7, (0, 220, 255), 3, cv2.LINE_AA)

        captions = editorial_vision._subtitle_signal(frame, "short")
        background_rows = editorial_vision._large_saturated_text_bands(frame)

        self.assertTrue(background_rows, "large colored disclaimer rows should be detected")
        self.assertTrue(
            editorial_vision._caption_background_text_overlaps(captions, background_rows),
            "caption band overlaps the lower disclaimer text row",
        )

    def test_bright_scene_details_and_caption_do_not_count_as_background_text_collision(self):
        # Bright fabric/reflection-like shapes plus a normal one-line caption.
        # These can create bright connected components, but not broad colored text rows.
        h, w = 1137, 640
        frame = np.full((h, w, 3), (85, 85, 85), dtype=np.uint8)
        shapes = [
            (70, 620, 15), (180, 625, 20), (300, 640, 13), (410, 632, 17),
            (520, 621, 14), (120, 890, 19), (245, 905, 22), (395, 895, 18), (510, 910, 25),
        ]
        for x, y, radius in shapes:
            cv2.ellipse(frame, (x, y), (radius * 2, radius), 0, 0, 270, (235, 235, 235), -1)
        cv2.putText(frame, "The case drags on", (115, 920), cv2.FONT_HERSHEY_SIMPLEX,
                    0.7, (250, 250, 250), 2, cv2.LINE_AA)

        captions = editorial_vision._subtitle_signal(frame, "short")
        background_rows = editorial_vision._large_saturated_text_bands(frame)

        self.assertTrue(captions["detected"], "synthetic caption should be visible to the subtitle heuristic")
        self.assertEqual(background_rows, [])
        self.assertFalse(editorial_vision._caption_background_text_overlaps(captions, background_rows))

    @unittest.skipUnless(__import__("shutil").which("ffmpeg"), "FFmpeg required")
    def test_analyze_video_exports_spatial_overlap_candidates(self):
        import shutil
        import subprocess
        import tempfile
        from pathlib import Path

        h, w = 1136, 640
        frame = np.full((h, w, 3), 242, dtype=np.uint8)
        for baseline in (160, 500, 640, 780, 940):
            cv2.putText(frame, "COPYRIGHT NOTICE", (-20, baseline), cv2.FONT_HERSHEY_TRIPLEX,
                        2.2, (220, 0, 180), 7, cv2.LINE_AA)
        cv2.putText(frame, "Welcome to TV", (170, 920), cv2.FONT_HERSHEY_SIMPLEX,
                    0.7, (245, 245, 245), 3, cv2.LINE_AA)
        cv2.putText(frame, "TV", (170, 920), cv2.FONT_HERSHEY_SIMPLEX,
                    0.7, (0, 220, 255), 3, cv2.LINE_AA)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            still, video = root / "disclaimer.png", root / "disclaimer.mp4"
            self.assertTrue(cv2.imwrite(str(still), frame))
            built = subprocess.run([
                shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y",
                "-loop", "1", "-i", str(still), "-t", "2.0", "-r", "4",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", str(video),
            ], capture_output=True, text=True, timeout=30)
            self.assertEqual(built.returncode, 0, built.stderr)
            report = editorial_vision.analyze_video(
                video, kind="short", sample_interval=0.5, make_contact_sheet=False,
                ffmpeg_bin=shutil.which("ffmpeg"), scan_mode="full"
            )

        subtitle_report = report.get("embedded_subtitles") or {}
        self.assertEqual(subtitle_report.get("collision_method"), "large_saturated_background_text_overlap_v1")
        self.assertTrue(subtitle_report.get("collision_timestamps"), "overlapped disclaimer frames should be reported")

    def test_large_text_rows_above_caption_do_not_count_as_overlap(self):
        h, w = 1137, 640
        frame = np.full((h, w, 3), 242, dtype=np.uint8)
        pink = (220, 0, 180)
        # A disclaimer/title card has broad colored text, but it ends well above the caption.
        for baseline in (160, 350, 500, 650):
            cv2.putText(frame, "COPYRIGHT NOTICE", (-20, baseline), cv2.FONT_HERSHEY_TRIPLEX,
                        2.2, pink, 7, cv2.LINE_AA)
        cv2.putText(frame, "The story continues", (140, 1050), cv2.FONT_HERSHEY_SIMPLEX,
                    0.7, (245, 245, 245), 3, cv2.LINE_AA)

        captions = editorial_vision._subtitle_signal(frame, "short")
        background_rows = editorial_vision._large_saturated_text_bands(frame)

        self.assertTrue(background_rows)
        self.assertFalse(editorial_vision._caption_background_text_overlaps(captions, background_rows))


if __name__ == "__main__":
    unittest.main(verbosity=2)
