"""Акустические бэкенды GOP: wav + эталонный текст → :class:`gop.Segment`.

Два бэкенда, оба бесплатные и оба работают локально (никаких ключей и квот).

``espeak`` — основной
    ``facebook/wav2vec2-lv-60-espeak-cv-ft`` + ``phonemizer`` + ``espeak-ng``.
    Модель предсказывает **фонемы** (eSpeak IPA), поэтому GOP считается там,
    где произношение и живёт. Это единственный честный бесплатный путь:
    буква и звук в английском не совпадают, и оценка по буквам меряет не то.

``mms`` — запасной
    ``torchaudio.pipelines.MMS_FA``. Словарь — uroman-символы, не фонемы.
    Нужен, когда transformers/espeak поставить нельзя. Для английского шумен
    (``ough`` читается пятью способами), но всё равно показывает, какое место
    в слове модель не расслышала.

Общее у них одно: CTC-выравнивание ``torchaudio.functional.forced_align`` и
дельты ``log p(target) - max_q log p(q)``, посчитанные на тензоре. В ядро
уходят только числа — см. второй вход :func:`gop.score_segments`.

Язык: английский и китайский
    ``espeak`` — английская фонемная модель (Common Voice EN). По-китайски она
    не слышала ни одного слога, поэтому её accuracy по 中文 была бы выдумкой, и
    ``zh`` идёт только через ``mms``. MMS выравнивает по универсальному
    uroman-словарю, а эталон получает **пиньинем**: иероглифы эти токенизаторы
    не читают. Ни один из бэкендов не слышит тон — GOP меряет слоги, а не
    мелодику. Тон считает отдельный модуль ``tones`` по форме F0, и в ответе
    сервиса это два разных поля, а не одно число.

Почему дельты считаются здесь, а не в ядре: у MMS словарь около 10 000
токенов, и матрица 1500 x 10000 питоновских float — это сотни мегабайт ради
одного числа на кадр.

Установка (одна строка):

    pip install torch torchaudio transformers phonemizer
    brew install espeak-ng          # macOS, или apt install espeak-ng
"""

from __future__ import annotations

import logging
import re
from typing import Dict, List, Sequence, Tuple

try:  # запуск из папки: python3 service.py, python3 -m unittest test_gop
    from gop import Segment
except ImportError:  # импорт как пакета: from pronunciation import aligners
    from .gop import Segment

try:  # wav читаем своим `wave`: torchaudio 2.9 требует torchcodec
    import audio
except ImportError:  # pragma: no cover - импорт как пакета
    from . import audio

log = logging.getLogger("pronunciation.aligners")

SAMPLE_RATE = 16000

_ESPEAK_MODEL = "facebook/wav2vec2-lv-60-espeak-cv-ft"

_INSTALL_ESPEAK = (
    "бэкенд espeak недоступен. Нужны: pip install torch torchaudio transformers "
    "phonemizer && brew install espeak-ng (Linux: apt install espeak-ng)"
)

_INSTALL_MMS = "бэкенд mms недоступен: pip install torch torchaudio"

#: Язык → какими бэкендами его вообще можно считать. Пустой список здесь — не
#: «по умолчанию английский», а честное «этим бэкендом нельзя».
LANGUAGES: Dict[str, Tuple[str, ...]] = {"en": ("espeak", "mms"), "zh": ("mms",)}
DEFAULT_LANGUAGE = "en"


class AlignerError(RuntimeError):
    """Аудио и текст не выравниваются либо бэкенд не установлен."""


