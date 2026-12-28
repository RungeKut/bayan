"""Проверка раскладок, маршрутизатора и интерфейса:  python -m unittest tests.test_layouts"""

from __future__ import annotations

import queue
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bayan import instruments as I  # noqa: E402
from bayan.router import Router  # noqa: E402

LEFT, RIGHT = "kb-left", "kb-right"
ALL_CODES = {code for row in I.PHYS_ROWS_FULL for code in row}


def midi(keys: list, code: int) -> int:
    """Нота (MIDI) физической клавиши в наборе кнопок правой руки."""
    return 60 + next(key.semi for key in keys if key.code == code)


class FakeEngine:
    """Движок-рекордер: запоминает вызовы."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def __getattr__(self, name: str):
        def record(*args, **kwargs):
            self.calls.append((name,) + args)
        return record

    def named(self, name: str) -> list[tuple]:
        return [call for call in self.calls if call[0] == name]


def make_router(rows: int = 4, instrument: str = "bayan", variant: str = "b") -> Router:
    router = Router(FakeEngine())
    router.rows = rows
    router.set_instrument(instrument, variant, notify=False)
    router.hand_of = {LEFT: "left", RIGHT: "right"}
    router.window_active = True
    return router


def press(router: Router, code: int, down: bool = True, path: str = RIGHT) -> str:
    uid = f"{path}#0#{code}"
    router.handle(("key", path, False, code, 0, down))
    return uid


# ------------------------------------------------------------------ правая рука


class BayanRightHand(unittest.TestCase):
    def test_bottom_row_starts_with_b_under_c(self):
        """Третий ряд сдвинут вправо с клавишами: Caps стоит под «1» и играет си2."""
        keys = I.bayan_right_layout("b", 3)
        self.assertEqual(midi(keys, I.KEY_CAPS), 47)   # Caps → си2
        self.assertEqual(midi(keys, 0x1E), 50)         # A → ре3
        self.assertEqual(midi(keys, 0x02), 48)         # 1 → до3
        self.assertEqual(midi(keys, 0x10), 49)         # Q → до#3

    def test_lattice_formula(self):
        """Нота = 3·p − ряд/2: вдоль ряда малые терции, ряды в полшага.

        Столбец решётки p — это столбец сетки плюс сдвиг её ряда: каждый ряд
        сот на полкнопки правее, а нечётный ряд баяна — на полшага между чётными."""
        for system in ("b", "c"):
            for rows in (3, 4, 5):
                for window in ((0, 1) if rows == 5 else (0,)):
                    for key in I.bayan_right_layout(system, rows, window):
                        src = key.row if system == "b" else rows - 1 - key.row
                        lattice = key.col + I.GRID_STEP[key.grid] + 0.5 * (src % 2)
                        self.assertEqual(key.semi + 60, 3 * (lattice - 1) - src / 2 + 48)
                        self.assertEqual(key.semi + 60, I.bayan_note(src, key.col, key.grid))
                        self.assertEqual(key.grid, key.row)      # ряд баяна — в своём ряду сетки
        # B-система: нота решётки стоит ровно там, где кнопка, — 3·(u − 1) − ряд/2 + 48
        for rows in (3, 4, 5):
            for key in I.bayan_right_layout("b", rows):
                u = key.col + I.GRID_STAGGER * key.grid
                self.assertEqual(key.semi + 60, 3 * (u - 1) - key.row / 2 + 48)

    def test_chromatic_diagonal(self):
        """До → до# → ре идут вниз-вправо через три ряда."""
        keys = I.bayan_right_layout("b", 3)
        by = {(key.row, key.col): key for key in keys}
        c3, cis, d = by[(0, 1)], by[(1, 1)], by[(2, 1)]
        self.assertEqual((c3.semi, c3.grid), (48 - 60, 0))
        self.assertEqual((cis.semi, cis.grid), (49 - 60, 1))
        self.assertEqual((d.semi, d.grid), (50 - 60, 2))
        # в окне 2–5 ряды баяна едут вместе со своими рядами сетки
        second = {(key.row, key.col): key for key in I.bayan_right_layout("b", 5, 1)}
        self.assertEqual(second[(1, 1)].semi, 49 - 60)               # ряд 2 на цифровом ряду
        self.assertEqual(second[(2, 1)].semi, 50 - 60)               # ряд 3 под ним

    def test_auxiliary_rows_repeat_first_two(self):
        """Четвёртый и пятый ряды повторяют ноты первого и второго («Юпитер»)."""
        keys = I.bayan_right_layout("b", 5)
        rows: dict[int, set[int]] = {}
        for key in keys:
            rows.setdefault(key.row, set()).add(key.semi % 12)
        self.assertEqual(rows[3], rows[0])
        self.assertEqual(rows[4], rows[1])
        self.assertEqual(rows[0], {0, 3, 6, 9})      # до ре# фа# ля
        self.assertEqual(rows[1], {1, 4, 7, 10})   # до# ми соль ля#
        self.assertEqual(rows[2], {2, 5, 8, 11})   # ре фа соль# си
        self.assertEqual(rows[0] | rows[1] | rows[2], set(range(12)))

    def test_whole_main_block_is_used(self):
        """Четыре ряда используют все 53 клавиши основного блока, без дублей."""
        keys = I.bayan_right_layout("b", 4)
        codes = [key.code for key in keys if key.code is not None]
        self.assertEqual(len(ALL_CODES), 53)
        self.assertEqual(set(codes), ALL_CODES)
        self.assertEqual(len(codes), len(set(codes)))
        for row in I.PHYS_ROWS_FULL:
            for code in row:
                self.assertIn(code, I.KEY_LABELS)

    def test_keys_fill_the_grid_from_the_left(self):
        """Клавиши занимают первые столбцы рядов сетки, дальше — кнопки только мышью."""
        for rows in (3, 4, 5):
            for window in ((0, 1) if rows == 5 else (0,)):
                keys = I.bayan_right_layout("b", rows, window)
                self.assertEqual(len(keys), I.GRID_COLS * rows)
                for pc_row, row in enumerate(I.PHYS_ROWS_FULL if rows == 5 else I.PHYS_ROWS_FULL[:rows]):
                    grid = pc_row + window if rows == 5 else pc_row
                    line = sorted((k for k in keys if k.grid == grid), key=lambda k: k.col)
                    self.assertEqual([k.code for k in line], list(row) + [None] * (I.GRID_COLS - len(row)))
                    self.assertEqual([k.col for k in line], list(range(I.GRID_COLS)))

    def test_three_rows_leave_bottom_rows_empty(self):
        keys = I.bayan_right_layout("b", 3)
        self.assertEqual({key.grid for key in keys}, {0, 1, 2})
        self.assertNotIn(I.KEY_LSHIFT, {key.code for key in keys})

    def test_five_rows_window(self):
        first = I.bayan_right_layout("b", 5, 0)
        second = I.bayan_right_layout("b", 5, 1)
        self.assertEqual([key.grid for key in first if key.code is None and key.row == 4], [4] * I.GRID_COLS)
        self.assertEqual([key.grid for key in second if key.code is None and key.row == 0], [0] * I.GRID_COLS)
        self.assertEqual(midi(first, 0x2C), 51)                # Z → ре#3 (ряд 4 на Shift)
        self.assertEqual(midi(second, I.KEY_LSHIFT), 49)       # окно 2–5: Shift → до#3 (ряд 5)
        self.assertEqual(midi(second, 0x2C), 52)               # Z → ми3
        self.assertEqual(midi(second, 0x02), 49)               # окно 2–5: 1 → до#3
        self.assertEqual(midi(second, I.KEY_TAB), 47)          # Tab → си2 — ряд 3 с начала
        self.assertEqual(midi(second, I.KEY_CAPS), 48)         # Caps → до3 — ряд 4 с начала
        self.assertEqual(midi(second, I.KEY_LSHIFT), 49)       # Shift → до#3 — ряд 5 с начала
        for keys in (first, second):
            on_keys = {(key.grid, key.col) for key in keys if key.code is not None}
            self.assertEqual(len(on_keys), 53)

    def test_window_moves_the_keys_one_row_down(self):
        """«1–4 ⇄»: та же клавиша переезжает на ряд сетки вниз — на ряд клавиатуры ниже."""
        def cells(keys):
            return {key.code: (key.grid, key.col) for key in keys if key.code is not None}

        first = cells(I.bayan_right_layout("b", 5, 0))
        second = cells(I.bayan_right_layout("b", 5, 1))
        self.assertEqual(set(first), ALL_CODES)
        self.assertEqual({code: (grid + 1, col) for code, (grid, col) in first.items()}, second)
        # клавиша, приехав на соту вниз-вправо, играет на полтона выше: Tab — ля#2 → си2
        notes = {(key.grid, key.col): key.semi for key in I.bayan_right_layout("b", 5, 0)}
        for key in I.bayan_right_layout("b", 5, 1):
            if key.code is not None and key.code not in I.ROW_ZXC_FULL:
                self.assertEqual(key.semi - notes[(key.grid - 1, key.col)], 1)

    def test_c_system_is_vertical_mirror(self):
        """C-griff — перевёрнутый B-griff: ряды меняются местами верх↔низ, до — в наружном ряду."""
        for rows in (3, 4, 5):
            b = I.bayan_right_layout("b", rows)
            c = I.bayan_right_layout("c", rows)
            for j in range(rows):
                lower = [k.semi for k in b if k.row == j]
                upper = [k.semi for k in c if k.row == rows - 1 - j]
                self.assertEqual({m % 12 for m in lower}, {m % 12 for m in upper})
        c3 = I.bayan_right_layout("c", 3)
        self.assertEqual(midi(c3, I.KEY_CAPS), 48)   # в C-griff до — в наружном ряду

    def test_mirror_reflects_the_grid(self):
        """«ЗЕРКАЛО»: нота столбца уходит в зеркальный столбец того же ряда."""
        for rows in (3, 4, 5):
            plain = {(k.row, k.grid, k.col): k for k in I.bayan_right_layout("b", rows)}
            for key in I.bayan_right_layout("b", rows, mirror=True):
                twin = plain[(key.row, key.grid, I.GRID_COLS - 1 - key.col)]
                self.assertEqual((key.semi, key.code), (twin.semi, key.code))
        keys = I.bayan_right_layout("b", 4, mirror=True)
        self.assertEqual(midi(keys, I.KEY_GRAVE), 87)       # ` ~ ` → ми-бемоль6
        self.assertEqual(midi(keys, I.KEY_BACKSPACE), 48)   # Backspace → до3

    def test_range_and_labels(self):
        for rows in (3, 4, 5):
            for key in I.bayan_right_layout("b", rows):
                self.assertTrue(36 <= key.semi + 60 <= 96)
                self.assertEqual(key.label, I.NOTE_NAMES[(key.semi + 60) % 12])


