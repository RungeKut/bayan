"""Игровые раскладки обеих рук по физическим клавишам ПК."""

from __future__ import annotations

from dataclasses import dataclass

from .layout import (
    BASS_OCTAVE,
    CHORD_INTERVALS,
    CHORD_OCTAVE,
    NOTE_NAMES,
)

# --- физические клавиши (scan code) -----------------------------------------

KEY_GRAVE = 0x29        # ` ~ (ё)
KEY_TAB = 0x0F
KEY_BACKSPACE = 0x0E
KEY_ENTER = 0x1C
KEY_LSHIFT = 0x2A
KEY_RSHIFT = 0x36
KEY_CAPS = 0x3A
KEY_MINUS = 0x0C
KEY_EQUAL = 0x0D
KEY_LBRACKET = 0x1A
KEY_RBRACKET = 0x1B
KEY_QUOTE = 0x28
KEY_BACKSLASH = 0x2B

ROW_NUM = tuple(range(0x02, 0x0C))       # 1 2 3 4 5 6 7 8 9 0
ROW_QWE = tuple(range(0x10, 0x1A))       # Q W E R T Y U I O P
ROW_ASD = tuple(range(0x1E, 0x28))       # A S D F G H J K L ;
ROW_ZXC = tuple(range(0x2C, 0x36))       # Z X C V B N M , . /

# Ряды целиком — от левого края клавиатуры до правого.
ROW_NUM_FULL = (KEY_GRAVE,) + ROW_NUM + (KEY_MINUS, KEY_EQUAL, KEY_BACKSPACE)      # ` … Bksp
ROW_QWE_FULL = (KEY_TAB,) + ROW_QWE + (KEY_LBRACKET, KEY_RBRACKET, KEY_BACKSLASH)  # Tab … \
ROW_ASD_FULL = (KEY_CAPS,) + ROW_ASD + (KEY_QUOTE, KEY_ENTER)                     # Caps … Enter
ROW_ZXC_FULL = (KEY_LSHIFT,) + ROW_ZXC + (KEY_RSHIFT,)                             # Shift … Shift

PHYS_ROWS_FULL = (ROW_NUM_FULL, ROW_QWE_FULL, ROW_ASD_FULL, ROW_ZXC_FULL)
PHYS_ROWS = (ROW_NUM, ROW_QWE, ROW_ASD, ROW_ZXC)

# Сетка кнопок — «соты»: 15 столбцов × 5 рядов, каждый ряд на полкнопки правее
# предыдущего, как ряды клавиатуры ПК. Клавиши занимают столбцы слева, остальные
# кнопки ряда — серые (только мышью). Четыре ряда клавиатуры встают в ряды сетки
# 0–3 или 1–4: окно рядов сдвигается на ряд вниз и на полкнопки вправо.
GRID_COLS = 15
GRID_ROWS = 5
GRID_STAGGER = 0.5             # сдвиг ряда сетки в кнопках
GRID_STEP = (0, 0, 1, 1, 2)    # целая часть сдвига ряда (столбец решётки = столбец сетки + шаг)

KEY_LABELS: dict[int, str] = {
    KEY_GRAVE: "~", KEY_TAB: "Tab", KEY_CAPS: "Caps",
    KEY_LSHIFT: "Shift", KEY_RSHIFT: "Shift",
    KEY_BACKSPACE: "Bksp", KEY_ENTER: "Enter",
    KEY_MINUS: "-", KEY_EQUAL: "=", KEY_LBRACKET: "[", KEY_RBRACKET: "]",
    KEY_QUOTE: "'", KEY_BACKSLASH: "\\",
}
KEY_LABELS.update(zip(ROW_NUM, "1234567890"))
KEY_LABELS.update(zip(ROW_QWE, "QWERTYUIOP"))
KEY_LABELS.update(zip(ROW_ASD, "ASDFGHJKL;"))
KEY_LABELS.update(zip(ROW_ZXC, "ZXCVBNM,./"))

# --- инструменты -------------------------------------------------------------