class CtcGopAligner:
    """Общая часть: CTC-выравнивание и дельты по кадрам фонемы."""

    name = "ctc"
    install_hint = _INSTALL_MMS
    #: На каких языках этот бэкенд имеет право считать.
    languages: Tuple[str, ...] = ()

    def __init__(self, device: str = "cpu", language: str = DEFAULT_LANGUAGE) -> None:
        self.device = device
        self.language = language
        self._torch = None
        #: Сколько кадров выдала модель на последней записи. Из этого числа и
        #: длительности звука получается длина кадра — по ней спаны становятся
        #: секундами, а темп и паузы перестают быть догадкой.
        self.last_frames = 0

    # -- ленивые импорты: модуль должен импортироваться без torch ------------

    @property
    def torch(self):
        if self._torch is None:
            try:
                import torch  # noqa: F401
                import torchaudio  # noqa: F401
            except ImportError as exc:  # pragma: no cover - зависит от окружения
                raise AlignerError(self.install_hint) from exc
            self._torch = __import__("torch")
        return self._torch

    # -- вход в фонемы ------------------------------------------------------

    def _ids_for_word(self, word: str) -> Tuple[List[int], List[str]]:
        """Индексы и подписи фонем одного слова."""
        raise NotImplementedError

    def _log_probs(self, wav_path: str):
        """Лог-вероятности по кадрам: (T, словарь)."""
        raise NotImplementedError

    def _waveform(self, wav_path: str):
        """Моно 16 кГц в тензор — своим `wave`, а не `torchaudio.load`.

        torchaudio 2.9 читает файлы только через torchcodec, которого в образе
        нет: живой Space отвечал `ImportError: TorchCodec is required for
        load_with_torchcodec`, и это ломало оба бэкенда. Сервис всё равно
        присылает уже приведённый моно 16 кГц wav (`service.to_wav16k`),
        поэтому декодер здесь не нужен.
        """
        torch = self.torch
        with open(wav_path, "rb") as handle:
            samples, rate = audio.read_wav(handle.read())
        wav = torch.tensor(samples, dtype=torch.float32).div(32768.0).unsqueeze(0)
        if rate != SAMPLE_RATE:  # resample — чистый torch, torchcodec не нужен
            import torchaudio

            wav = torchaudio.functional.resample(wav, rate, SAMPLE_RATE)
        return wav.to(self.device)

    # -- основной вход ------------------------------------------------------

    def segments_bytes(self, wav: bytes, text: str) -> List[Segment]:
        """То же, но из памяти: сервис получает байты, а torchaudio — путь."""
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = f"{tmp}/in.wav"
            with open(path, "wb") as handle:
                handle.write(wav)
            return self.segments(path, text)

    @staticmethod
    def _owners(
        labels: Sequence[int], plan: Sequence[Tuple[int, str, str]], blank: int = 0
    ) -> List[int]:
        """Какая фонема эталона владеет кадром выравнивания.

        `forced_align` отдаёт id токенов словаря (`[0, 40, 40, 12, …]`), а не
        номер фонемы в эталоне — у eSpeak это id до 40, у MMS до 10 000, и
        `alignment - 1` улетал за границы эталона (`IndexError: list index out
        of range` на живом Space). Одинаковые фонемы различаются только
        очередью («thistle» — два `t`), поэтому подряд идущие токены
        сопоставляются с эталоном по порядку: токен, разорванный blank-кадром,
        остаётся той же фонемой, а незнакомый токен кадров не получает вовсе.
        """
        owner = [-1] * len(labels)
        cursor = 0
        frame = 0
        while frame < len(labels):
            value = int(labels[frame])
            if value == blank:
                frame += 1
                continue
            end = frame
            while end < len(labels) and int(labels[end]) == value:
                end += 1
            if cursor < len(plan) and plan[cursor][0] == value:
                index = cursor
                cursor += 1
            elif cursor > 0 and plan[cursor - 1][0] == value:
                index = cursor - 1  # та же фонема, разорванная blank-кадром
            else:
                index = -1  # этого токена в эталоне на этом месте нет
            if index >= 0:
                for f in range(frame, end):
                    owner[f] = index
            frame = end
        return owner

    def segments(self, wav_path: str, text: str) -> List[Segment]:
        """Посчитать дельты для каждой фонемы эталонного текста."""
        torch = self.torch
        import torchaudio

        words = [w for w in text.split() if w.strip()]
        if not words:
            raise AlignerError("пустой эталонный текст: нечего сравнивать")

        plan: List[Tuple[int, str, str]] = []  # (id, фонема, слово)
        for word in words:
            ids, names = self._ids_for_word(word)
            for token_id, token_name in zip(ids, names):
                plan.append((int(token_id), token_name, word))

        if not plan:
            raise AlignerError("из текста не получилось ни одной фонемы")

        log_probs = self._log_probs(wav_path)
        frames = int(log_probs.shape[0])
        if frames < len(plan):
            raise AlignerError(
                f"аудио короче текста: {frames} кадров на {len(plan)} фонем — "
                "запись обрезана или текст не тот"
            )

        targets = torch.tensor(
            [[token_id for token_id, _, _ in plan]], dtype=torch.int32
        )
        with torch.inference_mode():
            alignment, _ = torchaudio.functional.forced_align(
                log_probs.unsqueeze(0), targets, blank=0
            )

            # В выравнивании — id токена словаря (0 это blank), поэтому
            # владелец кадра восстанавливается по порядку токенов.
            owner = self._owners(alignment[0].tolist(), plan, blank=0)
            # Дельта фонемы — по колонке её собственного токена, а не по номеру
            # фонемы в эталоне: это разные числа.
            columns = [plan[i][0] if i >= 0 else 0 for i in owner]
            best = log_probs.max(dim=1).values
            rows = torch.tensor(columns, dtype=torch.long)
            chosen = log_probs.gather(1, rows.unsqueeze(1)).squeeze(1)
            delta_list = (chosen - best).tolist()

        buckets: List[List[float]] = [[] for _ in plan]
        bounds: List[List[int]] = [[-1, -1] for _ in plan]
        for frame, owner_index in enumerate(owner):
            if owner_index >= 0:
                buckets[owner_index].append(delta_list[frame])
                if bounds[owner_index][0] < 0:
                    bounds[owner_index][0] = frame
                bounds[owner_index][1] = frame
        self.last_frames = frames

        return [
            Segment(
                phoneme=name,
                word=word,
                deltas=buckets[i],
                start=bounds[i][0],
                end=bounds[i][1],
            )
            for i, (_, name, word) in enumerate(plan)
        ]