# ------------------------------------------------------------------- левая рука


class StradellaLeftHand(unittest.TestCase):
    def test_rows_from_bellows(self):
        layout = I.left_layout("bayan", 0)
        self.assertTrue(layout.angled and layout.mirror)
        self.assertEqual([row.title for row in layout.rows],
                         ["ТЕРЦИЯ", "БАС", "МАЖОР", "МИНОР", "СЕПТИМА"])
        self.assertEqual([row.stagger for row in layout.rows], [0.0, 0.5, 1.0, 1.5, 2.0])

    def test_mirror_f_is_at_the_right_edge(self):
        """Фа — у правого края (у меха), си — у левого; квинты идут справа налево."""
        bass = I.left_layout("bayan", 1).rows[1]              # окно 2–5: бас на цифрах
        self.assertEqual(bass.codes[0], I.KEY_GRAVE)
        self.assertEqual(bass.cells[0].col, 0)
        self.assertEqual(bass.cells[0].notes, (48,))          # ` → до3 (второй круг)
        self.assertEqual(bass.cells[1].notes, (53,))          # 1 → фа3
        self.assertEqual(bass.cells[-2].notes, (41,))         # Backspace → фа2
        pcs = [cell.notes[0] % 12 for cell in bass.cells]
        self.assertEqual(pcs, [(5 + 7 * c) % 12 for c in range(13, -2, -1)])
        bass = I.left_layout("bayan", 0).rows[1]              # окно 1–4: бас на Tab-ряду
        self.assertEqual((bass.cells[0].label, bass.cells[-2].label), ("C", "F"))
        self.assertEqual(bass.cells[0].notes, (48,))          # Tab → до3
        self.assertEqual(bass.cells[-3].notes, (36,))         # ] → до2
        self.assertEqual(bass.cells[-2].notes, (41,))         # \ → фа2, у самого края
        self.assertEqual(bass.cells[-1].notes, (34,))         # серая кнопка правее — си-бемоль1

    def test_rows_follow_the_keyboard_rows(self):
        """Окно 1–4: терция на цифрах, бас на Tab, мажор на Caps, минор на Shift."""
        layout = I.left_layout("bayan", 0)
        kinds = {row.cells[0].kind: row.codes for row in layout.rows}
        self.assertEqual(kinds["third"], I.ROW_NUM_FULL)
        self.assertEqual(kinds["bass"], I.ROW_QWE_FULL)
        self.assertEqual(kinds["major"], I.ROW_ASD_FULL)
        self.assertEqual(kinds["minor"], I.ROW_ZXC_FULL)
        self.assertEqual(kinds["7"], ())

    def test_window_with_space(self):
        layout = I.left_layout("bayan", 1)
        kinds = {row.cells[0].kind: row.codes for row in layout.rows}
        self.assertEqual(kinds["third"], ())
        self.assertEqual(kinds["bass"], I.ROW_NUM_FULL)
        self.assertEqual(kinds["major"], I.ROW_QWE_FULL)
        self.assertEqual(kinds["minor"], I.ROW_ASD_FULL)
        self.assertEqual(kinds["7"], I.ROW_ZXC_FULL)

    def test_chords_and_thirds(self):
        layout = I.left_layout("bayan", 1)
        cells = {(row.cells[0].kind, cell.label): cell for row in layout.rows for cell in row.cells}
        self.assertEqual(cells["bass", "C"].notes, (36,))                 # до2
        self.assertEqual(cells["third", "E"].notes, (40,))                # ми2 над до
        self.assertEqual(cells["major", "C"].notes, (48, 52, 55))
        self.assertEqual(cells["minor", "Cm"].notes, (48, 51, 55))
        self.assertEqual(cells["7", "C7"].notes, (48, 52, 55, 58))
        self.assertEqual(cells["7", "C7"].label, "C7")
        for (kind, _label), cell in cells.items():
            if kind == "third":
                root = I.ROOT_NAMES[(cell.notes[0] - 4) % 12]
                self.assertEqual(cells["bass", root].notes[0] % 12, (cell.notes[0] - 4) % 12)

    def test_columns_of_one_circle_share_verticals(self):
        """Терция и мажор до — на одной вертикали, бас и минор до — на полшага правее."""
        for window in (0, 1):
            rows = I.left_layout("bayan", window).rows
            for k in range(12):                        # колонка квинтового круга
                want = [(0, 13 - k), (1, 13 - k), (2, 12 - k), (3, 12 - k), (4, 11 - k)]
                self.assertEqual([rows[r].cells[c].kind for r, c in want],
                                 ["third", "bass", "major", "minor", "7"])
            self.assertEqual([(cell.label) for cell in rows[4].cells[:3]], ["B♭7", "E♭7", "G♯7"])
        self.assertNotEqual(I.left_layout("piano", 0).angled, True)

    def test_buttons_sit_in_the_same_cells_as_the_right_hand(self):
        """Обе руки — одна сетка сот 15×5: кнопки левой стоят на местах кнопок правой."""
        def position(col, grid):
            return round(col + I.GRID_STAGGER * grid, 1)     # в кнопках от левого края сетки

        for window in (0, 1):
            layout = I.left_layout("bayan", window)
            self.assertEqual({(r, c.col) for r, row in enumerate(layout.rows) for c in row.cells},
                             {(k.grid, k.col) for k in I.bayan_right_layout("b", 5, window)})
            self.assertEqual(len({(r, c.col) for r, row in enumerate(layout.rows) for c in row.cells}),
                             I.GRID_COLS * I.GRID_ROWS)
            # 15 столбцов в полшага друг от друга — ступенька рядов заполнена без дыр
            left = sorted({position(c.col, r) for r, row in enumerate(layout.rows) for c in row.cells})
            self.assertEqual(left, [i / 2 for i in range(33)])
            # клавиша одного и того же физического ряда в обеих руках — в одной соте
            left_cells = {code: (r, c.col) for r, row in enumerate(layout.rows)
                          for code, c in zip(row.codes, row.cells)}
            right_cells = {k.code: (k.grid, k.col) for k in I.bayan_right_layout("b", 5, window)
                           if k.code is not None}
            self.assertEqual(left_cells, right_cells)

    def test_window_moves_the_keys_one_row_down(self):
        """«1–4 ⇄»: клавиши едут на ряд сетки вниз, ряд без клавиш — на противоположный край."""
        def cell_of(layout, code):
            return next((r, c.col) for r, row in enumerate(layout.rows)
                        for key, c in zip(row.codes, row.cells) if key == code)

        first, second = I.left_layout("bayan", 0), I.left_layout("bayan", 1)
        self.assertEqual(cell_of(first, I.KEY_TAB), (1, 0))
        self.assertEqual(cell_of(second, I.KEY_TAB), (2, 0))
        self.assertEqual(cell_of(first, I.KEY_CAPS), (2, 0))
        self.assertEqual(cell_of(second, I.KEY_CAPS), (3, 0))
        self.assertEqual(cell_of(first, I.KEY_GRAVE), (0, 0))
        self.assertEqual(cell_of(second, I.KEY_GRAVE), (1, 0))
        self.assertEqual([bool(row.codes) for row in first.rows], [True, True, True, True, False])
        self.assertEqual([bool(row.codes) for row in second.rows], [False, True, True, True, True])
        # аккорд остаётся в своей соте: ряд мажора в окне 1–4 играют Caps, в окне 2–5 — Tab
        self.assertEqual(first.rows[2].cells[0].label, second.rows[2].cells[0].label)

    def test_left_mirror_turns_the_circle(self):
        """«ЗЕРКАЛО»: сетка отражена — фа у левого края, квинты идут вверх слева направо."""
        plain, mirror = I.left_layout("bayan", 0), I.left_layout("bayan", 0, mirror=True)
        self.assertTrue(plain.mirror and not mirror.mirror)
        for a, b in zip(plain.rows, mirror.rows, strict=True):
            self.assertEqual((a.codes, a.stagger), (b.codes, b.stagger))
            self.assertEqual([c.notes for c in a.cells], [c.notes for c in b.cells][::-1])
        bass = mirror.rows[1]
        self.assertEqual([c.label for c in bass.cells],
                         ["B♭", "F", "C", "G", "D", "A", "E", "B", "F♯", "C♯", "G♯", "E♭", "B♭", "F", "C"])
        self.assertEqual(bass.cells[1].notes, (41,))         # Q → фа2
        self.assertEqual(bass.cells[13].notes, (53,))        # \ → фа3
        self.assertEqual(mirror.rows[2].cells[2].label, "F")  # S → фа мажор

    def test_every_key_is_used_once(self):
        for shift in (0, 1):
            layout = I.left_layout("bayan", shift)
            codes = [code for row in layout.rows for code in row.codes]
            self.assertEqual(len(codes), len(set(codes)))
            self.assertEqual(set(codes), ALL_CODES)
            for row in layout.rows:
                for code in row.codes:
                    self.assertIn(code, I.KEY_LABELS)
                self.assertEqual(len(row.cells), I.GRID_COLS)       # ряд сетки целиком


