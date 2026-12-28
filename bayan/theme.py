"""Оформление: фон, «панели», клавиши-спрайты.

Всё рисуется математикой и PIL — никаких внешних картинок. Спрайты
строятся с трёхкратным суперсэмплингом, поэтому кнопки и клавиши
получаются с чистыми сглаженными краями, свечением и мягкой тенью.
"""

from __future__ import annotations

from typing import Iterable, Sequence

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

Color = tuple[int, int, int]
ColorA = tuple[int, int, int, int]

BG_TOP: Color = (10, 12, 15)
BG_BOTTOM: Color = (23, 26, 32)
CARD: Color = (18, 21, 26)
CARD_2: Color = (21, 24, 30)
LINE: ColorA = (255, 255, 255, 14)

GOLD: Color = (228, 180, 92)
GOLD_DEEP: Color = (176, 128, 52)
GOLD_PALE: Color = (247, 219, 158)
AMBER: Color = (244, 195, 106)
TEXT: Color = (236, 230, 218)
MUTED: Color = (143, 149, 159)
DIM: Color = (95, 101, 111)
INK: Color = (26, 18, 7)

SS = 3  # суперсэмплинг


def hexc(value: str) -> Color:
    value = value.lstrip("#")
    return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))


def vertical_gradient(w: int, h: int, c0: Color, c1: Color) -> Image.Image:
    t = np.linspace(0.0, 1.0, max(1, h), dtype=np.float32)[:, None]
    arr = np.zeros((h, w, 3), dtype=np.float32)
    for i in range(3):
        arr[:, :, i] = c0[i] * (1.0 - t) + c1[i] * t
    return Image.fromarray(arr.astype(np.uint8), "RGB")


def _radial(size: tuple[int, int], cx: float, cy: float, radius: float, color: Color, strength: float) -> Image.Image:
    w, h = size
    ys = np.arange(h, dtype=np.float32)[:, None]
    xs = np.arange(w, dtype=np.float32)[None, :]
    d = np.sqrt((xs - cx) ** 2 + (ys - cy) ** 2) / max(1.0, radius)
    fall = np.clip(1.0 - d, 0.0, 1.0) ** 2.0
    alpha = (fall * strength * 255.0).astype(np.uint8)
    layer = np.zeros((h, w, 4), dtype=np.uint8)
    layer[:, :, 0] = color[0]
    layer[:, :, 1] = color[1]
    layer[:, :, 2] = color[2]
    layer[:, :, 3] = alpha
    return Image.fromarray(layer, "RGBA")


def _vignette(w: int, h: int, amount: float = 0.42) -> Image.Image:
    ys = np.linspace(-1.0, 1.0, h, dtype=np.float32)[:, None]
    xs = np.linspace(-1.0, 1.0, w, dtype=np.float32)[None, :]
    d = np.sqrt((xs * 0.92) ** 2 + (ys * 0.78) ** 2)
    shade = 1.0 - amount * np.clip(d - 0.25, 0.0, 1.0) ** 1.6
    arr = np.dstack([shade * 255.0] * 3).astype(np.uint8)
    return Image.fromarray(arr, "RGB")


def _grain(w: int, h: int, seed: int = 7) -> Image.Image:
    rng = np.random.default_rng(seed)
    noise = rng.normal(0.0, 1.0, (h, w)).astype(np.float32)
    noise = np.clip(128.0 + noise * 42.0, 0, 255).astype(np.uint8)
    img = Image.fromarray(noise, "L").filter(ImageFilter.GaussianBlur(0.6))
    return img.convert("RGBA")


def _rgba(color: Color, alpha: int) -> ColorA:
    return (color[0], color[1], color[2], alpha)


