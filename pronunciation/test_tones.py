"""Тесты тонов, темпа и озвученности — без torch, без ffmpeg, без сети.

Проверяется не «похоже на правду», а арифметика: контур тона, границы слогов,
темп по кадрам. Записи синтетические — синус с известной частотой, — потому
что пороги тонов на живом голосе всё равно придётся калибровать отдельно.
"""

import io
import math
import statistics
import unittest
import wave

import audio
import fluency
import tones

RATE = 16000


def hold(hz, seconds, amp=12000):
    """Ровный тон: одна частота на всё окно."""
    return [amp * math.sin(2 * math.pi * hz * index / RATE) for index in range(int(RATE * seconds))]


def glide(points, seconds, amp=12000):
    """Контур частоты по точкам (доля окна, Гц)."""
    total = int(RATE * seconds)
    out, phase = [], 0.0
    for index in range(total):
        position = index / total
        hz = points[-1][1]
        for (p0, f0), (p1, f1) in zip(points, points[1:]):
            if p0 <= position <= p1:
                share = (position - p0) / max(1e-9, p1 - p0)
                hz = f0 + (f1 - f0) * share
                break
        phase += 2 * math.pi * hz / RATE
        out.append(amp * math.sin(phase))
    return out


def as_wav(samples, channels=1, width=2):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(width)
        handle.setframerate(RATE)
        handle.writeframes(
            b"".join(int(value).to_bytes(2, "little", signed=True) for value in samples)
        )
    return buffer.getvalue()


class TestSyllables(unittest.TestCase):
    def test_pinyin_is_split_into_syllables_with_tones(self):
        self.assertEqual(
            tones.syllables("ta1 ming2tian1 qu4 Bei3jing1."),
            [("ta", 1), ("ming", 2), ("tian", 1), ("qu", 4), ("Bei", 3), ("jing", 1)],
        )

    def test_neutral_tone_is_five_or_empty(self):
        self.assertEqual(tones.syllables("ma5 ma"), [("ma", 5), ("ma", 5)])

    def test_hanzi_give_nothing(self):
        self.assertEqual(tones.syllables("你好"), [])


class TestWindows(unittest.TestCase):
    def test_word_is_split_between_its_syllables_by_length(self):
        windows = tones.syllable_windows(
            [{"word": "ming2tian1", "start": 10, "end": 29}], frame_sec=0.02
        )
        self.assertEqual([w["syllable"] for w in windows], ["ming", "tian"])
        self.assertEqual([w["tone"] for w in windows], [2, 1])
        self.assertAlmostEqual(windows[0]["start"], 0.2, places=3)
        self.assertAlmostEqual(windows[0]["end"], 0.4, places=3)
        self.assertAlmostEqual(windows[1]["end"], 0.6, places=3)

    def test_row_without_frames_is_skipped_not_invented(self):
        self.assertEqual(tones.syllable_windows([{"word": "ta1", "start": None}], 0.02), [])


class TestPitch(unittest.TestCase):
    def test_steady_tone_is_measured_not_doubled(self):
        track = tones.pitch(hold(200, 0.3), RATE)
        voiced = [value for _, value in track if value]
        self.assertTrue(voiced)
        # Удвоенный лаг дал бы 100 Гц; честная оценка обязана быть около 200.
        self.assertGreater(statistics.median(voiced), 180)
        self.assertLess(statistics.median(voiced), 220)

    def test_silence_has_no_pitch(self):
        track = tones.pitch([0] * int(RATE * 0.3), RATE)
        self.assertTrue(all(value is None for _, value in track))

    def test_noise_is_not_mistaken_for_a_voice(self):
        # Детерминированный белый шум (линейный конгруэнтный генератор):
        # периодичности нет, значит и тона быть не должно.
        seed, noise = 12345, []
        for _ in range(int(RATE * 0.2)):
            seed = (1103515245 * seed + 12345) % (1 << 31)
            noise.append(int((seed / (1 << 31) - 0.5) * 24000))
        voiced = [value for _, value in tones.pitch(noise, RATE) if value]
        self.assertFalse(voiced)


class TestClassify(unittest.TestCase):
    def setUp(self):
        self.reference = 200.0

    def test_four_tones_are_told_apart(self):
        tone1 = tones.classify([205 * (1.01 ** i) for i in range(10)], reference=self.reference)
        tone2 = tones.classify([150 * (1.15 ** i) for i in range(10)], reference=self.reference)
        tone3 = tones.classify(
            [210, 200, 170, 140, 130, 135, 160, 190, 210, 215], reference=self.reference
        )
        tone4 = tones.classify([330 * (0.9 ** i) for i in range(10)], reference=self.reference)
        self.assertEqual((tone1, tone2, tone3, tone4), (1, 2, 3, 4))

    def test_low_flat_is_third_tone(self):
        self.assertEqual(
            tones.classify([140] * 10, reference=self.reference), 3
        )

    def test_two_frames_are_not_enough_for_a_tone(self):
        self.assertIsNone(tones.classify([200, 210], reference=self.reference))

    def test_single_outlier_does_not_decide_the_tone(self):
        flat = [205] * 10
        flat[4] = 120  # один сбой автокорреляции
        self.assertEqual(tones.classify(flat, reference=self.reference), 1)

    def test_without_reference_there_is_no_tone(self):
        self.assertIsNone(tones.classify([200] * 10, reference=0.0))


