"""Маршрутизация нажатий: устройство → рука → нота/аккорд."""

from __future__ import annotations

import time
from collections import Counter
from typing import Callable

from .engine import MAIN_REGISTERS, REGISTERS, SynthEngine
from .instruments import (
    BAYAN_ROWS,
    BY_ID,
    INSTRUMENTS,
    KEY_CAPS,
    SHIFT_MAX,
    LeftCell,
    left_layout,
    left_shift_step,
    right_kind,
    right_layout,
    right_shift_step,
)
from .layout import (
    CONTROL_KEYS,
    KIND_TITLE,
    OCTAVE_MAX,
    OCTAVE_MIN,
    RIGHT_MAP,
    note_name,
)
from .rawinput import KeyboardDevice, neutralize_capslock


def _plural(number: int, one: str, few: str, many: str) -> str:
    n, n1 = abs(number) % 100, abs(number) % 10
    if 10 < n < 20:
        return many
    return one if n1 == 1 else few if 1 < n1 < 5 else many


def _shift_text(shift: int, one: str, few: str, many: str) -> str:
    if shift == 0:
        return "исходное"
    return f"{'+' if shift > 0 else '−'}{abs(shift)} " + _plural(shift, one, few, many)


class Router:
    def __init__(self, engine: SynthEngine) -> None:
        self.engine = engine
        self.devices: list[KeyboardDevice] = []
        self.hand_of: dict[str, str] = {}
        self.binding_hand: str | None = None
        self.binding_done = False
        self.octave = 4
        self.register = 0
        self.background = False
        self.window_active = True

        self.instrument_id = "bayan"
        self.variant = "b"
        self.rows = BAYAN_ROWS[1]
        self.left_window = 0          # окно рядов левой руки, кнопка под клавиатурой (0 или 1)
        self.right_window = 0
        self.left_mirror = False      # кнопка «ЗЕРКАЛО»: сетка отражена слева направо
        self.right_mirror = False
        self.left_shift = 0           # окно клавиатуры, сдвиг в кнопках
        self.right_shift = 0
        self.left_view = left_layout("bayan", 0, 0)
        self.right_kind = "bayan"
        self.right_keys = right_layout("bayan", "b", self.rows, 0, 0)
        self._left_map: dict[int, tuple[int, int]] = {}
        self._left_cells: dict[tuple[int, int], LeftCell] = {}
        self._right_map: dict[int, int] = {}
        self._key_uid: dict[str, int] = {}

        self.pressed: dict[str, list[int]] = {}
        self.notes: Counter[int] = Counter()
        self.left_uid: dict[str, tuple[int, int]] = {}
        self.last_chord: dict | None = None
        self.last_note: int | None = None
        self._accent_uids: set[str] = set()
        self._flash: dict[str, float] = {}
        self._unknown_warned: set[str] = set()
        self._last_octave_change = 0.0
        self._last_bound_path: str | None = None
        self._last_bound_at = 0.0

        self.on_assigned: Callable[[str, str], None] | None = None
        self.on_message: Callable[[str], None] | None = None

        self._rebuild()

    # ------------------------------------------------------------- устройства

    def set_devices(self, devices: list[KeyboardDevice]) -> None:
        paths = {device.path for device in devices}
        for device in self.devices:
            if device.path not in paths:
                for uid in tuple(self.pressed):
                    if uid.startswith(device.path + "#"):
                        self._note_up(uid)
                self._key(device.path, False, 0x39, False)
        self.devices = list(devices)

    def add_device(self, device: KeyboardDevice) -> None:
        for i, d in enumerate(self.devices):
            if d.path == device.path:
                self.devices[i] = device
                return
        self.devices.append(device)

    def assign(self, hand: str, path: str) -> bool:
        other = "right" if hand == "left" else "left"
        if self.hand_of.get(path) == other:
            self.emit("Эта клавиатура уже занята другой рукой — нужна вторая")
            return False
        for p, h in list(self.hand_of.items()):
            if h == hand:
                del self.hand_of[p]
        self.hand_of[path] = hand
        self.binding_hand = None
        self.binding_done = True
        self._last_bound_path = path
        self._last_bound_at = time.monotonic()
        if self.on_assigned:
            self.on_assigned(hand, path)
        return True

    def force_assign(self, hand: str, path: str) -> None:
        for p, h in list(self.hand_of.items()):
            if h == hand or p == path:
                del self.hand_of[p]
        self.hand_of[path] = hand
        self.binding_hand = None
        self.binding_done = True
        if self.on_assigned:
            self.on_assigned(hand, path)

    def path_of(self, hand: str) -> str | None:
        for path, h in self.hand_of.items():
            if h == hand:
                return path
        return None

    def device_of(self, hand: str) -> KeyboardDevice | None:
        path = self.path_of(hand)
        if path is None:
            return None
        for d in self.devices:
            if d.path == path:
                return d
        return None

    def start_binding(self, hand: str) -> None:
        self.release_all()
        self.binding_hand = hand
        self.binding_done = False

    def cancel_binding(self) -> None:
        self.binding_hand = None

    # ------------------------------------------------------------- настройки

    def set_octave(self, value: int) -> None:
        value = max(OCTAVE_MIN, min(OCTAVE_MAX, int(value)))
        if value != self.octave:
            self.octave = value
            self.emit(f"Октава: C{value}")

    def shift_octave(self, delta: int) -> None:
        self.set_octave(self.octave + delta)

    def set_register(self, index: int) -> None:
        index = max(0, min(len(REGISTERS) - 1, int(index)))
        if index != self.register:
            self.register = index
            self.engine.set_register(index)
            reg = REGISTERS[index] if index else MAIN_REGISTERS.get(self.instrument_id, REGISTERS[0])
            self.emit(f"Тембр: {reg.name}")

    def shift_register(self, delta: int) -> None:
        self.set_register((self.register + delta) % len(REGISTERS))

    # ------------------------------------------------------------- инструмент

    @property
    def instrument(self):
        return BY_ID.get(self.instrument_id, INSTRUMENTS[0])

    def set_instrument(self, instrument_id: str, variant: str | None = None,
                       left_window: int | None = None, notify: bool = True) -> None:
        ins = BY_ID.get(instrument_id, INSTRUMENTS[0])
        self.release_all()
        self.last_chord = None
        self.last_note = None
        self.instrument_id = ins.id
        self.engine.set_instrument(ins.id)

        variants = [key for key, _ in ins.variants]
        if not variants:
            self.variant = ""
        elif variant in variants:
            self.variant = variant
        else:
            self.variant = variants[0]

        if left_window is not None:
            self.left_window = 1 if left_window else 0
        if ins.left_kind != "stradella":
            self.left_window = 0
        if ins.right_kind != "bayan" or self.rows != 5:
            self.right_window = 0
        # Сдвиг без шага (хромка, левые пары гармони) ничего не значит.
        if right_shift_step(ins.id, self.variant) == 0:
            self.right_shift = 0
        if left_shift_step(ins.id) == 0:
            self.left_shift = 0

        self._rebuild()
        if notify:
            self.emit(f"Инструмент: {ins.name}")

    def set_variant(self, variant: str) -> None:
        ins = self.instrument
        variants = [key for key, _ in ins.variants]
        if variant in variants and variant != self.variant:
            self.release_all()
            self.variant = variant
            self._rebuild()

    def set_rows(self, rows: int) -> None:
        """Число рядов правой руки баяна: 3, 4 или 5."""
        rows = min(BAYAN_ROWS, key=lambda n: abs(n - rows))
        if rows != self.rows:
            self.release_all()
            self.rows = rows
            self.right_window = 0
            self._rebuild()

    def set_left_window(self, window: int) -> None:
        """Окно рядов левой руки (кнопка «1–4 ⇄»): 0 — терция…минор, 1 — бас…септима."""
        window = 1 if window else 0
        if self.instrument.left_kind == "stradella" and self.left_window != window:
            self.left_window = window
            self._rebuild()

    def set_right_window(self, window: int) -> None:
        """Окно рядов пятирядного баяна: 0 — ряды 1–4, 1 — ряды 2–5."""
        window = 1 if window else 0
        if self.right_kind == "bayan" and self.rows == 5 and self.right_window != window:
            self.right_window = window
            self._rebuild()

    def set_left_mirror(self, on: bool) -> None:
        """Зеркало сетки левой руки: фа у левого края, квинты идут вправо."""
        on = bool(on)
        if self.left_mirror != on:
            self.release_all()
            self.left_mirror = on
            self._rebuild()
            self.emit("Левая рука: " + ("квинты слева направо" if on else "квинты справа налево"))

    def set_right_mirror(self, on: bool) -> None:
        """Зеркало сетки правой руки: ноты ряда идут в обратном порядке."""
        on = bool(on)
        if self.right_mirror != on:
            self.release_all()
            self.right_mirror = on
            self._rebuild()
            self.emit("Правая рука: " + ("сетка отражена" if on else "сетка как на инструменте"))

    def set_right_shift(self, shift: int) -> None:
        """Сдвинуть окно правой руки по виртуальной клавиатуре на ``shift`` кнопок."""
        shift = max(-SHIFT_MAX, min(SHIFT_MAX, int(shift)))
        if right_shift_step(self.instrument_id, self.variant) == 0:
            shift = 0
        if shift != self.right_shift:
            self.release_all()
            self.right_shift = shift
            self._rebuild()
            self.emit("Правая рука: окно " + _shift_text(shift, "клавиша", "клавиши", "клавиш"))

    def set_left_shift(self, shift: int) -> None:
        """Сдвинуть окно левой руки по квинтовому кругу на ``shift`` колонок."""
        shift = max(-SHIFT_MAX, min(SHIFT_MAX, int(shift)))
        if left_shift_step(self.instrument_id) == 0:
            shift = 0
        if shift != self.left_shift:
            self.release_all()
            self.left_shift = shift
            self._rebuild()
            self.emit("Левая рука: окно " + _shift_text(shift, "колонка", "колонки", "колонок"))

    def _rebuild(self) -> None:
        self.left_view = left_layout(self.instrument_id, self.left_window, self.left_shift,
                                     self.left_mirror)
        self.right_kind = right_kind(self.instrument_id)
        self.right_keys = right_layout(self.instrument_id, self.variant, self.rows,
                                       self.right_window, self.right_shift, self.right_mirror)
        self._left_map = {}
        self._left_cells = {}
        for row_index, row in enumerate(self.left_view.rows):
            for cell in row.cells:
                self._left_cells[row_index, cell.col] = cell
            if row.codes:
                # Клавиши ряда — первые кнопки ряда сетки, дальше кнопки только мышью.
                for code, cell in zip(row.codes, row.cells[:len(row.codes)], strict=True):
                    self._left_map[code] = (row_index, cell.col)
        self._right_map = {key.code: key.semi for key in self.right_keys
                           if key.code is not None}


    # ------------------------------------------------------------- события

    def handle(self, event: tuple) -> None:
        kind = event[0]
        if kind == "devices":
            self.set_devices(list(event[1]))
        elif kind == "new_device":
            self.add_device(event[1])
        elif kind == "key":
            _, path, ext, code, _vk, down = event
            self._key(path, bool(ext), int(code), bool(down))

    def _key(self, path: str, ext: bool, code: int, down: bool) -> None:
        self._flash[path] = time.monotonic()

        # Отпускание принадлежит первоначальному нажатию даже при переназначении.
        uid = f"{path}#{int(ext)}#{code}"
        if not down and uid in self.pressed:
            self._note_up(uid)
            return
        if self.binding_hand is not None:
            if down:
                if (path == self._last_bound_path
                        and time.monotonic() - self._last_bound_at < 0.8):
                    return
                hand = self.binding_hand
                if self.assign(hand, path):
                    dev = next((d for d in self.devices if d.path == path), None)
                    self.emit(f"{'Левая' if hand == 'left' else 'Правая'} рука: {dev.label if dev else 'клавиатура'}")
            return

        action = CONTROL_KEYS.get((1 if ext else 0, code))
        if action:
            if action == "accent":
                if down and (path not in self.hand_of or not (self.window_active or self.background)):
                    return
                if down:
                    self._accent_uids.add(path)
                else:
                    self._accent_uids.discard(path)
                self.engine.set_accent(bool(self._accent_uids))
                return
            if not down:
                return
            if not self.window_active:
                return
            if action == "octave_down":
                self.shift_octave(-1)
            elif action == "octave_up":
                self.shift_octave(1)
            elif action == "register_next":
                if self.instrument_id != "piano":
                    self.shift_register(1)
            elif action == "register_prev":
                if self.instrument_id != "piano":
                    self.shift_register(-1)
            return

        hand = self.hand_of.get(path)
        if hand is None:
            if down and path not in self._unknown_warned:
                self._unknown_warned.add(path)
                self.emit("Клавиатура не назначена — нажмите на карточку руки внизу")
            return

        if not self.background and not self.window_active and down:
            return

        if ext:
            return
        if down:
            if uid in self.pressed:
                return
            # Caps Lock переключает регистр Windows — возвращаем как было,
            # чтобы игровая клавиша не мешала потом печатать.
            if code == KEY_CAPS:
                neutralize_capslock()
            if hand == "left":
                info = self._left_map.get(code)
                if info is not None:
                    self._left_down(uid, *info)
            else:
                self._right_down(uid, code)
        else:
            self._note_up(uid)

    def _left_down(self, uid: str, row: int, col: int) -> None:
        cell = self._left_cells.get((row, col))
        if cell is None:
            return
        gain = 1.0 if cell.kind in ("bass", "third") else 0.9
        self.engine.chord_on(uid, cell.notes, gain=gain)
        self.pressed[uid] = list(cell.notes)
        self.left_uid[uid] = (row, col)
        self.last_chord = {
            "root": cell.label,
            "kind": cell.kind,
            "title": KIND_TITLE[cell.kind],
            "label": cell.label,
            "notes": [note_name(n) for n in cell.notes],
        }

    def _right_down(self, uid: str, code: int) -> None:
        base = 12 * (self.octave + 1)
        if self.right_kind == "piano":
            offset = RIGHT_MAP.get(code)
            if offset is None:
                return
            midi = base + offset + self.right_shift      # фортепиано: кнопка = полутон
        else:
            semi = self._right_map.get(code)
            if semi is None:
                return
            midi = base + semi
        if not (0 <= midi <= 127):
            return
        self.engine.note_on(uid, midi)
        self.pressed[uid] = [midi]
        self._key_uid[uid] = code
        self.notes[midi] += 1
        self.last_note = midi

    def _note_up(self, uid: str) -> None:
        notes = self.pressed.pop(uid, None)
        self.engine.note_off(uid)
        self._key_uid.pop(uid, None)
        left = self.left_uid.pop(uid, None)
        if notes and left is None:
            for midi in notes:
                if self.notes[midi] > 0:
                    self.notes[midi] -= 1
                    if self.notes[midi] == 0:
                        del self.notes[midi]

    @property
    def left_active(self) -> set[tuple[int, int]]:
        """Координаты (ряд, колонка) удерживаемых кнопок левой руки."""
        return set(self.left_uid.values())

    @property
    def right_pressed_codes(self) -> set[int]:
        """Физические клавиши правой руки, которые звучат прямо сейчас."""
        return {code for uid, code in self._key_uid.items() if uid in self.pressed}

    def mouse_left_down(self, row: int, col: int) -> str:
        uid = f"mouse-left#{row}#{col}"
        if uid not in self.pressed:
            self._left_down(uid, row, col)
        return uid

    def mouse_left_up(self, row: int, col: int) -> None:
        self._note_up(f"mouse-left#{row}#{col}")

    def mouse_note_down(self, midi: int) -> str:
        uid = f"mouse-note#{midi}"
        if uid in self.pressed:
            return uid
        self.engine.note_on(uid, midi)
        self.pressed[uid] = [midi]
        self.notes[midi] += 1
        self.last_note = midi
        return uid

    def mouse_note_up(self, midi: int) -> None:
        uid = f"mouse-note#{midi}"
        notes = self.pressed.pop(uid, None)
        self.engine.note_off(uid)
        if notes:
            for m in notes:
                if self.notes[m] > 0:
                    self.notes[m] -= 1
                    if self.notes[m] == 0:
                        del self.notes[m]

    # ------------------------------------------------------------- служебное

    def release_all(self) -> None:
        for uid in list(self.pressed):
            self.engine.note_off(uid)
        self.pressed.clear()
        self.notes.clear()
        self.left_uid.clear()
        self._key_uid.clear()
        self._accent_uids.clear()
        self.engine.set_accent(False)
        self.engine.all_notes_off()

    def device_active(self, path: str) -> bool:
        ts = self._flash.get(path)
        return ts is not None and (time.monotonic() - ts) < 0.35

    def emit(self, text: str) -> None:
        if self.on_message:
            self.on_message(text)

    @property
    def sounding_notes(self) -> list[int]:
        return sorted(self.notes.keys())

    @property
    def accent(self) -> bool:
        return bool(self._accent_uids)
