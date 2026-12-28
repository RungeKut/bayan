"""Полифонический синтезатор баяна.

Голос = один язычок (или несколько расстроенных язычков в регистре).
Все вычисления — векторные, поблочные: аудиопоток 48 кГц, блок 256.
"""

from __future__ import annotations

import math
import queue
import threading
from dataclasses import dataclass

import numpy as np

from .dsp import (
    SAMPLE_RATE,
    ReedTables,
    StereoReverb,
    cents_ratio,
    midi_to_freq,
    soft_clip,
)


@dataclass(frozen=True)
class ReedSpec:
    ratio: float      # множитель частоты (1.0, 2.0, 0.5 …)
    detune: float     # расстройка в центах
    gain: float
    pan: float        # -1 … +1


@dataclass(frozen=True)
class Register:
    name: str
    hint: str
    reeds: tuple[ReedSpec, ...]


REGISTERS: tuple[Register, ...] = (
    Register(
        "Баян",
        "три язычка · мягкий разлив",
        (
            ReedSpec(1.0, -6.0, 0.50, -0.65),
            ReedSpec(1.0, 6.0, 0.50, 0.65),
            ReedSpec(2.0, 0.0, 0.24, 0.0),
        ),
    ),
    Register(
        "Разлив",
        "широкое биение · цыганский",
        (
            ReedSpec(1.0, -15.0, 0.46, -0.8),
            ReedSpec(1.0, 15.0, 0.46, 0.8),
            ReedSpec(1.0, 0.0, 0.26, 0.0),
        ),
    ),
    Register(
        "Кларнет",
        "чистый голос · октава",
        (
            ReedSpec(1.0, 0.0, 0.62, 0.0),
            ReedSpec(2.0, 0.0, 0.26, 0.0),
        ),
    ),
    Register(
        "Фагот",
        "низкий голос · октава вниз",
        (
            ReedSpec(0.5, 0.0, 0.70, 0.0),
            ReedSpec(1.0, 0.0, 0.30, 0.0),
        ),
    ),
    Register(
        "Орган",
        "густой · три октавы",
        (
            ReedSpec(1.0, 0.0, 0.46, 0.0),
            ReedSpec(2.0, 0.0, 0.25, 0.0),
            ReedSpec(3.0, 0.0, 0.13, 0.0),
        ),
    ),
)

# Основной регистр каждого язычкового инструмента. Остальные регистры общие.
MAIN_REGISTERS = {
    "bayan": REGISTERS[0],
    "accordion": Register("Аккордеон", "два язычка в унисон с разливом",
                          (ReedSpec(1, 0, .64, -.30), ReedSpec(1, 8, .42, .45))),
    "garmon": Register("Гармонь", "унисон с верхним октавным голосом",
                       (ReedSpec(1, 0, .62, -.12), ReedSpec(2, 2, .34, .15))),
}

MAX_VOICES = 48


class _Reed:
    __slots__ = ("table", "inc", "gl", "gr", "phase")

    def __init__(self, table: np.ndarray, inc: float, gl: float, gr: float) -> None:
        self.table = table
        self.inc = inc
        self.gl = gl
        self.gr = gr
        self.phase = 0.0


class _Voice:
    __slots__ = (
        "uid", "midi", "reeds", "env", "target", "tau",
        "age", "releasing", "w1", "w2", "p1", "p2", "piano_freq", "gain",
    )

    def __init__(self, midi: int) -> None:
        self.uid = ""
        self.midi = midi
        self.reeds: list[_Reed] = []
        self.env = 0.0
        self.target = 1.0
        self.tau = 0.012
        self.age = 0
        self.releasing = False
        self.w1 = 0.0
        self.w2 = 0.0
        self.p1 = 0.0
        self.p2 = 0.0
        self.piano_freq = 0.0
        self.gain = 1.0


