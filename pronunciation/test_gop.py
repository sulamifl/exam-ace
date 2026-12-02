"""Тесты ядра GOP — без torch, без аудио, без сети.

Запуск: python3 -m unittest discover -s leadai/pronunciation -p 'test_*.py'
"""

import math
import unittest

from gop import (
    Span,
    gop_to_score,
    phoneme_scores,
    score_utterance,
    segment_gop,
    to_log_probs,
    word_scores,
)

# Словарь из трёх «фонем»: θ / t / s. Индексы — как их отдала бы модель.
THETA, T, S = 0, 1, 2


def frames(*rows):
    return [list(r) for r in rows]


class ToLogProbs(unittest.TestCase):
    def test_probabilities_are_taken_as_is(self):
        log_probs = to_log_probs(frames([0.5, 0.5]))
        self.assertAlmostEqual(math.exp(log_probs[0][0]), 0.5, places=6)

    def test_logits_are_softmaxed(self):
        log_probs = to_log_probs(frames([0.0, 0.0], [2.0, 0.0]))
        self.assertAlmostEqual(math.fsum(math.exp(v) for v in log_probs[0]), 1.0, places=9)
        self.assertGreater(log_probs[1][0], log_probs[1][1])

    def test_probabilities_and_matching_logits_give_the_same_scores(self):
        probs = [[0.6, 0.3, 0.1], [0.2, 0.7, 0.1]]
        logits = [[math.log(v) for v in row] for row in probs]
        spans = [Span(0, 1, THETA, "θ", "think"), Span(1, 2, T, "t", "think")]
        a = [p["score"] for p in phoneme_scores(to_log_probs(probs), spans)]
        b = [p["score"] for p in phoneme_scores(to_log_probs(logits), spans)]
        self.assertEqual(a, b)

    def test_ragged_rows_are_rejected(self):
        with self.assertRaises(ValueError):
            to_log_probs(frames([0.5, 0.5], [0.5]))

    def test_empty_matrix_is_rejected(self):
        with self.assertRaises(ValueError):
            to_log_probs([])


class SegmentGop(unittest.TestCase):
    def test_a_perfect_phoneme_scores_one_hundred(self):
        log_probs = to_log_probs(frames([0.9, 0.05, 0.05], [0.85, 0.1, 0.05]))
        self.assertEqual(gop_to_score(segment_gop(log_probs, Span(0, 2, THETA, "θ"))), 100)

    def test_a_wrong_phoneme_keeps_the_ratio_not_zero(self):
        # Целевая θ 0.1 против лучшей t 0.9: отношение 1/9 — это ~11 баллов.
        log_probs = to_log_probs(frames([0.1, 0.9, 0.0]))
        score = gop_to_score(segment_gop(log_probs, Span(0, 1, THETA, "θ")))
        self.assertEqual(score, 11)

    def test_tiny_probabilities_do_not_flatten_to_zero(self):
        # Ровно тот случай, ради которого считаем в логарифмах: отношение
        # 1e-9 / 0.9 во float равно нулю, и «совсем плохо» было бы не отличить
        # от «чуть плохо». В логарифмах величина сохраняется (-20.7).
        log_probs = to_log_probs(frames([1e-9, 0.999999999]))
        gop = segment_gop(log_probs, Span(0, 1, THETA, "θ"))
        self.assertIsNotNone(gop)
        self.assertLess(gop, -20.0)
        # Шкала 0..100 — это exp(gop): на таком провале она честно даёт 0,
        # поэтому диагностику ведёт сырой gop, а не балл.
        self.assertEqual(gop_to_score(gop), 0)

    def test_the_raw_gop_still_separates_bad_from_hopeless(self):
        hopeless = segment_gop(
            to_log_probs(frames([1e-9, 0.999999999])), Span(0, 1, THETA, "θ")
        )
        merely_bad = segment_gop(
            to_log_probs(frames([1e-3, 0.999])), Span(0, 1, THETA, "θ")
        )
        self.assertLess(hopeless, merely_bad)
        self.assertLess(merely_bad, -5.0)

    def test_empty_span_has_no_score(self):
        log_probs = to_log_probs(frames([0.5, 0.5]))
        self.assertIsNone(segment_gop(log_probs, Span(3, 3, THETA, "θ")))

    def test_span_past_the_end_is_clamped(self):
        log_probs = to_log_probs(frames([0.9, 0.1], [0.9, 0.1]))
        self.assertEqual(gop_to_score(segment_gop(log_probs, Span(0, 99, THETA, "θ"))), 100)


class Utterance(unittest.TestCase):
    def setUp(self):
        # «think»: θ произнесена хорошо, t — плохо (модель слышит s).
        self.result = score_utterance(
            [[0.9, 0.05, 0.05], [0.05, 0.1, 0.85]],
            [Span(0, 1, THETA, "θ", "think"), Span(1, 2, S, "t", "think")],
        )

    def test_accuracy_is_the_mean_of_phonemes(self):
        self.assertEqual(self.result["accuracy"], int(round((100 + 100) / 2)))

    def test_weak_phonemes_are_reported_with_their_word(self):
        self.assertEqual(self.result["weak_count"], 0)
        self.assertEqual(self.result["words"][0]["word"], "think")
        self.assertEqual(self.result["words"][0]["phonemes"], 2)

    def test_the_weakest_phoneme_of_a_word_is_kept(self):
        result = score_utterance(
            [[0.9, 0.05, 0.05], [0.05, 0.9, 0.05], [0.05, 0.05, 0.9]],
            [
                Span(0, 1, THETA, "θ", "think"),
                Span(1, 2, T, "t", "think"),
                Span(2, 3, THETA, "θ", "think"),
            ],
        )
        words = word_scores(result["phonemes"])
        self.assertEqual(words[0]["weakest"], "θ")
        self.assertEqual(result["weak_count"], 1)
        self.assertEqual(result["weakest"][0]["phoneme"], "θ")

    def test_no_alignment_is_an_error_not_a_zero(self):
        with self.assertRaises(ValueError):
            score_utterance([[0.5, 0.5]], [])


if __name__ == "__main__":
    unittest.main()
