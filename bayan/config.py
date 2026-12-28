"""Настройки (JSON в %APPDATA%\\Bayan)."""

from __future__ import annotations

import json
import os
from pathlib import Path

APP_NAME = "Bayan"
APP_TITLE = "БАЯН — цифровой инструмент"

DEFAULTS: dict = {
    "instrument": "bayan",
    "bayan_variant": "b",
    "bayan_rows": 4,
    "garmon_variant": "snake",
    "left_path": "",
    "right_path": "",
    "volume": 0.80,
    "reverb": 0.30,
    "register": 0,
    "octave": 4,
    "right_shift": 0,
    "left_shift": 0,
    "right_window": 0,
    "left_window": 0,
    "right_mirror": False,
    "left_mirror": False,
    "background": False,
}


def settings_dir() -> Path:
    root = os.environ.get("APPDATA") or os.path.expanduser("~")
    return Path(root) / APP_NAME


def settings_file() -> Path:
    return settings_dir() / "settings.json"


def load_settings() -> dict:
    data = dict(DEFAULTS)
    try:
        with settings_file().open("r", encoding="utf-8") as fh:
            saved = json.load(fh)
        if isinstance(saved, dict):
            for key in DEFAULTS:
                if key in saved:
                    data[key] = saved[key]
    except (OSError, ValueError):
        pass
    return _sanitize(data)


def save_settings(data: dict) -> None:
    clean = _sanitize({**DEFAULTS, **data})
    try:
        settings_dir().mkdir(parents=True, exist_ok=True)
        tmp = settings_file().with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(clean, fh, ensure_ascii=False, indent=2)
        tmp.replace(settings_file())
    except OSError:
        pass


def _sanitize(data: dict) -> dict:
    out = dict(data)
    try:
        out["volume"] = float(min(1.0, max(0.0, float(out.get("volume", 0.8)))))
        out["reverb"] = float(min(1.0, max(0.0, float(out.get("reverb", 0.3)))))
        out["register"] = int(min(9, max(0, int(out.get("register", 0)))))
        out["octave"] = int(min(6, max(2, int(out.get("octave", 4)))))
    except (TypeError, ValueError):
        out.update(DEFAULTS)
    from .instruments import BY_ID
    if not isinstance(out.get("instrument"), str) or out["instrument"] not in BY_ID:
        out["instrument"] = DEFAULTS["instrument"]
    for name in ("bayan", "garmon"):
        key = name + "_variant"
        if out.get(key) not in [value for value, _ in BY_ID[name].variants]:
            out[key] = DEFAULTS[key]
    try:
        rows = int(out.get("bayan_rows", 4))
    except (TypeError, ValueError):
        rows = 4
    out["bayan_rows"] = min((3, 4, 5), key=lambda n: abs(n - rows))
    for key in ("right_shift", "left_shift"):
        try:
            out[key] = max(-8, min(8, int(out.get(key, 0))))
        except (TypeError, ValueError):
            out[key] = 0
    for key in ("right_window", "left_window"):
        out[key] = 1 if out.get(key) else 0
    for key in ("right_mirror", "left_mirror", "background"):
        out[key] = bool(out.get(key, False))
    for key in ("left_path", "right_path"):
        value = out.get(key, "")
        out[key] = value if isinstance(value, str) else ""
    return out