class SynthEngine:
    """Движок: команды из UI складываются в очередь, звук считается в аудиопотоке."""

    def __init__(self, fs: int = SAMPLE_RATE, block: int = 256) -> None:
        self.fs = fs
        self.block = block
        self.tables = ReedTables(fs)
        self.reverb = StereoReverb(fs, block)

        self._cmd: "queue.SimpleQueue[tuple]" = queue.SimpleQueue()
        self._voices: list[_Voice] = []
        self._rng = np.random.default_rng(0x51A7)
        self._t = np.arange(0, block + 2, dtype=np.float64)
        self._pos = 0
        self._decay_cache: dict[tuple[float, int], np.ndarray] = {}

        self.instrument_id = "bayan"
        self.register_index = 0
        self.volume = 0.8
        self.reverb_mix = 0.28
        self._gain = 0.0
        self._air = 0.0
        self._accent = 1.0
        self._accent_target = 1.0

        self._rec_lock = threading.Lock()
        self._rec_on = False
        self._rec_chunks: list[np.ndarray] = []

        # Последний блок для осциллографа (моно, до мастера).
        self.scope = np.zeros(1024, dtype=np.float32)
        self.scope_pos = 0

    # ------------------------------------------------------------------ API

    def note_on(self, uid: str, midi: int, gain: float = 1.0) -> None:
        self._cmd.put(("on", uid, int(midi), float(gain)))

    def note_off(self, uid: str) -> None:
        self._cmd.put(("off", uid))

    def chord_on(self, uid: str, notes, gain: float = 1.0) -> None:
        notes = tuple(notes)
        if notes:
            self._cmd.put(("chord", uid, notes, gain / math.sqrt(len(notes))))

    def all_notes_off(self) -> None:
        self._cmd.put(("off_all",))

    def set_register(self, index: int) -> None:
        self._cmd.put(("register", int(index)))

    def set_volume(self, value: float) -> None:
        self._cmd.put(("volume", float(value)))

    def set_reverb(self, value: float) -> None:
        self._cmd.put(("reverb", float(value)))

    def set_instrument(self, instrument_id: str) -> None:
        self._cmd.put(("instrument", instrument_id))

    def set_accent(self, on: bool) -> None:
        self._cmd.put(("accent", bool(on)))

    @property
    def active_voices(self) -> int:
        return len(self._voices)

    @property
    def air(self) -> float:
        return self._air

    # ---------------------------------------------------------- запись в WAV

    def record_start(self) -> None:
        with self._rec_lock:
            self._rec_chunks = []
            self._rec_on = True

    def record_stop(self) -> np.ndarray | None:
        with self._rec_lock:
            if not self._rec_on:
                return None
            self._rec_on = False
            if not self._rec_chunks:
                return None
            data = np.concatenate(self._rec_chunks)
            self._rec_chunks = []
        return data

    @property
    def recording(self) -> bool:
        return self._rec_on

    # -------------------------------------------------------------- рендеринг

    def render(self, frames: int) -> np.ndarray:
        self._drain_commands()
        n = frames
        if n <= 0:
            return np.zeros((0, 2), dtype=np.float32)
        if n > self.block:
            n = self.block

        t = self._t[: n + 1]
        t_abs = self._pos + t

        # Активность меха: растёт, когда есть нажатые клавиши.
        sounding = sum(1 for v in self._voices if not v.releasing)
        air_target = min(1.0, sounding / 4.0)
        self._air += (air_target - self._air) * 0.06

        left = np.zeros(n, dtype=np.float32)
        right = np.zeros(n, dtype=np.float32)

        dead: list[_Voice] = []
        for voice in self._voices:
            if voice.releasing and voice.env < 0.0012:
                dead.append(voice)
                continue

            decay = self._decay(voice.tau, n)
            env = voice.target + (voice.env - voice.target) * decay
            voice.env = float(env[-1])
            if voice.env < 1e-5 and voice.target == 0.0:
                dead.append(voice)
                continue

            age = voice.age
            voice.age += n
            if voice.piano_freq:
                # Удар струны: верхние частичные затухают быстрее основного тона.
                seconds = (age + t[:-1]) / self.fs
                angle = 2 * math.pi * voice.piano_freq * seconds
                signal = np.zeros(n)
                for h, level, decay_rate in ((1, .42, .72), (2, .21, 1.4),
                                              (3, .095, 2.4), (4, .055, 3.5)):
                    if h * voice.piano_freq < self.fs * .45:
                        signal += level * np.sin(h * angle) * np.exp(-seconds * decay_rate)
                signal *= voice.gain * env[:-1]
                left += signal
                right += signal
                if age > 12 * self.fs:
                    dead.append(voice)
                continue

            # Медленный «дрейф» строя: живой, не идеально ровный язычок.
            dev = (0.0007 / voice.w1) * (
                math.cos(voice.p1) - np.cos(voice.w1 * t_abs + voice.p1)
            ) + (0.0004 / voice.w2) * (
                math.cos(voice.p2) - np.cos(voice.w2 * t_abs + voice.p2)
            )

            for reed in voice.reeds:
                # dev — медленный дрейф строя. Важно вычитать dev[0]:
                # иначе на каждом блоке фаза «прыгает» и слышен треск.
                phase = reed.phase + reed.inc * (t + (dev - dev[0]))
                reed.phase = float(phase[-1] % 1.0)
                phase -= np.floor(phase)
                pos = phase[:-1] * (reed.table.shape[0] - 1)
                i0 = pos.astype(np.int32)
                frac = pos - i0
                s = reed.table[i0] + (reed.table[i0 + 1] - reed.table[i0]) * frac
                s *= env[:-1]

                left += s * reed.gl
                right += s * reed.gr

        if dead:
            dead_set = {id(v) for v in dead}
            self._voices = [v for v in self._voices if id(v) not in dead_set]

        # Мех и акцент слегка двигают громкость и «дыхание».
        self._accent += (self._accent_target - self._accent) * 0.25
        energy = sum((v.gain * v.env) ** 2 for v in self._voices)
        headroom = 0.70 / math.sqrt(max(1.0, energy))
        target_gain = self.volume ** 1.35 * self._accent * headroom
        gain = np.linspace(self._gain, target_gain, n, dtype=np.float32)
        self._gain = target_gain

        send = (left + right) * np.float32(0.25)
        wet_l, wet_r = self.reverb.process(send)
        out = np.empty((n, 2), dtype=np.float32)
        out[:, 0] = soft_clip((left + wet_l * self.reverb_mix) * gain)
        out[:, 1] = soft_clip((right + wet_r * self.reverb_mix) * gain)

        # Осциллограф — финальный сигнал.
        sc = (out[:, 0] + out[:, 1]) * 0.5
        start = self.scope_pos
        end = start + n
        if end <= self.scope.shape[0]:
            self.scope[start:end] = sc
        else:
            k = self.scope.shape[0] - start
            self.scope[start:] = sc[:k]
            self.scope[: n - k] = sc[k:]
        self.scope_pos = end % self.scope.shape[0]

        self._pos += n
        if self._rec_on:
            with self._rec_lock:
                self._rec_chunks.append(
                    np.clip(out, -1.0, 1.0).astype(np.float32).copy()
                )
        return out

    def scope_snapshot(self) -> np.ndarray:
        p = self.scope_pos
        return np.concatenate((self.scope[p:], self.scope[:p]))

    # -------------------------------------------------------------- внутреннее

    def _decay(self, tau: float, n: int) -> np.ndarray:
        key = (round(tau, 5), n)
        arr = self._decay_cache.get(key)
        if arr is None:
            arr = np.exp(-np.arange(0, n + 1, dtype=np.float64) / (self.fs * tau))
            if len(self._decay_cache) > 64:
                self._decay_cache.clear()
            self._decay_cache[key] = arr
        return arr

    def _drain_commands(self) -> None:
        while True:
            try:
                cmd = self._cmd.get_nowait()
            except queue.Empty:
                break
            kind = cmd[0]
            if kind == "on":
                self._start_voice(cmd[1], cmd[2], cmd[3])
            elif kind == "chord":
                for midi in cmd[2]:
                    self._start_voice(cmd[1], midi, cmd[3])
            elif kind == "instrument":
                self.instrument_id = cmd[1]
            elif kind == "off":
                self._release_uid(cmd[1])
            elif kind == "off_all":
                for v in self._voices:
                    v.releasing = True
                    v.target = 0.0
                    v.tau = 0.02
            elif kind == "register":
                self.register_index = max(0, min(len(REGISTERS) - 1, cmd[1]))
            elif kind == "volume":
                self.volume = max(0.0, min(1.0, cmd[1]))
            elif kind == "reverb":
                self.reverb_mix = max(0.0, min(1.0, cmd[1]))
            elif kind == "accent":
                self._accent_target = 1.32 if cmd[1] else 1.0

    def _start_voice(self, uid: str, midi: int, gain: float) -> None:
        reg = REGISTERS[self.register_index]
        if self.register_index == 0:
            reg = MAIN_REGISTERS.get(self.instrument_id, reg)
        f0 = midi_to_freq(midi)
        norm = math.sqrt(sum(r.gain * r.gain for r in reg.reeds)) or 1.0

        voice = _Voice(midi)
        voice.uid = uid
        voice.gain = gain
        if self.instrument_id == "piano":
            voice.piano_freq = f0
            voice.tau = 0.003
        voice.w1 = 2 * math.pi * (0.55 + self._rng.random() * 0.35) / self.fs
        voice.w2 = 2 * math.pi * (1.05 + self._rng.random() * 0.5) / self.fs
        voice.p1 = float(self._rng.random() * 2 * math.pi)
        voice.p2 = float(self._rng.random() * 2 * math.pi)
        voice.age = 0

        for spec in (() if voice.piano_freq else reg.reeds):
            ratio = spec.ratio
            # «Фагот» на самых низких басах не опускаем ещё на октаву.
            if ratio < 1.0 and midi < 48:
                ratio = 1.0
            freq = f0 * ratio * cents_ratio(spec.detune)
            table = self.tables.table_for_freq(freq)
            inc = freq / self.fs
            pan = spec.pan
            gl = math.cos((pan + 1.0) * math.pi / 4.0)
            gr = math.sin((pan + 1.0) * math.pi / 4.0)
            g = spec.gain / norm * gain
            voice.reeds.append(_Reed(table, inc, gl * g, gr * g))

        if len(self._voices) >= MAX_VOICES:
            # «Уводим» самый тихий голос в затухание.
            victim = min(self._voices, key=lambda v: v.env)
            victim.releasing = True
            victim.target = 0.0
            victim.tau = 0.01
            if len(self._voices) >= MAX_VOICES + 6:
                self._voices.remove(victim)

        self._voices.append(voice)

    def _release_uid(self, uid: str) -> None:
        for v in self._voices:
            if v.uid == uid and not v.releasing:
                v.releasing = True
                v.target = 0.0
                v.tau = 0.045 if v.midi >= 52 else 0.06