def make_background(
    size: tuple[int, int],
    cards: Iterable[tuple[int, int, int, int, int]],
    lines: Iterable[tuple[int, int, int, int]] = (),
    scale: float = 1.0,
) -> Image.Image:
    w, h = size
    base = vertical_gradient(w, h, BG_TOP, BG_BOTTOM).convert("RGBA")

    glow = _radial((w, h), w * 0.5, -h * 0.15, w * 0.55, GOLD, 0.055)
    base = Image.alpha_composite(base, glow)
    glow2 = _radial((w, h), w * 0.08, h * 0.9, w * 0.42, (70, 110, 140), 0.05)
    base = Image.alpha_composite(base, glow2)

    # Мягкие тени под панелями.
    shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    for x, y, cw, ch, r in cards:
        sd.rounded_rectangle(
            (x + 1, y + 10, x + cw - 1, y + ch + 12), r, fill=(0, 0, 0, 120)
        )
    shadow = shadow.filter(ImageFilter.GaussianBlur(16))
    base = Image.alpha_composite(base, shadow)

    panel = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    pd = ImageDraw.Draw(panel)
    for i, (x, y, cw, ch, r) in enumerate(cards):
        pd.rounded_rectangle((x, y, x + cw - 1, y + ch - 1), r, fill=_rgba(CARD, 255))
        # Верхний блик и тонкая рамка.
        pd.rounded_rectangle(
            (x + 1, y + 1, x + cw - 2, y + ch - 2), r - 1,
            outline=(255, 255, 255, 16), width=1,
        )
        pd.line((x + r, y + 1, x + cw - r, y + 1), fill=(255, 255, 255, 22), width=1)
        pd.line((x + r, y + ch - 2, x + cw - r, y + ch - 2), fill=(0, 0, 0, 90), width=1)
    base = Image.alpha_composite(base, panel)

    for x0, y0, x1, y1 in lines:
        glow_line = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow_line)
        gd.line((x0, y0, x1, y1), fill=_rgba(GOLD, 70), width=max(1, int(round(scale))))
        glow_line = glow_line.filter(ImageFilter.GaussianBlur(3))
        base = Image.alpha_composite(base, glow_line)

    vig = _vignette(w, h)
    base = ImageChops.multiply(base.convert("RGB"), vig).convert("RGBA")

    grain = _grain(w, h).convert("RGBA")
    grain.putalpha(5)
    base = Image.alpha_composite(base, grain)
    return base.convert("RGB")


# --------------------------------------------------------------------- спрайты


def _aa(size: tuple[int, int], draw_fn) -> Image.Image:
    w, h = size
    img = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    draw_fn(ImageDraw.Draw(img), SS)
    return img.resize((w, h), Image.LANCZOS)


def _glow_layer(w: int, h: int, radius: int, color: Color, alpha: int, blur: float, grow: int) -> Image.Image:
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((grow, grow, w - grow - 1, h - grow - 1), radius, fill=_rgba(color, alpha))
    return img.filter(ImageFilter.GaussianBlur(blur))