# ------------------------------------------------------------------ маршрутизатор


class RouterRightHand(unittest.TestCase):
    def test_notes_and_held_codes(self):
        router = make_router(4)
        self.assertEqual(midi(list(router.right_keys), 0x1E), 50)     # A → ре3: ряд Caps сдвинут
        press(router, 0x1E)
        press(router, 0x02)
        self.assertEqual(router.engine.named("note_on"),
                         [("note_on", f"{RIGHT}#0#30", 50), ("note_on", f"{RIGHT}#0#2", 48)])
        self.assertEqual(router.right_pressed_codes, {0x1E, 0x02})
        self.assertEqual(router.sounding_notes, [48, 50])
        press(router, 0x1E, down=False)
        self.assertEqual(router.right_pressed_codes, {0x02})
        self.assertEqual(router.sounding_notes, [48])
        self.assertEqual(router.engine.named("note_off"), [("note_off", f"{RIGHT}#0#30")])

    def test_backspace_is_a_playing_key_not_panic(self):
        router = make_router(4)
        router.engine.calls.clear()
        press(router, 0x1E)
        press(router, 0x0E)
        self.assertIn(84, router.sounding_notes)
        self.assertEqual(router.engine.named("all_notes_off"), [])
        press(router, 0x0D)   # =
        press(router, 0x1C)   # Enter
        press(router, 0x36)   # правый Shift
        self.assertEqual(sorted(router.sounding_notes), [50, 81, 83, 84])

    def test_octave_shift(self):
        router = make_router(4)
        router.octave = 3
        press(router, 0x02)
        self.assertEqual(router.sounding_notes, [36])

    def test_space_is_accent_and_window_is_set_by_its_own_switch(self):
        router = make_router(5)
        router.engine.calls.clear()
        press(router, 0x39)
        self.assertEqual(router.engine.named("set_accent"), [("set_accent", True)])
        self.assertTrue(router.accent)
        self.assertEqual((router.left_window, router.right_window), (0, 0))
        press(router, 0x39, down=False)
        self.assertFalse(router.accent)
        router.set_right_window(1)
        self.assertEqual(router.right_window, 1)
        press(router, 0x2C)
        self.assertEqual(router.sounding_notes, [52])         # окно 2–5: Z → ми3 (ряд 5)
        router.set_left_window(1)
        self.assertEqual(router.left_window, 1)
        router.set_rows(4)
        self.assertEqual(router.right_window, 0)              # пяти рядов нет — окно закрыто

    def test_rows_setting(self):
        router = make_router(4)
        router.set_rows(5)
        self.assertEqual(router.rows, 5)
        router.set_rows(9)
        self.assertEqual(router.rows, 5)
        router.set_rows(1)
        self.assertEqual(router.rows, 3)

    def test_caps_lock_neutralised_only_for_playing_keys(self):
        router = make_router(4)
        calls = []
        import bayan.router as module
        original = module.neutralize_capslock
        module.neutralize_capslock = lambda: calls.append(1)
        try:
            router.window_active = False
            press(router, I.KEY_CAPS)
            self.assertEqual(calls, [])
            router.window_active = True
            press(router, I.KEY_CAPS)
            self.assertEqual(calls, [1])
            press(router, I.KEY_CAPS, down=False)
            self.assertEqual(calls, [1])
        finally:
            module.neutralize_capslock = original

    def test_right_mirror_keeps_keys_and_swaps_notes(self):
        """«ЗЕРКАЛО» правой руки: клавиши на местах, ноты отражены, взятые ноты снимаются."""
        router = make_router(4)
        press(router, 0x02)                    # 1 → до3
        self.assertEqual(router.sounding_notes, [48])
        router.set_right_mirror(True)
        self.assertEqual(router.sounding_notes, [])
        self.assertEqual(router.right_mirror, True)
        self.assertEqual(set(router._right_map), ALL_CODES)
        press(router, 0x02)                    # 1 → до6
        self.assertEqual(router.sounding_notes, [84])
        router.set_right_mirror(True)          # повторный вызов ничего не делает
        self.assertEqual(router.sounding_notes, [84])
        router.set_right_mirror(False)
        self.assertEqual(router.sounding_notes, [])