class EspeakAligner(CtcGopAligner):
    """Фонемная модель eSpeak: GOP по настоящим фонемам.

    Только английский: ``wav2vec2-lv-60-espeak-cv-ft`` обучен на Common Voice EN,
    и китайские слоги для него шум. ``zh`` обслуживает :class:`MmsAligner`.
    """

    name = "espeak"
    install_hint = _INSTALL_ESPEAK
    languages = ("en",)

    def __init__(self, device: str = "cpu", language: str = DEFAULT_LANGUAGE) -> None:
        super().__init__(device, language)
        self._processor = None
        self._model = None

    def _load(self):
        if self._model is not None:
            return
        try:
            from transformers import AutoModelForCTC, AutoProcessor
        except ImportError as exc:  # pragma: no cover - зависит от окружения
            raise AlignerError(_INSTALL_ESPEAK) from exc

        try:
            self._processor = AutoProcessor.from_pretrained(_ESPEAK_MODEL)
            self._model = AutoModelForCTC.from_pretrained(_ESPEAK_MODEL).eval()
            self._model.to(self.device)
        except Exception as exc:  # pragma: no cover - сеть/диск
            raise AlignerError(f"не удалось загрузить {_ESPEAK_MODEL}: {exc}") from exc

    @staticmethod
    def _phonemize(tokenizer, word: str) -> str:
        """Фонемы слова — под обе версии transformers.

        В 5.x ``phonemize`` переименовал ключ (``language`` → ``phonemizer_lang``)
        и принимает одну строку вместо списка слов, поэтому новый вызов идёт
        вторым: на 4.x он падает ``TypeError``, на 5.x — первый.
        """
        try:  # transformers 4.x: список слов, ключ `language`
            return tokenizer.phonemize([word], language="en-us")[0]
        except TypeError:  # transformers 5.x: одна строка, ключ `phonemizer_lang`
            return tokenizer.phonemize(word, phonemizer_lang="en-us")

    def _ids_for_word(self, word: str) -> Tuple[List[int], List[str]]:
        self._load()
        tokenizer = self._processor.tokenizer
        try:
            phonemized = self._phonemize(tokenizer, word)
        except Exception as exc:  # pragma: no cover - нужен espeak-ng
            raise AlignerError(f"phonemizer не смог разобрать «{word}»: {exc}") from exc

        ids = tokenizer.convert_tokens_to_ids(list(phonemized))
        return list(ids), list(phonemized)

    def _log_probs(self, wav_path: str):
        torch = self.torch
        self._load()
        wav = self._waveform(wav_path)
        with torch.inference_mode():
            logits = self._model(wav).logits
            return torch.log_softmax(logits, dim=-1)[0]


