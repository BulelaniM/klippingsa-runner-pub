import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import story_motion_planner as motion


class StoryMotionPlannerTests(unittest.TestCase):
    def test_no_timed_story_cue_means_stable_hold(self):
        items, summary = motion.plan_items(
            [{"k": "clip", "vid": "src", "s": 0.0, "e": 8.0,
              "importance": 10, "role": "evidence", "editorial_summary": "A major reveal."}],
            "short", caption_provider=lambda _vid: [[0.0, 2.0, "The person talks about the matter."]],
            config={"story_beat_motion_enabled": True},
        )
        self.assertEqual(items[0]["story_motion"]["events"], [])
        self.assertIn("timed caption", items[0]["story_motion"]["reason"])
        self.assertEqual(summary["punch_in"], 0)
        self.assertEqual(summary["hold"], 1)

    def test_strong_reveal_becomes_timed_snap_zoom(self):
        lines = [
            [3.2, 4.0, "There is the truth finally revealed."],
            [5.0, 6.0, "The discussion continues."],
        ]
        items, _ = motion.plan_items(
            [{"k": "clip", "vid": "src", "s": 0.0, "e": 8.0,
              "importance": 9, "role": "escalation", "editorial_summary": "A key reveal."}],
            "short", caption_provider=lambda _vid: lines,
            config={"story_beat_motion_enabled": True, "clip_preroll_seconds": 0.45},
        )
        event = items[0]["story_motion"]["events"][0]
        self.assertEqual(event["action"], "snap_zoom")
        self.assertAlmostEqual(event["source_time_seconds"], 3.2)
        self.assertAlmostEqual(event["target_scale"], 1.28)
        self.assertIn("reveal cue", event["reason"])

    def test_evidence_pivot_becomes_punch_in_then_explicit_context_pullback(self):
        lines = [
            [2.0, 3.4, "At this time there is not enough credible evidence to confirm the claim."],
            [5.8, 6.8, "The presenter adds more detail."],
            [8.0, 9.0, "What we know is limited to the public statement."],
            [11.0, 12.0, "The presenter ends the explanation."],
        ]
        items, summary = motion.plan_items(
            [{"k": "clip", "vid": "src", "s": 0.0, "e": 30.0,
              "importance": 8, "role": "response", "editorial_summary": "No confirmed evidence."}],
            "long", caption_provider=lambda _vid: lines,
            config={"story_beat_motion_enabled": True, "story_motion_min_return_gap_long": 4.0},
        )
        events = items[0]["story_motion"]["events"]
        self.assertEqual([e["action"] for e in events], ["punch_in", "pull_back"])
        self.assertAlmostEqual(events[0]["source_time_seconds"], 2.0)
        self.assertAlmostEqual(events[1]["source_time_seconds"], 8.0)
        self.assertEqual(events[1]["target_scale"], 1.0)
        self.assertEqual(summary["pull_back"], 1)

    def test_important_contradiction_uses_deliberate_punch_in_scale(self):
        lines = [[2.0, 3.1, "However, there is not enough credible evidence to confirm the allegation."]]
        items, _ = motion.plan_items(
            [{"k": "clip", "vid": "src", "s": 0.0, "e": 8.0,
              "importance": 8, "role": "response"}],
            "short", caption_provider=lambda _vid: lines,
            config={"story_beat_motion_enabled": True},
        )
        event = items[0]["story_motion"]["events"][0]
        self.assertEqual(event["action"], "punch_in")
        self.assertAlmostEqual(event["target_scale"], 1.22)
        self.assertIn("contradiction cue", event["reason"])

    def test_pullback_is_not_timer_driven(self):
        lines = [
            [2.0, 3.4, "The truth was finally revealed."],
            [8.0, 9.0, "The presenter continues speaking."],
            [12.0, 13.0, "The next detail is important."],
        ]
        items, _ = motion.plan_items(
            [{"k": "clip", "vid": "src", "s": 0.0, "e": 30.0,
              "importance": 9, "role": "evidence"}],
            "long", caption_provider=lambda _vid: lines,
            config={"story_beat_motion_enabled": True, "story_motion_min_return_gap_long": 4.0},
        )
        self.assertEqual([e["action"] for e in items[0]["story_motion"]["events"]], ["snap_zoom"])

    def test_low_importance_cannot_trigger_motion(self):
        items, _ = motion.plan_items(
            [{"k": "clip", "vid": "src", "s": 0, "e": 8, "importance": 6, "role": "evidence"}],
            "short", caption_provider=lambda _vid: [[1, 2, "The shocking truth is revealed."]],
            config={"story_beat_motion_enabled": True},
        )
        self.assertEqual(items[0]["story_motion"]["events"], [])

    def test_caps_story_moves_and_enforces_minimum_spacing(self):
        items = [
            {"k": "clip", "vid": f"src{i}", "s": i * 4.0, "e": i * 4.0 + 4.0,
             "importance": 9, "role": "evidence"}
            for i in range(4)
        ]
        sources = {
            f"src{i}": [[i * 4.0 + 1.0, i * 4.0 + 2.0, "The truth is finally revealed."]]
            for i in range(4)
        }
        planned, summary = motion.plan_items(
            items, "short", caption_provider=lambda vid: sources[vid],
            config={"story_beat_motion_enabled": True, "story_motion_min_gap_short": 9.0,
                    "story_motion_max_events_short": 3, "clip_preroll_seconds": 0.45,
                    "clip_postroll_seconds": 0.5},
        )
        indices = [i for i, item in enumerate(planned) if item.get("story_motion", {}).get("events")]
        self.assertGreaterEqual(len(indices), 2)
        self.assertLess(len(indices), 4)
        self.assertGreaterEqual(summary["snap_zoom"], 2)
        for a, b in zip(indices, indices[1:]):
            self.assertGreaterEqual(b - a, 2)

    def test_disabled_feature_does_not_annotate_motion(self):
        rows = [{"k": "clip", "vid": "src", "s": 0, "e": 6, "importance": 10, "role": "evidence"}]
        planned, summary = motion.plan_items(rows, "short",
            caption_provider=lambda _vid: [[1, 2, "The shocking truth is revealed."]],
            config={"story_beat_motion_enabled": False})
        self.assertFalse(summary["enabled"])
        self.assertNotIn("story_motion", planned[0])

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg unavailable")
    def test_zoom_expression_renders_and_returns_only_on_explicit_pullback(self):
        expr = motion.zoom_expression([
            {"action": "snap_zoom", "local_seconds": 0.5, "target_scale": 1.25, "duration_seconds": 0.14},
            {"action": "pull_back", "local_seconds": 1.25, "target_scale": 1.0, "duration_seconds": 0.32},
        ])
        self.assertEqual(expr.count("("), expr.count(")"))
        self.assertIn("on-15.000", expr)
        self.assertIn("on-37.500", expr)
        cmd = [shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error",
               "-f", "lavfi", "-i", "testsrc2=size=180x320:rate=30:duration=2",
               "-vf", f"zoompan=z='{expr}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=1:s=180x320:fps=30,setsar=1",
               "-frames:v", "60", "-f", "null", "-"]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr[-1000:])


if __name__ == "__main__":
    unittest.main()