class RouterLeftHand(unittest.TestCase):
    def chords(self, router: Router) -> list[tuple]:
        return [(call[1], call[2]) for call in router.engine.named("chord_on")]

    def test_mirror_and_thirds(self):
        router = make_router(4)
        press(router, 0x2B, path=LEFT)        # \ → фа2, у правого края (бас на Tab-ряду)
        press(router, 0x1B, path=LEFT)        # ] → до2
        press(router, 0x11, path=LEFT)        # W → си-бемоль2
        press(router, 0x28, path=LEFT)        # ' → до мажор
        press(router, 0x36, path=LEFT)        # правый Shift → до минор
        press(router, 0x0D, path=LEFT)        # = → ми2, терция к до (терция на цифрах)
        self.assertEqual([notes for _uid, notes in self.chords(router)],
                         [(41,), (36,), (46,), (48, 52, 55), (48, 51, 55), (40,)])
        self.assertEqual(router.last_chord["label"], "E")

    def test_window_switch_opens_sevenths(self):
        router = make_router(4)
        router.set_left_window(1)             # окно 2–5: септима на ряду со Shift
        press(router, 0x35, path=LEFT)        # / → до7
        self.assertEqual([notes for _uid, notes in self.chords(router)],
                         [(48, 52, 55, 58)])
        self.assertEqual(router.last_chord["title"], "септима")
        self.assertEqual(router.left_active, {(4, 10)})
        press(router, 0x35, down=False, path=LEFT)
        self.assertEqual(router.left_active, set())
        router.release_all()                  # окно остаётся, пока его не сменит кнопка
        self.assertEqual(router.left_window, 1)
        router.set_left_window(0)
        self.assertEqual(router.left_window, 0)

    def test_mouse_plays_unmapped_row(self):
        router = make_router(4)
        uid = router.mouse_left_down(4, 10)   # септима, до7 — ряд без клавиш
        self.assertEqual([notes for _uid, notes in self.chords(router)], [(48, 52, 55, 58)])
        self.assertEqual(router.left_active, {(4, 10)})
        router.mouse_left_up(4, 10)
        self.assertEqual(router.left_active, set())
        self.assertNotIn(uid, router.pressed)

    def test_mouse_plays_grey_buttons(self):
        """Серые кнопки правее последней клавиши ряда играют мышью."""
        router = make_router(4)
        router.mouse_left_down(2, 14)         # мажор, ряд Caps: серая кнопка за Enter
        self.assertEqual([notes for _uid, notes in self.chords(router)], [(51, 55, 58)])   # E♭
        self.assertEqual(router.left_active, {(2, 14)})

    def test_left_mirror_swaps_chords_between_keys(self):
        """«ЗЕРКАЛО» левой руки: клавиши на местах, аккорды отражены; взятые ноты снимаются."""
        router = make_router(4)
        press(router, 0x0F, path=LEFT)         # Tab → до3
        self.assertEqual(router.last_chord["title"], "бас")
        router.set_left_mirror(True)
        self.assertEqual(router.left_active, set())
        self.assertEqual(set(router._left_map), ALL_CODES)
        router.engine.calls.clear()
        press(router, 0x0F, path=LEFT)         # Tab → си-бемоль1
        press(router, 0x11, path=LEFT)         # W → до2
        press(router, 0x1F, path=LEFT)         # S → фа мажор
        self.assertEqual([notes for _uid, notes in self.chords(router)], [(34,), (36,), (53, 57, 60)])
        self.assertEqual(router.left_active, {(1, 0), (1, 2), (2, 2)})
        router.set_left_mirror(True)           # повторный вызов ничего не делает
        self.assertEqual(router.engine.named("all_notes_off"), [])
        router.set_left_mirror(False)
        self.assertEqual(router.left_active, set())

    def test_escape_key_is_not_a_note(self):
        router = make_router(4)
        press(router, 0x01)
        press(router, 0x3B)   # F1
        self.assertEqual(router.engine.named("note_on"), [])


