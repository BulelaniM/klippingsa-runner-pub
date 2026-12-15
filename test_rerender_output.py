"""Tests that targeted saved-plan rerendering avoids mutation/upload side effects."""
from __future__ import annotations
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import bot
import rerender_output


class RerenderOutputTests(unittest.TestCase):
    def test_rerender_uses_saved_story_plan_and_records_qa(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            out = root / "out"
            out.mkdir()
            stamp = "20261012_1800"
            spec = {"id": "story", "profile": "long", "items": [{"k": "clip", "vid": "abc", "s": 1, "e": 3}]}
            plan = {"topic": "fixture", "outputs": [spec]}
            meta_path = out / f"{stamp}_meta.json"
            meta_path.write_text(json.dumps({"stamp": stamp, "plan": plan, "meta": {}}), encoding="utf-8")
            edl_path = out / f"{stamp}_edit_decision_list.json"
            edl_path.write_text(json.dumps({"stamp": stamp, "outputs": [{"id": "story", "items": []}]}), encoding="utf-8")

            old = {key: getattr(bot, key) for key in ("ROOT", "OUT", "RUN")}
            old_cfg = dict(bot.CFG)
            try:
                bot.ROOT = root
                bot.OUT = out
                bot.RUN = root / "work" / "runs" / stamp
                bot.CFG["upload"] = True
                bot.CFG["gemini_join_review_enabled"] = True
                # Assert restoration to the values present at function entry, not
                # values from before this test deliberately enabled them.
                prior_upload = bot.CFG["upload"]
                prior_join_review = bot.CFG["gemini_join_review_enabled"]
                fake_result = {"rendered_seconds": 3.0,
                               "qa": {"status": "pass", "critical_failures": [], "silent_pct": 0.0}}
                flags_during_render = []
                def fake_render(spec_arg, plan_arg, stamp_arg):
                    flags_during_render.append((bot.CFG["upload"], bot.CFG["gemini_join_review_enabled"]))
                    return ("story", fake_result)
                with patch.object(bot, "_render_one_output", side_effect=fake_render) as mocked:
                    got = rerender_output.rerender_saved_output(stamp, "story")
                mocked.assert_called_once()
                self.assertEqual(flags_during_render, [(False, False)])
                self.assertEqual(mocked.call_args.args[0]["id"], "story")
                self.assertEqual(got, fake_result)
                new_meta = json.loads(meta_path.read_text(encoding="utf-8"))
                self.assertEqual(new_meta["meta"]["story"], fake_result)
                new_edl = json.loads(edl_path.read_text(encoding="utf-8"))
                self.assertEqual(new_edl["pipeline_version"], bot.PIPELINE_VERSION)
                self.assertEqual(bot.CFG["upload"], prior_upload)  # call-entry process setting is restored
                self.assertEqual(bot.CFG["gemini_join_review_enabled"], prior_join_review)  # caller setting restored
            finally:
                bot.ROOT, bot.OUT, bot.RUN = old["ROOT"], old["OUT"], old["RUN"]
                bot.CFG.clear()
                bot.CFG.update(old_cfg)


    def test_rerender_restores_upload_flags_when_render_raises(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            out = root / "out"
            out.mkdir()
            stamp = "20261012_1810"
            spec = {"id": "story", "profile": "long", "items": [{"k": "clip", "vid": "abc", "s": 1, "e": 3}]}
            plan = {"topic": "fixture", "outputs": [spec]}
            (out / f"{stamp}_meta.json").write_text(
                json.dumps({"stamp": stamp, "plan": plan, "meta": {}}), encoding="utf-8"
            )

            old = {key: getattr(bot, key) for key in ("ROOT", "OUT", "RUN")}
            old_cfg = dict(bot.CFG)
            try:
                bot.ROOT = root
                bot.OUT = out
                bot.RUN = root / "work" / "runs" / stamp
                bot.CFG["upload"] = True
                bot.CFG["gemini_join_review_enabled"] = True
                with patch.object(bot, "_render_one_output", side_effect=RuntimeError("synthetic render failure")):
                    with self.assertRaisesRegex(RuntimeError, "synthetic render failure"):
                        rerender_output.rerender_saved_output(stamp, "story")
                # The temporary safety override is active only during rendering;
                # the exact caller settings are restored even on exceptions.
                self.assertTrue(bot.CFG["upload"])
                self.assertTrue(bot.CFG["gemini_join_review_enabled"])
            finally:
                bot.ROOT, bot.OUT, bot.RUN = old["ROOT"], old["OUT"], old["RUN"]
                bot.CFG.clear()
                bot.CFG.update(old_cfg)



if __name__ == "__main__":
    unittest.main(verbosity=2)
