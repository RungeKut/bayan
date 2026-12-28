"""Интерфейс инструмента: тёмная сцена, клавиши-спрайты, живой осциллограф."""

from __future__ import annotations

import math
import queue
import time
import tkinter as tk
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageTk

from . import theme
from .config import save_settings
from .engine import MAIN_REGISTERS, REGISTERS, SynthEngine
from .instruments import (
    BAYAN_ROWS,
    BAYAN_ROWS_TITLE,
    GRID_COLS,
    GRID_ROWS,
    GRID_STAGGER,
    INSTRUMENTS,
    KEY_LABELS,
    left_shift_step,
    right_shift_step,
)
from .layout import (
    OCTAVE_MAX,
    OCTAVE_MIN,
    RIGHT_LABELS,
    note_name,
)
from .rawinput import KeyboardDevice
from .router import Router

# --- палитра интерфейса (строки для Tk) -------------------------------------
GOLD = "#E4B45C"
GOLD_PALE = "#F5DCA4"
GOLD_DIM = "#B98D4B"
TEXT = "#ECE6DA"
MUTED = "#8F959F"
DIM = "#5F6570"
INK = "#2A1A05"
CARD_LINE = "#252A32"

# --- логическая сетка 1440×900 ---------------------------------------------
W_LOG, H_LOG = 1440, 900
CARD_TOP = 104
CARD_H = 656
HAND_W = 596                       # обе карточки рук одинаковые
LEFT_CARD = (32, CARD_TOP, HAND_W, CARD_H)
CENTER_CARD = (640, CARD_TOP, 160, CARD_H)
RIGHT_CARD = (812, CARD_TOP, HAND_W, CARD_H)
FOOT_Y = 776
FOOT_H = 92
FOOT_LEFT = (32, FOOT_Y, HAND_W, FOOT_H)
FOOT_CENTER = (640, FOOT_Y, 160, FOOT_H)
FOOT_RIGHT = (812, FOOT_Y, HAND_W, FOOT_H)

# левая рука: ровная сетка (гармонь, пианино)
LEFT_COL_X0 = 142.5
LEFT_COL_STEP = 45.0
LEFT_ROW_Y = (214.0, 292.0, 370.0, 448.0)
LEFT_BTN = 41

# Соты кнопок — одна сетка для обеих рук: 15 столбцов × 5 рядов, каждый ряд на
# полкнопки правее, как ряды клавиатуры ПК. Клавиши занимают столбцы слева,
# остальные кнопки — серые (мышью); в обоих руках кнопки одного размера.
GRID_PITCH = 33.0          # между центрами соседних кнопок
GRID_BTN = 28              # диаметр кнопки
GRID_ROW_STEP = 66.0       # между центрами рядов
GRID_LABEL_DY = 21         # подпись физической клавиши под кнопкой
GRID_Y0 = 206.0            # центр верхнего ряда
GRID_X_LEFT = 76.0         # центр первой кнопки верхнего ряда, левая рука
GRID_X_RIGHT = 846.0       # то же, правая рука
GRID_TITLE_X = 46.0        # названия рядов левой руки

# правая рука / «рояль»
PIANO_X = 830
PIANO_Y = 196
PIANO_W = 33
PIANO_H = 320
PIANO_BLACK_W = 21
PIANO_BLACK_H = 200
WHITE_OFFSETS = (0, 2, 4, 5, 7, 9, 11, 12, 14, 16, 17, 19, 21, 23, 24, 26, 28)
BLACK_OFFSETS = (1, 3, 6, 8, 10, 13, 15, 18, 20, 22, 25, 27)

CENTRAL_X = 646
CENTRAL_W = 148


def hexs(color) -> str:
    return "#%02x%02x%02x" % (color[0], color[1], color[2])


@dataclass
class Chip:
    x: int
    y: int
    w: int
    h: int
    text_id: int
    img_id: int
    images: dict[str, object]
    action: object
    active: bool = False
    state: str = "normal"
    tags: tuple[str, ...] = ()
    text_colors: dict[str, str] = field(default_factory=dict)

    @property
    def rect(self) -> tuple[int, int, int, int]:
        return (self.x, self.y, self.x + self.w, self.y + self.h)

    def contains(self, px: int, py: int) -> bool:
        return self.x <= px <= self.x + self.w and self.y <= py <= self.y + self.h


class Slider:
    def __init__(self, ui: "BayanUI", x0: int, x1: int, y: int, value: float,
                 label: str, fmt, on_change) -> None:
        self.ui = ui
        self.x0 = ui.px(x0)
        self.x1 = ui.px(x1)
        self.y = ui.px(y)
        self.value = value
        self.fmt = fmt
        self.on_change = on_change
        c = ui.canvas
        self.track = c.create_line(self.x0, self.y, self.x1, self.y,
                                   width=ui.px(4), fill="#272C34", capstyle="round")
        self.fill = c.create_line(self.x0, self.y, self.x0 + 1, self.y,
                                  width=ui.px(4), fill=GOLD, capstyle="round")
        ui.text(x0, y - 20, label, 8, GOLD_DIM, weight="bold")
        self.value_text = ui.text(x1, y - 20, "", 9, TEXT, anchor="ne", weight="bold")
        self.knob = c.create_image(self.x0, self.y, image=ui.image("knob"),
                                   anchor="center")
        self.redraw()

    def redraw(self) -> None:
        x = self.x0 + (self.x1 - self.x0) * min(1.0, max(0.0, self.value))
        self.ui.canvas.coords(self.fill, self.x0, self.y, max(self.x0 + 1, x), self.y)
        self.ui.canvas.coords(self.knob, x, self.y)
        self.ui.canvas.itemconfig(self.value_text, text=self.fmt(self.value))

    def set(self, value: float, notify: bool = True) -> None:
        self.value = min(1.0, max(0.0, value))
        self.redraw()
        if notify:
            self.on_change(self.value)

    def hit(self, x: int, y: int) -> bool:
        pad = self.ui.px(14)
        return (self.x0 - pad <= x <= self.x1 + pad
                and self.y - pad <= y <= self.y + pad)

    def grab(self, x: int) -> None:
        t = (x - self.x0) / max(1, (self.x1 - self.x0))
        self.set(t)