def round_key(diameter: int, on: bool, pad: int = 16, accent: Color = GOLD) -> Image.Image:
    """Круглая кнопка баяна: перламутр или тёплое золото."""
    w = h = diameter + pad * 2
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    if on:
        img = Image.alpha_composite(
            img, _glow_layer(w, h, diameter // 2, accent, 120, 12 * SS / SS, pad)
        )
    # Тень
    sh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    sd.ellipse((pad - 2, pad + 3, pad + diameter + 2, pad + diameter + 7), fill=(0, 0, 0, 110))
    sh = sh.filter(ImageFilter.GaussianBlur(5))
    img = Image.alpha_composite(img, sh)

    # Тело: градиент + маска
    mask = Image.new("L", (w * SS, h * SS), 0)
    ImageDraw.Draw(mask).ellipse(
        ((pad) * SS, (pad) * SS, (pad + diameter) * SS, (pad + diameter) * SS), fill=255
    )
    mask = mask.resize((w, h), Image.LANCZOS)
    if on:
        body_img = vertical_gradient(w, h, (247, 206, 132), (186, 128, 44)).convert("RGBA")
    else:
        body_img = vertical_gradient(w, h, (54, 61, 72), (24, 28, 35)).convert("RGBA")
    img.paste(body_img, (0, 0), mask)

    rim_color = (255, 232, 178, 220) if on else (198, 166, 108, 95)
    rim = _aa((w, h), lambda d, ss: d.ellipse(
        (pad * ss, pad * ss, (pad + diameter) * ss - 1, (pad + diameter) * ss - 1),
        outline=rim_color, width=max(1, ss),
    ))
    img = Image.alpha_composite(img, rim)

    top = _aa((w, h), lambda d, ss: d.arc(
        (pad * ss + 2 * ss, pad * ss + 2 * ss,
         (pad + diameter) * ss - 2 * ss, (pad + diameter) * ss - 2 * ss),
        195, 345, fill=(255, 255, 255, 55 if not on else 120), width=ss,
    ))
    img = Image.alpha_composite(img, top)
    return img


def faded(img: Image.Image, factor: float = 0.55) -> Image.Image:
    """Приглушить спрайт: так показывают ряды, не выведенные на клавиатуру."""
    out = img.copy()
    out.putalpha(out.getchannel("A").point(lambda v: int(v * factor)))
    return out


def piano_white(width: int, height: int, on: bool, pad: int = 10) -> Image.Image:
    w, h = width + pad * 2, height + pad * 2
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    if on:
        img = Image.alpha_composite(img, _glow_layer(w, h, 4, AMBER, 150, 10, pad - 2))
    sh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((pad + 1, pad + 5, pad + width - 1, pad + height + 6), 5, fill=(0, 0, 0, 105))
    img = Image.alpha_composite(img, sh.filter(ImageFilter.GaussianBlur(5)))

    radius = 4
    mask = Image.new("L", (w * SS, h * SS), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (pad * SS, pad * SS, (pad + width) * SS - 1, (pad + height) * SS - 1), radius * SS, fill=255
    )
    mask = mask.resize((w, h), Image.LANCZOS)
    if on:
        body = vertical_gradient(w, h, (255, 222, 152), (208, 150, 55)).convert("RGBA")
    else:
        body = vertical_gradient(w, h, (247, 242, 232), (206, 199, 184)).convert("RGBA")
    img.paste(body, (0, 0), mask)

    border = _aa((w, h), lambda d, ss: d.rounded_rectangle(
        (pad * ss, pad * ss, (pad + width) * ss - 1, (pad + height) * ss - 1),
        radius * ss, outline=(30, 26, 20, 120 if on else 90), width=ss,
    ))
    img = Image.alpha_composite(img, border)
    hl = _aa((w, h), lambda d, ss: d.line(
        ((pad + 4) * ss, (pad + 2) * ss, (pad + width - 4) * ss, (pad + 2) * ss),
        fill=(255, 255, 255, 110), width=ss,
    ))
    img = Image.alpha_composite(img, hl)
    return img


def piano_black(width: int, height: int, on: bool, pad: int = 8) -> Image.Image:
    w, h = width + pad * 2, height + pad * 2
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    if on:
        img = Image.alpha_composite(img, _glow_layer(w, h, 4, AMBER, 160, 9, pad - 1))
    sh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((pad + 1, pad + 3, pad + width - 1, pad + height + 3), 3, fill=(0, 0, 0, 120))
    img = Image.alpha_composite(img, sh.filter(ImageFilter.GaussianBlur(4)))

    mask = Image.new("L", (w * SS, h * SS), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (pad * SS, pad * SS, (pad + width) * SS - 1, (pad + height) * SS - 1), 3 * SS, fill=255
    )
    mask = mask.resize((w, h), Image.LANCZOS)
    if on:
        body = vertical_gradient(w, h, (250, 199, 112), (154, 96, 24)).convert("RGBA")
    else:
        body = vertical_gradient(w, h, (44, 49, 58), (11, 13, 17)).convert("RGBA")
    img.paste(body, (0, 0), mask)
    border = _aa((w, h), lambda d, ss: d.rounded_rectangle(
        (pad * ss, pad * ss, (pad + width) * ss - 1, (pad + height) * ss - 1),
        3 * ss, outline=(0, 0, 0, 200), width=ss,
    ))
    img = Image.alpha_composite(img, border)
    hl = _aa((w, h), lambda d, ss: d.line(
        ((pad + 2) * ss, (pad + 1) * ss, (pad + width - 2) * ss, (pad + 1) * ss),
        fill=(255, 255, 255, 45), width=ss,
    ))
    img = Image.alpha_composite(img, hl)
    return img


def chip(width: int, height: int, state: str = "normal", pad: int = 8) -> Image.Image:
    """Прямоугольная кнопка: normal / hover / active."""
    w, h = width + pad * 2, height + pad * 2
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    radius = height // 2
    if state == "active":
        img = Image.alpha_composite(img, _glow_layer(w, h, radius, GOLD, 75, 8, pad - 2))
    sh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle(
        (pad, pad + 3, pad + width, pad + height + 4), radius, fill=(0, 0, 0, 90)
    )
    img = Image.alpha_composite(img, sh.filter(ImageFilter.GaussianBlur(4)))

    mask = Image.new("L", (w * SS, h * SS), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (pad * SS, pad * SS, (pad + width) * SS - 1, (pad + height) * SS - 1), radius * SS, fill=255
    )
    mask = mask.resize((w, h), Image.LANCZOS)
    if state == "active":
        body = vertical_gradient(w, h, (246, 203, 128), (190, 132, 48)).convert("RGBA")
    elif state == "hover":
        body = vertical_gradient(w, h, (40, 45, 54), (25, 29, 36)).convert("RGBA")
    else:
        body = vertical_gradient(w, h, (31, 35, 42), (20, 23, 29)).convert("RGBA")
    img.paste(body, (0, 0), mask)

    edge = (255, 227, 170, 220) if state == "active" else (
        (255, 210, 140, 120) if state == "hover" else (255, 255, 255, 26)
    )
    border = _aa((w, h), lambda d, ss: d.rounded_rectangle(
        (pad * ss, pad * ss, (pad + width) * ss - 1, (pad + height) * ss - 1),
        radius * ss, outline=edge, width=ss,
    ))
    img = Image.alpha_composite(img, border)
    return img


def glow_dot(diameter: int, color: Color, alpha: int = 220, pad: int = 8) -> Image.Image:
    w = diameter + pad * 2
    img = Image.new("RGBA", (w, w), (0, 0, 0, 0))
    img = Image.alpha_composite(img, _glow_layer(w, w, diameter // 2, color, 110, 7, pad - 2))
    mask = Image.new("L", (w * SS, w * SS), 0)
    ImageDraw.Draw(mask).ellipse(
        (pad * SS, pad * SS, (pad + diameter) * SS, (pad + diameter) * SS), fill=255
    )
    mask = mask.resize((w, w), Image.LANCZOS)
    dot = Image.new("RGBA", (w, w), _rgba(color, alpha))
    img.paste(dot, (0, 0), mask)
    return img


def bellows_folds(width: int, height: int, air: float) -> list[tuple[int, int, int, int]]:
    """Координаты «меха»: возвращает прямоугольники-секции."""
    folds = 7
    span = width * (0.36 + 0.64 * max(0.0, min(1.0, air)))
    x0 = (width - span) / 2
    seg = span / folds
    return [
        (int(x0 + seg * i), int(height * 0.06), int(seg), int(height * 0.88))
        for i in range(folds)
    ]


def simple_card(width: int, height: int, radius: int = 18) -> Image.Image:
    ss = 3
    img = Image.new("RGBA", (width * ss, height * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, width * ss - 1, height * ss - 1), radius * ss,
                        fill=(18, 21, 26, 255))
    d.rounded_rectangle((ss, ss, width * ss - 1 - ss, height * ss - 1 - ss),
                        max(1, radius - 1) * ss, outline=(255, 255, 255, 20), width=ss)
    d.rounded_rectangle((2 * ss, 2 * ss, width * ss - 1 - 2 * ss, height * ss - 1 - 2 * ss),
                        max(1, radius - 2) * ss, outline=(150, 118, 62, 46), width=ss)
    d.line((radius * ss, ss, (width - radius) * ss, ss), fill=(255, 255, 255, 28),
           width=ss)
    d.line((radius * ss, (height - 1) * ss, (width - radius) * ss, (height - 1) * ss),
           fill=(0, 0, 0, 110), width=ss)
    return img.resize((width, height), Image.LANCZOS)


def inset_panel(width: int, height: int, radius: int = 10) -> Image.Image:
    """Тёмное углубление для осциллографа."""
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    mask = Image.new("L", (width * SS, height * SS), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, width * SS - 1, height * SS - 1), radius * SS, fill=255
    )
    mask = mask.resize((width, height), Image.LANCZOS)
    body = vertical_gradient(width, height, (9, 11, 14), (14, 17, 21)).convert("RGBA")
    img.paste(body, (0, 0), mask)
    edge = _aa((width, height), lambda d, ss: d.rounded_rectangle(
        (0, 0, width * ss - 1, height * ss - 1), radius * ss,
        outline=(255, 255, 255, 16), width=ss,
    ))
    img = Image.alpha_composite(img, edge)
    return img


def make_icon(size: int = 64) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ss = 4
    big = Image.new("RGBA", (size * ss, size * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    d.ellipse((2 * ss, 2 * ss, (size - 2) * ss, (size - 2) * ss), fill=(228, 180, 92, 255))
    d.ellipse((6 * ss, 6 * ss, (size - 6) * ss, (size - 6) * ss), outline=(255, 231, 175, 160), width=ss)
    font = None
    for name in ("C:/Windows/Fonts/georgiab.ttf", "C:/Windows/Fonts/segoeuib.ttf"):
        try:
            font = ImageFont.truetype(name, int(size * ss * 0.62))
            break
        except OSError:
            continue
    if font is not None:
        text = "Б"
        box = d.textbbox((0, 0), text, font=font)
        tw, th = box[2] - box[0], box[3] - box[1]
        d.text(
            ((size * ss - tw) / 2 - box[0], (size * ss - th) / 2 - box[1] + 1 * ss),
            text, font=font, fill=(32, 21, 6, 255),
        )
    return big.resize((size, size), Image.LANCZOS)


def load_font(size_px: int, bold: bool = False):
    """PIL-шрифт для иконки/превью (если понадобится)."""
    names = ("C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",)
    for name in names:
        try:
            return ImageFont.truetype(name, size_px)
        except OSError:
            continue
    return ImageFont.load_default()
