"""Focused tests for deterministic word-boundary scoring and test-runner selection."""
from __future__ import annotations
import tempfile
import unittest
from pathlib import Path

import cut_scorer
from run_join_test import choose_boundaries


class CutScorerTests(unittest.TestCase):
    def setUp(self):
        self.words = [
            {"start": 0.00, "end": 0.30, "text": "Hello"},
            {"start": 0.35, "end": 0.80, "text": "world."},
            {"start": 0.95, "end": 1.25, "text": "And"},
            {"start": 1.30, "end": 1.55, "text": "then."},
            {"start": 1.80, "end": 2.20, "text": "goodbye."},
            {"start": 2.40, "end": 2.80, "text": "everyone."},
        ]

    def test_postroll_never_leaves_cut_inside_following_word(self):
        result = cut_scorer.snap_cut(self.words, [], 0.0, 0.82, start_preroll=0.12,
                                     end_postroll=0.25, silence_tolerance=0.0)
        self.assertFalse(result["cut_inside_word"])
        self.assertFalse(cut_scorer.is_inside_word(result["start"], self.words))
        self.assertFalse(cut_scorer.is_inside_word(result["end"], self.words))
        self.assertLess(result["end"], self.words[2]["start"])
        self.assertTrue(result["end_boundary_repair"])

    def test_start_preroll_expands_outward_when_it_would_cut_prior_word(self):
        result = cut_scorer.snap_cut(self.words, [], 0.44, 1.58, start_preroll=0.12,
                                     end_postroll=0.0, silence_tolerance=0.0)
        self.assertFalse(result["cut_inside_word"])
        self.assertFalse(cut_scorer.is_inside_word(result["start"], self.words))
        self.assertFalse(cut_scorer.is_inside_word(result["end"], self.words))

    def test_trailing_connector_is_incomplete(self):
        complete, _ = cut_scorer.sentence_completeness("He told me because")
        self.assertFalse(complete)

    def test_fragment_start_is_flagged(self):
        bad, _ = cut_scorer.starts_with_fragment("And then it changed")
        self.assertTrue(bad)

    def test_missing_word_timestamps_do_not_get_a_perfect_score(self):
        result = cut_scorer.score_join({"k": "clip", "s": 0, "e": 5, "text": "That was it."},
                                       {"k": "clip", "s": 10, "e": 15, "text": "The response came."})
        self.assertEqual(result["factors"]["word_boundary"], 35.0)
        self.assertLess(result["score"], 70)
        self.assertFalse(result["details"]["left_word_timestamps_available"])

    def test_caption_ids_resolve_code_side_timestamps_only(self):
        cues = [(0.0, 1.2, "This is the first sentence."), (1.3, 2.5, "And this is another.")]
        candidates = cut_scorer.caption_candidates("V1", cues)
        mapping = {c["caption_id"]: c for c in candidates}
        selected = cut_scorer.selections_to_moments({"moments": [{"caption_ids": [candidates[0]["caption_id"]],
                                                                    "start": 9999, "end": 10000}]}, mapping)
        self.assertTrue(selected["moments"])
        self.assertLess(selected["moments"][0]["start"], 9999)

    def test_test_runner_boundaries_are_outside_detected_words(self):
        words = []
        for i in range(1, 121):
            start = i * 0.75
            words.append({"start": start, "end": start + 0.35, "text": f"word{i}."})
        silences = [{"start": 19.5, "end": 19.9}, {"start": 39.5, "end": 39.9},
                    {"start": 59.5, "end": 59.9}, {"start": 79.5, "end": 79.9},
                    {"start": 99.5, "end": 99.9}]
        boundaries = choose_boundaries(120, 20, words, silences)
        self.assertGreaterEqual(len(boundaries), 4)
        for row in boundaries:
            self.assertFalse(cut_scorer.is_inside_word(row["time"], words))


if __name__ == "__main__":
    unittest.main(verbosity=2)