class Settings(unittest.TestCase):
    def test_rows_are_sanitised(self):
        from bayan.config import _sanitize
        self.assertEqual(_sanitize({"bayan_rows": 5})["bayan_rows"], 5)
        self.assertEqual(_sanitize({"bayan_rows": "x"})["bayan_rows"], 4)
        self.assertEqual(_sanitize({"bayan_rows": 7})["bayan_rows"], 5)
        self.assertEqual(_sanitize({})["bayan_rows"], 4)

    def test_mirrors_are_booleans(self):
        from bayan.config import DEFAULTS, _sanitize
        for key in ("left_mirror", "right_mirror"):
            self.assertFalse(DEFAULTS[key])
            self.assertTrue(_sanitize({key: 1})[key])
            self.assertFalse(_sanitize({})[key])


# ------------------------------------------------------------------ сдвиг окна


class WindowShift(unittest.TestCase):
    """Клавиатура ПК — окно на более широком инструменте; «−»/«+» двигают его."""

    def semis(self, router: Router) -> dict:
        return {key.code: key.semi for key in router.right_keys if key.code is not None}

    def test_right_hand_button_is_minor_third(self):
        router = make_router(4)
        base = self.semis(router)
        for shift, step in ((1, 3), (2, 6), (-1, -3), (4, 12)):
            router.set_right_shift(shift)
            self.assertEqual(router.right_shift, shift)
            self.assertEqual(self.semis(router), {code: semi + step for code, semi in base.items()})
        router.set_right_shift(99)
        self.assertEqual(router.right_shift, 8)
        router.set_right_shift(-99)
        self.assertEqual(router.right_shift, -8)

    def test_right_shift_changes_played_note(self):
        router = make_router(4)
        router.set_right_shift(1)
        press(router, 0x02)
        self.assertEqual(router.sounding_notes, [51])          # 1 → ре#3 вместо до3
        router.set_right_shift(-1)
        self.assertEqual(router.sounding_notes, [])             # сдвиг снимает ноты
        press(router, 0x02)
        self.assertEqual(router.sounding_notes, [45])          # 1 → ля2

    def test_piano_right_hand_shifts_by_semitone(self):
        router = make_router(4, "accordion")
        press(router, 0x2C)
        self.assertEqual(router.sounding_notes, [60])
        press(router, 0x2C, down=False)
        router.set_right_shift(5)
        press(router, 0x2C)
        self.assertEqual(router.sounding_notes, [65])          # Z → фа4

    def test_garmon_snake_shifts_by_tone_and_khromka_not_at_all(self):
        self.assertEqual(I.right_shift_step("garmon", "snake"), 2)
        self.assertEqual(I.right_shift_step("garmon", "khromka"), 0)
        router = make_router(4, "garmon", "snake")
        base = self.semis(router)
        router.set_right_shift(1)
        self.assertEqual(self.semis(router), {code: semi + 2 for code, semi in base.items()})
        router.set_instrument("garmon", "khromka", notify=False)
        self.assertEqual(router.right_shift, 0)
        router.set_right_shift(3)
        self.assertEqual(router.right_shift, 0)

    def test_garmon_rows_sit_in_the_top_of_the_grid(self):
        """Два ряда гармони встают в верхние ряды сот; зеркало меняет ноты на клавишах."""
        keys = I.right_layout("garmon", "snake")
        self.assertEqual({k.grid for k in keys}, {0, 1})
        self.assertEqual(midi(keys, 0x10), 60)                 # Q → до4
        self.assertEqual(midi(keys, 0x02), 61)                 # 1 → до#4
        mirrored = I.right_layout("garmon", "snake", mirror=True)
        self.assertEqual({(k.grid, k.col, k.code) for k in mirrored},
                         {(k.grid, k.col, k.code) for k in keys})
        self.assertEqual(midi(mirrored, 0x10), 60 + 2 * 12)    # Q → до6
        self.assertEqual(midi(mirrored, I.KEY_BACKSLASH), 60)  # \ → до4

    def test_left_hand_button_is_fifth(self):
        router = make_router(4)

        def cell(row: int, col: int):
            return router._left_cells[row, col]                  # словарь пересоздаётся при сдвиге

        self.assertEqual(cell(1, 12).notes, (36,))               # `=` → до2
        router.set_left_shift(1)
        self.assertEqual(cell(1, 12).notes, (43,))               # `=` → соль2
        self.assertEqual(cell(1, 13).notes, (36,))               # Backspace → до2
        self.assertEqual(cell(2, 11).notes, (55, 59, 62))        # `'` → соль мажор
        self.assertEqual(cell(2, 11).label, "G")
        self.assertEqual(cell(0, 12).notes, (47,))               # `=` → си2, терция к соль
        router.set_left_shift(-1)
        self.assertEqual(cell(1, 13).notes, (34,))               # Backspace → си-бемоль1
        self.assertEqual(cell(1, 12).notes, (41,))               # `=` → фа2
        router.set_left_shift(99)
        self.assertEqual(router.left_shift, 8)                 # предел ±SHIFT_MAX
        self.assertEqual(cell(1, 12).notes, (44,))              # `=` → соль#2

    def test_left_shift_keeps_window_geometry(self):
        plain = I.left_layout("bayan", 0, 0)
        moved = I.left_layout("bayan", 0, 3)
        for a, b in zip(plain.rows, moved.rows, strict=True):
            self.assertEqual((a.codes, a.stagger), (b.codes, b.stagger))
            self.assertEqual([c.col for c in a.cells], [c.col for c in b.cells])
        self.assertEqual(moved.rows[1].cells[13].label, "D")   # Backspace: фа + 3 квинты → ре
        self.assertEqual(moved.rows[1].cells[13].notes, (38,))

    def test_left_shift_plays_transposed_chords(self):
        router = make_router(4)
        press(router, 0x1E, path=LEFT)                         # A → си-бемоль мажор
        self.assertEqual([call[2] for call in router.engine.named("chord_on")], [(58, 62, 65)])
        router.set_left_shift(2)
        self.assertEqual(router.sounding_notes, [])             # сдвиг снимает аккорд
        press(router, 0x1E, path=LEFT)                         # та же клавиша → до мажор
        self.assertEqual([call[2] for call in router.engine.named("chord_on")],
                         [(58, 62, 65), (48, 52, 55)])
        self.assertEqual(router.last_chord["label"], "C")

    def test_legacy_left_hand_follows_the_circle(self):
        plain = I.left_layout("piano", 0, 0)
        self.assertEqual([c.label for c in plain.rows[0].cells],
                         ["B♭", "F", "C", "G", "D", "A", "E", "B", "F♯", "C♯"])
        moved = I.left_layout("piano", 0, 1)
        self.assertEqual([c.label for c in moved.rows[0].cells][:3], ["F", "C", "G"])
        self.assertEqual(moved.rows[0].cells[0].notes, (41,))

    def test_garmon_left_hand_has_no_shift(self):
        self.assertEqual(I.left_shift_step("garmon"), 0)
        router = make_router(4, "garmon", "snake")
        router.set_left_shift(2)
        self.assertEqual(router.left_shift, 0)

    def test_shifts_are_sanitised(self):
        from bayan.config import _sanitize
        self.assertEqual(_sanitize({"right_shift": 99})["right_shift"], 8)
        self.assertEqual(_sanitize({"left_shift": "x"})["left_shift"], 0)
        self.assertEqual(_sanitize({})["left_shift"], 0)


