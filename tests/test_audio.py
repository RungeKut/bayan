"""Вывод звука:  python -m unittest tests.test_audio

Устройство вывода подменяется: насос работает по-настоящему, но вместо winmm —
модель, которая возвращает буферы по одному (обычная карта) или пачками
(«Удалённое аудио» сеанса RDP).
"""

from __future__ import annotations

import ctypes
import sys
import time
import unittest
from collections import deque
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402

from bayan import backend as B  # noqa: E402

WHDR_DONE = B.WHDR_DONE


STEP = 4             # номер блока кодируется уровнем «номер · STEP» в единицах PCM


class CountingEngine:
    """Вместо синтезатора: каждый блок заполнен своим номером."""

    def __init__(self) -> None:
        self.counter = 0

    def render(self, frames: int):
        self.counter += 1
        return np.full((frames, 2), self.counter * STEP / 32767.0, dtype=np.float32)


class _Fn:
    def __init__(self, func) -> None:
        self.func = func

    def __call__(self, *args):
        return self.func(*args)


class Device:
    """Модель устройства вывода; ``mode`` — «card» или «rdp»."""

    def __init__(self, mode: str, threshold: int = 12) -> None:
        self.mode = mode
        self.threshold = threshold      # «удалённое аудио»: столько буферов должно быть отдано
        self.playing: deque[int] = deque()   # адреса отданных заголовков в порядке воспроизведения
        self.seen: list[int] = []            # все когда-либо отданные заголовки
        self.played: list[int] = []     # номера блоков в том порядке, как они прозвучали
        self.errors: list[str] = []

    @staticmethod
    def _header(phdr):
        return ctypes.cast(phdr, ctypes.POINTER(B.WAVEHDR)).contents

    def _value(self, hdr) -> int:
        raw = ctypes.string_at(hdr.lpData, hdr.dwBufferLength)
        return round(int(np.frombuffer(raw, dtype="<i2")[0]) / STEP)

    # ---- winmm
    def waveOutOpen(self, phwo, device, pfmt, event, instance, flags):
        ctypes.cast(phwo, ctypes.POINTER(ctypes.c_void_p))[0] = 0x1234
        return 0

    def waveOutPrepareHeader(self, hwo, phdr, size):
        self._header(phdr).dwFlags |= B.WHDR_PREPARED
        return 0

    def waveOutUnprepareHeader(self, hwo, phdr, size):
        return 0

    def waveOutWrite(self, hwo, phdr, size):
        # ctypes возвращает новый объект-представление на каждый cast —
        # отождествляем буферы по адресу структуры.
        hdr = self._header(phdr)
        addr = ctypes.addressof(hdr)
        if not hdr.dwFlags & B.WHDR_PREPARED:
            self.errors.append("write before prepare")
        if addr in self.playing:
            self.errors.append("header submitted twice")
        hdr.dwFlags &= ~WHDR_DONE
        self.playing.append(addr)
        if addr not in self.seen:
            self.seen.append(addr)
        return 0

    def waveOutReset(self, hwo):
        self.playing.clear()
        return 0

    def waveOutClose(self, hwo):
        return 0

    # ---- kernel32
    def CreateEventW(self, *args):
        return 1

    def CloseHandle(self, handle):
        return 1

    def WaitForSingleObject(self, event, ms):
        def done(count):
            for _ in range(min(count, len(self.playing))):
                hdr = B.WAVEHDR.from_address(self.playing.popleft())
                self.played.append(self._value(hdr))
                hdr.dwFlags |= WHDR_DONE

        if self.mode == "card":
            time.sleep(256 / B.SAMPLE_RATE)
            done(1)
            return 0
        if len(self.seen) < self.threshold:
            time.sleep(ms / 1000)            # копит всё, что дали, и молчит до таймаута
            done(len(self.playing))
            return B.WAIT_TIMEOUT
        time.sleep(2 * 256 / B.SAMPLE_RATE)  # затем отдаёт парами каждые десять мс
        done(2)
        return 0


def patched(device: Device):
    def loader(name, *args, **kwargs):
        return _WinDLL(device)

    return mock.patch.object(B.ctypes, "WinDLL", loader, create=True)


class _WinDLL:
    def __init__(self, device: Device) -> None:
        self.device = device

    def __getattr__(self, name):
        fn = _Fn(getattr(self.device, name))
        setattr(self, name, fn)
        return fn


@mock.patch.object(B, "ADAPT_SECONDS", 1.0)
@mock.patch.object(B, "ADAPT_SETTLE", 0.5)
class AudioQueue(unittest.TestCase):
    @contextmanager
    def running(self, mode: str):
        """Бэкенд на модели устройства; после выхода проверяет, что насос не упал."""
        device = Device(mode)
        engine = CountingEngine()
        backend = B.AudioBackend(engine)
        with patched(device):
            self.assertTrue(backend.start(), backend.error)
            try:
                yield backend, engine, device
            finally:
                healthy = backend.ok and not backend.error
                backend.stop()
        self.assertEqual(device.errors, [])
        self.assertTrue(healthy, backend.error)

    def test_sound_card_keeps_the_short_queue(self):
        with self.running("card") as (backend, _engine, device):
            time.sleep(1.6)
            self.assertEqual(backend.buffers, 6)
        self.assertEqual(len(device.seen), 6)

    def test_remote_audio_grows_the_queue_once(self):
        with self.running("rdp") as (backend, _engine, device):
            time.sleep(2.0)
            self.assertEqual(backend.buffers, 12)
            self.assertEqual(backend.latency_ms, 12 * 256 / 48000 * 1000)
            self.assertIn("12×256", backend.description)
        self.assertEqual(len(device.seen), 12)

    def test_order_survives_growing_the_queue(self):
        for mode in ("card", "rdp"):
            with self.subTest(mode=mode):
                with self.running(mode) as (_backend, engine, device):
                    time.sleep(1.6)
                played = device.played
                self.assertEqual(played, list(range(1, len(played) + 1)),
                                 "блоки прозвучали не по порядку, с пропуском или дважды")
                self.assertLessEqual(len(played), engine.counter)


if __name__ == "__main__":
    unittest.main()
