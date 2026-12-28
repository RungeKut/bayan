"""Цифровая обработка сигналов для баяна.

Здесь нет сэмплов и записей: звук целиком считается математикой.
Основа голоса — таблица одной волны свободного язычка, построенная
аддитивным синтезом (сумма гармоник с формантной окраской корпуса),
плюс расстроенные «голоса» (регистры), шум-атака и реверберация.
"""

from __future__ import annotations

import numpy as np

SAMPLE_RATE = 48_000

_TWO_PI = 2.0 * np.pi


def midi_to_freq(midi: float) -> float:
    return 440.0 * 2.0 ** ((midi - 69.0) / 12.0)


def cents_ratio(cents: float) -> float:
    return 2.0 ** (cents / 1200.0)


def gauss(x: np.ndarray, center: float, width: float) -> np.ndarray:
    return np.exp(-((x - center) / width) ** 2)


class ReedTables:
    """Кэш волновых таблиц: по одной на пол-октавы.

    Чем выше нота, тем меньше гармоник помещается до Найквиста, поэтому
    таблица строится для опорной частоты не ниже реальной — так при
    воспроизведении не возникает алиасинга.
    """

    BASE = midi_to_freq(24)  # C1
    STEPS_PER_OCTAVE = 2
    MAX_BAND = 20

    def __init__(self, fs: int = SAMPLE_RATE, size: int = 4096) -> None:
        self.fs = fs
        self.size = size
        self._tables: dict[int, np.ndarray] = {}
        self._rng_seed = 0xBA9A

    def band_for(self, freq: float) -> int:
        ratio = max(freq, 1e-4) / self.BASE
        band = int(np.ceil(np.log2(ratio) * self.STEPS_PER_OCTAVE))
        return max(0, min(band, self.MAX_BAND))

    def table(self, band: int) -> np.ndarray:
        tbl = self._tables.get(band)
        if tbl is None:
            tbl = self._build(band)
            self._tables[band] = tbl
        return tbl

    def table_for_freq(self, freq: float) -> np.ndarray:
        return self.table(self.band_for(freq))

    def _build(self, band: int) -> np.ndarray:
        f_ref = self.BASE * 2.0 ** (band / self.STEPS_PER_OCTAVE)
        n_max = int(min(160, 0.42 * self.fs / f_ref))
        n_max = max(1, n_max)
        n = np.arange(1, n_max + 1, dtype=np.float64)
        f = n * f_ref

        # Спад гармоник свободного язычка + форманты корпуса инструмента.
        amp = n ** -0.82
        amp *= (
            0.52
            + 0.80 * gauss(f, 620.0, 520.0)
            + 0.55 * gauss(f, 1750.0, 950.0)
            + 0.34 * gauss(f, 3400.0, 1500.0)
        )
        # Нечётные гармоники у язычка чуть сильнее.
        amp *= np.where(n % 2.0 == 1.0, 1.0, 0.93)
        amp *= np.exp(-f / 9500.0)

        # Фиксированные «разбросанные» фазы: меньше пиков, плотнее звучание.
        rng = np.random.default_rng(self._rng_seed + band * 7919)
        phase = rng.uniform(0.0, _TWO_PI, n_max)

        spec = np.zeros(self.size // 2 + 1, dtype=np.complex128)
        spec[1 : n_max + 1] = amp * np.exp(1j * phase)
        wav = np.fft.irfft(spec, self.size).astype(np.float32)

        rms = float(np.sqrt(np.mean(wav * wav))) or 1.0
        wav *= np.float32(0.30 / rms)
        # Последний отсчёт = первый: интерполяция без «шва».
        return np.concatenate((wav, wav[:1]))


class _Ring:
    """Кольцевой буфер задержки, читаемый/записываемый блоками."""

    __slots__ = ("buf", "size", "pos")

    def __init__(self, size: int) -> None:
        self.size = max(1, int(size))
        self.buf = np.zeros(self.size, dtype=np.float32)
        self.pos = 0

    def read(self, n: int) -> np.ndarray:
        end = self.pos + n
        if end <= self.size:
            return self.buf[self.pos : end].copy()
        first = self.buf[self.pos :].copy()
        second = self.buf[: end - self.size].copy()
        return np.concatenate((first, second))

    def write(self, data: np.ndarray) -> None:
        n = data.shape[0]
        end = self.pos + n
        if end <= self.size:
            self.buf[self.pos : end] = data
        else:
            k = self.size - self.pos
            self.buf[self.pos :] = data[:k]
            self.buf[: end - self.size] = data[k:]
        self.pos = end % self.size


class _Comb:
    """Гребенчатый фильтр с демпфированием (как в Freeverb)."""

    __slots__ = ("ring", "feedback", "damp", "_last")

    def __init__(self, delay: int, feedback: float, damp: float) -> None:
        self.ring = _Ring(delay)
        self.feedback = feedback
        self.damp = damp
        self._last = 0.0

    def process(self, x: np.ndarray) -> np.ndarray:
        d = self.ring.read(x.shape[0])
        if d.size > 1:
            prev = np.empty_like(d)
            prev[0] = self._last
            prev[1:] = d[:-1]
            a = 0.5 * self.damp
            smoothed = (1.0 - a) * d + a * prev
        else:
            smoothed = d
        self._last = float(d[-1]) if d.size else self._last
        self.ring.write(smoothed * self.feedback + x)
        return d


class _Allpass:
    __slots__ = ("rx", "ry", "gain")

    def __init__(self, delay: int, gain: float = 0.5) -> None:
        self.rx = _Ring(delay)
        self.ry = _Ring(delay)
        self.gain = gain

    def process(self, x: np.ndarray) -> np.ndarray:
        xd = self.rx.read(x.shape[0])
        yd = self.ry.read(x.shape[0])
        y = -self.gain * x + xd + self.gain * yd
        self.rx.write(x)
        self.ry.write(y)
        return y


class StereoReverb:
    """Компактный «зал» на гребёнках и всепропускающих фильтрах."""

    _COMB = (1557, 1617, 1491, 1422, 1277, 1356)
    _ALLPASS = (556, 441, 341)

    def __init__(self, fs: int = SAMPLE_RATE, block: int = 256) -> None:
        k = fs / 44100.0
        spread = int(23 * k)
        comb = [max(block + 1, int(d * k)) for d in self._COMB]
        ap = [max(block + 1, int(d * k)) for d in self._ALLPASS]
        self.left = [_Comb(d, 0.84, 0.25) for d in comb]
        self.right = [_Comb(d + spread, 0.84, 0.25) for d in comb]
        self.ap_l = [_Allpass(d, 0.5) for d in ap]
        self.ap_r = [_Allpass(d + 7, 0.5) for d in ap]

    def process(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        n = x.shape[0]
        acc_l = np.zeros(n, dtype=np.float32)
        acc_r = np.zeros(n, dtype=np.float32)
        for c in self.left:
            acc_l += c.process(x)
        for c in self.right:
            acc_r += c.process(x)
        acc_l *= np.float32(1.0 / len(self.left))
        acc_r *= np.float32(1.0 / len(self.right))
        for a in self.ap_l:
            acc_l = a.process(acc_l)
        for a in self.ap_r:
            acc_r = a.process(acc_r)
        return acc_l, acc_r


def soft_clip(x: np.ndarray) -> np.ndarray:
    # Мягкое ограничение: прозрачно для тихих сигналов, бережно к пикам.
    peak = np.abs(x)
    over = np.maximum(peak - 0.75, 0.0)
    return np.where(peak <= 0.75, x, np.sign(x) * (0.75 + 0.2 * np.tanh(over / 0.2)))


def rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(x, dtype=np.float64)))) if x.size else 0.0
