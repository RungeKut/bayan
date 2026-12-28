"""Вывод звука.

Основной путь — Windows waveOut (winmm) через ctypes: минимум зависимостей,
приемлемая задержка 20–30 мс. Если аудиоустройства нет, включается
«тихий» режим: движок продолжает считать звук, интерфейс и осциллограф живут.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import threading
import time
from collections import deque

import numpy as np

from .dsp import SAMPLE_RATE

WAVE_FORMAT_PCM = 1
WAVE_MAPPER = 0xFFFFFFFF
CALLBACK_EVENT = 0x00050000
WHDR_DONE = 0x00000001
WHDR_PREPARED = 0x00000002
WAIT_TIMEOUT = 0x102

# Некоторые устройства — прежде всего «Удалённое аудио» сеанса RDP — отдают
# буферы пачками и ровно только при длинной очереди. Насос смотрит, как
# возвращаются буферы в первые секунды, и добавляет в очередь ещё порцию.
ADAPT_SECONDS = 3.0      # окно подстройки после запуска — пока звучит тишина
ADAPT_SETTLE = 1.5       # и ещё столько после каждой добавленной порции
ADAPT_SKIP = 4           # разгон устройства: первые пробуждения не считаются
MAX_BUFFERS = 24


class WAVEFORMATEX(ctypes.Structure):
    _fields_ = [
        ("wFormatTag", wt.WORD),
        ("nChannels", wt.WORD),
        ("nSamplesPerSec", wt.DWORD),
        ("nAvgBytesPerSec", wt.DWORD),
        ("nBlockAlign", wt.WORD),
        ("wBitsPerSample", wt.WORD),
        ("cbSize", wt.WORD),
    ]


class WAVEHDR(ctypes.Structure):
    _fields_ = [
        ("lpData", ctypes.c_void_p),
        ("dwBufferLength", wt.DWORD),
        ("dwBytesRecorded", wt.DWORD),
        ("dwUser", ctypes.c_size_t),
        ("dwFlags", wt.DWORD),
        ("dwLoops", wt.DWORD),
        ("lpNext", ctypes.c_void_p),
        ("reserved", ctypes.c_size_t),
    ]


class AudioBackend:
    """Небольшая обёртка над waveOut с фоновым «насосом» буферов."""

    def __init__(self, engine, fs: int = SAMPLE_RATE, block: int = 256, buffers: int = 6) -> None:
        self.engine = engine
        self.fs = fs
        self.block = block
        self.buffers = max(2, buffers)
        self.portion = self.buffers          # столько буферов добавляет одна подстройка
        self.ok = False
        self.error = ""
        self._thread: threading.Thread | None = None
        self._running = False
        self._hwo = ctypes.c_void_p()
        self._event = None
        self._chunks: list[ctypes.Array] = []
        self._headers: list[WAVEHDR] = []
        self._winmm = None

    # ---------------------------------------------------------------- запуск

    def start(self) -> bool:
        try:
            self._open_waveout()
        except Exception as exc:  # noqa: BLE001
            self.error = f"{exc}"
            self._cleanup()
            return False

        self._running = True
        self._thread = threading.Thread(target=self._pump, name="audio-pump", daemon=True)
        self.ok = True
        self._thread.start()
        return True

    def _open_waveout(self) -> None:
        winmm = ctypes.WinDLL("winmm")
        self._winmm = winmm
        winmm.waveOutOpen.argtypes = [
            ctypes.POINTER(ctypes.c_void_p),
            wt.UINT,
            ctypes.POINTER(WAVEFORMATEX),
            ctypes.c_size_t,
            ctypes.c_size_t,
            wt.DWORD,
        ]
        winmm.waveOutOpen.restype = wt.UINT
        winmm.waveOutWrite.argtypes = [ctypes.c_void_p, ctypes.POINTER(WAVEHDR), wt.UINT]
        winmm.waveOutWrite.restype = wt.UINT
        winmm.waveOutPrepareHeader.argtypes = [ctypes.c_void_p, ctypes.POINTER(WAVEHDR), wt.UINT]
        winmm.waveOutPrepareHeader.restype = wt.UINT
        winmm.waveOutUnprepareHeader.argtypes = [ctypes.c_void_p, ctypes.POINTER(WAVEHDR), wt.UINT]
        winmm.waveOutUnprepareHeader.restype = wt.UINT
        winmm.waveOutReset.argtypes = [ctypes.c_void_p]
        winmm.waveOutReset.restype = wt.UINT
        winmm.waveOutClose.argtypes = [ctypes.c_void_p]
        winmm.waveOutClose.restype = wt.UINT

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateEventW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.BOOL, wt.LPCWSTR]
        kernel32.CreateEventW.restype = wt.HANDLE
        self._event = kernel32.CreateEventW(None, False, False, None)
        if not self._event:
            raise OSError("CreateEvent failed")

        fmt = WAVEFORMATEX(
            wFormatTag=WAVE_FORMAT_PCM,
            nChannels=2,
            nSamplesPerSec=self.fs,
            nAvgBytesPerSec=self.fs * 4,
            nBlockAlign=4,
            wBitsPerSample=16,
            cbSize=0,
        )
        res = winmm.waveOutOpen(
            ctypes.byref(self._hwo),
            wt.UINT(WAVE_MAPPER),
            ctypes.byref(fmt),
            ctypes.c_size_t(self._event),
            0,
            wt.DWORD(CALLBACK_EVENT),
        )
        if res != 0:
            raise OSError(f"waveOutOpen error {res}")

        self._chunks = []
        self._headers = []
        for _ in range(self.buffers):
            nbytes = self.block * 4
            chunk = ctypes.create_string_buffer(nbytes)
            self._chunks.append(chunk)
            hdr = WAVEHDR()
            hdr.lpData = ctypes.addressof(chunk)
            hdr.dwBufferLength = nbytes
            self._headers.append(hdr)
            if winmm.waveOutPrepareHeader(self._hwo, ctypes.byref(hdr), ctypes.sizeof(hdr)) != 0:
                raise OSError("waveOutPrepareHeader failed")

    # ---------------------------------------------------------------- насос

    def _fill(self, index: int) -> None:
        data = self.engine.render(self.block)
        pcm = np.clip(data, -1.0, 1.0)
        pcm = (pcm * 32767.0).astype("<i2")
        chunk = self._chunks[index]
        ctypes.memmove(ctypes.addressof(chunk), pcm.tobytes(), pcm.nbytes)

    def _new_buffer(self) -> int:
        """Очередной буфер: память, заголовок, звук — и в очередь устройства."""
        winmm = self._winmm
        nbytes = self.block * 4
        chunk = ctypes.create_string_buffer(nbytes)
        hdr = WAVEHDR()
        hdr.lpData = ctypes.addressof(chunk)
        hdr.dwBufferLength = nbytes
        if winmm.waveOutPrepareHeader(self._hwo, ctypes.byref(hdr), ctypes.sizeof(hdr)) != 0:
            raise OSError("waveOutPrepareHeader failed")
        index = len(self._chunks)
        self._chunks.append(chunk)
        self._headers.append(hdr)
        self.buffers = len(self._headers)
        self._fill(index)
        result = winmm.waveOutWrite(self._hwo, ctypes.byref(hdr), ctypes.sizeof(hdr))
        if result:
            raise OSError(f"waveOutWrite error {result}")
        return index

    def _pump(self) -> None:
        winmm = self._winmm
        assert winmm is not None
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
        try:
            def submit(i: int) -> None:
                self._fill(i)
                hdr = self._headers[i]
                result = winmm.waveOutWrite(self._hwo, ctypes.byref(hdr), ctypes.sizeof(hdr))
                if result:
                    raise OSError(f"waveOutWrite error {result}")

            for i in range(self.buffers):
                submit(i)
            # Устройство играет буферы в том порядке, в каком они отданы, — и в
            # нём же возвращает. Один сигнал может означать завершение нескольких
            # буферов, в том числе по обе стороны конца очереди: порядок семплов
            # сохраняет deque, а не кольцо индексов — подстройка вставляет
            # новые буферы в конец той же очереди.
            order = deque(range(self.buffers))
            deadline = time.monotonic() + ADAPT_SECONDS
            seen = late = 0
            while self._running:
                timed_out = kernel32.WaitForSingleObject(self._event, 50) == WAIT_TIMEOUT
                ready = 0
                while self._running and self._headers[order[0]].dwFlags & WHDR_DONE:
                    submit(order[0])
                    order.rotate(-1)
                    ready += 1
                if time.monotonic() >= deadline:
                    continue
                seen += 1
                # Пробуждение по таймауту или сразу пол-очереди — устройство
                # копит данные и уже сыграло всё, что ему дали.
                late += timed_out or ready > len(order) // 2
                if seen >= ADAPT_SKIP and late * 2 >= seen and len(order) < MAX_BUFFERS:
                    for _ in range(min(self.portion, MAX_BUFFERS - len(order))):
                        order.append(self._new_buffer())
                    deadline = time.monotonic() + ADAPT_SETTLE
                    seen = late = 0
        except Exception as exc:
            self.error = str(exc)
            self.ok = False

    # ---------------------------------------------------------------- стоп

    def stop(self) -> None:
        self._running = False
        self._cleanup()
        self.ok = False

    def _cleanup(self) -> None:
        thread = self._thread
        self._thread = None
        if thread is not None and thread.is_alive():
            thread.join(timeout=0.4)
        if self._winmm is not None and self._hwo:
            try:
                self._winmm.waveOutReset(self._hwo)
                for hdr in self._headers:
                    self._winmm.waveOutUnprepareHeader(
                        self._hwo, ctypes.byref(hdr), ctypes.sizeof(hdr)
                    )
                self._winmm.waveOutClose(self._hwo)
            except Exception:  # noqa: BLE001
                pass
        self._hwo = ctypes.c_void_p()
        self._headers = []
        self._chunks = []
        if self._event:
            ctypes.WinDLL("kernel32").CloseHandle(wt.HANDLE(self._event))
            self._event = None

    @property
    def latency_ms(self) -> float:
        return self.buffers * self.block / self.fs * 1000.0

    @property
    def description(self) -> str:
        if self.ok:
            return f"{self.fs // 1000} кГц · {self.buffers}×{self.block} · ~{self.latency_ms:.0f} мс"
        return "тихий режим"


class SilentBackend:
    """Заглушка для тестов и машин без звуковой карты."""

    def __init__(self, engine, fs: int = SAMPLE_RATE, block: int = 256) -> None:
        self.engine = engine
        self.fs = fs
        self.block = block
        self.buffers = 2
        self.ok = False
        self.error = "silent"
        self._running = False
        self._thread: threading.Thread | None = None

    def start(self) -> bool:
        self._running = True
        self._thread = threading.Thread(target=self._loop, name="silent-pump", daemon=True)
        self._thread.start()
        return True

    def _loop(self) -> None:
        period = self.block / self.fs
        next_at = time.perf_counter()
        while self._running:
            self.engine.render(self.block)
            next_at += period
            delay = next_at - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            else:
                next_at = time.perf_counter()

    def stop(self) -> None:
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=0.3)
            self._thread = None

    @property
    def latency_ms(self) -> float:
        return self.buffers * self.block / self.fs * 1000.0

    @property
    def description(self) -> str:
        return "тихий режим"
