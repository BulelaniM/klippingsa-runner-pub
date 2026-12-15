"""Regression tests for v9 opt-in hooks, template injection and telemetry."""
from __future__ import annotations
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import bot
import cut_scorer
import edit_telemetry
import join_judge


def sample_words(offset=0.0):
    words = []
    sentences = [
        ["Everybody", "thought", "that", "was", "the", "end", "of", "it."],
        ["But", "then", "something", "completely", "unexpected", "happened", "right", "there."],
    ]
    for sentence_index, tokens in enumerate(sentences):
        start = offset + 1 + sentence_index * 12
        for i, token in enumerate(tokens):
            a = start + i * 0.72
            words.append({"start": round(a, 3), "end": round(a + 0.58, 3), "text": token,
                          "estimated": False, "probability": 0.95})
    return words


class NaturalEditingV9Tests(unittest.TestCase):
    def setUp(self):
        self.old_cfg = dict(bot.CFG)
        bot.CFG.update({
            "natural_editing_enabled": False,
            "long_teaser_template_enabled": False,
            "subscribe_overlay_enabled": False,
            "end_card_enabled": False,
            "plan_v2_outro_required": False,
            "long_teaser_seconds": 20.0,
            "long_teaser_max_clips": 3,
            "long_teaser_min_seconds": 15.0,
            "long_teaser_min_sentence_seconds": 2.5,
            "long_teaser_max_sentence_seconds": 8.0,
            "long_teaser_text": "Coming up....",
            "subscribe_overlay_text": "SUBSCRIBE FOR MORE",
            "subscribe_overlay_seconds": 4.0,
            "end_card_text": "THANKS FOR WATCHING",
            "end_card_seconds": 4.0,
        })

    def tearDown(self):
        bot.CFG.clear(); bot.CFG.update(self.old_cfg)

    def _items(self):
        return [
            {"k": "clip", "vid": "a", "s": 0, "e": 30, "mid": "a1", "importance": 10,
             "transcript_excerpt": "A full and complete moment."},
            {"k": "clip", "vid": "b", "s": 0, "e": 30, "mid": "b1", "importance": 9,
             "transcript_excerpt": "Another full and complete moment."},
            {"k": "clip", "vid": "c", "s": 0, "e": 30, "mid": "c1", "importance": 8,
             "transcript_excerpt": "A third full and complete moment."},
        ]

    def test_features_off_preserve_legacy_timeline_content(self):
        items = self._items()
        out = bot.prepare_long_form_templates(items, "long", "test")
        self.assertEqual(out, items)
        self.assertFalse(any(x.get("hook_teaser") for x in out))

    def test_long_teaser_is_sentence_based_and_short_is_unchanged(self):
        bot.CFG["long_teaser_template_enabled"] = True
        words_by_video = {key: sample_words() for key in ("a", "b", "c")}
        with patch.object(bot, "_natural_source_data", side_effect=lambda vid, *args, **kwargs:
               {"words": words_by_video[str(vid)], "quality": "word_aligned", "silences": []}):
            out = bot.prepare_long_form_templates(self._items(), "long", "test_story")
            shorts = bot.prepare_long_form_templates(self._items(), "short", "test_short")
        teaser = [x for x in out if x.get("hook_teaser")]
        self.assertGreaterEqual(sum(x["e"] - x["s"] for x in teaser), 15.0)
        self.assertLessEqual(len(teaser), 3)
        self.assertEqual(teaser[0]["overlay_text"], "Coming up....")
        self.assertEqual(teaser[0]["overlay_style"], "coming_up")
        self.assertTrue(all(x["transcript_excerpt"].endswith((".", "!", "?")) for x in teaser))
        self.assertEqual(shorts, self._items())

    def test_long_teaser_skips_when_no_complete_sentences_are_available(self):
        bot.CFG["long_teaser_template_enabled"] = True
        incomplete = {"words": [{"start": 1, "end": 2, "text": "because", "estimated": False}],
                      "quality": "word_aligned", "silences": []}
        with patch.object(bot, "_natural_source_data", return_value=incomplete):
            out = bot.prepare_long_form_templates(self._items(), "long", "no_teaser")
        self.assertEqual(out, self._items())

    def test_subscribe_overlay_and_end_card_are_opt_in(self):
        bot.CFG["subscribe_overlay_enabled"] = True
        bot.CFG["end_card_enabled"] = True
        out = bot.prepare_long_form_templates(self._items(), "long", "test")
        cards = [x for x in out if x.get("template") == "end_card"]
        subscribed = [x for x in out if x.get("subscribe_overlay")]
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0]["text"], "THANKS FOR WATCHING")
        self.assertEqual(len(subscribed), 1)
        self.assertEqual(subscribed[0]["vid"], "c")

    def test_required_outro_gate_applies_even_when_optional_end_card_is_off(self):
        bot.CFG['plan_v2_outro_required'] = True
        self.assertFalse(bot.CFG['end_card_enabled'])
        out = bot.prepare_long_form_templates(self._items(), 'long', 'required_outro')
        cards = [item for item in out if item.get('template') == 'end_card']
        self.assertEqual(len(cards), 1)
        self.assertTrue(cards[0]['plan_v2_required'])

    def test_gemini_response_parser_is_bounded_and_normalized(self):
        parsed = join_judge._parse_response('```json\n{"smoothness":130,"completeness":70,"energy":-2,"overall":79,"issue":"made_up","notes":"ok"}\n```')
        self.assertEqual(parsed["smoothness"], 100)
        self.assertEqual(parsed["energy"], 0)
        self.assertEqual(parsed["issue"], "uncertain")

    def test_jsonl_join_and_video_rows_are_append_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "joins.jsonl"
            edit_telemetry.log_join(target, video_id="v1", clip_a="a", clip_b="b",
                factor_scores={"word_boundary": 100}, code_score=83.2, gemini_score=78,
                final_decision="kept", issues=[], human_feedback=None)
            edit_telemetry.log_video(target, video_id="v1", stats={"cut_count": 4}, human_feedback=None)
            lines = target.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 2)
            self.assertEqual(json.loads(lines[0])["event_type"], "join")
            self.assertIn("human_feedback", json.loads(lines[0]))
            self.assertEqual(json.loads(lines[1])["event_type"], "video_stats")


if __name__ == "__main__":
    unittest.main(verbosity=2)