class BayanUI:
    def __init__(self, root: tk.Tk, engine: SynthEngine, backend, hub, router: Router,
                 settings: dict) -> None:
        self.root = root
        self.engine = engine
        self.backend = backend
        self.hub = hub
        self.router = router
        self.settings = settings
        selected = settings["instrument"]
        router.rows = int(settings.get("bayan_rows", 4))
        router.right_shift = int(settings.get("right_shift", 0))
        router.left_shift = int(settings.get("left_shift", 0))
        router.right_window = 1 if settings.get("right_window") else 0
        router.left_window = 1 if settings.get("left_window") else 0
        router.right_mirror = bool(settings.get("right_mirror"))
        router.left_mirror = bool(settings.get("left_mirror"))
        router.set_instrument(selected, settings.get(selected + "_variant"), notify=False)
        self._layout_shown: tuple | None = None
        self.root.withdraw()

        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        self.S = min(1.0, (sw - 60) / W_LOG, (sh - 120) / H_LOG)
        self.W = self.px(W_LOG)
        self.H = self.px(H_LOG)

        self.images: dict[str, ImageTk.PhotoImage] = {}
        self.left_cells: dict[tuple[int, int], dict] = {}
        self.piano: dict[int, dict] = {}
        self.right_buttons: dict[int, dict] = {}
        self._left_sets: dict[int, dict] = {}      # обе комплектации рядов (окно 0 и 1)
        self._left_stamp: tuple | None = None
        self._right_sets: dict[int, dict] = {}
        self._right_stamp: tuple | None = None
        self._audio_shown: str | None = None
        self._header_shown: tuple | None = None
        self.chips: list[Chip] = []
        self.drag = None
        self.focused = True
        self._toast_until = 0.0
        self._last_scope = 0.0
        self._last_blink = 0.0
        self._blink = False
        self._wizard_step: str | None = None
        self._wizard_shown = False
        self._devices_seen = False
        self._help_visible = False
        self._dirty = False
        self._last_save = 0.0
        self._recording = False
        self._last_readout = (None, None)
        self._hover_chip: Chip | None = None
        self._bellows_items: list[tuple[int, int]] = []
        self._scope_points = 168
        self._octave_shown: int | None = None

        self.router.on_assigned = self._on_assigned
        self.router.on_message = self._toast

        self._setup_window()
        self._build_sprites()
        self._draw_background()
        self._build_header()
        self._build_left()
        self._build_right()
        self._build_center()
        self._build_footer()
        self._build_overlays()
        self._bind_events()
        self._apply_settings()
        self._refresh_layout()
        self.root.update_idletasks()
        self._reapply_titlebar()
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        self.canvas.focus_set()
        self.root.after(12, self.tick)
        self.root.after(4500, self._accessibility_hint)

    # ------------------------------------------------------------------ утиль

    def px(self, v: float) -> int:
        return max(1, int(round(v * self.S)))

    def fs(self, v: float) -> int:
        return -max(8, int(round(v * self.S)))

    def font(self, size: float, weight: str = "normal", family: str = "Segoe UI"):
        return (family, self.fs(size), weight)

    def text(self, x: float, y: float, txt: str, size: float = 12, color: str = TEXT,
             anchor: str = "nw", weight: str = "normal", family: str = "Segoe UI",
             angle: float = 0.0, tags=(), state: str = "normal") -> int:
        return self.canvas.create_text(
            self.px(x), self.px(y), text=txt, fill=color,
            font=self.font(size, weight, family), anchor=anchor, angle=angle,
            tags=tags, state=state,
        )

    def image(self, key: str):
        return self.images[key]

    def _cache(self, key: str, factory) -> None:
        if key not in self.images:
            self.images[key] = ImageTk.PhotoImage(factory())

    # ------------------------------------------------------------------ окно

    def _setup_window(self) -> None:
        self.root.title("БАЯН · цифровой инструмент")
        self.root.configure(bg="#0B0D10")
        self.root.resizable(False, False)
        x = max(0, (self.root.winfo_screenwidth() - self.W) // 2)
        y = max(0, (self.root.winfo_screenheight() - self.H) // 2 - self.px(18))
        self.root.geometry(f"{self.W}x{self.H}+{x}+{y}")

        self.canvas = tk.Canvas(self.root, width=self.W, height=self.H,
                                bg="#0B0D10", highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.focus_set()

        try:
            icon = ImageTk.PhotoImage(theme.make_icon(64))
            self.root.iconphoto(True, icon)
            self.images["__icon"] = icon
        except Exception:  # noqa: BLE001
            pass

    def _reapply_titlebar(self) -> None:
        """Тёмный заголовок окна (Windows 10 20H1+ / Windows 11)."""
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.GetParent.argtypes = [wintypes.HWND]
            user32.GetParent.restype = wintypes.HWND
            child = self.root.winfo_id()
            hwnd = user32.GetParent(child) or child
            dwmapi = ctypes.WinDLL("dwmapi")
            dwmapi.DwmSetWindowAttribute.argtypes = [
                wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
            ]
            dwmapi.DwmSetWindowAttribute.restype = ctypes.HRESULT
            value = ctypes.c_int(1)
            for attr in (20, 19):
                try:
                    dwmapi.DwmSetWindowAttribute(
                        hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)
                    )
                except OSError:
                    continue
        except Exception:  # noqa: BLE001
            pass

    def _build_sprites(self) -> None:
        d = self.px(LEFT_BTN)
        self._cache("bass_off", lambda: theme.round_key(d, False))
        self._cache("bass_on", lambda: theme.round_key(d, True))
        # Соты: кнопки обеих рук одного размера. Приглушённые — только мышью
        # (ряд без клавиш, столбцы правее последней клавиши), совсем бледные — пустые.
        g = self.px(GRID_BTN)
        off = theme.round_key(g, False)
        self.images["grid_off"] = ImageTk.PhotoImage(off)
        self.images["grid_dim"] = ImageTk.PhotoImage(theme.faded(off))
        self.images["grid_empty"] = ImageTk.PhotoImage(theme.faded(off, 0.3))
        self._cache("grid_on", lambda: theme.round_key(g, True))

        ww, wh = self.px(PIANO_W), self.px(PIANO_H)
        self._cache("white_off", lambda: theme.piano_white(ww, wh, False))
        self._cache("white_on", lambda: theme.piano_white(ww, wh, True))
        bw, bh = self.px(PIANO_BLACK_W), self.px(PIANO_BLACK_H)
        self._cache("black_off", lambda: theme.piano_black(bw, bh, False))
        self._cache("black_on", lambda: theme.piano_black(bw, bh, True))

        self._cache("knob", lambda: theme.glow_dot(self.px(15), theme.GOLD, 255, pad=10))
        self._cache("led_on", lambda: theme.glow_dot(self.px(7), theme.GOLD, 255, pad=9))
        self._cache("led_off", lambda: theme.glow_dot(self.px(4), (80, 84, 92), 200, pad=7))
        self._cache("led_red", lambda: theme.glow_dot(self.px(7), (240, 120, 70), 255, pad=9))

    def _draw_background(self) -> None:
        cards = [
            tuple(self.px(v) for v in LEFT_CARD) + (self.px(18),),
            tuple(self.px(v) for v in CENTER_CARD) + (self.px(18),),
            tuple(self.px(v) for v in RIGHT_CARD) + (self.px(18),),
            tuple(self.px(v) for v in FOOT_LEFT) + (self.px(16),),
            tuple(self.px(v) for v in FOOT_CENTER) + (self.px(16),),
            tuple(self.px(v) for v in FOOT_RIGHT) + (self.px(16),),
        ]
        lines = [
            (self.px(32), self.px(97), self.px(1408), self.px(97)),
            (self.px(32), self.px(766), self.px(1408), self.px(766)),
        ]
        bg = theme.make_background((self.W, self.H), cards, lines, self.S)
        self.images["bg"] = ImageTk.PhotoImage(bg)
        self.canvas.create_image(0, 0, image=self.images["bg"], anchor="nw")

    # ------------------------------------------------------------------ шапка

    def _build_header(self) -> None:
        self._cache("logo", lambda: theme.glow_dot(self.px(46), theme.GOLD, 255, pad=10))
        self.canvas.create_image(self.px(68), self.px(48), image=self.image("logo"),
                                 anchor="center")
        self.text(68, 48, "Б", 26, INK, anchor="center", weight="bold", family="Georgia")

        self.brand_name = self.text(102, 16, "БАЯН", 28, "#F6EFE2", weight="bold", family="Georgia")
        self.text(105, 66, "цифровой инструмент · два голоса", 10.5, MUTED)

        self.text(335, 13, "ИНСТРУМЕНТ", 9, GOLD_DIM, weight="bold")
        self.instrument_chips = {}
        for i, ins in enumerate(INSTRUMENTS):
            self.instrument_chips[ins.id] = self._add_chip(
                335 + i * 109, 32, 103, 30, ins.name, 10,
                lambda name=ins.id: self._select_instrument(name))
        self.variant_chip = self._add_chip(789, 32, 155, 30, "", 10, self._next_variant)
        self.rows_chip = self._add_chip(950, 32, 84, 30, "", 10, self._cycle_rows)

        self.vol_slider = Slider(
            self, 1040, 1186, 56, self.settings["volume"],
            "ГРОМКОСТЬ", lambda v: f"{int(round(v * 100))}%", self._on_volume,
        )
        self.rev_slider = Slider(
            self, 1212, 1330, 56, self.settings["reverb"],
            "РЕВЕРБ", lambda v: f"{int(round(v * 100))}%", self._on_reverb,
        )

        d = self.px(34)
        self._cache("rec_off", lambda: theme.round_key(d, False, pad=self.px(12)))
        self._cache("rec_on", lambda: theme.round_key(d, True, pad=self.px(12)))
        self.rec_img = self.canvas.create_image(self.px(1372), self.px(52),
                                                image=self.image("rec_off"))
        r = self.px(6)
        self.rec_dot = self.canvas.create_oval(
            self.px(1372) - r, self.px(52) - r, self.px(1372) + r, self.px(52) + r,
            fill="#D4553A", outline="")
        self.rec_txt = self.text(1372, 80, "ЗАПИСЬ", 8, GOLD_DIM, anchor="center",
                                 weight="bold")

    # ------------------------------------------------------------- левая рука

    def _build_left(self) -> None:
        self.text(52, 124, "ЛЕВАЯ РУКА", 11, GOLD, weight="bold")
        self.left_subtitle = self.text(52, 148, "", 10, MUTED)
        self.left_shift_group = self._add_stepper(382, "СДВИГ", "left")
        self.canvas.create_line(self.px(52), self.px(530), self.px(608), self.px(530),
                                fill=CARD_LINE, width=1)
        self.text(52, 546, "ПОСЛЕДНИЙ АККОРД", 8.5, GOLD_DIM, weight="bold")
        self.left_mirror_chip = self._add_chip(436, 538, 72, 28, "ЗЕРКАЛО", 9,
                                               lambda: self._toggle_mirror("left"), state="hidden")
        self.left_window_chip = self._add_chip(516, 538, 72, 28, "1–4  ⇄", 10,
                                               lambda: self._cycle_window("left"), state="hidden")
        self.chord_big = self.text(52, 566, "—", 40, GOLD_PALE, weight="bold",
                                   family="Georgia")
        self.chord_kind = self.text(52, 626, "нажмите бас или аккорд", 11, MUTED)
        self.chord_notes = self.text(52, 648, "", 10, DIM)
        self.left_tip = self.text(52, 700, "", 10, MUTED)

    def _draw_left_keys(self) -> None:
        """Обе комплектации готового аккомпанемента (окно рядов 0 и 1) рисуются
        один раз; кнопка под клавиатурой только показывает нужную — элементы не строятся заново."""
        router = self.router
        layout = router.left_view
        window = router.left_window
        stamp = (router.instrument_id, router.left_shift, router.left_mirror)
        if not layout.angled or self._left_stamp != stamp:
            self.canvas.delete("left_keys")       # другой инструмент, сдвиг или зеркало — всё заново
            self._left_sets = {}
            self._left_stamp = stamp
        if window not in self._left_sets:
            self.left_cells = {}
            if layout.angled:
                self._draw_left_grid(layout, f"left_w{window}")
            else:
                self._draw_left_plain(layout)
            self._left_sets[window] = self.left_cells
        self.left_cells = self._left_sets[window]
        for name in self._left_sets:
            self.canvas.itemconfig(f"left_w{name}", state="normal" if name == window else "hidden")
        kind = router.instrument.left_kind
        subtitle = {"stradella": "готовый аккомпанемент · квинтовый круг",
                    "garmon": "парные басы и аккорды",
                    "legacy": "басы и аккорды по квинтовому кругу"}
        self.canvas.itemconfig(self.left_subtitle, text=subtitle[kind])
        tip = {"stradella": "«1–4 ⇄» под клавиатурой открывает ряд септаккордов, «ЗЕРКАЛО» отражает сетку.",
               "garmon": "Аккорд и его бас находятся друг над другом.",
               "legacy": "Бас, мажор, минор и септаккорд в каждой колонке."}
        self.canvas.itemconfig(self.left_tip, text=tip[kind])

    def _draw_left_plain(self, layout) -> None:
        """Ровная сетка (гармонь, пианино)."""
        for row, line in enumerate(layout.rows):
            y = LEFT_ROW_Y[row] if len(layout.rows) == 4 else 282 + row * 88
            self.text(66, y, line.title, 8, GOLD_DIM, anchor="center", angle=90,
                      weight="bold", tags="left_keys")
            for cell in line.cells:
                x = LEFT_COL_X0 + cell.col * (LEFT_COL_STEP if len(layout.rows) == 4 else 56)
                xy = self.px(x), self.px(y)
                img = self.canvas.create_image(*xy, image=self.image("bass_off"), tags="left_keys")
                txt = self.text(x, y, cell.label, 11, TEXT, anchor="center",
                                weight="bold", tags="left_keys")
                self.text(x, y + 29, KEY_LABELS[line.codes[cell.col]], 10, MUTED,
                          anchor="center", tags="left_keys")
                self.left_cells[row, cell.col] = dict(
                    img=img, txt=txt, on=False, xy=xy, sprite="bass", r=self.px(LEFT_BTN / 2))

    def _grid_x(self, hand: str, col: int, grid: int) -> float:
        """Центр кнопки в столбце ``col`` ряда сетки ``grid`` — в логических пикселях."""
        base = GRID_X_RIGHT if hand == "right" else GRID_X_LEFT
        return base + (col + GRID_STAGGER * grid) * GRID_PITCH

    def _draw_left_grid(self, layout, tag: str = "left_keys") -> None:
        """Готовый аккомпанемент в сотах: пять рядов сетки — терция, бас, мажор,
        минор, септима; кнопки на местах кнопок правой руки.

        Колонка «фа» — у правого края (зеркально правой руке), если сетка не
        отражена кнопкой «ЗЕРКАЛО». Ряд без клавиш и кнопки правее последней
        клавиши рисуются приглушёнными — по ним можно играть мышью.
        ``tag`` — комплектация рядов для окна клавиатуры.
        """
        tags = ("left_keys", tag)
        for row, line in enumerate(layout.rows):
            y = GRID_Y0 + row * GRID_ROW_STEP
            live = bool(line.codes)
            self.text(GRID_TITLE_X, y, line.title, 7.5, GOLD_DIM if live else DIM,
                      anchor="center", angle=90, weight="bold", tags=tags)
            for cell in line.cells:
                x = self._grid_x("left", cell.col, row)
                has_key = live and cell.col < len(line.codes)
                xy = self.px(x), self.px(y)
                img = self.canvas.create_image(
                    *xy, image=self.image("grid_off" if has_key else "grid_dim"), tags=tags)
                txt = self.text(x, y, cell.label, 8, TEXT if has_key else DIM, anchor="center",
                                weight="bold", tags=tags)
                if has_key:
                    self.text(x, y + GRID_LABEL_DY, KEY_LABELS[line.codes[cell.col]], 8, MUTED,
                              anchor="center", tags=tags)
                self.left_cells[row, cell.col] = dict(
                    img=img, txt=txt, on=False, xy=xy, sprite="grid", r=self.px(GRID_BTN / 2))

    def _build_right(self) -> None:
        self.text(832, 124, "ПРАВАЯ РУКА", 11, GOLD, weight="bold")
        self.right_subtitle = self.text(832, 148, "", 10, MUTED)
        self.octave_value = self.text(1330, 158, "C4", 15, TEXT, anchor="center",
                                      weight="bold", family="Georgia")
        self.text(1218, 124, "ОКТАВА", 8, GOLD_DIM, weight="bold")
        self._add_chip(1262, 140, 28, 28, "−", 13, lambda: self.router.shift_octave(-1))
        self._add_chip(1352, 140, 28, 28, "＋", 13, lambda: self.router.shift_octave(1))
        self.right_shift_group = self._add_stepper(1040, "СДВИГ", "right")

        self.text(832, 540, "ЗВУЧИТ", 8.5, GOLD_DIM, weight="bold")
        self.notes_big = self.text(832, 556, "—", 20, GOLD_PALE, weight="bold",
                                   family="Georgia")
        self.right_mirror_chip = self._add_chip(1216, 538, 72, 28, "ЗЕРКАЛО", 9,
                                                lambda: self._toggle_mirror("right"), state="hidden")
        self.right_window_chip = self._add_chip(1296, 538, 72, 28, "1–4  ⇄", 10,
                                                lambda: self._cycle_window("right"), state="hidden")
        self.canvas.create_line(self.px(832), self.px(600), self.px(1388), self.px(600),
                                fill=CARD_LINE, width=1)
        self.text(832, 616, "КЛАВИШИ", 8.5, GOLD_DIM, weight="bold")
        self.control_tip = self.text(832, 636, "",
                  10, MUTED)
        self.text(832, 656, "Мышью можно играть по кнопкам. Esc — снять все ноты.",
                  9, DIM)
        self.right_tip = self.text(832, 676, "",
                  9, DIM)
        self.text(832, 696, "Запись WAV — красная кнопка в правом верхнем углу.", 9, DIM)
        self.text(832, 712, "F1 — полная раскладка и справка", 9, GOLD_DIM)

    def _draw_right_keys(self) -> None:
        """У пятирядного баяна обе комплектации рядов (окно 0 и 1) рисуются
        один раз; кнопка под клавиатурой только показывает нужную."""
        router = self.router
        kind = router.right_kind
        window = router.right_window
        stamp = (router.instrument_id, router.variant, router.rows, router.right_shift,
                 router.right_mirror)
        split = kind == "bayan" and router.rows == 5
        if not split or self._right_stamp != stamp:
            self.canvas.delete("right_keys")       # другой инструмент, ряды, сдвиг или зеркало
            self.piano.clear()
            self._right_sets = {}
            self._right_stamp = stamp
        if window not in self._right_sets:
            self.right_buttons = {}
            if kind == "piano":
                self._draw_piano_keys()
            else:
                self._draw_right_grid(("right_keys", f"right_w{window}") if split else "right_keys")
            self._right_sets[window] = self.right_buttons
        self.right_buttons = self._right_sets[window]
        self._octave_shown = None
        for name in self._right_sets:
            self.canvas.itemconfig(f"right_w{name}", state="normal" if name == window else "hidden")

    def _draw_right_grid(self, tag: str = "right_keys") -> None:
        """Кнопочная правая рука в сотах 15×5.

        Клавиши занимают столбцы слева; ряд сетки без клавиш и столбцы правее
        последней клавиши — приглушённые кнопки для мыши; соты без кнопок —
        пустые. ``tag`` — комплектация рядов для окна клавиатуры.
        """
        by_cell = {(key.grid, key.col): key for key in self.router.right_keys}
        base = 12 * (self.router.octave + 1)
        # Баян — вся сетка: пустые ряды показывают, что инструмент шире окна.
        # У гармони двухрядная клавиатура — пустые ряды ни к чему.
        rows = (GRID_ROWS if self.router.right_kind == "bayan"
                else 1 + max(key.grid for key in self.router.right_keys))
        for grid in range(rows):
            y = GRID_Y0 + grid * GRID_ROW_STEP
            for col in range(GRID_COLS):
                x = self._grid_x("right", col, grid)
                cx, cy, radius = self.px(x), self.px(y), self.px(GRID_BTN / 2)
                key = by_cell.get((grid, col))
                if key is None:
                    self.canvas.create_image(cx, cy, image=self.image("grid_empty"), tags=tag)
                    continue
                live = key.code is not None
                img = self.canvas.create_image(
                    cx, cy, image=self.image("grid_off" if live else "grid_dim"), tags=tag)
                note = self.text(x, y, note_name(base + key.semi), 9,
                                 self._idle_color(key, live),
                                 anchor="center", weight="bold", tags=tag)
                if live:
                    self.text(x, y + GRID_LABEL_DY, KEY_LABELS[key.code], 8, MUTED,
                              anchor="center", tags=tag)
                self.right_buttons[len(self.right_buttons)] = dict(
                    key=key, img=img, note=note, on=False, sprite="grid", live=live,
                    rect=(cx - radius, cy - radius, 2 * radius, 2 * radius),
                )

    def _draw_piano_keys(self) -> None:
        y0 = self.px(PIANO_Y)
        h = self.px(PIANO_H)
        ww = self.px(PIANO_W)
        bh = self.px(PIANO_BLACK_H)
        bw = self.px(PIANO_BLACK_W)
        base_x = self.px(PIANO_X)

        white_index = 0
        for offset in range(29):
            if offset in WHITE_OFFSETS:
                cx = base_x + white_index * ww + ww // 2
                img = self.canvas.create_image(cx, y0 + h // 2,
                                               image=self.image("white_off"), tags="right_keys")
                letter = self.text(cx / self.S, PIANO_Y + PIANO_H - 58, RIGHT_LABELS[offset],
                                   12, "#3B382F", anchor="center", weight="bold", tags="right_keys")
                note = self.text(cx / self.S, PIANO_Y + PIANO_H - 30, "", 8, "#8A8374",
                                 anchor="center", tags="right_keys")
                self.piano[offset] = {
                    "offset": offset, "black": False, "img": img, "letter": letter,
                    "note": note, "on": False,
                    "rect": (base_x + white_index * ww, y0, ww, h),
                    "cx": cx,
                }
                white_index += 1

        for offset in BLACK_OFFSETS:
            whites_before = sum(1 for o in WHITE_OFFSETS if o < offset)
            cx = base_x + whites_before * ww
            img = self.canvas.create_image(cx, y0 + bh // 2,
                                           image=self.image("black_off"), tags="right_keys")
            letter = self.text(cx / self.S, PIANO_Y + PIANO_BLACK_H - 26, RIGHT_LABELS[offset],
                               9, "#D9D3C5", anchor="center", weight="bold", tags="right_keys")
            self.piano[offset] = {
                "offset": offset, "black": True, "img": img, "letter": letter,
                "note": None, "on": False, "rect": (cx - bw // 2, y0, bw, bh),
                "cx": cx,
            }

    def _select_instrument(self, name: str) -> None:
        if name != self.router.instrument_id:
            self.router.set_instrument(name, self.settings.get(name + "_variant"), notify=False)
            self.settings["instrument"] = name
            self._mark_dirty()
            self._refresh_layout()

    def _next_variant(self) -> None:
        ins = self.router.instrument
        variants = [key for key, _ in ins.variants]
        if variants:
            key = variants[(variants.index(self.router.variant) + 1) % len(variants)]
            self.router.set_variant(key)
            self.settings[ins.id + "_variant"] = key
            self._mark_dirty()
            self._refresh_layout()

    def _add_stepper(self, x: float, title: str, hand: str) -> dict:
        """«− значение +» сдвига окна — той же геометрии, что и октава."""
        return {
            "label": self.text(x, 124, title, 8, GOLD_DIM, weight="bold"),
            "minus": self._add_chip(x + 44, 140, 28, 28, "−", 13,
                                    lambda: self._shift_window(hand, -1)),
            "value": self.text(x + 112, 158, "0", 15, TEXT, anchor="center",
                               weight="bold", family="Georgia"),
            "plus": self._add_chip(x + 134, 140, 28, 28, "＋", 13,
                                   lambda: self._shift_window(hand, 1)),
        }

    def _shift_window(self, hand: str, delta: int) -> None:
        if hand == "right":
            self.router.set_right_shift(self.router.right_shift + delta)
            self.settings["right_shift"] = self.router.right_shift
        else:
            self.router.set_left_shift(self.router.left_shift + delta)
            self.settings["left_shift"] = self.router.left_shift
        self._mark_dirty()
        self._refresh_layout()

    def _show_stepper(self, group: dict, visible: bool, value: int) -> None:
        state = "normal" if visible else "hidden"
        for chip in (group["minus"], group["plus"]):
            for item in (chip.img_id, chip.text_id):
                self.canvas.itemconfig(item, state=state)
        for item in (group["label"], group["value"]):
            self.canvas.itemconfig(item, state=state)
        self.canvas.itemconfig(group["value"], text="0" if value == 0 else
                               ("+" if value > 0 else "−") + str(abs(value)))

    def _cycle_window(self, hand: str) -> None:
        """Кнопка «1–4 ⇄»: окно рядов сдвигается на один ряд."""
        if hand == "right":
            self.router.set_right_window(1 - self.router.right_window)
            self.settings["right_window"] = self.router.right_window
        else:
            self.router.set_left_window(1 - self.router.left_window)
            self.settings["left_window"] = self.router.left_window
        self._mark_dirty()
        self._refresh_layout()

    def _toggle_mirror(self, hand: str) -> None:
        """Кнопка «ЗЕРКАЛО»: сетка руки отражается слева направо."""
        if hand == "right":
            self.router.set_right_mirror(not self.router.right_mirror)
            self.settings["right_mirror"] = self.router.right_mirror
        else:
            self.router.set_left_mirror(not self.router.left_mirror)
            self.settings["left_mirror"] = self.router.left_mirror
        self._mark_dirty()
        self._refresh_layout()

    def _show_controls(self) -> None:
        """Кнопки окна рядов, зеркала и «СДВИГ» — только там, где им есть что делать."""
        ins = self.router.instrument
        self._show_window_chip(self.right_window_chip,
                               ins.right_kind == "bayan" and self.router.rows == 5,
                               self.router.right_window)
        self._show_window_chip(self.left_window_chip, ins.left_kind == "stradella",
                               self.router.left_window)
        self._show_toggle(self.right_mirror_chip, ins.right_kind in ("bayan", "garmon"),
                          self.router.right_mirror)
        self._show_toggle(self.left_mirror_chip, ins.left_kind == "stradella",
                          self.router.left_mirror)
        self._show_stepper(self.right_shift_group,
                           right_shift_step(ins.id, self.router.variant) != 0, self.router.right_shift)
        self._show_stepper(self.left_shift_group,
                           left_shift_step(ins.id) != 0, self.router.left_shift)

    def _show_window_chip(self, chip: Chip, visible: bool, window: int) -> None:
        state = "normal" if visible else "hidden"
        for item in (chip.img_id, chip.text_id):
            self.canvas.itemconfig(item, state=state)
        self._update_chip_text(chip, ("1–4" if window == 0 else "2–5") + "  ⇄")

    def _show_toggle(self, chip: Chip, visible: bool, on: bool) -> None:
        state = "normal" if visible else "hidden"
        for item in (chip.img_id, chip.text_id):
            self.canvas.itemconfig(item, state=state)
        chip.active = visible and on
        self._set_chip(chip, "active" if chip.active else "normal")

    def _cycle_rows(self) -> None:
        rows = BAYAN_ROWS[(BAYAN_ROWS.index(self.router.rows) + 1) % len(BAYAN_ROWS)]
        self.router.set_rows(rows)
        self.settings["bayan_rows"] = rows
        self._mark_dirty()
        self._refresh_layout()

    def _refresh_layout(self) -> None:
        ins = self.router.instrument
        left_state = (ins.id, self.router.left_window, self.router.left_shift,
                      self.router.left_mirror)
        right_state = (ins.id, self.router.variant, self.router.rows,
                       self.router.right_window, self.router.right_shift,
                       self.router.right_mirror)
        if (left_state, right_state) == self._layout_shown:
            return
        shown = self._layout_shown or ((None,), (None,))
        if left_state != shown[0]:
            self._draw_left_keys()
        if right_state != shown[1]:
            self._draw_right_keys()
        header = (ins.id, self.router.variant, self.router.rows)
        if header != self._header_shown:
            self._header_shown = header
            self._update_header(ins)
        else:
            self._show_controls()      # окно рядов или сдвиг — шапка та же
        self._layout_shown = (left_state, right_state)
        for tag in ("dim", "wiz", "help"):
            self.canvas.tag_raise(tag)
        self._update_keys()

    def _update_header(self, ins) -> None:
        """Шапка и подсказки при смене инструмента, системы или числа рядов."""
        router = self.router
        self.root.title(f"{ins.name} · цифровой инструмент")
        self.canvas.itemconfig(self.brand_name, text=ins.name)
        for name, chip in self.instrument_chips.items():
            chip.active = name == ins.id
            self._set_chip(chip, "active" if chip.active else "normal")
        label = dict(ins.variants).get(router.variant, "")
        for item in (self.variant_chip.img_id, self.variant_chip.text_id):
            self.canvas.itemconfig(item, state="normal" if label else "hidden")
        self._update_chip_text(self.variant_chip, label + "  ⇄")
        bayan = ins.right_kind == "bayan"
        for item in (self.rows_chip.img_id, self.rows_chip.text_id):
            self.canvas.itemconfig(item, state="normal" if bayan else "hidden")
        self._update_chip_text(self.rows_chip, BAYAN_ROWS_TITLE[router.rows] + "  ⇄")
        parts = [label or ins.tagline]
        if bayan:
            parts.append(BAYAN_ROWS_TITLE[router.rows])
        self.canvas.itemconfig(self.right_subtitle, text=" · ".join(parts))
        tip = {"piano": "Z…M — нижняя октава, Q…P — верхняя.",
               "bayan": "Вдоль ряда — малые терции, соседние ряды сдвинуты на полшага.",
               "snake": "Начните с Q и чередуйте ряды: Q, 1, W, 2, E…",
               "khromka": "До-мажорная гамма идёт через два ряда. В начале рядов — D♯, F♯ и G♯."}
        text = tip.get(router.variant) or tip.get(ins.right_kind, "")
        if bayan and router.rows == 5:
            text += "  Кнопка «1–4 ⇄» под клавиатурой сдвигает окно рядов."
        self.canvas.itemconfig(self.right_tip, text=text)
        self._show_controls()
        action = "пробел — акцент"
        register = "" if ins.id == "piano" else "     ↑ ↓  тембр"
        self.canvas.itemconfig(self.control_tip, text=f"← →  октава{register}     {action}")
        if ins.id in MAIN_REGISTERS:
            self._update_chip_text(self.register_chips[0], MAIN_REGISTERS[ins.id].name)
        for chip in self.register_chips:
            for item in (chip.img_id, chip.text_id):
                self.canvas.itemconfig(item, state="hidden" if ins.id == "piano" else "normal")
        self.canvas.itemconfig(self.piano_timbre, state="normal" if ins.id == "piano" else "hidden")

    # ---------------------------------------------------------------- центр

    def _build_center(self) -> None:
        self.text(CENTRAL_X, 124, "ТЕМБР", 9, GOLD, weight="bold")
        self.register_chips: list[Chip] = []
        for i, reg in enumerate(REGISTERS):
            chip = self._add_chip(CENTRAL_X, 142 + i * 41, CENTRAL_W, 32,
                                  reg.name, 11, lambda idx=i: self.router.set_register(idx))
            chip.active = i == self.router.register
            self.register_chips.append(chip)

        self.piano_timbre = self.text(CENTRAL_X, 153, "Фортепиано", 13, GOLD_PALE, weight="bold")
        self.text(CENTRAL_X, 374, "МЕХ", 9, GOLD, weight="bold")
        bx, by, bw, bh = CENTRAL_X, 392, CENTRAL_W, 92
        self.bx, self.by, self.bw, self.bh = bx, by, bw, bh
        # корпус меха
        self.canvas.create_line(self.px(bx + 6), self.px(by + 4), self.px(bx + 6),
                                self.px(by + bh - 4), fill="#3A3325", width=self.px(3))
        self.canvas.create_line(self.px(bx + bw - 6), self.px(by + 4),
                                self.px(bx + bw - 6), self.px(by + bh - 4),
                                fill="#3A3325", width=self.px(3))
        for i in range(9):
            shadow = self.canvas.create_line(0, 0, 0, 0, width=self.px(3),
                                             fill="#221E16", capstyle="round")
            bright = self.canvas.create_line(0, 0, 0, 0, width=self.px(1.5),
                                             fill="#7A5C2A", capstyle="round")
            self._bellows_items.append((shadow, bright))

        self.text(CENTRAL_X, 506, "СИГНАЛ", 9, GOLD, weight="bold")
        sx, sy, sw, sh = CENTRAL_X, 524, CENTRAL_W, 96
        self._cache("scope_bg", lambda: theme.inset_panel(self.px(sw), self.px(sh), self.px(9)))
        self.canvas.create_image(self.px(sx), self.px(sy), image=self.image("scope_bg"),
                                 anchor="nw")
        self.canvas.create_line(self.px(sx), self.px(sy + sh / 2),
                                self.px(sx + sw), self.px(sy + sh / 2),
                                fill="#1E242C", width=1)
        self.scope_glow = self.canvas.create_line(0, 0, 0, 0, fill="#5C4520",
                                                  width=self.px(3), smooth=True)
        self.scope_line = self.canvas.create_line(0, 0, 0, 0, fill=GOLD, width=self.px(1.5),
                                                  smooth=True)

        self.voice_text = self.text(CENTRAL_X, 630, "голосов 0", 9, MUTED)
        self.accent_bar = self.canvas.create_line(
            self.px(CENTRAL_X), self.px(672), self.px(CENTRAL_X + 2), self.px(672),
            width=self.px(4), fill="#2A2F37", capstyle="round",
        )
        self.text(CENTRAL_X, 650, "АКЦЕНТ", 7.5, DIM, weight="bold")
        self.bg_chip = self._add_chip(CENTRAL_X, 690, CENTRAL_W, 28,
                                      "ИГРАТЬ В ФОНЕ: ВЫКЛ", 8.5,
                                      self._toggle_background)
        self.text(CENTRAL_X, 736, "F1 — справка", 8, DIM)

    # ---------------------------------------------------------------- подвал

    def _build_footer(self) -> None:
        self.footer: dict[str, dict] = {}
        for hand, card in (("left", FOOT_LEFT), ("right", FOOT_RIGHT)):
            x, y, w, h = card
            led = self.canvas.create_image(self.px(x + 22), self.px(y + 24),
                                           image=self.image("led_off"))
            label = self.text(x + 36, y + 17,
                              "ЛЕВАЯ РУКА · БАСЫ" if hand == "left" else "ПРАВАЯ РУКА · МЕЛОДИЯ",
                              8.5, GOLD_DIM, weight="bold")
            name = self.text(x + 20, y + 38, "не назначена", 12.5, TEXT, weight="bold")
            hint = self.text(x + 20, y + 62, "нажмите «сменить» и клавишу на клавиатуре",
                             8.5, DIM)
            chip = self._add_chip(x + w - 108, y + 34, 88, 26, "СМЕНИТЬ", 8,
                                  lambda hnd=hand: self._start_bind(hnd))
            self.footer[hand] = {
                "led": led, "label": label, "name": name, "hint": hint,
                "chip": chip, "card": card,
            }

        cx = FOOT_CENTER[0]
        self.text(cx + 14, 790, "ЗВУК", 8.5, GOLD_DIM, weight="bold")
        self.audio_text = self.text(cx + 14, 806, self.backend.description, 8.5, MUTED)
        self.voices_text = self.text(cx + 14, 824, "PCM 16 бит · стерео", 8.5, MUTED)
        self.text(cx + 14, 848, "F1 — помощь", 8, DIM)
        self._add_chip(cx + 116, 836, 30, 30, "?", 12, self._toggle_help)

    # ---------------------------------------------------------------- чипы

    def _add_chip(self, x: float, y: float, w: float, h: float, text: str,
                  size: float, action, active: bool = False, tags=(),
                  state: str = "normal") -> Chip:
        X, Y, Wd, Ht = self.px(x), self.px(y), self.px(w), self.px(h)
        images = {}
        for st in ("normal", "hover", "active"):
            key = f"chip_{Wd}_{Ht}_{st}"
            self._cache(key, lambda s=st: theme.chip(Wd, Ht, s, pad=self.px(7)))
            images[st] = self.image(key)
        img_id = self.canvas.create_image(X + Wd // 2, Y + Ht // 2,
                                          image=images["active" if active else "normal"],
                                          tags=tags, state=state)
        colors = {"normal": "#C9CFD8", "hover": "#F1E7D5", "active": INK}
        txt_id = self.canvas.create_text(
            X + Wd // 2, Y + Ht // 2, text=text,
            fill=colors["active" if active else "normal"],
            font=self.font(size, "bold"), tags=tags, state=state,
        )
        chip = Chip(X, Y, Wd, Ht, txt_id, img_id, images, action, active,
                    "active" if active else "normal", tuple(tags), colors)
        self.chips.append(chip)
        return chip

    def _set_chip(self, chip: Chip, state: str) -> None:
        if chip.state == state:
            return
        chip.state = state
        self.canvas.itemconfig(chip.img_id, image=chip.images[state])
        self.canvas.itemconfig(chip.text_id, fill=chip.text_colors[state])

    def _chip_hit(self, x: int, y: int) -> Chip | None:
        for chip in reversed(self.chips):
            if chip.tags and "wiz" in chip.tags and self._wizard_step is None:
                continue
            if chip.tags and "help" in chip.tags and not self._help_visible:
                continue
            if chip.contains(x, y) and self.canvas.itemcget(chip.img_id, "state") != "hidden":
                return chip
        return None

    # ---------------------------------------------------------------- оверлеи

    def _build_overlays(self) -> None:
        dim = Image.new("RGBA", (self.W, self.H), (4, 5, 8, 205))
        self.images["dim"] = ImageTk.PhotoImage(dim)
        self.canvas.create_image(0, 0, image=self.image("dim"), anchor="nw",
                                 tags=("dim",), state="hidden")

        # --- мастер настройки
        ww, wh = self.px(680), self.px(268)
        card = theme.simple_card(ww, wh, self.px(20))
        self.images["wiz_card"] = ImageTk.PhotoImage(card)
        self._wiz_x = (self.W - ww) // 2
        self._wiz_y = (self.H - wh) // 2
        self.canvas.create_image(self._wiz_x, self._wiz_y, image=self.image("wiz_card"),
                                 anchor="nw", tags=("wiz",), state="hidden")
        self.text(self._wiz_x / self.S + 32, self._wiz_y / self.S + 26,
                  "НАСТРОЙКА КЛАВИАТУР", 9, GOLD, weight="bold", tags=("wiz",), state="hidden")
        self.wiz_title = self.text(self._wiz_x / self.S + 32, self._wiz_y / self.S + 50,
                                   "Шаг 1 из 2", 24, TEXT, weight="bold",
                                   family="Georgia", tags=("wiz",), state="hidden")
        self.wiz_body = self.text(self._wiz_x / self.S + 32, self._wiz_y / self.S + 92,
                                  "", 12, MUTED, tags=("wiz",), state="hidden")
        self.wiz_sub = self.text(self._wiz_x / self.S + 32, self._wiz_y / self.S + 146,
                                 "Нажатия при настройке не звучат. Устройство запомнится.",
                                 9, DIM, tags=("wiz",), state="hidden")
        self._add_chip(self._wiz_x / self.S + 32, self._wiz_y / self.S + 190, 150, 32,
                       "ПРОПУСТИТЬ", 9, self._wizard_skip, tags=("wiz",), state="hidden")

        # --- справка
        hw, hh = self.px(880), self.px(650)
        card = theme.simple_card(hw, hh, self.px(20))
        self.images["help_card"] = ImageTk.PhotoImage(card)
        self._help_x = (self.W - hw) // 2
        self._help_y = (self.H - hh) // 2
        self.canvas.create_image(self._help_x, self._help_y,
                                 image=self.image("help_card"), anchor="nw",
                                 tags=("help",), state="hidden")
        hx = self._help_x / self.S + 34
        hy = self._help_y / self.S + 26
        self.text(hx, hy, "РАСКЛАДКА И УПРАВЛЕНИЕ", 9, GOLD, weight="bold",
                  tags=("help",), state="hidden")
        self.text(hx, hy + 24, "Две клавиатуры — два голоса", 26, TEXT, weight="bold",
                  family="Georgia", tags=("help",), state="hidden")
        self.text(hx, hy + 64, "ЛЕВАЯ РУКА · БАСЫ И АККОРДЫ", 9, GOLD_DIM,
                  weight="bold", tags="help", state="hidden")
        left_lines = [
            "Баян и аккордеон: пять рядов — терция, бас, мажор, минор, септима — в сетке сот,",
            "теми же кнопками, что и правая рука: те же клавиши в тех же местах. Фа — у правого края.",
            "«1–4 ⇄» под клавиатурой сдвигает клавиши на ряд, «ЗЕРКАЛО» отражает сетку слева направо.",
            "Гармонь: Q… I — аккорды, A… K — их парные басы.   Пианино: бас, мажор, минор, септаккорд.",
        ]
        for i, line in enumerate(left_lines):
            self.text(hx, hy + 86 + i * 21, line, 11, MUTED, tags="help", state="hidden")
        self.text(hx, hy + 178, "ПРАВАЯ РУКА · МЕЛОДИЯ", 9, GOLD_DIM, weight="bold",
                  tags="help", state="hidden")
        right_lines = [
            "Баян: ровные соты 15×5, каждый ряд на полкнопки правее — как ряды клавиатуры ПК.",
            "Клавиши занимают кнопки слева, серые кнопки — только мышью. Caps — под «1»: си2 под до3.",
            "Кнопка «⇄» меняет B-griff и C-griff, соседняя — число рядов: 3, 4 или 5.",
            "У пятирядного баяна кнопка «1–4 ⇄» под клавиатурой сдвигает окно рядов на ряд.",
            "Аккордеон и пианино: Z…M — нижняя октава, Q…P — верхняя.   Гармонь: змейка или хромка.",
        ]
        for i, line in enumerate(right_lines):
            self.text(hx, hy + 200 + i * 21, line, 11, MUTED, tags="help", state="hidden")
        self.text(hx, hy + 312, "УПРАВЛЕНИЕ", 9, GOLD_DIM, weight="bold", tags=("help",), state="hidden")
        ctrl_lines = [
            "← →  сдвиг октавы правой руки        ↑ ↓  смена тембра        «СДВИГ»  окно руки на кнопку",
            "Пробел  акцент   «1–4 ⇄»  окно рядов на один ряд   «ЗЕРКАЛО»  отразить сетку руки",
            "Esc  закрыть это окно, иначе снять все ноты        F1  справка",
        ]
        for i, line in enumerate(ctrl_lines):
            self.text(hx, hy + 334 + i * 21, line, 10, MUTED, tags=("help",), state="hidden")
        self.text(hx, hy + 404, "СОВЕТЫ", 9, GOLD_DIM, weight="bold", tags=("help",), state="hidden")
        tips = [
            "•  Клавиатура ПК — окно на длинном инструменте. «СДВИГ» у каждой руки переносит окно",
            "    на одну кнопку: у баяна это малая терция, у правой руки аккордеона — полутон, у басов — квинта.",
            "•  Назначьте клавиатуры внизу: «СМЕНИТЬ» → нажмите любую клавишу нужной клавиатуры.",
            "•  Игровые клавиши — весь основной блок: от ~, Tab, Caps и Shift слева до Backspace, Enter",
            "    и Shift справа. Надписи — физические позиции US-QWERTY при любом языке ввода.",
            "•  Shift и Caps Lock — обычные игровые клавиши, регистр не переключается. Сочетание",
            "    «Залипание клавиш» (5×Shift) в Windows лучше отключить: Параметры → Клавиатура.",
            "•  «ИГРАТЬ В ФОНЕ» позволяет аккомпанировать, не переключая окно: клавиши продолжают",
            "    печататься в активной программе.",
        ]
        for i, line in enumerate(tips):
            self.text(hx, hy + 426 + i * 20, line, 9.5, MUTED, tags=("help",), state="hidden")
        self._add_chip(hx, hy + 598, 130, 30, "ЗАКРЫТЬ", 9, self._toggle_help,
                       tags=("help",), state="hidden")

    # ---------------------------------------------------------------- события

    def _bind_events(self) -> None:
        c = self.canvas
        c.bind("<ButtonPress-1>", self._on_press)
        c.bind("<B1-Motion>", self._on_drag)
        c.bind("<ButtonRelease-1>", self._on_release)
        c.bind("<Motion>", self._on_motion)
        self.root.bind("<FocusIn>", lambda e: self._focus(True))
        self.root.bind("<FocusOut>", lambda e: self._focus(False))
        self.root.bind("<F1>", lambda e: self._toggle_help())
        self.root.bind("<Escape>", lambda e: self._escape())
        # Игровые клавиши (пробел, Tab, Shift, Enter…) не должны двигать фокус
        # или что-то нажимать в самом окне — их обрабатывает Raw Input.
        for seq in ("<space>", "<Tab>", "<Shift-Tab>", "<ISO_Left_Tab>",
                    "<Return>", "<KP_Enter>", "<BackSpace>"):
            self.root.bind(seq, lambda e: "break")
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _focus(self, active: bool) -> None:
        self.focused = active
        self.router.window_active = active
        if not active and not self.router.background:
            self.router.release_all()

    # ------------------------------------------------------------- применение

    def _apply_settings(self) -> None:
        s = self.settings
        self.router.octave = int(min(OCTAVE_MAX, max(OCTAVE_MIN, s["octave"])))
        self.router.background = bool(s["background"])
        reg = int(s["register"])
        self.router.set_register(reg if 0 <= reg < len(REGISTERS) else 0)
        self.engine.set_volume(self.vol_slider.value)
        self.engine.set_reverb(self.rev_slider.value)
        self.engine.set_register(self.router.register)
        self._set_chip(self.bg_chip, "active" if self.router.background else "normal")
        self._update_chip_text(self.bg_chip,
                               "ИГРАТЬ В ФОНЕ: " + ("ВКЛ" if self.router.background else "ВЫКЛ"))
        self._update_footer()

    def _update_chip_text(self, chip: Chip, text: str) -> None:
        self.canvas.itemconfig(chip.text_id, text=text)

    def _on_volume(self, value: float) -> None:
        self.engine.set_volume(value)
        self.settings["volume"] = value
        self._mark_dirty()

    def _on_reverb(self, value: float) -> None:
        self.engine.set_reverb(value)
        self.settings["reverb"] = value
        self._mark_dirty()

    def _toggle_background(self) -> None:
        self.router.background = not self.router.background
        self.settings["background"] = self.router.background
        self._set_chip(self.bg_chip, "active" if self.router.background else "normal")
        self._update_chip_text(self.bg_chip,
                               "ИГРАТЬ В ФОНЕ: " + ("ВКЛ" if self.router.background else "ВЫКЛ"))
        self._mark_dirty()
        self._toast("Фоновый режим включён" if self.router.background
                    else "Фоновый режим выключен")

    def _mark_dirty(self) -> None:
        self._dirty = True

    def _save_now(self) -> None:
        self.settings["octave"] = self.router.octave
        self.settings["register"] = self.router.register
        self.settings["bayan_rows"] = self.router.rows
        self.settings["right_shift"] = self.router.right_shift
        self.settings["left_shift"] = self.router.left_shift
        self.settings["right_window"] = self.router.right_window
        self.settings["left_window"] = self.router.left_window
        self.settings["right_mirror"] = self.router.right_mirror
        self.settings["left_mirror"] = self.router.left_mirror
        self.settings["left_path"] = self.router.path_of("left") or ""
        self.settings["right_path"] = self.router.path_of("right") or ""
        self.settings["volume"] = self.vol_slider.value
        self.settings["reverb"] = self.rev_slider.value
        self.settings["background"] = self.router.background
        save_settings(self.settings)
        self._dirty = False
        self._last_save = time.monotonic()

    # -------------------------------------------------------------- указатель

    def _on_press(self, event) -> None:
        x, y = event.x, event.y
        if self._wizard_step is not None:
            chip = self._chip_hit(x, y)
            if chip is not None and "wiz" in chip.tags:
                chip.action()
            return
        if self._help_visible:
            chip = self._chip_hit(x, y)
            if chip is not None and "help" in chip.tags:
                chip.action()
            elif not (self._help_x <= x <= self._help_x + self.px(880)
                      and self._help_y <= y <= self._help_y + self.px(650)):
                self._toggle_help()
            return

        if self.vol_slider.hit(x, y):
            self.drag = ("slider", self.vol_slider)
            self.vol_slider.grab(x)
            return
        if self.rev_slider.hit(x, y):
            self.drag = ("slider", self.rev_slider)
            self.rev_slider.grab(x)
            return

        if (self.px(1350) <= x <= self.px(1394)
                and self.px(32) <= y <= self.px(76)):
            self._toggle_record()
            return

        chip = self._chip_hit(x, y)
        if chip is not None:
            chip.action()
            return

        cell = self._left_at(x, y)
        if cell is not None:
            self.drag = ("left", cell)
            self.router.mouse_left_down(*cell)
            return

        btn = self._right_at(x, y)
        if btn is not None:
            midi = self._button_midi(btn)
            self.router.mouse_note_down(midi)
            self.drag = ("note", (btn, midi))
            return

        for hand in ("left", "right"):
            fx, fy, fw, fh = self.footer[hand]["card"]
            if (self.px(fx) <= x <= self.px(fx + fw)
                    and self.px(fy) <= y <= self.px(fy + fh)):
                self._start_bind(hand)
                return

    def _on_drag(self, event) -> None:
        if self.drag is None:
            return
        kind, payload = self.drag
        if kind == "slider":
            payload.grab(event.x)
        elif kind == "left":
            cell = self._left_at(event.x, event.y)
            if cell is not None and cell != payload:
                self.router.mouse_left_up(*payload)
                self.router.mouse_left_down(*cell)
                self.drag = ("left", cell)
        elif kind == "note":
            btn, midi = payload
            new = self._right_at(event.x, event.y)
            if new is not None and new is not btn:
                new_midi = self._button_midi(new)
                self.router.mouse_note_up(midi)
                self.router.mouse_note_down(new_midi)
                self.drag = ("note", (new, new_midi))

    def _on_release(self, event) -> None:
        if self.drag is None:
            return
        kind, payload = self.drag
        if kind == "left":
            self.router.mouse_left_up(*payload)
        elif kind == "note":
            _btn, midi = payload
            self.router.mouse_note_up(midi)
        self.drag = None

    def _on_motion(self, event) -> None:
        if self.drag is not None:
            self._on_drag(event)
            return
        chip = None
        if self._wizard_step is None and not self._help_visible:
            chip = self._chip_hit(event.x, event.y)
        if chip is not self._hover_chip:
            if self._hover_chip is not None and not self._hover_chip.active:
                self._set_chip(self._hover_chip, "normal")
            self._hover_chip = chip
            if chip is not None and not chip.active:
                self._set_chip(chip, "hover")
        interactive = (
            chip is not None
            or self.vol_slider.hit(event.x, event.y)
            or self.rev_slider.hit(event.x, event.y)
            or self._left_at(event.x, event.y) is not None
            or self._right_at(event.x, event.y) is not None
        )
        self.canvas.configure(cursor="hand2" if interactive else "")

    def _left_at(self, x: int, y: int):
        for position, cell in self.left_cells.items():
            cx, cy = cell["xy"]
            if (x - cx) ** 2 + (y - cy) ** 2 <= cell["r"] ** 2:
                return position
        return None

    def _right_at(self, x: int, y: int):
        """Кнопка правой руки под курсором: словарь элемента или None."""
        if self.router.right_kind != "piano":
            for btn in self.right_buttons.values():
                kx, ky, w, h = btn["rect"]
                if (x - kx - w / 2) ** 2 + (y - ky - h / 2) ** 2 <= (w / 2) ** 2:
                    return btn
            return None
        for offset in BLACK_OFFSETS:
            kx, ky, kw, kh = self.piano[offset]["rect"]
            if kx <= x <= kx + kw and ky <= y <= ky + kh:
                return self.piano[offset]
        for offset in WHITE_OFFSETS:
            kx, ky, kw, kh = self.piano[offset]["rect"]
            if kx <= x <= kx + kw and ky <= y <= ky + kh:
                return self.piano[offset]
        return None

    @staticmethod
    def _idle_color(key, live: bool) -> str:
        return (GOLD_PALE if key.black else TEXT) if live else DIM

    def _button_midi(self, btn: dict) -> int:
        base = 12 * (self.router.octave + 1)
        if "offset" in btn:
            return base + btn["offset"] + self.router.right_shift
        return base + btn["key"].semi

    # -------------------------------------------------------------- запись

    def _toggle_record(self) -> None:
        if not self._recording:
            self.engine.record_start()
            self._recording = True
            self.router.emit("Запись начата")
        else:
            data = self.engine.record_stop()
            self._recording = False
            if data is None or data.size == 0:
                self._toast("Запись пуста")
                return
            target = Path.home() / "Music" / "Bayan"
            try:
                target.mkdir(parents=True, exist_ok=True)
            except OSError:
                target = Path.cwd()
            name = time.strftime("bayan_%Y%m%d_%H%M%S.wav")
            path = target / name
            import threading
            import wave

            def write() -> None:
                pcm = (np.clip(data, -1.0, 1.0) * 32767.0).astype("<i2")
                with wave.open(str(path), "wb") as fh:
                    fh.setnchannels(2)
                    fh.setsampwidth(2)
                    fh.setframerate(self.engine.fs)
                    fh.writeframes(pcm.tobytes())
                self.root.after(0, lambda: self._toast(f"Сохранено: {path}"))

            threading.Thread(target=write, daemon=True).start()
        self.canvas.itemconfig(self.rec_img,
                               image=self.image("rec_on" if self._recording else "rec_off"))
        self.canvas.itemconfig(self.rec_txt,
                               fill="#F0A070" if self._recording else GOLD_DIM)
        self.canvas.itemconfig(self.rec_dot,
                               fill="#FF7A52" if self._recording else "#D4553A")

    # -------------------------------------------------------------- оверлеи

    def _show_wizard(self, step: str) -> None:
        if self._help_visible:
            self._help_visible = False
            self.canvas.itemconfig("help", state="hidden")
        self._wizard_step = step
        self._wizard_shown = True
        self.router.start_binding(step)
        self.canvas.itemconfig("dim", state="normal")
        self.canvas.itemconfig("wiz", state="normal")
        if step == "left":
            self.canvas.itemconfig(self.wiz_title, text="Шаг 1 из 2 · левая рука")
            self.canvas.itemconfig(
                self.wiz_body,
                text="Нажмите любую клавишу на клавиатуре, которая будет\n"
                     "отвечать за басы и аккорды (левая рука).",
            )
        else:
            self.canvas.itemconfig(self.wiz_title, text="Шаг 2 из 2 · правая рука")
            self.canvas.itemconfig(
                self.wiz_body,
                text="Теперь нажмите любую клавишу на клавиатуре мелодии\n"
                     "(правая рука). Это должна быть другая клавиатура.",
            )
        # поднять оверлей поверх остальных элементов
        self.canvas.tag_raise("dim")
        self.canvas.tag_raise("wiz")

    def _hide_wizard(self) -> None:
        self._wizard_step = None
        self.router.cancel_binding()
        self.canvas.itemconfig("wiz", state="hidden")
        self.canvas.itemconfig("dim",
                               state="normal" if self._help_visible else "hidden")

    def _wizard_skip(self) -> None:
        devices = self.router.devices
        self._hide_wizard()
        if devices and not self.router.path_of("right"):
            free = [d for d in devices if self.router.hand_of.get(d.path) != "left"]
            path = free[0].path if free else devices[0].path
            self.router.force_assign("right", path)
        self._toast("Мастер пропущен: мелодия — клавиатура, басы — мышью.")

    def _start_bind(self, hand: str) -> None:
        if self._wizard_step is not None:
            return
        self.router.start_binding(hand)
        self._toast("Нажмите любую клавишу на клавиатуре «"
                    + ("левой" if hand == "left" else "правой") + "» руки")

    def _on_assigned(self, hand: str, path: str) -> None:
        self.settings["left_path" if hand == "left" else "right_path"] = path
        self._mark_dirty()
        if self._wizard_step == "left":
            if self.router.path_of("right"):
                self._hide_wizard()
            else:
                self._show_wizard("right")
        elif self._wizard_step == "right":
            self._hide_wizard()
        self._update_footer()

    def _toggle_help(self) -> None:
        if self._wizard_step is not None:
            return
        self._help_visible = not self._help_visible
        state = "normal" if self._help_visible else "hidden"
        self.canvas.itemconfig("dim", state=state)
        self.canvas.itemconfig("help", state=state)
        if self._help_visible:
            self.canvas.tag_raise("dim")
            self.canvas.tag_raise("help")

    def _escape(self) -> None:
        if self._wizard_step is not None:
            self._wizard_skip()
        elif self._help_visible:
            self._toggle_help()
        else:
            self.router.release_all()
            self._toast("Все ноты сняты")

    def _accessibility_hint(self) -> None:
        """Shift здесь — игровая клавиша. Сочетание Windows «5×Shift» (залипание
        клавиш) будет выскакивать посреди игры, пока его не отключат."""
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Control Panel\Accessibility\StickyKeys") as key:
                flags = int(winreg.QueryValueEx(key, "Flags")[0])
        except (OSError, ValueError):
            return
        if flags & 0x4:    # SKF_HOTKEYACTIVE
            self._toast("Shift — игровая клавиша. Отключите в Windows сочетание "
                        "«Залипание клавиш» (5×Shift): Параметры → Клавиатура")

    # -------------------------------------------------------------- сообщения

    def _toast(self, text: str) -> None:
        if not hasattr(self, "_toast_id"):
            self._toast_shadow = self.canvas.create_text(
                self.px(660), self.px(82), text="", fill="#000000",
                font=self.font(11, "bold"), anchor="center")
            self._toast_id = self.canvas.create_text(
                self.px(659), self.px(81), text="", fill=GOLD_PALE,
                font=self.font(11, "bold"), anchor="center")
        self.canvas.itemconfig(self._toast_id, text=text)
        self.canvas.itemconfig(self._toast_shadow, text=text)
        self._toast_until = time.monotonic() + 2.8
        self.canvas.tag_raise(self._toast_shadow)
        self.canvas.tag_raise(self._toast_id)

    # -------------------------------------------------------------- цикл

    def tick(self) -> None:
        try:
            self._pump()
            self._refresh_layout()
            now = time.monotonic()
            if now - self._last_scope >= 0.033:
                self._update_scope()
                self._update_bellows()
                self._last_scope = now
            self._update_keys()
            self._update_readouts(now)
            self._update_leds()
            self._update_rec_blink(now)
            if now > self._toast_until and hasattr(self, "_toast_id"):
                self.canvas.itemconfig(self._toast_id, text="")
                self.canvas.itemconfig(self._toast_shadow, text="")
                self._toast_until = float("inf")
            if self._dirty and now - self._last_save > 1.0:
                self._save_now()
        except Exception as exc:  # noqa: BLE001
            print("tick error:", exc)
        self.root.after(11, self.tick)

    def _pump(self) -> None:
        for _ in range(64):
            try:
                event = self.hub.events.get_nowait()
            except queue.Empty:
                break
            if event[0] == "devices":
                self._on_devices(list(event[1]))
            elif event[0] == "new_device":
                self.router.add_device(event[1])
            elif event[0] == "error":
                self._toast(f"Raw Input: {event[1]}")
            else:
                self.router.handle(event)

    def _on_devices(self, devices: list[KeyboardDevice]) -> None:
        self.router.set_devices(devices)
        self._devices_seen = True
        if self._wizard_step is not None:
            self._update_footer()
            return

        left_saved = self.settings.get("left_path") or ""
        right_saved = self.settings.get("right_path") or ""
        paths = {d.path for d in devices}

        if left_saved in paths and self.router.path_of("left") != left_saved:
            self.router.assign("left", left_saved)
        if right_saved in paths and self.router.path_of("right") != right_saved:
            self.router.assign("right", right_saved)

        if self.router.path_of("left") and self.router.path_of("right"):
            self._update_footer()
            return
        if not devices:
            if not self._wizard_shown:
                self._wizard_shown = True
                self._toast("Клавиатуры не найдены — можно играть мышью по экрану")
            self._update_footer()
            return
        if len(devices) == 1:
            if not self.router.path_of("right"):
                self.router.assign("right", devices[0].path)
                self._wizard_shown = True
                self._toast("Одна клавиатура: мелодия. Басы — мышью или вторая клавиатура.")
            self._update_footer()
            return
        if not self._wizard_shown:
            self._wizard_shown = True
            if not self.router.path_of("left"):
                self._show_wizard("left")
            else:
                self._show_wizard("right")
        self._update_footer()

    def _update_footer(self) -> None:
        for hand in ("left", "right"):
            dev = self.router.device_of(hand)
            item = self.footer[hand]
            if dev is not None:
                name = dev.label
                hint = "клавиатура активна · «сменить» — переназначить"
            elif self.router.path_of(hand):
                name = "клавиатура не подключена"
                hint = "подключите устройство или нажмите «сменить»"
            else:
                name = "не назначена"
                if hand == "left" and len(self.router.devices) <= 1:
                    hint = "кликайте по басам мышью или подключите вторую клавиатуру"
                else:
                    hint = "нажмите «сменить» и клавишу на нужной клавиатуре"
            self.canvas.itemconfig(item["name"], text=name)
            self.canvas.itemconfig(item["hint"], text=hint[:74])

    def _update_leds(self) -> None:
        for hand in ("left", "right"):
            path = self.router.path_of(hand)
            active = bool(path) and self.router.device_active(path)
            self.canvas.itemconfig(self.footer[hand]["led"],
                                   image=self.image("led_on" if active else "led_off"))

    def _update_rec_blink(self, now: float) -> None:
        if not self._recording:
            return
        if now - self._last_blink > 0.45:
            self._last_blink = now
            self._blink = not self._blink
            self.canvas.itemconfig(self.rec_txt,
                                   fill="#F2A077" if self._blink else GOLD_DIM)
            self.canvas.itemconfig(self.rec_dot,
                                   fill="#FF8A5F" if self._blink else "#7A3527")

    def _update_keys(self) -> None:
        active_left = self.router.left_active
        for (row, col), cell in self.left_cells.items():
            on = (row, col) in active_left
            if on != cell["on"]:
                cell["on"] = on
                prefix = cell["sprite"]
                self.canvas.itemconfig(cell["img"],
                                       image=self.image(f"{prefix}_on" if on else f"{prefix}_off"))
                self.canvas.itemconfig(cell["txt"], fill=INK if on else "#D6DCE6")

        base = 12 * (self.router.octave + 1)
        shift = self.router.right_shift        # у фортепианной руки кнопка = полутон
        for offset, key in self.piano.items():
            on = (base + offset + shift) in self.router.notes
            if on != key["on"]:
                key["on"] = on
                kind = "black" if key["black"] else "white"
                self.canvas.itemconfig(key["img"],
                                       image=self.image(f"{kind}_{'on' if on else 'off'}"))
                self.canvas.itemconfig(key["letter"],
                                       fill=("#2A1A05" if on else
                                             ("#D9D3C5" if key["black"] else "#3B382F")))
                if key["note"] is not None:
                    self.canvas.itemconfig(key["note"],
                                           fill="#5A3D0C" if on else "#8A8374")

        # Кнопочные раскладки: горят все кнопки с прозвучавшей нотой — одна и
        # та же нота есть в нескольких рядах, и глазу нужно видеть их все.
        sounding = self.router.notes
        for btn in self.right_buttons.values():
            key = btn["key"]
            on = (base + key.semi) in sounding
            if on != btn["on"]:
                btn["on"] = on
                prefix = btn["sprite"]
                self.canvas.itemconfig(btn["img"],
                                       image=self.image(f"{prefix}_on" if on else f"{prefix}_off"))
                idle = self._idle_color(key, btn["live"])
                self.canvas.itemconfig(btn["note"], fill=INK if on else idle)

        for i, chip in enumerate(self.register_chips):
            active = i == self.router.register
            if active != chip.active:
                chip.active = active
                self._set_chip(chip, "active" if active else "normal")

        if self.router.octave != self._octave_shown:
            self._octave_shown = self.router.octave
            self.canvas.itemconfig(self.octave_value, text=f"C{self.router.octave}")
            for offset, key in self.piano.items():
                if key["note"] is not None:
                    self.canvas.itemconfig(key["note"],
                                           text=note_name(base + offset + shift))
            for btn in self.right_buttons.values():
                self.canvas.itemconfig(btn["note"], text=note_name(base + btn["key"].semi))

    def _update_readouts(self, now: float) -> None:
        chord = self.router.last_chord
        label = chord["label"] if chord else "—"
        notes = " · ".join(chord["notes"]) if chord else ""
        kind = chord["title"] if chord else "нажмите бас или аккорд"
        if (label, notes) != self._last_readout:
            self._last_readout = (label, notes)
            self.canvas.itemconfig(self.chord_big, text=label)
            self.canvas.itemconfig(self.chord_notes, text=notes)
            self.canvas.itemconfig(self.chord_kind, text=kind)

        sounding = self.router.sounding_notes
        text = " · ".join(note_name(m) for m in sounding[:5]) if sounding else "—"
        self.canvas.itemconfig(self.notes_big, text=text)
        self.canvas.itemconfig(self.voice_text, text=f"голосов {self.engine.active_voices}")
        audio = self.backend.description          # очередь буферов подстраивается после запуска
        if audio != self._audio_shown:
            self._audio_shown = audio
            self.canvas.itemconfig(self.audio_text, text=audio)

        accent = self.router.accent
        self.canvas.coords(
            self.accent_bar, self.px(CENTRAL_X), self.px(672),
            self.px(CENTRAL_X + (CENTRAL_W if accent else 2)), self.px(672),
        )
        self.canvas.itemconfig(self.accent_bar, fill=GOLD if accent else "#2A2F37")

    def _update_scope(self) -> None:
        buf = self.engine.scope_snapshot()
        n = self._scope_points
        if buf.size < 600:
            return
        # триггер по восходящему переходу через ноль в свежей части буфера
        start = buf.size - 512
        for i in range(buf.size - 500, buf.size - 220):
            if buf[i - 1] <= 0.0 < buf[i]:
                start = i
                break
        seg = buf[start:start + 300]
        if seg.size < 32:
            return
        idx = np.linspace(0, seg.size - 1, n).astype(np.int32)
        vals = np.clip(2.0 * seg[idx], -1.0, 1.0)
        sx = self.px(CENTRAL_X)
        sw = self.px(CENTRAL_W)
        sy = self.px(524)
        sh = self.px(96)
        cy = sy + sh / 2
        amp = sh * 0.38
        coords = []
        for i, v in enumerate(vals):
            x = sx + 6 + (sw - 12) * i / (n - 1)
            y = cy - float(v) * amp
            coords.extend((x, y))
        self.canvas.coords(self.scope_line, *coords)
        self.canvas.coords(self.scope_glow, *coords)

    def _update_bellows(self) -> None:
        air = max(0.0, min(1.0, self.engine.air))
        span = self.bw * (0.42 + 0.58 * air)
        x0 = self.bx + (self.bw - span) / 2
        seg = span / 8
        top = self.by + 6
        bot = self.by + self.bh - 6
        mid = (top + bot) / 2
        color_bright = (120 + int(105 * air), 92 + int(80 * air), 38 + int(46 * air))
        bright = hexs(color_bright)
        for i, (shadow_id, bright_id) in enumerate(self._bellows_items):
            x = x0 + seg * (i + 0.5)
            amp = 3.2 * self.S * (1 if i % 2 == 0 else -1)
            pts = (self.px(x), self.px(top), self.px(x + amp), self.px(mid),
                   self.px(x), self.px(bot))
            self.canvas.coords(bright_id, *pts)
            self.canvas.coords(shadow_id, pts[0] + self.px(1.2), pts[1] + self.px(1.5),
                               pts[2] + self.px(1.2), pts[3] + self.px(1.5),
                               pts[4] + self.px(1.2), pts[5] + self.px(1.5))
            self.canvas.itemconfig(bright_id, fill=bright)

    # -------------------------------------------------------------- закрытие

    def _on_close(self) -> None:
        try:
            self._save_now()
        finally:
            try:
                self.backend.stop()
            except Exception:  # noqa: BLE001
                pass
            try:
                self.hub.stop()
            except Exception:  # noqa: BLE001
                pass
            self.root.destroy()