# -------------------------------------------------------------------- интерфейс


@unittest.skipUnless(sys.platform == "win32", "нужен Tk и Windows")
class Ui(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tkinter as tk
        import bayan.app as app_module
        from bayan.app import BayanUI
        from bayan.backend import SilentBackend
        from bayan.config import DEFAULTS
        from bayan.engine import SynthEngine
        from bayan.router import Router

        # Тесты не должны трогать настройки пользователя в %APPDATA%.
        cls.saved: list[dict] = []
        cls.real_save = app_module.save_settings
        app_module.save_settings = cls.saved.append
        cls.tk = tk
        cls.engine = SynthEngine()
        cls.backend = SilentBackend(cls.engine)
        cls.backend.start()
        cls.hub = type("Hub", (), {"events": queue.Queue(), "stop": lambda self: None})()
        cls.router = Router(cls.engine)
        cls.router.rows = 4
        cls.root = tk.Tk()
        settings = {**DEFAULTS, "instrument": "bayan", "bayan_rows": 4}
        cls.ui = BayanUI(cls.root, cls.engine, cls.backend, cls.hub, cls.router, settings)
        cls.router.hand_of = {RIGHT: "right"}
        cls.router.background = True

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()
        cls.backend.stop()
        app_module = sys.modules["bayan.app"]
        app_module.save_settings = cls.real_save

    def test_every_drawn_button_is_hit_at_its_centre(self):
        ui, router = self.ui, self.router
        self.assertEqual(len(ui.right_buttons), len(router.right_keys))
        seen = set()
        for btn in ui.right_buttons.values():
            kx, ky, w, h = btn["rect"]
            cx, cy = kx + w / 2, ky + h / 2
            hit = ui._right_at(int(cx), int(cy))
            self.assertIs(hit, btn)
            seen.add(btn["key"].code)
        self.assertEqual(seen - {None}, ALL_CODES)             # серые кнопки тоже кликаются
        self.assertIn(None, seen)
        self.assertIsNone(ui._right_at(0, 0))
        for position, cell in ui.left_cells.items():
            cx, cy = cell["xy"]
            self.assertEqual(ui._left_at(int(cx), int(cy)), position)

    def test_press_lights_every_button_with_the_same_note(self):
        """Горят все кнопки с прозвучавшей нотой: до3 — на 1 и на Z."""
        ui, router = self.ui, self.router
        btn = next(b for b in ui.right_buttons.values() if b["key"].code == 0x02)   # 1 → до3
        twin = next(b for b in ui.right_buttons.values() if b["key"].code == 0x2A)  # Shift → до3
        other = next(b for b in ui.right_buttons.values() if b["key"].code == 0x1E)  # A → ре3
        kx, ky, w, h = btn["rect"]
        event = type("Ev", (), {"x": int(kx + w / 2), "y": int(ky + h / 2)})()
        ui._on_press(event)
        self.assertEqual(router.sounding_notes, [48])
        ui._update_keys()
        self.assertTrue(btn["on"])
        self.assertTrue(twin["on"])
        self.assertFalse(other["on"])
        ui._on_release(event)
        self.assertEqual(router.sounding_notes, [])
        ui._update_keys()
        self.assertFalse(btn["on"])
        self.assertFalse(twin["on"])

    def test_keyboard_press_lights_same_notes(self):
        ui, router = self.ui, self.router
        press(router, 0x2C)                      # Z → ре#3; на клавише 2 та же нота
        ui._update_keys()
        lit = {b["key"].code for b in ui.right_buttons.values() if b["on"]}
        self.assertEqual(lit, {0x2C, 0x03})
        press(router, 0x2C, down=False)

    def test_caps_and_shift_rows_sit_one_button_right(self):
        """Caps — под клавишей 1, A — под 2; Shift — под Q, Z — под W."""
        ui = self.ui
        centre = {}
        for btn in ui.right_buttons.values():
            kx, _ky, w, _h = btn["rect"]
            centre[btn["key"].code] = kx + w / 2
        for lower, upper in ((I.KEY_CAPS, I.KEY_GRAVE), (0x1E, 0x02),      # Caps, A против ` ~ `, 1
                             (I.KEY_LSHIFT, I.KEY_TAB), (0x2C, 0x10)):     # Shift, Z против Tab, Q
            self.assertAlmostEqual(centre[lower] - centre[upper], ui.px(33), delta=1)

    def test_keys_of_both_hands_share_cells(self):
        """Одна и та же клавиша в левой и правой руке стоит в одной соте (по вертикали)."""
        ui = self.ui
        left = {}
        for row, line in enumerate(self.router.left_view.rows):
            for code, cell in zip(line.codes, line.cells):
                cx, cy = ui.left_cells[(row, cell.col)]["xy"]
                left[code] = cy
        for btn in ui.right_buttons.values():
            code = btn["key"].code
            if code is not None:
                self.assertEqual(btn["rect"][1] + btn["rect"][3] / 2, left[code])

    def test_piano_labels_and_light_follow_shift(self):
        ui, router = self.ui, self.router
        router.set_instrument("accordion", notify=False)
        ui._refresh_layout()
        self.assertEqual(ui.canvas.itemcget(ui.piano[0]["note"], "text"), "C4")
        ui._shift_window("right", 5)
        self.assertEqual(ui.canvas.itemcget(ui.piano[0]["note"], "text"), "F4")
        self.assertEqual(ui._button_midi(ui.piano[0]), 65)
        press(router, 0x2C)
        ui._update_keys()
        self.assertTrue(ui.piano[0]["on"])
        press(router, 0x2C, down=False)
        ui._update_keys()
        self.assertFalse(ui.piano[0]["on"])
        router.set_right_shift(0)
        router.set_instrument("bayan", "b", notify=False)
        ui._refresh_layout()

    def test_playing_keys_do_not_reach_tk(self):
        root = self.root
        for seq in ("<Tab>", "<Shift-Tab>", "<Return>", "<BackSpace>", "<space>"):
            script = root.tk.call("bind", root._w, seq)
            self.assertIn("break", script, seq)   # Tk оборачивает: if {... == "break"} break

    def test_cycle_rows_updates_chip_and_layout(self):
        ui, router = self.ui, self.router
        ui._cycle_rows()
        self.assertEqual(router.rows, 5)
        self.assertEqual(ui.settings["bayan_rows"], 5)
        self.assertEqual(router.right_window, 0)
        self.assertEqual(1 + max(k.row for k in router.right_keys), 5)
        ui._cycle_rows()
        self.assertEqual(router.rows, 3)
        ui._cycle_rows()
        self.assertEqual(router.rows, 4)

    def test_shift_steppers_move_both_windows(self):
        ui, router = self.ui, self.router
        key1 = next(b for b in ui.right_buttons.values() if b["key"].code == 0x02)
        self.assertEqual(ui.canvas.itemcget(key1["note"], "text"), "C3")
        ui.right_shift_group["plus"].action()
        self.assertEqual(router.right_shift, 1)
        self.assertEqual(ui.settings["right_shift"], 1)
        key1 = next(b for b in ui.right_buttons.values() if b["key"].code == 0x02)
        self.assertEqual(ui.canvas.itemcget(key1["note"], "text"), "D#3")
        self.assertEqual(ui.canvas.itemcget(ui.right_shift_group["value"], "text"), "+1")
        ui.right_shift_group["minus"].action()
        ui.right_shift_group["minus"].action()
        self.assertEqual(router.right_shift, -1)
        self.assertEqual(ui.canvas.itemcget(ui.right_shift_group["value"], "text"), "−1")
        ui.left_shift_group["plus"].action()
        self.assertEqual(router.left_shift, 1)
        self.assertEqual(ui.settings["left_shift"], 1)
        cell = ui.left_cells[(1, 12)]                            # `=` → до2, после сдвига — соль2
        self.assertEqual(ui.canvas.itemcget(cell["txt"], "text"), "G")
        self.assertEqual(ui.canvas.itemcget(ui.left_shift_group["value"], "text"), "+1")
        for group in (ui.left_shift_group, ui.right_shift_group):
            self.assertEqual(ui.canvas.itemcget(group["value"], "state"), "normal")
        ui._shift_window("right", 1)
        ui._shift_window("left", -1)

    def test_shift_stepper_hidden_for_irregular_layout(self):
        ui, router = self.ui, self.router
        router.set_instrument("garmon", "khromka", notify=False)
        ui._refresh_layout()
        for item in (ui.right_shift_group["value"], ui.right_shift_group["label"],
                     ui.right_shift_group["plus"].img_id, ui.left_shift_group["value"]):
            self.assertEqual(ui.canvas.itemcget(item, "state"), "hidden")
        for group in (ui.left_shift_group, ui.right_shift_group):
            plus = group["plus"]
            self.assertIsNone(ui._chip_hit(plus.x + plus.w // 2, plus.y + plus.h // 2))
        router.set_instrument("garmon", "snake", notify=False)
        ui._refresh_layout()
        self.assertEqual(ui.canvas.itemcget(ui.right_shift_group["value"], "state"), "normal")
        self.assertEqual(ui.canvas.itemcget(ui.left_shift_group["value"], "state"), "hidden")
        router.set_instrument("bayan", "b", notify=False)
        ui._refresh_layout()

    def test_window_switch_shows_two_ready_sets(self):
        """Кнопка «1–4 ⇄»: оба комплекта рядов рисуются по одному разу и лишь показываются."""
        ui, router = self.ui, self.router
        self.assertEqual(ui.canvas.itemcget(ui.right_window_chip.img_id, "state"), "hidden")
        ui._cycle_rows()                                        # 4 → 5 рядов
        self.assertEqual(ui.canvas.itemcget(ui.right_window_chip.img_id, "state"), "normal")
        self.assertEqual(ui.canvas.itemcget(ui.right_window_chip.text_id, "text"), "1–4  ⇄")
        left0 = {pos: cell["img"] for pos, cell in ui.left_cells.items()}
        right0 = [btn["img"] for btn in ui.right_buttons.values()]
        ui.right_window_chip.action()
        self.assertEqual((router.right_window, ui.settings["right_window"]), (1, 1))
        self.assertEqual(ui.canvas.itemcget(ui.right_window_chip.text_id, "text"), "2–5  ⇄")
        self.assertEqual(router.left_window, 0)                  # руки переключаются раздельно
        ui.left_window_chip.action()
        self.assertEqual((router.left_window, ui.settings["left_window"]), (1, 1))
        self.assertEqual(ui.canvas.itemcget(ui.left_window_chip.text_id, "text"), "2–5  ⇄")
        left1 = {pos: cell["img"] for pos, cell in ui.left_cells.items()}
        right1 = [btn["img"] for btn in ui.right_buttons.values()]
        self.assertEqual(len(right0), len(right1))
        self.assertTrue(set(left0.values()).isdisjoint(left1.values()))
        self.assertTrue(set(right0).isdisjoint(right1))
        for item in list(left0.values()) + right0:
            self.assertEqual(ui.canvas.itemcget(item, "state"), "hidden")
        for item in list(left1.values()) + right1:
            self.assertEqual(ui.canvas.itemcget(item, "state"), "normal")
        for btn in ui.right_buttons.values():                  # второй комплект кликается
            kx, ky, w, h = btn["rect"]
            self.assertIs(ui._right_at(int(kx + w / 2), int(ky + h / 2)), btn)
        for window, left, right in ((0, left0, right0), (1, left1, right1), (0, left0, right0)):
            router.set_right_window(window)
            router.set_left_window(window)
            ui._refresh_layout()
            self.assertEqual({pos: cell["img"] for pos, cell in ui.left_cells.items()}, left)
            self.assertEqual([btn["img"] for btn in ui.right_buttons.values()], right)
            self.assertEqual(ui.canvas.itemcget(left[(1, 1)], "state"), "normal")
        find = ui.canvas.find_withtag
        self.assertEqual(len(find("left_keys")), len(find("left_w0")) + len(find("left_w1")))
        self.assertEqual(len(find("right_keys")), len(find("right_w0")) + len(find("right_w1")))
        router.set_rows(3)                                      # другие ряды — всё заново
        ui._refresh_layout()
        self.assertEqual(set(ui._right_sets), {0})
        # каждая кнопка — круг и нота, у клавиш ещё подпись, пустые соты — только круг
        live = sum(1 for k in router.right_keys if k.code is not None)
        empty = I.GRID_COLS * (I.GRID_ROWS - 3)
        self.assertEqual(len(find("right_keys")), 2 * len(router.right_keys) + live + empty)
        self.assertEqual(ui.canvas.itemcget(ui.right_window_chip.img_id, "state"), "hidden")
        router.set_left_window(0)
        router.set_rows(4)
        ui._refresh_layout()

    def test_mirror_buttons_reflect_each_hand(self):
        """Кнопки «ЗЕРКАЛО» под клавиатурой: каждая рука отражается отдельно, состояние сохраняется."""
        ui, router = self.ui, self.router
        for chip in (ui.left_mirror_chip, ui.right_mirror_chip):
            self.assertEqual(ui.canvas.itemcget(chip.img_id, "state"), "normal")
            self.assertEqual(ui.canvas.itemcget(chip.text_id, "text"), "ЗЕРКАЛО")
        one = next(b for b in ui.right_buttons.values() if b["key"].code == 0x02)   # 1 → до3
        self.assertEqual(ui.canvas.itemcget(one["note"], "text"), "C3")
        ui.right_mirror_chip.action()
        self.assertEqual((router.right_mirror, ui.settings["right_mirror"]), (True, True))
        self.assertFalse(router.left_mirror)                        # руки переключаются раздельно
        self.assertEqual(ui.right_mirror_chip.state, "active")
        self.assertEqual(ui.left_mirror_chip.state, "normal")
        one = next(b for b in ui.right_buttons.values() if b["key"].code == 0x02)
        self.assertEqual(ui.canvas.itemcget(one["note"], "text"), "C6")
        self.assertEqual(ui.canvas.itemcget(one["note"], "state"), "normal")   # новая сетка нарисована
        kx, ky, w, h = one["rect"]
        self.assertIs(ui._right_at(int(kx + w / 2), int(ky + h / 2)), one)
        ui.left_mirror_chip.action()
        self.assertEqual((router.left_mirror, ui.settings["left_mirror"]), (True, True))
        self.assertEqual(ui.canvas.itemcget(ui.left_cells[(1, 0)]["txt"], "text"), "B♭")   # Tab
        ui.right_mirror_chip.action()
        self.assertEqual((router.right_mirror, ui.right_mirror_chip.state), (False, "normal"))
        self.assertTrue(router.left_mirror)
        ui._save_now()
        saved = self.saved[-1]                                   # уходит в настройки, не в %APPDATA%
        self.assertEqual((saved["left_mirror"], saved["right_mirror"]), (True, False))
        ui.left_mirror_chip.action()

    def test_mirror_buttons_hidden_without_a_grid(self):
        ui, router = self.ui, self.router
        router.set_instrument("accordion", notify=False)
        ui._refresh_layout()
        self.assertEqual(ui.canvas.itemcget(ui.left_mirror_chip.img_id, "state"), "normal")
        self.assertEqual(ui.canvas.itemcget(ui.right_mirror_chip.img_id, "state"), "hidden")
        router.set_instrument("garmon", "snake", notify=False)
        ui._refresh_layout()
        self.assertEqual(ui.canvas.itemcget(ui.right_mirror_chip.img_id, "state"), "normal")
        self.assertEqual(len(ui.right_buttons), len(router.right_keys))
        router.set_instrument("piano", notify=False)
        ui._refresh_layout()
        self.assertEqual(ui.canvas.itemcget(ui.left_mirror_chip.img_id, "state"), "hidden")
        router.set_instrument("bayan", "b", notify=False)
        ui._refresh_layout()

    def test_grid_buttons_of_both_hands_are_the_same_size(self):
        ui = self.ui
        left = next(iter(ui.left_cells.values()))
        right = next(iter(ui.right_buttons.values()))
        self.assertEqual(left["r"] * 2, ui.px(28))
        self.assertEqual((right["rect"][2], right["rect"][3]), (ui.px(28), ui.px(28)))
        self.assertEqual(len(ui.left_cells), I.GRID_COLS * I.GRID_ROWS)

    def test_escape_releases_notes_when_nothing_is_open(self):
        ui, router = self.ui, self.router
        press(router, 0x02)
        self.assertEqual(router.sounding_notes, [48])
        ui._escape()
        self.assertEqual(router.sounding_notes, [])


if __name__ == "__main__":
    unittest.main()