@dataclass(frozen=True)
class Instrument:
    id: str
    name: str
    tagline: str
    right_kind: str          # piano | bayan | garmon
    left_kind: str           # stradella | garmon | legacy
    variants: tuple[tuple[str, str], ...] = ()


INSTRUMENTS: tuple[Instrument, ...] = (
    Instrument(
        "bayan", "БАЯН", "кнопочная правая рука",
        "bayan", "stradella", (("b", "B-system"), ("c", "C-system")),
    ),
    Instrument(
        "accordion", "АККОРДЕОН", "фортепианная правая рука",
        "piano", "stradella",
    ),
    Instrument("piano", "ПИАНИНО", "фортепианная раскладка", "piano", "legacy"),
    Instrument(
        "garmon", "ГАРМОНЬ", "двухрядная мелодическая клавиатура",
        "garmon", "garmon", (("snake", "Змейка"), ("khromka", "Хромка C")),
    ),
)

BY_ID = {item.id: item for item in INSTRUMENTS}

# --- левая рука --------------------------------------------------------------

# Названия нот с бемолями — так принято подписывать басы и аккорды.
ROOT_NAMES = ("C", "C♯", "D", "E♭", "E", "F", "F♯", "G", "G♯", "A", "B♭", "B")

STRADELLA_TITLE = {
    "third": "ТЕРЦИЯ",
    "bass": "БАС",
    "major": "МАЖОР",
    "minor": "МИНОР",
    "7": "СЕПТИМА",
}

CHORD_SUFFIX = {"major": "", "minor": "m", "7": "7"}

# Квинтовый круг левой руки: колонки от фа вверх по квинтам
# (фа до соль ре ля ми си …). Первые двенадцать — все тональности,
# две крайние клавиши длинных рядов начинают второй круг: басы на октаву выше.
STRADELLA_COLUMNS: tuple[tuple[str, int], ...] = (
    ("F", 5), ("C", 0), ("G", 7), ("D", 2), ("A", 9), ("E", 4),
    ("B", 11), ("F♯", 6), ("C♯", 1), ("G♯", 8), ("E♭", 3), ("B♭", 10),
)
STRADELLA_EXTRA = 2

# Ряды готового аккомпанемента сверху вниз, как на инструменте.
STRADELLA_ROWS: tuple[tuple[str, str], ...] = (
    ("third", "ТЕРЦИЯ"),
    ("bass", "БАС"),
    ("major", "МАЖОР"),
    ("minor", "МИНОР"),
    ("7", "СЕПТИМА"),
)

# На клавиатуре ПК четыре ряда, а рядов пять. Кнопка «1–4 ⇄» сдвигает окно на
# один ряд: терция…минор или бас…септима. Число — физический ряд ПК (0 — цифровой),
# который играет этот ряд аккомпанемента; ряда нет в словаре — только мышью.
STRADELLA_WINDOWS: tuple[dict[str, int], ...] = (
    {"third": 0, "bass": 1, "major": 2, "minor": 3},
    {"bass": 0, "major": 1, "minor": 2, "7": 3},
)

# Левая рука — зеркало правой: низкие басы (фа) у правого края клавиатуры,
# у «меха», высокие (си) — у левого. На инструменте квинты идут снизу вверх.
# Кнопка «ЗЕРКАЛО» отражает сетку: фа уходит в левый край, квинты — вправо.
LEFT_MIRROR = True


@dataclass(frozen=True)
class LeftCell:
    col: int                  # столбец сетки слева направо; у ровных сеток — колонка окна
    label: str
    kind: str
    notes: tuple[int, ...]


@dataclass(frozen=True)
class LeftRow:
    title: str
    hint: str
    codes: tuple[int, ...]                 # слева направо; пусто — ряд только для мыши
    cells: tuple[LeftCell, ...]            # по столбцам сетки, в порядке клавиш
    stagger: float = 0.0                   # сдвиг ряда на полшага вправо (0, 0.5, 1, …)


@dataclass(frozen=True)
class LeftLayout:
    rows: tuple[LeftRow, ...]
    mirror: bool = False     # колонки идут справа налево (фа у правого края)
    angled: bool = False     # кнопки стоят в сетке сот, ряды со сдвигом

    def __len__(self) -> int:
        return len(self.rows)