class MmsAligner(CtcGopAligner):
    """Универсальный путь: uroman-символы MMS_FA вместо фонем.

    Годится и для ``zh``: словарь латинский, поэтому эталон приходит пиньинем —
    один слог это один блок символов, и GOP показывает слог, который модель не
    расслышала. Тоны в эталон не входят, и притворяться, что они проверены,
    нельзя: это оговорено в ответе сервиса.
    """

    name = "mms"
    languages = ("en", "zh")

    def __init__(self, device: str = "cpu", language: str = DEFAULT_LANGUAGE) -> None:
        super().__init__(device, language)
        self._bundle = None
        self._model = None
        self._tokenizer = None
        self._dict = None
        self._reverse = None

    def _load(self):
        if self._model is not None:
            return
        try:
            import torchaudio
        except ImportError as exc:  # pragma: no cover
            raise AlignerError(_INSTALL_MMS) from exc

        try:
            bundle = getattr(torchaudio.pipelines, "MMS_FA")
            self._model = bundle.get_model(with_star=False).eval()
            self._tokenizer = bundle.get_tokenizer()
            self._dict = bundle.get_dict()
        except Exception as exc:  # pragma: no cover - сеть/диск
            raise AlignerError(f"не удалось загрузить MMS_FA: {exc}") from exc

        self._model.to(self.device)
        self._bundle = bundle
        self._reverse = {index: token for token, index in self._dict.items()}

    def _in_dictionary(self, word: str) -> str:
        """Оставить в слове только символы, которые есть в словаре MMS_FA.

        Словарь MMS_FA — 26 латинских букв, апостроф и технические токены:
        цифры тонов и знаки препинания в него не входят, а `Tokenizer` MMS
        индексирует словарь напрямую. Живой Space отвечал `KeyError: '.'` на
        эталоне задания HSKK 1 «ta1 ming2tian1 qu4 Bei3jing1.» — точка не звук,
        а тон считается отдельно, по F0.
        """
        if not self._dict:  # тесты и подложный токенизатор: словаря может не быть
            return re.sub(r"\d", "", word.lower()) or word.lower()
        kept: List[str] = []
        for char in word:
            for candidate in (char, char.upper(), char.lower()):
                if candidate in self._dict:
                    kept.append(candidate)
                    break
        return "".join(kept)

    def _ids_for_word(self, word: str) -> Tuple[List[int], List[str]]:
        self._load()
        cleaned = self._in_dictionary(word)
        if not cleaned:  # слово из одних точек и цифр: фонем у него нет
            return [], []
        # Токенизатор MMS_FA (`Tokenizer.__call__(transcript: List[str])`)
        # ждёт список слов и отдаёт список списков id. Строка тоже итерируема —
        # по символам, — и тогда в `_reverse.get()` прилетал список, а не id:
        # `TypeError: unhashable type: 'list'`.
        ids = list(self._tokenizer([cleaned])[0])
        return ids, [self._reverse.get(i, "?") for i in ids]

    def _log_probs(self, wav_path: str):
        torch = self.torch
        self._load()
        wav = self._waveform(wav_path)
        with torch.inference_mode():
            emissions, _ = self._model(wav)
            return torch.log_softmax(emissions, dim=-1)[0]


BACKENDS = {cls.name: cls for cls in (EspeakAligner, MmsAligner)}


def build(
    name: str = "espeak", device: str = "cpu", language: str = DEFAULT_LANGUAGE
) -> CtcGopAligner:
    """Собрать бэкенд по имени и языку.

    Неизвестное имя, неизвестный язык и бэкенд, который этот язык не умеет, —
    ошибки, а не «по умолчанию»: молча посчитать английской фонемной моделью
    китайскую фразу значит выдать выдуманное число за оценку.
    """
    try:
        backend = BACKENDS[name]
    except KeyError:
        raise AlignerError(
            f"неизвестный бэкенд «{name}»; доступны: {', '.join(sorted(BACKENDS))}"
        ) from None

    code = str(language or DEFAULT_LANGUAGE).strip().lower()
    if code not in LANGUAGES:
        raise AlignerError(
            f"язык «{language}» не поддержан; доступны: {', '.join(sorted(LANGUAGES))}"
        )
    if code not in backend.languages:
        raise AlignerError(
            f"бэкенд «{name}» не считает по-«{code}»: для этого языка доступны "
            f"{', '.join(LANGUAGES[code])}"
        )
    return backend(device=device, language=code)


def available() -> List[str]:
    """Какие бэкенды реально можно поднять в этом окружении (без загрузки весов)."""
    ready: List[str] = []
    try:
        import torch  # noqa: F401
        import torchaudio  # noqa: F401
    except ImportError:
        return ready
    ready.append("mms")
    try:
        import phonemizer  # noqa: F401
        import transformers  # noqa: F401
        import shutil

        if shutil.which("espeak-ng") or shutil.which("espeak"):
            ready.append("espeak")
    except ImportError:
        pass
    return ready


def score(
    wav_path: str, text: str, backend: str = "espeak", language: str = DEFAULT_LANGUAGE
) -> List[Segment]:
    """Удобный вход: сразу Segment-ы."""
    return build(backend, language=language).segments(wav_path, text)