class TestScoreTones(unittest.TestCase):
    def test_four_right_tones_give_one_hundred(self):
        samples = sum(
            [
                hold(220, 0.4),
                glide([(0, 150), (1, 320)], 0.4),
                glide([(0, 210), (0.5, 130), (1, 215)], 0.4),
                glide([(0, 320), (1, 140)], 0.4),
            ],
            [],
        )
        windows = [
            {"syllable": "ma", "tone": number, "start": index * 0.4, "end": (index + 1) * 0.4}
            for index, number in enumerate([1, 2, 3, 4])
        ]
        report = tones.score_tones(samples, RATE, windows)
        self.assertEqual(report["score"], 100)
        self.assertEqual(report["graded"], 4)
        self.assertTrue(all(row["match"] for row in report["syllables"]))

    def test_wrong_tone_is_a_mismatch_not_a_crash(self):
        samples = hold(220, 0.4) + glide([(0, 320), (1, 140)], 0.4)
        windows = [
            {"syllable": "ma", "tone": 4, "start": 0.0, "end": 0.4},
            {"syllable": "ma", "tone": 4, "start": 0.4, "end": 0.8},
        ]
        report = tones.score_tones(samples, RATE, windows)
        self.assertEqual(report["matched"], 1)
        self.assertEqual(report["graded"], 2)
        self.assertEqual(report["score"], 50)

    def test_neutral_tone_is_not_graded(self):
        samples = hold(220, 0.4)
        report = tones.score_tones(
            samples, RATE, [{"syllable": "ma", "tone": 5, "start": 0.0, "end": 0.4}]
        )
        self.assertEqual(report["graded"], 0)
        self.assertIsNone(report["score"])

    def test_silence_is_honest_not_zero(self):
        report = tones.score_tones(
            [0] * int(RATE * 0.4), RATE, [{"syllable": "ma", "tone": 1, "start": 0.0, "end": 0.4}]
        )
        self.assertFalse(report["available"])
        self.assertIsNone(report["score"])


class TestFluency(unittest.TestCase):
    def rows(self):
        # Три символа по 25 кадров с паузой в 20 кадров между первым и вторым.
        return (
            [{"start": 0, "end": 24}]
            + [{"start": 45, "end": 69}]
            + [{"start": 70, "end": 94}]
        )

    def test_pause_between_symbols_is_counted(self):
        report = fluency.from_report(
            self.rows(), 3, total_frames=100, seconds=2.0, frame_sec=0.02
        )
        self.assertTrue(report["available"])
        self.assertAlmostEqual(report["speechSec"], 1.5, places=2)
        self.assertAlmostEqual(report["longestPause"], 0.4, places=1)
        self.assertAlmostEqual(report["rate"], 2.0, places=2)

    def test_no_spans_means_no_score(self):
        report = fluency.from_report([], 3, total_frames=100, seconds=2.0, frame_sec=0.02)
        self.assertFalse(report["available"])
        self.assertIsNone(report["score"])

    def test_slow_speech_scores_lower_than_normal(self):
        slow = fluency.from_report(
            self.rows(), 1, total_frames=100, seconds=2.0, frame_sec=0.02
        )
        normal = fluency.from_report(
            self.rows(), 3, total_frames=100, seconds=2.0, frame_sec=0.02
        )
        self.assertLess(slow["rateScore"], normal["rateScore"])


class TestCoverage(unittest.TestCase):
    def test_silent_syllable_is_not_spoken(self):
        samples = hold(200, 0.4) + [0] * int(RATE * 0.4)
        report = fluency.coverage(
            samples,
            RATE,
            [
                {"syllable": "ni", "start": 0.0, "end": 0.4},
                {"syllable": "hao", "start": 0.4, "end": 0.8},
            ],
        )
        self.assertEqual(report["spoken"], 1)
        self.assertEqual(report["score"], 50)
        self.assertEqual(report["voiced"], [True, False])


class TestAudio(unittest.TestCase):
    def test_wav_round_trip(self):
        samples, rate = audio.read_wav(as_wav(hold(200, 0.1)))
        self.assertEqual(rate, RATE)
        self.assertAlmostEqual(audio.seconds(samples, rate), 0.1, places=2)

    def test_stereo_wav_is_an_error_not_silence(self):
        with self.assertRaises(ValueError):
            audio.read_wav(as_wav(hold(200, 0.1), channels=2))

    def test_loud_frames_set_the_level(self):
        quiet = [1.0] * 100
        loud = [100.0] * 10
        self.assertEqual(audio.speech_level(quiet + loud), 100.0)

    def test_is_voiced_needs_a_reference(self):
        self.assertFalse(audio.is_voiced(100.0, 0.0))
        self.assertTrue(audio.is_voiced(100.0, 120.0))


if __name__ == "__main__":
    unittest.main()