def stradella_notes(kind: str, col: int) -> tuple[int, ...]:
    _name, pc = STRADELLA_COLUMNS[col % len(STRADELLA_COLUMNS)]
    lift = 12 * (col // len(STRADELLA_COLUMNS))
    if kind == "bass":
        return (BASS_OCTAVE + pc + lift,)
    if kind == "third":
        # Вспомогательный бас — большая терция над основным басом.
        return (BASS_OCTAVE + pc + 4 + lift,)
    root = CHORD_OCTAVE + pc
    return tuple(root + step for step in CHORD_INTERVALS[kind])


def _stradella_label(kind: str, col: int) -> str:
    name, pc = STRADELLA_COLUMNS[col % len(STRADELLA_COLUMNS)]
    if kind == "third":
        return ROOT_NAMES[(pc + 4) % 12]
    if kind == "bass":
        return name
    return name + CHORD_SUFFIX[kind]


# Пары хромки в C, развёрнутые аккордами над басами на двух рядах ПК.
GARMON_LEFT = (
    (2, "major", 50), (7, "major", 43), (0, "major", 48), (5, "major", 41),
    (11, "major", 47), (4, "major", 52), (9, "minor", 45), (2, "minor", 50),
)

# Левая рука пианино: десять колонок квинтового круга от си-бемоля.
LEGACY_ROOT_PC = 10
LEGACY_COLUMNS = 10

# Насколько клавиатура ПК — окно на более широком инструменте.
# Один шаг сдвига: кнопка ряда у правой руки, колонка круга у левой.
# В полутонах на кнопку: баян — малая терция, «змейка» — тон, фортепиано — полутон;
# 0 — раскладка нерегулярная (хромка, пары гармони), сдвигать нечего.
SHIFT_MAX = 8
RIGHT_SHIFT_STEP = {"bayan": 3, "piano": 1, "snake": 2, "khromka": 0}
LEFT_SHIFT_STEP = {"stradella": 7, "legacy": 7, "garmon": 0}


def right_shift_step(instrument_id: str, variant: str = "") -> int:
    """Полутонов на одну кнопку сдвига; 0 — сдвиг недоступен."""
    ins = BY_ID.get(instrument_id, INSTRUMENTS[0])
    if ins.right_kind == "garmon":
        return RIGHT_SHIFT_STEP.get(variant or "snake", 0)
    return RIGHT_SHIFT_STEP.get(ins.right_kind, 0)


def left_shift_step(instrument_id: str) -> int:
    ins = BY_ID.get(instrument_id, INSTRUMENTS[0])
    return LEFT_SHIFT_STEP.get(ins.left_kind, 0)


def left_layout(instrument_id: str, window: int = 0, shift: int = 0,
                mirror: bool = False) -> LeftLayout:
    """Раскладка левой руки: строки сверху вниз, как они видны на экране.

    ``window`` — окно рядов (0 или 1, кнопка «1–4 ⇄»), ``shift`` — на сколько
    колонок квинтового круга окно клавиатуры сдвинуто: +1 — та же клавиша играет
    аккорд на квинту выше. ``LeftCell.col`` — позиция в окне, ноты берутся из
    колонки ``col + shift`` виртуальной клавиатуры. ``mirror`` — аккорды сетки
    отражены слева направо: фа у левого края, квинты идут вверх слева направо.
    """
    ins = BY_ID.get(instrument_id, INSTRUMENTS[0])

    if ins.left_kind == "garmon":
        chord_codes = ROW_QWE[:8]
        bass_codes = ROW_ASD[:8]
        chords: list[LeftCell] = []
        basses: list[LeftCell] = []
        for col, (pc, kind, bass) in enumerate(GARMON_LEFT):
            name = ROOT_NAMES[pc]
            root = bass + 12
            chords.append(LeftCell(
                col, name + CHORD_SUFFIX[kind], kind,
                tuple(root + step for step in CHORD_INTERVALS[kind]),
            ))
            basses.append(LeftCell(col, name, "bass", (bass,)))
        return LeftLayout((
            LeftRow("АККОРДЫ", "аккорды над басами", chord_codes, tuple(chords)),
            LeftRow("БАСЫ", "парные басы", bass_codes, tuple(basses)),
        ))

    if ins.left_kind == "legacy":
        rows = []
        for codes, kind in zip(PHYS_ROWS, ("bass", "major", "minor", "7"), strict=True):
            cells = []
            for col in range(LEGACY_COLUMNS):
                pc = (LEGACY_ROOT_PC + 7 * (col + shift)) % 12
                if kind == "bass":
                    label, notes = ROOT_NAMES[pc], (BASS_OCTAVE + pc,)
                else:
                    label = ROOT_NAMES[pc] + CHORD_SUFFIX[kind]
                    notes = tuple(CHORD_OCTAVE + pc + step for step in CHORD_INTERVALS[kind])
                cells.append(LeftCell(col, label, kind, notes))
            rows.append(LeftRow(STRADELLA_TITLE[kind], "", codes, tuple(cells)))
        return LeftLayout(tuple(rows))

    # Баян и аккордеон: пять рядов готового аккомпанемента в сетке сот, по ряду
    # на каждый ряд сетки. Клавиатура занимает четыре ряда сетки — окно рядов;
    # аккорд берётся из колонки своей соты. Колонка «фа» — у правого края, у
    # «меха», квинты идут справа налево. Ряды баса и минора стоят на полшага
    # правее терции и мажора и попадают в соседний столбец круга.
    rows_by_space = STRADELLA_WINDOWS[1 if window else 0]
    last = len(STRADELLA_COLUMNS) + STRADELLA_EXTRA - 1      # колонка крайнего левого столбца
    rows: list[LeftRow] = []
    for grid, (kind, title) in enumerate(STRADELLA_ROWS):
        pc_row = rows_by_space.get(kind)
        codes = PHYS_ROWS_FULL[pc_row] if pc_row is not None else ()
        cells = []
        for col in range(GRID_COLS):
            source = GRID_COLS - 1 - col if mirror else col
            column = last - source - GRID_STEP[grid]
            cells.append(LeftCell(col, _stradella_label(kind, column + shift), kind,
                                  stradella_notes(kind, column + shift)))
        rows.append(LeftRow(title, "", codes, tuple(cells),
                            stagger=GRID_STAGGER * grid))
    return LeftLayout(tuple(rows), mirror=not mirror, angled=True)

# --- правая рука -------------------------------------------------------------

BLACK_PCS = frozenset((1, 3, 6, 8, 10))

BAYAN_ROWS = (3, 4, 5)
BAYAN_ROWS_TITLE = {3: "3 ряда", 4: "4 ряда", 5: "5 рядов"}


@dataclass(frozen=True)
class RightKey:
    row: int               # ряд баяна от внутреннего
    col: int               # столбец сетки слева направо
    semi: int              # полутон относительно C4
    label: str
    code: int | None       # физическая клавиша; None — кнопка только мышью
    black: bool
    grid: int              # ряд сетки (сот): кнопка стоит на полшага правее на каждый ряд


def bayan_note(row: int, col: int, grid: int, shift: int = 0) -> int:
    """Нота решётки: вдоль ряда малые терции, соседние ряды баяна — в полшага.

    ``row`` — ряд баяна от внутреннего, ``col`` — столбец сетки, ``grid`` — ряд
    сетки, где кнопка стоит. Чётный ряд баяна лежит на целых столбцах решётки,
    нечётный — между ними; ряд сетки сдвигает кнопку на полшага вправо.
    """
    return 45 + (row % 2) - row // 2 + 3 * (col + GRID_STEP[grid] + shift)


def bayan_right_layout(system: str = "b", rows: int = 4,
                       window: int = 0, shift: int = 0,
                       mirror: bool = False) -> tuple[RightKey, ...]:
    """Хроматическая решётка правой руки баяна в сетке сот.

    Вдоль ряда — малые терции, соседние ряды сдвинуты на полшага: нота ряда i
    на столбце решётки p равна 3·p − i/2, а столбец решётки — это столбец сетки
    плюс сдвиг её ряда. Третий ряд начинается с си под до. Четвёртый и пятый
    ряды — вспомогательные: повторяют ноты первого и второго на других позициях.

    Ряды баяна всегда стоят в своих рядах сетки сверху вниз — нота привязана к соте.
    У пятирядного баяна четыре ряда помещаются на клавиатуру ПК; окно ``window``
    сдвигает клавиатуру на ряд: 0 — ряды 1…4, 1 — ряды 2…5. Каждая клавиша
    переезжает на соту вниз и на полкнопки вправо — на следующую ноту гаммы.
    Ряд сетки без клавиш — кнопки только мышью; столбцы правее последней клавиши
    ряда — тоже. C-griff — зеркало B-griff: ряды меняются местами верх↔низ,
    до уходит в наружный ряд.

    ``shift`` — на сколько кнопок окно клавиатуры сдвинуто по длинному ряду
    виртуального баяна: та же клавиша играет на малую терцию выше. ``mirror``
    отражает сетку слева направо: терции идут вниз слева направо.
    """
    total = 3 if rows <= 3 else min(5, rows)
    first = 1 if total == 5 and window else 0
    keys: list[RightKey] = []
    for i in range(total):
        src = i if system != "c" else total - 1 - i
        pc_row = i - first
        codes = PHYS_ROWS_FULL[pc_row] if 0 <= pc_row < len(PHYS_ROWS_FULL) else ()
        for col in range(GRID_COLS):
            source = GRID_COLS - 1 - col if mirror else col
            midi = bayan_note(src, source, i, shift)      # ряд баяна всегда в своём ряду сетки
            pc = midi % 12
            keys.append(RightKey(
                i, col, midi - 60, NOTE_NAMES[pc], codes[col] if col < len(codes) else None,
                pc in BLACK_PCS, i,
            ))
    return tuple(keys)


# Хромка в C. Кнопки 1–13 и 14–25 по схеме И. Иванчикова.
GARMON_LONG = (75, 68, 60, 64, 67, 71, 74, 77, 81, 84, 88, 91, 95)
GARMON_SHORT = (78, 62, 65, 69, 72, 76, 79, 83, 86, 89, 93, 96)


def right_layout(instrument_id: str, variant: str = "b", rows: int = 4,
                 window: int = 0, shift: int = 0,
                 mirror: bool = False) -> tuple[RightKey, ...]:
    """Кнопки правой руки; ``shift`` — сдвиг окна в кнопках (см. right_shift_step)."""
    ins = BY_ID.get(instrument_id, INSTRUMENTS[0])

    if ins.right_kind == "bayan":
        return bayan_right_layout(variant or "b", rows, window, shift, mirror)

    if ins.right_kind == "garmon":
        upper = ROW_NUM + (KEY_MINUS, KEY_EQUAL)
        lower = ROW_QWE + (KEY_LBRACKET, KEY_RBRACKET, KEY_BACKSLASH)
        if variant == "khromka":
            lines = (GARMON_SHORT, GARMON_LONG)
        else:
            # C4 на Q, C♯4 на 1, D4 на W, D♯4 на 2 ...
            lines = (range(61, 85, 2), range(60, 85, 2))
        # Хромка диатоническая — её «окно» не сдвигается, шаг равен нулю.
        step = RIGHT_SHIFT_STEP.get(variant or "snake", 0)
        keys = []
        # Два ряда гармони встают в верхние ряды сетки сот; зеркало меняет
        # местами ноты на клавишах ряда, клавиши остаются в своих столбцах.
        for row, (codes, pitches) in enumerate(zip((upper, lower), lines)):
            if mirror:
                pitches = pitches[::-1]
            for col, (code, midi) in enumerate(zip(codes, pitches, strict=True)):
                midi += step * shift
                pc = midi % 12
                keys.append(RightKey(row, col, midi - 60, NOTE_NAMES[pc],
                                     code, pc in BLACK_PCS, row))
        return tuple(keys)

    return ()


def right_kind(instrument_id: str) -> str:
    return BY_ID.get(instrument_id, INSTRUMENTS[0]).right_kind
